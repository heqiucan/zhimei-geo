"""Reliability of the model gateway (retry) and of workflow runs (one task -> one draft)."""
from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from backend.app.core.config import get_settings
from backend.app.core.database import get_session_factory, utc_now
from backend.app.core.models import GeoDraft, GeoTask
from backend.app.infra.model_gateway import gateway
from backend.app.infra.model_gateway.gateway import ModelGatewayError, ModelResult
from backend.app.modules.geo_workflow import service
from backend.tests.test_grounding import AD, EYE, LICENSE, _h, _project, _source


# ------------------------------------------------------------ workflow run guard

GOOD_DRAFT = "## 双眼皮修复面诊要点\n机构具备美容外科执业资质[1]，适用边界见[3]，具体方案须面诊评估。"


def _fake_model(content=GOOD_DRAFT, boom=None):
    def _f(db, **_kw):
        if boom:
            raise boom
        return ModelResult(provider="deepseek", model="fake", content=content, prompt_tokens=5, completion_tokens=5, latency_ms=1)

    return _f


def _task(client, h, monkeypatch, **fake_kw):
    pid, qid = _project(client, h)
    for spec in (LICENSE, AD, EYE):
        _source(client, h, pid, spec)
    monkeypatch.setattr(service, "call_tiered_model", _fake_model(**fake_kw))
    root = f"/api/v1/geo/projects/{pid}/workflow"
    task = client.post(f"{root}/tasks", headers=h, json={"question_id": qid}).json()
    return pid, root, task


def _run(client, h, root, task):
    return client.post(
        f"{root}/tasks/{task['id']}/run", headers=h, json={"template_type": "pdp_decision", "channel": "official_web"}
    )


def _draft_count(pid) -> int:
    s = get_session_factory()()
    try:
        return len(s.scalars(select(GeoDraft).where(GeoDraft.project_id == pid)).all())
    finally:
        s.close()


def test_running_a_task_twice_gives_one_draft(client, seeded_orgs, monkeypatch):
    h = _h(client)
    pid, root, task = _task(client, h, monkeypatch)
    assert _run(client, h, root, task).status_code == 200
    again = _run(client, h, root, task)
    assert again.status_code == 409 and "已生成草稿" in again.json()["detail"]
    assert _draft_count(pid) == 1


def test_a_rejected_draft_may_be_regenerated(client, seeded_orgs, monkeypatch):
    h = _h(client)
    pid, root, task = _task(client, h, monkeypatch)
    draft = _run(client, h, root, task).json()["draft"]
    rej = client.post(f"{root}/drafts/{draft['id']}/reject", headers=h, json={"reason": "语气需要调整"})
    assert rej.status_code == 200, rej.text
    assert _run(client, h, root, task).status_code == 200
    assert _draft_count(pid) == 2


def test_a_fresh_running_task_is_refused_but_a_stale_one_can_be_rerun(client, seeded_orgs, monkeypatch):
    h = _h(client)
    pid, root, task = _task(client, h, monkeypatch)
    s = get_session_factory()()
    try:
        t = s.get(GeoTask, task["id"])
        t.status = "running"
        s.commit()
    finally:
        s.close()
    busy = _run(client, h, root, task)
    assert busy.status_code == 409 and "正在执行" in busy.json()["detail"]

    s = get_session_factory()()
    try:
        t = s.get(GeoTask, task["id"])
        t.status = "running"
        t.updated_at = utc_now() - service.STALE_RUNNING_AFTER - timedelta(minutes=1)
        s.commit()
    finally:
        s.close()
    assert _run(client, h, root, task).status_code == 200


def test_a_crash_inside_the_pipeline_marks_the_task_failed_and_it_can_be_rerun(client, seeded_orgs, monkeypatch):
    h = _h(client)
    pid, root, task = _task(client, h, monkeypatch, boom=RuntimeError("bug"))
    res = _run(client, h, root, task)
    assert res.status_code == 500 and "内部错误" in res.json()["detail"]
    tasks = client.get(f"{root}/tasks", headers=h).json()
    assert tasks[0]["status"] == "failed"
    assert any(e["status"] == "failed" for e in tasks[0]["events"])
    monkeypatch.setattr(service, "call_tiered_model", _fake_model())
    assert _run(client, h, root, task).status_code == 200


def test_a_model_failure_is_reported_and_the_task_can_be_rerun(client, seeded_orgs, monkeypatch):
    h = _h(client)
    pid, root, task = _task(client, h, monkeypatch, boom=ModelGatewayError("deepseek 额度不足", status_code=400))
    res = _run(client, h, root, task)
    assert res.status_code == 400 and "额度" in res.json()["detail"]
    assert client.get(f"{root}/tasks", headers=h).json()[0]["status"] == "failed"
    monkeypatch.setattr(service, "call_tiered_model", _fake_model())
    assert _run(client, h, root, task).status_code == 200
    assert _draft_count(pid) == 1
