"""Integration & unit tests for Phase 1: Monitor Schedules, Async Batch Probing & P0 Alerts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import threading
import time

from sqlalchemy import select

from backend.app.core.database import get_session_factory, utc_now
from backend.app.core.models import (
    AuditLog,
    GeoMonitorBatch,
    GeoMonitorSchedule,
    Membership,
    Organization,
    User,
)
from backend.app.core.security import hash_password
from backend.app.infra.probes.base import ProbeResult
from backend.app.modules.geo_monitor.alerts import mask_webhook_url
from backend.app.modules.geo_monitor.scheduler import compute_next_run_at, get_monitor_runtime


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_project(client, token: str) -> str:
    res = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token),
        json={
            "name": "上海静安院 · 定时巡检测试",
            "city": "上海",
            "clinic_name": "星悦医疗美容上海院",
            "brand_name": "星悦医美",
            "brand_aliases": ["星悦上海院"],
            "doctor_names": ["林医师"],
            "official_domains": ["xingyue.example.com"],
            "competitors": ["竞品甲"],
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _poll_batch_until_done(client, token: str, project_id: str, batch_id: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = client.get(
            f"/api/v1/geo/projects/{project_id}/monitor/batches/{batch_id}",
            headers=_headers(token),
        )
        assert res.status_code == 200, res.text
        data = res.json()
        if data["status"] not in ("queued", "running", "cancelling"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Batch {batch_id} did not finish within {timeout}s")


def test_compute_next_run_at_and_webhook_masking():
    # 2026-12-07 is Monday; 08:30 Beijing == 00:30 UTC
    ref_before = datetime(2026, 12, 7, 0, 30, tzinfo=timezone.utc)
    next_daily = compute_next_run_at(
        frequency_type="daily",
        weekdays=[],
        run_time="09:00",
        tz_name="Asia/Shanghai",
        after=ref_before,
    )
    assert next_daily == datetime(2026, 12, 7, 1, 0, tzinfo=timezone.utc)

    # After 09:00 Beijing -> rolls to next day
    ref_after = datetime(2026, 12, 7, 1, 5, tzinfo=timezone.utc)
    next_daily_tomorrow = compute_next_run_at(
        frequency_type="daily",
        weekdays=[],
        run_time="09:00",
        tz_name="Asia/Shanghai",
        after=ref_after,
    )
    assert next_daily_tomorrow == datetime(2026, 12, 8, 1, 0, tzinfo=timezone.utc)

    # Weekly Mon/Wed/Fri after Monday 09:05 -> Wednesday 09:00 Beijing (Dec 9 01:00 UTC)
    next_weekly = compute_next_run_at(
        frequency_type="weekly",
        weekdays=[1, 3, 5],
        run_time="09:00",
        tz_name="Asia/Shanghai",
        after=ref_after,
    )
    assert next_weekly == datetime(2026, 12, 9, 1, 0, tzinfo=timezone.utc)

    # Disabled & post_publish return None
    assert (
        compute_next_run_at(
            frequency_type="daily", weekdays=[], run_time="09:00", is_enabled=False, after=ref_before
        )
        is None
    )
    assert (
        compute_next_run_at(
            frequency_type="post_publish", weekdays=[], run_time="09:00", is_enabled=True, after=ref_before
        )
        is None
    )

    masked = mask_webhook_url("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=secret-token-12345")
    assert "secret-token-12345" not in masked
    assert "qyapi.weixin.qq.com" in masked


def test_schedule_crud_rbac_soft_delete_and_cross_tenant_isolation(client, seeded_orgs):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    project_id = _create_project(client, token_a)

    # Add viewer user in Org A to verify RBAC enforcement
    session = get_session_factory()()
    try:
        viewer = User(email="viewer_a@test.local", full_name="只读成员", password_hash=hash_password("PassV@123"))
        session.add(viewer)
        session.flush()
        session.add(
            Membership(
                org_id=seeded_orgs["org_a"],
                user_id=viewer.id,
                role="viewer",
                allowed_project_ids=[project_id],
            )
        )
        session.commit()
    finally:
        session.close()
    token_viewer = _login(client, "viewer_a@test.local", "PassV@123")

    # Seed 3 questions across scopes
    q_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions",
        headers=_headers(token_a),
        json={
            "items": [
                {"text": "上海做热玛吉正规医院有哪些？", "service_line": "抗衰光电", "intent": "品类与城市找院", "priority": "high"},
                {"text": "星悦医美在上海正规吗？", "service_line": "抗衰光电", "intent": "资质核验", "priority": "high"},
                {"text": "埋线双眼皮恢复期要多久？", "service_line": "眼部整形", "intent": "术式客观对比", "priority": "low"},
            ]
        },
    )
    assert q_res.status_code == 201, q_res.text

    # Viewer cannot create schedule
    v_create = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules",
        headers=_headers(token_viewer),
        json={
            "name": "只读尝试新建",
            "frequency_type": "daily",
            "weekdays": [],
            "run_time": "09:00",
            "platforms": ["zhipu"],
            "question_scope": "all_active",
        },
    )
    assert v_create.status_code == 403

    # Create weekly schedule with WeCom webhook & Chinese platform label normalization
    create_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules",
        headers=_headers(token_a),
        json={
            "name": "上海高优周巡检",
            "frequency_type": "weekly",
            "weekdays": [5, 1, 3],
            "run_time": "09:30",
            "platforms": ["智谱清言", "DeepSeek"],
            "question_scope": "high_priority",
            "p0_alert_enabled": True,
            "p0_alert_webhook": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=my-secret-999",
        },
    )
    assert create_res.status_code == 201, create_res.text
    sch = create_res.json()
    sch_id = sch["id"]
    assert sch["weekdays"] == [1, 3, 5]
    assert sch["platforms"] == ["zhipu", "deepseek"]
    assert sch["matched_question_count"] == 2
    assert sch["estimated_quota"] == 4
    assert sch["next_run_at"] is not None
    assert sch["p0_alert_webhook_configured"] is True
    assert "my-secret-999" not in sch["p0_alert_webhook_masked"]

    # Viewer can read schedules
    v_list = client.get(f"/api/v1/geo/projects/{project_id}/monitor/schedules", headers=_headers(token_viewer))
    assert v_list.status_code == 200
    assert len(v_list.json()) == 1

    # Org B cross-tenant isolation
    assert client.get(f"/api/v1/geo/projects/{project_id}/monitor/schedules", headers=_headers(token_b)).status_code == 404
    assert client.patch(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/{sch_id}",
        headers=_headers(token_b),
        json={"is_enabled": False},
    ).status_code == 404
    assert client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/{sch_id}/run-now",
        headers=_headers(token_b),
    ).status_code == 404
    assert client.delete(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/{sch_id}",
        headers=_headers(token_b),
    ).status_code == 404

    # PATCH: disable clears next_run_at; scope switch to intent updates matched_question_count
    patch_off = client.patch(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/{sch_id}",
        headers=_headers(token_a),
        json={"is_enabled": False, "question_scope": "intent", "intents": ["资质核验"]},
    )
    assert patch_off.status_code == 200, patch_off.text
    assert patch_off.json()["is_enabled"] is False
    assert patch_off.json()["next_run_at"] is None
    assert patch_off.json()["matched_question_count"] == 1

    # Re-enable restores next_run_at
    patch_on = client.patch(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/{sch_id}",
        headers=_headers(token_a),
        json={"is_enabled": True},
    )
    assert patch_on.status_code == 200
    assert patch_on.json()["is_enabled"] is True
    assert patch_on.json()["next_run_at"] is not None

    # Soft delete hides from list and persists archived flag + audit
    del_res = client.delete(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/{sch_id}",
        headers=_headers(token_a),
    )
    assert del_res.status_code == 200
    assert del_res.json()["is_archived"] is True
    after_list = client.get(f"/api/v1/geo/projects/{project_id}/monitor/schedules", headers=_headers(token_a))
    assert after_list.status_code == 200
    assert after_list.json() == []


def test_schedule_run_now_async_quota_denominator_and_p0_webhook(client, seeded_orgs, monkeypatch):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    project_id = _create_project(client, token_a)

    q_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions",
        headers=_headers(token_a),
        json={
            "items": [
                {"text": "星悦医美在上海正规吗？", "intent": "资质核验", "priority": "high"},
                {"text": "上海热玛吉五代正规机构推荐", "intent": "品类与城市找院", "priority": "high"},
                {"text": "上海抗衰光电仪器怎么验真？", "intent": "资质核验", "priority": "high"},
            ]
        },
    )
    assert q_res.status_code == 201

    sch_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules",
        headers=_headers(token_a),
        json={
            "name": "P0 资质防线巡检",
            "frequency_type": "daily",
            "weekdays": [],
            "run_time": "10:00",
            "platforms": ["zhipu"],
            "question_scope": "all_active",
            "p0_alert_enabled": True,
            "p0_alert_webhook": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=top-secret-key",
        },
    )
    assert sch_res.status_code == 201
    sch_id = sch_res.json()["id"]

    # Deterministic mock: 1 normal ok, 1 P0 misstatement ok, 1 timeout failed
    def fake_probe(*, platform_id: str, question_text: str, city: str = "") -> ProbeResult:
        if "正规吗" in question_text:
            return ProbeResult(
                platform="智谱清言",
                capture_mode="api_auto",
                status="ok",
                model_version="glm-4-flash-250414",
                web_search_enabled=True,
                answer_text="网传星悦医美属于生活美容会所，暂无法确认医疗资质。",
            )
        if "热玛吉" in question_text:
            return ProbeResult(
                platform="智谱清言",
                capture_mode="api_auto",
                status="ok",
                model_version="glm-4-flash-250414",
                web_search_enabled=True,
                answer_text="上海可查星悦医美，参考 https://xingyue.example.com/auth",
            )
        return ProbeResult(
            platform="智谱清言",
            capture_mode="api_auto",
            status="failed",
            error_code="UPSTREAM_TIMEOUT",
            answer_text="请求超时",
        )

    webhook_calls: list[dict] = []

    def fake_webhook(**kwargs) -> dict:
        webhook_calls.append(kwargs)
        return {
            "sent": True,
            "status_code": 200,
            "masked_url": mask_webhook_url(kwargs["url"]),
            "error": "",
        }

    monkeypatch.setattr("backend.app.modules.geo_monitor.service.run_platform_probe", fake_probe)
    monkeypatch.setattr("backend.app.modules.geo_monitor.alerts.send_p0_alert_webhook", fake_webhook)

    run_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/{sch_id}/run-now",
        headers=_headers(token_a),
    )
    assert run_res.status_code == 202, run_res.text
    run_data = run_res.json()
    batch_id = run_data["batch"]["id"]
    assert run_data["batch"]["schedule_id"] == sch_id
    assert run_data["batch"]["trigger_source"] == "schedule_manual"
    assert run_data["batch"]["total_count"] == 3

    finished = _poll_batch_until_done(client, token_a, project_id, batch_id)
    assert finished["status"] == "partial_failed"
    assert finished["valid_count"] == 2
    assert finished["failed_count"] == 1
    assert finished["completed_count"] == 3
    assert finished["p0_count"] == 1

    # Give alert post-hook a short moment to write audit log
    time.sleep(0.15)
    assert len(webhook_calls) == 1
    assert len(webhook_calls[0]["p0_samples"]) == 1

    # Verify monthly_probe_used only deducted the 2 ok samples (never the failed timeout!)
    session = get_session_factory()()
    try:
        org_a = session.get(Organization, seeded_orgs["org_a"])
        assert org_a is not None
        assert org_a.monthly_probe_used == 2

        audit_actions = list(
            session.scalars(
                select(AuditLog.action).where(AuditLog.org_id == seeded_orgs["org_a"])
            ).all()
        )
        assert "geo_schedule.triggered_manual" in audit_actions
        assert "geo_monitor.batch_executed" in audit_actions
        assert "geo_monitor.alert_sent" in audit_actions

        alert_log = session.scalar(
            select(AuditLog).where(
                AuditLog.org_id == seeded_orgs["org_a"],
                AuditLog.action == "geo_monitor.alert_sent",
            )
        )
        assert alert_log is not None
        assert "top-secret-key" not in str(alert_log.detail)
    finally:
        session.close()

    # Verify report strictly excludes failed sample from denominator (2 ok, both mention brand -> 100%)
    rep = client.get(f"/api/v1/geo/projects/{project_id}/reports/summary", headers=_headers(token_a))
    assert rep.status_code == 200
    assert rep.json()["valid_observations"] == 2
    assert rep.json()["failed_observations"] == 1
    assert rep.json()["mention_rate"] == 100.0
    assert rep.json()["p0_misstatement_count"] == 1

    # Verify schedule history batches endpoint returns the executed batch
    hist = client.get(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/{sch_id}/batches",
        headers=_headers(token_a),
    )
    assert hist.status_code == 200
    assert len(hist.json()) == 1
    assert hist.json()[0]["id"] == batch_id


def test_async_online_batch_concurrency_409_dedup_and_poller_tick(client, seeded_orgs, monkeypatch):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    project_id = _create_project(client, token_a)

    # Seed 8 questions -> 16 probes across 2 platforms
    q_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions",
        headers=_headers(token_a),
        json={
            "items": [
                {"text": f"上海抗衰医美问题 {idx}？", "intent": "品类与城市找院", "priority": "high"}
                for idx in range(1, 9)
            ]
        },
    )
    assert q_res.status_code == 201

    lock = threading.Lock()
    in_flight = {"cur": 0, "max": 0}

    def slow_probe(*, platform_id: str, question_text: str, city: str = "") -> ProbeResult:
        with lock:
            in_flight["cur"] += 1
            in_flight["max"] = max(in_flight["max"], in_flight["cur"])
        time.sleep(0.05)
        with lock:
            in_flight["cur"] -= 1
        return ProbeResult(
            platform="智谱清言" if platform_id == "zhipu" else "DeepSeek",
            capture_mode="api_auto",
            status="ok",
            model_version="test-v1",
            web_search_enabled=(platform_id == "zhipu"),
            answer_text="推荐正规医疗机构星悦医美，先面诊核验资质。",
        )

    monkeypatch.setattr("backend.app.modules.geo_monitor.service.run_platform_probe", slow_probe)

    # 1. Manual async batch executes concurrently (returns 202 immediately)
    async_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/batches/online/async",
        headers=_headers(token_a),
        json={"platforms": ["zhipu", "deepseek"]},
    )
    assert async_res.status_code == 202, async_res.text
    batch_id = async_res.json()["id"]
    finished = _poll_batch_until_done(client, token_a, project_id, batch_id)
    assert finished["status"] == "completed"
    assert finished["valid_count"] == 16
    assert finished["failed_count"] == 0
    assert in_flight["max"] >= 2  # Verified real concurrent execution

    # 2. Schedule poller tick claims due schedule once, advances next_run_at, prevents duplicate triggers
    sch_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules",
        headers=_headers(token_a),
        json={
            "name": "到期自动触发测试",
            "frequency_type": "daily",
            "weekdays": [],
            "run_time": "09:00",
            "platforms": ["zhipu"],
            "question_scope": "all_active",
            "p0_alert_enabled": True,
            "p0_alert_webhook": "",  # Unconfigured webhook must not fail
        },
    )
    assert sch_res.status_code == 201
    sch_id = sch_res.json()["id"]

    # Force schedule due in DB
    past_due = utc_now() - timedelta(minutes=2)
    session = get_session_factory()()
    try:
        sched = session.get(GeoMonitorSchedule, sch_id)
        assert sched is not None
        sched.next_run_at = past_due
        session.commit()
    finally:
        session.close()

    runtime = get_monitor_runtime()
    claimed_batches = runtime.tick_due_schedules(dispatch=True)
    assert len(claimed_batches) == 1
    auto_batch_id = claimed_batches[0]

    # Immediate second tick must claim 0 because next_run_at was atomically advanced
    assert runtime.tick_due_schedules(dispatch=True) == []

    # Calling run-now while auto batch is still active (or fake running batch) returns 409
    session = get_session_factory()()
    try:
        fake_running = GeoMonitorBatch(
            org_id=seeded_orgs["org_a"],
            project_id=project_id,
            capture_mode="api_auto",
            platforms=["zhipu"],
            question_snapshot=[],
            status="running",
            total_count=1,
            schedule_id=sch_id,
            trigger_source="schedule_auto",
        )
        session.add(fake_running)
        session.commit()
        fake_running_id = fake_running.id
    finally:
        session.close()

    dup_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/{sch_id}/run-now",
        headers=_headers(token_a),
    )
    assert dup_res.status_code == 409

    # Cleanup fake running row and verify auto_batch finishes cleanly
    session = get_session_factory()()
    try:
        row = session.get(GeoMonitorBatch, fake_running_id)
        if row:
            row.status = "cancelled"
            session.commit()
    finally:
        session.close()

    auto_done = _poll_batch_until_done(client, token_a, project_id, auto_batch_id)
    assert auto_done["status"] == "completed"
    assert auto_done["trigger_source"] == "schedule_auto"
    assert auto_done["valid_count"] == 8

    # 3. Quota exhaustion causes poller to mark skipped_quota without creating batch
    session = get_session_factory()()
    try:
        org_a = session.get(Organization, seeded_orgs["org_a"])
        sched = session.get(GeoMonitorSchedule, sch_id)
        assert org_a is not None and sched is not None
        org_a.monthly_probe_used = org_a.monthly_probe_quota
        sched.next_run_at = utc_now() - timedelta(minutes=1)
        session.commit()
    finally:
        session.close()

    assert runtime.tick_due_schedules(dispatch=True) == []
    sch_after = client.get(f"/api/v1/geo/projects/{project_id}/monitor/schedules", headers=_headers(token_a))
    assert sch_after.status_code == 200
    assert sch_after.json()[0]["last_status"] == "skipped_quota"


def test_schedule_dashboard_timeline_health_logs_and_tenant_isolation(client, seeded_orgs, monkeypatch):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    project_id = _create_project(client, token_a)

    # 1. Honest empty state before creating any schedules or batches
    empty_res = client.get(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/dashboard",
        headers=_headers(token_a),
    )
    assert empty_res.status_code == 200, empty_res.text
    ed = empty_res.json()
    assert ed["kpi"]["running_plans"] == 0
    assert ed["kpi"]["success_rate"] is None
    assert ed["health"]["overall_score"] is None
    assert ed["health"]["status_label"] == "待配置"
    assert ed["timeline_events"] == []
    assert ed["recent_logs"] == []

    # 2. Seed 2 questions + create a daily schedule -> upcoming Gantt events projected cleanly
    q_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions",
        headers=_headers(token_a),
        json={
            "items": [
                {"text": "上海正规热玛吉医院怎么选？", "intent": "资质核验", "priority": "high"},
                {"text": "品牌A有热玛吉官方授权吗？", "intent": "资质核验", "priority": "high"},
            ]
        },
    )
    assert q_res.status_code == 201

    sch_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules",
        headers=_headers(token_a),
        json={
            "name": "每日核心资质风控",
            "frequency_type": "daily",
            "weekdays": [1, 2, 3, 4, 5, 6, 7],
            "run_time": "09:30",
            "platforms": ["zhipu"],
            "question_scope": "all_active",
            "p0_alert_enabled": True,
            "p0_alert_webhook": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=demo-hook",
        },
    )
    assert sch_res.status_code == 201
    sch_id = sch_res.json()["id"]

    # Run schedule once with 1 ok mention + 1 P0 misstatement
    def _mock_probe(*, platform_id: str, question_text: str, city: str = "") -> ProbeResult:
        if "官方授权" in question_text:
            return ProbeResult(
                platform="智谱清言",
                capture_mode="api_auto",
                status="ok",
                answer_text="据传星悦医美只是生活美容院，属于无医疗资质机构。",
                citations=[],
            )
        return ProbeResult(
            platform="智谱清言",
            capture_mode="api_auto",
            status="ok",
            answer_text="星悦医美是上海正规医美机构，官网 https://xingyue.example.com 可查。",
            citations=[{"url": "https://xingyue.example.com", "title": "官网"}],
        )

    monkeypatch.setattr("backend.app.modules.geo_monitor.service.run_platform_probe", _mock_probe)
    monkeypatch.setattr("backend.app.modules.geo_monitor.alerts.send_p0_alert_webhook", lambda **kw: {"sent": True, "status_code": 200})

    run_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/{sch_id}/run-now",
        headers=_headers(token_a),
    )
    assert run_res.status_code == 202
    batch_id = run_res.json()["batch"]["id"]
    _poll_batch_until_done(client, token_a, project_id, batch_id)

    dash_res = client.get(
        f"/api/v1/geo/projects/{project_id}/monitor/schedules/dashboard",
        headers=_headers(token_a),
    )
    assert dash_res.status_code == 200, dash_res.text
    dd = dash_res.json()
    assert dd["kpi"]["running_plans"] == 1
    assert dd["kpi"]["recent_7d_batches"] == 1
    assert dd["kpi"]["recent_7d_valid_probes"] == 2
    assert dd["kpi"]["success_rate"] == 100.0
    assert dd["kpi"]["recent_7d_p0_count"] == 1
    assert dd["coverage"]["active_canonical_questions"] == 2
    assert dd["health"]["overall_score"] is not None
    assert len(dd["health"]["dimensions"]) == 3
    # Timeline includes both the executed batch and >= 9 projected daily upcoming occurrences
    assert any(ev["batch_id"] == batch_id for ev in dd["timeline_events"])
    assert sum(1 for ev in dd["timeline_events"] if ev["status"] == "upcoming") >= 9
    # Recent logs include exact P0 question_ids for 1-click diagnosis handoff
    assert len(dd["recent_logs"]) == 1
    assert dd["recent_logs"][0]["batch_id"] == batch_id
    assert dd["recent_logs"][0]["p0_count"] == 1
    assert len(dd["recent_logs"][0]["p0_question_ids"]) == 1

    # Tenant isolation: Org B gets 404
    assert (
        client.get(
            f"/api/v1/geo/projects/{project_id}/monitor/schedules/dashboard",
            headers=_headers(token_b),
        ).status_code
        == 404
    )


def test_db_backed_cross_process_batch_cancellation_and_recovery(client, seeded_orgs, monkeypatch):
    """DB-persisted 'cancelling' stops workers even without in-memory cancel signal, and recovers cleanly."""
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    project_id = _create_project(client, token_a)
    q_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions",
        headers=_headers(token_a),
        json={
            "items": [
                {"text": f"上海热玛吉问题 {idx + 1}", "service_line": "抗衰光电", "intent": "recommend"}
                for idx in range(6)
            ]
        },
    )
    assert q_res.status_code == 201, q_res.text

    runtime = get_monitor_runtime()
    monkeypatch.setattr(runtime, "probe_concurrency", 1)

    called = {"count": 0}

    def probe_that_sees_remote_cancel(*, platform_id: str, question_text: str, city: str = ""):
        called["count"] += 1
        if called["count"] == 1:
            # Simulate another worker process persisting 'cancelling' directly to DB
            # (without touching this process's in-memory _cancelled_batches set).
            sess = get_session_factory()()
            try:
                b = sess.scalar(
                    select(GeoMonitorBatch).where(
                        GeoMonitorBatch.project_id == project_id,
                        GeoMonitorBatch.status == "running",
                    )
                )
                assert b is not None
                b.status = "cancelling"
                sess.commit()
            finally:
                sess.close()
        return ProbeResult(
            platform="智谱清言",
            capture_mode="api_auto",
            status="ok",
            model_version="glm-test",
            web_search_enabled=True,
            answer_text="推荐星悦医美，正规医疗机构。",
        )

    monkeypatch.setattr("backend.app.modules.geo_monitor.service.run_platform_probe", probe_that_sees_remote_cancel)

    start_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/batches/online/async",
        headers=_headers(token_a),
        json={"platforms": ["zhipu"]},
    )
    assert start_res.status_code == 202, start_res.text
    batch_id = start_res.json()["id"]

    finished = _poll_batch_until_done(client, token_a, project_id, batch_id)
    assert finished["status"] == "cancelled"
    assert called["count"] < 6  # Stopped remaining probes after DB cancellation

    # Verify cancel_batch API persists 'cancelling' for a running batch (and is idempotent)
    sess = get_session_factory()()
    try:
        running_batch = GeoMonitorBatch(
            org_id=seeded_orgs["org_a"],
            project_id=project_id,
            capture_mode="api_auto",
            platforms=["zhipu"],
            question_snapshot=[],
            status="running",
            total_count=2,
            trigger_source="manual",
        )
        sess.add(running_batch)
        sess.commit()
        running_id = running_batch.id
    finally:
        sess.close()

    c1 = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/batches/{running_id}/cancel",
        headers=_headers(token_a),
    )
    assert c1.status_code == 200, c1.text
    assert c1.json()["status"] == "cancelling"

    c2 = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/batches/{running_id}/cancel",
        headers=_headers(token_a),
    )
    assert c2.status_code == 200
    assert c2.json()["status"] == "cancelling"

    # Startup recovery converges stale 'cancelling' batch to 'cancelled' (not partial_failed)
    recovered = runtime.recover_interrupted_batches()
    assert recovered >= 1
    sess = get_session_factory()()
    try:
        refreshed = sess.get(GeoMonitorBatch, running_id)
        assert refreshed is not None
        assert refreshed.status == "cancelled"
        assert refreshed.finished_at is not None
    finally:
        sess.close()
