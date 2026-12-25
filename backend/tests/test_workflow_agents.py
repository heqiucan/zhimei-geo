"""Integration tests for the hardened workflow agents and model gateway.

The model is faked at the gateway boundary (or at httpx.post for gateway tests); everything else
- routing, auth, DB, status machine, audit - is the real application.
"""
from __future__ import annotations

from datetime import timedelta

import httpx
from sqlalchemy import func, select

from backend.app.core.config import get_settings
from backend.app.core.database import get_session_factory, utc_now
from backend.app.core.models import ModelCallLog, Organization
from backend.app.infra.model_gateway import gateway
from backend.app.infra.model_gateway.gateway import ModelGatewayError, ModelResult

CLEAN = "# 成都双眼皮修复资质核验指南\n\n星悦成都院具备美容外科资质 [1]。适用人群与禁忌需由执业医师面诊评估，效果存在个体差异。"
BAD = "# 成都双眼皮修复资质核验指南\n\n星悦成都院具备美容外科资质 [1]，本方案保证永久有效。适用与禁忌以面诊评估为准。"


def _login(client, email="admin_a@test.local", password="PassA@123") -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _project_and_question(client, token: str) -> tuple[str, str]:
    proj = client.post(
        "/api/v1/geo/projects",
        headers=_h(token),
        json={"name": "成都高新院", "city": "成都", "clinic_name": "星悦医疗美容成都院", "brand_name": "星悦医美", "doctor_names": ["陈医师"]},
    ).json()
    q = client.post(
        f"/api/v1/geo/projects/{proj['id']}/monitor/questions",
        headers=_h(token),
        json={"items": [{"text": "成都双眼皮修复面诊要查哪些资质？", "intent": "资质核验", "priority": "high"}]},
    ).json()[0]
    return proj["id"], q["id"]


def _approved_source(client, token: str, project_id: str) -> str:
    src = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_h(token),
        json={
            "title": "成都院执业许可证", "category": "机构执业资质", "approval_number": "CD-PDY-2026",
            "content_text": "卫健委核准具备美容外科执业资质，具体修复方案须面诊评估。",
        },
    ).json()
    assert client.post(f"/api/v1/kb/projects/{project_id}/sources/{src['id']}/approve", headers=_h(token)).status_code == 200
    return src["id"]


def _install_fake_model(monkeypatch, contents: list[str]) -> list[dict]:
    """Replace the model call used by the workflow. The i-th call returns contents[min(i, last)]."""
    calls: list[dict] = []

    def fake(db, *, org_id, project_id, tier, operation, system_prompt, user_prompt):
        calls.append({"operation": operation, "system": system_prompt, "user": user_prompt})
        text = contents[min(len(calls) - 1, len(contents) - 1)]
        db.add(ModelCallLog(org_id=org_id, project_id=project_id, tier=tier, provider="deepseek", model="m",
                            operation=operation, prompt_tokens=100, completion_tokens=50, latency_ms=10, outcome="ok"))
        db.flush()
        return ModelResult(provider="deepseek", model="m", content=text, prompt_tokens=100, completion_tokens=50, latency_ms=10)

    monkeypatch.setattr("backend.app.modules.geo_workflow.service.call_tiered_model", fake)
    return calls


def _ready_task(client, token: str):
    project_id, question_id = _project_and_question(client, token)
    _approved_source(client, token, project_id)
    task = client.post(f"/api/v1/geo/projects/{project_id}/workflow/tasks", headers=_h(token), json={"question_id": question_id}).json()
    return project_id, task


def _run(client, token, project_id, task_id, **body):
    return client.post(
        f"/api/v1/geo/projects/{project_id}/workflow/tasks/{task_id}/run",
        headers=_h(token),
        json={"template_type": "pdp_decision", "channel": "official_web", **body},
    )


# ------------------------------------------------------------------ GroundingAgent
def test_revoked_source_is_not_used_even_if_older_version_is_approved(client, seeded_orgs):
    token = _login(client)
    project_id, question_id = _project_and_question(client, token)
    source_id = _approved_source(client, token, project_id)
    # v2 draft becomes the current version, then the current version is revoked.
    assert client.post(
        f"/api/v1/kb/projects/{project_id}/sources/{source_id}/versions", headers=_h(token),
        json={"content_text": "更新版内容，等待审核。", "approval_number": "CD-PDY-2027"},
    ).status_code == 201
    assert client.post(f"/api/v1/kb/projects/{project_id}/sources/{source_id}/revoke", headers=_h(token)).status_code == 200

    preview = client.get(f"/api/v1/geo/projects/{project_id}/workflow/agents/grounding/preview", headers=_h(token)).json()
    assert preview["count"] == 0
    task = client.post(f"/api/v1/geo/projects/{project_id}/workflow/tasks", headers=_h(token), json={"question_id": question_id}).json()
    assert task["status"] == "blocked_missing_facts"


# ------------------------------------------------------------------ pipeline guards
def test_completed_run_cannot_be_repeated_and_costs_one_call(client, seeded_orgs, monkeypatch):
    token = _login(client)
    calls = _install_fake_model(monkeypatch, [CLEAN])
    project_id, task = _ready_task(client, token)

    first = _run(client, token, project_id, task["id"])
    assert first.status_code == 200, first.text
    again = _run(client, token, project_id, task["id"])
    assert again.status_code == 409
    assert len(calls) == 1  # no duplicate paid generation
    drafts = client.get(f"/api/v1/geo/projects/{project_id}/workflow/drafts", headers=_h(token)).json()
    assert len(drafts) == 1


def test_failed_task_can_be_retried(client, seeded_orgs, monkeypatch):
    token = _login(client)
    project_id, task = _ready_task(client, token)

    def boom(db, **kwargs):
        raise ModelGatewayError("upstream down", status_code=502)

    monkeypatch.setattr("backend.app.modules.geo_workflow.service.call_tiered_model", boom)
    failed = _run(client, token, project_id, task["id"])
    assert failed.status_code == 502
    tasks = client.get(f"/api/v1/geo/projects/{project_id}/workflow/tasks", headers=_h(token)).json()
    assert tasks[0]["status"] == "failed"

    _install_fake_model(monkeypatch, [CLEAN])
    assert _run(client, token, project_id, task["id"]).status_code == 200


def test_rejected_draft_allows_regeneration(client, seeded_orgs, monkeypatch):
    token = _login(client)
    _install_fake_model(monkeypatch, [CLEAN])
    project_id, task = _ready_task(client, token)
    draft = _run(client, token, project_id, task["id"]).json()["draft"]
    assert client.post(
        f"/api/v1/geo/projects/{project_id}/workflow/drafts/{draft['id']}/reject", headers=_h(token), json={"reason": "需要补充禁忌说明"}
    ).status_code == 200
    assert _run(client, token, project_id, task["id"]).status_code == 200


# ------------------------------------------------------------------ ContentAgent repair pass
def test_auto_repair_replaces_a_draft_that_violates_redlines(client, seeded_orgs, monkeypatch):
    token = _login(client)
    calls = _install_fake_model(monkeypatch, [BAD, CLEAN])
    project_id, task = _ready_task(client, token)

    res = _run(client, token, project_id, task["id"])
    assert res.status_code == 200, res.text
    draft = res.json()["draft"]
    assert [c["operation"] for c in calls] == ["geo_content_draft", "geo_content_repair"]
    assert "永久有效" not in draft["body_md"]
    assert draft["guardrail_report"]["passed"] is True
    assert draft["guardrail_report"]["repair"]["accepted"] is True
    assert draft["guardrail_report"]["grounding"]["ok"] is True

    content_event = next(e for e in res.json()["task"]["events"] if e["agent_name"] == "ContentAgent")
    assert content_event["payload"]["attempts"] == 2
    assert content_event["payload"]["prompt_tokens"] == 200  # both calls are accounted

    # The repaired, grounded draft can be signed off by the human gate.
    assert client.post(f"/api/v1/geo/projects/{project_id}/workflow/drafts/{draft['id']}/approve", headers=_h(token)).status_code == 200


def test_repair_that_does_not_improve_is_discarded(client, seeded_orgs, monkeypatch):
    token = _login(client)
    calls = _install_fake_model(monkeypatch, [BAD])  # repair returns the same violating text
    project_id, task = _ready_task(client, token)
    draft = _run(client, token, project_id, task["id"]).json()["draft"]
    assert len(calls) == 2 and "永久有效" in draft["body_md"]
    assert draft["guardrail_report"]["passed"] is False
    assert draft["guardrail_report"]["repair"]["accepted"] is False
    assert client.post(f"/api/v1/geo/projects/{project_id}/workflow/drafts/{draft['id']}/approve", headers=_h(token)).status_code == 422


def test_repair_can_be_disabled(client, seeded_orgs, monkeypatch):
    token = _login(client)
    monkeypatch.setattr(get_settings(), "workflow_auto_repair_enabled", False)
    calls = _install_fake_model(monkeypatch, [BAD])
    project_id, task = _ready_task(client, token)
    assert _run(client, token, project_id, task["id"]).status_code == 200
    assert len(calls) == 1


def test_frontend_legacy_template_ids_do_not_break_and_reach_the_prompt(client, seeded_orgs, monkeypatch):
    token = _login(client)
    calls = _install_fake_model(monkeypatch, [CLEAN])
    project_id, task = _ready_task(client, token)
    res = _run(client, token, project_id, task["id"], template_type="compare_matrix", channel="zhihu")
    assert res.status_code == 200, res.text
    assert "横评" in calls[0]["user"] and "知乎" in calls[0]["user"]


# ------------------------------------------------------------------ gateway
def _gateway_env(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "deepseek_api_key", "k")
    monkeypatch.setattr(settings, "model_strong_primary", "deepseek:deepseek-flash")
    monkeypatch.setattr(settings, "model_strong_fallback", "")
    monkeypatch.setattr(gateway, "_sleep", lambda _s: None)


def _ok_response():
    return httpx.Response(200, json={"choices": [{"message": {"content": "好"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


def _call(session, org_id):
    return gateway.call_tiered_model(
        session, org_id=org_id, project_id=None, tier="strong", operation="t", system_prompt="s", user_prompt="u"
    )


def test_gateway_retries_a_transient_error_then_succeeds(client, seeded_orgs, monkeypatch):
    _gateway_env(monkeypatch)
    responses = [httpx.Response(503, text="busy"), _ok_response()]
    posts: list[int] = []
    monkeypatch.setattr(httpx, "post", lambda url, *, headers, json, timeout: (posts.append(1), responses.pop(0))[1])

    session = get_session_factory()()
    try:
        assert _call(session, seeded_orgs["org_a"]).content == "好"
        session.commit()
        outcomes = sorted(session.scalars(select(ModelCallLog.outcome).where(ModelCallLog.org_id == seeded_orgs["org_a"])).all())
        assert outcomes == ["failed", "ok"] and len(posts) == 2
        assert session.get(Organization, seeded_orgs["org_a"]).monthly_token_used == 15
    finally:
        session.close()


def test_gateway_does_not_retry_auth_errors(client, seeded_orgs, monkeypatch):
    _gateway_env(monkeypatch)
    posts: list[int] = []
    monkeypatch.setattr(httpx, "post", lambda url, *, headers, json, timeout: (posts.append(1), httpx.Response(401, text="bad key"))[1])
    session = get_session_factory()()
    try:
        try:
            _call(session, seeded_orgs["org_a"])
            raise AssertionError("expected ModelGatewayError")
        except ModelGatewayError:
            pass
        assert len(posts) == 1
    finally:
        session.close()


def test_token_counter_resets_in_a_new_month(client, seeded_orgs, monkeypatch):
    _gateway_env(monkeypatch)
    monkeypatch.setattr(httpx, "post", lambda url, *, headers, json, timeout: _ok_response())
    session = get_session_factory()()
    try:
        org = session.get(Organization, seeded_orgs["org_a"])
        org.monthly_token_quota, org.monthly_token_used = 1000, 1000  # exhausted last month
        session.add(ModelCallLog(org_id=org.id, tier="strong", provider="deepseek", model="m", operation="old",
                                 outcome="ok", created_at=utc_now() - timedelta(days=62)))
        session.commit()

        assert _call(session, org.id).content == "好"  # would raise the circuit-breaker without the rollover
        session.commit()
        assert session.get(Organization, org.id).monthly_token_used == 15
    finally:
        session.close()


def test_quota_circuit_breaker_still_blocks_within_the_same_month(client, seeded_orgs, monkeypatch):
    _gateway_env(monkeypatch)
    monkeypatch.setattr(httpx, "post", lambda url, *, headers, json, timeout: _ok_response())
    session = get_session_factory()()
    try:
        org = session.get(Organization, seeded_orgs["org_a"])
        org.monthly_token_quota, org.monthly_token_used = 1000, 1000
        session.add(ModelCallLog(org_id=org.id, tier="strong", provider="deepseek", model="m", operation="recent", outcome="ok"))
        session.commit()
        try:
            _call(session, org.id)
            raise AssertionError("expected quota circuit-breaker")
        except ModelGatewayError as exc:
            assert exc.status_code == 400
    finally:
        session.close()
