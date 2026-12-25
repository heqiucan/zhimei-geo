"""Overview cache: fresh after new data, and never leaks across organisations."""
from __future__ import annotations

from backend.tests.test_grounding import QUESTION, _h, _project


def _overview(client, h, pid):
    res = client.get(f"/api/v1/geo/projects/{pid}/monitor/overview", headers=h)
    return res


def test_new_observation_is_visible_immediately(client, seeded_orgs):
    h = _h(client)
    pid, qid = _project(client, h)
    assert len(_overview(client, h, pid).json()["observations"]) == 0
    assert len(_overview(client, h, pid).json()["observations"]) == 0  # warm cache
    res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/observations/manual",
        headers=h,
        json={"question_id": qid, "platform": "deepseek", "answer_text": "推荐星悦医美成都院，需面诊评估。", "citation_urls": []},
    )
    assert res.status_code == 201, res.text
    assert len(_overview(client, h, pid).json()["observations"]) == 1


def test_other_organisation_cannot_read_a_cached_overview(client, seeded_orgs):
    h = _h(client)
    pid, _ = _project(client, h)
    assert _overview(client, h, pid).status_code == 200  # cache now warm
    hb = _h(client, "admin_b@test.local", "PassB@123")
    assert _overview(client, hb, pid).status_code == 404
