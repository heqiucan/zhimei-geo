"""Approved knowledge-base fact loader and optional fast-tier LLM conflict reviewer (A-line).

Strictly read-only against kb_sources/kb_source_versions and delegates optional fast-model
verification to B-line's tiered model gateway so all tokens are accounted in sys_model_calls.
"""
from __future__ import annotations

from datetime import timezone
import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.database import utc_now
from backend.app.core.models import KnowledgeSource, KnowledgeSourceVersion
from backend.app.infra.model_gateway.gateway import ModelGatewayError, call_tiered_model
from backend.app.infra.probes.parser import FactReviewerFn

_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}")

FACT_REVIEW_SYSTEM_PROMPT = (
    "你是医美机构权威事实核查助手。请严格对照「已审核有效事实档案」核查「AI 平台回答」是否包含针对目标机构的事实误述"
    "（例如：否定本院已核准的医疗执业资质或广审号、编造医生离职或执业归属错误、否认本院已获授权的正品仪器、或严重虚构价格/禁忌症）。"
    "只输出纯 JSON 对象，不要输出任何额外解释：\n"
    '{"has_conflict": true或false, "severity": "p0"或"p1"或"none", '
    '"conflicting_fact_ids": ["事实source_id"], "reason": "一句话说明具体冲突点；无冲突时填空字符串"}'
)


def _is_unexpired(expires_at) -> bool:
    if expires_at is None:
        return True
    aware = expires_at.replace(tzinfo=timezone.utc) if expires_at.tzinfo is None else expires_at.astimezone(timezone.utc)
    return aware >= utc_now()


def load_approved_project_facts(db: Session, *, org_id: str, project_id: str) -> list[dict]:
    """Load latest approved & unexpired authoritative facts for a project."""
    sources = list(
        db.scalars(
            select(KnowledgeSource)
            .where(
                KnowledgeSource.org_id == org_id,
                KnowledgeSource.project_id == project_id,
                KnowledgeSource.is_archived.is_(False),
            )
            .order_by(KnowledgeSource.created_at.desc())
        ).all()
    )
    if not sources:
        return []

    source_ids = [s.id for s in sources]
    all_versions = list(
        db.scalars(
            select(KnowledgeSourceVersion)
            .where(
                KnowledgeSourceVersion.org_id == org_id,
                KnowledgeSourceVersion.source_id.in_(source_ids),
            )
            .order_by(KnowledgeSourceVersion.source_id, KnowledgeSourceVersion.version.desc())
        ).all()
    )

    versions_by_source: dict[str, list[KnowledgeSourceVersion]] = {}
    for ver in all_versions:
        versions_by_source.setdefault(ver.source_id, []).append(ver)

    latest_valid_by_source: dict[str, KnowledgeSourceVersion] = {}
    for sid, vlist in versions_by_source.items():
        if not vlist or vlist[0].status == "revoked":
            continue
        newest_approved = next((v for v in vlist if v.status == "approved"), None)
        if newest_approved is not None and _is_unexpired(newest_approved.expires_at):
            latest_valid_by_source[sid] = newest_approved

    facts: list[dict] = []
    for src in sources:
        ver = latest_valid_by_source.get(src.id)
        if ver is None:
            continue
        facts.append(
            {
                "source_id": src.id,
                "version_id": ver.id,
                "version": ver.version,
                "title": src.title,
                "category": src.category,
                "content_text": ver.content_text,
                "approval_number": ver.approval_number or "",
            }
        )
    return facts


def _parse_bool_flag(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return False


def parse_reviewer_json(raw_text: str) -> dict | None:
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return None
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = _JSON_BLOCK_RE.search(cleaned)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
    if not isinstance(parsed, dict) or "has_conflict" not in parsed:
        return None
    has_conflict = _parse_bool_flag(parsed.get("has_conflict"))
    return {
        "has_conflict": has_conflict,
        "severity": str(parsed.get("severity") or ("p0" if has_conflict else "none")).lower(),
        "conflicting_fact_ids": [str(x) for x in (parsed.get("conflicting_fact_ids") or []) if x],
        "reason": str(parsed.get("reason") or "").strip(),
    }


def build_fast_fact_reviewer(db: Session, *, org_id: str, project_id: str) -> FactReviewerFn | None:
    """Build an optional fast-tier LLM reviewer callback that safely degrades to None on errors."""
    if not get_settings().monitor_fact_llm_review_enabled:
        return None

    def _review(answer_text: str, candidate_facts: list[dict]) -> dict | None:
        facts_lines = []
        for f in candidate_facts[:8]:
            approval_part = f"（广审/证号：{f['approval_number']}）" if f.get("approval_number") else ""
            facts_lines.append(
                f"- [{f['source_id']}] {f.get('category', '')}｜{f.get('title', '')}{approval_part}：{str(f.get('content_text', ''))[:320]}"
            )
        user_prompt = (
            "【已审核有效事实档案】\n"
            + "\n".join(facts_lines)
            + "\n\n【待核查 AI 平台回答】\n"
            + answer_text[:2000]
        )
        try:
            res = call_tiered_model(
                db,
                org_id=org_id,
                project_id=project_id,
                tier="fast",
                operation="monitor_fact_conflict_review",
                system_prompt=FACT_REVIEW_SYSTEM_PROMPT,
                user_prompt=user_prompt,
            )
            return parse_reviewer_json(res.content)
        except ModelGatewayError:
            return None
        except Exception:
            return None

    return _review
