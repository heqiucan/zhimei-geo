"""Tests for Module 6 (Tiered Model Gateway, 5-Step Workflow, Guardrail Approval Gate & Publications)."""
from __future__ import annotations

from sqlalchemy import func, select

from backend.app.core.database import get_session_factory
from backend.app.core.models import ModelCallLog
from backend.app.infra.model_gateway.gateway import ModelResult


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _setup_project_and_question(client, token: str) -> tuple[str, str]:
    proj = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token),
        json={
            "name": "成都高新院 · 眼鼻修复",
            "city": "成都",
            "clinic_name": "星悦医疗美容成都院",
            "brand_name": "星悦医美",
            "doctor_names": ["陈医师"],
        },
    ).json()
    q = client.post(
        f"/api/v1/geo/projects/{proj['id']}/monitor/questions",
        headers=_headers(token),
        json={"items": [{"text": "成都双眼皮修复面诊要查哪些资质？", "intent": "资质核验", "priority": "high"}]},
    ).json()[0]
    return proj["id"], q["id"]


def test_workflow_blocks_without_approved_facts_and_enforces_guardrail_gate(client, seeded_orgs, monkeypatch):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    project_id, question_id = _setup_project_and_question(client, token_a)

    # 1. Creating a task with ZERO approved facts must block strictly
    t_res = client.post(
        f"/api/v1/geo/projects/{project_id}/workflow/tasks",
        headers=_headers(token_a),
        json={"question_id": question_id},
    )
    assert t_res.status_code == 201, t_res.text
    task = t_res.json()
    assert task["status"] == "blocked_missing_facts"
    assert len(task["missing_facts"]) == 1

    # Running a blocked task without approving facts must return 400
    blocked_run = client.post(
        f"/api/v1/geo/projects/{project_id}/workflow/tasks/{task['id']}/run",
        headers=_headers(token_a),
        json={"template_type": "pdp_decision", "channel": "official_web"},
    )
    assert blocked_run.status_code == 400

    # 2. Add & approve one authoritative medical source
    src = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(token_a),
        json={
            "title": "成都院执业许可证与美容外科核准科目",
            "category": "机构执业资质",
            "approval_number": "CD-PDY-2026",
            "content_text": "卫健委核准具备美容外科执业资质，陈医师具备美容主诊医师备案，具体修复方案须面诊评估。",
        },
    ).json()
    assert client.post(
        f"/api/v1/kb/projects/{project_id}/sources/{src['id']}/approve",
        headers=_headers(token_a),
    ).status_code == 200

    # 3. Mock ModelGateway returning text that intentionally violates medical ad redline ("永久有效")
    def fake_model_call(db, *, org_id, project_id, tier, operation, system_prompt, user_prompt):
        db.add(
            ModelCallLog(
                org_id=org_id,
                project_id=project_id,
                tier=tier,
                provider="deepseek",
                model="deepseek-chat",
                operation=operation,
                prompt_tokens=300,
                completion_tokens=200,
                latency_ms=420,
                outcome="ok",
            )
        )
        db.flush()
        return ModelResult(
            provider="deepseek",
            model="deepseek-chat",
            content="# 成都双眼皮修复资质核验指南\n\n星悦成都院具备美容外科资质 [1]，本方案保证永久有效。",
            prompt_tokens=300,
            completion_tokens=200,
            latency_ms=420,
        )

    monkeypatch.setattr("backend.app.modules.geo_workflow.service.call_tiered_model", fake_model_call)

    run_res = client.post(
        f"/api/v1/geo/projects/{project_id}/workflow/tasks/{task['id']}/run",
        headers=_headers(token_a),
        json={"template_type": "pdp_decision", "channel": "official_web"},
    )
    assert run_res.status_code == 200, run_res.text
    draft = run_res.json()["draft"]
    assert draft["current_revision"] == 1
    assert len(draft["source_snapshots"]) == 1
    assert draft["guardrail_report"]["passed"] is False

    # 4. Approving a draft with redline violations MUST fail (422)
    bad_approve = client.post(
        f"/api/v1/geo/projects/{project_id}/workflow/drafts/{draft['id']}/approve",
        headers=_headers(token_a),
    )
    assert bad_approve.status_code == 422

    # Recording publication before approval MUST fail (400)
    early_pub = client.post(
        f"/api/v1/geo/projects/{project_id}/workflow/drafts/{draft['id']}/publications",
        headers=_headers(token_a),
        json={"channel": "official_web", "published_url": "https://clinic.example.com/guide"},
    )
    assert early_pub.status_code == 400

    # 5. Save clean revision v2 -> preserves v1 in previous_body_md -> approval passes -> publication recorded
    rev2 = client.post(
        f"/api/v1/geo/projects/{project_id}/workflow/drafts/{draft['id']}/revisions",
        headers=_headers(token_a),
        json={
            "body_md": "# 成都双眼皮修复资质核验指南\n\n星悦成都院具备美容外科执业资质 [1]，具体方案与恢复期存在个体差异，须由执业医师面诊评估。"
        },
    )
    assert rev2.status_code == 201, rev2.text
    assert rev2.json()["current_revision"] == 2
    assert "永久有效" in (rev2.json()["previous_body_md"] or "")
    assert rev2.json()["guardrail_report"]["passed"] is True

    approved = client.post(
        f"/api/v1/geo/projects/{project_id}/workflow/drafts/{draft['id']}/approve",
        headers=_headers(token_a),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"

    published = client.post(
        f"/api/v1/geo/projects/{project_id}/workflow/drafts/{draft['id']}/publications",
        headers=_headers(token_a),
        json={"channel": "zhihu", "published_url": "https://www.zhihu.com/question/999"},
    )
    assert published.status_code == 201, published.text
    assert published.json()["status"] == "published"
    assert len(published.json()["publications"]) == 1

    # Verify sys_model_calls accounting & cross-tenant isolation
    session = get_session_factory()()
    try:
        call_count = session.scalar(select(func.count(ModelCallLog.id)).where(ModelCallLog.org_id == seeded_orgs["org_a"]))
        # 1 draft call + 1 bounded auto-repair attempt (the fake model returns the same redline text,
        # so the repair is discarded and the original draft is kept for the human reviewer)
        assert call_count == 2
    finally:
        session.close()

    assert client.get(f"/api/v1/geo/projects/{project_id}/workflow/tasks", headers=_headers(token_b)).status_code == 404
    assert client.get(f"/api/v1/geo/projects/{project_id}/workflow/drafts", headers=_headers(token_b)).status_code == 404


def test_agents_overview_and_try_it_endpoints(client, seeded_orgs):
    token = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    project_id, question_id = _setup_project_and_question(client, token)
    base = f"/api/v1/geo/projects/{project_id}/workflow"

    # Empty project: five agents, grounding blocked, no activity
    res = client.get(f"{base}/agents", headers=_headers(token))
    assert res.status_code == 200, res.text
    data = res.json()
    assert [a["id"] for a in data["agents"]] == ["grounding", "diagnosis", "content", "compliance", "human_review"]
    grounding = data["agents"][0]
    assert grounding["health"] == "blocked"
    assert grounding["stats"]["runs"] == 0 and grounding["stats"]["success_rate"] is None
    assert data["activity"] == []

    # A blocked task produces one grounding event -> stats + activity appear
    client.post(f"{base}/tasks", headers=_headers(token), json={"question_id": question_id})
    data = client.get(f"{base}/agents", headers=_headers(token)).json()
    g = data["agents"][0]["stats"]
    assert g["runs"] == 1 and g["blocked"] == 1 and g["success_rate"] == 0.0
    assert data["total_tasks"] == 1 and len(data["activity"]) == 1
    assert data["activity"][0]["agent_id"] == "grounding"

    # Grounding preview reflects approved facts only
    assert client.get(f"{base}/agents/grounding/preview", headers=_headers(token)).json()["count"] == 0
    src = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(token),
        json={"title": "资质", "category": "机构执业资质", "approval_number": "X-1", "content_text": "具备美容外科执业资质，须面诊评估。"},
    ).json()
    client.post(f"/api/v1/kb/projects/{project_id}/sources/{src['id']}/approve", headers=_headers(token))
    prev = client.get(f"{base}/agents/grounding/preview", headers=_headers(token)).json()
    assert prev["count"] == 1 and prev["items"][0]["title"] == "资质"

    # Compliance try-it: flags banned term, passes clean text, validates input
    bad = client.post(f"{base}/agents/compliance/scan", headers=_headers(token), json={"text": "本方案保证永久有效"})
    assert bad.status_code == 200 and bad.json()["passed"] is False and bad.json()["block_count"] >= 1
    ok = client.post(f"{base}/agents/compliance/scan", headers=_headers(token), json={"text": "需面诊评估后确定方案。"})
    assert ok.json()["passed"] is True
    assert client.post(f"{base}/agents/compliance/scan", headers=_headers(token), json={"text": ""}).status_code == 422

    # Tenant isolation
    assert client.get(f"{base}/agents", headers=_headers(token_b)).status_code == 404


def test_gateway_overview_quota_routes_usage_and_alerts(client, seeded_orgs):
    from backend.app.core.models import Organization

    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    project_id, _ = _setup_project_and_question(client, token_a)
    base = f"/api/v1/geo/projects/{project_id}/workflow/gateway"

    # Fresh org: zero usage, 14-day zero-filled series, routes for both tiers
    empty = client.get(base, headers=_headers(token_a))
    assert empty.status_code == 200, empty.text
    d0 = empty.json()
    assert [r["tier"] for r in d0["routes"]] == ["fast", "strong"]
    assert len(d0["series"]) == 14 and d0["totals"]["calls"] == 0
    assert d0["quota"]["token_level"] == "ok"

    # Seed gateway logs + push the org counter to 80% of quota
    session = get_session_factory()()
    try:
        org = session.get(Organization, seeded_orgs["org_a"])
        org.monthly_token_quota = 200_000
        org.monthly_token_used = 160_000
        for outcome, p, c, lat in (("ok", 100, 50, 400), ("ok", 200, 100, 600), ("failed", None, None, None)):
            session.add(
                ModelCallLog(
                    org_id=org.id,
                    project_id=project_id,
                    tier="strong",
                    provider="deepseek",
                    model="deepseek-chat",
                    operation="geo_content_draft",
                    prompt_tokens=p,
                    completion_tokens=c,
                    latency_ms=lat,
                    outcome=outcome,
                    error_message="boom" if outcome != "ok" else "",
                )
            )
        session.commit()
    finally:
        session.close()

    d = client.get(base, headers=_headers(token_a)).json()
    assert d["quota"]["token_level"] == "warn" and d["quota"]["token_pct"] == 80.0
    assert d["quota"]["token_remaining"] == 40_000
    assert d["quota"]["project_tokens_this_month"] == 450
    assert d["totals"]["calls"] == 3 and d["totals"]["ok"] == 2 and d["totals"]["failed"] == 1
    assert d["totals"]["success_rate"] == 66.7 and d["totals"]["avg_latency_ms"] == 500
    strong = next(r for r in d["routes"] if r["tier"] == "strong")
    fast = next(r for r in d["routes"] if r["tier"] == "fast")
    assert strong["stats"]["calls"] == 3 and fast["stats"]["calls"] == 0
    assert d["by_operation"][0]["operation"] == "geo_content_draft"
    assert len(d["recent_calls"]) == 3
    titles = [a["title"] for a in d["alerts"]]
    assert "Token 额度已超过 80%" in titles
    assert "额度计数器大于本月实际调用记录" in titles
    assert "Fast 档本月 0 次调用" in titles

    # Tenant isolation
    assert client.get(base, headers=_headers(token_b)).status_code == 404
