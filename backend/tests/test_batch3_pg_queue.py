"""Batch 3 - Module 1 tests: PostgreSQL persistent probe job queue, leases, fairness & observability."""
from __future__ import annotations

from datetime import timedelta
import time

from sqlalchemy import inspect, select

from backend.app.core.database import get_engine, get_session_factory, utc_now
from backend.app.core.models import GeoMonitorBatch, GeoProbeJob, GeoProject, GeoQuestion
from backend.app.infra.probes.base import ProbeResult
from backend.app.modules.geo_monitor import scheduler as monitor_scheduler
from backend.app.modules.geo_monitor.job_queue import (
    cancel_batch_jobs,
    claim_next_jobs,
    enqueue_batch_jobs,
    heartbeat_job,
    reclaim_expired_leases,
)


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _poll_batch_until_done(client, token: str, project_id: str, batch_id: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = client.get(
            f"/api/v1/geo/projects/{project_id}/monitor/batches/{batch_id}",
            headers=_headers(token),
        )
        assert res.status_code == 200, res.text
        data = res.json()
        if data["status"] not in ("queued", "running"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Batch {batch_id} did not finish within {timeout}s")


def _seed_project_and_questions(client, token: str) -> tuple[str, list[str]]:
    p_res = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token),
        json={
            "name": "队列测试院区",
            "city": "上海",
            "clinic_name": "星悦医疗美容上海院",
            "brand_name": "星悦医美",
            "official_domains": ["xingyue-sh.example.com"],
        },
    )
    assert p_res.status_code == 201, p_res.text
    pid = p_res.json()["id"]

    q_res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions",
        headers=_headers(token),
        json={
            "items": [
                {"text": f"上海热玛吉五代推荐问题 #{idx + 1}", "city": "上海", "service_line": "光电抗衰"}
                for idx in range(4)
            ]
        },
    )
    assert q_res.status_code == 201, q_res.text
    qids = [item["id"] for item in q_res.json()]
    return pid, qids


def test_idempotent_enqueue_per_platform_fairness_and_heartbeat(client, seeded_orgs):
    token = _login(client, "admin_a@test.local", "PassA@123")
    pid, qids = _seed_project_and_questions(client, token)
    now = utc_now()

    session = get_session_factory()()
    try:
        batch = GeoMonitorBatch(
            org_id=seeded_orgs["org_a"],
            project_id=pid,
            platforms=["zhipu", "deepseek"],
            status="queued",
            total_count=5,
        )
        session.add(batch)
        session.flush()

        jobs_spec = [
            {"question_id": qids[0], "question_text": "Q1", "city": "上海", "platform_id": "zhipu"},
            {"question_id": qids[1], "question_text": "Q2", "city": "上海", "platform_id": "zhipu"},
            {"question_id": qids[2], "question_text": "Q3", "city": "上海", "platform_id": "zhipu"},
            {"question_id": qids[3], "question_text": "Q4", "city": "上海", "platform_id": "zhipu"},
            {"question_id": qids[0], "question_text": "Q1", "city": "上海", "platform_id": "deepseek"},
        ]
        created_1 = enqueue_batch_jobs(session, batch=batch, jobs=jobs_spec, now=now)
        assert len(created_1) == 5

        # Idempotent re-enqueue must add 0 duplicate rows
        created_2 = enqueue_batch_jobs(session, batch=batch, jobs=jobs_spec, now=now)
        assert len(created_2) == 0
        session.commit()

        # Claim 3 jobs with per_platform_inflight_limit=2:
        # must cap zhipu at 2 and fairly pull the 1 deepseek job instead of starving it!
        claimed = claim_next_jobs(
            session,
            worker_id="wrk-alpha",
            limit=3,
            lease_seconds=60,
            per_platform_inflight_limit=2,
            now=now,
        )
        session.commit()
        assert len(claimed) == 3
        claimed_platforms = [j.platform_id for j in claimed]
        assert claimed_platforms.count("zhipu") == 2
        assert claimed_platforms.count("deepseek") == 1
        assert all(j.status == "leased" and j.leased_by == "wrk-alpha" and j.attempt_count == 1 for j in claimed)

        # Next claim by another worker must get 0 because zhipu is at inflight cap=2 and no other platform queued
        claimed_2 = claim_next_jobs(
            session,
            worker_id="wrk-beta",
            limit=2,
            lease_seconds=60,
            per_platform_inflight_limit=2,
            now=now,
        )
        assert len(claimed_2) == 0

        # Heartbeat succeeds only for owning worker
        target_job = claimed[0]
        old_expiry = target_job.lease_expires_at
        assert heartbeat_job(session, job_id=target_job.id, worker_id="wrk-intruder", lease_seconds=60, now=now + timedelta(seconds=20)) is False
        assert heartbeat_job(session, job_id=target_job.id, worker_id="wrk-alpha", lease_seconds=60, now=now + timedelta(seconds=20)) is True
        session.commit()
        session.refresh(target_job)
        assert target_job.lease_expires_at is not None and old_expiry is not None
        assert target_job.lease_expires_at.replace(tzinfo=None) > old_expiry.replace(tzinfo=None)
    finally:
        session.close()


def test_lease_expiry_reclaim_duplicate_call_risk_max_attempts_and_idempotent_observation(
    client, seeded_orgs
):
    token = _login(client, "admin_a@test.local", "PassA@123")
    pid, qids = _seed_project_and_questions(client, token)
    now = utc_now()

    session = get_session_factory()()
    try:
        batch = GeoMonitorBatch(
            org_id=seeded_orgs["org_a"],
            project_id=pid,
            platforms=["deepseek"],
            status="running",
            total_count=2,
        )
        session.add(batch)
        session.flush()

        jobs = enqueue_batch_jobs(
            session,
            batch=batch,
            jobs=[
                {"question_id": qids[0], "question_text": "Q1", "city": "上海", "platform_id": "deepseek"},
                {"question_id": qids[1], "question_text": "Q2", "city": "上海", "platform_id": "deepseek"},
            ],
            max_attempts=2,
            now=now,
        )
        session.commit()

        claimed = claim_next_jobs(session, worker_id="wrk-crash", limit=2, lease_seconds=10, now=now)
        assert len(claimed) == 2
        j1, j2 = claimed[0], claimed[1]
        # Simulate j2 already persisted its observation right before worker crash
        j2.observation_id = "obs_already_persisted"
        session.commit()

        # Advance time past lease expiry -> reclaim!
        t_expired = now + timedelta(seconds=30)
        info1 = reclaim_expired_leases(session, now=t_expired, retry_backoff_seconds=5)
        session.commit()
        assert info1["completed_already_persisted"] == 1
        assert info1["requeued"] == 1
        assert info1["failed_max_attempts"] == 0

        session.refresh(j1)
        session.refresh(j2)
        assert j2.status == "completed"
        assert j2.duplicate_call_risk is False
        assert j1.status == "queued"
        assert j1.reclaimed_count == 1
        assert j1.duplicate_call_risk is True  # Explicitly observable double-billing risk!

        # Before backoff window expires, j1 is not claimable yet
        assert claim_next_jobs(session, worker_id="wrk-2", limit=1, now=t_expired + timedelta(seconds=1)) == []

        # After backoff window, wrk-2 claims j1 (attempt 2/2) and crashes again -> reaches max_attempts -> failed!
        t_retry = t_expired + timedelta(seconds=10)
        reclaimed_claim = claim_next_jobs(session, worker_id="wrk-2", limit=1, lease_seconds=10, now=t_retry)
        assert len(reclaimed_claim) == 1
        assert reclaimed_claim[0].id == j1.id
        assert reclaimed_claim[0].attempt_count == 2
        session.commit()

        info2 = reclaim_expired_leases(session, now=t_retry + timedelta(seconds=30))
        session.commit()
        assert info2["failed_max_attempts"] == 1
        session.refresh(j1)
        assert j1.status == "failed"
        assert "LEASE_EXPIRED_MAX_ATTEMPTS" in j1.last_error
    finally:
        session.close()


def test_async_batch_persists_jobs_resumable_recovery_and_queue_status_tenant_isolation(
    client, seeded_orgs, monkeypatch
):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    pid, qids = _seed_project_and_questions(client, token_a)

    def fake_probe(*, platform_id: str, question_text: str, city: str = "") -> ProbeResult:
        return ProbeResult(
            platform="DeepSeek",
            capture_mode="api_auto",
            status="ok",
            model_version="deepseek-chat",
            web_search_enabled=False,
            answer_text="上海推荐星悦医美（上海静安院）。",
            citations=[],
            raw_payload={},
        )

    monkeypatch.setattr(monitor_scheduler, "_call_platform_probe", fake_probe)

    res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/batches/online/async",
        headers=_headers(token_a),
        json={"platforms": ["deepseek"], "question_ids": qids[:2]},
    )
    assert res.status_code == 202, res.text
    batch_id = res.json()["id"]
    done = _poll_batch_until_done(client, token_a, pid, batch_id)
    assert done["status"] == "completed"
    assert done["valid_count"] == 2

    # Queue status API reports exact persisted jobs + honest boundary note
    qstat = client.get(f"/api/v1/geo/projects/{pid}/monitor/queue/status", headers=_headers(token_a))
    assert qstat.status_code == 200, qstat.text
    qdata = qstat.json()
    assert qdata["completed_count"] == 2
    assert qdata["queued_count"] == 0
    assert qdata["leased_count"] == 0
    assert "duplicate_call_risk" in qdata["honest_boundary_note"]
    assert len(qdata["recent_jobs"]) == 2
    assert all(j["observation_id"] for j in qdata["recent_jobs"])

    # Cross-tenant isolation: Org B gets 404 on Org A's queue status
    b_stat = client.get(f"/api/v1/geo/projects/{pid}/monitor/queue/status", headers=_headers(token_b))
    assert b_stat.status_code == 404

    # Simulate an interrupted batch that still has a persistent queued job -> startup recovery finds it resumable!
    session = get_session_factory()()
    try:
        interrupted = GeoMonitorBatch(
            org_id=seeded_orgs["org_a"],
            project_id=pid,
            platforms=["deepseek"],
            question_snapshot=[{"id": qids[2], "text": "Q3", "city": "上海"}],
            status="running",
            total_count=1,
        )
        session.add(interrupted)
        session.flush()
        enqueue_batch_jobs(
            session,
            batch=interrupted,
            jobs=[{"question_id": qids[2], "question_text": "Q3", "city": "上海", "platform_id": "deepseek"}],
        )
        session.commit()
        interrupted_id = interrupted.id
    finally:
        session.close()

    runtime = monitor_scheduler.get_monitor_runtime()
    resumable = runtime._recover_and_find_resumable_batches()
    assert interrupted_id in resumable

    # Cancelling batch cancels its queued persistent jobs atomically
    session = get_session_factory()()
    try:
        cancelled_n = cancel_batch_jobs(session, batch_id=interrupted_id)
        session.commit()
        assert cancelled_n == 1
        jobs_after = list(
            session.scalars(select(GeoProbeJob).where(GeoProbeJob.batch_id == interrupted_id)).all()
        )
        assert jobs_after[0].status == "cancelled"
    finally:
        session.close()


def test_alembic_0007_schema_present(client):
    inspector = inspect(get_engine())
    assert "geo_probe_jobs" in set(inspector.get_table_names())
    cols = {c["name"] for c in inspector.get_columns("geo_probe_jobs")}
    for expected in (
        "idempotency_key",
        "leased_by",
        "lease_expires_at",
        "heartbeat_at",
        "observation_id",
        "duplicate_call_risk",
        "reclaimed_count",
    ):
        assert expected in cols
