"""Authoritative medical-aesthetics knowledge module tests (B-line).

Verifies:
- CRUD & immutable append-only version chain (v1 preserved when v2 created)
- Personal privacy hard-blocking (CN mobile / ID card)
- RBAC separation (operator can draft, only org_admin / compliance_reviewer can approve/revoke)
- Expiry enforcement (expired credentials cannot be approved; <=30d flagged expiring_soon)
- Strict multi-tenant isolation across organizations
- Machine-readable JSON-LD & /llms.txt export excludes unapproved/revoked drafts
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import zipfile
import zlib

from sqlalchemy import func, select

from backend.app.core.database import get_session_factory
from backend.app.core.models import (
    AuditLog,
    GeoMonitorBatch,
    GeoObservation,
    GeoQuestion,
    KnowledgeSourceVersion,
)
from backend.app.modules.geo_monitor.fact_check import load_approved_project_facts
from backend.app.modules.knowledge import expiry_alerts


def _login(client, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_project(client, token: str, name: str = "上海静安院 · 光电") -> str:
    res = client.post(
        "/api/v1/geo/projects",
        headers=_headers(token),
        json={
            "name": name,
            "city": "上海",
            "clinic_name": "集团A上海静安院",
            "brand_name": "品牌A",
            "doctor_names": ["林医师"],
            "official_domains": ["brand-a.example.com"],
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_knowledge_lifecycle_immutable_versions_and_export(client, seeded_orgs):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    project_id = _create_project(client, token_a)

    # Create v1 draft
    soon = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    create_res = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(token_a),
        json={
            "title": "上海静安院医疗机构执业许可证",
            "category": "机构执业资质",
            "approval_number": "PDY-2026-001",
            "expires_at": soon,
            "content_text": "卫健委核准诊疗科目包含美容皮肤科、美容外科与麻醉科。",
        },
    )
    assert create_res.status_code == 201, create_res.text
    src = create_res.json()
    source_id = src["id"]
    assert src["current_version"] == 1
    assert src["status"] == "draft"
    assert src["expiry_state"] == "expiring_soon"

    # Unapproved draft must NOT appear in machine-readable export
    exp_before = client.get(
        f"/api/v1/kb/projects/{project_id}/exports/machine-readable",
        headers=_headers(token_a),
    )
    assert exp_before.status_code == 200
    assert exp_before.json()["approved_source_count"] == 0
    assert "PDY-2026-001" not in exp_before.json()["llms_txt"]

    # Approve v1
    approve_res = client.post(
        f"/api/v1/kb/projects/{project_id}/sources/{source_id}/approve",
        headers=_headers(token_a),
    )
    assert approve_res.status_code == 200, approve_res.text
    assert approve_res.json()["status"] == "approved"
    assert approve_res.json()["latest_approved_version"] == 1
    assert approve_res.json()["approved_by_name"] == "A管理员"

    # Approved v1 appears in Schema JSON-LD & /llms.txt
    exp_after = client.get(
        f"/api/v1/kb/projects/{project_id}/exports/machine-readable",
        headers=_headers(token_a),
    )
    assert exp_after.status_code == 200
    assert exp_after.json()["approved_source_count"] == 1
    assert "PDY-2026-001" in exp_after.json()["schema_json_ld"]
    assert "PDY-2026-001" in exp_after.json()["llms_txt"]

    # Create immutable v2 draft -> v1 snapshot remains intact and approved
    v2_res = client.post(
        f"/api/v1/kb/projects/{project_id}/sources/{source_id}/versions",
        headers=_headers(token_a),
        json={
            "content_text": "更新版：核准科目新增美容牙科，具体执业信息以卫健委官网公示为准。",
            "approval_number": "PDY-2026-002",
        },
    )
    assert v2_res.status_code == 201, v2_res.text
    assert v2_res.json()["current_version"] == 2
    assert v2_res.json()["status"] == "draft"
    assert v2_res.json()["latest_approved_version"] == 1

    versions = client.get(
        f"/api/v1/kb/projects/{project_id}/sources/{source_id}/versions",
        headers=_headers(token_a),
    )
    assert versions.status_code == 200
    vlist = versions.json()
    assert [v["version"] for v in vlist] == [2, 1]
    assert vlist[1]["status"] == "approved"
    assert "美容皮肤科" in vlist[1]["content_text"]

    # Revoke & soft archive
    assert client.post(
        f"/api/v1/kb/projects/{project_id}/sources/{source_id}/revoke",
        headers=_headers(token_a),
    ).json()["status"] == "revoked"

    assert client.delete(
        f"/api/v1/kb/projects/{project_id}/sources/{source_id}",
        headers=_headers(token_a),
    ).status_code == 200

    listing = client.get(f"/api/v1/kb/projects/{project_id}/sources", headers=_headers(token_a))
    assert listing.json()["items"] == []

    # Verify audit trail captured lifecycle events
    session = get_session_factory()()
    try:
        actions = {
            row[0]
            for row in session.execute(
                select(AuditLog.action).where(AuditLog.org_id == seeded_orgs["org_a"])
            ).all()
        }
        assert {"kb_source.created", "kb_source.approved", "kb_source.version_created", "kb_source.revoked", "kb_source.archived"} <= actions
    finally:
        session.close()


def test_knowledge_privacy_block_category_validation_and_expiry_gate(client, seeded_orgs):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    project_id = _create_project(client, token_a)

    # Privacy mobile number blocked
    mobile_res = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(token_a),
        json={
            "title": "面诊记录",
            "category": "项目适用边界与禁忌症",
            "content_text": "求美者李女士联系电话13812345678术后反馈良好。",
        },
    )
    assert mobile_res.status_code == 422
    assert "隐私脱敏硬拦截" in mobile_res.json()["detail"]

    # Invalid category blocked
    bad_cat = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(token_a),
        json={
            "title": "未知分类资料",
            "category": "随便乱填分类",
            "content_text": "这是一段合法长度的客观测试文本内容。",
        },
    )
    assert bad_cat.status_code == 422

    # Expired credential cannot be approved
    past = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    exp_create = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(token_a),
        json={
            "title": "已过期广审凭证",
            "category": "广审号与有效期凭证",
            "approval_number": "OLD-2024",
            "expires_at": past,
            "content_text": "该广审凭证已经超过核准有效期，不得继续用于签发。",
        },
    )
    assert exp_create.status_code == 201
    source_id = exp_create.json()["id"]
    approve_expired = client.post(
        f"/api/v1/kb/projects/{project_id}/sources/{source_id}/approve",
        headers=_headers(token_a),
    )
    assert approve_expired.status_code == 400


def test_knowledge_rbac_and_tenant_isolation(client, seeded_orgs):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    project_id = _create_project(client, token_a)

    # Create operator under Org A
    op_create = client.post(
        "/api/v1/auth/members",
        headers=_headers(token_a),
        json={
            "email": "op_kb@test.local",
            "full_name": "运营小张",
            "password": "OpKb@1234",
            "role": "operator",
            "allowed_project_ids": [project_id],
        },
    )
    assert op_create.status_code == 201
    op_token = _login(client, "op_kb@test.local", "OpKb@1234")

    # Operator can create draft, but CANNOT approve or revoke (403)
    created = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(op_token),
        json={
            "title": "热玛吉四维验真步骤",
            "category": "正品仪器与药械授权",
            "content_text": "到院支持现场扫码核验机身码、治疗头封条与授权医师备案。",
        },
    )
    assert created.status_code == 201
    source_id = created.json()["id"]

    assert (
        client.post(
            f"/api/v1/kb/projects/{project_id}/sources/{source_id}/approve",
            headers=_headers(op_token),
        ).status_code
        == 403
    )

    # Org B is strictly isolated (404 on every KB endpoint)
    assert client.get(f"/api/v1/kb/projects/{project_id}/sources", headers=_headers(token_b)).status_code == 404
    assert (
        client.post(
            f"/api/v1/kb/projects/{project_id}/sources/{source_id}/approve",
            headers=_headers(token_b),
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/kb/projects/{project_id}/sources/{source_id}/versions",
            headers=_headers(token_b),
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/kb/projects/{project_id}/exports/machine-readable",
            headers=_headers(token_b),
        ).status_code
        == 404
    )

    # Confirm count integrity
    session = get_session_factory()()
    try:
        audit_b = session.scalar(select(func.count(AuditLog.id)).where(AuditLog.org_id == seeded_orgs["org_b"]))
        assert audit_b == 1  # only login
    finally:
        session.close()


def _build_test_xlsx_bytes() -> bytes:
    shared_strings = [
        "标题",
        "分类",
        "凭证号",
        "有效期",
        "正文",
        "超声炮官方正品授权证书",
        "正品仪器与药械授权",
        "半岛医疗-CD-2026",
        "本院已获半岛医疗超声炮官方正品机构授权，支持治疗头扫码验真。",
        "含患者病历的误传表格行",
        "项目适用边界与禁忌症",
        "患者姓名：王敏，病历号：BL20260088，术后三天恢复情况记录。",
    ]
    si_xml = "".join(f"<si><t>{s}</t></si>" for s in shared_strings)
    # Excel serial 47848 -> 2030-12-31
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c><c r="D1" t="s"><v>3</v></c><c r="E1" t="s"><v>4</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>5</v></c><c r="B2" t="s"><v>6</v></c><c r="C2" t="s"><v>7</v></c><c r="D2"><v>47848</v></c><c r="E2" t="s"><v>8</v></c></row>'
        '<row r="3"><c r="A3" t="s"><v>9</v></c><c r="B3" t="s"><v>10</v></c><c r="C3"><v></v></c><c r="D3"><v></v></c><c r="E3" t="s"><v>11</v></c></row>'
        "</sheetData></worksheet>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "xl/sharedStrings.xml",
            f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{si_xml}</sst>',
        )
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def _build_test_docx_bytes() -> bytes:
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>林医师主诊执业资质档案</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>主诊医师林医师具备美容外科主诊医师资格，执业证号：110510100012345，擅长眼部精细整形与修复，有效期至2029-12-31。</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>隐私测试段落</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>联系手机号13912345678请勿公开发布。</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def _build_test_pdf_bytes() -> bytes:
    # Minimal valid PDF with a FlateDecode compressed text stream containing UTF-16BE Chinese text
    title_hex = ("热玛吉四代正品验真指南\n").encode("utf-16-be").hex().upper()
    body_hex = (
        "本院热玛吉设备支持官网扫码核验机身编码与治疗头封条，广审号：川医广【2026】第08-01-01号，有效期至2028-06-30。"
    ).encode("utf-16-be").hex().upper()
    stream_body = f"BT /F1 12 Tf <FEFF{title_hex}> Tj <FEFF{body_hex}> Tj ET".encode("ascii")
    compressed = zlib.compress(stream_body)
    return b"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode >>\nstream\n" + compressed + b"\nendstream\nendobj\n%%EOF\n"


def test_expiry_status_export_exclusion_and_alert_dedup(client, seeded_orgs, monkeypatch):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    project_id = _create_project(client, token_a, name="成都高新院 · 到期治理")

    # 1. Valid credential (90 days)
    valid_exp = (datetime.now(timezone.utc) + timedelta(days=90)).isoformat()
    s_valid = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(token_a),
        json={
            "title": "有效执业许可证",
            "category": "机构执业资质",
            "approval_number": "PDY-VALID-90",
            "expires_at": valid_exp,
            "content_text": "卫健委核准正规医疗美容执业许可证，处于正常有效期内。",
        },
    ).json()
    assert client.post(
        f"/api/v1/kb/projects/{project_id}/sources/{s_valid['id']}/approve",
        headers=_headers(token_a),
    ).status_code == 200

    # 2. Expiring soon credential (12 days)
    soon_exp = (datetime.now(timezone.utc) + timedelta(days=12)).isoformat()
    s_soon = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(token_a),
        json={
            "title": "临期广审批件",
            "category": "广审号与有效期凭证",
            "approval_number": "川医广【2026】临期号",
            "expires_at": soon_exp,
            "content_text": "医疗广告审查证明将在12天后到期，需提前准备续期。",
        },
    ).json()
    assert client.post(
        f"/api/v1/kb/projects/{project_id}/sources/{s_soon['id']}/approve",
        headers=_headers(token_a),
    ).status_code == 200

    # 3. Approved credential that later crosses expiry date
    future_exp = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    s_exp = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(token_a),
        json={
            "title": "已过期热玛吉授权",
            "category": "正品仪器与药械授权",
            "approval_number": "TMJ-OLD-2024",
            "expires_at": future_exp,
            "content_text": "该仪器授权证书此前已签发，但现已超过有效期。",
        },
    ).json()
    assert client.post(
        f"/api/v1/kb/projects/{project_id}/sources/{s_exp['id']}/approve",
        headers=_headers(token_a),
    ).status_code == 200

    # Simulate wall-clock passage so s_exp's approved v1 is now expired (version record preserved)
    session = get_session_factory()()
    try:
        ver = session.scalar(
            select(KnowledgeSourceVersion).where(KnowledgeSourceVersion.source_id == s_exp["id"])
        )
        assert ver is not None
        ver.expires_at = datetime.now(timezone.utc) - timedelta(days=3)
        session.commit()
    finally:
        session.close()

    # Verify expiry_status & counts & filtering
    listing = client.get(f"/api/v1/kb/projects/{project_id}/sources", headers=_headers(token_a)).json()
    assert listing["counts"]["approved"] == 2
    assert listing["counts"]["expiring_soon"] == 1
    assert listing["counts"]["expired"] == 1
    by_id = {it["id"]: it for it in listing["items"]}
    assert by_id[s_valid["id"]]["expiry_status"] == "valid"
    assert by_id[s_valid["id"]]["days_until_expiry"] >= 88
    assert by_id[s_soon["id"]]["expiry_status"] == "expiring_soon"
    assert 10 <= by_id[s_soon["id"]]["days_until_expiry"] <= 13
    assert by_id[s_exp["id"]]["expiry_status"] == "expired"
    assert by_id[s_exp["id"]]["status"] == "expired"
    assert by_id[s_exp["id"]]["days_until_expiry"] < 0

    only_expired = client.get(
        f"/api/v1/kb/projects/{project_id}/sources?expiry_status=expired",
        headers=_headers(token_a),
    ).json()
    assert [it["id"] for it in only_expired["items"]] == [s_exp["id"]]

    # Verify official export excludes expired credential and reports excluded_expired_count
    exp_res = client.get(
        f"/api/v1/kb/projects/{project_id}/exports/machine-readable",
        headers=_headers(token_a),
    ).json()
    assert exp_res["approved_source_count"] == 2
    assert exp_res["excluded_expired_count"] == 1
    assert "PDY-VALID-90" in exp_res["schema_json_ld"]
    assert "TMJ-OLD-2024" not in exp_res["schema_json_ld"]
    assert "TMJ-OLD-2024" not in exp_res["llms_txt"]

    # Verify immutable version history is still preserved
    vers = client.get(
        f"/api/v1/kb/projects/{project_id}/sources/{s_exp['id']}/versions",
        headers=_headers(token_a),
    ).json()
    assert len(vers) == 1
    assert vers[0]["expiry_status"] == "expired"
    assert "TMJ-OLD-2024" == vers[0]["approval_number"]

    # Verify downstream monitoring fact loader also excludes the expired credential
    session = get_session_factory()()
    try:
        active_facts = load_approved_project_facts(
            session, org_id=seeded_orgs["org_a"], project_id=project_id
        )
        active_ids = {f["source_id"] for f in active_facts}
        assert s_valid["id"] in active_ids
        assert s_soon["id"] in active_ids
        assert s_exp["id"] not in active_ids
    finally:
        session.close()

    # Verify expiry alert check + webhook dispatch + 24h dedup
    webhook_calls: list[dict] = []

    def _fake_webhook(**kwargs):
        webhook_calls.append(kwargs)
        return True, "HTTP_200"

    monkeypatch.setattr(expiry_alerts, "send_expiry_alert_webhook", _fake_webhook)
    first_check = client.post(
        f"/api/v1/kb/projects/{project_id}/expiry-check",
        headers=_headers(token_a),
    )
    assert first_check.status_code == 200, first_check.text
    fc_data = first_check.json()
    assert fc_data["expiring_soon_count"] == 1
    assert fc_data["expired_count"] == 1
    assert fc_data["alerted_count"] == 2
    assert fc_data["webhook_sent"] is True
    assert len(webhook_calls) == 1

    # Immediate repeat is deduplicated within 24h
    second_check = client.post(
        f"/api/v1/kb/projects/{project_id}/expiry-check",
        headers=_headers(token_a),
    ).json()
    assert second_check["alerted_count"] == 0
    assert len(webhook_calls) == 1

    # force=true bypasses 24h dedup
    forced_check = client.post(
        f"/api/v1/kb/projects/{project_id}/expiry-check?force=true",
        headers=_headers(token_a),
    ).json()
    assert forced_check["alerted_count"] == 2
    assert len(webhook_calls) == 2


def test_batch_import_csv_xlsx_docx_pdf_and_privacy_hard_block(client, seeded_orgs):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    project_id = _create_project(client, token_a, name="成都高新院 · 批量导入")

    # 1. CSV dry_run with 1 clean row, 1 mobile-blocked row, 1 ID-card-blocked row
    csv_content = (
        "标题,分类,凭证号,有效期,正文\n"
        "成都高新院执业许可证,机构执业资质,PDY-CSV-01,2029-12-31,卫健委核准开设美容外科与美容皮肤科，支持官网公开核验。\n"
        "含手机号的错行,项目适用边界与禁忌症,,,预约请联系顾问电话13812345678进行一对一咨询。\n"
        "含身份证号的错行,项目适用边界与禁忌症,,,求美者身份证号510104199001011234的术前评估记录。\n"
    ).encode("utf-8-sig")

    dry_csv = client.post(
        f"/api/v1/kb/projects/{project_id}/sources/import-file",
        headers=_headers(token_a),
        data={"dry_run": "true"},
        files={"file": ("clinic_facts.csv", csv_content, "text/csv")},
    )
    assert dry_csv.status_code == 200, dry_csv.text
    dry_data = dry_csv.json()
    assert dry_data["dry_run"] is True
    assert dry_data["raw_chunk_count"] == 3
    assert dry_data["ready_count"] == 1
    assert dry_data["privacy_blocked_count"] == 2
    assert dry_data["created_count"] == 0
    assert dry_data["items"][0]["privacy_blocked"] is False
    assert dry_data["items"][1]["privacy_blocked"] is True
    assert dry_data["items"][2]["privacy_blocked"] is True

    # Confirm 0 DB writes on dry_run
    assert client.get(f"/api/v1/kb/projects/{project_id}/sources", headers=_headers(token_a)).json()["items"] == []

    # Commit CSV while adversarially passing ALL indices (0,1,2) -> blocked rows MUST STILL BE REJECTED
    commit_csv = client.post(
        f"/api/v1/kb/projects/{project_id}/sources/import-file",
        headers=_headers(token_a),
        data={"dry_run": "false", "selected_indices": "0,1,2"},
        files={"file": ("clinic_facts.csv", csv_content, "text/csv")},
    )
    assert commit_csv.status_code == 200, commit_csv.text
    cc_data = commit_csv.json()
    assert cc_data["created_count"] == 1
    assert cc_data["created_items"][0]["status"] == "draft"
    assert cc_data["created_items"][0]["approval_number"] == "PDY-CSV-01"

    # 2. XLSX import (Excel serial date + patient medical record hard-block)
    xlsx_res = client.post(
        f"/api/v1/kb/projects/{project_id}/sources/import-file",
        headers=_headers(token_a),
        data={"dry_run": "false"},
        files={
            "file": (
                "devices.xlsx",
                _build_test_xlsx_bytes(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert xlsx_res.status_code == 200, xlsx_res.text
    xd = xlsx_res.json()
    assert xd["raw_chunk_count"] == 2
    assert xd["privacy_blocked_count"] == 1
    assert xd["created_count"] == 1
    assert xd["created_items"][0]["title"] == "超声炮官方正品授权证书"
    assert xd["created_items"][0]["expires_at"].startswith("2030-12-31")
    assert xd["created_items"][0]["status"] == "draft"

    # 3. DOCX import (Heading + paragraph + privacy mobile paragraph blocked)
    docx_res = client.post(
        f"/api/v1/kb/projects/{project_id}/sources/import-file",
        headers=_headers(token_a),
        data={"dry_run": "false"},
        files={
            "file": (
                "doctors.docx",
                _build_test_docx_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert docx_res.status_code == 200, docx_res.text
    dd = docx_res.json()
    assert dd["raw_chunk_count"] == 2
    assert dd["privacy_blocked_count"] == 1
    assert dd["created_count"] == 1
    assert dd["created_items"][0]["category"] == "主诊医生执业档案"
    assert dd["created_items"][0]["approval_number"] == "110510100012345"

    # 4. PDF import (FlateDecode compressed UTF-16BE stream)
    pdf_res = client.post(
        f"/api/v1/kb/projects/{project_id}/sources/import-file",
        headers=_headers(token_a),
        data={"dry_run": "false"},
        files={"file": ("thermage.pdf", _build_test_pdf_bytes(), "application/pdf")},
    )
    assert pdf_res.status_code == 200, pdf_res.text
    pd_data = pdf_res.json()
    assert pd_data["created_count"] == 1
    assert "川医广" in pd_data["created_items"][0]["approval_number"]
    assert pd_data["created_items"][0]["expires_at"].startswith("2028-06-30")
    assert pd_data["created_items"][0]["status"] == "draft"

    # Total 4 clean drafts inserted, all in draft (待审) state
    all_sources = client.get(f"/api/v1/kb/projects/{project_id}/sources", headers=_headers(token_a)).json()
    assert all_sources["counts"]["total"] == 4
    assert all_sources["counts"]["draft"] == 4
    assert all_sources["counts"]["approved"] == 0


def test_fact_misstatement_reverse_lookup_and_tenant_isolation(client, seeded_orgs):
    token_a = _login(client, "admin_a@test.local", "PassA@123")
    token_b = _login(client, "admin_b@test.local", "PassB@123")
    project_id = _create_project(client, token_a, name="成都高新院 · 误述反查")

    # Create two approved authoritative facts
    f_conflict = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(token_a),
        json={
            "title": "热玛吉五代官方机构授权",
            "category": "正品仪器与药械授权",
            "approval_number": "TMJ-AUTH-2026",
            "content_text": "本院已获索塔热玛吉官方机构认证与四维验真授权。",
        },
    ).json()
    f_aligned = client.post(
        f"/api/v1/kb/projects/{project_id}/sources",
        headers=_headers(token_a),
        json={
            "title": "医疗机构执业许可证公示",
            "category": "机构执业资质",
            "approval_number": "PDY-2026-888",
            "content_text": "本院具备卫健委核准的正规医疗美容执业许可证。",
        },
    ).json()
    assert client.post(
        f"/api/v1/kb/projects/{project_id}/sources/{f_conflict['id']}/approve",
        headers=_headers(token_a),
    ).status_code == 200
    assert client.post(
        f"/api/v1/kb/projects/{project_id}/sources/{f_aligned['id']}/approve",
        headers=_headers(token_a),
    ).status_code == 200

    # Seed question + batch + 2 observations (1 P0 conflict against f_conflict only; 1 clean observation)
    session = get_session_factory()()
    try:
        q = GeoQuestion(
            org_id=seeded_orgs["org_a"],
            project_id=project_id,
            text="成都品牌A的热玛吉是官方正品授权吗？",
            service_line="光电抗衰",
            intent="资质核验",
            priority="high",
            pool="benchmark",
            is_canonical=True,
            is_active=True,
        )
        session.add(q)
        session.flush()
        batch = GeoMonitorBatch(
            org_id=seeded_orgs["org_a"],
            project_id=project_id,
            status="completed",
            total_count=2,
            valid_count=2,
            failed_count=0,
        )
        session.add(batch)
        session.flush()
        obs_bad = GeoObservation(
            org_id=seeded_orgs["org_a"],
            batch_id=batch.id,
            question_id=q.id,
            platform="deepseek",
            capture_mode="api",
            status="ok",
            answer_text="据网上信息称，品牌A暂无热玛吉官方授权，但具备正规医疗执业资质。",
            mentioned=True,
            cited=False,
            risk_level="p0",
            inaccurate_flag=True,
            inaccurate_reason="与已审核事实「热玛吉五代官方机构授权」冲突：回答否认官方授权。",
            matched_fact_ids=[f_conflict["id"], f_aligned["id"]],
            raw_payload={
                "fact_check": {
                    "conflict_fact_ids": [f_conflict["id"]],
                    "aligned_fact_ids": [f_aligned["id"]],
                    "model_reviewed": True,
                }
            },
        )
        obs_clean = GeoObservation(
            org_id=seeded_orgs["org_a"],
            batch_id=batch.id,
            question_id=q.id,
            platform="kimi",
            capture_mode="api",
            status="ok",
            answer_text="品牌A已获得热玛吉官方授权并支持现场扫码验真。",
            mentioned=True,
            cited=True,
            risk_level="none",
            inaccurate_flag=False,
            matched_fact_ids=[f_conflict["id"]],
            raw_payload={"fact_check": {"conflict_fact_ids": [], "aligned_fact_ids": [f_conflict["id"]]}},
        )
        session.add_all([obs_bad, obs_clean])
        session.commit()
        q_id = q.id
        batch_id = batch.id
    finally:
        session.close()

    # List sources reflects accurate per-fact misstatement_count (1 for f_conflict, 0 for f_aligned)
    listing = client.get(f"/api/v1/kb/projects/{project_id}/sources", headers=_headers(token_a)).json()
    assert listing["counts"]["with_misstatements"] == 1
    by_id = {it["id"]: it for it in listing["items"]}
    assert by_id[f_conflict["id"]]["misstatement_count"] == 1
    assert by_id[f_aligned["id"]]["misstatement_count"] == 0

    # Reverse lookup on f_conflict returns exact P0 observation + question context
    mis = client.get(
        f"/api/v1/kb/projects/{project_id}/sources/{f_conflict['id']}/misstatements",
        headers=_headers(token_a),
    )
    assert mis.status_code == 200, mis.text
    mdata = mis.json()
    assert mdata["total_count"] == 1
    assert mdata["p0_count"] == 1
    assert mdata["items"][0]["question_id"] == q_id
    assert mdata["items"][0]["batch_id"] == batch_id
    assert mdata["items"][0]["platform"] == "deepseek"
    assert mdata["items"][0]["model_reviewed"] is True
    assert "否认官方授权" in mdata["items"][0]["inaccurate_reason"]

    # Reverse lookup on f_aligned returns 0 (aligned facts are not falsely accused)
    aligned_mis = client.get(
        f"/api/v1/kb/projects/{project_id}/sources/{f_aligned['id']}/misstatements",
        headers=_headers(token_a),
    ).json()
    assert aligned_mis["total_count"] == 0

    # Tenant isolation on all new Sprint 4 endpoints (Org B gets 404)
    assert (
        client.get(
            f"/api/v1/kb/projects/{project_id}/sources/{f_conflict['id']}/misstatements",
            headers=_headers(token_b),
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/kb/projects/{project_id}/expiry-check",
            headers=_headers(token_b),
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/kb/projects/{project_id}/sources/import-file",
            headers=_headers(token_b),
            data={"dry_run": "true", "raw_text": "跨租户测试\n这是一段跨租户测试正文文本内容。"},
        ).status_code
        == 404
    )
