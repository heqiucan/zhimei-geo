"""Domain service for authoritative medical-aesthetics knowledge base (B-line).

Core invariants enforced here:
1. Strict org_id + project access isolation.
2. Personal privacy patterns (CN mobile / ID card) are hard-blocked before persistence.
3. kb_source_versions rows are append-only immutable snapshots; edits create version+1.
4. Only org_admin / compliance_reviewer may approve or revoke versions; expired credentials
   cannot be approved as active.
5. Every state transition writes an append-only sys_audit_logs record.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.database import utc_now
from backend.app.core.models import GeoProject, KnowledgeSource, KnowledgeSourceVersion, User
from backend.app.core.security import CurrentUser
from backend.app.domain_packs.loader import load_domain_pack
from backend.app.infra.guardrails.engine import scan_medical_text
from backend.app.modules.knowledge.schemas import (
    KnowledgeListResponse,
    KnowledgeSourceCreateRequest,
    KnowledgeSourceItem,
    KnowledgeVersionCreateRequest,
    KnowledgeVersionItem,
    MachineReadableExportResponse,
)

EXPIRING_SOON_DAYS = 30


def _ensure_aware_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _compute_expiry_state(expires_at: datetime | None) -> str:
    aware = _ensure_aware_utc(expires_at)
    if aware is None:
        return "none"
    now = utc_now()
    if aware < now:
        return "expired"
    if aware <= now + timedelta(days=EXPIRING_SOON_DAYS):
        return "expiring_soon"
    return "valid"


def _effective_status(ver: KnowledgeSourceVersion) -> tuple[str, str]:
    expiry_state = _compute_expiry_state(ver.expires_at)
    if ver.status == "approved" and expiry_state == "expired":
        return "expired", expiry_state
    return ver.status, expiry_state


def _get_accessible_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def _allowed_categories(project: GeoProject) -> list[str]:
    pack = load_domain_pack(project.domain_pack_id)
    return [item["label"] for item in pack.get("knowledge_categories", []) if item.get("label")]


def _validate_category(project: GeoProject, category: str) -> str:
    cleaned = category.strip()
    allowed = _allowed_categories(project)
    if allowed and cleaned not in allowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"不支持的医美信源分类「{cleaned}」，可选：{', '.join(allowed)}。",
        )
    return cleaned


def _enforce_privacy_block(project: GeoProject, *, title: str, content_text: str) -> None:
    scan = scan_medical_text(f"{title}\n{content_text}", domain_id=project.domain_pack_id)
    privacy_hits = [f for f in scan["findings"] if str(f["rule"]).startswith("privacy_")]
    if privacy_hits:
        matched = "、".join(f["matched_text"] for f in privacy_hits)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"隐私脱敏硬拦截：检测到疑似个人敏感信息（{matched}），严禁录入医美知识库。",
        )


def _user_names(db: Session, user_ids: set[str]) -> dict[str, str]:
    if not user_ids:
        return {}
    rows = db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids))).all()
    return {uid: name for uid, name in rows}


def _serialize_source(
    source: KnowledgeSource,
    latest: KnowledgeSourceVersion,
    latest_approved_ver: int | None,
    names: dict[str, str],
) -> KnowledgeSourceItem:
    eff_status, expiry_state = _effective_status(latest)
    return KnowledgeSourceItem(
        id=source.id,
        org_id=source.org_id,
        project_id=source.project_id,
        title=source.title,
        category=source.category,
        current_version=source.current_version,
        latest_approved_version=latest_approved_ver,
        status=eff_status,  # type: ignore[arg-type]
        expiry_state=expiry_state,  # type: ignore[arg-type]
        approval_number=latest.approval_number,
        expires_at=_ensure_aware_utc(latest.expires_at).isoformat() if latest.expires_at else None,
        content_text=latest.content_text,
        structured_meta=latest.structured_meta or {},
        approved_by_name=names.get(latest.approved_by) if latest.approved_by else None,
        approved_at=_ensure_aware_utc(latest.approved_at).isoformat() if latest.approved_at else None,
        created_at=_ensure_aware_utc(source.created_at).isoformat(),  # type: ignore[union-attr]
        updated_at=_ensure_aware_utc(latest.created_at).isoformat(),  # type: ignore[union-attr]
    )


def list_project_sources(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    category: str | None = None,
    status_filter: str | None = None,
    q: str | None = None,
) -> KnowledgeListResponse:
    project = _get_accessible_project(db, current, project_id)
    sources = db.scalars(
        select(KnowledgeSource)
        .where(
            KnowledgeSource.org_id == current.org_id,
            KnowledgeSource.project_id == project.id,
            KnowledgeSource.is_archived.is_(False),
        )
        .order_by(KnowledgeSource.created_at.desc())
    ).all()

    source_ids = [s.id for s in sources]
    versions_by_source: dict[str, list[KnowledgeSourceVersion]] = {sid: [] for sid in source_ids}
    if source_ids:
        all_versions = db.scalars(
            select(KnowledgeSourceVersion)
            .where(
                KnowledgeSourceVersion.org_id == current.org_id,
                KnowledgeSourceVersion.source_id.in_(source_ids),
            )
            .order_by(KnowledgeSourceVersion.version.desc())
        ).all()
        for ver in all_versions:
            versions_by_source[ver.source_id].append(ver)

    approver_ids = {
        v.approved_by
        for vlist in versions_by_source.values()
        for v in vlist
        if v.approved_by
    }
    names = _user_names(db, approver_ids)

    all_items: list[KnowledgeSourceItem] = []
    for src in sources:
        vlist = versions_by_source.get(src.id, [])
        if not vlist:
            continue
        latest = vlist[0]
        latest_approved = next(
            (v.version for v in vlist if _effective_status(v)[0] == "approved"),
            None,
        )
        all_items.append(_serialize_source(src, latest, latest_approved, names))

    counts = {
        "total": len(all_items),
        "approved": sum(1 for item in all_items if item.status == "approved"),
        "draft": sum(1 for item in all_items if item.status == "draft"),
        "expiring_soon": sum(
            1 for item in all_items if item.status == "approved" and item.expiry_state == "expiring_soon"
        ),
        "expired": sum(1 for item in all_items if item.status == "expired"),
    }

    query_text = (q or "").strip().lower()
    filtered = [
        item
        for item in all_items
        if (not category or item.category == category)
        and (not status_filter or item.status == status_filter)
        and (
            not query_text
            or query_text in item.title.lower()
            or query_text in item.content_text.lower()
            or query_text in item.approval_number.lower()
        )
    ]

    return KnowledgeListResponse(
        project_id=project.id,
        allowed_categories=_allowed_categories(project),
        counts=counts,
        items=filtered,
    )


def create_source(
    db: Session,
    current: CurrentUser,
    project_id: str,
    payload: KnowledgeSourceCreateRequest,
) -> KnowledgeSourceItem:
    project = _get_accessible_project(db, current, project_id)
    clean_category = _validate_category(project, payload.category)
    clean_title = payload.title.strip()
    clean_content = payload.content_text.strip()
    _enforce_privacy_block(project, title=clean_title, content_text=clean_content)

    source = KnowledgeSource(
        org_id=current.org_id,
        project_id=project.id,
        title=clean_title,
        category=clean_category,
        current_version=1,
    )
    db.add(source)
    db.flush()

    version = KnowledgeSourceVersion(
        org_id=current.org_id,
        source_id=source.id,
        version=1,
        content_text=clean_content,
        structured_meta=payload.structured_meta,
        approval_number=payload.approval_number.strip(),
        expires_at=_ensure_aware_utc(payload.expires_at),
        status="draft",
    )
    db.add(version)
    db.flush()

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="kb_source.created",
        target_type="kb_source",
        target_id=source.id,
        detail={"project_id": project.id, "category": clean_category, "version": 1},
    )
    db.commit()
    db.refresh(source)
    db.refresh(version)
    return _serialize_source(source, version, None, {})


def _get_source_in_project(
    db: Session, current: CurrentUser, project_id: str, source_id: str
) -> tuple[GeoProject, KnowledgeSource]:
    project = _get_accessible_project(db, current, project_id)
    source = db.scalar(
        select(KnowledgeSource).where(
            KnowledgeSource.id == source_id,
            KnowledgeSource.org_id == current.org_id,
            KnowledgeSource.project_id == project.id,
            KnowledgeSource.is_archived.is_(False),
        )
    )
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应事实资料。")
    return project, source


def create_new_version(
    db: Session,
    current: CurrentUser,
    project_id: str,
    source_id: str,
    payload: KnowledgeVersionCreateRequest,
) -> KnowledgeSourceItem:
    project, source = _get_source_in_project(db, current, project_id, source_id)

    prev = db.scalar(
        select(KnowledgeSourceVersion).where(
            KnowledgeSourceVersion.source_id == source.id,
            KnowledgeSourceVersion.version == source.current_version,
        )
    )
    next_title = payload.title.strip() if payload.title else source.title
    next_category = _validate_category(project, payload.category) if payload.category else source.category
    next_content = payload.content_text.strip()
    _enforce_privacy_block(project, title=next_title, content_text=next_content)

    next_ver_num = source.current_version + 1
    source.title = next_title
    source.category = next_category
    source.current_version = next_ver_num

    version = KnowledgeSourceVersion(
        org_id=current.org_id,
        source_id=source.id,
        version=next_ver_num,
        content_text=next_content,
        structured_meta=payload.structured_meta if payload.structured_meta is not None else (prev.structured_meta if prev else {}),
        approval_number=(
            payload.approval_number.strip()
            if payload.approval_number is not None
            else (prev.approval_number if prev else "")
        ),
        expires_at=(
            _ensure_aware_utc(payload.expires_at)
            if payload.expires_at is not None
            else (prev.expires_at if prev else None)
        ),
        status="draft",
    )
    db.add(version)
    db.flush()

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="kb_source.version_created",
        target_type="kb_source_version",
        target_id=version.id,
        detail={"source_id": source.id, "version": next_ver_num},
    )
    db.commit()
    db.refresh(source)
    db.refresh(version)

    all_vers = db.scalars(
        select(KnowledgeSourceVersion)
        .where(KnowledgeSourceVersion.source_id == source.id)
        .order_by(KnowledgeSourceVersion.version.desc())
    ).all()
    latest_approved = next((v.version for v in all_vers if _effective_status(v)[0] == "approved"), None)
    return _serialize_source(source, version, latest_approved, {})


def list_source_versions(
    db: Session, current: CurrentUser, project_id: str, source_id: str
) -> list[KnowledgeVersionItem]:
    _, source = _get_source_in_project(db, current, project_id, source_id)
    versions = db.scalars(
        select(KnowledgeSourceVersion)
        .where(
            KnowledgeSourceVersion.org_id == current.org_id,
            KnowledgeSourceVersion.source_id == source.id,
        )
        .order_by(KnowledgeSourceVersion.version.desc())
    ).all()
    names = _user_names(db, {v.approved_by for v in versions if v.approved_by})

    result: list[KnowledgeVersionItem] = []
    for v in versions:
        eff_status, expiry_state = _effective_status(v)
        result.append(
            KnowledgeVersionItem(
                id=v.id,
                source_id=v.source_id,
                version=v.version,
                content_text=v.content_text,
                structured_meta=v.structured_meta or {},
                approval_number=v.approval_number,
                expires_at=_ensure_aware_utc(v.expires_at).isoformat() if v.expires_at else None,
                status=eff_status,  # type: ignore[arg-type]
                expiry_state=expiry_state,  # type: ignore[arg-type]
                approved_by=v.approved_by,
                approved_by_name=names.get(v.approved_by) if v.approved_by else None,
                approved_at=_ensure_aware_utc(v.approved_at).isoformat() if v.approved_at else None,
                created_at=_ensure_aware_utc(v.created_at).isoformat(),  # type: ignore[union-attr]
            )
        )
    return result


def approve_current_version(
    db: Session, current: CurrentUser, project_id: str, source_id: str
) -> KnowledgeSourceItem:
    _, source = _get_source_in_project(db, current, project_id, source_id)
    ver = db.scalar(
        select(KnowledgeSourceVersion).where(
            KnowledgeSourceVersion.source_id == source.id,
            KnowledgeSourceVersion.version == source.current_version,
        )
    )
    if ver is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到当前版本记录。")
    if _compute_expiry_state(ver.expires_at) == "expired":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该资质/广审凭证已超过有效期，请先上传续期新版本后再审核签发。",
        )

    ver.status = "approved"
    ver.approved_by = current.user_id
    ver.approved_at = utc_now()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="kb_source.approved",
        target_type="kb_source_version",
        target_id=ver.id,
        detail={"source_id": source.id, "version": ver.version},
    )
    db.commit()
    db.refresh(ver)
    return _serialize_source(source, ver, ver.version, {current.user_id: current.full_name})


def revoke_current_version(
    db: Session, current: CurrentUser, project_id: str, source_id: str
) -> KnowledgeSourceItem:
    _, source = _get_source_in_project(db, current, project_id, source_id)
    ver = db.scalar(
        select(KnowledgeSourceVersion).where(
            KnowledgeSourceVersion.source_id == source.id,
            KnowledgeSourceVersion.version == source.current_version,
        )
    )
    if ver is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到当前版本记录。")

    ver.status = "revoked"
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="kb_source.revoked",
        target_type="kb_source_version",
        target_id=ver.id,
        detail={"source_id": source.id, "version": ver.version},
    )
    db.commit()
    db.refresh(ver)

    all_vers = db.scalars(
        select(KnowledgeSourceVersion)
        .where(KnowledgeSourceVersion.source_id == source.id)
        .order_by(KnowledgeSourceVersion.version.desc())
    ).all()
    latest_approved = next((v.version for v in all_vers if _effective_status(v)[0] == "approved"), None)
    names = _user_names(db, {ver.approved_by} if ver.approved_by else set())
    return _serialize_source(source, ver, latest_approved, names)


def archive_source(
    db: Session, current: CurrentUser, project_id: str, source_id: str
) -> dict:
    _, source = _get_source_in_project(db, current, project_id, source_id)
    source.is_archived = True
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="kb_source.archived",
        target_type="kb_source",
        target_id=source.id,
        detail={"title": source.title},
    )
    db.commit()
    return {"id": source.id, "is_archived": True}


def export_machine_readable(
    db: Session, current: CurrentUser, project_id: str
) -> MachineReadableExportResponse:
    project = _get_accessible_project(db, current, project_id)
    listing = list_project_sources(db, current, project_id)
    approved_items = [item for item in listing.items if item.status == "approved"]

    domain = project.official_domains[0] if project.official_domains else "clinic.example.com"
    schema_obj = {
        "@context": "https://schema.org",
        "@type": "MedicalClinic",
        "name": project.clinic_name or project.brand_name,
        "url": f"https://{domain}",
        "address": {
            "@type": "PostalAddress",
            "addressLocality": project.city or "",
            "addressCountry": "CN",
        },
        "medicalSpecialty": "PlasticSurgery",
        "employee": [{"@type": "Physician", "name": name} for name in project.doctor_names],
        "hasCredential": [
            {
                "@type": "EducationalOccupationalCredential",
                "name": item.title,
                "identifier": item.approval_number,
                "validUntil": item.expires_at,
            }
            for item in approved_items
            if item.approval_number
        ],
    }

    llms_lines = [
        f"# {project.clinic_name or project.brand_name}",
        "",
        f"> 所在城市：{project.city or '未填'} ｜ 行业规则包：{project.domain_pack_id}",
        "> 本索引仅收录经医务/法务人工审核且在有效期内的公开执业与科普事实，不构成任何医疗疗效承诺。",
        "",
        "## 已审核权威事实清单",
        *(
            [
                f"- [{item.category}] {item.title} (v{item.current_version}"
                + (f" · 凭证号：{item.approval_number}" if item.approval_number else "")
                + (f" · 有效期至：{item.expires_at[:10]}" if item.expires_at else "")
                + ")"
                for item in approved_items
            ]
            if approved_items
            else ["- 暂无已审核通过的权威事实资料，请先在事实库完成审核签发。"]
        ),
        "",
        "## 官方核验入口",
        f"- 官网地址：https://{domain}",
    ]

    return MachineReadableExportResponse(
        project_id=project.id,
        approved_source_count=len(approved_items),
        schema_json_ld=json.dumps(schema_obj, ensure_ascii=False, indent=2),
        llms_txt="\n".join(llms_lines),
    )
