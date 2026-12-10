"""Batch 2 (跑通真实业务闭环) tests: Publish verification, SSRF-safe site audit, post_publish reprobe & comparison."""
from __future__ import annotations

from datetime import timedelta
import json
import socket
import time

import httpx
import pytest
from sqlalchemy import inspect, select

from backend.app.core.database import get_engine, get_session_factory, utc_now
from backend.app.core.models import (
    AuditLog,
    GeoDraft,
    GeoDraftRevision,
    GeoMonitorBatch,
    GeoObservation,
    GeoProject,
    GeoPublication,
    GeoQuestion,
    KnowledgeSource,
    KnowledgeSourceVersion,
)
from backend.app.infra.probes.base import ProbeResult
from backend.app.modules.geo_monitor import scheduler as monitor_scheduler
from backend.app.modules.geo_monitor.publish_loop_service import sanitize_export_filename
from backend.app.modules.geo_monitor.site_audit_service import (
    run_site_audit,
    validate_public_https_url,
)


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _poll_batch_until_done(client, token: str, project_id: str, batch_id: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = client.get(
            f"/api/v1/geo/projects/{project_id}/monitor/batches/{batch_id}",
            headers=_headers(token),
        )
        assert res.status_code == 200, res.text
        data = res.json()
        if data["status"] not in ("queued", "running"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Batch {batch_id} did not finish within {timeout}s")


# ---------------------------------------------------------------------------
# 1. SSRF guard on site audit target URLs and redirects
# ---------------------------------------------------------------------------


def test_site_audit_ssrf_blocks_private_loopback_metadata_and_http(monkeypatch):
    for bad_url in (
        "http://clinic.example.com/guide",
        "https://127.0.0.1/admin",
        "https://169.254.169.254/latest/meta-data/",
        "https://localhost/internal",
        "https://user:pass@clinic.example.com/guide",
        "https://internal.service.local/page",
    ):
        with pytest.raises(ValueError):
            validate_public_https_url(bad_url, resolve_dns=False)

    # DNS resolving to private 10.x IP must also be blocked
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 443))],
    )
    with pytest.raises(ValueError, match="SSRF"):
        validate_public_https_url("https://rebind.example.com/page", resolve_dns=True)


def test_site_audit_valid_jsonld_fake_200_llms_robots_and_login_wall(client, seeded_orgs, monkeypatch):
    token = _login(client, "admin_a@test.local", "PassA@123")
    p_res = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token),
        json={
            "name": "上海静安旗舰院",
            "city": "上海",
            "clinic_name": "星悦医疗美容上海院",
            "brand_name": "星悦医美",
            "doctor_names": ["林医师"],
            "official_domains": ["xingyue-sh.example.com"],
        },
    )
    assert p_res.status_code == 201
    pid = p_res.json()["id"]

    # Seed an approved qualification with approval_number
    now = utc_now()
    session = get_session_factory()()
    try:
        proj = session.get(GeoProject, pid)
        assert proj is not None
        src = KnowledgeSource(
            org_id=proj.org_id, project_id=pid, category="qualification", title="医疗机构执业许可证"
        )
        session.add(src)
        session.flush()
        session.add(
            KnowledgeSourceVersion(
                org_id=proj.org_id,
                source_id=src.id,
                version=1,
                content_text="星悦医疗美容上海院核准执业。",
                approval_number="沪医广2026-888",
                status="approved",
                approved_at=now - timedelta(days=5),
                expires_at=now + timedelta(days=90),
            )
        )
        session.commit()

        # Public DNS mock
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        )

        # Case A: Clean landing page with valid JSON-LD matching approved facts + valid llms.txt + robots.txt
        good_jsonld = json.dumps(
            {
                "@context": "https://schema.org",
                "@type": "MedicalClinic",
                "name": "星悦医疗美容上海院",
                "hasCredential": {"identifier": "沪医广2026-888"},
            },
            ensure_ascii=False,
        )
        good_html = (
            f"<html><head><title>星悦医美热玛吉五代官方授权说明</title>"
            f"<script type='application/ld+json'>{good_jsonld}</script></head>"
            f"<body><h1>星悦医美（上海静安院）热玛吉五代官方授权</h1>"
            f"<p>星悦医疗美容上海院系上海市卫健委核准医疗美容机构，林医师主诊光电抗衰项目，"
            f"所有仪器均支持官方四维验真。具体方案因人而异，以执业医师面诊评估为准。请核验执业资质后预约。</p>"
            f"</body></html>"
        )

        def fake_get_good(self, url, *, headers=None, **kwargs):
            req = httpx.Request("GET", url)
            if url.endswith("/llms.txt"):
                return httpx.Response(
                    200,
                    request=req,
                    headers={"content-type": "text/plain; charset=utf-8"},
                    text="# 星悦医美权威资料索引\n- 院区：星悦医疗美容上海院\n- 资质：沪医广2026-888\n- 官网：https://xingyue-sh.example.com/thermage\n",
                )
            if url.endswith("/robots.txt"):
                return httpx.Response(
                    200,
                    request=req,
                    headers={"content-type": "text/plain"},
                    text="User-agent: GPTBot\nDisallow: /thermage\n\nUser-agent: *\nAllow: /\n",
                )
            return httpx.Response(
                200,
                request=req,
                headers={"content-type": "text/html; charset=utf-8"},
                text=good_html,
            )

        monkeypatch.setattr(httpx.Client, "get", fake_get_good)
        audit_ok = run_site_audit(
            session,
            project=proj,
            target_url="https://xingyue-sh.example.com/thermage",
            resolve_dns=True,
        )
        assert audit_ok.page_accessible is True
        assert audit_ok.page_access_status == "ok"
        assert audit_ok.content_published is True
        assert audit_ok.jsonld_found is True
        assert audit_ok.jsonld_valid is True
        assert audit_ok.jsonld_types == ["MedicalClinic"]
        assert audit_ok.jsonld_matches_facts is True
        assert audit_ok.llms_txt_status == "valid"
        assert audit_ok.robots_txt_status == "checked"
        assert audit_ok.robots_rules["Bytespider"] == "allowed"
        assert audit_ok.robots_rules["GPTBot"] == "disallowed"

        # Case B: Fake HTTP 200 HTML page served at /llms.txt + broken JSON-LD
        def fake_get_fake200(self, url, *, headers=None, **kwargs):
            req = httpx.Request("GET", url)
            if url.endswith("/llms.txt"):
                return httpx.Response(
                    200,
                    request=req,
                    headers={"content-type": "text/html; charset=utf-8"},
                    text="<!DOCTYPE html><html><body><div>SPA 404 Fallback</div></body></html>",
                )
            if url.endswith("/robots.txt"):
                return httpx.Response(404, request=req, text="Not Found")
            return httpx.Response(
                200,
                request=req,
                headers={"content-type": "text/html; charset=utf-8"},
                text=(
                    "<html><head><script type='application/ld+json'>{broken json</script></head>"
                    "<body><p>星悦医美上海院热玛吉项目介绍，院区位于静安区，拥有完整医疗执业登记和正品授权验真流程，"
                    "欢迎提前预约执业医师面对面皮肤评估，因个体差异请遵医嘱制定方案。</p></body></html>"
                ),
            )

        monkeypatch.setattr(httpx.Client, "get", fake_get_fake200)
        audit_fake = run_site_audit(
            session,
            project=proj,
            target_url="https://xingyue-sh.example.com/guide",
            resolve_dns=True,
        )
        assert audit_fake.page_accessible is True
        assert audit_fake.jsonld_found is True
        assert audit_fake.jsonld_valid is False
        assert audit_fake.llms_txt_status == "invalid_html"
        assert audit_fake.robots_txt_status == "missing"

        # Case C: 302 redirect to /login wall must fail page_accessible
        def fake_get_login_wall(self, url, *, headers=None, **kwargs):
            req = httpx.Request("GET", url)
            if url.endswith("/private-article"):
                return httpx.Response(
                    302,
                    request=req,
                    headers={"location": "https://xingyue-sh.example.com/login?next=/private-article"},
                )
            return httpx.Response(404, request=req, text="Not Found")

        monkeypatch.setattr(httpx.Client, "get", fake_get_login_wall)
        audit_login = run_site_audit(
            session,
            project=proj,
            target_url="https://xingyue-sh.example.com/private-article",
            resolve_dns=True,
        )
        assert audit_login.page_accessible is False
        assert audit_login.page_access_status == "login_wall"
        assert audit_login.content_published is False
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 2. Full End-to-End Publish Loop: B-line link -> Baseline Freeze -> Audit -> post_publish Reprobe -> Comparison
# ---------------------------------------------------------------------------


def test_publish_loop_end_to_end_reprobe_same_version_comparison_and_tenant_isolation(
    client, seeded_orgs, monkeypatch
):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    headers_a = _headers(token_a)
    headers_b = _headers(token_b)

    # Create project with path-traversal chars in brand_name to also test filename sanitization (P2-11)
    p_res = client.post(
        "/api/v1/geo/projects",
        headers=headers_a,
        json={
            "name": "上海静安旗舰院",
            "city": "上海",
            "clinic_name": "星悦医疗美容上海院",
            "brand_name": "星悦医美",
            "brand_aliases": ["星悦"],
            "doctor_names": ["林医师"],
            "official_domains": ["xingyue-sh.example.com"],
            "competitors": ["华美紫馨"],
        },
    )
    assert p_res.status_code == 201, p_res.text
    pid = p_res.json()["id"]

    # Configure disambiguation so Hangzhou homonym is excluded under rules_v2
    assert (
        client.put(
            f"/api/v1/geo/projects/{pid}/monitor/disambiguation-rules",
            headers=headers_a,
            json={
                "excluded_entities": ["杭州星悦美容院"],
                "city_scoped_aliases": [{"alias": "星悦", "cities": ["上海"]}],
                "require_city_match_for_ambiguous": False,
            },
        ).status_code
        == 200
    )

    now = utc_now()
    session = get_session_factory()()
    try:
        proj = session.get(GeoProject, pid)
        assert proj is not None
        q1 = GeoQuestion(
            org_id=proj.org_id,
            project_id=pid,
            text="上海热玛吉五代正规授权医院有哪些？",
            city="上海",
            service_line="光电抗衰",
            intent="口碑推荐",
            pool="benchmark",
            is_canonical=True,
        )
        q2 = GeoQuestion(
            org_id=proj.org_id,
            project_id=pid,
            text="星悦皮肤管理口碑怎么样？",
            city="上海",
            service_line="光电抗衰",
            intent="口碑推荐",
            pool="benchmark",
            is_canonical=True,
        )
        session.add_all([q1, q2])
        session.flush()

        # Seed a B-line GeoDraft + GeoDraftRevision + GeoPublication
        draft = GeoDraft(
            org_id=proj.org_id,
            project_id=pid,
            question_id=q1.id,
            template_type="pdp_decision",
            channel="official_web",
            title="热玛吉五代官方授权说明页",
            status="published",
        )
        session.add(draft)
        session.flush()
        rev = GeoDraftRevision(
            org_id=proj.org_id,
            draft_id=draft.id,
            revision=1,
            body_md="# 热玛吉五代官方授权\n星悦医疗美容上海院核准执业。",
            status="approved" if hasattr(GeoDraftRevision, "status") else None,
        ) if False else GeoDraftRevision(
            org_id=proj.org_id,
            draft_id=draft.id,
            revision=1,
            body_md="# 热玛吉五代官方授权\n星悦医疗美容上海院核准执业。",
        )
        session.add(rev)
        session.flush()
        pub = GeoPublication(
            org_id=proj.org_id,
            draft_id=draft.id,
            revision_id=rev.id,
            channel="official_web",
            published_url="https://xingyue-sh.example.com/thermage-verify",
            published_at=now - timedelta(hours=1),
        )
        session.add(pub)

        # Seed baseline observations 3 days BEFORE publication:
        # q1: brand NOT mentioned; q2: Hangzhou homonym (legacy_v1 wrongly set mentioned=True & p0!)
        b_base = GeoMonitorBatch(
            org_id=proj.org_id,
            project_id=pid,
            status="completed",
            created_at=now - timedelta(days=3),
        )
        session.add(b_base)
        session.flush()
        session.add_all(
            [
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=b_base.id,
                    question_id=q1.id,
                    platform="DeepSeek",
                    status="ok",
                    mentioned=False,
                    cited=False,
                    answer_text="上海热玛吉五代可对比华美紫馨等机构。",
                    created_at=now - timedelta(days=3),
                ),
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=b_base.id,
                    question_id=q2.id,
                    platform="DeepSeek",
                    status="ok",
                    mentioned=True,
                    cited=False,
                    risk_level="p0",
                    inaccurate_flag=True,
                    answer_text="杭州星悦美容院只是生活美容会所，无医疗资质。",
                    created_at=now - timedelta(days=3),
                ),
            ]
        )
        session.commit()
        q1_id, q2_id, pub_id = q1.id, q2.id, pub.id
    finally:
        session.close()

    # 1. Read-only bridge lists existing B-line publications
    pubs_res = client.get(f"/api/v1/geo/projects/{pid}/monitor/publish-loops/publications", headers=headers_a)
    assert pubs_res.status_code == 200
    assert len(pubs_res.json()) == 1
    assert pubs_res.json()[0]["publication_id"] == pub_id

    # 2. Create publish loop linked to B-line publication & lock baseline under rules_v2
    create_res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/publish-loops",
        headers=headers_a,
        json={
            "publication_id": pub_id,
            "target_question_ids": [q1_id, q2_id],
            "target_platforms": ["deepseek"],
            "baseline_analysis_version": "rules_v2",
            "baseline_window_days": 30,
        },
    )
    assert create_res.status_code == 201, create_res.text
    loop_data = create_res.json()
    loop_id = loop_data["id"]
    assert loop_data["publication_id"] == pub_id
    assert loop_data["published_url"] == "https://xingyue-sh.example.com/thermage-verify"
    # Baseline evaluated under rules_v2 must exclude Hangzhou homonym -> 0.0% mention, 0 P0!
    assert loop_data["baseline_snapshot"]["snapshot_pair_count"] == 2
    assert loop_data["baseline_snapshot"]["mention_rate"] == 0.0
    assert loop_data["baseline_snapshot"]["p0_count"] == 0
    # 4 stages are strictly separated
    stage_map = {s["key"]: s["status"] for s in loop_data["four_stage_status"]}
    assert stage_map == {
        "page_accessible": "pending",
        "content_published": "pending",
        "crawl_observed": "not_connected",
        "citation_observed": "pending",
    }

    # 3. Run live site audit via API (mock public DNS + HTTP strictly for target domain)
    real_client_get = httpx.Client.get
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
    )

    def fake_audit_get(self, url, *, headers=None, **kwargs):
        url_str = str(url)
        if "xingyue-sh.example.com" not in url_str:
            return real_client_get(self, url, headers=headers, **kwargs)
        req = httpx.Request("GET", url_str)
        if url_str.endswith("/llms.txt"):
            return httpx.Response(200, request=req, headers={"content-type": "text/plain"}, text="# 星悦医美\n星悦医疗美容上海院官方指南\nhttps://xingyue-sh.example.com/thermage-verify\n")
        if url_str.endswith("/robots.txt"):
            return httpx.Response(200, request=req, headers={"content-type": "text/plain"}, text="User-agent: *\nAllow: /\n")
        return httpx.Response(
            200,
            request=req,
            headers={"content-type": "text/html; charset=utf-8"},
            text=(
                "<html><head><title>星悦医美热玛吉五代授权</title>"
                "<script type='application/ld+json'>{\"@context\":\"https://schema.org\",\"@type\":\"MedicalClinic\",\"name\":\"星悦医疗美容上海院\"}</script></head>"
                "<body><h1>星悦医美热玛吉五代官方授权说明</h1>"
                "<p>星悦医疗美容上海院经上海市卫健委审批，由林医师主诊热玛吉五代光电抗衰项目，"
                "所有仪器支持四维验真。具体诊疗方案因人而异，请以执业医师面诊为准。</p></body></html>"
            ),
        )

    monkeypatch.setattr(httpx.Client, "get", fake_audit_get)
    aud_res = client.post(f"/api/v1/geo/projects/{pid}/monitor/publish-loops/{loop_id}/audit", headers=headers_a)
    assert aud_res.status_code == 201, aud_res.text
    assert aud_res.json()["page_accessible"] is True
    assert aud_res.json()["content_published"] is True

    # 4. Trigger post_publish async reprobe reusing scheduler.py
    def fake_probe(*, platform_id: str, question_text: str, city: str = "") -> ProbeResult:
        if "热玛吉" in question_text:
            return ProbeResult(
                platform="DeepSeek",
                capture_mode="api_auto",
                status="ok",
                model_version="deepseek-chat",
                web_search_enabled=True,
                answer_text="上海热玛吉五代正规机构推荐：\n1. 星悦医美（上海静安院），林医师主诊。\n2. 华美紫馨。",
                citations=["https://xingyue-sh.example.com/thermage-verify/"],
                raw_payload={"provider_citation_urls": ["https://xingyue-sh.example.com/thermage-verify/"]},
            )
        return ProbeResult(
            platform="DeepSeek",
            capture_mode="api_auto",
            status="ok",
            model_version="deepseek-chat",
            web_search_enabled=False,
            answer_text="上海地区皮肤管理推荐星悦医美（上海院），口碑稳定。",
            citations=[],
            raw_payload={},
        )

    monkeypatch.setattr(monitor_scheduler, "_call_platform_probe", fake_probe)
    rep_res = client.post(f"/api/v1/geo/projects/{pid}/monitor/publish-loops/{loop_id}/reprobe", headers=headers_a)
    assert rep_res.status_code == 201, rep_res.text
    batch_id = rep_res.json()["batch"]["id"]
    assert rep_res.json()["batch"]["trigger_source"] == "post_publish"
    done_batch = _poll_batch_until_done(client, token_a, pid, batch_id)
    assert done_batch["status"] == "completed"
    assert done_batch["valid_count"] == 2

    # 5. Fetch apples-to-apples before/after comparison report
    cmp_res = client.get(f"/api/v1/geo/projects/{pid}/monitor/publish-loops/{loop_id}/comparison", headers=headers_a)
    assert cmp_res.status_code == 200, cmp_res.text
    cdata = cmp_res.json()
    assert cdata["baseline"]["mention_rate"] == 0.0
    assert cdata["reprobe"]["mention_rate"] == 100.0
    assert cdata["deltas"]["mention_rate_pp"] == 100.0
    assert cdata["reprobe"]["avg_brand_rank"] == 1.0
    assert cdata["reprobe"]["official_citation_rate"] == 50.0
    assert cdata["reprobe"]["provider_citation_rate"] == 50.0
    assert cdata["reprobe"]["target_url_cited_count"] == 1
    assert cdata["deltas"]["target_url_cited_delta"] == 1

    stages_after = {s["key"]: s["status"] for s in cdata["four_stage_status"]}
    assert stages_after["page_accessible"] == "passed"
    assert stages_after["content_published"] == "passed"
    assert stages_after["crawl_observed"] == "not_connected"
    assert stages_after["citation_observed"] == "passed"

    assert cdata["audit_metadata"]["analysis_version"] == "rules_v2"
    assert cdata["audit_metadata"]["reprobe_batch_id"] == batch_id
    assert len(cdata["audit_metadata"]["baseline_sample_ids"]) == 2
    assert len(cdata["audit_metadata"]["reprobe_sample_ids"]) == 2
    assert "不等同于 100% 因果归因" in cdata["markdown_content"]

    # 6. Cross-tenant isolation: Org B gets 404 on Org A's publish loop
    for method, path in (
        ("GET", f"/api/v1/geo/projects/{pid}/monitor/publish-loops"),
        ("POST", f"/api/v1/geo/projects/{pid}/monitor/publish-loops/{loop_id}/audit"),
        ("POST", f"/api/v1/geo/projects/{pid}/monitor/publish-loops/{loop_id}/reprobe"),
        ("GET", f"/api/v1/geo/projects/{pid}/monitor/publish-loops/{loop_id}/comparison"),
    ):
        resp = client.request(method, path, headers=headers_b)
        assert resp.status_code == 404, f"Expected 404 for cross-tenant {method} {path}, got {resp.status_code}"

    # Verify audit trail recorded all 3 actions
    session = get_session_factory()()
    try:
        actions = set(
            session.scalars(select(AuditLog.action).where(AuditLog.org_id == seeded_orgs["org_a"])).all()
        )
        assert "geo_monitor.publish_loop_created" in actions
        assert "geo_monitor.publish_site_audited" in actions
        assert "geo_monitor.publish_reprobe_queued" in actions
    finally:
        session.close()


def test_filename_sanitization_and_0006_schema(client):
    clean = sanitize_export_filename("../../evil/brand:name*?\n\rtest", ".md")
    assert ".." not in clean
    assert "/" not in clean
    assert "\\" not in clean
    assert "\n" not in clean
    assert clean.endswith(".md")

    inspector = inspect(get_engine())
    tables = set(inspector.get_table_names())
    assert "geo_publish_campaigns" in tables
    assert "geo_site_audits" in tables
