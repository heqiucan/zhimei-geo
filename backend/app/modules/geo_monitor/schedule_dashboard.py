"""Real-time aggregation service for the Intelligent Inspection Center dashboard (A-line).

Zero extra tables or migrations: computes live KPIs, 14-day schedule Gantt/timeline events
(past 3 days real batches + future 10 days projected triggers), GEO coverage, transparent
link health, and recent execution logs directly from PostgreSQL.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoMonitorBatch,
    GeoMonitorSchedule,
    GeoObservation,
    GeoProject,
    GeoQuestion,
    KnowledgeSource,
    KnowledgeSourceVersion,
    Organization,
)
from backend.app.core.security import CurrentUser
from backend.app.infra.probes.providers import available_probe_platforms
from backend.app.modules.geo_monitor.scheduler import (
    normalize_weekdays,
    parse_run_time,
    resolve_schedule_questions,
    resolve_timezone,
)
from backend.app.modules.geo_monitor.schemas import (
    ScheduleCoverageInfo,
    ScheduleDashboardKpi,
    ScheduleDashboardResponse,
    ScheduleExecutionLogItem,
    ScheduleHealthDimension,
    ScheduleHealthInfo,
    ScheduleTimelineEvent,
)

DEFAULT_DIMENSIONS = [
    "品牌提及",
    "首推/前3位次",
    "官网/第三方引用",
    "P0 误述核查",
    "证照到期预警",
]


def _aware_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _get_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def _project_kb_expiry_summary(db: Session, org_id: str, project_id: str, now: datetime) -> tuple[int, int, int]:
    """Return (approved_valid_count, expiring_soon_count, expired_count)."""
    sources = list(
        db.scalars(
            select(KnowledgeSource).where(
                KnowledgeSource.org_id == org_id,
                KnowledgeSource.project_id == project_id,
                KnowledgeSource.is_archived.is_(False),
            )
        ).all()
    )
    if not sources:
        return 0, 0, 0
    sids = [s.id for s in sources]
    versions = list(
        db.scalars(
            select(KnowledgeSourceVersion)
            .where(
                KnowledgeSourceVersion.org_id == org_id,
                KnowledgeSourceVersion.source_id.in_(sids),
            )
            .order_by(KnowledgeSourceVersion.source_id, KnowledgeSourceVersion.version.desc())
        ).all()
    )
    latest_by_src: dict[str, KnowledgeSourceVersion] = {}
    for v in versions:
        if v.source_id not in latest_by_src:
            latest_by_src[v.source_id] = v

    approved_valid = 0
    expiring_soon = 0
    expired = 0
    soon_cutoff = now + timedelta(days=30)
    for ver in latest_by_src.values():
        if ver.status == "revoked":
            continue
        exp = _aware_utc(ver.expires_at)
        if exp is not None and exp < now:
            expired += 1
            continue
        if exp is not None and exp <= soon_cutoff:
            expiring_soon += 1
        if ver.status == "approved":
            approved_valid += 1
    return approved_valid, expiring_soon, expired


def _project_upcoming_occurrences(
    sched: GeoMonitorSchedule,
    *,
    matched_count: int,
    now_utc: datetime,
    horizon_days: int = 10,
) -> list[ScheduleTimelineEvent]:
    if not sched.is_enabled or sched.is_archived or sched.frequency_type == "post_publish":
        return []
    try:
        hour, minute = parse_run_time(sched.run_time or "09:00")
    except ValueError:
        return []

    tz = resolve_timezone(sched.timezone or "Asia/Shanghai")
    now_local = now_utc.astimezone(tz)
    valid_weekdays: set[int] | None = None
    if sched.frequency_type == "weekly":
        try:
            valid_weekdays = set(normalize_weekdays("weekly", sched.weekdays))
        except ValueError:
            return []

    events: list[ScheduleTimelineEvent] = []
    for day_offset in range(0, horizon_days + 1):
        target_date = now_local.date() + timedelta(days=day_offset)
        if valid_weekdays is not None and target_date.isoweekday() not in valid_weekdays:
            continue
        candidate_local = datetime(
            target_date.year,
            target_date.month,
            target_date.day,
            hour,
            minute,
            0,
            tzinfo=tz,
        )
        if candidate_local <= now_local:
            continue
        candidate_utc = candidate_local.astimezone(timezone.utc)
        date_key = target_date.isoformat()
        events.append(
            ScheduleTimelineEvent(
                event_id=f"up_{sched.id}_{date_key}",
                schedule_id=sched.id,
                schedule_name=sched.name,
                batch_id=None,
                scheduled_at=candidate_utc.isoformat(),
                date_key=date_key,
                run_time=f"{hour:02d}:{minute:02d}",
                status="upcoming",
                platforms=list(sched.platforms or []),
                question_count=matched_count,
                completed_count=0,
                total_count=matched_count * len(sched.platforms or []),
                p0_count=0,
                is_past=False,
            )
        )
    return events


def get_schedule_dashboard(
    db: Session,
    current: CurrentUser,
    project_id: str,
) -> ScheduleDashboardResponse:
    project = _get_project(db, current, project_id)
    settings = get_settings()
    now_utc = utc_now()
    sh_tz = resolve_timezone("Asia/Shanghai")
    today_date_key = now_utc.astimezone(sh_tz).date().isoformat()
    since_7d = now_utc - timedelta(days=7)
    since_3d = now_utc - timedelta(days=3)

    # 1. Schedules
    schedules = list(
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
    sched_name_map = {s.id: s.name for s in schedules}
    running_plans = sum(1 for s in schedules if s.is_enabled)
    paused_plans = len(schedules) - running_plans

    # 2. Recent batches (load last 40 for logs, timeline, and 7d KPI)
    batches = list(
        db.scalars(
            select(GeoMonitorBatch)
            .where(
                GeoMonitorBatch.org_id == current.org_id,
                GeoMonitorBatch.project_id == project.id,
            )
            .order_by(GeoMonitorBatch.created_at.desc())
            .limit(40)
        ).all()
    )
    batch_ids = [b.id for b in batches]

    # Per-batch observation stats (valid, failed, mentioned, p0, p0_question_ids)
    obs_by_batch: dict[str, dict] = {}
    if batch_ids:
        obs_rows = db.execute(
            select(
                GeoObservation.batch_id,
                GeoObservation.status,
                GeoObservation.mentioned,
                GeoObservation.risk_level,
                GeoObservation.question_id,
            ).where(
                GeoObservation.org_id == current.org_id,
                GeoObservation.batch_id.in_(batch_ids),
            )
        ).all()
        for bid, obs_status, mentioned, risk_level, qid in obs_rows:
            st = obs_by_batch.setdefault(
                bid,
                {"ok": 0, "failed": 0, "mentioned": 0, "p0": 0, "p0_qids": []},
            )
            if obs_status == "ok":
                st["ok"] += 1
                if mentioned:
                    st["mentioned"] += 1
                if risk_level == "p0":
                    st["p0"] += 1
                    if qid and qid not in st["p0_qids"]:
                        st["p0_qids"].append(qid)
            else:
                st["failed"] += 1

    # 3. 7-day KPI aggregation
    recent_7d_batches = 0
    recent_7d_valid = 0
    recent_7d_failed = 0
    recent_7d_p0 = 0
    for b in batches:
        created = _aware_utc(b.created_at)
        if created is not None and created >= since_7d:
            recent_7d_batches += 1
            st = obs_by_batch.get(b.id)
            if st:
                recent_7d_valid += st["ok"]
                recent_7d_failed += st["failed"]
                recent_7d_p0 += st["p0"]
            else:
                recent_7d_valid += b.valid_count or 0
                recent_7d_failed += b.failed_count or 0

    total_7d_probes = recent_7d_valid + recent_7d_failed
    success_rate = (
        round((recent_7d_valid / total_7d_probes) * 100, 1) if total_7d_probes > 0 else None
    )

    org = db.get(Organization, current.org_id)
    monthly_quota = org.monthly_probe_quota if org else 3000
    monthly_used = org.monthly_probe_used if org else 0
    remaining_quota = max(0, monthly_quota - monthly_used)

    kpi = ScheduleDashboardKpi(
        running_plans=running_plans,
        total_plans=len(schedules),
        paused_plans=paused_plans,
        recent_7d_batches=recent_7d_batches,
        recent_7d_valid_probes=recent_7d_valid,
        recent_7d_failed_probes=recent_7d_failed,
        success_rate=success_rate,
        pending_anomalies=recent_7d_p0 + recent_7d_failed,
        recent_7d_p0_count=recent_7d_p0,
        monthly_probe_quota=monthly_quota,
        monthly_probe_used=monthly_used,
        remaining_quota=remaining_quota,
    )

    # 4. Timeline events: past 3d / active real batches + next 10d projected schedule triggers
    timeline_events: list[ScheduleTimelineEvent] = []
    for b in batches:
        created = _aware_utc(b.created_at)
        is_active = b.status in ("queued", "running", "cancelling")
        if not is_active and (created is None or created < since_3d):
            continue
        local_dt = (created or now_utc).astimezone(sh_tz)
        st = obs_by_batch.get(b.id, {"ok": b.valid_count or 0, "failed": b.failed_count or 0, "p0": 0})
        sched_name = (
            sched_name_map.get(b.schedule_id)
            if b.schedule_id
            else ("C 端人工导入" if b.capture_mode == "manual_app" else "手动发起监测")
        ) or "定时巡检批次"
        completed_cnt = (b.valid_count or 0) + (b.failed_count or 0)
        timeline_events.append(
            ScheduleTimelineEvent(
                event_id=f"batch_{b.id}",
                schedule_id=b.schedule_id,
                schedule_name=sched_name,
                batch_id=b.id,
                scheduled_at=(created or now_utc).isoformat(),
                date_key=local_dt.date().isoformat(),
                run_time=local_dt.strftime("%H:%M"),
                status=b.status,
                platforms=list(b.platforms or []),
                question_count=b.total_count or 0,
                completed_count=completed_cnt,
                total_count=b.total_count or completed_cnt,
                p0_count=st["p0"],
                is_past=not is_active,
            )
        )

    for s in schedules:
        matched_qs = resolve_schedule_questions(
            db,
            org_id=current.org_id,
            project_id=project.id,
            question_scope=s.question_scope,
            service_lines=s.service_lines,
            intents=s.intents,
            source_batches=s.source_batches,
        )
        timeline_events.extend(
            _project_upcoming_occurrences(
                s,
                matched_count=len(matched_qs),
                now_utc=now_utc,
                horizon_days=10,
            )
        )

    # Sort: running/queued first, then chronological by scheduled_at
    def _timeline_sort_key(ev: ScheduleTimelineEvent):
        active_rank = 0 if ev.status in ("running", "queued", "cancelling") else 1
        return (active_rank, ev.scheduled_at)

    timeline_events.sort(key=_timeline_sort_key)

    # 5. Coverage
    active_canonical = (
        db.scalar(
            select(func.count(GeoQuestion.id)).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.is_active.is_(True),
                GeoQuestion.is_canonical.is_(True),
            )
        )
        or 0
    )
    benchmark_cnt = (
        db.scalar(
            select(func.count(GeoQuestion.id)).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.is_active.is_(True),
                GeoQuestion.is_canonical.is_(True),
                GeoQuestion.pool == "benchmark",
            )
        )
        or 0
    )
    platform_infos = available_probe_platforms()
    configured_platforms = sum(1 for p in platform_infos if p.get("configured"))
    approved_kb, expiring_kb, expired_kb = _project_kb_expiry_summary(
        db, current.org_id, project.id, now_utc
    )
    comp_cnt = len(project.competitors or [])

    coverage = ScheduleCoverageInfo(
        project_name=project.name,
        brand_name=project.brand_name,
        active_canonical_questions=int(active_canonical),
        benchmark_questions=int(benchmark_cnt),
        competitor_count=comp_cnt,
        monitored_entities=1 + comp_cnt,
        configured_platforms=configured_platforms,
        total_platforms=len(platform_infos),
        platforms=platform_infos,
        dimensions=list(DEFAULT_DIMENSIONS),
        expiring_kb_count=expiring_kb,
        expired_kb_count=expired_kb,
    )

    # 6. Transparent Link Health (API success 50% + Platform readiness 30% + Guardrail/Alert readiness 20%)
    platform_score = (
        round((configured_platforms / len(platform_infos)) * 100, 1) if platform_infos else 0.0
    )
    has_webhook = bool((settings.alert_webhook_url or "").strip()) or any(
        bool((s.p0_alert_webhook or "").strip()) for s in schedules
    )
    guardrail_parts = (50.0 if approved_kb > 0 else 0.0) + (50.0 if has_webhook else 0.0)
    guardrail_detail_parts: list[str] = []
    guardrail_detail_parts.append(f"已审事实 {approved_kb} 份" if approved_kb > 0 else "待审核权威事实")
    guardrail_detail_parts.append("Webhook 已配置" if has_webhook else "未配群告警 Webhook")

    dimensions = [
        ScheduleHealthDimension(
            key="api_success",
            label="接口采样成功率",
            weight_pct=50,
            score=success_rate,
            detail=(
                f"近 7 天有效 {recent_7d_valid} / {total_7d_probes} 次"
                if total_7d_probes > 0
                else "近 7 天暂无执行样本"
            ),
        ),
        ScheduleHealthDimension(
            key="platform_readiness",
            label="平台 Key 就绪度",
            weight_pct=30,
            score=platform_score,
            detail=f"已配 {configured_platforms} / {len(platform_infos)} 个平台",
        ),
        ScheduleHealthDimension(
            key="guardrail_alert",
            label="告警与事实底座",
            weight_pct=20,
            score=guardrail_parts,
            detail=" · ".join(guardrail_detail_parts),
        ),
    ]

    if total_7d_probes == 0 and len(schedules) == 0:
        overall_score = None
        status_label = "待配置"
    else:
        weighted_sum = 0.0
        weight_total = 0
        for dim in dimensions:
            if dim.score is not None:
                weighted_sum += dim.score * dim.weight_pct
                weight_total += dim.weight_pct
        overall_score = round(weighted_sum / weight_total, 1) if weight_total > 0 else None
        if overall_score is None:
            status_label = "待评估"
        elif overall_score >= 85:
            status_label = "运行良好"
        elif overall_score >= 60:
            status_label = "需关注"
        else:
            status_label = "链路告警"

    health = ScheduleHealthInfo(
        overall_score=overall_score,
        status_label=status_label,
        dimensions=dimensions,
    )

    # 7. Recent Execution Logs (latest 12 batches with duration & mention_delta_pp)
    recent_slice = batches[:12]
    # Compute chronological mention_rate for delta calculation
    rates_by_batch: dict[str, float | None] = {}
    for b in batches:
        st = obs_by_batch.get(b.id)
        if st and st["ok"] > 0:
            rates_by_batch[b.id] = round((st["mentioned"] / st["ok"]) * 100, 1)
        else:
            rates_by_batch[b.id] = None

    valid_rate_order = [
        (b.id, rates_by_batch[b.id])
        for b in reversed(batches)
        if rates_by_batch.get(b.id) is not None
    ]
    prev_rate_map: dict[str, float | None] = {}
    for idx, (bid, _rate) in enumerate(valid_rate_order):
        prev_rate_map[bid] = valid_rate_order[idx - 1][1] if idx > 0 else None

    recent_logs: list[ScheduleExecutionLogItem] = []
    for b in recent_slice:
        created = _aware_utc(b.created_at)
        finished = _aware_utc(b.finished_at)
        duration = (
            max(0, int((finished - created).total_seconds()))
            if created is not None and finished is not None
            else None
        )
        st = obs_by_batch.get(b.id, {"ok": b.valid_count or 0, "failed": b.failed_count or 0, "p0": 0, "p0_qids": []})
        m_rate = rates_by_batch.get(b.id)
        prev_rate = prev_rate_map.get(b.id)
        delta_pp = (
            round(m_rate - prev_rate, 1) if m_rate is not None and prev_rate is not None else None
        )
        sched_name = (
            sched_name_map.get(b.schedule_id)
            if b.schedule_id
            else ("C 端人工导入" if b.capture_mode == "manual_app" else "手动在线监测")
        ) or "定时巡检任务"
        recent_logs.append(
            ScheduleExecutionLogItem(
                batch_id=b.id,
                schedule_id=b.schedule_id,
                schedule_name=sched_name,
                trigger_source=b.trigger_source or "manual",
                status=b.status,
                created_at=(created or now_utc).isoformat(),
                finished_at=finished.isoformat() if finished else None,
                duration_seconds=duration,
                total_count=b.total_count or 0,
                valid_count=b.valid_count or 0,
                failed_count=b.failed_count or 0,
                p0_count=st["p0"],
                p0_question_ids=list(st["p0_qids"]),
                mention_rate=m_rate,
                mention_delta_pp=delta_pp,
            )
        )

    return ScheduleDashboardResponse(
        scheduler_enabled=bool(settings.monitor_scheduler_enabled),
        poll_seconds=int(settings.monitor_scheduler_poll_seconds),
        today_date_key=today_date_key,
        kpi=kpi,
        timeline_events=timeline_events,
        coverage=coverage,
        health=health,
        recent_logs=recent_logs,
    )
