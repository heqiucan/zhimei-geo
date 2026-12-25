"""Domain service for authoritative medical-aesthetics knowledge base (A-line).

Core invariants enforced here:
1. Strict org_id + project access isolation.
2. Personal privacy patterns (CN mobile / ID card / patient medical records) are hard-blocked before persistence.
3. kb_source_versions rows are append-only immutable snapshots; edits create version+1.
4. Only org_admin / compliance_reviewer may approve or revoke versions; expired credentials
   cannot be approved as active and are automatically excluded from official exports & downstream pools.
5. Every state transition writes an append-only sys_audit_logs record.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.ttl_cache import TTLCache
from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoObservation,
    GeoProject,
    GeoQuestion,
    KnowledgeSource,
    KnowledgeSourceVersion,
    User,
)
from backend.app.core.security import CurrentUser
from backend.app.domain_packs.loader import load_domain_pack
from backend.app.infra.guardrails.engine import scan_medical_text
from backend.app.modules.knowledge.expiry_alerts import check_expiring_credentials_once
from backend.app.modules.knowledge.importer import PATIENT_RECORD_PATTERNS, parse_knowledge_import
from backend.app.modules.knowledge.schemas import (
    KnowledgeExpiryCheckResponse,
    KnowledgeImportFileResponse,
    KnowledgeImportPreviewItem,
    KnowledgeListResponse,
    KnowledgeMisstatementItem,
    KnowledgeMisstatementResponse,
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


def _expiry_meta(expires_at: datetime | None) -> tuple[str, str, int | None]:
    aware = _ensure_aware_utc(expires_at)
    if aware is None:
        return "none", "valid", None
    now = utc_now()
    days_left = (aware - now).days
    if aware < now:
        return "expired", "expired", days_left
    if aware <= now + timedelta(days=EXPIRING_SOON_DAYS):
        return "expiring_soon", "expiring_soon", days_left
    return "valid", "valid", days_left


def _compute_expiry_state(expires_at: datetime | None) -> str:
    return _expiry_meta(expires_at)[0]


def _effective_status(ver: KnowledgeSourceVersion) -> tuple[str, str]:
    expiry_state = _compute_expiry_state(ver.expires_at)
    if ver.status == "approved" and expiry_state == "expired":
        return "expired", expiry_state
    return ver.status, expiry_state


def _extract_observation_misstated_fact_ids(obs: GeoObservation) -> set[str]:
    """Return authoritative source_ids that were misstated in this AI observation."""
    if obs.status != "ok":
        return set()
    fc = (obs.raw_payload or {}).get("fact_check")
    fc_dict = fc if isinstance(fc, dict) else {}
    conflict_ids = {str(fid) for fid in (fc_dict.get("conflict_fact_ids") or []) if fid}
    if conflict_ids:
        return conflict_ids

    model_verdict = fc_dict.get("model_verdict")
    model_conflict = isinstance(model_verdict, dict) and bool(model_verdict.get("has_conflict"))
    if obs.inaccurate_flag or obs.risk_level == "p0" or model_conflict:
        aligned_ids = {str(fid) for fid in (fc_dict.get("aligned_fact_ids") or []) if fid}
        return {str(fid) for fid in (obs.matched_fact_ids or []) if fid and str(fid) not in aligned_ids}
    return set()


_MISSTATEMENT_CACHE = TTLCache(ttl_seconds=15.0, max_entries=256)


def _project_misstatement_counts(db: Session, org_id: str, project_id: str) -> dict[str, int]:
    # Scans every flagged observation; share one result while the underlying data is unchanged.
    from backend.app.modules.geo_monitor.overview_service import data_fingerprint

    key = (org_id, project_id, data_fingerprint(db, org_id, project_id))
    return _MISSTATEMENT_CACHE.get_or_compute(key, lambda: _compute_misstatement_counts(db, org_id, project_id))


def _compute_misstatement_counts(db: Session, org_id: str, project_id: str) -> dict[str, int]:
    rows = db.scalars(
        select(GeoObservation)
        .join(GeoQuestion, GeoObservation.question_id == GeoQuestion.id)
        .where(
            GeoObservation.org_id == org_id,
            GeoQuestion.project_id == project_id,
            GeoObservation.status == "ok",
            or_(GeoObservation.inaccurate_flag.is_(True), GeoObservation.risk_level.in_(("p0", "p1"))),
        )
    ).all()
    counts: dict[str, int] = {}
    for obs in rows:
        for sid in _extract_observation_misstated_fact_ids(obs):
            counts[sid] = counts.get(sid, 0) + 1
    return counts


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
    full = f"{title}\n{content_text}"
    scan = scan_medical_text(full, domain_id=project.domain_pack_id)
    privacy_hits = [f["matched_text"] for f in scan["findings"] if str(f["rule"]).startswith("privacy_")]
    for _pname, pat in PATIENT_RECORD_PATTERNS:
        m = pat.search(full)
        if m:
            raw_hit = m.group(0)
            privacy_hits.append(raw_hit[:4] + "****" if len(raw_hit) > 4 else raw_hit)
    if privacy_hits:
        matched = "、".join(privacy_hits)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"隐私脱敏硬拦截：检测到疑似个人敏感信息或患者病历（{matched}），严禁录入医美知识库。",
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
    *,
    misstatement_count: int = 0,
) -> KnowledgeSourceItem:
    eff_status, _ = _effective_status(latest)
    expiry_state, expiry_status, days_until_expiry = _expiry_meta(latest.expires_at)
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
        expiry_status=expiry_status,  # type: ignore[arg-type]
        days_until_expiry=days_until_expiry,
        misstatement_count=misstatement_count,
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
    expiry_status: str | None = None,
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
    misstatement_counts = _project_misstatement_counts(db, current.org_id, project.id) if source_ids else {}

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
        all_items.append(
            _serialize_source(
                src,
                latest,
                latest_approved,
                names,
                misstatement_count=misstatement_counts.get(src.id, 0),
            )
        )

    counts = {
        "total": len(all_items),
        "approved": sum(1 for item in all_items if item.status == "approved"),
        "draft": sum(1 for item in all_items if item.status == "draft"),
        "revoked": sum(1 for item in all_items if item.status == "revoked"),
        "expiring_soon": sum(
            1 for item in all_items if item.expiry_status == "expiring_soon" and item.status != "revoked"
        ),
        "expired": sum(
            1 for item in all_items if item.expiry_status == "expired" and item.status != "revoked"
        ),
        "with_misstatements": sum(1 for item in all_items if item.misstatement_count > 0),
    }

    query_text = (q or "").strip().lower()
    filtered = [
        item
        for item in all_items
        if (not category or item.category == category)
        and (not status_filter or item.status == status_filter)
        and (not expiry_status or item.expiry_status == expiry_status)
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
        eff_status, _ = _effective_status(v)
        expiry_state, expiry_status, days_until_expiry = _expiry_meta(v.expires_at)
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
                expiry_status=expiry_status,  # type: ignore[arg-type]
                days_until_expiry=days_until_expiry,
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
    approved_items = [
        item for item in listing.items if item.status == "approved" and item.expiry_status != "expired"
    ]
    excluded_expired_count = sum(
        1 for item in listing.items if item.expiry_status == "expired" and item.status != "revoked"
    )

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
        *(
            [f"> 已自动剔除过期证照/事实：{excluded_expired_count} 份（历史版本链完整保留于审计日志，不可篡改）。"]
            if excluded_expired_count > 0
            else []
        ),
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
        excluded_expired_count=excluded_expired_count,
        schema_json_ld=json.dumps(schema_obj, ensure_ascii=False, indent=2),
        llms_txt="\n".join(llms_lines),
    )


def import_sources_file(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    filename: str | None = None,
    raw_bytes: bytes | None = None,
    raw_text: str | None = None,
    dry_run: bool = True,
    selected_indices: list[int] | None = None,
) -> KnowledgeImportFileResponse:
    """Parse CSV/XLSX/DOCX/PDF/text with mandatory privacy hard-block; commit valid rows as draft."""
    project = _get_accessible_project(db, current, project_id)
    if raw_bytes is None and not (raw_text or "").strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="请上传 CSV / XLSX / DOCX / PDF 文件，或粘贴机构资料文本。",
        )

    existing_titles = set(
        db.scalars(
            select(KnowledgeSource.title).where(
                KnowledgeSource.org_id == current.org_id,
                KnowledgeSource.project_id == project.id,
                KnowledgeSource.is_archived.is_(False),
            )
        ).all()
    )
    allowed_cats = _allowed_categories(project)

    try:
        candidates = parse_knowledge_import(
            filename=filename,
            raw_bytes=raw_bytes,
            raw_text=raw_text,
            allowed_categories=allowed_cats,
            domain_pack_id=project.domain_pack_id,
            existing_titles=existing_titles,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    if not candidates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="未从文档中解析出可入库的事实条目（请确保每条资料正文不少于 5 字）。",
        )

    selected_set = set(selected_indices) if selected_indices is not None else None
    preview_items: list[KnowledgeImportPreviewItem] = []
    for c in candidates:
        default_pick = (not c.privacy_blocked) and (not c.duplicate_existing)
        is_selected = (c.index in selected_set and not c.privacy_blocked) if selected_set is not None else default_pick
        preview_items.append(
            KnowledgeImportPreviewItem(
                index=c.index,
                title=c.title,
                category=c.category,
                approval_number=c.approval_number,
                expires_at=c.expires_at.isoformat() if c.expires_at else None,
                content_text=c.content_text,
                expiry_status=c.expiry_status,  # type: ignore[arg-type]
                privacy_blocked=c.privacy_blocked,
                privacy_reasons=c.privacy_reasons,
                guardrail_warnings=c.guardrail_warnings,
                duplicate_existing=c.duplicate_existing,
                selected=is_selected,
            )
        )

    privacy_blocked_count = sum(1 for c in candidates if c.privacy_blocked)
    duplicate_count = sum(1 for c in candidates if c.duplicate_existing)
    expired_count = sum(1 for c in candidates if c.expiry_status == "expired")
    ready_count = sum(1 for c in candidates if not c.privacy_blocked and not c.duplicate_existing)
    display_name = (filename or "粘贴文本导入").strip()

    if dry_run:
        return KnowledgeImportFileResponse(
            dry_run=True,
            filename=display_name,
            raw_chunk_count=len(candidates),
            ready_count=ready_count,
            created_count=0,
            privacy_blocked_count=privacy_blocked_count,
            duplicate_count=duplicate_count,
            expired_count=expired_count,
            items=preview_items,
            created_items=[],
        )

    created_pairs: list[tuple[KnowledgeSource, KnowledgeSourceVersion]] = []
    for c in candidates:
        # Strict privacy hard-block: cannot be overridden even if caller manually passes a blocked index
        if c.privacy_blocked:
            continue
        if selected_set is not None:
            if c.index not in selected_set:
                continue
        elif c.duplicate_existing:
            continue

        clean_category = _validate_category(project, c.category)
        source = KnowledgeSource(
            org_id=current.org_id,
            project_id=project.id,
            title=c.title,
            category=clean_category,
            current_version=1,
        )
        db.add(source)
        db.flush()

        version = KnowledgeSourceVersion(
            org_id=current.org_id,
            source_id=source.id,
            version=1,
            content_text=c.content_text,
            structured_meta={
                "import_source": display_name,
                "guardrail_warnings": c.guardrail_warnings,
            },
            approval_number=c.approval_number,
            expires_at=_ensure_aware_utc(c.expires_at),
            status="draft",
        )
        db.add(version)
        db.flush()
        created_pairs.append((source, version))

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="kb_source.imported_file",
        target_type="geo_project",
        target_id=project.id,
        detail={
            "filename": display_name,
            "raw_chunk_count": len(candidates),
            "created_count": len(created_pairs),
            "privacy_blocked_count": privacy_blocked_count,
            "expired_count": expired_count,
        },
    )
    db.commit()

    created_items = []
    for src, ver in created_pairs:
        db.refresh(src)
        db.refresh(ver)
        created_items.append(_serialize_source(src, ver, None, {}))

    return KnowledgeImportFileResponse(
        dry_run=False,
        filename=display_name,
        raw_chunk_count=len(candidates),
        ready_count=ready_count,
        created_count=len(created_items),
        privacy_blocked_count=privacy_blocked_count,
        duplicate_count=duplicate_count,
        expired_count=expired_count,
        items=preview_items,
        created_items=created_items,
    )


def list_source_misstatements(
    db: Session,
    current: CurrentUser,
    project_id: str,
    source_id: str,
    *,
    limit: int = 50,
) -> KnowledgeMisstatementResponse:
    """Reverse-lookup AI observations that misstated or conflicted with this authoritative fact."""
    project, source = _get_source_in_project(db, current, project_id, source_id)
    rows = db.execute(
        select(GeoObservation, GeoQuestion)
        .join(GeoQuestion, GeoObservation.question_id == GeoQuestion.id)
        .where(
            GeoObservation.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
            GeoObservation.status == "ok",
            or_(GeoObservation.inaccurate_flag.is_(True), GeoObservation.risk_level.in_(("p0", "p1"))),
        )
        .order_by(GeoObservation.created_at.desc())
    ).all()

    matched_items: list[KnowledgeMisstatementItem] = []
    for obs, q in rows:
        if source.id not in _extract_observation_misstated_fact_ids(obs):
            continue
        fc = (obs.raw_payload or {}).get("fact_check")
        model_reviewed = bool(isinstance(fc, dict) and fc.get("model_reviewed"))
        excerpt = (obs.answer_text or "").strip().replace("\r\n", "\n")
        if len(excerpt) > 280:
            excerpt = excerpt[:280].rstrip() + "…"
        matched_items.append(
            KnowledgeMisstatementItem(
                observation_id=obs.id,
                batch_id=obs.batch_id,
                question_id=q.id,
                question_text=q.text,
                service_line=q.service_line or "综合医美",
                intent=q.intent or "口碑与评价",
                platform=obs.platform,
                capture_mode=obs.capture_mode,
                risk_level=obs.risk_level,
                inaccurate_reason=obs.inaccurate_reason or "命中已审核权威事实冲突，请对照核验。",
                answer_excerpt=excerpt,
                model_reviewed=model_reviewed,
                created_at=_ensure_aware_utc(obs.created_at).isoformat(),  # type: ignore[union-attr]
            )
        )

    p0_count = sum(1 for item in matched_items if item.risk_level == "p0")
    return KnowledgeMisstatementResponse(
        source_id=source.id,
        source_title=source.title,
        category=source.category,
        total_count=len(matched_items),
        p0_count=p0_count,
        items=matched_items[: max(1, min(limit, 200))],
    )


def run_project_expiry_check(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    force: bool = False,
) -> KnowledgeExpiryCheckResponse:
    project = _get_accessible_project(db, current, project_id)
    summary = check_expiring_credentials_once(
        db,
        org_id=current.org_id,
        project_id=project.id,
        force=force,
    )
    return KnowledgeExpiryCheckResponse(**summary)
