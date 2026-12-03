"""Tests for Module 4 (Dual-Track Monitor & Probes) and Module 5 (Reports & Citation Map)."""
from __future__ import annotations

from backend.app.infra.probes.base import ProbeResult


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


def test_questions_manual_import_online_batch_retry_and_reports(client, seeded_orgs, monkeypatch):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    project_id = _create_project(client, token_a)

    # Empty project report must return None rates (never fake 0%)
    empty_rep = client.get(f"/api/v1/geo/projects/{project_id}/reports/summary", headers=_headers(token_a))
    assert empty_rep.status_code == 200
    assert empty_rep.json()["mention_rate"] is None
    assert empty_rep.json()["citation_rate"] is None

    # Create 2 questions (with duplicate filtered out)
    q_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions",
        headers=_headers(token_a),
        json={
            "items": [
                {"text": "上海做热玛吉正规医院有哪些？", "intent": "品类与城市找院", "priority": "high"},
                {"text": "星悦医美在上海正规吗？", "intent": "资质核验", "priority": "high"},
                {"text": "上海做热玛吉正规医院有哪些？", "intent": "品类与城市找院", "priority": "high"},
            ]
        },
    )
    assert q_res.status_code == 201, q_res.text
    questions = q_res.json()
    assert len(questions) == 2
    q1_id, q2_id = questions[0]["id"], questions[1]["id"]

    # Manual C-end app import with P0 misstatement cue & zhihu citation
    manual_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/observations/manual",
        headers=_headers(token_a),
        json={
            "question_id": q2_id,
            "platform": "DeepSeek",
            "answer_text": "部分讨论提到星悦医美属于生活美容会所，暂无法确认医疗资质。参考 https://www.zhihu.com/question/12345",
            "citation_urls": [],
        },
    )
    assert manual_res.status_code == 201, manual_res.text
    m_obs = manual_res.json()
    assert m_obs["capture_mode"] == "manual_app"
    assert m_obs["mentioned"] is True
    assert m_obs["cited"] is True
    assert m_obs["risk_level"] == "p0"
    assert m_obs["inaccurate_flag"] is True
    assert m_obs["citations"][0]["channel_label"] == "知乎问答"

    # Mock online batch: 1 succeeds with official citation + competitor, 1 fails timeout
    calls = {"count": 0}

    def fake_probe(*, platform_id: str, question_text: str, city: str = "") -> ProbeResult:
        calls["count"] += 1
        if calls["count"] == 1:
            return ProbeResult(
                platform="智谱清言",
                capture_mode="api_auto",
                status="ok",
                model_version="glm-4-flash-250414",
                web_search_enabled=True,
                answer_text="上海正规机构可查星悦医美与竞品甲，官方验真见 https://xingyue.example.com/verify",
            )
        if calls["count"] == 2:
            return ProbeResult(
                platform="智谱清言",
                capture_mode="api_auto",
                status="failed",
                error_code="UPSTREAM_TIMEOUT",
                answer_text="超时",
            )
        # Retry call succeeds
        return ProbeResult(
            platform="智谱清言",
            capture_mode="api_auto",
            status="ok",
            model_version="glm-4-flash-250414",
            web_search_enabled=True,
            answer_text="上海可对比竞品乙等机构方案，建议先面诊。",
        )

    monkeypatch.setattr("backend.app.modules.geo_monitor.service.run_platform_probe", fake_probe)

    batch_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/batches/online",
        headers=_headers(token_a),
        json={"platforms": ["zhipu"], "question_ids": [q1_id, q2_id]},
    )
    assert batch_res.status_code == 201, batch_res.text
    batch_data = batch_res.json()
    assert batch_data["batch"]["status"] == "partial_failed"
    assert batch_data["batch"]["valid_count"] == 1
    assert batch_data["batch"]["failed_count"] == 1

    # Check report: 2 valid observations (1 manual + 1 api_auto) and 1 failed excluded from denominator
    rep = client.get(f"/api/v1/geo/projects/{project_id}/reports/summary", headers=_headers(token_a))
    assert rep.status_code == 200
    rdata = rep.json()
    assert rdata["valid_observations"] == 2
    assert rdata["failed_observations"] == 1
    assert rdata["mention_rate"] == 100.0
    assert rdata["p0_misstatement_count"] == 1
    assert len(rdata["citation_map"]) == 2
    assert any(item["is_official"] for item in rdata["citation_map"])

    # Retry failed observation (append-only: original failed row remains, new ok row added)
    failed_obs = [o for o in batch_data["observations"] if o["status"] == "failed"][0]
    retry_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/observations/{failed_obs['id']}/retry",
        headers=_headers(token_a),
    )
    assert retry_res.status_code == 200, retry_res.text
    assert retry_res.json()["status"] == "ok"
    assert retry_res.json()["id"] != failed_obs["id"]

    # Markdown report export
    md_res = client.get(f"/api/v1/geo/projects/{project_id}/reports/export/markdown", headers=_headers(token_a))
    assert md_res.status_code == 200
    assert "AI 引用信源地图" in md_res.json()["content_md"]

    # Cross-tenant isolation check
    assert client.get(f"/api/v1/geo/projects/{project_id}/monitor/questions", headers=_headers(token_b)).status_code == 404
    assert client.get(f"/api/v1/geo/projects/{project_id}/reports/summary", headers=_headers(token_b)).status_code == 404



def test_import_questions_gbk_csv_xlsx_and_tab_text(client, seeded_orgs):
    import io
    import zipfile

    token_a = _login(client, "admin_a@test.local", "PassA@123")
    project_id = _create_project(client, token_a)

    # 1. GBK-encoded two-column CSV (exactly like Chinese Windows Excel export)
    csv_body = (
        "双眼皮手术,打玻尿酸一针大概多少钱\r\n"
        "埋线双眼皮 广东,400元一针的除皱针\r\n"
        "割双眼皮是埋线好还是直接割好?,双眼皮手术\r\n"
        "武汉皮秒激光正规的祛斑医院,激光祛斑一般价格表\r\n"
    ).encode("gbk")

    # Dry-run preview first
    preview = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions/import-file",
        headers=_headers(token_a),
        files={"file": ("医美问题库.csv", csv_body, "text/csv")},
        data={"dry_run": "true", "rewrite_to_geo": "true"},
    )
    assert preview.status_code == 200, preview.text
    pdata = preview.json()
    assert pdata["dry_run"] is True
    assert pdata["raw_cell_count"] == 8
    assert pdata["skipped_duplicate_in_file"] == 1  # duplicate "双眼皮手术"
    assert pdata["ready_count"] == 7
    assert pdata["created_count"] == 0
    assert "眼部整形" in pdata["service_breakdown"]
    assert "注射微整" in pdata["service_breakdown"]
    assert any(item["city"] == "武汉" for item in pdata["preview_items"])
    assert any(item["intent"] == "避坑与低价风险" for item in pdata["preview_items"])

    # Actual commit import
    commit_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions/import-file",
        headers=_headers(token_a),
        files={"file": ("医美问题库.csv", csv_body, "text/csv")},
        data={"dry_run": "false", "rewrite_to_geo": "false"},
    )
    assert commit_res.status_code == 200, commit_res.text
    assert commit_res.json()["created_count"] == 7

    # 2. Native .xlsx upload with sharedStrings + service_line filter
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<si><t>南京哪家割双眼皮医院比较好</t></si>"
            "<si><t>超声炮面部一次花多少钱</t></si>"
            "</sst>",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row r="1">'
            '<c r="A1" t="s"><v>0</v></c>'
            '<c r="B1" t="s"><v>1</v></c>'
            "</row></sheetData></worksheet>",
        )
    xlsx_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions/import-file",
        headers=_headers(token_a),
        files={"file": ("桌面题库.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"dry_run": "false", "service_lines": "光电抗衰祛斑"},
    )
    assert xlsx_res.status_code == 200, xlsx_res.text
    assert xlsx_res.json()["created_count"] == 1
    assert xlsx_res.json()["preview_items"][0]["text"] == "超声炮面部一次花多少钱"

    # 3. Pasted Tab-separated Excel text via raw_text
    tab_res = client.post(
        f"/api/v1/geo/projects/{project_id}/monitor/questions/import-file",
        headers=_headers(token_a),
        data={"raw_text": "玻尿酸多少钱一支\t自体脂肪丰胸一般费用", "dry_run": "false"},
    )
    assert tab_res.status_code == 200, tab_res.text
    assert tab_res.json()["created_count"] == 2
