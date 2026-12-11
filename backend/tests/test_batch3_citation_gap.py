"""Batch 3 - Module 2 tests: Cited external content extraction, approved-fact gap diff & tenant isolation."""
from __future__ import annotations

from datetime import timedelta
import socket

import httpx
from sqlalchemy import inspect, select

from backend.app.core.database import get_engine, get_session_factory, utc_now
from backend.app.core.models import (
    AuditLog,
    GeoMonitorBatch,
    GeoObservation,
    GeoProject,
    GeoQuestion,
    KnowledgeSource,
    KnowledgeSourceVersion,
)


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_project(client, token: str) -> str:
    res = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token),
        json={
            "name": "上海静安旗舰院",
            "city": "上海",
            "clinic_name": "星悦医疗美容上海院",
            "brand_name": "星悦医美",
            "doctor_names": ["林医师"],
            "official_domains": ["xingyue-sh.example.com"],
            "competitors": ["华美紫馨"],
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_citation_gap_candidates_ssrf_antibot_approved_fact_diff_and_tenant_isolation(
    client, seeded_orgs, monkeypatch
):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    headers_a = _headers(token_a)
    headers_b = _headers(token_b)

    pid = _seed_project(client, token_a)
    now = utc_now()

    session = get_session_factory()()
    try:
        proj = session.get(GeoProject, pid)
        assert proj is not None

        q1 = GeoQuestion(
            org_id=proj.org_id,
            project_id=pid,
            text="上海热玛吉五代怎么分辨正规机构和费用构成？",
            city="上海",
            service_line="光电抗衰",
            intent="价格与费用构成",
            pool="benchmark",
            is_canonical=True,
        )
        session.add(q1)
        session.flush()

        # Seed 2 active approved facts: qualification + equipment (deliberately leave pricing & recovery missing!)
        s_qual = KnowledgeSource(
            org_id=proj.org_id, project_id=pid, category="qualification", title="上海静安院医疗机构执业许可证"
        )
        s_equip = KnowledgeSource(
            org_id=proj.org_id, project_id=pid, category="equipment", title="热玛吉五代官方四维验真授权"
        )
        session.add_all([s_qual, s_equip])
        session.flush()
        session.add_all(
            [
                KnowledgeSourceVersion(
                    org_id=proj.org_id,
                    source_id=s_qual.id,
                    version=1,
                    content_text="星悦医疗美容上海院经上海市卫健委核准执业。",
                    approval_number="沪医广2026-999",
                    status="approved",
                    approved_at=now - timedelta(days=5),
                    expires_at=now + timedelta(days=90),
                ),
                KnowledgeSourceVersion(
                    org_id=proj.org_id,
                    source_id=s_equip.id,
                    version=1,
                    content_text="本院配备热玛吉五代正品仪器，支持官网扫码四维验真。",
                    status="approved",
                    approved_at=now - timedelta(days=5),
                    expires_at=now + timedelta(days=90),
                ),
            ]
        )

        batch = GeoMonitorBatch(org_id=proj.org_id, project_id=pid, status="completed", created_at=now - timedelta(hours=2))
        session.add(batch)
        session.flush()
        session.add_all(
            [
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=batch.id,
                    question_id=q1.id,
                    platform="智谱清言",
                    status="ok",
                    mentioned=True,
                    cited=True,
                    official_cited=True,
                    citations=[
                        {
                            "url": "https://www.zhihu.com/question/888",
                            "domain": "zhihu.com",
                            "channel_label": "知乎",
                            "is_official": False,
                            "source_type": "provider_native",
                        },
                        {
                            "url": "https://xingyue-sh.example.com/thermage",
                            "domain": "xingyue-sh.example.com",
                            "channel_label": "机构官网",
                            "is_official": True,
                            "source_type": "provider_native",
                        },
                    ],
                    answer_text="参考知乎和官网说明。",
                    created_at=now - timedelta(hours=2),
                ),
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=batch.id,
                    question_id=q1.id,
                    platform="DeepSeek",
                    status="ok",
                    mentioned=False,
                    cited=True,
                    citations=[
                        {
                            "url": "https://www.zhihu.com/question/888",
                            "domain": "zhihu.com",
                            "channel_label": "知乎",
                            "is_official": False,
                            "source_type": "inline_text",
                        }
                    ],
                    answer_text="详见 https://www.zhihu.com/question/888",
                    created_at=now - timedelta(hours=1),
                ),
                # Failed observation must NEVER appear in candidate pool
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=batch.id,
                    question_id=q1.id,
                    platform="豆包",
                    status="failed",
                    error_code="TIMEOUT",
                    citations=[
                        {
                            "url": "https://should-not-appear.example.com/a",
                            "domain": "should-not-appear.example.com",
                            "is_official": False,
                        }
                    ],
                    answer_text="",
                    created_at=now - timedelta(hours=1),
                ),
            ]
        )
        session.commit()
        qid = q1.id
        qual_id, equip_id = s_qual.id, s_equip.id
    finally:
        session.close()

    # 1. Candidates endpoint excludes official domain & failed observations
    cand_res = client.get(f"/api/v1/geo/projects/{pid}/monitor/citation-gaps/candidates", headers=headers_a)
    assert cand_res.status_code == 200, cand_res.text
    cands = cand_res.json()
    assert len(cands) == 1
    assert cands[0]["target_url"] == "https://www.zhihu.com/question/888"
    assert cands[0]["cited_count"] == 2
    assert cands[0]["provider_native_count"] == 1
    assert cands[0]["inline_text_count"] == 1
    assert set(cands[0]["cited_platforms"]) == {"DeepSeek", "智谱清言"}

    # 2. SSRF block (metadata IP & HTTP) records manual_review_fetch_blocked cleanly
    ssrf_res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/citation-gaps/analyze",
        headers=headers_a,
        json={"target_url": "https://169.254.169.254/latest/meta-data"},
    )
    assert ssrf_res.status_code == 201, ssrf_res.text
    assert ssrf_res.json()["fetch_status"] == "blocked_ssrf"
    assert ssrf_res.json()["recommended_action"] == "manual_review_fetch_blocked"

    # 3. Mock public DNS + HTTP strictly for external domains (preserving TestClient calls!)
    real_client_get = httpx.Client.get
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
    )

    def fake_external_get(self, url, *, headers=None, **kwargs):
        url_str = str(url)
        if "zhihu.com" not in url_str and "captcha.example.com" not in url_str:
            return real_client_get(self, url, headers=headers, **kwargs)
        req = httpx.Request("GET", url_str)
        if "captcha.example.com" in url_str:
            return httpx.Response(
                200,
                request=req,
                headers={"content-type": "text/html; charset=utf-8"},
                text="<html><head><title>安全验证</title></head><body>请完成人机验证 Cloudflare captcha</body></html>",
            )
        return httpx.Response(
            200,
            request=req,
            headers={"content-type": "text/html; charset=utf-8"},
            text=(
                "<html><head><title>上海热玛吉五代避坑与费用构成指南</title></head>"
                "<body>"
                "<h1>上海热玛吉五代怎么选正规机构？</h1>"
                "<h2>1. 核验医疗机构执业许可证与四维验真</h2>"
                "<p>首先要查询卫健委医疗机构执业许可证，并核对热玛吉官方授权与扫码四维验真。</p>"
                "<h2>2. 费用构成与价格区间</h2>"
                "<p>Q: 热玛吉价格为什么差别大？答：收费标准按部位和发数计费，透明消费应提前说明价格区间。</p>"
                "<h2>3. 恢复期与术后护理、禁忌症说明</h2>"
                "<p>术后护理需做好冰敷与防晒，一般恢复期较短；但存在适应症和禁忌症差异，具体以面诊为准。</p>"
                "</body></html>"
            ),
        )

    monkeypatch.setattr(httpx.Client, "get", fake_external_get)

    # Anti-bot page handled honestly (no bypass)
    bot_res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/citation-gaps/analyze",
        headers=headers_a,
        json={"target_url": "https://captcha.example.com/article"},
    )
    assert bot_res.status_code == 201
    assert bot_res.json()["fetch_status"] == "anti_bot"
    assert bot_res.json()["recommended_action"] == "manual_review_fetch_blocked"

    # Full cited Zhihu page analysis
    gap_res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/citation-gaps/analyze",
        headers=headers_a,
        json={"target_url": "https://www.zhihu.com/question/888", "question_id": qid},
    )
    assert gap_res.status_code == 201, gap_res.text
    gdata = gap_res.json()
    assert gdata["fetch_status"] == "ok"
    assert gdata["cited_count"] == 2
    assert len(gdata["headings"]) >= 3
    assert any("FAQ" in s or "问答" in s for s in gdata["structure_signals"])

    supported_keys = {item["key"] for item in gdata["supported_by_approved_facts"]}
    missing_keys = {item["key"] for item in gdata["missing_in_approved_facts"]}
    assert {"qualification", "equipment"}.issubset(supported_keys)
    assert {"pricing", "recovery", "risk_boundary"}.issubset(missing_keys)

    # Exact approved source IDs are referenced for supported dimensions
    supported_source_ids = {
        f["source_id"]
        for item in gdata["supported_by_approved_facts"]
        for f in item["approved_facts"]
    }
    assert qual_id in supported_source_ids
    assert equip_id in supported_source_ids

    # Missing dimensions > supported -> recommends adding approved facts first + actionable dual checklist
    assert gdata["recommended_action"] == "add_approved_fact_first"
    assert any("先补权威事实" in a for a in gdata["action_items"])
    assert any("可更新或新写合规页面" in a for a in gdata["action_items"])
    assert "唯一事实依据" in gdata["research_disclaimer"]

    # Candidates list now reflects latest_analysis_id
    cand_after = client.get(f"/api/v1/geo/projects/{pid}/monitor/citation-gaps/candidates", headers=headers_a)
    assert cand_after.status_code == 200
    assert cand_after.json()[0]["latest_analysis_id"] == gdata["id"]

    # Historical list filter by recommended_action
    list_res = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/citation-gaps",
        headers=headers_a,
        params={"recommended_action": "add_approved_fact_first"},
    )
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1
    assert list_res.json()[0]["id"] == gdata["id"]

    # Cross-tenant isolation: Org B gets 404 on all citation-gap endpoints
    assert client.get(f"/api/v1/geo/projects/{pid}/monitor/citation-gaps/candidates", headers=headers_b).status_code == 404
    assert client.get(f"/api/v1/geo/projects/{pid}/monitor/citation-gaps", headers=headers_b).status_code == 404
    assert (
        client.post(
            f"/api/v1/geo/projects/{pid}/monitor/citation-gaps/analyze",
            headers=headers_b,
            json={"target_url": "https://www.zhihu.com/question/888"},
        ).status_code
        == 404
    )

    # Audit log recorded analysis
    session = get_session_factory()()
    try:
        actions = set(
            session.scalars(select(AuditLog.action).where(AuditLog.org_id == seeded_orgs["org_a"])).all()
        )
        assert "geo_monitor.citation_gap_analyzed" in actions
    finally:
        session.close()


def test_alembic_0008_schema_present(client):
    inspector = inspect(get_engine())
    assert "geo_citation_gap_analyses" in set(inspector.get_table_names())
    cols = {c["name"] for c in inspector.get_columns("geo_citation_gap_analyses")}
    for expected in (
        "target_url",
        "fetch_status",
        "detected_evidence_types",
        "supported_by_approved_facts",
        "missing_in_approved_facts",
        "recommended_action",
        "research_disclaimer",
    ):
        assert expected in cols
