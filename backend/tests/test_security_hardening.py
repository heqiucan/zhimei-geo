"""Adversarial security & reliability regression tests (Batch 1 hardening)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import select

from backend.app.core.config import DEFAULT_DEV_JWT_SECRET, Settings, validate_jwt_secret
from backend.app.core.database import get_session_factory, utc_now
from backend.app.core.models import AuditLog, KnowledgeSource, KnowledgeSourceVersion
from backend.app.main import create_app
from backend.app.modules.geo_monitor.alerts import send_p0_alert_webhook, validate_webhook_url
from backend.app.modules.geo_monitor.fact_check import parse_reviewer_json
from backend.app.modules.knowledge import expiry_alerts
from backend.app.modules.knowledge.importer import _parse_date_value


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_p0_01_spa_path_traversal_and_api_404(tmp_path: Path):
    """P0-01: SPA static handler must block '..' traversal and return 404 for unknown /api/* paths."""
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("TOP_SECRET_DATA", encoding="utf-8")
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html>SPA_OK</html>", encoding="utf-8")

    app = create_app(
        database_url=f"sqlite:///{tmp_path / 'spa_test.sqlite3'}",
        frontend_dist=dist_dir,
        enable_scheduler=False,
    )
    with TestClient(app) as tc:
        for payload in ("/%2e%2e/secret.txt", "/..%2Fsecret.txt", "/sub/..%2F..%2Fsecret.txt"):
            resp = tc.get(payload)
            assert resp.status_code == 404, f"Expected 404 for {payload}, got {resp.status_code}: {resp.text}"
            assert "TOP_SECRET_DATA" not in resp.text

        # Unencoded /../ is normalized by HTTP client to /secret.txt -> must never leak parent file
        norm_resp = tc.get("/../secret.txt")
        assert "TOP_SECRET_DATA" not in norm_resp.text

        api_miss = tc.get("/api/v1/does-not-exist")
        assert api_miss.status_code == 404
        assert "SPA_OK" not in api_miss.text

        spa_ok = tc.get("/dashboard/overview")
        assert spa_ok.status_code == 200
        assert "SPA_OK" in spa_ok.text


def test_p0_02_jwt_secret_enforcement_and_claims(client, seeded_orgs):
    """P0-02: Production refuses default/short JWT secrets; forged tokens without iss/aud are rejected."""
    prod_default = Settings(app_env="production", jwt_secret_key=DEFAULT_DEV_JWT_SECRET)
    with pytest.raises(RuntimeError):
        validate_jwt_secret(prod_default)

    prod_short = Settings(app_env="production", jwt_secret_key="short-secret-key")
    with pytest.raises(RuntimeError):
        validate_jwt_secret(prod_short)

    prod_strong = Settings(app_env="production", jwt_secret_key="s" * 40)
    validate_jwt_secret(prod_strong)

    # Token without iss/aud must be rejected even if signed with same secret
    forged_no_claims = jwt.encode(
        {"sub": "usr_fake", "org_id": seeded_orgs["org_a"], "role": "org_admin"},
        DEFAULT_DEV_JWT_SECRET,
        algorithm="HS256",
    )
    res = client.get("/api/v1/auth/me", headers=_headers(forged_no_claims))
    assert res.status_code == 401


def test_p0_05_project_rbac_empty_denies_and_cross_org_rejected(client, seeded_orgs):
    """P0-05: Empty allowed_project_ids denies all projects; '*' allows all; cross-org IDs rejected."""
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")

    proj_a = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token_a),
        json={"name": "A院区", "brand_name": "星悦医美", "clinic_name": "星悦上海院", "city": "上海"},
    ).json()["id"]
    proj_b = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token_b),
        json={"name": "B院区", "brand_name": "竞品医美", "clinic_name": "竞品北京院", "city": "北京"},
    ).json()["id"]

    # Cross-org project_id in create_member must be rejected with 400
    bad_member = client.post(
        "/api/v1/auth/members",
        headers=_headers(token_a),
        json={
            "email": "cross_org@test.local",
            "full_name": "越权测试",
            "password": "PassWord@123",
            "role": "viewer",
            "allowed_project_ids": [proj_b],
        },
    )
    assert bad_member.status_code == 400

    # Member with empty allowed_project_ids cannot access proj_a
    empty_member = client.post(
        "/api/v1/auth/members",
        headers=_headers(token_a),
        json={
            "email": "zero_proj@test.local",
            "full_name": "零院区成员",
            "password": "PassWord@123",
            "role": "viewer",
            "allowed_project_ids": [],
        },
    )
    assert empty_member.status_code == 201, empty_member.text
    token_zero = _login(client, "zero_proj@test.local", "PassWord@123")
    denied = client.get(f"/api/v1/geo/projects/{proj_a}/monitor/schedules", headers=_headers(token_zero))
    assert denied.status_code == 404

    # Deactivate zero_proj to free seat (max_seats=2), then create wildcard '*' member
    mem_id = empty_member.json()["membership_id"]
    client.patch(
        f"/api/v1/auth/members/{mem_id}/status",
        headers=_headers(token_a),
        json={"is_active": False},
    )
    wild_member = client.post(
        "/api/v1/auth/members",
        headers=_headers(token_a),
        json={
            "email": "all_proj@test.local",
            "full_name": "全院区成员",
            "password": "PassWord@123",
            "role": "viewer",
            "allowed_project_ids": ["*"],
        },
    )
    assert wild_member.status_code == 201, wild_member.text
    token_wild = _login(client, "all_proj@test.local", "PassWord@123")
    allowed = client.get(f"/api/v1/geo/projects/{proj_a}/monitor/schedules", headers=_headers(token_wild))
    assert allowed.status_code == 200


def test_p0_06_webhook_ssrf_blocked(monkeypatch):
    """P0-06: Webhook validation & senders must reject http://, private/loopback/metadata IPs & DNS rebinding."""
    for bad_url in (
        "http://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=1",
        "https://127.0.0.1:8020/internal",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/hook",
        "https://192.168.1.10/hook",
        "https://localhost/hook",
        "https://metadata.google.internal/computeMetadata/v1/",
        "https://user:pass@qyapi.weixin.qq.com/hook",
    ):
        with pytest.raises(ValueError):
            validate_webhook_url(bad_url)

    # DNS resolution returning loopback must be blocked when resolve_dns=True
    monkeypatch.setattr(
        "backend.app.modules.geo_monitor.alerts.socket.getaddrinfo",
        lambda *a, **kw: [(2, 1, 6, "", ("127.0.0.1", 443))],
    )
    with pytest.raises(ValueError):
        validate_webhook_url("https://rebind.example.com/hook", resolve_dns=True)

    res_p0 = send_p0_alert_webhook(
        url="https://169.254.169.254/latest/meta-data/",
        project_name="测试院",
        brand_name="星悦",
        schedule_name=None,
        batch_id="b1",
        valid_count=1,
        failed_count=0,
        p0_samples=[],
    )
    assert res_p0["sent"] is False
    assert "SSRF_BLOCKED" in res_p0["error"]

    ok_exp, code_exp = expiry_alerts.send_expiry_alert_webhook(
        webhook_url="http://127.0.0.1:8020/api/health",
        project_name="测试院",
        expiring_items=[],
        expired_items=[],
    )
    assert ok_exp is False
    assert code_exp == "SSRF_BLOCKED"


def test_p1_10_fact_check_bool_string_parsing():
    """P1-10: String 'false'/'0'/'no' must NOT trigger P0 conflict."""
    r_false = parse_reviewer_json('{"has_conflict": "false", "severity": "none", "reason": ""}')
    assert r_false is not None and r_false["has_conflict"] is False

    r_zero = parse_reviewer_json('{"has_conflict": "0", "reason": ""}')
    assert r_zero is not None and r_zero["has_conflict"] is False

    r_true = parse_reviewer_json('{"has_conflict": "true", "severity": "p0", "reason": "冲突"}')
    assert r_true is not None and r_true["has_conflict"] is True


def test_p1_15_expiry_alert_does_not_suppress_when_webhook_fails(client, seeded_orgs, monkeypatch):
    """P1-15: Failed webhook must NOT write 24h dedup log; subsequent retry must still fire."""
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    proj_id = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token_a),
        json={"name": "预警重试院", "brand_name": "星悦医美", "clinic_name": "星悦院", "city": "上海"},
    ).json()["id"]

    sess = get_session_factory()()
    try:
        src = KnowledgeSource(
            org_id=seeded_orgs["org_a"],
            project_id=proj_id,
            title="医疗广告审查证明",
            category="广审号与有效期凭证",
        )
        sess.add(src)
        sess.flush()
        sess.add(
            KnowledgeSourceVersion(
                org_id=seeded_orgs["org_a"],
                source_id=src.id,
                version=1,
                content_text="广审证明正文",
                approval_number="沪医广2026-001",
                expires_at=utc_now() + timedelta(days=5),
                status="approved",
            )
        )
        sess.commit()
    finally:
        sess.close()

    attempts = {"n": 0}

    def flaky_webhook(**kwargs):
        attempts["n"] += 1
        if attempts["n"] == 1:
            return False, "HTTP_500"
        return True, "HTTP_200"

    monkeypatch.setattr(expiry_alerts, "send_expiry_alert_webhook", flaky_webhook)

    sess = get_session_factory()()
    try:
        # 1st attempt fails -> must NOT write expiry_alerted dedup log
        r1 = expiry_alerts.check_expiring_credentials_once(sess, org_id=seeded_orgs["org_a"], project_id=proj_id)
        assert r1["webhook_sent"] is False
        assert r1["alerted_count"] == 0

        # 2nd attempt succeeds -> retries and writes dedup log
        r2 = expiry_alerts.check_expiring_credentials_once(sess, org_id=seeded_orgs["org_a"], project_id=proj_id)
        assert r2["webhook_sent"] is True
        assert r2["alerted_count"] == 1

        # 3rd attempt within 24h is properly deduplicated
        r3 = expiry_alerts.check_expiring_credentials_once(sess, org_id=seeded_orgs["org_a"], project_id=proj_id)
        assert r3["alerted_count"] == 0
        assert attempts["n"] == 2

        failed_logs = list(
            sess.scalars(select(AuditLog).where(AuditLog.action == "kb_source.expiry_alert_failed")).all()
        )
        assert len(failed_logs) == 1
    finally:
        sess.close()


def test_p2_14_and_p2_15_raw_text_limit_and_cn_timezone_expiry(client, seeded_orgs):
    """P2-14: raw_text > 8MB rejected with 413; P2-15: bare date resolves to Asia/Shanghai 23:59:59."""
    # P2-15: 2026-12-31 -> 2026-12-31 23:59:59+08:00 == 2026-12-31 15:59:59 UTC
    parsed = _parse_date_value("2026-12-31")
    assert parsed == datetime(2026, 12, 31, 15, 59, 59, tzinfo=timezone.utc)

    # P2-14: oversized raw_text returns 413
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    proj_id = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token_a),
        json={"name": "超长文本测试院", "brand_name": "星悦医美", "clinic_name": "星悦院", "city": "上海"},
    ).json()["id"]
    huge_text = "A" * (600 * 1024)
    res = client.post(
        f"/api/v1/kb/projects/{proj_id}/sources/import-file",
        headers=_headers(token_a),
        data={"raw_text": huge_text, "dry_run": "true"},
    )
    assert res.status_code == 413
