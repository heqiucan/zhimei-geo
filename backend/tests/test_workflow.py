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
        assert call_count == 1
    finally:
        session.close()

    assert client.get(f"/api/v1/geo/projects/{project_id}/workflow/tasks", headers=_headers(token_b)).status_code == 404
    assert client.get(f"/api/v1/geo/projects/{project_id}/workflow/drafts", headers=_headers(token_b)).status_code == 404
