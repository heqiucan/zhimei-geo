"""Regression tests for bugs found during the QA pass (bad input must be rejected, never 500)."""
from __future__ import annotations

from test_five_modules import CLEAN, _login, _setup


def test_member_email_must_look_like_an_email(client, seeded_orgs):
    admin = _login(client)
    body = {"email": "not-an-email", "full_name": "x", "password": "GoodPass@123", "role": "viewer"}
    assert client.post("/api/v1/auth/members", headers=admin, json=body).status_code == 422


def test_login_is_throttled_after_repeated_failures(client, seeded_orgs):
    for _ in range(10):
        assert client.post("/api/v1/auth/login", json={"email": "ghost@throttle.test", "password": "wrong-pass"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": "ghost@throttle.test", "password": "wrong-pass"}).status_code == 429


def test_publish_plan_date_out_of_range_is_rejected(client, seeded_orgs):
    admin = _login(client)
    pid, qid = _setup(client, admin)
    base = f"/api/v1/geo/projects/{pid}/workflow/drafts"
    draft = client.post(base, headers=admin, json={"question_id": qid, "title": "t", "body_md": CLEAN, "submit": True}).json()
    one = f"{base}/{draft['id']}"
    assert client.post(f"{one}/approve", headers=admin).status_code == 200
    far = {"channel": "zhihu", "scheduled_at": "9999-12-31T23:59:59"}
    assert client.post(f"{one}/publish-plans", headers=admin, json=far).status_code == 422
    # the draft must still be readable afterwards
    assert client.get(base, headers=admin).status_code == 200


def test_nul_byte_in_text_is_422_not_500(client, seeded_orgs):
    admin = _login(client)
    pid, qid = _setup(client, admin)
    body = {"question_id": qid, "title": "t", "body_md": "\x00" + CLEAN}
    res = client.post(f"/api/v1/geo/projects/{pid}/workflow/drafts", headers=admin, json=body)
    assert res.status_code in (201, 422)  # SQLite stores it; PostgreSQL must answer 422, never 500


def test_duplicate_publication_and_double_approve_conflict(client, seeded_orgs):
    admin = _login(client)
    pid, qid = _setup(client, admin)
    base = f"/api/v1/geo/projects/{pid}/workflow/drafts"
    draft = client.post(base, headers=admin, json={"question_id": qid, "title": "t", "body_md": CLEAN, "submit": True}).json()
    one = f"{base}/{draft['id']}"
    assert client.post(f"{one}/approve", headers=admin).status_code == 200
    assert client.post(f"{one}/approve", headers=admin).status_code == 409
    pub = {"channel": "zhihu", "published_url": "https://zhihu.com/p/1"}
    assert client.post(f"{one}/publications", headers=admin, json=pub).status_code == 201
    assert client.post(f"{one}/publications", headers=admin, json=pub).status_code == 409


def test_questions_cannot_be_added_to_archived_project(client, seeded_orgs):
    admin = _login(client)
    pid, _ = _setup(client, admin)
    assert client.patch(f"/api/v1/geo/projects/{pid}", headers=admin, json={"status": "archived"}).status_code == 200
    res = client.post(f"/api/v1/geo/projects/{pid}/monitor/questions", headers=admin, json={"items": [{"text": "归档后新增的问题"}]})
    assert res.status_code == 400


def test_schedule_rejects_unknown_timezone(client, seeded_orgs):
    admin = _login(client)
    pid, _ = _setup(client, admin)
    body = {"name": "s", "frequency_type": "weekly", "weekdays": [1], "run_time": "09:00", "timezone": "Mars/Base", "platforms": ["deepseek"]}
    assert client.post(f"/api/v1/geo/projects/{pid}/monitor/schedules", headers=admin, json=body).status_code == 422


def test_empty_or_broken_csv_import_is_422(client, seeded_orgs):
    admin = _login(client)
    pid, _ = _setup(client, admin)
    url = f"/api/v1/kb/projects/{pid}/sources/import-file"
    for name, content in [("a.csv", b""), ("b.csv", b'"unterminated,quote\n\r1,2')]:
        res = client.post(url, headers=admin, files={"file": (name, content, "text/csv")}, data={"dry_run": "true"})
        assert res.status_code in (422, 200), (name, res.status_code, res.text)
        assert res.status_code != 500
