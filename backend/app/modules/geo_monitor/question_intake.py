"""Question intake triage preview, commit, and probe cost estimation service (A-line)."""
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.database import utc_now
from backend.app.core.models import GeoQuestion, Organization
from backend.app.core.security import CurrentUser
from backend.app.modules.geo_monitor.importer import extract_import_rows
from backend.app.modules.geo_monitor.normalizer import clean_question_text
from backend.app.modules.geo_monitor.question_service import (
    _analyze_for_project,
    _apply_question_filters,
    _ensure_cluster_for_canonical,
    _get_project,
)
from backend.app.modules.geo_monitor.schemas import (
    EstimateCostRequest,
    EstimateCostResponse,
    IntakeCommitRequest,
    IntakeCommitResponse,
    IntakePreviewResponse,
    IntakeTriageItem,
)


def preview_intake(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    source_type: str = "manual",
    filename: str | None = None,
    raw_bytes: bytes | None = None,
    raw_text: str | None = None,
    rewrite_to_geo: bool = False,
    explicit_service_line: str | None = None,
    explicit_intent: str | None = None,
) -> IntakePreviewResponse:
    project = _get_project(db, current, project_id)
    if raw_bytes is None and not (raw_text and raw_text.strip()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请输入问题文本或上传 CSV / XLSX 文件。")
    if raw_bytes is not None and len(raw_bytes) > 5 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="单次上传文件不能超过 5 MB。")

    try:
        raw_entries = extract_import_rows(filename=filename, raw_bytes=raw_bytes, raw_text=raw_text)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    existing_rows = list(
        db.scalars(
            select(GeoQuestion).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
            )
        ).all()
    )
    exact_map: dict[str, GeoQuestion] = {}
    stem_map: dict[str, GeoQuestion] = {}
    custom_service_lines: list[str] = []
    seen_sl: set[str] = set()
    for eq in existing_rows:
        exact_key = clean_question_text(eq.text).lower()
        if exact_key and (exact_key not in exact_map or eq.is_active):
            exact_map[exact_key] = eq
        if eq.normalized_stem:
            prev = stem_map.get(eq.normalized_stem)
            if prev is None or (eq.is_active and eq.is_canonical and not (prev.is_active and prev.is_canonical)):
                stem_map[eq.normalized_stem] = eq
        if eq.service_line and eq.service_line not in seen_sl:
            seen_sl.add(eq.service_line)
            custom_service_lines.append(eq.service_line)

    seen_in_batch_exact: set[str] = set()
    seen_in_batch_stem: dict[str, str] = {}
    triage_items: list[IntakeTriageItem] = []

    create_count = 0
    attach_variant_count = 0
    warning_count = 0
    blocked_count = 0

    for idx, (raw_cell, parsed_intent, parsed_prio) in enumerate(raw_entries[:1500]):
        clean = clean_question_text(raw_cell)
        if not clean:
            continue
        info = _analyze_for_project(
            project,
            clean,
            explicit_service_line=explicit_service_line,
            explicit_intent=explicit_intent or parsed_intent,
            explicit_priority=parsed_prio,
            custom_service_lines=custom_service_lines,
        )
        final_text = info.rewrite_suggestion if (rewrite_to_geo and info.is_short_seo) else clean
        was_rewritten = rewrite_to_geo and info.is_short_seo and (final_text != clean)
        exact_key = clean.lower()
        final_exact_key = final_text.lower()

        action: str
        selected = True
        matched_q_id: str | None = None
        matched_q_text = ""
        matched_archived = False

        if info.query_type == "noise":
            action = "skip_noise"
            selected = False
            blocked_count += 1
        elif exact_key in exact_map or final_exact_key in exact_map:
            mq = exact_map.get(exact_key) or exact_map[final_exact_key]
            action = "skip_duplicate"
            selected = False
            matched_q_id = mq.id
            matched_q_text = mq.text
            matched_archived = not mq.is_active
            blocked_count += 1
        elif exact_key in seen_in_batch_exact or final_exact_key in seen_in_batch_exact:
            action = "skip_duplicate"
            selected = False
            matched_q_text = "本批次内重复"
            blocked_count += 1
        elif info.query_type == "cross_city":
            action = "skip_cross_city"
            selected = False
            warning_count += 1
        elif info.normalized_stem and info.normalized_stem in stem_map:
            mq = stem_map[info.normalized_stem]
            matched_q_id = mq.id
            matched_q_text = mq.text
            matched_archived = not mq.is_active
            if mq.is_active:
                action = "attach_variant"
                selected = True
                attach_variant_count += 1
            else:
                action = "skip_duplicate"
                selected = False
                blocked_count += 1
        elif info.normalized_stem and info.normalized_stem in seen_in_batch_stem:
            action = "skip_duplicate"
            selected = False
            matched_q_text = f"与本批「{seen_in_batch_stem[info.normalized_stem]}」高度相似"
            blocked_count += 1
        else:
            action = "rewrite_create" if was_rewritten else "create"
            selected = True
            create_count += 1
            if info.query_type == "competitor":
                warning_count += 1

        seen_in_batch_exact.add(exact_key)
        seen_in_batch_exact.add(final_exact_key)
        if info.normalized_stem and action in ("create", "rewrite_create"):
            seen_in_batch_stem[info.normalized_stem] = final_text

        triage_items.append(
            IntakeTriageItem(
                index=idx,
                raw_text=clean,
                text=final_text,
                rewritten=was_rewritten,
                is_short_seo=info.is_short_seo,
                rewrite_suggestion=info.rewrite_suggestion,
                city=info.detected_city or project.city or "",
                service_line=info.service_line,
                intent=info.intent,
                priority=info.priority,  # type: ignore[arg-type]
                query_type=info.query_type,  # type: ignore[arg-type]
                cross_city_name=info.cross_city_name,
                matched_entity=info.matched_brand_or_competitor,
                normalized_stem=info.normalized_stem,
                action=action,  # type: ignore[arg-type]
                matched_question_id=matched_q_id,
                matched_question_text=matched_q_text,
                matched_is_archived=matched_archived,
                selected=selected,
            )
        )

    date_tag = utc_now().strftime("%Y%m%d")
    if source_type == "csv":
        base_name = (filename or "词表导入").rsplit(".", 1)[0][:24]
        suggested_batch = f"导入-{date_tag}-{base_name}"
        default_pool = "candidate"
    elif source_type == "fanout":
        suggested_batch = f"扇出-{date_tag}"
        default_pool = "benchmark"
    else:
        suggested_batch = f"手动-{date_tag}"
        default_pool = "benchmark" if len(triage_items) <= 10 else "candidate"

    return IntakePreviewResponse(
        filename=filename or ("pasted-text.csv" if source_type == "csv" else "manual-input"),
        source_type=source_type if source_type in ("manual", "csv", "fanout") else "manual",  # type: ignore[arg-type]
        raw_count=len(triage_items),
        create_count=create_count,
        attach_variant_count=attach_variant_count,
        warning_count=warning_count,
        blocked_count=blocked_count,
        suggested_batch=suggested_batch[:80],
        default_pool=default_pool,  # type: ignore[arg-type]
        items=triage_items,
    )


def commit_intake(
    db: Session,
    current: CurrentUser,
    project_id: str,
    payload: IntakeCommitRequest,
) -> IntakeCommitResponse:
    project = _get_project(db, current, project_id)
    source_batch = payload.source_batch.strip()[:80]
    created_ids: list[str] = []
    created_count = 0
    attached_variant_count = 0

    existing_exact = {
        clean_question_text(t).lower()
        for t in db.scalars(
            select(GeoQuestion.text).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.is_active.is_(True),
            )
        ).all()
    }

    for item in payload.items:
        clean = clean_question_text(item.text)
        if not clean or clean.lower() in existing_exact:
            continue
        existing_exact.add(clean.lower())
        info = _analyze_for_project(
            project,
            clean,
            explicit_service_line=item.service_line or None,
            explicit_intent=item.intent or None,
            explicit_priority=item.priority or None,
        )

        cluster_id: str | None = None
        is_canonical = True
        if item.action == "attach_variant" and item.attach_to_question_id:
            target = db.scalar(
                select(GeoQuestion).where(
                    GeoQuestion.id == item.attach_to_question_id,
                    GeoQuestion.org_id == current.org_id,
                    GeoQuestion.project_id == project.id,
                )
            )
            if target is not None:
                cluster = _ensure_cluster_for_canonical(
                    db, org_id=current.org_id, project_id=project.id, canonical_q=target
                )
                cluster_id = cluster.id
                is_canonical = False

        row = GeoQuestion(
            org_id=current.org_id,
            project_id=project.id,
            text=clean,
            origin_text=clean_question_text(item.origin_text) if item.origin_text else "",
            city=(item.city or info.detected_city or project.city or "").strip(),
            service_line=info.service_line,
            intent=info.intent,
            priority=item.priority or ("high" if payload.target_pool == "benchmark" else info.priority),
            source_type=payload.source_type,
            pool=payload.target_pool,
            query_type=item.query_type or info.query_type,
            cluster_id=cluster_id,
            is_canonical=is_canonical,
            normalized_stem=info.normalized_stem,
            source_batch=source_batch,
            is_active=True,
        )
        db.add(row)
        db.flush()
        created_ids.append(row.id)
        if is_canonical:
            created_count += 1
        else:
            attached_variant_count += 1

    if not created_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="所选问题均已存在或为空，未新增任何条目。")

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_questions.intake_committed",
        target_type="geo_project",
        target_id=project.id,
        detail={
            "source_type": payload.source_type,
            "target_pool": payload.target_pool,
            "source_batch": source_batch,
            "created_count": created_count,
            "attached_variant_count": attached_variant_count,
        },
    )
    db.commit()
    return IntakeCommitResponse(
        created_count=created_count,
        attached_variant_count=attached_variant_count,
        source_batch=source_batch,
        target_pool=payload.target_pool,
        created_ids=created_ids,
    )


def estimate_probe_cost(
    db: Session,
    current: CurrentUser,
    project_id: str,
    payload: EstimateCostRequest,
) -> EstimateCostResponse:
    project = _get_project(db, current, project_id)
    platforms = [p.strip() for p in payload.platforms if p and p.strip()]
    if not platforms:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请至少选择一个监测平台。")

    if payload.question_ids:
        q_ids = list(
            db.scalars(
                select(GeoQuestion.id).where(
                    GeoQuestion.org_id == current.org_id,
                    GeoQuestion.project_id == project.id,
                    GeoQuestion.is_active.is_(True),
                    GeoQuestion.id.in_(payload.question_ids),
                )
            ).all()
        )
    else:
        stmt = _apply_question_filters(
            select(GeoQuestion.id),
            org_id=current.org_id,
            project_id=project.id,
            pool=payload.pool or "all_active",
            service_line=payload.service_line,
            intent=payload.intent,
            query_type=payload.query_type,
            source_batch=payload.source_batch,
            q=payload.q,
            only_canonical=payload.only_canonical,
            recent_days=payload.recent_days,
        ).order_by(GeoQuestion.created_at.desc())
        q_ids = list(db.scalars(stmt).all())

    org = db.get(Organization, current.org_id)
    quota_total = int(org.monthly_probe_quota) if org else 3000
    quota_used = int(org.monthly_probe_used) if org else 0
    remaining = max(0, quota_total - quota_used)
    estimated = len(q_ids) * len(platforms)

    return EstimateCostResponse(
        question_count=len(q_ids),
        platform_count=len(platforms),
        estimated_probes=estimated,
        monthly_probe_quota=quota_total,
        monthly_probe_used=quota_used,
        remaining_quota=remaining,
        will_exceed_quota=estimated > remaining,
        matched_question_ids=q_ids[:2000],
    )
