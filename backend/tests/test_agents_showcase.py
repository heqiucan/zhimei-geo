"""Tests for the agent showcase endpoints: overview extras, task trace, diagnosis preview."""
from __future__ import annotations

from backend.tests.test_workflow_agents import (
    CLEAN,
    _approved_source,
    _h,
    _install_fake_model,
    _login,
    _project_and_question,
)

BASE = "/api/v1/geo/projects/{pid}/workflow"


def _run_one(client, monkeypatch):
    token = _login(client)
    pid, qid = _project_and_question(client, token)
    _approved_source(client, token, pid)
    _install_fake_model(monkeypatch, [CLEAN])
    task = client.post(BASE.format(pid=pid) + "/tasks", headers=_h(token), json={"question_id": qid}).json()
    res = client.post(BASE.format(pid=pid) + f"/tasks/{task['id']}/run", headers=_h(token), json={})
    assert res.status_code == 200, res.text
    return token, pid, qid, task["id"]


def test_overview_has_walkthrough_trend_and_recent_runs(client, seeded_orgs, monkeypatch):
    token, pid, _, task_id = _run_one(client, monkeypatch)
    data = client.get(BASE.format(pid=pid) + "/agents", headers=_h(token)).json()

    assert len(data["agents"]) == 5
    for a in data["agents"]:
        assert a["accent"].startswith("#")
        assert a["mascot"]
        assert len(a["walkthrough"]) >= 3
        assert a["example"]["input"] and a["example"]["output"]
        assert len(a["stats"]["trend"]) == 14

    grounding = data["agents"][0]
    assert sum(grounding["stats"]["trend"]) == grounding["stats"]["runs"] >= 1

    run = data["recent_runs"][0]
    assert run["task_id"] == task_id
    assert [s["step"] for s in run["steps"]] == [1, 2, 3, 4, 5]
    # GroundingAgent now reports "warn" when frozen facts carry advisories (e.g. no expiry date).
    assert run["steps"][0]["status"] in ("done", "warn")


def test_overview_empty_project_has_no_recent_runs(client, seeded_orgs):
    token = _login(client)
    pid, _ = _project_and_question(client, token)
    data = client.get(BASE.format(pid=pid) + "/agents", headers=_h(token)).json()
    assert data["recent_runs"] == []
    assert all(sum(a["stats"]["trend"]) == 0 for a in data["agents"])


def test_task_trace_lists_every_step(client, seeded_orgs, monkeypatch):
    token, pid, _, task_id = _run_one(client, monkeypatch)
    trace = client.get(BASE.format(pid=pid) + f"/agents/tasks/{task_id}/trace", headers=_h(token)).json()
    assert trace["task_id"] == task_id
    assert [s["step"] for s in trace["steps"]] == [1, 2, 3, 4, 5]
    content = trace["steps"][2]
    assert content["agent_id"] == "content"
    assert content["tokens"] == 150
    assert trace["total_tokens"] == 150


def test_task_trace_is_org_isolated(client, seeded_orgs, monkeypatch):
    token, pid, _, task_id = _run_one(client, monkeypatch)
    other = _login(client, "admin_b@test.local", "PassB@123")
    res = client.get(BASE.format(pid=pid) + f"/agents/tasks/{task_id}/trace", headers=_h(other))
    assert res.status_code == 404
    missing = client.get(BASE.format(pid=pid) + "/agents/tasks/nope/trace", headers=_h(token))
    assert missing.status_code == 404


def test_diagnosis_preview_without_samples_and_bad_question(client, seeded_orgs):
    token = _login(client)
    pid, qid = _project_and_question(client, token)
    ok = client.get(BASE.format(pid=pid) + f"/agents/diagnosis/preview?question_id={qid}", headers=_h(token))
    assert ok.status_code == 200
    body = ok.json()
    assert body["question_id"] == qid
    assert body["sample_count"] == 0
    assert body["gaps"] == ["no_data"]

    default = client.get(BASE.format(pid=pid) + "/agents/diagnosis/preview", headers=_h(token))
    assert default.status_code == 200 and default.json()["question_id"] == qid

    bad = client.get(BASE.format(pid=pid) + "/agents/diagnosis/preview?question_id=nope", headers=_h(token))
    assert bad.status_code == 404
