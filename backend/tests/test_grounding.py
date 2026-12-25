"""GroundingAgent (步骤 1): relevance, validity, budget, gaps, snapshot integrity, sign-off re-check."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from backend.app.core.database import get_session_factory, utc_now
from backend.app.core.models import KnowledgeSource, KnowledgeSourceVersion, ModelCallLog
from backend.app.infra.model_gateway.gateway import ModelResult

LICENSE = ("成都院执业许可证", "机构执业资质", "卫健委核准具备美容外科执业资质，具体方案须面诊评估。")
AD = ("广告审查批准文号", "广审号与有效期凭证", "成都市场监管局核发医疗广告审查证明，文号见批号字段。")
EYE = ("双眼皮修复适用边界", "项目适用边界与禁忌症", "双眼皮修复需评估上睑条件；孕期、瘢痕体质及凝血异常者不宜进行。")
HAIR = ("植发项目适用边界", "项目适用边界与禁忌症", "植发需评估供区毛囊密度与脱发类型，活动期脱发者须先治疗。")
QUESTION = "成都双眼皮修复面诊要查哪些资质？"


def _h(client, email="admin_a@test.local", pw="PassA@123"):
    res = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _project(client, h):
    p = client.post(
        "/api/v1/geo/projects",
        headers=h,
        json={"name": "成都院", "city": "成都", "clinic_name": "星悦成都院", "brand_name": "星悦医美", "doctor_names": ["陈医师"]},
    ).json()
    q = client.post(
        f"/api/v1/geo/projects/{p['id']}/monitor/questions", headers=h, json={"items": [{"text": QUESTION}]}
    ).json()[0]
    return p["id"], q["id"]


def _source(client, h, pid, spec, approve=True, **extra):
    title, category, text = spec
    body = {"title": title, "category": category, "content_text": text, **extra}
    src = client.post(f"/api/v1/kb/projects/{pid}/sources", headers=h, json=body)
    assert src.status_code in (200, 201), src.text
    src = src.json()
    if approve:
        assert client.post(f"/api/v1/kb/projects/{pid}/sources/{src['id']}/approve", headers=h).status_code == 200
    return src


def _preview(client, h, pid, qid=None):
    url = f"/api/v1/geo/projects/{pid}/workflow/agents/grounding/preview"
    res = client.get(url + (f"?question_id={qid}" if qid else ""), headers=h)
    assert res.status_code == 200, res.text
    return res.json()


def test_only_facts_related_to_the_question_are_selected(client, seeded_orgs):
    h = _h(client)
    pid, qid = _project(client, h)
    for spec in (LICENSE, AD, EYE, HAIR):
        _source(client, h, pid, spec)
    data = _preview(client, h, pid, qid)
    chosen = {f["title"] for f in data["selected"]}
    assert chosen == {LICENSE[0], AD[0], EYE[0]}
    assert [e["reason_code"] for e in data["excluded"] if e["title"] == HAIR[0]] == ["low_relevance"]
    assert data["blocked"] is False and data["snapshot_hash"]
    # without a question, the whole valid pool is shown
    assert _preview(client, h, pid)["count"] == 4


def test_missing_critical_category_is_reported_and_told_to_the_model(client, seeded_orgs):
    from backend.app.modules.geo_workflow import grounding

    h = _h(client)
    pid, qid = _project(client, h)
    _source(client, h, pid, LICENSE)
    data = _preview(client, h, pid, qid)
    assert "项目适用边界与禁忌症" in data["gaps"]
    assert any(w["code"] == "critical_gap" for w in data["warnings"])
    sess = get_session_factory()()
    try:
        from backend.app.core.models import GeoProject, GeoQuestion

        project = sess.get(GeoProject, pid)
        report = grounding.build_grounding(sess, project.org_id, project, sess.get(GeoQuestion, qid))
        _, gap_notice = grounding.render_prompt_blocks(report)
    finally:
        sess.close()
    assert "项目适用边界与禁忌症" in gap_notice and "不得作任何具体陈述" in gap_notice


def test_task_is_blocked_when_nothing_is_relevant(client, seeded_orgs):
    h = _h(client)
    pid, qid = _project(client, h)
    _source(client, h, pid, HAIR)  # approved, but unrelated and no licence
    res = client.post(f"/api/v1/geo/projects/{pid}/workflow/tasks", headers=h, json={"question_id": qid})
    task = res.json()
    assert task["status"] == "blocked_missing_facts"
    assert "不相关" in task["missing_facts"][0]
    assert _preview(client, h, pid, qid)["blocked"] is True


def test_expired_and_revoked_sources_are_excluded_with_reasons(client, seeded_orgs):
    h = _h(client)
    pid, qid = _project(client, h)
    _source(client, h, pid, LICENSE)
    old = _source(client, h, pid, AD)
    gone = _source(client, h, pid, EYE)
    assert client.post(f"/api/v1/kb/projects/{pid}/sources/{gone['id']}/revoke", headers=h).status_code == 200
    sess = get_session_factory()()
    try:
        ver = sess.scalar(select(KnowledgeSourceVersion).where(KnowledgeSourceVersion.source_id == old["id"]))
        ver.expires_at = utc_now() - timedelta(days=2)
        sess.commit()
    finally:
        sess.close()
    data = _preview(client, h, pid, qid)
    reasons = {e["title"]: e["reason_code"] for e in data["excluded"]}
    assert reasons[AD[0]] == "expired" and reasons[EYE[0]] == "revoked"
    assert {f["title"] for f in data["selected"]} == {LICENSE[0]}
    assert any(w["code"] == "excluded_invalid" for w in data["warnings"])


def test_revoked_newest_version_revokes_the_whole_source(client, seeded_orgs):
    h = _h(client)
    pid, qid = _project(client, h)
    src = _source(client, h, pid, LICENSE)
    _source(client, h, pid, EYE)
    v2 = client.post(
        f"/api/v1/kb/projects/{pid}/sources/{src['id']}/versions",
        headers=h,
        json={"content_text": "新版许可证内容：核准科目调整，具体以面诊评估为准。"},
    )
    assert v2.status_code in (200, 201), v2.text
    assert client.post(f"/api/v1/kb/projects/{pid}/sources/{src['id']}/approve", headers=h).status_code == 200
    assert client.post(f"/api/v1/kb/projects/{pid}/sources/{src['id']}/revoke", headers=h).status_code == 200
    data = _preview(client, h, pid, qid)
    # Same rule as monitoring/exports: never fall back to an older approved version.
    assert all(f["title"] != LICENSE[0] for f in data["selected"])
    assert any(e["title"] == LICENSE[0] and e["reason_code"] == "revoked" for e in data["excluded"])


def test_prompt_is_bounded_and_snapshot_hash_tracks_content(client, seeded_orgs):
    h = _h(client)
    pid, qid = _project(client, h)
    lic = _source(client, h, pid, LICENSE)
    long_text = "双眼皮修复适用边界说明。" * 400
    _source(client, h, pid, ("双眼皮修复长文档", "项目适用边界与禁忌症", long_text))
    for i in range(14):
        _source(client, h, pid, (f"双眼皮修复术前须知{i}", "项目适用边界与禁忌症", f"双眼皮修复术前须知第{i}条：需面诊评估。"))
    first = _preview(client, h, pid, qid)
    assert len(first["selected"]) <= 10
    assert any(e["reason_code"] == "over_budget" for e in first["excluded"])
    long_item = next((f for f in first["selected"] if f["title"] == "双眼皮修复长文档"), None)
    if long_item:
        assert long_item["truncated"] is True
    assert _preview(client, h, pid, qid)["snapshot_hash"] == first["snapshot_hash"]
    assert client.post(
        f"/api/v1/kb/projects/{pid}/sources/{lic['id']}/versions", headers=h, json={"content_text": "执业许可证新版内容：核准科目已更新。"}
    ).status_code in (200, 201)
    assert client.post(f"/api/v1/kb/projects/{pid}/sources/{lic['id']}/approve", headers=h).status_code == 200
    assert _preview(client, h, pid, qid)["snapshot_hash"] != first["snapshot_hash"]


def test_signoff_is_blocked_if_a_cited_fact_is_revoked_after_drafting(client, seeded_orgs, monkeypatch):
    h = _h(client)
    pid, qid = _project(client, h)
    lic = _source(client, h, pid, LICENSE)
    _source(client, h, pid, EYE)

    def fake_model(db, *, org_id, project_id, tier, operation, system_prompt, user_prompt):
        assert "[1]" in user_prompt and LICENSE[0] in user_prompt  # frozen facts reach the model, numbered
        db.add(
            ModelCallLog(org_id=org_id, project_id=project_id, tier=tier, provider="deepseek", model="m", operation=operation,
                         prompt_tokens=1, completion_tokens=1, latency_ms=1, outcome="ok")
        )
        db.flush()
        return ModelResult(provider="deepseek", model="m", content="# 指南\n\n本院具备美容外科资质 [1]，具体方案须面诊评估。",
                           prompt_tokens=1, completion_tokens=1, latency_ms=1)

    monkeypatch.setattr("backend.app.modules.geo_workflow.service.call_tiered_model", fake_model)
    base = f"/api/v1/geo/projects/{pid}/workflow"
    task = client.post(f"{base}/tasks", headers=h, json={"question_id": qid}).json()
    assert task["events"][0]["payload"]["snapshot_hash"]
    run = client.post(f"{base}/tasks/{task['id']}/run", headers=h, json={"template_type": "pdp_decision", "channel": "official_web"})
    assert run.status_code == 200, run.text
    draft = run.json()["draft"]
    snap = draft["source_snapshots"][0]
    assert snap["content_sha256"] and snap["version_id"]
    rep = client.get(f"{base}/tasks/{task['id']}/grounding", headers=h).json()
    assert rep["report"]["snapshot_hash"] and rep["report"]["coverage"]

    assert client.post(f"/api/v1/kb/projects/{pid}/sources/{lic['id']}/revoke", headers=h).status_code == 200
    res = client.post(f"{base}/drafts/{draft['id']}/approve", headers=h)
    assert res.status_code == 409 and LICENSE[0] in res.json()["detail"]


def test_grounding_preview_for_unknown_question_is_404_and_isolated(client, seeded_orgs):
    h = _h(client)
    other = _h(client, "admin_b@test.local", "PassB@123")
    pid, qid = _project(client, h)
    assert client.get(f"/api/v1/geo/projects/{pid}/workflow/agents/grounding/preview?question_id=nope", headers=h).status_code == 404
    assert client.get(f"/api/v1/geo/projects/{pid}/workflow/agents/grounding/preview?question_id={qid}", headers=other).status_code in (403, 404)


def test_task_grounding_endpoint_404_and_org_isolation(client, seeded_orgs):
    h = _h(client)
    other = _h(client, "admin_b@test.local", "PassB@123")
    pid, qid = _project(client, h)
    _source(client, h, pid, LICENSE)
    task = client.post(f"/api/v1/geo/projects/{pid}/workflow/tasks", headers=h, json={"question_id": qid}).json()
    url = f"/api/v1/geo/projects/{pid}/workflow/tasks/{task['id']}/grounding"
    assert client.get(url, headers=h).status_code == 200
    assert client.get(url.replace(task["id"], "tsk_nope"), headers=h).status_code == 404
    assert client.get(url, headers=other).status_code in (403, 404)
