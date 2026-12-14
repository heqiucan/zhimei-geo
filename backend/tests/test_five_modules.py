"""Review workflow, publish plans, diagnosis, report date range, and member management."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

CLEAN = "# 资质核验指南\n\n本院具备美容外科执业资质 [1]，具体方案须由执业医师面诊评估。"
RISKY = "# 指南\n\n本方案保证永久有效，欢迎到院了解。"


def _login(client, email="admin_a@test.local", password="PassA@123") -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _setup(client, headers):
    project = client.post(
        "/api/v1/geo/projects",
        headers=headers,
        json={"name": "成都院", "city": "成都", "brand_name": "星悦医美", "competitors": ["竞品乙"]},
    ).json()
    question = client.post(
        f"/api/v1/geo/projects/{project['id']}/monitor/questions",
        headers=headers,
        json={"items": [{"text": "成都双眼皮修复要查哪些资质？"}]},
    ).json()[0]
    return project["id"], question["id"]


def test_review_workflow_comments_reject_and_publish_plan(client, seeded_orgs):
    admin = _login(client)
    other = _login(client, "admin_b@test.local", "PassB@123")
    pid, qid = _setup(client, admin)
    base = f"/api/v1/geo/projects/{pid}/workflow/drafts"

    created = client.post(base, headers=admin, json={"question_id": qid, "title": "修复资质指南", "body_md": CLEAN})
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["status"] == "draft"
    one = f"{base}/{draft['id']}"

    # A draft cannot be approved or rejected before submission
    assert client.post(f"{one}/approve", headers=admin).status_code == 409
    assert client.post(f"{one}/reject", headers=admin, json={"reason": "不行"}).status_code == 409
    assert client.post(f"{one}/submit", headers=admin).json()["status"] == "in_review"
    assert client.post(f"{one}/submit", headers=admin).status_code == 409

    rejected = client.post(f"{one}/reject", headers=admin, json={"reason": "缺少禁忌提示"}).json()
    assert rejected["status"] == "rejected" and rejected["rejection_reason"] == "缺少禁忌提示"
    assert client.post(f"{one}/submit", headers=admin).status_code == 409  # must edit first

    revised = client.post(f"{one}/revisions", headers=admin, json={"body_md": CLEAN + "\n孕期禁做。"}).json()
    assert revised["status"] == "in_review" and revised["rejection_reason"] is None
    commented = client.post(f"{one}/comments", headers=admin, json={"body": "已补充"})
    assert commented.status_code == 201

    future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    plan_body = {"channel": "zhihu", "scheduled_at": future}
    assert client.post(f"{one}/publish-plans", headers=admin, json=plan_body).status_code == 400  # not approved
    assert client.post(f"{one}/approve", headers=admin).json()["status"] == "approved"
    past = {"channel": "zhihu", "scheduled_at": "2020-01-01T00:00:00Z"}
    assert client.post(f"{one}/publish-plans", headers=admin, json=past).status_code == 422
    planned = client.post(f"{one}/publish-plans", headers=admin, json=plan_body).json()
    assert planned["publish_plans"][0]["status"] == "planned"
    assert planned["publish_plans"][0]["scheduled_at"].endswith("+00:00")

    bad_url = {"channel": "zhihu", "published_url": "javascript:alert(1)"}
    assert client.post(f"{one}/publications", headers=admin, json=bad_url).status_code == 422
    published = client.post(
        f"{one}/publications", headers=admin, json={"channel": "zhihu", "published_url": "https://zhihu.com/p/1"}
    ).json()
    assert published["status"] == "published" and published["publish_plans"][0]["status"] == "done"
    assert [c["kind"] for c in published["comments"]] == ["submit", "reject", "submit", "comment", "approve"]
    assert client.post(f"{one}/reject", headers=admin, json={"reason": "太晚了"}).status_code == 409

    # Editing approved content voids its open plans
    again = client.post(f"{one}/publish-plans", headers=admin, json=plan_body).json()
    plan_id = [p for p in again["publish_plans"] if p["status"] == "planned"][0]["id"]
    edited = client.post(f"{one}/revisions", headers=admin, json={"body_md": CLEAN, "submit": False}).json()
    assert edited["status"] == "draft"
    assert {p["status"] for p in edited["publish_plans"]} == {"done", "cancelled"}
    assert client.delete(f"{one}/publish-plans/{plan_id}", headers=admin).status_code == 409

    # Filtering and pagination
    client.post(base, headers=admin, json={"question_id": qid, "title": "另一篇", "body_md": RISKY, "submit": True})
    page = client.get(f"{base}?limit=1", headers=admin)
    assert len(page.json()) == 1 and page.headers["X-Total-Count"] == "2"
    assert [d["title"] for d in client.get(f"{base}?status=in_review", headers=admin).json()] == ["另一篇"]
    assert [d["title"] for d in client.get(f"{base}?q=修复", headers=admin).json()] == ["修复资质指南"]
    assert client.get(f"{base}?q=%25", headers=admin).json() == []
    assert client.get(f"{base}?status=nope", headers=admin).status_code == 422

    # Tenant isolation
    assert client.post(f"{one}/reject", headers=other, json={"reason": "越权"}).status_code == 404


def test_roles_are_enforced_on_review_actions(client, seeded_orgs):
    admin = _login(client)
    pid, qid = _setup(client, admin)
    made = client.post(
        "/api/v1/auth/members",
        headers=admin,
        json={"email": "op@test.local", "full_name": "运营", "password": "PassOp@123", "role": "operator", "allowed_project_ids": ["*"]},
    )
    assert made.status_code == 201, made.text
    operator = _login(client, "op@test.local", "PassOp@123")
    base = f"/api/v1/geo/projects/{pid}/workflow/drafts"
    draft = client.post(
        base, headers=operator, json={"question_id": qid, "title": "稿", "body_md": CLEAN, "submit": True}
    ).json()
    assert client.post(f"{base}/{draft['id']}/approve", headers=operator).status_code == 403
    assert client.post(f"{base}/{draft['id']}/reject", headers=operator, json={"reason": "无权"}).status_code == 403

    # Role change applies immediately, even with an old token
    assert client.patch(f"/api/v1/auth/members/{made.json()['membership_id']}", headers=admin,
                        json={"role": "viewer"}).status_code == 200
    assert client.post(f"{base}/{draft['id']}/comments", headers=operator, json={"body": "x"}).status_code == 403


def test_diagnosis_report_dates_and_missing_keys(client, seeded_orgs, monkeypatch):
    admin = _login(client)
    pid, qid = _setup(client, admin)
    root = f"/api/v1/geo/projects/{pid}"

    empty = client.get(f"{root}/reports/diagnosis", headers=admin).json()
    assert empty["mention_rate"] is None
    assert {i["code"] for i in empty["issues"]} == {"no_facts", "no_samples"}

    # No keys: clear configuration error and nothing stored
    from backend.app.core.config import get_settings

    for name in ("deepseek_api_key", "ernie_api_key"):
        monkeypatch.setattr(get_settings(), name, "")
    res = client.post(f"{root}/monitor/batches/online", headers=admin, json={"platforms": ["deepseek", "ernie"]})
    assert res.status_code == 400 and "API Key" in res.json()["detail"]
    assert client.get(f"{root}/monitor/batches", headers=admin).json() == []
    platforms = client.get(f"{root}/monitor/summary", headers=admin).json()["platforms"]
    assert "ernie" in [p["id"] for p in platforms]

    # AI drafting without a key reports the missing configuration and saves no content
    monkeypatch.setattr(get_settings(), "model_strong_fallback", "")
    monkeypatch.setattr(get_settings(), "model_strong_primary", "deepseek:deepseek-chat")
    src = client.post(
        f"/api/v1/kb/projects/{pid}/sources",
        headers=admin,
        json={"title": "资质", "category": "机构执业资质", "approval_number": "X-1", "content_text": "具备执业资质。"},
    ).json()
    client.post(f"/api/v1/kb/projects/{pid}/sources/{src['id']}/approve", headers=admin)
    task = client.post(f"{root}/workflow/tasks", headers=admin, json={"question_id": qid}).json()
    run = client.post(f"{root}/workflow/tasks/{task['id']}/run", headers=admin, json={})
    assert run.status_code == 400 and "API Key" in run.json()["detail"]
    assert client.get(f"{root}/workflow/drafts", headers=admin).json() == []
    client.post(f"/api/v1/kb/projects/{pid}/sources/{src['id']}/revoke", headers=admin)

    client.post(
        f"{root}/monitor/observations/manual",
        headers=admin,
        json={"question_id": qid, "platform": "豆包", "answer_text": "可以看看竞品乙。", "citation_urls": []},
    )
    found = client.get(f"{root}/reports/diagnosis", headers=admin).json()
    codes = {i["code"] for i in found["issues"]}
    assert {"low_mention", "missed_questions", "competitor_ahead"} <= codes
    assert found["mention_rate"] == 0.0

    today = (datetime.now(timezone.utc) + timedelta(hours=8)).date()
    inside = client.get(f"{root}/reports/summary?date_from={today}&date_to={today}", headers=admin).json()
    assert inside["total_observations"] == 1
    outside = client.get(f"{root}/reports/summary?date_to={today - timedelta(days=1)}", headers=admin).json()
    assert outside["total_observations"] == 0 and outside["mention_rate"] is None
    assert client.get(f"{root}/reports/summary?date_from={today}&date_to=2020-01-01", headers=admin).status_code == 422
    export = client.get(f"{root}/reports/export/markdown?date_from={today}", headers=admin)
    assert export.status_code == 200 and str(today) in export.json()["content_md"]
    assert client.get(f"{root}/reports/diagnosis?batch_id=bat_nope", headers=admin).status_code == 404


def test_member_organisation_and_campus_management(client, seeded_orgs):
    admin = _login(client)
    other = _login(client, "admin_b@test.local", "PassB@123")
    pid, qid = _setup(client, admin)
    foreign, _ = _setup(client, other)

    def add(email, **extra):
        return client.post(
            "/api/v1/auth/members",
            headers=admin,
            json={"email": email, "full_name": "成员", "password": "PassM@123", "role": "operator", "allowed_project_ids": ["*"], **extra},
        )

    assert add("x@test.local", allowed_project_ids=[foreign]).status_code == 400
    first = add("one@test.local").json()  # org A has 2 seats
    url = f"/api/v1/auth/members/{first['membership_id']}"
    edited = client.patch(url, headers=admin, json={"full_name": "新名字", "allowed_project_ids": [pid]}).json()
    assert edited["full_name"] == "新名字" and edited["allowed_project_ids"] == [pid]
    assert client.patch(url, headers=other, json={"role": "viewer"}).status_code == 404

    # Reactivating must respect the seat limit
    client.patch(f"{url}/status", headers=admin, json={"is_active": False})
    assert add("two@test.local").status_code == 201
    assert client.patch(f"{url}/status", headers=admin, json={"is_active": True}).status_code == 400

    me = [m for m in client.get("/api/v1/auth/members", headers=admin).json() if m["email"] == "admin_a@test.local"][0]
    assert client.patch(f"/api/v1/auth/members/{me['membership_id']}", headers=admin,
                        json={"role": "viewer"}).status_code == 400

    renamed = client.patch("/api/v1/auth/organization", headers=admin, json={"name": "新集团名"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "新集团名"

    off = client.patch(f"/api/v1/geo/projects/{pid}", headers=admin, json={"status": "archived"})
    assert off.json()["status"] == "archived"
    blocked = client.post(f"/api/v1/geo/projects/{pid}/workflow/tasks", headers=admin, json={"question_id": qid})
    assert blocked.status_code == 400
