"""Batch 3 - Module 3 tests: Crawler log ingestion (Nginx/JSONL/CSV), Sitemap coverage & Stage 3 bridge."""
from __future__ import annotations

import json
import socket

import httpx
from sqlalchemy import inspect, select

from backend.app.core.database import get_engine, get_session_factory
from backend.app.core.models import AuditLog, GeoCrawlerEvent
from backend.app.modules.geo_monitor.crawler_log_service import (
    match_crawler_rule,
    normalize_log_path,
)


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_crawler_rule_exact_token_matching_and_path_normalization():
    assert match_crawler_rule("Mozilla/5.0 (compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot)")["bot_id"] == "oai_searchbot"
    assert match_crawler_rule("Mozilla/5.0 (Linux; Android 5.0) Bytespider; spider-feedback@bytedance.com")["bot_id"] == "bytespider"
    assert match_crawler_rule("Mozilla/5.0 (compatible; Baiduspider/2.0)")["bot_id"] == "baiduspider"
    # Lookalike substring and normal browser UA must NOT match
    assert match_crawler_rule("CustomBytespiderClone/1.0") is None
    assert match_crawler_rule("Mozilla/5.0 (Windows NT 10.0) Chrome/128.0.0.0 Safari/537.36") is None

    assert normalize_log_path("https://xingyue-sh.example.com/thermage-verify/?token=secret&phone=13800138000#top") == "/thermage-verify"
    assert normalize_log_path("/thermage-verify/") == "/thermage-verify"
    assert normalize_log_path("/") == "/"


def test_crawler_logs_import_sitemap_coverage_stage3_publish_loop_bridge_and_tenant_isolation(
    client, seeded_orgs, monkeypatch
):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    headers_a = _headers(token_a)
    headers_b = _headers(token_b)

    p_res = client.post(
        "/api/v1/geo/projects",
        headers=headers_a,
        json={
            "name": "上海静安旗舰院",
            "city": "上海",
            "clinic_name": "星悦医疗美容上海院",
            "brand_name": "星悦医美",
            "official_domains": ["xingyue-sh.example.com"],
        },
    )
    assert p_res.status_code == 201, p_res.text
    pid = p_res.json()["id"]

    q_res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions",
        headers=headers_a,
        json={"items": [{"text": "上海热玛吉五代正规机构", "city": "上海", "service_line": "光电抗衰"}]},
    )
    assert q_res.status_code == 201, q_res.text
    qid = q_res.json()[0]["id"]

    # 1. Rules catalog exposes official doc_source & verified_at
    rules_res = client.get(f"/api/v1/geo/projects/{pid}/monitor/crawler-logs/rules", headers=headers_a)
    assert rules_res.status_code == 200
    rules = rules_res.json()
    assert len(rules) >= 10
    assert all(r["doc_source"].startswith("https://") and r["verified_at"] for r in rules)

    # 2. Create publish loop -> BEFORE logs, Stage 3 must be `not_connected`
    loop_res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/publish-loops",
        headers=headers_a,
        json={
            "title": "热玛吉五代授权页",
            "published_url": "https://xingyue-sh.example.com/thermage-verify",
            "target_question_ids": [qid],
            "target_platforms": ["deepseek"],
        },
    )
    assert loop_res.status_code == 201, loop_res.text
    loop_id = loop_res.json()["id"]
    s3_before = next(s for s in loop_res.json()["four_stage_status"] if s["key"] == "crawl_observed")
    assert s3_before["status"] == "not_connected"

    # 3. Import Nginx Combined log (other paths + normal Chrome visitor on target path)
    nginx_log = "\n".join(
        [
            '203.0.113.42 - - [08/Dec/2026:10:00:00 +0800] "GET /other-page?token=secret123 HTTP/1.1" 200 1234 "-" "Mozilla/5.0 (compatible; Bytespider)"',
            '203.0.113.43 - - [08/Dec/2026:10:05:00 +0800] "GET /error-only HTTP/1.1" 403 128 "-" "Mozilla/5.0 (compatible; GPTBot/1.0)"',
            '198.51.100.99 - - [08/Dec/2026:10:10:00 +0800] "GET /thermage-verify HTTP/1.1" 200 4096 "-" "Mozilla/5.0 Chrome/128.0 Safari/537.36"',
        ]
    )
    imp1 = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/crawler-logs/import",
        headers=headers_a,
        json={"raw_text": nginx_log, "source_format": "auto", "filename": "nginx_access.log"},
    )
    assert imp1.status_code == 201, imp1.text
    d1 = imp1.json()
    assert d1["source_format"] == "nginx_combined"
    assert d1["total_lines"] == 3
    assert d1["matched_bot_events"] == 2  # Chrome excluded!
    assert d1["bots_detected"] == {"Bytespider": 1, "GPTBot": 1}

    # Verify privacy: neither client IP nor ?token=secret123 persisted in geo_crawler_events
    session = get_session_factory()()
    try:
        evs = list(session.scalars(select(GeoCrawlerEvent).where(GeoCrawlerEvent.project_id == pid)).all())
        assert len(evs) == 2
        for ev in evs:
            assert "secret123" not in ev.requested_path
            assert "203.0.113" not in ev.user_agent_excerpt
    finally:
        session.close()

    # Now project HAS logs, but /thermage-verify wasn't hit by a crawler yet -> Stage 3 = `not_observed`
    cmp1 = client.get(f"/api/v1/geo/projects/{pid}/monitor/publish-loops/{loop_id}/comparison", headers=headers_a)
    assert cmp1.status_code == 200
    s3_not_obs = next(s for s in cmp1.json()["four_stage_status"] if s["key"] == "crawl_observed")
    assert s3_not_obs["status"] == "not_observed"

    # 4. Import JSONL log where OAI-SearchBot hits /thermage-verify with 403 -> Stage 3 = `failed`
    jsonl_log = json.dumps(
        {
            "timestamp": "2026-12-09T08:00:00Z",
            "path": "/thermage-verify?utm=ai",
            "status": 403,
            "user_agent": "Mozilla/5.0 (compatible; OAI-SearchBot/1.0)",
        }
    )
    imp2 = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/crawler-logs/import",
        headers=headers_a,
        json={"raw_text": jsonl_log, "source_format": "auto", "filename": "cdn.jsonl"},
    )
    assert imp2.status_code == 201
    assert imp2.json()["source_format"] == "jsonl"
    cmp2 = client.get(f"/api/v1/geo/projects/{pid}/monitor/publish-loops/{loop_id}/comparison", headers=headers_a)
    s3_err = next(s for s in cmp2.json()["four_stage_status"] if s["key"] == "crawl_observed")
    assert s3_err["status"] == "failed"

    # 5. Import CSV log via multipart file upload where OAI-SearchBot & Baiduspider get 200 -> Stage 3 = `passed`!
    csv_log = (
        "timestamp,url,status,user_agent\n"
        "2026-12-10T09:00:00Z,https://xingyue-sh.example.com/thermage-verify/,200,OAI-SearchBot/1.0\n"
        "2026-12-10T09:30:00Z,/thermage-verify,200,Mozilla/5.0 (compatible; Baiduspider/2.0)\n"
    )
    imp3 = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/crawler-logs/import-file",
        headers=headers_a,
        files={"file": ("cdn_export.csv", csv_log.encode("utf-8"), "text/csv")},
        data={"source_format": "auto"},
    )
    assert imp3.status_code == 201, imp3.text
    assert imp3.json()["source_format"] == "csv"
    assert imp3.json()["matched_bot_events"] == 2

    cmp3 = client.get(f"/api/v1/geo/projects/{pid}/monitor/publish-loops/{loop_id}/comparison", headers=headers_a)
    s3_pass = next(s for s in cmp3.json()["four_stage_status"] if s["key"] == "crawl_observed")
    assert s3_pass["status"] == "passed"
    assert "OAI-SearchBot" in s3_pass["detail"]
    assert "不等同于已收录" in s3_pass["detail"]

    # 6. Summary endpoint aggregates all 3 batches accurately
    sum_res = client.get(f"/api/v1/geo/projects/{pid}/monitor/crawler-logs/summary", headers=headers_a)
    assert sum_res.status_code == 200
    sdata = sum_res.json()
    assert sdata["batch_count"] == 3
    assert sdata["total_bot_events"] == 5
    assert sdata["distinct_paths_crawled"] == 3
    assert sdata["status_breakdown"]["2xx"] == 3
    assert sdata["status_breakdown"]["4xx"] == 2
    assert "不等同于" in sdata["evidence_boundary_note"]

    # 7. Sitemap coverage (SSRF block + valid public XML parse)
    ssrf_sm = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/crawler-logs/sitemap-coverage",
        headers=headers_a,
        json={"sitemap_url": "https://127.0.0.1/sitemap.xml"},
    )
    assert ssrf_sm.status_code == 422

    real_client_get = httpx.Client.get
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
    )

    def fake_sitemap_get(self, url, *, headers=None, **kwargs):
        url_str = str(url)
        if "xingyue-sh.example.com" not in url_str:
            return real_client_get(self, url, headers=headers, **kwargs)
        req = httpx.Request("GET", url_str)
        xml_body = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<url><loc>https://xingyue-sh.example.com/thermage-verify</loc></url>"
            "<url><loc>https://xingyue-sh.example.com/error-only</loc></url>"
            "<url><loc>https://xingyue-sh.example.com/unvisited-page</loc></url>"
            "</urlset>"
        )
        return httpx.Response(200, request=req, headers={"content-type": "application/xml"}, text=xml_body)

    monkeypatch.setattr(httpx.Client, "get", fake_sitemap_get)
    sm_res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/crawler-logs/sitemap-coverage",
        headers=headers_a,
        json={"sitemap_url": "https://xingyue-sh.example.com/sitemap.xml"},
    )
    assert sm_res.status_code == 200, sm_res.text
    sm_data = sm_res.json()
    assert sm_data["has_crawler_logs"] is True
    assert sm_data["total_pages"] == 3
    assert sm_data["observed_crawl_pages"] == 2
    assert sm_data["ok_2xx_pages"] == 1
    assert sm_data["error_only_pages"] == 1
    assert sm_data["unobserved_pages"] == 1
    assert sm_data["observed_coverage_rate"] == 66.7

    # 8. Cross-tenant isolation: Org B gets 404 on Org A's crawler-log endpoints
    assert client.get(f"/api/v1/geo/projects/{pid}/monitor/crawler-logs/summary", headers=headers_b).status_code == 404
    assert (
        client.post(
            f"/api/v1/geo/projects/{pid}/monitor/crawler-logs/import",
            headers=headers_b,
            json={"raw_text": jsonl_log},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/geo/projects/{pid}/monitor/crawler-logs/sitemap-coverage",
            headers=headers_b,
            json={"urls": ["/thermage-verify"]},
        ).status_code
        == 404
    )

    # Audit log verified
    session = get_session_factory()()
    try:
        actions = set(
            session.scalars(select(AuditLog.action).where(AuditLog.org_id == seeded_orgs["org_a"])).all()
        )
        assert "geo_monitor.crawler_logs_imported" in actions
    finally:
        session.close()


def test_alembic_0009_schema_present(client):
    inspector = inspect(get_engine())
    tables = set(inspector.get_table_names())
    assert "geo_crawler_log_batches" in tables
    assert "geo_crawler_events" in tables
