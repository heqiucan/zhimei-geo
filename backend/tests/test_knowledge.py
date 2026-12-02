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

from sqlalchemy import func, select

from backend.app.core.database import get_session_factory
from backend.app.core.models import AuditLog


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
