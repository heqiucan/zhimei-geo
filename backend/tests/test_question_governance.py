"""Comprehensive tests for Sprint 3 question bank governance, normalizer, pagination, clustering & evidence matrix."""
from __future__ import annotations

from datetime import timedelta

from backend.app.core.database import get_session_factory, utc_now
from backend.app.core.models import GeoMonitorBatch, GeoObservation, GeoProject
from backend.app.modules.geo_monitor.normalizer import analyze_question_text, build_stem


def _login(client, email: str, password: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _create_chengdu_project(client, headers: dict[str, str]) -> str:
    res = client.post(
        "/api/v1/geo/projects",
        headers=headers,
        json={
            "name": "成都高新院 · 综合医美",
            "city": "成都",
            "clinic_name": "星悦医疗美容成都高新院",
            "brand_name": "星悦医美",
            "brand_aliases": ["星悦成都院"],
            "doctor_names": ["张医师"],
            "official_domains": ["xingyue-med.example.com"],
            "competitors": ["华美紫馨", "铜雀台"],
            "domain_pack_id": "medical_aesthetics_cn",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_normalizer_stems_and_real_medical_aesthetics_anomalies() -> None:
    """Verify real-world SEM synonym stems, cross-city, competitor, noise & SEO rewrite."""
    price_variants = [
        "割双眼皮多少钱一般",
        "一般做双眼皮多少钱",
        "开双眼皮的多少钱",
        "双眼皮多少钱",
        "割双眼皮价格表",
        "割双眼皮大概多少钱呀",
        "成都割双眼皮多少钱",
    ]
    stems = {build_stem(text, project_city="成都") for text in price_variants}
    assert len(stems) == 1, f"Expected all 双眼皮价格 variants to share 1 stem, got: {stems}"

    compare_variants = [
        "双眼皮埋线的好还是割的好",
        "割双眼皮和埋线哪个好",
        "割双眼皮是埋线好还是直接割好?",
    ]
    cmp_stems = {build_stem(text, project_city="成都") for text in compare_variants}
    assert len(cmp_stems) == 1, f"Expected compare variants to share 1 stem, got: {cmp_stems}"

    wuhan = analyze_question_text("武汉皮秒激光正规的祛斑医院", project_city="成都", brand_name="星悦医美")
    assert wuhan.query_type == "cross_city"
    assert wuhan.cross_city_name == "武汉"

    japan = analyze_question_text("日本吸脂价格", project_city="成都", brand_name="星悦医美")
    assert japan.query_type == "cross_city"
    assert japan.cross_city_name == "日本"

    korean_style = analyze_question_text("韩式双眼皮", project_city="成都", brand_name="星悦医美")
    assert korean_style.query_type == "generic"
    assert korean_style.is_short_seo is True
    assert "成都" in korean_style.rewrite_suggestion

    comp = analyze_question_text("美莱酷塑冷冻吸脂价格", project_city="成都", brand_name="星悦医美")
    assert comp.query_type == "competitor"
    assert comp.matched_brand_or_competitor == "美莱"

    noise = analyze_question_text("高搜索词", project_city="成都", brand_name="星悦医美")
    assert noise.query_type == "noise"

    assert build_stem("割割双眼皮", project_city="成都") == build_stem("割双眼皮", project_city="成都")


def test_intake_triage_preview_commit_and_variant_search(client, seeded_orgs) -> None:
    headers = _login(client, "admin_a@test.local", "PassA@123")
    pid = _create_chengdu_project(client, headers)

    seed = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions",
        headers=headers,
        json={
            "items": [
                {
                    "text": "成都割双眼皮一般多少钱？",
                    "service_line": "眼部整形",
                    "intent": "价格与费用构成",
                    "priority": "high",
                    "pool": "benchmark",
                }
            ]
        },
    )
    assert seed.status_code == 201, seed.text
    canonical_id = seed.json()[0]["id"]

    raw_text = "\n".join(
        [
            "成都热玛吉五代做一次多少钱？",
            "韩式双眼皮",
            "一般做双眼皮多少钱",
            "武汉皮秒激光正规的祛斑医院",
            "高搜索词",
        ]
    )
    prev = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions/intake-preview",
        headers=headers,
        data={"raw_text": raw_text, "source_type": "csv", "rewrite_to_geo": "true"},
    )
    assert prev.status_code == 200, prev.text
    pdata = prev.json()
    assert pdata["default_pool"] == "candidate"
    assert pdata["create_count"] == 2
    assert pdata["attach_variant_count"] == 1
    assert pdata["warning_count"] == 1
    assert pdata["blocked_count"] == 1

    by_raw = {item["raw_text"]: item for item in pdata["items"]}
    assert by_raw["韩式双眼皮"]["action"] == "rewrite_create"
    assert by_raw["韩式双眼皮"]["rewritten"] is True
    assert by_raw["一般做双眼皮多少钱"]["action"] == "attach_variant"
    assert by_raw["一般做双眼皮多少钱"]["matched_question_id"] == canonical_id
    assert by_raw["武汉皮秒激光正规的祛斑医院"]["action"] == "skip_cross_city"
    assert by_raw["高搜索词"]["action"] == "skip_noise"

    commit_items = [
        {
            "text": it["text"],
            "origin_text": it["raw_text"] if it["rewritten"] else "",
            "city": it["city"],
            "service_line": it["service_line"],
            "intent": it["intent"],
            "priority": it["priority"],
            "query_type": it["query_type"],
            "action": "attach_variant" if it["action"] == "attach_variant" else "create",
            "attach_to_question_id": it["matched_question_id"],
        }
        for it in pdata["items"]
        if it["selected"]
    ]
    committed = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions/intake-commit",
        headers=headers,
        json={
            "source_type": "csv",
            "target_pool": "candidate",
            "source_batch": "双12专项导入",
            "items": commit_items,
        },
    )
    assert committed.status_code == 201, committed.text
    cdata = committed.json()
    assert cdata["created_count"] == 2
    assert cdata["attached_variant_count"] == 1
    assert cdata["source_batch"] == "双12专项导入"

    # Searching collapsed variant text still finds its canonical cluster row
    paged = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/questions/paged",
        headers=headers,
        params={"q": "一般做双眼皮多少钱", "only_canonical": "true"},
    )
    assert paged.status_code == 200
    rows = paged.json()["items"]
    assert any(r["id"] == canonical_id and r["variant_count"] == 1 for r in rows)

    # Detail drawer lists variants cleanly
    detail = client.get(f"/api/v1/geo/projects/{pid}/monitor/questions/{canonical_id}", headers=headers)
    assert detail.status_code == 200
    assert len(detail.json()["variants"]) == 1
    variant_id = detail.json()["variants"][0]["id"]
    assert detail.json()["variants"][0]["text"] == "一般做双眼皮多少钱"

    # Detach variant promotes it back to standalone canonical question
    det = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions/{variant_id}/detach-variant",
        headers=headers,
    )
    assert det.status_code == 200
    assert det.json()["is_canonical"] is True
    assert det.json()["cluster_id"] is None


def test_facets_batch_actions_auto_cluster_and_cost_estimate(client, seeded_orgs) -> None:
    headers = _login(client, "admin_a@test.local", "PassA@123")
    pid = _create_chengdu_project(client, headers)

    add = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions",
        headers=headers,
        json={
            "items": [
                {"text": "割双眼皮多少钱一般", "service_line": "眼部整形", "priority": "medium", "pool": "candidate"},
                {"text": "割双眼皮价格表", "service_line": "眼部整形", "priority": "medium", "pool": "candidate"},
                {"text": "南京哪家割双眼皮医院比较好的医院", "service_line": "眼部整形", "priority": "medium", "pool": "candidate"},
                {"text": "高搜索词", "service_line": "综合医美", "priority": "low", "pool": "candidate"},
                {"text": "成都热玛吉五代官方授权医院有哪些？", "service_line": "光电抗衰祛斑", "priority": "high", "pool": "benchmark"},
            ]
        },
    )
    assert add.status_code == 201, add.text
    created = add.json()
    noise_id = next(q["id"] for q in created if q["text"] == "高搜索词")
    nanjing_id = next(q["id"] for q in created if "南京" in q["text"])

    facets = client.get(f"/api/v1/geo/projects/{pid}/monitor/questions/facets", headers=headers)
    assert facets.status_code == 200
    fdata = facets.json()
    assert fdata["benchmark_count"] == 1
    assert fdata["health"]["cross_city_count"] == 1
    assert fdata["health"]["noise_count"] == 1
    assert fdata["health"]["duplicate_stem_groups"] == 1

    # One-click auto-cluster duplicate stems
    auto_res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions/batch-action",
        headers=headers,
        json={"action": "auto_cluster_duplicates"},
    )
    assert auto_res.status_code == 200
    assert auto_res.json()["affected_count"] == 1

    # Batch archive noise & cross-city
    arch = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions/batch-action",
        headers=headers,
        json={"action": "archive", "question_ids": [noise_id, nanjing_id]},
    )
    assert arch.status_code == 200
    assert arch.json()["affected_count"] == 2

    # Archived item is remembered as duplicate in future intake preview
    recheck = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions/intake-preview",
        headers=headers,
        data={"raw_text": "南京哪家割双眼皮医院比较好的医院", "source_type": "manual"},
    )
    assert recheck.status_code == 200
    assert recheck.json()["items"][0]["action"] == "skip_duplicate"
    assert recheck.json()["items"][0]["matched_is_archived"] is True

    # Restore nanjing_id into active pool
    rest = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions/batch-action",
        headers=headers,
        json={"action": "restore", "question_ids": [nanjing_id], "pool": "active"},
    )
    assert rest.status_code == 200

    # Estimate probe cost for benchmark pool across 2 platforms
    est = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/estimate-cost",
        headers=headers,
        json={"platforms": ["deepseek", "zhipu"], "pool": "benchmark", "only_canonical": True},
    )
    assert est.status_code == 200
    edata = est.json()
    assert edata["question_count"] == 1
    assert edata["platform_count"] == 2
    assert edata["estimated_probes"] == 2
    assert edata["will_exceed_quota"] is False


def test_snapshot_immutability_and_fork_question(client, seeded_orgs) -> None:
    headers = _login(client, "admin_a@test.local", "PassA@123")
    pid = _create_chengdu_project(client, headers)

    created = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions",
        headers=headers,
        json={"items": [{"text": "成都热玛吉正规机构怎么查？", "service_line": "光电抗衰祛斑", "priority": "high"}]},
    ).json()
    qid = created[0]["id"]

    # Unsampled question allows direct text edit
    ok_edit = client.patch(
        f"/api/v1/geo/projects/{pid}/monitor/questions/{qid}",
        headers=headers,
        json={"text": "成都热玛吉五代官方授权机构怎么核验？"},
    )
    assert ok_edit.status_code == 200
    assert ok_edit.json()["text"] == "成都热玛吉五代官方授权机构怎么核验？"

    # Record a real observation
    obs = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/observations/manual",
        headers=headers,
        json={
            "question_id": qid,
            "platform": "DeepSeek",
            "answer_text": "1. 星悦医美具备热玛吉官方授权。",
            "citation_urls": ["https://xingyue-med.example.com/thermage"],
        },
    )
    assert obs.status_code == 201

    # Direct text edit is now strictly blocked with 409 Conflict
    blocked = client.patch(
        f"/api/v1/geo/projects/{pid}/monitor/questions/{qid}",
        headers=headers,
        json={"text": "换一个完全不同的问题？"},
    )
    assert blocked.status_code == 409

    # Metadata update still allowed
    meta_ok = client.patch(
        f"/api/v1/geo/projects/{pid}/monitor/questions/{qid}",
        headers=headers,
        json={"pool": "benchmark", "source_batch": "核心护城河"},
    )
    assert meta_ok.status_code == 200
    assert meta_ok.json()["pool"] == "benchmark"

    # Fork creates revised question, archives original, keeps historical observation intact
    forked = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions/{qid}/fork",
        headers=headers,
        json={"text": "成都热玛吉五代官方四维验真怎么查？", "archive_original": True},
    )
    assert forked.status_code == 201
    new_q = forked.json()
    assert new_q["id"] != qid
    assert new_q["origin_text"] == "成都热玛吉五代官方授权机构怎么核验？"

    old_detail = client.get(f"/api/v1/geo/projects/{pid}/monitor/questions/{qid}", headers=headers).json()
    assert old_detail["question"]["is_active"] is False
    assert old_detail["question"]["pool"] == "archived"
    assert old_detail["observation_count"] == 1
    assert old_detail["can_edit_text"] is False


def test_evidence_paged_failure_collapse_matrix_schedule_and_tenant_isolation(client, seeded_orgs) -> None:
    headers_a = _login(client, "admin_a@test.local", "PassA@123")
    headers_b = _login(client, "admin_b@test.local", "PassB@123")
    pid = _create_chengdu_project(client, headers_a)

    q_res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions",
        headers=headers_a,
        json={
            "items": [
                {
                    "text": "成都正规医院热玛吉怎么选？",
                    "service_line": "光电抗衰祛斑",
                    "priority": "high",
                    "pool": "benchmark",
                    "source_batch": "热玛吉专项",
                }
            ]
        },
    )
    assert q_res.status_code == 201
    qid = q_res.json()[0]["id"]

    # Seed two rounds of valid observations (rank #3 -> #1 => rank_delta +2) + 3 identical Doubao failures
    session = get_session_factory()()
    try:
        proj = session.get(GeoProject, pid)
        assert proj is not None
        now = utc_now()
        batch = GeoMonitorBatch(
            org_id=proj.org_id,
            project_id=pid,
            capture_mode="api_auto",
            platforms=["deepseek", "doubao"],
            status="partial_failed",
            total_count=5,
            valid_count=2,
            failed_count=3,
        )
        session.add(batch)
        session.flush()
        batch_id = batch.id

        session.add(
            GeoObservation(
                org_id=proj.org_id,
                batch_id=batch_id,
                question_id=qid,
                platform="DeepSeek",
                status="ok",
                mentioned=True,
                cited=False,
                official_cited=False,
                brand_rank=3,
                risk_level="none",
                answer_text="1. 甲医院 2. 乙医院 3. 星悦医美",
                created_at=now - timedelta(hours=2),
            )
        )
        session.add(
            GeoObservation(
                org_id=proj.org_id,
                batch_id=batch_id,
                question_id=qid,
                platform="DeepSeek",
                status="ok",
                mentioned=True,
                cited=True,
                official_cited=True,
                citations=[
                    {"url": "https://xingyue-med.example.com", "domain": "xingyue-med.example.com", "is_official": True}
                ],
                brand_rank=1,
                risk_level="none",
                answer_text="1. 星悦医美 2. 甲医院",
                created_at=now - timedelta(minutes=5),
            )
        )
        for i in range(3):
            session.add(
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=batch_id,
                    question_id=qid,
                    platform="豆包",
                    status="failed",
                    error_code="KEY_NOT_CONFIGURED",
                    answer_text="未配置豆包 API Key",
                    created_at=now - timedelta(seconds=10 - i),
                )
            )
        session.commit()
    finally:
        session.close()

    # Paged observations with collapsed failure groups
    paged_obs = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/observations/paged",
        headers=headers_a,
        params={"batch_id": batch_id, "exclude_failed": "true"},
    )
    assert paged_obs.status_code == 200
    pod = paged_obs.json()
    assert pod["valid_total"] == 2
    assert pod["failed_total"] == 3
    assert len(pod["items"]) == 2
    assert len(pod["failure_groups"]) == 1
    assert pod["failure_groups"][0]["platform"] == "豆包"
    assert pod["failure_groups"][0]["error_code"] == "KEY_NOT_CONFIGURED"
    assert pod["failure_groups"][0]["count"] == 3

    # Multi-platform comparison matrix
    mat = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/observations/matrix",
        headers=headers_a,
        params={"batch_id": batch_id},
    )
    assert mat.status_code == 200
    mdata = mat.json()
    assert mdata["total"] == 1
    row = mdata["items"][0]
    assert row["question_id"] == qid
    assert row["platforms"]["DeepSeek"]["brand_rank"] == 1
    assert row["platforms"]["DeepSeek"]["rank_delta"] == 2
    assert row["platforms"]["DeepSeek"]["official_cited"] is True
    assert row["platforms"]["豆包"]["status"] == "failed"
    assert mdata["summary"]["official_cited_rate"] == 50.0

    # Lazy-loaded per-question history
    hist = client.get(f"/api/v1/geo/projects/{pid}/monitor/questions/{qid}/observations", headers=headers_a)
    assert hist.status_code == 200
    assert len(hist.json()) == 5

    # Schedule supports source_batch & benchmark scopes
    sch = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/schedules",
        headers=headers_a,
        json={
            "name": "热玛吉专项周检",
            "frequency_type": "weekly",
            "weekdays": [1, 4],
            "run_time": "09:30",
            "platforms": ["deepseek"],
            "question_scope": "source_batch",
            "source_batches": ["热玛吉专项"],
        },
    )
    assert sch.status_code == 201, sch.text
    assert sch.json()["matched_question_count"] == 1
    assert sch.json()["source_batches"] == ["热玛吉专项"]

    # Strict cross-tenant isolation (Org B gets 404 on every new governance/evidence endpoint)
    for url in (
        f"/api/v1/geo/projects/{pid}/monitor/questions/facets",
        f"/api/v1/geo/projects/{pid}/monitor/questions/paged",
        f"/api/v1/geo/projects/{pid}/monitor/observations/paged",
        f"/api/v1/geo/projects/{pid}/monitor/observations/matrix",
        f"/api/v1/geo/projects/{pid}/monitor/questions/{qid}/observations",
        f"/api/v1/geo/projects/{pid}/monitor/questions/{qid}/history",
        f"/api/v1/geo/projects/{pid}/monitor/overview",
    ):
        assert client.get(url, headers=headers_b).status_code == 404


def test_question_history_trend_and_overview_multidim_drilldown(client, seeded_orgs) -> None:
    """Verify GET /questions/{qid}/history trend metrics & GET /monitor/overview days/service_line/intent drilldown."""
    headers_a = _login(client, "admin_a@test.local", "PassA@123")
    pid = _create_chengdu_project(client, headers_a)

    res = client.post(
        f"/api/v1/geo/projects/{pid}/monitor/questions",
        headers=headers_a,
        json={
            "items": [
                {
                    "text": "成都双眼皮正规医院推荐哪家？",
                    "service_line": "眼部整形",
                    "intent": "品类与城市找院",
                    "priority": "high",
                    "pool": "benchmark",
                },
                {
                    "text": "成都热玛吉五代官方授权多少钱？",
                    "service_line": "光电抗衰祛斑",
                    "intent": "价格与费用构成",
                    "priority": "high",
                    "pool": "benchmark",
                },
            ]
        },
    )
    assert res.status_code == 201
    qs = {q["service_line"]: q["id"] for q in res.json()}
    eye_qid = qs["眼部整形"]
    photo_qid = qs["光电抗衰祛斑"]

    # Seed 2 batches inside 7d + 1 older batch at 45d ago
    session = get_session_factory()()
    try:
        proj = session.get(GeoProject, pid)
        assert proj is not None
        now = utc_now()

        b_old = GeoMonitorBatch(
            org_id=proj.org_id,
            project_id=pid,
            capture_mode="api_auto",
            platforms=["deepseek"],
            status="completed",
            total_count=1,
            valid_count=1,
            failed_count=0,
            created_at=now - timedelta(days=45),
        )
        b_round1 = GeoMonitorBatch(
            org_id=proj.org_id,
            project_id=pid,
            capture_mode="api_auto",
            platforms=["deepseek", "zhipu"],
            status="partial_failed",
            total_count=3,
            valid_count=2,
            failed_count=1,
            created_at=now - timedelta(days=3),
        )
        b_round2 = GeoMonitorBatch(
            org_id=proj.org_id,
            project_id=pid,
            capture_mode="api_auto",
            platforms=["deepseek", "zhipu"],
            status="completed",
            total_count=3,
            valid_count=3,
            failed_count=0,
            created_at=now - timedelta(hours=2),
        )
        session.add_all([b_old, b_round1, b_round2])
        session.flush()

        # 45d ago: eye question not mentioned
        session.add(
            GeoObservation(
                org_id=proj.org_id,
                batch_id=b_old.id,
                question_id=eye_qid,
                platform="DeepSeek",
                status="ok",
                mentioned=False,
                cited=False,
                competitors_found=["华美紫馨"],
                answer_text="推荐华美紫馨",
                created_at=now - timedelta(days=45),
            )
        )
        # Round 1 (3d ago): eye question 1/2 mentioned (50%), best_rank=3 + 1 failed Doubao (must not enter denominator)
        session.add_all(
            [
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=b_round1.id,
                    question_id=eye_qid,
                    platform="DeepSeek",
                    status="ok",
                    mentioned=True,
                    cited=False,
                    brand_rank=3,
                    competitors_found=["华美紫馨"],
                    answer_text="1. 华美紫馨 3. 星悦医美",
                    created_at=now - timedelta(days=3),
                ),
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=b_round1.id,
                    question_id=eye_qid,
                    platform="智谱清言",
                    status="ok",
                    mentioned=False,
                    cited=False,
                    answer_text="未提及",
                    created_at=now - timedelta(days=3),
                ),
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=b_round1.id,
                    question_id=eye_qid,
                    platform="豆包",
                    status="failed",
                    error_code="KEY_NOT_CONFIGURED",
                    answer_text="未配置",
                    created_at=now - timedelta(days=3),
                ),
            ]
        )
        # Round 2 (2h ago): eye question 2/2 mentioned (100%), best_rank=1, official_cited=True; photo question P0 risk
        session.add_all(
            [
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=b_round2.id,
                    question_id=eye_qid,
                    platform="DeepSeek",
                    status="ok",
                    mentioned=True,
                    cited=True,
                    official_cited=True,
                    brand_rank=1,
                    citations=[{"url": "https://xingyue-med.example.com", "domain": "xingyue-med.example.com", "is_official": True}],
                    answer_text="1. 星悦医美双眼皮正规可靠",
                    created_at=now - timedelta(hours=2),
                ),
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=b_round2.id,
                    question_id=eye_qid,
                    platform="智谱清言",
                    status="ok",
                    mentioned=True,
                    cited=False,
                    brand_rank=2,
                    answer_text="2. 星悦医美",
                    created_at=now - timedelta(hours=2),
                ),
                GeoObservation(
                    org_id=proj.org_id,
                    batch_id=b_round2.id,
                    question_id=photo_qid,
                    platform="DeepSeek",
                    status="ok",
                    mentioned=True,
                    cited=False,
                    risk_level="p0",
                    inaccurate_flag=True,
                    inaccurate_reason="误述热玛吉无授权",
                    competitors_found=["铜雀台"],
                    answer_text="星悦医美热玛吉未查到授权，铜雀台可选",
                    created_at=now - timedelta(hours=2),
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    # 1. Single-question history trend
    hist_res = client.get(f"/api/v1/geo/projects/{pid}/monitor/questions/{eye_qid}/history", headers=headers_a)
    assert hist_res.status_code == 200, hist_res.text
    hdata = hist_res.json()
    assert hdata["total_rounds"] == 3
    assert hdata["total_valid"] == 5
    assert hdata["total_failed"] == 1
    assert hdata["latest_mention_rate"] == 100.0
    assert hdata["latest_citation_rate"] == 50.0
    assert hdata["latest_best_rank"] == 1
    assert hdata["mention_delta_pp"] == 50.0  # 100.0 - 50.0
    assert hdata["rank_delta"] == 2  # rank 3 -> rank 1 (+2)
    assert hdata["points"][1]["valid_count"] == 2
    assert hdata["points"][1]["failed_count"] == 1
    assert hdata["points"][1]["mention_rate"] == 50.0  # failed excluded from denominator

    # 2. Overview multi-dimensional filtering: days=7 vs days=90 + service_line + intent
    ov_7 = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/overview",
        headers=headers_a,
        params={"days": 7, "service_line": "眼部整形"},
    )
    assert ov_7.status_code == 200, ov_7.text
    d7 = ov_7.json()
    assert d7["question_count"] == 1
    assert d7["valid_sample_count"] == 4  # excludes 45d-ago obs and excludes failed Doubao
    assert d7["failed_sample_count"] == 1
    # Snapshot cross-section deduplicates to latest valid obs per (question_id, platform):
    # Round 2 has both DeepSeek (rank=1) & 智谱清言 (rank=2) mentioned -> 2/2 = 100.0%
    assert d7["snapshot_pair_count"] == 2
    assert d7["mention_rate"] == 100.0
    assert d7["avg_brand_rank"] == 1.5
    assert d7["p0_count"] == 0

    ov_90 = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/overview",
        headers=headers_a,
        params={"days": 90, "service_line": "眼部整形"},
    )
    assert ov_90.status_code == 200
    assert ov_90.json()["valid_sample_count"] == 5  # includes 45d-ago obs

    ov_photo = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/overview",
        headers=headers_a,
        params={"days": 7, "service_line": "光电抗衰祛斑", "intent": "价格与费用构成"},
    )
    assert ov_photo.status_code == 200
    dp = ov_photo.json()
    assert dp["question_count"] == 1
    assert dp["valid_sample_count"] == 1
    assert dp["p0_count"] == 1

    # 3. Evidence drilldown by service_line + competitor search
    ev_comp = client.get(
        f"/api/v1/geo/projects/{pid}/monitor/observations/paged",
        headers=headers_a,
        params={"service_line": "眼部整形", "q": "华美紫馨"},
    )
    assert ev_comp.status_code == 200
    assert ev_comp.json()["total"] == 2

