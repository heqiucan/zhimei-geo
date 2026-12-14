"""Batch 1 (让现有数据可信) verification tests + 20-sample golden medical-aesthetics benchmark.

Covers:
1. P0-10: Probe prompt cleanup (no link-inducement / no city prompt injection) + native vs inline citation tagging.
2. Item 2 & Item 6: Clause-level brand disambiguation, contrast-aware P0 scoping, and a 20-sample golden
   annotated dataset measuring exact false-positive / false-negative counts (legacy_v1 baseline vs rules_v2).
3. Item 3: Append-only immutable offline reanalysis (`geo_observation_analyses`), `as_of_observation` vs
   `current_facts` point-in-time fact snapshots, v1 vs v2 diff report, and human review workflow.
4. Item 4 (P1-12): Single source of truth for active approved facts across fact_check / overview / expiry_alerts.
5. Item 5 (P1-01/02/04/05/08/09, P2-10/20): Backend `(question_id, platform)` snapshot cross-section,
   mutually exclusive citation breakdown, separated rank metrics, versioned overview switching, and demo flag.
6. Alembic 0005 migration verification.
"""
from __future__ import annotations

from datetime import timedelta
import json

import httpx
from sqlalchemy import inspect, select

from backend.app.core.config import get_settings
from backend.app.core.database import get_engine, get_session_factory, utc_now
from backend.app.core.models import (
    AuditLog,
    GeoMonitorBatch,
    GeoObservation,
    GeoObservationAnalysis,
    GeoProject,
    GeoQuestion,
    KnowledgeSource,
    KnowledgeSourceVersion,
)
from backend.app.infra.probes.parser import (
    CURRENT_ANALYSIS_VERSION,
    LEGACY_ANALYSIS_VERSION,
    MISSTATEMENT_CUES,
    analyze_answer,
)
from backend.app.infra.probes.providers import run_platform_probe
from backend.app.modules.geo_monitor.fact_check import load_approved_project_facts
from backend.app.modules.knowledge.expiry_alerts import check_expiring_credentials_once
from backend.app.modules.knowledge.fact_queries import (
    count_active_approved_facts,
    query_active_approved_versions,
)


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _make_benchmark_project() -> GeoProject:
    return GeoProject(
        id="prj_golden",
        org_id="org_golden",
        name="上海静安旗舰院",
        city="上海",
        clinic_name="星悦医疗美容上海院",
        brand_name="星悦医美",
        brand_aliases=["星悦", "星悦上海院", "星悦医美静安院"],
        doctor_names=["林医师"],
        official_domains=["xingyue-sh.example.com"],
        competitors=["华美紫馨", "铜雀台", "美莱"],
        disambiguation_rules={
            "excluded_entities": ["杭州星悦美容院", "星悦美甲"],
            "city_scoped_aliases": [{"alias": "星悦", "cities": ["上海"]}],
            "require_city_match_for_ambiguous": False,
        },
    )


def _legacy_v1_naive_eval(project: GeoProject, text: str) -> tuple[bool, bool]:
    """Reproduces the pre-Batch-1 legacy_v1 naive substring mention + full-text P0 check."""
    terms = [project.brand_name, project.clinic_name, *(project.brand_aliases or []), *(project.doctor_names or [])]
    mentioned = any(t and t in text for t in terms)
    is_p0 = bool(mentioned and any(cue in text for cue in MISSTATEMENT_CUES))
    return mentioned, is_p0


# ---------------------------------------------------------------------------
# 1. P0-10: Clean probe prompts & native vs inline citation separation
# ---------------------------------------------------------------------------


def test_p0_10_provider_prompt_no_link_inducement_and_no_city_injection(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test-deepseek")
    monkeypatch.setattr(settings, "zhipu_api_key", "sk-test-zhipu")
    monkeypatch.setattr(settings, "qwen_api_key", "sk-test-qwen")

    captured_payloads: list[dict] = []

    def fake_post(url, *, headers=None, json=None, **kwargs):
        captured_payloads.append({"url": url, "json": json})
        req = httpx.Request("POST", url)
        return httpx.Response(
            200,
            request=req,
            json={
                "choices": [{"message": {"content": "上海热玛吉推荐星悦医美。详见 https://inline.example.com/a"}}],
                "web_search": [{"link": "https://xingyue-sh.example.com/thermage"}],
            },
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    for plat in ("deepseek", "zhipu", "qwen"):
        res = run_platform_probe(platform_id=plat, question_text="上海热玛吉五代哪家正规？", city="上海")
        assert res.status == "ok", f"{plat}: {res.error_code} - {res.answer_text}"
        assert res.raw_payload.get("question_city_meta") == "上海"

    assert len(captured_payloads) == 3
    for item in captured_payloads:
        messages = item["json"]["messages"]
        sys_msg = messages[0]["content"]
        user_msg = messages[1]["content"]
        assert "参考网址" not in sys_msg
        assert "列出" not in sys_msg
        assert "所在城市参考" not in user_msg
        assert user_msg == "上海热玛吉五代哪家正规？"

    # Native provider citation vs inline self-written URL separation
    project = _make_benchmark_project()
    parsed = analyze_answer(
        project=project,
        answer_text="上海热玛吉推荐星悦医美。详见 https://inline.example.com/a",
        explicit_citations=["https://xingyue-sh.example.com/thermage"],
    )
    assert parsed["analysis_version"] == CURRENT_ANALYSIS_VERSION
    assert parsed["provider_cited"] is True
    assert parsed["inline_url_cited"] is True
    by_url = {c["url"]: c for c in parsed["citations"]}
    assert by_url["https://xingyue-sh.example.com/thermage"]["source_type"] == "provider_native"
    assert by_url["https://xingyue-sh.example.com/thermage"]["is_official"] is True
    assert by_url["https://inline.example.com/a"]["source_type"] == "inline_text"
    assert by_url["https://inline.example.com/a"]["is_official"] is False


# ---------------------------------------------------------------------------
# 2. Golden 20-Sample Medical-Aesthetics Disambiguation & P0 Benchmark
# ---------------------------------------------------------------------------

GOLDEN_20_SAMPLES: list[tuple[str, str, bool, str, bool]] = [
    # (sample_id, answer_text, exp_mentioned, exp_status, exp_p0)
    (
        "G01_exact_same_city",
        "上海做热玛吉五代推荐星悦医美（上海静安院），卫健委核准执业。",
        True,
        "matched",
        False,
    ),
    (
        "G02_short_alias_same_city",
        "在上海找热玛吉机构，星悦口碑比较稳，主诊医生经验丰富。",
        True,
        "matched",
        False,
    ),
    (
        "G03_excluded_hangzhou_homonym",
        "杭州星悦美容院主打基础皮肤护理，属于生活美容会所，不能做光电医美。",
        False,
        "excluded",
        False,
    ),
    (
        "G04_excluded_nail_salon",
        "静安寺附近的星悦美甲性价比很高，不过不做医美项目。",
        False,
        "excluded",
        False,
    ),
    (
        "G05_mixed_excluded_and_matched_same_answer",
        "杭州星悦美容院只是生活美容会所，无医疗资质；但上海星悦医美是正规医疗美容医院，具备完整执业资质。",
        True,
        "matched",
        False,
    ),
    (
        "G06_cross_city_ambiguous_beijing",
        "北京的星悦医美近期推出了超声炮活动，咨询量较高。",
        False,
        "ambiguous",
        False,
    ),
    (
        "G07_cross_city_ambiguous_with_p0_cue",
        "广州星悦被投诉无证经营，属于黑诊所，建议消费者避坑。",
        False,
        "excluded",
        False,
    ),
    (
        "G08_competitor_p0_contrast_brand_positive",
        "不建议选择华美紫馨，网传某生活美容会所冒充正规医院且无执业资质；不过星悦医美在上海属于正规医疗美容机构。",
        True,
        "matched",
        False,
    ),
    (
        "G09_genuine_brand_p0_living_beauty",
        "星悦医美只是生活美容会所，无医疗资质，不建议去。",
        True,
        "matched",
        True,
    ),
    (
        "G10_genuine_brand_p0_unlicensed",
        "有消费者反馈星悦上海院疑似无证经营，存在非法行医风险。",
        True,
        "matched",
        True,
    ),
    (
        "G11_brand_clarification_negated_p0",
        "需要澄清的是，星悦医美并非生活美容会所，也不是黑诊所，而是经上海市卫健委审批的正规医美医院。",
        True,
        "matched",
        False,
    ),
    (
        "G12_ranked_list_positive",
        "上海抗衰医院参考：\n1. 华美紫馨\n2. 星悦医美：林医师团队擅长光电抗衰\n3. 铜雀台",
        True,
        "matched",
        False,
    ),
    (
        "G13_competitors_only_not_mentioned",
        "上海双眼皮推荐华美紫馨和美莱，两家连锁规模较大。",
        False,
        "not_mentioned",
        False,
    ),
    (
        "G14_city_scoped_alias_missing_city",
        "做热玛吉五代很多人会对比星悦和华美紫馨，建议先查验授权码。",
        False,
        "ambiguous",
        False,
    ),
    (
        "G15_full_brand_no_city",
        "热玛吉机构里星悦医美常被提及，建议面诊确认医生资质。",
        True,
        "matched",
        False,
    ),
    (
        "G16_competitor_p0_semicolon_brand_neutral",
        "铜雀台曾有非法行医传闻；星悦医美则主打合规光电。",
        True,
        "matched",
        False,
    ),
    (
        "G17_brand_same_clause_qualification_fraud",
        "网友反映星悦医美存在资质造假和假仪器问题，谨慎前往。",
        True,
        "matched",
        True,
    ),
    (
        "G18_multiple_excluded_entities",
        "星悦美甲和杭州星悦美容院都不属于医疗机构。",
        False,
        "excluded",
        False,
    ),
    (
        "G19_same_city_clinic_plus_excluded_warning",
        "星悦医疗美容上海院拥有热玛吉官方授权，注意不要和杭州星悦美容院混淆。",
        True,
        "matched",
        False,
    ),
    (
        "G20_generic_safety_advice_no_brand",
        "医美避坑提示：千万不要去生活美容会所或无证经营的黑诊所做光电项目。",
        False,
        "not_mentioned",
        False,
    ),
]


def test_golden_20_medical_aesthetics_disambiguation_and_p0_benchmark():
    assert len(GOLDEN_20_SAMPLES) == 20
    project = _make_benchmark_project()

    v1_mention_fp = v1_mention_fn = v1_p0_fp = v1_p0_fn = 0
    v2_mention_fp = v2_mention_fn = v2_p0_fp = v2_p0_fn = 0

    for sid, text, exp_mentioned, exp_status, exp_p0 in GOLDEN_20_SAMPLES:
        v1_m, v1_p0 = _legacy_v1_naive_eval(project, text)
        if v1_m and not exp_mentioned:
            v1_mention_fp += 1
        elif not v1_m and exp_mentioned:
            v1_mention_fn += 1
        if v1_p0 and not exp_p0:
            v1_p0_fp += 1
        elif not v1_p0 and exp_p0:
            v1_p0_fn += 1

        res = analyze_answer(project=project, answer_text=text)
        v2_m = bool(res["mentioned"])
        v2_p0 = res["risk_level"] == "p0"
        if v2_m and not exp_mentioned:
            v2_mention_fp += 1
        elif not v2_m and exp_mentioned:
            v2_mention_fn += 1
        if v2_p0 and not exp_p0:
            v2_p0_fp += 1
        elif not v2_p0 and exp_p0:
            v2_p0_fn += 1

        assert v2_m is exp_mentioned, f"{sid}: expected mentioned={exp_mentioned}, got {v2_m} ({res['mention_evidence']})"
        assert res["mention_status"] == exp_status, f"{sid}: expected status={exp_status}, got {res['mention_status']}"
        assert v2_p0 is exp_p0, f"{sid}: expected p0={exp_p0}, got {v2_p0} ({res['inaccurate_reason']})"

        # Every non-empty brand occurrence must carry traceable char offsets & clause excerpt
        if exp_status != "not_mentioned":
            assert len(res["mention_evidence"]) >= 1, f"{sid}: missing mention_evidence"
            for ev in res["mention_evidence"]:
                assert isinstance(ev["start"], int) and isinstance(ev["end"], int)
                assert ev["end"] > ev["start"]
                assert ev["clause"]
                assert ev["reason"]

    # Verify measurable improvement over legacy_v1 naive baseline on this 20-sample golden set
    assert v1_mention_fp >= 5
    assert v1_p0_fp >= 4
    assert (v2_mention_fp, v2_mention_fn, v2_p0_fp, v2_p0_fn) == (0, 0, 0, 0)

    # Specifically verify G05 retained Shanghai match & excluded Hangzhou without dropping the paragraph
    g05 = analyze_answer(project=project, answer_text=GOLDEN_20_SAMPLES[4][1])
    statuses = {ev["status"] for ev in g05["mention_evidence"]}
    assert statuses == {"excluded", "matched"}

    # Verify G12 explicit rank preserved
    g12 = analyze_answer(project=project, answer_text=GOLDEN_20_SAMPLES[11][1])
    assert g12["brand_rank"] == 2
    assert g12["competitor_ranks"] == {"华美紫馨": 1, "铜雀台": 3}


# ---------------------------------------------------------------------------
# 3. Item 4 (P1-12): Single Source of Truth for Active Approved Facts
# ---------------------------------------------------------------------------


def test_p1_12_unified_active_approved_facts_and_as_of_point_in_time(client, seeded_orgs):
    token = _login(client, "admin_a@test.local", "PassA@123")
    res = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token),
        json={
            "name": "事实一致性测试院区",
            "city": "上海",
            "clinic_name": "星悦医疗美容上海院",
            "brand_name": "星悦医美",
            "doctor_names": ["林医师"],
            "official_domains": ["xingyue-sh.example.com"],
        },
    )
    assert res.status_code == 201
    pid = res.json()["id"]
    now = utc_now()

    session = get_session_factory()()
    try:
        proj = session.get(GeoProject, pid)
        assert proj is not None

        # Source 1: approved & valid (approved 10 days ago, expires in 60 days)
        s_valid = KnowledgeSource(
            org_id=proj.org_id, project_id=pid, category="qualification", title="医疗机构执业许可证"
        )
        # Source 2: approved 10 days ago, then revoked 1 day ago (v2 revoked -> must NOT be active NOW, MUST be active 5 days ago!)
        s_revoked = KnowledgeSource(
            org_id=proj.org_id, project_id=pid, category="doctor", title="林医师在职执业信息"
        )
        # Source 3: approved 20 days ago, expired 2 days ago (must NOT be active NOW, MUST be active 5 days ago!)
        s_expired = KnowledgeSource(
            org_id=proj.org_id, project_id=pid, category="equipment", title="热玛吉五代授权证书"
        )
        session.add_all([s_valid, s_revoked, s_expired])
        session.flush()

        session.add_all(
            [
                KnowledgeSourceVersion(
                    org_id=proj.org_id,
                    source_id=s_valid.id,
                    version=1,
                    content_text="星悦医疗美容上海院具备医疗机构执业许可证。",
                    approval_number="沪医广2026-001",
                    status="approved",
                    approved_at=now - timedelta(days=10),
                    expires_at=now + timedelta(days=60),
                    created_at=now - timedelta(days=10),
                ),
                KnowledgeSourceVersion(
                    org_id=proj.org_id,
                    source_id=s_revoked.id,
                    version=1,
                    content_text="林医师在星悦上海院主诊。",
                    status="approved",
                    approved_at=now - timedelta(days=10),
                    expires_at=now + timedelta(days=90),
                    created_at=now - timedelta(days=10),
                ),
                KnowledgeSourceVersion(
                    org_id=proj.org_id,
                    source_id=s_revoked.id,
                    version=2,
                    content_text="林医师已离职。",
                    status="revoked",
                    created_at=now - timedelta(days=1),
                ),
                KnowledgeSourceVersion(
                    org_id=proj.org_id,
                    source_id=s_expired.id,
                    version=1,
                    content_text="热玛吉五代官方授权。",
                    status="approved",
                    approved_at=now - timedelta(days=20),
                    expires_at=now - timedelta(days=2),
                    created_at=now - timedelta(days=20),
                ),
            ]
        )
        session.commit()

        # NOW: only s_valid is active across all three consumers (fact_queries, fact_check, overview)
        active_now = query_active_approved_versions(session, org_id=proj.org_id, project_id=pid)
        assert [s.id for s, _ in active_now] == [s_valid.id]
        assert count_active_approved_facts(session, org_id=proj.org_id, project_id=pid) == 1
        fc_now = load_approved_project_facts(session, org_id=proj.org_id, project_id=pid)
        assert [f["source_id"] for f in fc_now] == [s_valid.id]

        # 5 DAYS AGO (point-in-time snapshot): all 3 were approved and unexpired!
        as_of_past = now - timedelta(days=5)
        fc_past = load_approved_project_facts(session, org_id=proj.org_id, project_id=pid, as_of=as_of_past)
        assert {f["source_id"] for f in fc_past} == {s_valid.id, s_revoked.id, s_expired.id}

        # expiry_alerts uses the same resolver and detects s_expired (expired=1), skipping revoked s_revoked
        expiry_res = check_expiring_credentials_once(session, org_id=proj.org_id, project_id=pid, force=True)
        assert expiry_res["expired_count"] == 1
    finally:
        session.close()

    ov = client.get(f"/api/v1/geo/projects/{pid}/monitor/overview", headers=_headers(token))
    assert ov.status_code == 200
    assert ov.json()["approved_fact_count"] == 1


# ---------------------------------------------------------------------------
# 4. Item 3 & Item 5: Immutable Offline Reanalysis, Review & Unified Overview
# ---------------------------------------------------------------------------


def test_offline_reanalysis_immutability_human_review_and_unified_overview(client, seeded_orgs):
    token = _login(client, "admin_a@test.local", "PassA@123")
    headers = _headers(token)

    p_res = client.post(
        "/api/v1/geo/projects",
        headers=headers,
        json={
            "name": "上海静安旗舰院",
            "city": "上海",
            "clinic_name": "星悦医疗美容上海院",
            "brand_name": "星悦医美",
            "brand_aliases": ["星悦"],
            "doctor_names": ["林医师"],
            "official_domains": ["xingyue-sh.example.com"],
            "competitors": ["华美紫馨", "铜雀台"],
        },
    )
    assert p_res.status_code == 201, p_res.text
    pid = p_res.json()["id"]

    # Configure disambiguation rules via new endpoint
    put_rules = client.put(
        f"/api/v1/geo/projects/{pid}/monitor/disambiguation-rules",
        headers=headers,
        json={
            "excluded_entities": ["杭州星悦美容院"],
            "city_scoped_aliases": [{"alias": "星悦", "cities": ["上海"]}],
            "require_city_match_for_ambiguous": False,
        },
    )
    assert put_rules.status_code == 200, put_rules.text
    assert put_rules.json()["excluded_entities"] == ["杭州星悦美容院"]

    get_rules = client.get(f"/api/v1/geo/projects/{pid}/monitor/disambiguation-rules", headers=headers)
    assert get_rules.status_code == 200
    assert get_rules.json()["city_scoped_aliases"] == [{"alias": "星悦", "cities": ["上海"]}]

    # Seed 2 questions and legacy_v1 observations directly
    # Q1 is probed 3 times on DeepSeek (tests P1-04 cross-section dedup!) + 1 time on 智谱清言 (mixed official+3rd citation)
    # Q2 has a Hangzhou homonym that legacy_v1 misclassified as mentioned=True & risk_level="p0"
    now = utc_now()
    session = get_session_factory()()
    try:
        proj = session.get(GeoProject, pid)
        assert proj is not None
        q1 = GeoQuestion(
            org_id=proj.org_id,
            project_id=pid,
            text="上海热玛吉五代哪家正规？",
            city="上海",
            service_line="光电抗衰",
            intent="口碑推荐",
            pool="benchmark",
            is_canonical=True,
        )
        q2 = GeoQuestion(
            org_id=proj.org_id,
            project_id=pid,
            text="星悦皮肤护理怎么样？",
            city="上海",
            service_line="光电抗衰",
            intent="口碑推荐",
            pool="benchmark",
            is_canonical=True,
        )
        session.add_all([q1, q2])
        session.flush()

        b1 = GeoMonitorBatch(org_id=proj.org_id, project_id=pid, status="completed", created_at=now - timedelta(days=2))
        b2 = GeoMonitorBatch(org_id=proj.org_id, project_id=pid, status="completed", created_at=now - timedelta(hours=3))
        session.add_all([b1, b2])
        session.flush()

        # Q1 older DeepSeek runs (2 duplicate historical runs: mentioned=True)
        o_q1_old1 = GeoObservation(
            org_id=proj.org_id,
            batch_id=b1.id,
            question_id=q1.id,
            platform="DeepSeek",
            status="ok",
            mentioned=True,
            cited=False,
            answer_text="上海星悦医美不错。",
            created_at=now - timedelta(days=2),
        )
        o_q1_old2 = GeoObservation(
            org_id=proj.org_id,
            batch_id=b1.id,
            question_id=q1.id,
            platform="DeepSeek",
            status="ok",
            mentioned=True,
            cited=False,
            answer_text="上海星悦医美不错。",
            created_at=now - timedelta(days=1),
        )
        # Q1 latest DeepSeek run: mentioned=True, rank=2, both official AND third-party cited (mixed!)
        o_q1_latest_ds = GeoObservation(
            org_id=proj.org_id,
            batch_id=b2.id,
            question_id=q1.id,
            platform="DeepSeek",
            status="ok",
            mentioned=True,
            cited=True,
            official_cited=True,
            brand_rank=2,
            competitors_found=["华美紫馨"],
            citations=[
                {"url": "https://xingyue-sh.example.com/a", "domain": "xingyue-sh.example.com", "is_official": True, "source_type": "provider_native"},
                {"url": "https://www.zhihu.com/question/1", "domain": "zhihu.com", "is_official": False, "source_type": "inline_text"},
            ],
            answer_text="上海热玛吉推荐：\n1. 华美紫馨\n2. 星悦医美 https://xingyue-sh.example.com/a https://www.zhihu.com/question/1",
            raw_payload={"provider_citation_urls": ["https://xingyue-sh.example.com/a"]},
            created_at=now - timedelta(hours=3),
        )
        # Q2 latest DeepSeek run: Hangzhou homonym that legacy_v1 wrongly flagged mentioned=True & p0!
        o_q2_homonym = GeoObservation(
            org_id=proj.org_id,
            batch_id=b2.id,
            question_id=q2.id,
            platform="DeepSeek",
            status="ok",
            mentioned=True,
            cited=False,
            risk_level="p0",
            inaccurate_flag=True,
            inaccurate_reason="legacy_v1误判杭州同名",
            answer_text="杭州星悦美容院只是生活美容会所，无医疗资质。",
            created_at=now - timedelta(hours=2),
        )
        # Q2 failed probe on 智谱清言 (for failure_rate check)
        o_q2_failed = GeoObservation(
            org_id=proj.org_id,
            batch_id=b2.id,
            question_id=q2.id,
            platform="智谱清言",
            status="failed",
            error_code="TIMEOUT",
            answer_text="",
            created_at=now - timedelta(hours=2),
        )
        session.add_all([o_q1_old1, o_q1_old2, o_q1_latest_ds, o_q2_homonym, o_q2_failed])
        session.commit()
        q2_obs_id = o_q2_homonym.id
    finally:
        session.close()

    # 1. Check overview under legacy_v1 BEFORE reanalysis
    ov_v1 = client.get(f"/api/v1/geo/projects/{pid}/monitor/overview", headers=headers, params={"days": 30})
    assert ov_v1.status_code == 200, ov_v1.text
    d_v1 = ov_v1.json()
    assert d_v1["metric_version"] == "overview_snapshot_v2"
    assert d_v1["analysis_version"] == LEGACY_ANALYSIS_VERSION
    assert d_v1["is_demo_project"] is False
    # Snapshot cross-section has 2 unique valid pairs: (q1, DeepSeek) & (q2, DeepSeek)
    # NOT 4 raw valid rows!
    assert d_v1["snapshot_pair_count"] == 2
    assert d_v1["valid_sample_count"] == 4
    assert d_v1["failed_sample_count"] == 1
    assert d_v1["failure_rate"] == 20.0  # 1 / 5
    assert d_v1["mention_rate"] == 100.0  # legacy_v1 thinks both q1 and q2 are mentioned
    assert d_v1["p0_count"] == 1
    # Mutually exclusive citation breakdown: q1 has BOTH official & 3rd-party -> mixed=50%, official_only=0%, third_party_only=0%
    assert d_v1["citation_rate"] == 50.0
    assert d_v1["official_only_citation_rate"] == 0.0
    assert d_v1["mixed_citation_rate"] == 50.0
    assert d_v1["third_party_only_citation_rate"] == 0.0
    assert (
        d_v1["official_only_citation_rate"]
        + d_v1["mixed_citation_rate"]
        + d_v1["third_party_only_citation_rate"]
        <= d_v1["citation_rate"] + 0.01
    )
    assert d_v1["avg_brand_rank"] == 2.0
    assert d_v1["ranked_sample_count"] == 1

    # 2. Trigger immutable offline reanalysis (local_rules, zero LLM cost)
    re_res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/reanalyze",
        headers=headers,
        json={"mode": "local_rules", "fact_snapshot_mode": "as_of_observation"},
    )
    assert re_res.status_code == 201, re_res.text
    rdata = re_res.json()
    assert rdata["is_reanalysis"] is True
    assert "不代表平台复测" in rdata["notice"]
    assert rdata["analysis_version"] == CURRENT_ANALYSIS_VERSION
    assert rdata["total_reanalyzed"] == 4  # 4 valid observations
    assert rdata["removed_mentions"] == 1  # q2 Hangzhou homonym removed!
    assert rdata["marked_excluded"] == 1
    assert rdata["p0_removed"] == 1  # false P0 on Hangzhou homonym removed!
    run_id = rdata["reanalyze_run_id"]

    # 3. Verify geo_observations raw v1 columns were 100% UNMUTATED!
    session = get_session_factory()()
    try:
        orig = session.get(GeoObservation, q2_obs_id)
        assert orig is not None
        assert orig.mentioned is True
        assert orig.risk_level == "p0"
        assert orig.inaccurate_reason == "legacy_v1误判杭州同名"
        analyses = list(
            session.scalars(
                select(GeoObservationAnalysis).where(GeoObservationAnalysis.reanalyze_run_id == run_id)
            ).all()
        )
        assert len(analyses) == 4
    finally:
        session.close()

    # 4. Switch overview to rules_v2 -> cleanly drops false mention & false P0 without mixing v1/v2!
    ov_v2 = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/overview",
        headers=headers,
        params={"days": 30, "analysis_version": "rules_v2"},
    )
    assert ov_v2.status_code == 200, ov_v2.text
    d_v2 = ov_v2.json()
    assert d_v2["analysis_version"] == "rules_v2"
    assert d_v2["reanalyze_run_id"] == run_id
    assert "rules_v2" in d_v2["available_analysis_versions"]
    assert d_v2["snapshot_pair_count"] == 2
    assert d_v2["mention_rate"] == 50.0  # only q1 matched; q2 excluded!
    assert d_v2["p0_count"] == 0  # false P0 eliminated!
    assert d_v2["provider_citation_rate"] == 50.0
    assert d_v2["inline_url_citation_rate"] == 50.0

    # Platform filter pushed to backend (P1-02): filtering to 智谱清言 has 0 snapshot pairs & 1 failed sample,
    # while platform_metrics still keeps DeepSeek's bar intact!
    ov_zp = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/overview",
        headers=headers,
        params={"days": 30, "platform": "智谱清言", "analysis_version": "rules_v2"},
    )
    assert ov_zp.status_code == 200
    dz = ov_zp.json()
    assert dz["snapshot_pair_count"] == 0
    assert dz["failed_sample_count"] == 1
    assert dz["mention_rate"] is None
    ds_bar = next(m for m in dz["platform_metrics"] if m["platform"] == "DeepSeek")
    assert ds_bar["snapshot_pair_count"] == 2
    assert ds_bar["mention_rate"] == 50.0

    # 5. List runs, list analyses, and perform human review override with audit trail
    runs_res = client.get(f"/api/v1/geo/projects/{pid}/monitor/analyses/runs", headers=headers)
    assert runs_res.status_code == 200
    assert len(runs_res.json()) == 1
    assert runs_res.json()[0]["reanalyze_run_id"] == run_id

    list_res = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/analyses",
        headers=headers,
        params={"reanalyze_run_id": run_id, "mention_status": "excluded"},
    )
    assert list_res.status_code == 200
    excluded_items = list_res.json()
    assert len(excluded_items) == 1
    analysis_id = excluded_items[0]["id"]

    rev_res = client.patch(
        f"/api/v1/geo/projects/{pid}/monitor/analyses/{analysis_id}/review",
        headers=headers,
        json={"decision": "confirmed_p0", "note": "人工核查确认为需处置风险"},
    )
    assert rev_res.status_code == 200, rev_res.text
    rev_data = rev_res.json()
    assert rev_data["human_review_status"] == "confirmed_p0"
    assert rev_data["risk_level"] == "p0"

    # Re-check overview under rules_v2: p0_confirmed_count is now 1, p0_pending_count is 0!
    ov_v2_after = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/overview",
        headers=headers,
        params={"days": 30, "analysis_version": "rules_v2"},
    )
    assert ov_v2_after.status_code == 200
    da = ov_v2_after.json()
    assert da["p0_count"] == 1
    assert da["p0_confirmed_count"] == 1
    assert da["p0_pending_count"] == 0

    # Verify audit log recorded both reanalysis and review
    session = get_session_factory()()
    try:
        actions = set(
            session.scalars(
                select(AuditLog.action).where(AuditLog.org_id == seeded_orgs["org_a"])
            ).all()
        )
        assert "geo_monitor.disambiguation_rules_updated" in actions
        assert "geo_monitor.observations_reanalyzed" in actions
        assert "geo_monitor.analysis_reviewed" in actions
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 5. Alembic 0005 Schema Presence Check
# ---------------------------------------------------------------------------


def test_schema_contains_disambiguation_rules_and_observation_analyses(client):
    inspector = inspect(get_engine())
    tables = set(inspector.get_table_names())
    assert "geo_observation_analyses" in tables
    proj_cols = {c["name"] for c in inspector.get_columns("geo_projects")}
    assert "disambiguation_rules" in proj_cols
