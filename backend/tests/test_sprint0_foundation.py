"""Sprint 0 foundation verification: auth, tenant isolation, seats, domain pack, guardrails."""
from sqlalchemy import func, select

from backend.app.core.database import get_session_factory
from backend.app.core.models import AuditLog
from backend.app.infra.guardrails.engine import scan_medical_text


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_health_and_auth_guards(client, seeded_orgs):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["service"] == "zhimei-geo"

    bad = client.post("/api/v1/auth/login", json={"email": "admin_a@test.local", "password": "wrongpassword"})
    assert bad.status_code == 401

    unauth = client.get("/api/v1/geo/projects")
    assert unauth.status_code == 401


def test_multi_tenant_isolation_and_project_crud(client, seeded_orgs):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")

    created = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token_a),
        json={
            "name": "上海院 · 热玛吉专项",
            "city": "上海",
            "clinic_name": "集团A上海静安院",
            "brand_name": "品牌A",
            "brand_aliases": ["品牌A医美"],
            "doctor_names": ["张医师"],
            "official_domains": ["brand-a.example.com"],
            "competitors": ["竞品甲"],
        },
    )
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]

    # Org A sees its project
    list_a = client.get("/api/v1/geo/projects", headers=_headers(token_a))
    assert list_a.status_code == 200
    assert [p["id"] for p in list_a.json()] == [project_id]

    # Org B cannot list, read, update, or access stub sub-resources of Org A's project
    list_b = client.get("/api/v1/geo/projects", headers=_headers(token_b))
    assert list_b.status_code == 200
    assert list_b.json() == []

    assert client.get(f"/api/v1/geo/projects/{project_id}", headers=_headers(token_b)).status_code == 404
    assert (
        client.patch(
            f"/api/v1/geo/projects/{project_id}",
            headers=_headers(token_b),
            json={"name": "越权修改"},
        ).status_code
        == 404
    )
    assert client.get(f"/api/v1/kb/projects/{project_id}/sources", headers=_headers(token_b)).status_code == 404
    assert client.get(f"/api/v1/geo/projects/{project_id}/monitor/summary", headers=_headers(token_b)).status_code == 404
    assert client.get(f"/api/v1/geo/projects/{project_id}/workflow/status", headers=_headers(token_b)).status_code == 404
    assert client.get(f"/api/v1/geo/projects/{project_id}/reports/summary", headers=_headers(token_b)).status_code == 404

    # Org A can access its own foundation stubs
    assert client.get(f"/api/v1/geo/projects/{project_id}/reports/summary", headers=_headers(token_a)).json()["mention_rate"] is None


def test_member_seat_limit_and_immediate_offboarding(client, seeded_orgs):
    token_a = _login(client, "admin_a@test.local", "PassA@123")

    # Org A has max_seats=2 (1 admin already exists), so creating 1 operator succeeds, 2nd fails
    op_res = client.post(
        "/api/v1/auth/members",
        headers=_headers(token_a),
        json={
            "email": "op_a@test.local",
            "full_name": "运营小王",
            "password": "OpPass@123",
            "role": "operator",
        },
    )
    assert op_res.status_code == 201, op_res.text
    membership_id = op_res.json()["membership_id"]

    overflow = client.post(
        "/api/v1/auth/members",
        headers=_headers(token_a),
        json={
            "email": "extra@test.local",
            "full_name": "超额账号",
            "password": "Extra@1234",
            "role": "viewer",
        },
    )
    assert overflow.status_code == 400

    # Operator logs in and works normally
    op_token = _login(client, "op_a@test.local", "OpPass@123")
    assert client.get("/api/v1/auth/me", headers=_headers(op_token)).status_code == 200

    # Admin disables offboarded operator -> existing JWT is immediately rejected
    disable = client.patch(
        f"/api/v1/auth/members/{membership_id}/status",
        headers=_headers(token_a),
        json={"is_active": False},
    )
    assert disable.status_code == 200
    assert client.get("/api/v1/auth/me", headers=_headers(op_token)).status_code == 403

    # Audit trail recorded
    session = get_session_factory()()
    try:
        count = session.scalar(select(func.count(AuditLog.id)).where(AuditLog.org_id == seeded_orgs["org_a"]))
        assert count >= 3
    finally:
        session.close()


def test_domain_pack_and_medical_guardrails(client, seeded_orgs):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    packs = client.get("/api/v1/geo/domain-packs", headers=_headers(token_a))
    assert packs.status_code == 200
    ids = [p["domain_id"] for p in packs.json()]
    assert "medical_aesthetics_cn" in ids

    risky = scan_medical_text("本院热玛吉永久有效、100%安全，查看术前术后对比请联系13812345678。")
    assert risky["passed"] is False
    assert risky["block_count"] >= 4

    safe = scan_medical_text("光电项目需经执业医师面诊评估，恢复期因个体皮肤状态存在差异，具体以院区核准诊疗科目为准。")
    assert safe["passed"] is True
    assert safe["block_count"] == 0


def test_alembic_upgrade_head_creates_all_tables(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    db_url = f"sqlite:///{tmp_path / 'alembic_check.sqlite3'}"
    cfg = Config("backend/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    for expected in (
        "sys_organizations",
        "sys_users",
        "sys_memberships",
        "sys_audit_logs",
        "sys_model_calls",
        "geo_projects",
        "kb_sources",
        "kb_source_versions",
        "geo_questions",
        "geo_monitor_batches",
        "geo_observations",
        "geo_tasks",
        "geo_task_events",
        "geo_drafts",
        "geo_draft_revisions",
        "geo_publications",
    ):
        assert expected in tables


def test_dev_auto_login_and_production_guard(client, monkeypatch):
    from backend.app.core.config import get_settings

    # Default APP_ENV=development & DEV_AUTO_LOGIN=true -> auto-seeds fictional demo org on empty DB & mints JWT
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["dev_auto_login"] is True

    res = client.post("/api/v1/auth/dev-session")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["user"]["email"] == "admin@demo-clinic.local"
    assert body["user"]["role"] == "org_admin"

    # Returned JWT unlocks protected project endpoints normally
    projects = client.get("/api/v1/geo/projects", headers=_headers(body["access_token"]))
    assert projects.status_code == 200
    assert len(projects.json()) >= 2

    # Explicitly disabling DEV_AUTO_LOGIN or switching to production returns 404
    monkeypatch.setenv("DEV_AUTO_LOGIN", "false")
    get_settings.cache_clear()
    try:
        assert client.get("/api/health").json()["dev_auto_login"] is False
        assert client.post("/api/v1/auth/dev-session").status_code == 404
    finally:
        monkeypatch.delenv("DEV_AUTO_LOGIN", raising=False)
        get_settings.cache_clear()

    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    try:
        assert client.get("/api/health").json()["dev_auto_login"] is False
        assert client.post("/api/v1/auth/dev-session").status_code == 404
    finally:
        monkeypatch.delenv("APP_ENV", raising=False)
        get_settings.cache_clear()


def test_local_sqlite_fallback_in_dev_only(tmp_path):
    import pytest
    from backend.app.core.bootstrap import initialize_runtime_database
    from backend.app.core.config import Settings
    from backend.app.core.database import get_engine

    unreachable_pg = "postgresql+psycopg://postgres:bad@127.0.0.1:1/nonexistent_db"
    fallback_file = tmp_path / "fallback_dev.sqlite3"

    dev_settings = Settings(
        _env_file=None,
        app_env="development",
        database_url=unreachable_pg,
        dev_auto_login=True,
        allow_local_sqlite_fallback=True,
    )
    mode, reason = initialize_runtime_database(dev_settings, fallback_path=fallback_file)
    try:
        assert mode == "sqlite_fallback"
        assert reason is not None
        assert fallback_file.is_file()
    finally:
        get_engine().dispose()

    prod_settings = Settings(
        _env_file=None,
        app_env="production",
        database_url=unreachable_pg,
        dev_auto_login=True,
        allow_local_sqlite_fallback=True,
    )
    with pytest.raises(Exception):
        initialize_runtime_database(prod_settings, fallback_path=tmp_path / "never_created.sqlite3")
    assert not (tmp_path / "never_created.sqlite3").exists()
