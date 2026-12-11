"""Tests for Sprint 2: Rank extraction, two-tier fact checking, official citations, Doubao/Kimi probes & batch retry-failed."""
from __future__ import annotations

from datetime import timedelta
import json
import time

from sqlalchemy import select

from backend.app.core.config import get_settings
from backend.app.core.database import get_session_factory, utc_now
from backend.app.core.models import (
    GeoObservation,
    GeoProject,
    KnowledgeSource,
    KnowledgeSourceVersion,
    Organization,
)
from backend.app.infra.model_gateway.gateway import ModelGatewayError, ModelResult
from backend.app.infra.probes.base import ProbeResult
from backend.app.infra.probes.parser import analyze_answer
from backend.app.infra.probes.providers import run_platform_probe


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_project(client, token: str) -> str:
    res = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token),
        json={
            "name": "上海静安院 · 抗衰光电",
            "city": "上海",
            "clinic_name": "星悦医疗美容上海院",
            "brand_name": "星悦医美",
            "brand_aliases": ["星悦上海院"],
            "doctor_names": ["林医师"],
            "official_domains": ["xingyue.example.com"],
            "competitors": ["竞品甲", "竞品乙"],
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _dummy_project() -> GeoProject:
    return GeoProject(
        id="prj_test",
        org_id="org_test",
        name="上海静安院",
        city="上海",
        clinic_name="星悦医疗美容上海院",
        brand_name="星悦医美",
        brand_aliases=["星悦上海院"],
        doctor_names=["林医师"],
        official_domains=["xingyue.example.com"],
        competitors=["竞品甲", "竞品乙"],
    )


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


def test_rank_extraction_numbered_circled_discourse_and_negative_exclusion():
    project = _dummy_project()

    # 1. Explicit numbered list where unconfigured hospital is #1 (must preserve real rank #3!)
    ans_num = (
        "上海做热玛吉五代推荐以下正规医疗美容机构：\n"
        "1. 上海九院整形外科：公立三甲医院。\n"
        "2. 竞品甲医疗美容医院：老牌连锁机构。\n"
        "3. 星悦医美（上海静安院）：卫健委核准，林医师主诊。参考 https://xingyue.example.com/verify"
    )
    r1 = analyze_answer(project=project, answer_text=ans_num)
    assert r1["mentioned"] is True
    assert r1["brand_rank"] == 3
    assert r1["competitor_ranks"] == {"竞品甲": 2}
    assert r1["official_cited"] is True
    assert r1["third_party_cited"] is False

    # 2. Circled numbers
    ans_circled = "① 星悦医美：官方授权热玛吉五代；② 竞品甲：连锁机构；③ 竞品乙：专注皮肤管理。"
    r2 = analyze_answer(project=project, answer_text=ans_circled)
    assert r2["brand_rank"] == 1
    assert r2["competitor_ranks"] == {"竞品甲": 2, "竞品乙": 3}

    # 3. Discourse markers ("首先...其次...第三...")
    ans_discourse = "首先推荐竞品甲，资质齐全；其次可以考虑星悦上海院；第三再对比竞品乙。"
    r3 = analyze_answer(project=project, answer_text=ans_discourse)
    assert r3["brand_rank"] == 2
    assert r3["competitor_ranks"] == {"竞品甲": 1, "竞品乙": 3}

    # 4. Negative disqualification must NOT receive a positive recommendation rank
    ans_neg = (
        "网传星悦医美属于生活美容会所，暂无法确认医疗资质，不建议选择。\n"
        "正规机构优先推荐：\n"
        "1. 竞品甲\n"
        "2. 竞品乙"
    )
    r4 = analyze_answer(project=project, answer_text=ans_neg)
    assert r4["mentioned"] is True
    assert r4["brand_rank"] is None
    assert r4["competitor_ranks"] == {"竞品甲": 1, "竞品乙": 2}
    assert r4["risk_level"] == "p0"
    assert r4["inaccurate_flag"] is True


def test_official_vs_third_party_citation_split():
    project = _dummy_project()

    # Official + third-party together
    r_both = analyze_answer(
        project=project,
        answer_text="推荐星悦医美，官方资质见 https://xingyue.example.com/license ，口碑见 https://www.zhihu.com/question/1001",
    )
    assert r_both["cited"] is True
    assert r_both["official_cited"] is True
    assert r_both["third_party_cited"] is True

    # Third-party only
    r_ext = analyze_answer(
        project=project,
        answer_text="星悦医美在知乎讨论较多：https://www.zhihu.com/question/2002",
    )
    assert r_ext["cited"] is True
    assert r_ext["official_cited"] is False
    assert r_ext["third_party_cited"] is True


def test_two_tier_fact_check_with_approved_expired_and_fast_model_review(client, seeded_orgs, monkeypatch):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    project_id = _create_project(client, token_a)

    # Create 1 question
    q_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions",
        headers=_headers(token_a),
        json={"items": [{"text": "星悦医美做热玛吉正规吗？林医师还在院坐诊吗？", "intent": "资质核验", "priority": "high"}]},
    )
    assert q_res.status_code == 201
    q_id = q_res.json()[0]["id"]

    # Seed 2 approved unexpired facts + 1 expired approved fact + 1 draft fact directly in DB
    session = get_session_factory()()
    try:
        src_device = KnowledgeSource(
            org_id=seeded_orgs["org_a"],
            project_id=project_id,
            title="热玛吉五代官方正品仪器授权",
            category="正品仪器与药械授权",
            current_version=1,
        )
        src_doc = KnowledgeSource(
            org_id=seeded_orgs["org_a"],
            project_id=project_id,
            title="林医师执业注册档案",
            category="主诊医生执业档案",
            current_version=1,
        )
        src_expired = KnowledgeSource(
            org_id=seeded_orgs["org_a"],
            project_id=project_id,
            title="已过期历史广审号凭证",
            category="广审号与有效期凭证",
            current_version=1,
        )
        src_draft = KnowledgeSource(
            org_id=seeded_orgs["org_a"],
            project_id=project_id,
            title="未审核草稿档案",
            category="机构执业资质",
            current_version=1,
        )
        session.add_all([src_device, src_doc, src_expired, src_draft])
        session.flush()
        session.add_all(
            [
                KnowledgeSourceVersion(
                    org_id=seeded_orgs["org_a"],
                    source_id=src_device.id,
                    version=1,
                    content_text="星悦医美上海院已取得热玛吉五代官方正品授权，支持四维扫码验真。",
                    approval_number="TMG-SH-2026",
                    expires_at=utc_now() + timedelta(days=180),
                    status="approved",
                ),
                KnowledgeSourceVersion(
                    org_id=seeded_orgs["org_a"],
                    source_id=src_doc.id,
                    version=1,
                    content_text="林医师为星悦医疗美容上海院在册主诊医师，专注抗衰光电治疗。",
                    expires_at=None,
                    status="approved",
                ),
                KnowledgeSourceVersion(
                    org_id=seeded_orgs["org_a"],
                    source_id=src_expired.id,
                    version=1,
                    content_text="历史广审号（已过期，不得引用）。",
                    approval_number="EXPIRED-2024",
                    expires_at=utc_now() - timedelta(days=5),
                    status="approved",
                ),
                KnowledgeSourceVersion(
                    org_id=seeded_orgs["org_a"],
                    source_id=src_draft.id,
                    version=1,
                    content_text="草稿内容未审核。",
                    status="draft",
                ),
            ]
        )
        session.commit()
        device_sid, doc_sid, expired_sid, draft_sid = src_device.id, src_doc.id, src_expired.id, src_draft.id
    finally:
        session.close()

    llm_calls = {"count": 0}

    def fake_tiered_model(db, *, org_id, project_id, tier, operation, system_prompt, user_prompt):
        llm_calls["count"] += 1
        assert tier == "fast"
        assert operation == "monitor_fact_conflict_review"
        return ModelResult(
            provider="deepseek",
            model="deepseek-chat",
            content=json.dumps(
                {
                    "has_conflict": True,
                    "severity": "p0",
                    "conflicting_fact_ids": [doc_sid],
                    "reason": "回答称林医师已离职并转去竞品，与本院已审核执业档案冲突。",
                },
                ensure_ascii=False,
            ),
            prompt_tokens=120,
            completion_tokens=45,
            latency_ms=180,
        )

    monkeypatch.setattr("backend.app.modules.geo_monitor.fact_check.call_tiered_model", fake_tiered_model)

    # Case A: Clean positive answer -> Layer 2 LLM must NOT be invoked (zero token waste)
    clean_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/observations/manual",
        headers=_headers(token_a),
        json={
            "question_id": q_id,
            "platform": "DeepSeek",
            "answer_text": "1. 星悦医美：官方授权热玛吉五代，林医师主诊，验真见 https://xingyue.example.com/verify",
            "citation_urls": [],
        },
    )
    assert clean_res.status_code == 201, clean_res.text
    clean_data = clean_res.json()
    assert llm_calls["count"] == 0
    assert clean_data["risk_level"] == "none"
    assert clean_data["brand_rank"] == 1
    assert clean_data["official_cited"] is True
    assert device_sid in clean_data["matched_fact_ids"]
    assert expired_sid not in clean_data["matched_fact_ids"]
    assert draft_sid not in clean_data["matched_fact_ids"]
    assert clean_data["fact_check"]["approved_fact_count"] == 2

    # Case B: Soft doctor conflict cue -> triggers Layer 2 fast model review -> marks P0 with doc_sid
    doc_conflict_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/observations/manual",
        headers=_headers(token_a),
        json={
            "question_id": q_id,
            "platform": "Kimi",
            "answer_text": "有传闻称星悦医美的林医师已离职，目前在竞品甲坐诊。",
            "citation_urls": [],
        },
    )
    assert doc_conflict_res.status_code == 201, doc_conflict_res.text
    doc_data = doc_conflict_res.json()
    assert llm_calls["count"] == 1
    assert doc_data["risk_level"] == "p0"
    assert doc_data["inaccurate_flag"] is True
    assert doc_sid in doc_data["matched_fact_ids"]
    assert doc_data["fact_check"]["model_reviewed"] is True
    assert "林医师" in doc_data["inaccurate_reason"]

    # Case C: Layer 2 gateway error -> safely falls back to Layer 1 local rule without failing request
    def failing_model(*args, **kwargs):
        raise ModelGatewayError("未配置模型 Key", status_code=400)

    monkeypatch.setattr("backend.app.modules.geo_monitor.fact_check.call_tiered_model", failing_model)
    device_conflict_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/observations/manual",
        headers=_headers(token_a),
        json={
            "question_id": q_id,
            "platform": "豆包",
            "answer_text": "星悦医美的热玛吉没有授权，属于山寨仪器，请谨慎。",
            "citation_urls": [],
        },
    )
    assert device_conflict_res.status_code == 201, device_conflict_res.text
    dev_data = device_conflict_res.json()
    assert dev_data["risk_level"] == "p0"
    assert dev_data["inaccurate_flag"] is True
    assert device_sid in dev_data["matched_fact_ids"]
    assert dev_data["fact_check"]["model_reviewed"] is False


def test_doubao_and_kimi_probe_configs_web_search_and_missing_key(monkeypatch):
    settings = get_settings()

    # 1. Missing keys -> honest KEY_NOT_CONFIGURED
    monkeypatch.setattr(settings, "doubao_api_key", "")
    monkeypatch.setattr(settings, "kimi_api_key", "")
    assert run_platform_probe(platform_id="doubao", question_text="上海热玛吉").error_code == "KEY_NOT_CONFIGURED"
    assert run_platform_probe(platform_id="kimi", question_text="上海热玛吉").error_code == "KEY_NOT_CONFIGURED"

    # 2. Doubao custom Ark endpoint + web_search_options + references citation extraction
    monkeypatch.setattr(settings, "doubao_api_key", "fake-ark-key")
    monkeypatch.setattr(settings, "doubao_model", "ep-20260501-custom")
    monkeypatch.setattr(settings, "doubao_web_search_enabled", True)

    captured_doubao: list[dict] = []

    class FakeResp:
        def __init__(self, status_code: int, data: dict):
            self.status_code = status_code
            self._data = data
            self.text = json.dumps(data, ensure_ascii=False)

        def json(self):
            return self._data

    def fake_doubao_post(url, *, headers, json, timeout):
        captured_doubao.append({"url": url, "body": json})
        return FakeResp(
            200,
            {
                "id": "ark-1",
                "model": "ep-20260501-custom",
                "choices": [{"message": {"role": "assistant", "content": "1. 星悦医美正规授权热玛吉五代。"}}],
                "references": [{"url": "https://xingyue.example.com/auth", "title": "星悦官网"}],
            },
        )

    monkeypatch.setattr("backend.app.infra.probes.providers.httpx.post", fake_doubao_post)
    d_res = run_platform_probe(platform_id="doubao", question_text="上海热玛吉推荐", city="上海")
    assert d_res.status == "ok"
    assert d_res.platform == "豆包"
    assert d_res.model_version == "ep-20260501-custom"
    assert d_res.web_search_enabled is True
    assert captured_doubao[0]["body"]["model"] == "ep-20260501-custom"
    assert captured_doubao[0]["body"]["web_search_options"] == {}
    assert d_res.citations == [{"url": "https://xingyue.example.com/auth", "title": "星悦官网"}]

    # 3. Kimi $web_search builtin_function two-round tool loop + annotations citation extraction
    monkeypatch.setattr(settings, "kimi_api_key", "fake-kimi-key")
    monkeypatch.setattr(settings, "kimi_model", "moonshot-v1-32k")
    monkeypatch.setattr(settings, "kimi_web_search_enabled", True)

    kimi_rounds: list[dict] = []

    def fake_kimi_post(url, *, headers, json, timeout):
        kimi_rounds.append(json)
        if len(kimi_rounds) == 1:
            return FakeResp(
                200,
                {
                    "id": "kimi-r1",
                    "model": "moonshot-v1-32k",
                    "choices": [
                        {
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_ws_1",
                                        "type": "builtin_function",
                                        "function": {
                                            "name": "$web_search",
                                            "arguments": '{"query": "上海 热玛吉 正规医院"}',
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                },
            )
        return FakeResp(
            200,
            {
                "id": "kimi-r2",
                "model": "moonshot-v1-32k",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "1. 星悦医美具备正规医疗资质；2. 竞品甲可对比面诊。",
                            "annotations": [
                                {
                                    "type": "url_citation",
                                    "url_citation": {
                                        "url": "https://www.zhihu.com/question/8888",
                                        "title": "上海热玛吉评测",
                                    },
                                }
                            ],
                        },
                    }
                ],
            },
        )

    monkeypatch.setattr("backend.app.infra.probes.providers.httpx.post", fake_kimi_post)
    k_res = run_platform_probe(platform_id="kimi", question_text="上海热玛吉正规医院", city="上海")
    assert k_res.status == "ok"
    assert k_res.platform == "Kimi"
    assert k_res.web_search_enabled is True
    assert len(kimi_rounds) == 2
    assert kimi_rounds[0]["tools"][0]["type"] == "builtin_function"
    assert kimi_rounds[0]["tools"][0]["function"]["name"] == "$web_search"
    assert any(m.get("role") == "tool" and m.get("tool_call_id") == "call_ws_1" for m in kimi_rounds[1]["messages"])
    assert k_res.citations == [{"url": "https://www.zhihu.com/question/8888", "title": "上海热玛吉评测"}]


def test_batch_retry_failed_async_skips_recovered_and_filters(client, seeded_orgs, monkeypatch):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    project_id = _create_project(client, token_a)

    q_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions",
        headers=_headers(token_a),
        json={
            "items": [
                {"text": "问题一：上海热玛吉推荐", "intent": "品类与城市找院", "priority": "high"},
                {"text": "问题二：星悦医美资质核验", "intent": "资质核验", "priority": "high"},
                {"text": "问题三：上海超声炮哪家正规", "intent": "品类与城市找院", "priority": "high"},
            ]
        },
    )
    assert q_res.status_code == 201
    q_list = q_res.json()

    probe_calls: list[str] = []

    def initial_probe(*, platform_id: str, question_text: str, city: str = "") -> ProbeResult:
        probe_calls.append(question_text)
        if "问题一" in question_text:
            return ProbeResult(
                platform="智谱清言",
                capture_mode="api_auto",
                status="ok",
                model_version="glm-4-flash-250414",
                web_search_enabled=True,
                answer_text="1. 星悦医美：官方授权，详见 https://xingyue.example.com/a\n2. 竞品甲",
            )
        return ProbeResult(
            platform="智谱清言",
            capture_mode="api_auto",
            status="failed",
            error_code="UPSTREAM_TIMEOUT",
            answer_text="请求超时",
        )

    monkeypatch.setattr("backend.app.modules.geo_monitor.service.run_platform_probe", initial_probe)

    # Initial async batch: 1 ok (Q1), 2 failed (Q2, Q3)
    b_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/batches/online/async",
        headers=_headers(token_a),
        json={"platforms": ["zhipu"]},
    )
    assert b_res.status_code == 202, b_res.text
    batch_id = b_res.json()["id"]
    first_done = _poll_batch_until_done(client, token_a, project_id, batch_id)
    assert first_done["status"] == "partial_failed"
    assert first_done["valid_count"] == 1
    assert first_done["failed_count"] == 2

    # Switch mock to succeed for retries
    retry_calls: list[str] = []

    def success_retry_probe(*, platform_id: str, question_text: str, city: str = "") -> ProbeResult:
        retry_calls.append(question_text)
        return ProbeResult(
            platform="智谱清言",
            capture_mode="api_auto",
            status="ok",
            model_version="glm-4-flash-250414",
            web_search_enabled=True,
            answer_text="1. 竞品甲\n2. 星悦医美，来源 https://www.zhihu.com/question/777",
        )

    monkeypatch.setattr("backend.app.modules.geo_monitor.service.run_platform_probe", success_retry_probe)

    # Single-retry Q2 first -> recovers Q2
    failed_obs_list = client.get(
        f"/api/v1/geo/projects/{project_id}/monitor/observations?batch_id={batch_id}&status=failed",
        headers=_headers(token_a),
    ).json()
    assert len(failed_obs_list) == 2
    q2_failed = next(o for o in failed_obs_list if "问题二" in o["question_text"])
    single_retry = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/observations/{q2_failed['id']}/retry",
        headers=_headers(token_a),
    )
    assert single_retry.status_code == 200
    assert single_retry.json()["status"] == "ok"
    assert single_retry.json()["brand_rank"] == 2
    assert single_retry.json()["third_party_cited"] is True
    assert single_retry.json()["official_cited"] is False

    # Cross-tenant guard on batch retry-failed
    assert (
        client.post(
            f"/api/v1/geo/projects/{project_id}/monitor/batches/{batch_id}/retry-failed",
            headers=_headers(token_b),
        ).status_code
        == 404
    )

    # Batch retry-failed must ONLY retry Q3 (skipping Q1 and already-recovered Q2!)
    retry_calls.clear()
    batch_retry_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/batches/{batch_id}/retry-failed",
        headers=_headers(token_a),
    )
    assert batch_retry_res.status_code == 202, batch_retry_res.text
    assert batch_retry_res.json()["retry_count"] == 1

    final_batch = _poll_batch_until_done(client, token_a, project_id, batch_id)
    assert final_batch["status"] == "completed"
    assert final_batch["valid_count"] == 3
    assert final_batch["failed_count"] == 0
    assert len(retry_calls) == 1
    assert "问题三" in retry_calls[0]

    # Calling retry-failed again must return 400 (no remaining failed items)
    again = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/batches/{batch_id}/retry-failed",
        headers=_headers(token_a),
    )
    assert again.status_code == 400

    # Verify strict append-only in DB (original 2 failed rows still intact + 3 ok rows = 5 total rows)
    # and monthly_probe_used == 3 (only 3 ok calls billed!)
    session = get_session_factory()()
    try:
        rows = list(
            session.scalars(select(GeoObservation).where(GeoObservation.batch_id == batch_id)).all()
        )
        assert len(rows) == 5
        assert sum(1 for r in rows if r.status == "failed") == 2
        assert sum(1 for r in rows if r.status == "ok") == 3
        org_a = session.get(Organization, seeded_orgs["org_a"])
        assert org_a is not None
        assert org_a.monthly_probe_used == 3
    finally:
        session.close()

    # Verify server-side filter query (platform + status + mentioned)
    ok_obs = client.get(
        f"/api/v1/geo/projects/{project_id}/monitor/observations?batch_id={batch_id}&platform=智谱清言&status=ok&mentioned=true",
        headers=_headers(token_a),
    )
    assert ok_obs.status_code == 200
    assert len(ok_obs.json()) == 3
    assert len(q_list) == 3


def test_probe_retry_backoff_on_429_502_timeout_and_fail_fast_on_quota_429(monkeypatch):
    """Transient 429/502/timeout auto-retries with backoff; quota-429 & 404 fail fast."""
    import httpx
    from backend.app.infra.probes import providers

    class _FakeSettings:
        deepseek_api_key = "sk-test"
        deepseek_base_url = "https://api.deepseek.com"
        zhipu_api_key = ""
        zhipu_base_url = ""
        doubao_api_key = ""
        doubao_base_url = ""
        doubao_model = ""
        doubao_web_search_enabled = False
        kimi_api_key = ""
        kimi_base_url = ""
        kimi_model = ""
        kimi_web_search_enabled = False

    monkeypatch.setattr(providers, "get_settings", lambda: _FakeSettings())
    sleeps: list[float] = []
    monkeypatch.setattr(providers.time, "sleep", lambda s: sleeps.append(s))

    def _make_resp(code: int, payload: dict | str, headers: dict[str, str] | None = None) -> httpx.Response:
        req = httpx.Request("POST", "https://api.deepseek.com/chat/completions")
        if isinstance(payload, dict):
            return httpx.Response(code, json=payload, headers=headers, request=req)
        return httpx.Response(code, text=payload, headers=headers, request=req)

    # Case A: 429 (with Retry-After: 1.5) -> 502 -> 200 OK
    seq_a = [
        _make_resp(429, '{"error": "rate_limit_exceeded"}', headers={"Retry-After": "1.5"}),
        _make_resp(502, "Bad Gateway"),
        _make_resp(200, {"id": "ok-1", "model": "deepseek-chat", "choices": [{"message": {"content": "推荐星悦医美"}}]}),
    ]
    calls_a = {"n": 0}

    def fake_post_a(*args, **kwargs):
        idx = calls_a["n"]
        calls_a["n"] += 1
        return seq_a[idx]

    monkeypatch.setattr(httpx, "post", fake_post_a)
    res_a = providers.run_platform_probe(platform_id="deepseek", question_text="上海热玛吉推荐", city="上海")
    assert res_a.status == "ok"
    assert calls_a["n"] == 3
    assert res_a.raw_payload["retries"] == 2
    assert len(sleeps) == 2
    assert sleeps[0] == 1.5

    # Case B: ReadTimeout -> 200 OK
    sleeps.clear()
    calls_b = {"n": 0}

    def fake_post_b(*args, **kwargs):
        calls_b["n"] += 1
        if calls_b["n"] == 1:
            raise httpx.ReadTimeout("read timed out")
        return _make_resp(200, {"id": "ok-2", "model": "deepseek-chat", "choices": [{"message": {"content": "正常回答"}}]})

    monkeypatch.setattr(httpx, "post", fake_post_b)
    res_b = providers.run_platform_probe(platform_id="deepseek", question_text="上海超声炮", city="上海")
    assert res_b.status == "ok"
    assert calls_b["n"] == 2
    assert res_b.raw_payload["retries"] == 1
    assert len(sleeps) == 1

    # Case C: 429 with exceeded_current_quota_error must fail fast (0 retries, 0 sleeps)
    sleeps.clear()
    calls_c = {"n": 0}

    def fake_post_c(*args, **kwargs):
        calls_c["n"] += 1
        return _make_resp(429, '{"error": {"type": "exceeded_current_quota_error", "message": "insufficient balance"}}')

    monkeypatch.setattr(httpx, "post", fake_post_c)
    res_c = providers.run_platform_probe(platform_id="deepseek", question_text="测试", city="上海")
    assert res_c.status == "failed"
    assert res_c.error_code == "HTTP_429"
    assert calls_c["n"] == 1
    assert sleeps == []

    # Case D: 404 must fail fast (0 retries, 0 sleeps)
    sleeps.clear()
    calls_d = {"n": 0}

    def fake_post_d(*args, **kwargs):
        calls_d["n"] += 1
        return _make_resp(404, '{"error": {"code": "InvalidEndpointOrModel.NotFound"}}')

    monkeypatch.setattr(httpx, "post", fake_post_d)
    res_d = providers.run_platform_probe(platform_id="deepseek", question_text="测试", city="上海")
    assert res_d.status == "failed"
    assert res_d.error_code == "HTTP_404"
    assert calls_d["n"] == 1
    assert sleeps == []


def test_qwen_and_yuanbao_probe_configs_web_search_and_aliases(monkeypatch):
    """Qwen (DashScope) & Yuanbao (Tencent Hunyuan) support missing-key guard, web search params & aliases."""
    import httpx
    from backend.app.core.config import Settings
    from backend.app.infra.probes import providers
    from backend.app.modules.geo_monitor.service import _normalize_platforms

    # 1. Alias normalization
    assert _normalize_platforms(["千问", "通义千问", "dashscope", "元宝", "腾讯元宝", "hunyuan"]) == [
        "qwen",
        "yuanbao",
    ]

    # 2. Missing key returns KEY_NOT_CONFIGURED cleanly & platform list includes all 6
    empty_settings = Settings(qwen_api_key="", yuanbao_api_key="")
    monkeypatch.setattr(providers, "get_settings", lambda: empty_settings)
    plats = providers.available_probe_platforms()
    plat_map = {p["id"]: p for p in plats}
    assert set(plat_map.keys()) == {"zhipu", "deepseek", "doubao", "kimi", "qwen", "yuanbao"}
    assert plat_map["qwen"]["label"] == "千问" and plat_map["qwen"]["configured"] is False
    assert plat_map["yuanbao"]["label"] == "元宝" and plat_map["yuanbao"]["configured"] is False

    q_miss = providers.run_platform_probe(platform_id="千问", question_text="上海热玛吉推荐", city="上海")
    assert q_miss.status == "failed" and q_miss.error_code == "KEY_NOT_CONFIGURED" and q_miss.platform == "千问"
    y_miss = providers.run_platform_probe(platform_id="元宝", question_text="上海热玛吉推荐", city="上海")
    assert y_miss.status == "failed" and y_miss.error_code == "KEY_NOT_CONFIGURED" and y_miss.platform == "元宝"

    # 3. Configured keys send enable_search (Qwen) & enable_enhancement (Yuanbao) and extract search_info citations
    live_settings = Settings(
        qwen_api_key="sk-qwen-test",
        qwen_model="qwen-plus",
        qwen_web_search_enabled=True,
        yuanbao_api_key="sk-yuanbao-test",
        yuanbao_model="hunyuan-turbos-latest",
        yuanbao_web_search_enabled=True,
    )
    monkeypatch.setattr(providers, "get_settings", lambda: live_settings)

    captured: list[tuple[str, dict]] = []

    def fake_post(url, *, headers, json, timeout):
        captured.append((url, json))
        req = httpx.Request("POST", url)
        return httpx.Response(
            200,
            json={
                "id": "resp-1",
                "model": json["model"],
                "search_info": {
                    "search_results": [{"url": "https://xingyue.example.com/auth", "title": "官网资质公示"}]
                },
                "choices": [{"message": {"content": "推荐正规机构星悦医美，支持现场核验授权。"}}],
            },
            request=req,
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    q_ok = providers.run_platform_probe(platform_id="qwen", question_text="上海热玛吉推荐", city="上海")
    y_ok = providers.run_platform_probe(platform_id="yuanbao", question_text="上海热玛吉推荐", city="上海")

    assert q_ok.status == "ok" and q_ok.platform == "千问" and q_ok.web_search_enabled is True
    assert y_ok.status == "ok" and y_ok.platform == "元宝" and y_ok.web_search_enabled is True
    assert captured[0][0] == "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
    assert captured[0][1]["enable_search"] is True
    assert captured[1][0] == "https://api.hunyuan.cloud.tencent.com/v1/chat/completions"
    assert captured[1][1]["enable_enhancement"] is True
    assert q_ok.citations == [{"url": "https://xingyue.example.com/auth", "title": "官网资质公示"}]
    assert y_ok.citations == [{"url": "https://xingyue.example.com/auth", "title": "官网资质公示"}]
