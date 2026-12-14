"""Scheduled monitoring plan CRUD and immediate trigger service (A-line)."""
from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.config import get_settings
from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoMonitorBatch,
    GeoMonitorSchedule,
    Organization,
)
from backend.app.core.security import CurrentUser
from backend.app.modules.geo_monitor.alerts import mask_webhook_url, validate_webhook_url
from backend.app.modules.geo_monitor.job_queue import enqueue_batch_jobs
from backend.app.modules.geo_monitor.scheduler import (
    compute_next_run_at,
    get_monitor_runtime,
    normalize_weekdays,
    parse_run_time,
    resolve_schedule_questions,
)
from backend.app.modules.geo_monitor.schemas import (
    BatchItem,
    ScheduleCreateRequest,
    ScheduleItem,
    ScheduleRunResponse,
    ScheduleUpdateRequest,
)
from backend.app.modules.geo_monitor.service import (
    _batch_p0_counts,
    _get_project,
    _normalize_platforms,
    _normalize_string_list,
    _serialize_batch,
)


def _serialize_schedule(
    db: Session,
    sched: GeoMonitorSchedule,
    *,
    last_batch_map: dict[str, GeoMonitorBatch] | None = None,
    p0_map: dict[str, int] | None = None,
) -> ScheduleItem:
    matched_questions = resolve_schedule_questions(
        db,
        org_id=sched.org_id,
        project_id=sched.project_id,
        question_scope=sched.question_scope,
        service_lines=sched.service_lines,
        intents=sched.intents,
        source_batches=sched.source_batches,
    )
    platforms = list(sched.platforms or [])
    last_batch_obj: GeoMonitorBatch | None = None
    if sched.last_batch_id:
        if last_batch_map is not None:
            last_batch_obj = last_batch_map.get(sched.last_batch_id)
        else:
            last_batch_obj = db.scalar(
                select(GeoMonitorBatch).where(
                    GeoMonitorBatch.id == sched.last_batch_id,
                    GeoMonitorBatch.org_id == sched.org_id,
                )
            )

    last_batch_item = None
    if last_batch_obj is not None:
        b_p0 = (
            p0_map.get(last_batch_obj.id, 0)
            if p0_map is not None
            else _batch_p0_counts(db, sched.org_id, [last_batch_obj.id]).get(last_batch_obj.id, 0)
        )
        last_batch_item = _serialize_batch(last_batch_obj, p0_count=b_p0)

    raw_hook = (sched.p0_alert_webhook or "").strip()
    global_hook = bool(get_settings().alert_webhook_url.strip())
    return ScheduleItem(
        id=sched.id,
        project_id=sched.project_id,
        name=sched.name,
        frequency_type=sched.frequency_type,
        weekdays=list(sched.weekdays or []),
        run_time=sched.run_time,
        timezone=sched.timezone,
        platforms=platforms,
        question_scope=sched.question_scope,
        service_lines=list(sched.service_lines or []),
        intents=list(sched.intents or []),
        source_batches=list(sched.source_batches or []),
        p0_alert_enabled=sched.p0_alert_enabled,
        p0_alert_webhook_configured=bool(raw_hook),
        p0_alert_webhook_masked=mask_webhook_url(raw_hook) if raw_hook else "",
        uses_global_webhook=(not raw_hook) and global_hook,
        reprobe_after_publish=sched.reprobe_after_publish,
        is_enabled=sched.is_enabled,
        next_run_at=sched.next_run_at.isoformat() if sched.next_run_at else None,
        last_run_at=sched.last_run_at.isoformat() if sched.last_run_at else None,
        last_batch_id=sched.last_batch_id,
        last_status=sched.last_status,
        last_error=sched.last_error or "",
        matched_question_count=len(matched_questions),
        estimated_quota=len(matched_questions) * len(platforms),
        last_batch=last_batch_item,
        created_at=sched.created_at.isoformat(),
        updated_at=sched.updated_at.isoformat(),
    )


def _get_schedule(db: Session, current: CurrentUser, project_id: str, schedule_id: str) -> GeoMonitorSchedule:
    project = _get_project(db, current, project_id)
    sched = db.scalar(
        select(GeoMonitorSchedule).where(
            GeoMonitorSchedule.id == schedule_id,
            GeoMonitorSchedule.org_id == current.org_id,
            GeoMonitorSchedule.project_id == project.id,
            GeoMonitorSchedule.is_archived.is_(False),
        )
    )
    if sched is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应定时巡检计划。")
    return sched


def _validate_timezone(name: str) -> str:
    cleaned = (name or "").strip() or "Asia/Shanghai"
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"无法识别的时区：{cleaned}") from exc
    return cleaned


def _validate_schedule_scope(
    question_scope: str,
    service_lines: list[str],
    intents: list[str],
    source_batches: list[str] | None = None,
) -> None:
    if question_scope == "service_line" and not service_lines:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="按业务线筛选题集时，请至少选择一个业务线。",
        )
    if question_scope == "intent" and not intents:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="按意图筛选题集时，请至少选择一个意图分类。",
        )
    if question_scope == "source_batch" and not (source_batches or []):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="按专题/导入批次筛选题集时，请至少选择一个专题批次。",
        )


def list_schedules(db: Session, current: CurrentUser, project_id: str) -> list[ScheduleItem]:
    project = _get_project(db, current, project_id)
    rows = list(
        db.scalars(
            select(GeoMonitorSchedule)
            .where(
                GeoMonitorSchedule.org_id == current.org_id,
                GeoMonitorSchedule.project_id == project.id,
                GeoMonitorSchedule.is_archived.is_(False),
            )
            .order_by(GeoMonitorSchedule.created_at.desc())
        ).all()
    )
    last_batch_ids = [s.last_batch_id for s in rows if s.last_batch_id]
    last_batch_map: dict[str, GeoMonitorBatch] = {}
    if last_batch_ids:
        for b in db.scalars(
            select(GeoMonitorBatch).where(
                GeoMonitorBatch.org_id == current.org_id,
                GeoMonitorBatch.id.in_(last_batch_ids),
            )
        ).all():
            last_batch_map[b.id] = b
    p0_map = _batch_p0_counts(db, current.org_id, list(last_batch_map.keys()))
    return [
        _serialize_schedule(db, s, last_batch_map=last_batch_map, p0_map=p0_map)
        for s in rows
    ]


def create_schedule(
    db: Session, current: CurrentUser, project_id: str, payload: ScheduleCreateRequest
) -> ScheduleItem:
    project = _get_project(db, current, project_id)
    platforms = _normalize_platforms(payload.platforms)
    service_lines = _normalize_string_list(payload.service_lines)
    intents = _normalize_string_list(payload.intents)
    source_batches = _normalize_string_list(payload.source_batches)
    _validate_schedule_scope(payload.question_scope, service_lines, intents, source_batches)

    try:
        parse_run_time(payload.run_time)
        weekdays = normalize_weekdays(payload.frequency_type, payload.weekdays)
        webhook_url = validate_webhook_url(payload.p0_alert_webhook)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    is_enabled = payload.is_enabled
    reprobe_after_publish = payload.reprobe_after_publish or (payload.frequency_type == "post_publish")
    next_run_at = compute_next_run_at(
        frequency_type=payload.frequency_type,
        weekdays=weekdays,
        run_time=payload.run_time.strip(),
        tz_name=_validate_timezone(payload.timezone),
        is_enabled=is_enabled,
        is_archived=False,
    )

    sched = GeoMonitorSchedule(
        org_id=current.org_id,
        project_id=project.id,
        name=payload.name.strip(),
        frequency_type=payload.frequency_type,
        weekdays=weekdays,
        run_time=payload.run_time.strip(),
        timezone=payload.timezone.strip() or "Asia/Shanghai",
        platforms=platforms,
        question_scope=payload.question_scope,
        service_lines=service_lines if payload.question_scope == "service_line" else [],
        intents=intents if payload.question_scope == "intent" else [],
        source_batches=source_batches if payload.question_scope == "source_batch" else [],
        p0_alert_enabled=payload.p0_alert_enabled,
        p0_alert_webhook=webhook_url,
        reprobe_after_publish=reprobe_after_publish,
        is_enabled=is_enabled,
        is_archived=False,
        next_run_at=next_run_at,
        last_status="idle",
        last_error="",
        created_by=current.user_id,
    )
    db.add(sched)
    db.flush()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_schedule.created",
        target_type="geo_monitor_schedule",
        target_id=sched.id,
        detail={
            "name": sched.name,
            "frequency_type": sched.frequency_type,
            "weekdays": sched.weekdays,
            "run_time": sched.run_time,
            "platforms": sched.platforms,
            "question_scope": sched.question_scope,
            "is_enabled": sched.is_enabled,
        },
    )
    db.commit()
    db.refresh(sched)
    return _serialize_schedule(db, sched)


def update_schedule(
    db: Session,
    current: CurrentUser,
    project_id: str,
    schedule_id: str,
    payload: ScheduleUpdateRequest,
) -> ScheduleItem:
    sched = _get_schedule(db, current, project_id, schedule_id)
    changes: dict[str, object] = {}

    if payload.name is not None:
        cleaned_name = payload.name.strip()
        if not cleaned_name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="计划名称不能为空。")
        sched.name = cleaned_name
        changes["name"] = cleaned_name

    next_freq = payload.frequency_type if payload.frequency_type is not None else sched.frequency_type
    next_weekdays_raw = payload.weekdays if payload.weekdays is not None else sched.weekdays
    next_run_time = payload.run_time.strip() if payload.run_time is not None else sched.run_time
    next_tz = _validate_timezone(payload.timezone) if payload.timezone is not None else sched.timezone
    next_scope = payload.question_scope if payload.question_scope is not None else sched.question_scope
    next_service_lines = (
        _normalize_string_list(payload.service_lines)
        if payload.service_lines is not None
        else list(sched.service_lines or [])
    )
    next_intents = (
        _normalize_string_list(payload.intents)
        if payload.intents is not None
        else list(sched.intents or [])
    )
    next_batches = (
        _normalize_string_list(payload.source_batches)
        if payload.source_batches is not None
        else list(sched.source_batches or [])
    )
    _validate_schedule_scope(next_scope, next_service_lines, next_intents, next_batches)

    try:
        parse_run_time(next_run_time)
        normalized_weekdays = normalize_weekdays(next_freq, next_weekdays_raw)
        if payload.p0_alert_webhook is not None:
            sched.p0_alert_webhook = validate_webhook_url(payload.p0_alert_webhook)
            changes["p0_alert_webhook_configured"] = bool(sched.p0_alert_webhook)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if payload.platforms is not None:
        sched.platforms = _normalize_platforms(payload.platforms)
        changes["platforms"] = sched.platforms

    sched.frequency_type = next_freq
    sched.weekdays = normalized_weekdays
    sched.run_time = next_run_time
    sched.timezone = next_tz or "Asia/Shanghai"
    sched.question_scope = next_scope
    sched.service_lines = next_service_lines if next_scope == "service_line" else []
    sched.intents = next_intents if next_scope == "intent" else []
    sched.source_batches = next_batches if next_scope == "source_batch" else []

    if payload.p0_alert_enabled is not None:
        sched.p0_alert_enabled = payload.p0_alert_enabled
        changes["p0_alert_enabled"] = payload.p0_alert_enabled
    if payload.reprobe_after_publish is not None:
        sched.reprobe_after_publish = payload.reprobe_after_publish
        changes["reprobe_after_publish"] = payload.reprobe_after_publish
    elif next_freq == "post_publish":
        sched.reprobe_after_publish = True
    if payload.is_enabled is not None:
        sched.is_enabled = payload.is_enabled
        changes["is_enabled"] = payload.is_enabled

    sched.next_run_at = compute_next_run_at(
        frequency_type=sched.frequency_type,
        weekdays=sched.weekdays,
        run_time=sched.run_time,
        tz_name=sched.timezone,
        is_enabled=sched.is_enabled,
        is_archived=sched.is_archived,
    )
    sched.updated_at = utc_now()

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_schedule.updated",
        target_type="geo_monitor_schedule",
        target_id=sched.id,
        detail={
            "changes": changes,
            "frequency_type": sched.frequency_type,
            "is_enabled": sched.is_enabled,
            "next_run_at": sched.next_run_at.isoformat() if sched.next_run_at else None,
        },
    )
    db.commit()
    db.refresh(sched)
    return _serialize_schedule(db, sched)


def archive_schedule(db: Session, current: CurrentUser, project_id: str, schedule_id: str) -> dict:
    sched = _get_schedule(db, current, project_id, schedule_id)
    sched.is_archived = True
    sched.is_enabled = False
    sched.next_run_at = None
    sched.updated_at = utc_now()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_schedule.archived",
        target_type="geo_monitor_schedule",
        target_id=sched.id,
        detail={"name": sched.name},
    )
    db.commit()
    return {"id": sched.id, "is_archived": True}


def run_schedule_now(
    db: Session, current: CurrentUser, project_id: str, schedule_id: str
) -> ScheduleRunResponse:
    sched = _get_schedule(db, current, project_id, schedule_id)
    active_batch = db.scalar(
        select(GeoMonitorBatch).where(
            GeoMonitorBatch.org_id == current.org_id,
            GeoMonitorBatch.schedule_id == sched.id,
            GeoMonitorBatch.status.in_(("queued", "running", "cancelling")),
        )
    )
    if active_batch is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"该巡检计划已有运行中的批次（{active_batch.id}），请等待完成后再触发。",
        )

    questions = resolve_schedule_questions(
        db,
        org_id=current.org_id,
        project_id=sched.project_id,
        question_scope=sched.question_scope,
        service_lines=sched.service_lines,
        intents=sched.intents,
        source_batches=sched.source_batches,
    )
    if not questions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="当前计划题集范围内没有启用的监测问题，请先添加问题或放宽筛选范围。",
        )

    platforms = _normalize_platforms(list(sched.platforms or []))
    planned = len(questions) * len(platforms)
    org = db.get(Organization, current.org_id)
    assert org is not None
    if org.monthly_probe_used + planned > org.monthly_probe_quota:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"本月剩余监测额度不足（需 {planned} 条，剩余 {max(0, org.monthly_probe_quota - org.monthly_probe_used)} 条）。",
        )

    now = utc_now()
    batch = GeoMonitorBatch(
        org_id=current.org_id,
        project_id=sched.project_id,
        capture_mode="api_auto",
        platforms=platforms,
        question_snapshot=[{"id": q.id, "text": q.text, "intent": q.intent, "city": q.city} for q in questions],
        status="queued",
        total_count=planned,
        valid_count=0,
        failed_count=0,
        schedule_id=sched.id,
        trigger_source="schedule_manual",
        created_by=current.user_id,
    )
    db.add(batch)
    db.flush()
    enqueue_batch_jobs(
        db,
        batch=batch,
        jobs=[
            {
                "question_id": q.id,
                "question_text": q.text,
                "city": q.city or "",
                "platform_id": str(pid),
            }
            for q in questions
            for pid in platforms
        ],
    )

    sched.last_run_at = now
    sched.last_batch_id = batch.id
    sched.last_status = "queued"
    sched.last_error = ""
    sched.updated_at = now

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_schedule.triggered_manual",
        target_type="geo_monitor_schedule",
        target_id=sched.id,
        detail={"batch_id": batch.id, "planned": planned, "platforms": platforms},
    )
    db.commit()
    db.refresh(batch)
    db.refresh(sched)

    get_monitor_runtime().submit_batch(batch.id)
    batch_item = _serialize_batch(batch, p0_count=0)
    sched_item = _serialize_schedule(db, sched, last_batch_map={batch.id: batch}, p0_map={batch.id: 0})
    return ScheduleRunResponse(schedule=sched_item, batch=batch_item)


def list_schedule_batches(
    db: Session, current: CurrentUser, project_id: str, schedule_id: str, *, limit: int = 20
) -> list[BatchItem]:
    sched = _get_schedule(db, current, project_id, schedule_id)
    rows = list(
        db.scalars(
            select(GeoMonitorBatch)
            .where(
                GeoMonitorBatch.org_id == current.org_id,
                GeoMonitorBatch.project_id == sched.project_id,
                GeoMonitorBatch.schedule_id == sched.id,
            )
            .order_by(GeoMonitorBatch.created_at.desc())
            .limit(max(1, min(100, limit)))
        ).all()
    )
    p0_map = _batch_p0_counts(db, current.org_id, [b.id for b in rows])
    return [_serialize_batch(b, p0_count=p0_map.get(b.id, 0)) for b in rows]
