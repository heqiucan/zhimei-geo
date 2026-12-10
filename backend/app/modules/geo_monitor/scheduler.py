"""Lightweight in-process monitor scheduler & rate-limited async batch probe executor (A-line).

No Celery/Redis required:
- Runs an asyncio polling loop inside FastAPI lifespan (default every 60s) to claim due schedules.
- Uses asyncio.Semaphore + asyncio.to_thread to execute 50-200+ probes concurrently at a safe rate.
- Opens short, isolated SQLAlchemy sessions per step (never sharing HTTP request sessions).
- Enforces strict business invariants:
  * Failed observations never enter visibility denominators and never consume monthly_probe_used.
  * Only status == "ok" observations deduct Organization.monthly_probe_used.
  * geo_observations and sys_audit_logs remain strictly append-only.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.config import get_settings
from backend.app.core.database import get_session_factory, utc_now
from backend.app.core.models import (
    GeoMonitorBatch,
    GeoMonitorSchedule,
    GeoObservation,
    GeoProbeJob,
    GeoProject,
    GeoQuestion,
    Organization,
)
from backend.app.infra.probes.parser import analyze_answer
from backend.app.modules.geo_monitor.alerts import send_p0_alert_webhook
from backend.app.modules.geo_monitor.fact_check import build_fast_fact_reviewer, load_approved_project_facts
from backend.app.modules.geo_monitor.job_queue import (
    DEFAULT_LEASE_SECONDS,
    DEFAULT_PER_PLATFORM_INFLIGHT,
    cancel_batch_jobs,
    claim_next_jobs,
    complete_job_result,
    count_pending_batch_jobs,
    enqueue_batch_jobs,
    heartbeat_job,
    make_worker_id,
    reclaim_expired_leases,
)

logger = logging.getLogger(__name__)

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_BEIJING_TZ = timezone(timedelta(hours=8))


def resolve_timezone(tz_name: str = "Asia/Shanghai"):
    name = (tz_name or "Asia/Shanghai").strip()
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        if name.upper() == "UTC":
            return timezone.utc
        # China standard time has no DST; UTC+8 fallback keeps Windows without tzdata deterministic.
        return _BEIJING_TZ


def parse_run_time(run_time: str) -> tuple[int, int]:
    cleaned = (run_time or "").strip()
    match = _TIME_RE.match(cleaned)
    if not match:
        raise ValueError("触发时间必须为 24 小时制 HH:MM 格式（例如 09:00）。")
    return int(match.group(1)), int(match.group(2))


def normalize_weekdays(frequency_type: str, weekdays: list[int] | None) -> list[int]:
    if frequency_type != "weekly":
        return []
    cleaned = sorted({int(d) for d in (weekdays or []) if 1 <= int(d) <= 7})
    if not cleaned:
        raise ValueError("每周定时巡检请至少选择一个执行星期（周一至周日）。")
    return cleaned


def compute_next_run_at(
    *,
    frequency_type: str,
    weekdays: list[int] | None,
    run_time: str,
    tz_name: str = "Asia/Shanghai",
    is_enabled: bool = True,
    is_archived: bool = False,
    after: datetime | None = None,
) -> datetime | None:
    """Compute the next UTC trigger timestamp, or None if disabled/archived/event-driven."""
    if not is_enabled or is_archived or frequency_type == "post_publish":
        return None

    hour, minute = parse_run_time(run_time)
    tz = resolve_timezone(tz_name)
    now_utc = after or utc_now()
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    now_local = now_utc.astimezone(tz)

    if frequency_type == "daily":
        candidate = datetime(
            now_local.year,
            now_local.month,
            now_local.day,
            hour,
            minute,
            0,
            tzinfo=tz,
        )
        if candidate <= now_local:
            candidate += timedelta(days=1)
        return candidate.astimezone(timezone.utc)

    if frequency_type == "weekly":
        valid_days = set(normalize_weekdays("weekly", weekdays))
        for offset in range(0, 8):
            target_date = now_local.date() + timedelta(days=offset)
            if target_date.isoweekday() not in valid_days:
                continue
            candidate = datetime(
                target_date.year,
                target_date.month,
                target_date.day,
                hour,
                minute,
                0,
                tzinfo=tz,
            )
            if candidate > now_local:
                return candidate.astimezone(timezone.utc)

    return None


def resolve_schedule_questions(
    db: Session,
    *,
    org_id: str,
    project_id: str,
    question_scope: str,
    service_lines: list[str] | None = None,
    intents: list[str] | None = None,
    source_batches: list[str] | None = None,
) -> list[GeoQuestion]:
    stmt = (
        select(GeoQuestion)
        .where(
            GeoQuestion.org_id == org_id,
            GeoQuestion.project_id == project_id,
            GeoQuestion.is_active.is_(True),
            GeoQuestion.is_canonical.is_(True),
        )
        .order_by(GeoQuestion.created_at.desc())
    )
    if question_scope == "high_priority":
        stmt = stmt.where(GeoQuestion.priority == "high")
    elif question_scope == "benchmark":
        stmt = stmt.where(GeoQuestion.pool == "benchmark")
    elif question_scope == "service_line":
        picked = [s.strip() for s in (service_lines or []) if s and s.strip()]
        if picked:
            stmt = stmt.where(GeoQuestion.service_line.in_(picked))
    elif question_scope == "intent":
        picked = [s.strip() for s in (intents or []) if s and s.strip()]
        if picked:
            stmt = stmt.where(GeoQuestion.intent.in_(picked))
    elif question_scope == "source_batch":
        picked = [s.strip() for s in (source_batches or []) if s and s.strip()]
        if picked:
            stmt = stmt.where(GeoQuestion.source_batch.in_(picked))
    return list(db.scalars(stmt).all())


def _call_platform_probe(*, platform_id: str, question_text: str, city: str):
    """Dynamic lookup via geo_monitor.service so monkeypatch in tests applies uniformly."""
    from backend.app.modules.geo_monitor import service as monitor_service

    return monitor_service.run_platform_probe(
        platform_id=platform_id,
        question_text=question_text,
        city=city,
    )


def _call_webhook_sender(**kwargs) -> dict:
    """Dynamic lookup so tests can monkeypatch alerts.send_p0_alert_webhook."""
    from backend.app.modules.geo_monitor import alerts as monitor_alerts

    return monitor_alerts.send_p0_alert_webhook(**kwargs)


class MonitorRuntime:
    """Manages the rate-limited async batch probe executor and periodic schedule poller."""

    def __init__(
        self,
        *,
        poll_seconds: int | None = None,
        probe_concurrency: int | None = None,
        max_concurrent_batches: int | None = None,
        scheduler_enabled: bool | None = None,
    ) -> None:
        settings = get_settings()
        self.poll_seconds = max(5, poll_seconds or settings.monitor_scheduler_poll_seconds)
        self.probe_concurrency = max(1, min(10, probe_concurrency or settings.monitor_probe_concurrency))
        self.max_concurrent_batches = max(
            1, min(5, max_concurrent_batches or settings.monitor_max_concurrent_batches)
        )
        self.scheduler_enabled = (
            settings.monitor_scheduler_enabled if scheduler_enabled is None else scheduler_enabled
        )

        self._loop: asyncio.AbstractEventLoop | None = None
        self._batch_sem: asyncio.Semaphore | None = None
        self._tasks: dict[str, asyncio.Task] = {}
        self._cancelled_batches: set[str] = set()
        self._poller_task: asyncio.Task | None = None
        self._stop_event: asyncio.Event | None = None
        self._last_expiry_check_at: datetime | None = None
        self.worker_id: str = make_worker_id()

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._batch_sem = asyncio.Semaphore(self.max_concurrent_batches)
        self._stop_event = asyncio.Event()
        resumable = await asyncio.to_thread(self._recover_and_find_resumable_batches)
        for batch_id in resumable:
            self._create_batch_task(batch_id)
        if self.scheduler_enabled:
            self._poller_task = asyncio.create_task(self._poll_loop(), name="geo-monitor-schedule-poller")

    async def stop(self, wait_timeout: float = 10.0) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._poller_task is not None and not self._poller_task.done():
            self._poller_task.cancel()
            try:
                await self._poller_task
            except asyncio.CancelledError:
                pass
            self._poller_task = None

        pending = [t for t in self._tasks.values() if not t.done()]
        if pending:
            done, still_pending = await asyncio.wait(pending, timeout=wait_timeout)
            for task in still_pending:
                task.cancel()
            if still_pending:
                await asyncio.gather(*still_pending, return_exceptions=True)
        self._tasks.clear()
        self._loop = None

    def recover_interrupted_batches(self) -> int:
        """Converge stale queued/running/cancelling batches and reclaim expired DB job leases."""
        count, _resumable = self._recover_interrupted_batches_detail()
        return count

    def _recover_and_find_resumable_batches(self) -> list[str]:
        _count, resumable = self._recover_interrupted_batches_detail()
        return resumable

    def _recover_interrupted_batches_detail(self) -> tuple[int, list[str]]:
        session = get_session_factory()()
        try:
            reclaim_info = reclaim_expired_leases(session)
            stale = list(
                session.scalars(
                    select(GeoMonitorBatch).where(
                        GeoMonitorBatch.status.in_(("queued", "running", "cancelling"))
                    )
                ).all()
            )
            if not stale:
                if reclaim_info["requeued"] or reclaim_info["failed_max_attempts"] or reclaim_info["completed_already_persisted"]:
                    session.commit()
                return 0, []

            now = utc_now()
            resumable_batch_ids: list[str] = []
            handled = 0
            for batch in stale:
                if batch.status == "cancelling":
                    cancel_batch_jobs(session, batch_id=batch.id, now=now)
                    batch.status = "cancelled"
                    batch.finished_at = now
                    if batch.schedule_id:
                        sched = session.get(GeoMonitorSchedule, batch.schedule_id)
                        if sched and sched.last_batch_id == batch.id:
                            sched.last_status = "cancelled"
                            sched.last_error = ""
                    handled += 1
                    continue

                pending_jobs = count_pending_batch_jobs(session, batch_id=batch.id)
                if pending_jobs > 0:
                    # Persistent PG jobs remain -> re-queue cleanly for automatic resumption!
                    batch.status = "queued"
                    resumable_batch_ids.append(batch.id)
                    handled += 1
                    continue

                batch.status = "partial_failed"
                batch.finished_at = now
                if batch.schedule_id:
                    sched = session.get(GeoMonitorSchedule, batch.schedule_id)
                    if sched and sched.last_batch_id == batch.id:
                        sched.last_status = "partial_failed"
                        sched.last_error = "服务重启，未完成批次已自动收敛"
                handled += 1

            session.commit()
            return handled, resumable_batch_ids
        except Exception:
            session.rollback()
            logger.exception("Failed to recover interrupted monitor batches on startup")
            return 0, []
        finally:
            session.close()

    def submit_batch(self, batch_id: str) -> None:
        """Schedule a batch for rate-limited background execution on the running event loop."""
        self._submit_coro(batch_id, lambda: self.execute_batch(batch_id))

    def submit_batch_retry(self, batch_id: str, retry_jobs: list[dict[str, str]]) -> None:
        """Schedule async retry of failed observations in an existing batch (append-only)."""
        self._submit_coro(batch_id, lambda: self.execute_batch(batch_id, retry_jobs=retry_jobs))

    def _submit_coro(self, batch_id: str, coro_factory) -> None:
        try:
            running_loop = asyncio.get_running_loop()
            self._loop = running_loop
            self._create_batch_task(batch_id, coro_factory)
            return
        except RuntimeError:
            pass

        if self._loop is not None and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._create_batch_task, batch_id, coro_factory)
        else:
            # Fallback for isolated direct-function calls without a running ASGI lifespan.
            asyncio.run(coro_factory())

    def _create_batch_task(self, batch_id: str, coro_factory=None) -> None:
        existing = self._tasks.get(batch_id)
        if existing is not None and not existing.done():
            return
        factory = coro_factory or (lambda: self.execute_batch(batch_id))
        task = asyncio.create_task(factory(), name=f"geo-monitor-batch-{batch_id}")
        self._tasks[batch_id] = task

        def _cleanup(_t: asyncio.Task) -> None:
            self._tasks.pop(batch_id, None)
            self._cancelled_batches.discard(batch_id)

        task.add_done_callback(_cleanup)

    def request_cancel(self, batch_id: str) -> None:
        self._cancelled_batches.add(batch_id)

    def _is_batch_cancelled_in_db(self, batch_id: str) -> bool:
        """Check cross-process DB cancellation flag so any worker stops promptly."""
        session = get_session_factory()()
        try:
            status_val = session.scalar(
                select(GeoMonitorBatch.status).where(GeoMonitorBatch.id == batch_id)
            )
            return status_val in ("cancelling", "cancelled")
        finally:
            session.close()

    async def wait_for_batch(self, batch_id: str, timeout: float = 15.0) -> None:
        task = self._tasks.get(batch_id)
        if task is not None and not task.done():
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)

    async def _poll_loop(self) -> None:
        assert self._stop_event is not None
        # Brief initial delay avoids startup contention while still catching due runs promptly.
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=min(3, self.poll_seconds))
            return
        except asyncio.TimeoutError:
            pass

        while not self._stop_event.is_set():
            try:
                reclaimed_batches = await asyncio.to_thread(self._tick_reclaim_leases)
                for batch_id in reclaimed_batches:
                    self._create_batch_task(batch_id)
                batch_ids = await asyncio.to_thread(self.tick_due_schedules, None, False)
                for batch_id in batch_ids:
                    self._create_batch_task(batch_id)
                now_utc = utc_now()
                if (
                    self._last_expiry_check_at is None
                    or (now_utc - self._last_expiry_check_at).total_seconds() >= 3600
                ):
                    self._last_expiry_check_at = now_utc
                    await asyncio.to_thread(self.tick_expiring_credentials)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Monitor schedule poller tick failed")

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_seconds)
            except asyncio.TimeoutError:
                continue

    def _tick_reclaim_leases(self) -> list[str]:
        session = get_session_factory()()
        try:
            info = reclaim_expired_leases(session)
            if info["requeued"] or info["failed_max_attempts"] or info["completed_already_persisted"]:
                session.commit()
                return [
                    bid
                    for bid in info["affected_batch_ids"]
                    if count_pending_batch_jobs(session, batch_id=bid) > 0
                ]
            return []
        except Exception:
            session.rollback()
            logger.exception("Expired lease reclamation tick failed")
            return []
        finally:
            session.close()

    def tick_expiring_credentials(self) -> dict:
        """Periodically scan approved credentials for expiring_soon/expired items and send alerts."""
        from backend.app.modules.knowledge.expiry_alerts import check_expiring_credentials_once

        session = get_session_factory()()
        try:
            return check_expiring_credentials_once(session)
        except Exception:
            session.rollback()
            logger.exception("Expiring credential alert check failed")
            return {"checked_sources": 0, "expiring_soon_count": 0, "expired_count": 0, "alerted_count": 0, "webhook_sent": False}
        finally:
            session.close()

    def tick_due_schedules(
        self,
        now: datetime | None = None,
        dispatch: bool = True,
    ) -> list[str]:
        """Claim all due enabled schedules, advance next_run_at, and enqueue real batches."""
        check_now = now or utc_now()
        if check_now.tzinfo is None:
            check_now = check_now.replace(tzinfo=timezone.utc)

        created_batch_ids: list[str] = []
        session = get_session_factory()()
        try:
            stmt = (
                select(GeoMonitorSchedule)
                .where(
                    GeoMonitorSchedule.is_enabled.is_(True),
                    GeoMonitorSchedule.is_archived.is_(False),
                    GeoMonitorSchedule.frequency_type.in_(("daily", "weekly")),
                    GeoMonitorSchedule.next_run_at.is_not(None),
                    GeoMonitorSchedule.next_run_at <= check_now,
                )
                .order_by(GeoMonitorSchedule.next_run_at.asc())
            )
            bind = session.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update(skip_locked=True)

            due_schedules = list(session.scalars(stmt).all())
            if not due_schedules:
                return []

            for sched in due_schedules:
                # Immediately advance next_run_at inside the claim transaction to prevent duplicate triggers.
                sched.next_run_at = compute_next_run_at(
                    frequency_type=sched.frequency_type,
                    weekdays=sched.weekdays,
                    run_time=sched.run_time,
                    tz_name=sched.timezone,
                    is_enabled=sched.is_enabled,
                    is_archived=sched.is_archived,
                    after=check_now,
                )

                active_batch = session.scalar(
                    select(GeoMonitorBatch.id).where(
                        GeoMonitorBatch.org_id == sched.org_id,
                        GeoMonitorBatch.schedule_id == sched.id,
                        GeoMonitorBatch.status.in_(("queued", "running", "cancelling")),
                    )
                )
                if active_batch is not None:
                    record_audit(
                        session,
                        org_id=sched.org_id,
                        actor_user_id=None,
                        action="geo_schedule.skipped_running",
                        target_type="geo_monitor_schedule",
                        target_id=sched.id,
                        detail={"active_batch_id": active_batch},
                    )
                    continue

                questions = resolve_schedule_questions(
                    session,
                    org_id=sched.org_id,
                    project_id=sched.project_id,
                    question_scope=sched.question_scope,
                    service_lines=sched.service_lines,
                    intents=sched.intents,
                    source_batches=sched.source_batches,
                )
                platforms = list(sched.platforms or [])
                if not questions or not platforms:
                    sched.last_run_at = check_now
                    sched.last_status = "skipped_empty"
                    sched.last_error = "当前题集范围内无启用监测问题或未配置平台"
                    record_audit(
                        session,
                        org_id=sched.org_id,
                        actor_user_id=None,
                        action="geo_schedule.skipped_empty",
                        target_type="geo_monitor_schedule",
                        target_id=sched.id,
                        detail={"question_count": len(questions), "platforms": platforms},
                    )
                    continue

                planned = len(questions) * len(platforms)
                org = session.get(Organization, sched.org_id)
                if org is None or org.status != "active":
                    sched.last_run_at = check_now
                    sched.last_status = "failed"
                    sched.last_error = "所属企业空间不可用"
                    continue
                if org.monthly_probe_used + planned > org.monthly_probe_quota:
                    remaining = max(0, org.monthly_probe_quota - org.monthly_probe_used)
                    sched.last_run_at = check_now
                    sched.last_status = "skipped_quota"
                    sched.last_error = f"本月剩余监测额度不足（需 {planned} 条，剩余 {remaining} 条）"
                    record_audit(
                        session,
                        org_id=sched.org_id,
                        actor_user_id=None,
                        action="geo_schedule.skipped_quota",
                        target_type="geo_monitor_schedule",
                        target_id=sched.id,
                        detail={"planned": planned, "remaining": remaining},
                    )
                    continue

                batch = GeoMonitorBatch(
                    org_id=sched.org_id,
                    project_id=sched.project_id,
                    capture_mode="api_auto",
                    platforms=platforms,
                    question_snapshot=[
                        {"id": q.id, "text": q.text, "intent": q.intent, "city": q.city} for q in questions
                    ],
                    status="queued",
                    total_count=planned,
                    valid_count=0,
                    failed_count=0,
                    schedule_id=sched.id,
                    trigger_source="schedule_auto",
                    created_by=sched.created_by,
                )
                session.add(batch)
                session.flush()
                enqueue_batch_jobs(
                    session,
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

                sched.last_run_at = check_now
                sched.last_batch_id = batch.id
                sched.last_status = "queued"
                sched.last_error = ""

                record_audit(
                    session,
                    org_id=sched.org_id,
                    actor_user_id=None,
                    action="geo_schedule.triggered_auto",
                    target_type="geo_monitor_schedule",
                    target_id=sched.id,
                    detail={"batch_id": batch.id, "planned": planned, "platforms": platforms},
                )
                created_batch_ids.append(batch.id)

            session.commit()
        except Exception:
            session.rollback()
            logger.exception("Error while claiming due monitor schedules")
            return []
        finally:
            session.close()

        if dispatch:
            for batch_id in created_batch_ids:
                self.submit_batch(batch_id)
        return created_batch_ids

    async def execute_batch(
        self,
        batch_id: str,
        *,
        retry_jobs: list[dict[str, str]] | None = None,
    ) -> None:
        if self._batch_sem is None:
            self._batch_sem = asyncio.Semaphore(self.max_concurrent_batches)

        async with self._batch_sem:
            await self._run_batch_inner(batch_id, retry_jobs=retry_jobs)

    def _claim_single_batch_job(self, batch_id: str) -> tuple[dict | None, bool]:
        """Claim one job from PG persistent queue for `batch_id`; returns (job_dict, has_more_pending)."""
        session = get_session_factory()()
        try:
            claimed = claim_next_jobs(
                session,
                worker_id=self.worker_id,
                limit=1,
                batch_id=batch_id,
                lease_seconds=DEFAULT_LEASE_SECONDS,
                per_platform_inflight_limit=DEFAULT_PER_PLATFORM_INFLIGHT,
            )
            if claimed:
                j = claimed[0]
                payload = {
                    "job_id": j.id,
                    "question_id": j.question_id,
                    "question_text": j.question_text,
                    "city": j.city,
                    "platform_id": j.platform_id,
                    "retry_of": j.retry_of_obs_id,
                }
                session.commit()
                return payload, True
            has_queued = bool(
                session.scalar(
                    select(GeoProbeJob.id)
                    .where(
                        GeoProbeJob.batch_id == batch_id,
                        GeoProbeJob.status == "queued",
                    )
                    .limit(1)
                )
            )
            return None, has_queued
        finally:
            session.close()

    def _heartbeat_single_job(self, job_id: str) -> bool:
        session = get_session_factory()()
        try:
            ok = heartbeat_job(
                session,
                job_id=job_id,
                worker_id=self.worker_id,
                lease_seconds=DEFAULT_LEASE_SECONDS,
            )
            session.commit()
            return ok
        except Exception:
            session.rollback()
            return False
        finally:
            session.close()

    async def _run_batch_inner(
        self,
        batch_id: str,
        *,
        retry_jobs: list[dict[str, str]] | None = None,
    ) -> None:
        is_retry = retry_jobs is not None
        # Phase 1: Ensure persistent GeoProbeJob rows exist & mark batch running.
        job_meta = await asyncio.to_thread(self._prepare_batch, batch_id, retry_jobs)
        if job_meta is None:
            return

        total_jobs: int = job_meta["job_count"]
        approved_facts: list[dict] = job_meta["approved_facts"]
        worker_count = max(1, min(self.probe_concurrency, total_jobs))
        write_lock = asyncio.Lock()
        quota_exhausted = asyncio.Event()
        cancelled_event = asyncio.Event()
        if batch_id in self._cancelled_batches:
            cancelled_event.set()
        p0_samples: list[dict[str, str]] = []

        async def _keep_lease_alive(job_id: str, stop_hb: asyncio.Event) -> None:
            interval = max(10.0, DEFAULT_LEASE_SECONDS / 3.0)
            while not stop_hb.is_set():
                try:
                    await asyncio.wait_for(stop_hb.wait(), timeout=interval)
                    return
                except asyncio.TimeoutError:
                    await asyncio.to_thread(self._heartbeat_single_job, job_id)

        async def _consumer() -> None:
            while True:
                if (
                    batch_id in self._cancelled_batches
                    or cancelled_event.is_set()
                    or quota_exhausted.is_set()
                ):
                    return
                if await asyncio.to_thread(self._is_batch_cancelled_in_db, batch_id):
                    cancelled_event.set()
                    return

                job, has_queued = await asyncio.to_thread(self._claim_single_batch_job, batch_id)
                if job is None:
                    if not has_queued:
                        return
                    await asyncio.sleep(0.05)
                    continue

                stop_hb = asyncio.Event()
                hb_task = asyncio.create_task(_keep_lease_alive(job["job_id"], stop_hb))
                try:
                    res = await asyncio.to_thread(
                        _call_platform_probe,
                        platform_id=job["platform_id"],
                        question_text=job["question_text"],
                        city=job["city"],
                    )
                finally:
                    stop_hb.set()
                    hb_task.cancel()
                    try:
                        await hb_task
                    except asyncio.CancelledError:
                        pass

                async with write_lock:
                    outcome = await asyncio.to_thread(
                        self._persist_single_result,
                        batch_id=batch_id,
                        question_id=job["question_id"],
                        question_text=job["question_text"],
                        probe_result=res,
                        approved_facts=approved_facts,
                        is_retry=is_retry,
                        retry_of_obs_id=job.get("retry_of"),
                        job_id=job["job_id"],
                    )
                    if outcome.get("cancelled"):
                        cancelled_event.set()
                    if outcome.get("quota_exhausted"):
                        quota_exhausted.set()
                    if outcome.get("p0_sample"):
                        p0_samples.append(outcome["p0_sample"])

        try:
            await asyncio.gather(*(_consumer() for _ in range(worker_count)))
            summary = await asyncio.to_thread(
                self._finalize_batch,
                batch_id=batch_id,
                cancelled=(batch_id in self._cancelled_batches or cancelled_event.is_set()),
                quota_exhausted=quota_exhausted.is_set(),
                p0_count=len(p0_samples),
                is_retry=is_retry,
                retry_count=total_jobs if is_retry else 0,
            )
            if summary and p0_samples:
                await self._dispatch_p0_alert(summary=summary, p0_samples=p0_samples)
        except asyncio.CancelledError:
            await asyncio.to_thread(
                self._finalize_batch,
                batch_id=batch_id,
                cancelled=True,
                quota_exhausted=False,
                p0_count=len(p0_samples),
                is_retry=is_retry,
                retry_count=total_jobs if is_retry else 0,
            )
            raise
        except Exception as exc:
            logger.exception("Async batch %s failed unexpectedly", batch_id)
            await asyncio.to_thread(self._fail_batch, batch_id=batch_id, error_text=str(exc))

    def _prepare_batch(
        self,
        batch_id: str,
        retry_jobs: list[dict[str, str]] | None = None,
    ) -> dict | None:
        session = get_session_factory()()
        try:
            batch = session.get(GeoMonitorBatch, batch_id)
            if batch is None:
                return None
            if batch.status in ("cancelling", "cancelled") or batch_id in self._cancelled_batches:
                batch.status = "cancelled"
                batch.finished_at = utc_now()
                if batch.schedule_id:
                    sched = session.get(GeoMonitorSchedule, batch.schedule_id)
                    if sched:
                        sched.last_status = "cancelled"
                session.commit()
                return None

            project = session.get(GeoProject, batch.project_id)
            if project is None:
                batch.status = "partial_failed"
                batch.finished_at = utc_now()
                session.commit()
                return None

            approved_facts = load_approved_project_facts(
                session,
                org_id=batch.org_id,
                project_id=project.id,
            )

            if retry_jobs is not None:
                jobs = list(retry_jobs)
            else:
                snapshot = list(batch.question_snapshot or [])
                q_ids = [str(item.get("id")) for item in snapshot if isinstance(item, dict) and item.get("id")]
                q_cities: dict[str, str] = {}
                if q_ids:
                    for q in session.scalars(select(GeoQuestion).where(GeoQuestion.id.in_(q_ids))).all():
                        q_cities[q.id] = q.city or project.city or ""

                jobs = []
                for item in snapshot:
                    if not isinstance(item, dict) or not item.get("id"):
                        continue
                    qid = str(item["id"])
                    qtext = str(item.get("text") or "")
                    qcity = str(item.get("city") or q_cities.get(qid) or project.city or "")
                    for platform_id in batch.platforms or []:
                        jobs.append(
                            {
                                "question_id": qid,
                                "question_text": qtext,
                                "city": qcity,
                                "platform_id": str(platform_id),
                            }
                        )

            # Persist job rows idempotently in geo_probe_jobs (skips any already enqueued at HTTP submit time)
            enqueue_batch_jobs(session, batch=batch, jobs=jobs)
            pending_count = count_pending_batch_jobs(session, batch_id=batch.id)

            batch.status = "running"
            if batch.schedule_id:
                sched = session.get(GeoMonitorSchedule, batch.schedule_id)
                if sched is not None:
                    sched.last_status = "running"
                    sched.last_run_at = utc_now()
                    sched.last_batch_id = batch.id
                    sched.last_error = ""
            session.commit()
            return {"job_count": max(pending_count, len(jobs)), "approved_facts": approved_facts}
        finally:
            session.close()

    def _persist_single_result(
        self,
        *,
        batch_id: str,
        question_id: str,
        question_text: str,
        probe_result,
        approved_facts: list[dict] | None = None,
        is_retry: bool = False,
        retry_of_obs_id: str | None = None,
        job_id: str | None = None,
    ) -> dict:
        session = get_session_factory()()
        try:
            # Idempotency guard: if this persistent job already landed an observation, never write twice!
            if job_id:
                existing_job = session.get(GeoProbeJob, job_id)
                if existing_job is not None and existing_job.observation_id:
                    complete_job_result(
                        session,
                        job_id=job_id,
                        final_status="completed",
                        observation_id=existing_job.observation_id,
                    )
                    session.commit()
                    batch_now = session.get(GeoMonitorBatch, batch_id)
                    return {
                        "quota_exhausted": False,
                        "p0_sample": None,
                        "cancelled": bool(batch_now and batch_now.status in ("cancelling", "cancelled")),
                    }

            batch = session.get(GeoMonitorBatch, batch_id)
            if batch is None:
                return {}
            project = session.get(GeoProject, batch.project_id)
            org = session.get(Organization, batch.org_id)
            if project is None or org is None:
                return {}

            quota_exhausted = False
            effective_status = probe_result.status
            effective_error = probe_result.error_code
            effective_answer = probe_result.answer_text

            if effective_status == "ok":
                # Atomic conditional UPDATE prevents multi-worker / concurrent quota overspend.
                claim_res = session.execute(
                    update(Organization)
                    .where(
                        Organization.id == batch.org_id,
                        Organization.monthly_probe_used < Organization.monthly_probe_quota,
                    )
                    .values(monthly_probe_used=Organization.monthly_probe_used + 1)
                )
                if claim_res.rowcount == 0:
                    quota_exhausted = True
                    effective_status = "failed"
                    effective_error = "QUOTA_EXHAUSTED"
                    effective_answer = "本月企业监测额度已耗尽，本条样本未计入分母且未扣费。"

            p0_sample: dict[str, str] | None = None
            if effective_status == "ok":
                reviewer = build_fast_fact_reviewer(session, org_id=batch.org_id, project_id=project.id)
                parsed = analyze_answer(
                    project=project,
                    answer_text=effective_answer,
                    explicit_citations=[
                        (c["url"] if isinstance(c, dict) else c)
                        for c in (probe_result.citations or [])
                        if (isinstance(c, dict) and c.get("url")) or (isinstance(c, str) and c.strip())
                    ],
                    approved_facts=approved_facts,
                    llm_reviewer=reviewer,
                )
                batch.valid_count += 1
                if is_retry:
                    batch.failed_count = max(0, batch.failed_count - 1)
                if parsed["risk_level"] == "p0":
                    p0_sample = {
                        "question_id": question_id,
                        "question_text": question_text,
                        "platform": probe_result.platform,
                        "reason": parsed["inaccurate_reason"] or "命中 P0 资质误述信号",
                    }
            else:
                if not is_retry:
                    batch.failed_count += 1
                parsed = {
                    "mentioned": False,
                    "cited": False,
                    "official_cited": False,
                    "citations": [],
                    "brand_rank": None,
                    "competitors_found": [],
                    "competitor_ranks": {},
                    "matched_fact_ids": [],
                    "sentiment": "neutral",
                    "risk_level": "none",
                    "inaccurate_flag": False,
                    "inaccurate_reason": "",
                    "fact_check": {},
                }

            raw_payload = dict(probe_result.raw_payload or {})
            if retry_of_obs_id:
                raw_payload["retry_of"] = retry_of_obs_id
            if parsed.get("fact_check"):
                raw_payload["fact_check"] = parsed["fact_check"]
            if parsed.get("analysis_version"):
                raw_payload["analysis_version"] = parsed["analysis_version"]
            if parsed.get("mention_status"):
                raw_payload["mention_status"] = parsed["mention_status"]
            if parsed.get("mention_evidence"):
                raw_payload["mention_evidence"] = parsed["mention_evidence"]
            if "provider_cited" in parsed:
                raw_payload["provider_cited"] = bool(parsed["provider_cited"])
            if "inline_url_cited" in parsed:
                raw_payload["inline_url_cited"] = bool(parsed["inline_url_cited"])

            obs = GeoObservation(
                org_id=batch.org_id,
                batch_id=batch.id,
                question_id=question_id,
                platform=probe_result.platform,
                capture_mode="api_auto",
                model_version=probe_result.model_version,
                web_search_enabled=probe_result.web_search_enabled,
                status=effective_status,
                error_code=effective_error,
                answer_text=effective_answer,
                citations=parsed["citations"],
                mentioned=parsed["mentioned"],
                cited=parsed["cited"],
                official_cited=parsed["official_cited"],
                brand_rank=parsed["brand_rank"],
                competitors_found=parsed["competitors_found"],
                competitor_ranks=parsed["competitor_ranks"],
                matched_fact_ids=parsed["matched_fact_ids"],
                sentiment=parsed["sentiment"],
                risk_level=parsed["risk_level"],
                inaccurate_flag=parsed["inaccurate_flag"],
                inaccurate_reason=parsed["inaccurate_reason"],
                raw_payload=raw_payload,
            )
            session.add(obs)
            session.flush()
            if job_id:
                complete_job_result(
                    session,
                    job_id=job_id,
                    final_status="completed" if effective_status == "ok" else "failed",
                    observation_id=obs.id,
                    error_text=effective_error or "",
                )
            session.commit()
            return {
                "quota_exhausted": quota_exhausted,
                "p0_sample": p0_sample,
                "cancelled": batch.status in ("cancelling", "cancelled"),
            }
        finally:
            session.close()

    def _finalize_batch(
        self,
        *,
        batch_id: str,
        cancelled: bool,
        quota_exhausted: bool,
        p0_count: int,
        is_retry: bool = False,
        retry_count: int = 0,
    ) -> dict | None:
        session = get_session_factory()()
        try:
            batch = session.get(GeoMonitorBatch, batch_id)
            if batch is None:
                return None
            project = session.get(GeoProject, batch.project_id)
            sched = session.get(GeoMonitorSchedule, batch.schedule_id) if batch.schedule_id else None

            if cancelled or batch.status in ("cancelling", "cancelled"):
                final_status = "cancelled"
                cancel_batch_jobs(session, batch_id=batch.id)
            elif quota_exhausted or batch.failed_count > 0 or (batch.valid_count + batch.failed_count) < batch.total_count:
                final_status = "partial_failed"
                if quota_exhausted:
                    cancel_batch_jobs(session, batch_id=batch.id)
            else:
                final_status = "completed"

            batch.status = final_status
            batch.finished_at = utc_now()

            if sched is not None:
                sched.last_batch_id = batch.id
                sched.last_status = final_status
                sched.last_error = "执行中途月度监测额度已耗尽" if quota_exhausted else ""

            record_audit(
                session,
                org_id=batch.org_id,
                actor_user_id=batch.created_by if batch.trigger_source != "schedule_auto" else None,
                action="geo_monitor.batch_retry_completed" if is_retry else "geo_monitor.batch_executed",
                target_type="geo_monitor_batch",
                target_id=batch.id,
                detail={
                    "planned": batch.total_count,
                    "valid": batch.valid_count,
                    "failed": batch.failed_count,
                    "p0_count": p0_count,
                    "status": final_status,
                    "schedule_id": batch.schedule_id,
                    "trigger_source": batch.trigger_source,
                    **({"retry_count": retry_count} if is_retry else {}),
                },
            )
            session.commit()
            return {
                "org_id": batch.org_id,
                "batch_id": batch.id,
                "valid_count": batch.valid_count,
                "failed_count": batch.failed_count,
                "project_name": project.name if project else batch.project_id,
                "brand_name": project.brand_name if project else "",
                "schedule_id": sched.id if sched else None,
                "schedule_name": sched.name if sched else None,
                "p0_alert_enabled": sched.p0_alert_enabled if sched else bool(get_settings().alert_webhook_url),
                "schedule_webhook": sched.p0_alert_webhook if sched else "",
            }
        finally:
            session.close()

    def _fail_batch(self, *, batch_id: str, error_text: str) -> None:
        session = get_session_factory()()
        try:
            batch = session.get(GeoMonitorBatch, batch_id)
            if batch is None:
                return
            batch.status = "partial_failed"
            batch.finished_at = utc_now()
            if batch.schedule_id:
                sched = session.get(GeoMonitorSchedule, batch.schedule_id)
                if sched is not None:
                    sched.last_status = "failed"
                    sched.last_error = error_text[:300]
            record_audit(
                session,
                org_id=batch.org_id,
                actor_user_id=None,
                action="geo_monitor.batch_failed",
                target_type="geo_monitor_batch",
                target_id=batch.id,
                detail={"error": error_text[:300], "schedule_id": batch.schedule_id},
            )
            session.commit()
        finally:
            session.close()

    async def _dispatch_p0_alert(self, *, summary: dict, p0_samples: list[dict[str, str]]) -> None:
        if not summary.get("p0_alert_enabled"):
            return
        target_url = (summary.get("schedule_webhook") or "").strip() or get_settings().alert_webhook_url.strip()
        if not target_url:
            await asyncio.to_thread(
                self._record_alert_audit,
                org_id=summary["org_id"],
                action="geo_monitor.alert_skipped",
                target_id=summary["batch_id"],
                detail={
                    "reason": "webhook_not_configured",
                    "p0_count": len(p0_samples),
                    "schedule_id": summary.get("schedule_id"),
                },
            )
            return

        result = await asyncio.to_thread(
            _call_webhook_sender,
            url=target_url,
            project_name=summary["project_name"],
            brand_name=summary["brand_name"],
            schedule_name=summary.get("schedule_name"),
            batch_id=summary["batch_id"],
            valid_count=summary["valid_count"],
            failed_count=summary["failed_count"],
            p0_samples=p0_samples,
        )
        await asyncio.to_thread(
            self._record_alert_audit,
            org_id=summary["org_id"],
            action="geo_monitor.alert_sent" if result.get("sent") else "geo_monitor.alert_failed",
            target_id=summary["batch_id"],
            detail={
                "p0_count": len(p0_samples),
                "schedule_id": summary.get("schedule_id"),
                "status_code": result.get("status_code"),
                "webhook": result.get("masked_url", ""),
                "error": result.get("error", ""),
            },
        )

    @staticmethod
    def _record_alert_audit(*, org_id: str, action: str, target_id: str, detail: dict) -> None:
        session = get_session_factory()()
        try:
            record_audit(
                session,
                org_id=org_id,
                actor_user_id=None,
                action=action,
                target_type="geo_monitor_batch",
                target_id=target_id,
                detail=detail,
            )
            session.commit()
        finally:
            session.close()


_active_runtime: MonitorRuntime | None = None


def set_monitor_runtime(runtime: MonitorRuntime | None) -> None:
    global _active_runtime
    _active_runtime = runtime


def get_monitor_runtime() -> MonitorRuntime:
    global _active_runtime
    if _active_runtime is None:
        _active_runtime = MonitorRuntime()
    return _active_runtime
