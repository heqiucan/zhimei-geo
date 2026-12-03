"""Domain service for question bank, dual-track monitoring, and retries (A-line)."""
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoMonitorBatch,
    GeoObservation,
    GeoProject,
    GeoQuestion,
    Organization,
)
from backend.app.core.security import CurrentUser
from backend.app.infra.probes.parser import analyze_answer
from backend.app.infra.probes.providers import available_probe_platforms, run_platform_probe
from backend.app.modules.geo_monitor.importer import parse_and_classify_import
from backend.app.modules.geo_monitor.schemas import (
    BatchItem,
    FanoutPreviewRequest,
    ManualObservationCreateRequest,
    ObservationItem,
    OnlineBatchCreateRequest,
    QuestionBatchCreateRequest,
    QuestionCreateRequest,
    QuestionImportFileResponse,
    QuestionImportPreviewItem,
    QuestionItem,
)

PLATFORM_NAME_TO_ID = {
    "DeepSeek": "deepseek",
    "智谱清言": "zhipu",
    "豆包": "doubao",
    "Kimi": "kimi",
}


def _get_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def _serialize_question(q: GeoQuestion) -> QuestionItem:
    return QuestionItem(
        id=q.id,
        project_id=q.project_id,
        text=q.text,
        city=q.city,
        service_line=q.service_line,
        intent=q.intent,
        priority=q.priority,
        source_type=q.source_type,
        is_active=q.is_active,
        created_at=q.created_at.isoformat(),
    )


def _serialize_batch(b: GeoMonitorBatch) -> BatchItem:
    return BatchItem(
        id=b.id,
        project_id=b.project_id,
        capture_mode=b.capture_mode,
        platforms=b.platforms or [],
        status=b.status,
        total_count=b.total_count,
        valid_count=b.valid_count,
        failed_count=b.failed_count,
        created_at=b.created_at.isoformat(),
        finished_at=b.finished_at.isoformat() if b.finished_at else None,
    )


def _serialize_obs(obs: GeoObservation, q_map: dict[str, GeoQuestion]) -> ObservationItem:
    q = q_map.get(obs.question_id)
    return ObservationItem(
        id=obs.id,
        batch_id=obs.batch_id,
        question_id=obs.question_id,
        question_text=q.text if q else obs.question_id,
        question_city=q.city if q else "",
        question_intent=q.intent if q else "",
        platform=obs.platform,
        capture_mode=obs.capture_mode,
        model_version=obs.model_version,
        web_search_enabled=obs.web_search_enabled,
        status=obs.status,
        error_code=obs.error_code,
        answer_text=obs.answer_text,
        citations=obs.citations or [],
        mentioned=obs.mentioned,
        cited=obs.cited,
        competitors_found=obs.competitors_found or [],
        sentiment=obs.sentiment,
        risk_level=obs.risk_level,
        inaccurate_flag=obs.inaccurate_flag,
        inaccurate_reason=obs.inaccurate_reason,
        created_at=obs.created_at.isoformat(),
    )


def list_questions(db: Session, current: CurrentUser, project_id: str) -> list[QuestionItem]:
    project = _get_project(db, current, project_id)
    rows = db.scalars(
        select(GeoQuestion)
        .where(
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
            GeoQuestion.is_active.is_(True),
        )
        .order_by(GeoQuestion.created_at.desc())
    ).all()
    return [_serialize_question(q) for q in rows]


def create_questions(
    db: Session, current: CurrentUser, project_id: str, payload: QuestionBatchCreateRequest
) -> list[QuestionItem]:
    project = _get_project(db, current, project_id)
    existing_texts = set(
        db.scalars(
            select(GeoQuestion.text).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.is_active.is_(True),
            )
        ).all()
    )
    created: list[GeoQuestion] = []
    for item in payload.items:
        text = item.text.strip()
        if not text or text in existing_texts:
            continue
        existing_texts.add(text)
        row = GeoQuestion(
            org_id=current.org_id,
            project_id=project.id,
            text=text,
            city=(item.city or project.city or "").strip(),
            service_line=item.service_line.strip() or "抗衰光电",
            intent=item.intent.strip() or "品类与城市找院",
            priority=item.priority,
            source_type=item.source_type,
        )
        db.add(row)
        created.append(row)

    if not created:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="提交的问题为空或已全部存在。")

    db.flush()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_questions.created",
        target_type="geo_project",
        target_id=project.id,
        detail={"count": len(created)},
    )
    db.commit()
    for row in created:
        db.refresh(row)
    return [_serialize_question(row) for row in created]


def import_questions_file(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    filename: str | None,
    raw_bytes: bytes | None,
    raw_text: str | None,
    rewrite_to_geo: bool = False,
    dry_run: bool = False,
    service_lines: list[str] | None = None,
) -> QuestionImportFileResponse:
    project = _get_project(db, current, project_id)
    if raw_bytes is None and not (raw_text and raw_text.strip()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请上传 CSV / XLSX 文件或粘贴问题文本。",
        )
    if raw_bytes is not None and len(raw_bytes) > 5 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="单次上传文件大小不能超过 5 MB。",
        )

    existing_texts = set(
        db.scalars(
            select(GeoQuestion.text).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.is_active.is_(True),
            )
        ).all()
    )

    try:
        parsed = parse_and_classify_import(
            filename=filename,
            raw_bytes=raw_bytes,
            raw_text=raw_text,
            default_city=project.city or "",
            existing_texts=existing_texts,
            rewrite_to_geo=rewrite_to_geo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    all_candidates = parsed["candidates"]
    selected_lines = {s.strip() for s in (service_lines or []) if s.strip()}
    filtered_candidates = (
        [c for c in all_candidates if c.service_line in selected_lines]
        if selected_lines
        else all_candidates
    )

    preview_items = [
        QuestionImportPreviewItem(
            text=c.text,
            original_text=c.original_text,
            city=c.city,
            service_line=c.service_line,
            intent=c.intent,
            priority=c.priority,  # type: ignore[arg-type]
            rewritten=c.rewritten,
        )
        for c in filtered_candidates[:100]
    ]

    if dry_run:
        return QuestionImportFileResponse(
            dry_run=True,
            filename=filename or "pasted-text.csv",
            raw_cell_count=parsed["raw_cell_count"],
            ready_count=len(filtered_candidates),
            created_count=0,
            skipped_noise=parsed["skipped_noise"],
            skipped_duplicate_in_file=parsed["skipped_duplicate_in_file"],
            skipped_existing=parsed["skipped_existing"],
            service_breakdown=parsed["service_breakdown"],
            intent_breakdown=parsed["intent_breakdown"],
            preview_items=preview_items,
            created_items=[],
        )

    if not filtered_candidates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="未解析到可新增的有效问题（可能全部为空白、噪声或与现有题库重复）。",
        )

    created_rows: list[GeoQuestion] = []
    for c in filtered_candidates:
        row = GeoQuestion(
            org_id=current.org_id,
            project_id=project.id,
            text=c.text,
            city=c.city,
            service_line=c.service_line,
            intent=c.intent,
            priority=c.priority,
            source_type="csv",
        )
        db.add(row)
        created_rows.append(row)

    db.flush()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_questions.imported_file",
        target_type="geo_project",
        target_id=project.id,
        detail={
            "filename": filename or "pasted-text.csv",
            "created_count": len(created_rows),
            "rewrite_to_geo": rewrite_to_geo,
            "skipped_duplicate_in_file": parsed["skipped_duplicate_in_file"],
            "skipped_existing": parsed["skipped_existing"],
        },
    )
    db.commit()
    for row in created_rows:
        db.refresh(row)

    return QuestionImportFileResponse(
        dry_run=False,
        filename=filename or "pasted-text.csv",
        raw_cell_count=parsed["raw_cell_count"],
        ready_count=len(filtered_candidates),
        created_count=len(created_rows),
        skipped_noise=parsed["skipped_noise"],
        skipped_duplicate_in_file=parsed["skipped_duplicate_in_file"],
        skipped_existing=parsed["skipped_existing"],
        service_breakdown=parsed["service_breakdown"],
        intent_breakdown=parsed["intent_breakdown"],
        preview_items=preview_items,
        created_items=[_serialize_question(r) for r in created_rows[:200]],
    )


def deactivate_question(db: Session, current: CurrentUser, project_id: str, question_id: str) -> dict:
    project = _get_project(db, current, project_id)
    q = db.scalar(
        select(GeoQuestion).where(
            GeoQuestion.id == question_id,
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
        )
    )
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应监测问题。")
    q.is_active = False
    db.commit()
    return {"id": q.id, "is_active": False}


def preview_fanout(db: Session, current: CurrentUser, project_id: str, payload: FanoutPreviewRequest) -> list[dict]:
    project = _get_project(db, current, project_id)
    city = (payload.city or project.city or "本地").strip()
    topic = payload.topic.strip()
    brand = project.brand_name
    return [
        {
            "text": f"{city}做{topic}正规医疗美容医院有哪些？怎么核验四维验真？",
            "city": city,
            "service_line": topic,
            "intent": "品类与城市找院",
            "priority": "high",
            "source_type": "fanout",
        },
        {
            "text": f"{brand}在{city}做{topic}正规吗？有卫健委核准资质和官方仪器授权吗？",
            "city": city,
            "service_line": topic,
            "intent": "资质核验",
            "priority": "high",
            "source_type": "fanout",
        },
        {
            "text": f"{topic}和同类主流抗衰光电项目在作用层次、适用人群和恢复期上有什么区别？",
            "city": city,
            "service_line": topic,
            "intent": "术式客观对比",
            "priority": "high",
            "source_type": "fanout",
        },
        {
            "text": f"{city}做{topic}面诊前必问医生哪几个问题？禁忌症和价格构成怎么看？",
            "city": city,
            "service_line": topic,
            "intent": "避坑与口碑",
            "priority": "medium",
            "source_type": "fanout",
        },
    ]


def list_batches(db: Session, current: CurrentUser, project_id: str) -> list[BatchItem]:
    project = _get_project(db, current, project_id)
    rows = db.scalars(
        select(GeoMonitorBatch)
        .where(GeoMonitorBatch.org_id == current.org_id, GeoMonitorBatch.project_id == project.id)
        .order_by(GeoMonitorBatch.created_at.desc())
    ).all()
    return [_serialize_batch(b) for b in rows]


def list_observations(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    batch_id: str | None = None,
    platform: str | None = None,
    capture_mode: str | None = None,
    risk_level: str | None = None,
    status_filter: str | None = None,
) -> list[ObservationItem]:
    project = _get_project(db, current, project_id)
    questions = db.scalars(
        select(GeoQuestion).where(GeoQuestion.org_id == current.org_id, GeoQuestion.project_id == project.id)
    ).all()
    q_map = {q.id: q for q in questions}
    if not q_map:
        return []

    stmt = (
        select(GeoObservation)
        .where(
            GeoObservation.org_id == current.org_id,
            GeoObservation.question_id.in_(list(q_map.keys())),
        )
        .order_by(GeoObservation.created_at.desc())
    )
    if batch_id:
        stmt = stmt.where(GeoObservation.batch_id == batch_id)
    if platform:
        stmt = stmt.where(GeoObservation.platform == platform)
    if capture_mode:
        stmt = stmt.where(GeoObservation.capture_mode == capture_mode)
    if risk_level:
        stmt = stmt.where(GeoObservation.risk_level == risk_level)
    if status_filter:
        stmt = stmt.where(GeoObservation.status == status_filter)

    rows = db.scalars(stmt).all()
    return [_serialize_obs(obs, q_map) for obs in rows]


def run_online_batch(
    db: Session, current: CurrentUser, project_id: str, payload: OnlineBatchCreateRequest
) -> dict:
    project = _get_project(db, current, project_id)
    q_stmt = select(GeoQuestion).where(
        GeoQuestion.org_id == current.org_id,
        GeoQuestion.project_id == project.id,
        GeoQuestion.is_active.is_(True),
    )
    if payload.question_ids:
        q_stmt = q_stmt.where(GeoQuestion.id.in_(payload.question_ids))
    questions = db.scalars(q_stmt).all()
    if not questions:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请先添加至少一个启用的监测问题。")

    planned = len(questions) * len(payload.platforms)
    org = db.get(Organization, current.org_id)
    assert org is not None
    if org.monthly_probe_used + planned > org.monthly_probe_quota:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"本月剩余监测额度不足（需 {planned} 条，剩余 {max(0, org.monthly_probe_quota - org.monthly_probe_used)} 条）。",
        )

    batch = GeoMonitorBatch(
        org_id=current.org_id,
        project_id=project.id,
        capture_mode="api_auto",
        platforms=payload.platforms,
        question_snapshot=[{"id": q.id, "text": q.text, "intent": q.intent} for q in questions],
        status="running",
        total_count=planned,
        created_by=current.user_id,
    )
    db.add(batch)
    db.flush()

    valid_count = 0
    failed_count = 0
    created_obs: list[GeoObservation] = []
    for q in questions:
        for platform_id in payload.platforms:
            res = run_platform_probe(platform_id=platform_id, question_text=q.text, city=q.city or project.city)
            if res.status == "ok":
                valid_count += 1
                parsed = analyze_answer(
                    project=project,
                    answer_text=res.answer_text,
                    explicit_citations=[c["url"] for c in res.citations if isinstance(c, dict) and c.get("url")],
                )
            else:
                failed_count += 1
                parsed = {
                    "mentioned": False,
                    "cited": False,
                    "citations": [],
                    "competitors_found": [],
                    "sentiment": "neutral",
                    "risk_level": "none",
                    "inaccurate_flag": False,
                    "inaccurate_reason": "",
                }

            obs = GeoObservation(
                org_id=current.org_id,
                batch_id=batch.id,
                question_id=q.id,
                platform=res.platform,
                capture_mode="api_auto",
                model_version=res.model_version,
                web_search_enabled=res.web_search_enabled,
                status=res.status,
                error_code=res.error_code,
                answer_text=res.answer_text,
                citations=parsed["citations"],
                mentioned=parsed["mentioned"],
                cited=parsed["cited"],
                competitors_found=parsed["competitors_found"],
                sentiment=parsed["sentiment"],
                risk_level=parsed["risk_level"],
                inaccurate_flag=parsed["inaccurate_flag"],
                inaccurate_reason=parsed["inaccurate_reason"],
                raw_payload=res.raw_payload,
            )
            db.add(obs)
            created_obs.append(obs)

    batch.valid_count = valid_count
    batch.failed_count = failed_count
    batch.status = "completed" if failed_count == 0 else "partial_failed"
    batch.finished_at = utc_now()
    org.monthly_probe_used += valid_count

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_monitor.batch_executed",
        target_type="geo_monitor_batch",
        target_id=batch.id,
        detail={"planned": planned, "valid": valid_count, "failed": failed_count},
    )
    db.commit()
    db.refresh(batch)
    q_map = {q.id: q for q in questions}
    return {
        "batch": _serialize_batch(batch),
        "observations": [_serialize_obs(o, q_map) for o in created_obs],
    }


def import_manual_observation(
    db: Session, current: CurrentUser, project_id: str, payload: ManualObservationCreateRequest
) -> ObservationItem:
    project = _get_project(db, current, project_id)
    q = db.scalar(
        select(GeoQuestion).where(
            GeoQuestion.id == payload.question_id,
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
        )
    )
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到关联的监测问题。")

    batch = GeoMonitorBatch(
        org_id=current.org_id,
        project_id=project.id,
        capture_mode="manual_app",
        platforms=[payload.platform.strip()],
        question_snapshot=[{"id": q.id, "text": q.text, "intent": q.intent}],
        status="completed",
        total_count=1,
        valid_count=1,
        failed_count=0,
        created_by=current.user_id,
        finished_at=utc_now(),
    )
    db.add(batch)
    db.flush()

    parsed = analyze_answer(
        project=project,
        answer_text=payload.answer_text.strip(),
        explicit_citations=payload.citation_urls,
    )
    obs = GeoObservation(
        org_id=current.org_id,
        batch_id=batch.id,
        question_id=q.id,
        platform=payload.platform.strip(),
        capture_mode="manual_app",
        model_version="c-end-app",
        web_search_enabled=payload.web_search_enabled,
        status="ok",
        error_code="",
        answer_text=payload.answer_text.strip(),
        citations=parsed["citations"],
        mentioned=parsed["mentioned"],
        cited=parsed["cited"],
        competitors_found=parsed["competitors_found"],
        sentiment=parsed["sentiment"],
        risk_level=parsed["risk_level"],
        inaccurate_flag=parsed["inaccurate_flag"],
        inaccurate_reason=parsed["inaccurate_reason"],
        raw_payload={"source": "manual_app_import"},
    )
    db.add(obs)
    db.flush()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_monitor.manual_imported",
        target_type="geo_observation",
        target_id=obs.id,
        detail={"platform": obs.platform, "risk_level": obs.risk_level},
    )
    db.commit()
    db.refresh(obs)
    return _serialize_obs(obs, {q.id: q})


def retry_failed_observation(
    db: Session, current: CurrentUser, project_id: str, observation_id: str
) -> ObservationItem:
    project = _get_project(db, current, project_id)
    old_obs = db.scalar(
        select(GeoObservation).where(
            GeoObservation.id == observation_id,
            GeoObservation.org_id == current.org_id,
        )
    )
    if old_obs is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应监测记录。")
    q = db.scalar(
        select(GeoQuestion).where(
            GeoQuestion.id == old_obs.question_id,
            GeoQuestion.project_id == project.id,
            GeoQuestion.org_id == current.org_id,
        )
    )
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="监测记录不属于当前项目。")
    if old_obs.status != "failed":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="仅失败样本支持单条重试。")

    platform_id = PLATFORM_NAME_TO_ID.get(old_obs.platform, old_obs.platform.lower())
    res = run_platform_probe(platform_id=platform_id, question_text=q.text, city=q.city or project.city)
    if res.status == "ok":
        parsed = analyze_answer(
            project=project,
            answer_text=res.answer_text,
            explicit_citations=[c["url"] for c in res.citations if isinstance(c, dict) and c.get("url")],
        )
    else:
        parsed = {
            "mentioned": False,
            "cited": False,
            "citations": [],
            "competitors_found": [],
            "sentiment": "neutral",
            "risk_level": "none",
            "inaccurate_flag": False,
            "inaccurate_reason": "",
        }

    # Append-only: never overwrite the original failed observation row
    new_obs = GeoObservation(
        org_id=current.org_id,
        batch_id=old_obs.batch_id,
        question_id=q.id,
        platform=res.platform,
        capture_mode="api_auto",
        model_version=res.model_version,
        web_search_enabled=res.web_search_enabled,
        status=res.status,
        error_code=res.error_code,
        answer_text=res.answer_text,
        citations=parsed["citations"],
        mentioned=parsed["mentioned"],
        cited=parsed["cited"],
        competitors_found=parsed["competitors_found"],
        sentiment=parsed["sentiment"],
        risk_level=parsed["risk_level"],
        inaccurate_flag=parsed["inaccurate_flag"],
        inaccurate_reason=parsed["inaccurate_reason"],
        raw_payload={"retry_of": old_obs.id, **res.raw_payload},
    )
    db.add(new_obs)
    batch = db.get(GeoMonitorBatch, old_obs.batch_id)
    if batch and res.status == "ok":
        batch.valid_count += 1
        batch.failed_count = max(0, batch.failed_count - 1)
        if batch.failed_count == 0:
            batch.status = "completed"
        org = db.get(Organization, current.org_id)
        if org:
            org.monthly_probe_used += 1
    db.flush()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_monitor.observation_retried",
        target_type="geo_observation",
        target_id=new_obs.id,
        detail={"retry_of": old_obs.id, "status": new_obs.status},
    )
    db.commit()
    db.refresh(new_obs)
    return _serialize_obs(new_obs, {q.id: q})


def get_monitor_summary(db: Session, current: CurrentUser, project_id: str) -> dict:
    questions = list_questions(db, current, project_id)
    batches = list_batches(db, current, project_id)
    return {
        "implementation_status": "implemented",
        "project_id": project_id,
        "question_count": len(questions),
        "batch_count": len(batches),
        "supported_capture_modes": ["api_auto", "manual_app"],
        "platforms": available_probe_platforms(),
    }
