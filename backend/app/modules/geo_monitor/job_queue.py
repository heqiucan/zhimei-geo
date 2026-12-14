"""PostgreSQL persistent probe job queue engine (A-line owned, Batch 3 - Module 1).

Uses native PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` (zero Redis/Celery needed):
- Idempotent job enqueue via unique `idempotency_key` (never duplicates jobs or observations).
- Lease + heartbeat + automatic expired-lease reclamation on worker crash/restart.
- Per-platform inflight concurrency cap so one slow platform cannot starve others.
- Honest observability: reclaimed jobs explicitly set `duplicate_call_risk = True` because
  external LLM API billing and local DB persistence cannot be made strictly atomic.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import os
import socket
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.app.core.database import utc_now
from backend.app.core.models import GeoMonitorBatch, GeoProbeJob, GeoProject
from backend.app.core.security import CurrentUser
from backend.app.modules.geo_monitor.schemas import ProbeJobItem, QueueStatusResponse

DEFAULT_LEASE_SECONDS = 90
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_PER_PLATFORM_INFLIGHT = 3
HONEST_QUEUE_BOUNDARY_NOTE = (
    "PG 持久化队列通过 SKIP LOCKED + 租约心跳 + 幂等键保证任务可恢复、结果不重复入库；"
    "外部大模型 API 计费与本地落库无法组成绝对跨系统原子操作，超时回收重试的样本会显式标记 duplicate_call_risk=true 以便核查。"
)


def make_worker_id() -> str:
    host = (socket.gethostname() or "host")[:24]
    return f"wrk-{host}-{os.getpid()}-{uuid.uuid4().hex[:6]}"


def _aware_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_postgres(db: Session) -> bool:
    bind = db.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


def build_job_idempotency_key(
    *,
    batch_id: str,
    question_id: str,
    platform_id: str,
    retry_of_obs_id: str | None = None,
) -> str:
    if retry_of_obs_id:
        return f"{batch_id}:{question_id}:{platform_id}:retry:{retry_of_obs_id}"[:140]
    return f"{batch_id}:{question_id}:{platform_id}:init"[:140]


def enqueue_batch_jobs(
    db: Session,
    *,
    batch: GeoMonitorBatch,
    jobs: list[dict[str, str]],
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    now: datetime | None = None,
) -> list[GeoProbeJob]:
    """Idempotently enqueue persistent GeoProbeJob rows for a batch."""
    if not jobs:
        return []
    ts = _aware_utc(now) or utc_now()

    prepared: list[tuple[str, dict[str, str]]] = []
    seen_local: set[str] = set()
    for job in jobs:
        qid = str(job["question_id"])
        pid = str(job["platform_id"])
        retry_of = job.get("retry_of") or None
        key = job.get("idempotency_key") or build_job_idempotency_key(
            batch_id=batch.id,
            question_id=qid,
            platform_id=pid,
            retry_of_obs_id=retry_of,
        )
        if key in seen_local:
            continue
        seen_local.add(key)
        prepared.append((key, job))

    keys = [k for k, _ in prepared]
    existing_keys = set(
        db.scalars(
            select(GeoProbeJob.idempotency_key).where(GeoProbeJob.idempotency_key.in_(keys))
        ).all()
    )

    created: list[GeoProbeJob] = []
    for key, job in prepared:
        if key in existing_keys:
            continue
        row = GeoProbeJob(
            org_id=batch.org_id,
            project_id=batch.project_id,
            batch_id=batch.id,
            question_id=str(job["question_id"]),
            platform_id=str(job["platform_id"]),
            idempotency_key=key,
            question_text=str(job["question_text"]),
            city=str(job.get("city") or ""),
            retry_of_obs_id=job.get("retry_of") or None,
            status="queued",
            attempt_count=0,
            max_attempts=max(1, max_attempts),
            available_at=ts,
            created_at=ts,
            updated_at=ts,
        )
        db.add(row)
        created.append(row)

    if created:
        db.flush()
    return created


def claim_next_jobs(
    db: Session,
    *,
    worker_id: str,
    limit: int = 1,
    batch_id: str | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    per_platform_inflight_limit: int = DEFAULT_PER_PLATFORM_INFLIGHT,
    now: datetime | None = None,
) -> list[GeoProbeJob]:
    """Claim up to `limit` ready jobs using PostgreSQL `FOR UPDATE SKIP LOCKED` & platform caps.

    Caller controls transaction commit so tests and workers can coordinate locks cleanly.
    """
    if limit <= 0:
        return []
    ts = _aware_utc(now) or utc_now()
    lease_until = ts + timedelta(seconds=max(5, lease_seconds))

    # Count active (unexpired) leased jobs per platform for fair rate limiting
    inflight_rows = db.execute(
        select(GeoProbeJob.platform_id, func.count(GeoProbeJob.id))
        .where(
            GeoProbeJob.status == "leased",
            GeoProbeJob.lease_expires_at.is_not(None),
            GeoProbeJob.lease_expires_at > ts,
        )
        .group_by(GeoProbeJob.platform_id)
    ).all()
    inflight_map: dict[str, int] = {str(p): int(c) for p, c in inflight_rows}
    use_pg_lock = _is_postgres(db)

    claimed: list[GeoProbeJob] = []
    claimed_ids: list[str] = []
    for _ in range(limit):
        saturated = [p for p, cnt in inflight_map.items() if cnt >= per_platform_inflight_limit]
        stmt = (
            select(GeoProbeJob)
            .where(
                GeoProbeJob.status == "queued",
                GeoProbeJob.available_at <= ts,
                GeoProbeJob.attempt_count < GeoProbeJob.max_attempts,
            )
            .order_by(GeoProbeJob.available_at.asc(), GeoProbeJob.created_at.asc(), GeoProbeJob.id.asc())
            .limit(1)
        )
        if batch_id:
            stmt = stmt.where(GeoProbeJob.batch_id == batch_id)
        if saturated:
            stmt = stmt.where(GeoProbeJob.platform_id.notin_(saturated))
        if claimed_ids:
            stmt = stmt.where(GeoProbeJob.id.notin_(claimed_ids))
        if use_pg_lock:
            stmt = stmt.with_for_update(skip_locked=True)

        job = db.scalar(stmt)
        if job is None:
            break

        job.status = "leased"
        job.leased_by = worker_id
        job.leased_at = ts
        job.heartbeat_at = ts
        job.lease_expires_at = lease_until
        job.attempt_count = int(job.attempt_count or 0) + 1
        job.updated_at = ts
        inflight_map[job.platform_id] = inflight_map.get(job.platform_id, 0) + 1
        claimed.append(job)
        claimed_ids.append(job.id)
        db.flush()

    return claimed


def heartbeat_job(
    db: Session,
    *,
    job_id: str,
    worker_id: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    now: datetime | None = None,
) -> bool:
    """Extend lease strictly if `worker_id` still owns this leased job."""
    ts = _aware_utc(now) or utc_now()
    new_expiry = ts + timedelta(seconds=max(5, lease_seconds))
    res = db.execute(
        update(GeoProbeJob)
        .where(
            GeoProbeJob.id == job_id,
            GeoProbeJob.status == "leased",
            GeoProbeJob.leased_by == worker_id,
        )
        .values(heartbeat_at=ts, lease_expires_at=new_expiry, updated_at=ts)
    )
    return bool(res.rowcount and res.rowcount > 0)


def reclaim_expired_leases(
    db: Session,
    *,
    now: datetime | None = None,
    retry_backoff_seconds: int = 5,
) -> dict:
    """Recover jobs stuck in `leased` past `lease_expires_at` after worker crashes."""
    ts = _aware_utc(now) or utc_now()
    stmt = (
        select(GeoProbeJob)
        .where(
            GeoProbeJob.status == "leased",
            GeoProbeJob.lease_expires_at.is_not(None),
            GeoProbeJob.lease_expires_at <= ts,
        )
        .order_by(GeoProbeJob.lease_expires_at.asc())
        .limit(200)
    )
    if _is_postgres(db):
        stmt = stmt.with_for_update(skip_locked=True)

    expired = list(db.scalars(stmt).all())
    requeued = 0
    failed_max = 0
    already_persisted = 0
    affected_batches: set[str] = set()

    for job in expired:
        affected_batches.add(job.batch_id)
        if job.observation_id:
            # Observation already landed before crash -> complete idempotently, never re-call API!
            job.status = "completed"
            job.leased_by = None
            job.lease_expires_at = None
            job.finished_at = ts
            job.updated_at = ts
            already_persisted += 1
            continue

        job.reclaimed_count = int(job.reclaimed_count or 0) + 1
        # Mark external double-billing risk explicitly whenever a timed-out job is recovered
        job.duplicate_call_risk = True
        job.leased_by = None
        job.leased_at = None
        job.lease_expires_at = None
        job.updated_at = ts

        if int(job.attempt_count or 0) < int(job.max_attempts or DEFAULT_MAX_ATTEMPTS):
            job.status = "queued"
            delay = max(1, retry_backoff_seconds) * job.reclaimed_count
            job.available_at = ts + timedelta(seconds=delay)
            job.last_error = f"LEASE_EXPIRED_RECLAIMED (attempt {job.attempt_count}/{job.max_attempts})"
            requeued += 1
        else:
            job.status = "failed"
            job.finished_at = ts
            job.last_error = f"LEASE_EXPIRED_MAX_ATTEMPTS ({job.attempt_count}/{job.max_attempts})"
            failed_max += 1

    if expired:
        db.flush()

    return {
        "requeued": requeued,
        "failed_max_attempts": failed_max,
        "completed_already_persisted": already_persisted,
        "affected_batch_ids": sorted(affected_batches),
    }


def complete_job_result(
    db: Session,
    *,
    job_id: str,
    final_status: str,
    observation_id: str | None = None,
    error_text: str = "",
    now: datetime | None = None,
) -> GeoProbeJob | None:
    """Mark a job terminal (`completed` | `failed` | `cancelled`) with idempotent observation link."""
    job = db.get(GeoProbeJob, job_id)
    if job is None:
        return None
    ts = _aware_utc(now) or utc_now()
    job.status = final_status
    if observation_id and not job.observation_id:
        job.observation_id = observation_id
    if error_text:
        job.last_error = error_text[:500]
    job.leased_by = None
    job.lease_expires_at = None
    job.finished_at = ts
    job.updated_at = ts
    db.flush()
    return job


def cancel_batch_jobs(db: Session, *, batch_id: str, now: datetime | None = None) -> int:
    """Atomically cancel all unstarted queued jobs belonging to `batch_id`."""
    ts = _aware_utc(now) or utc_now()
    res = db.execute(
        update(GeoProbeJob)
        .where(
            GeoProbeJob.batch_id == batch_id,
            GeoProbeJob.status == "queued",
        )
        .values(
            status="cancelled",
            last_error="BATCH_CANCELLED",
            finished_at=ts,
            updated_at=ts,
        )
    )
    return int(res.rowcount or 0)


def count_pending_batch_jobs(db: Session, *, batch_id: str) -> int:
    val = db.scalar(
        select(func.count(GeoProbeJob.id)).where(
            GeoProbeJob.batch_id == batch_id,
            GeoProbeJob.status.in_(("queued", "leased")),
        )
    )
    return int(val or 0)


def get_project_queue_status(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    limit: int = 20,
) -> QueueStatusResponse:
    project = db.scalar(
        select(GeoProject).where(
            GeoProject.id == project_id,
            GeoProject.org_id == current.org_id,
        )
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")

    now = utc_now()
    rows = list(
        db.scalars(
            select(GeoProbeJob)
            .where(
                GeoProbeJob.org_id == current.org_id,
                GeoProbeJob.project_id == project.id,
            )
            .order_by(GeoProbeJob.created_at.desc())
        ).all()
    )

    counts: dict[str, int] = defaultdict(int)
    inflight_by_platform: dict[str, int] = defaultdict(int)
    expired_leases = 0
    reclaimed_total = 0
    dup_risk_count = 0

    for job in rows:
        counts[job.status] += 1
        reclaimed_total += int(job.reclaimed_count or 0)
        if job.duplicate_call_risk:
            dup_risk_count += 1
        if job.status == "leased":
            exp = _aware_utc(job.lease_expires_at)
            if exp is not None and exp <= now:
                expired_leases += 1
            else:
                inflight_by_platform[job.platform_id] += 1

    recent_items = [
        ProbeJobItem(
            id=j.id,
            batch_id=j.batch_id,
            question_id=j.question_id,
            platform_id=j.platform_id,
            status=j.status,
            attempt_count=int(j.attempt_count or 0),
            max_attempts=int(j.max_attempts or DEFAULT_MAX_ATTEMPTS),
            leased_by=j.leased_by,
            lease_expires_at=j.lease_expires_at.isoformat() if j.lease_expires_at else None,
            heartbeat_at=j.heartbeat_at.isoformat() if j.heartbeat_at else None,
            observation_id=j.observation_id,
            duplicate_call_risk=bool(j.duplicate_call_risk),
            reclaimed_count=int(j.reclaimed_count or 0),
            last_error=j.last_error,
            created_at=j.created_at.isoformat(),
            finished_at=j.finished_at.isoformat() if j.finished_at else None,
        )
        for j in rows[:limit]
    ]

    return QueueStatusResponse(
        project_id=project.id,
        db_dialect="postgresql" if _is_postgres(db) else str(db.get_bind().dialect.name if db.get_bind() else "unknown"),
        skip_locked_enabled=_is_postgres(db),
        per_platform_inflight_limit=DEFAULT_PER_PLATFORM_INFLIGHT,
        queued_count=counts["queued"],
        leased_count=counts["leased"],
        completed_count=counts["completed"],
        failed_count=counts["failed"],
        cancelled_count=counts["cancelled"],
        expired_lease_count=expired_leases,
        reclaimed_total=reclaimed_total,
        duplicate_call_risk_count=dup_risk_count,
        inflight_by_platform=dict(inflight_by_platform),
        recent_jobs=recent_items,
        honest_boundary_note=HONEST_QUEUE_BOUNDARY_NOTE,
    )
