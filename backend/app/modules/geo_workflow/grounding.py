"""GroundingAgent (步骤 1 · 事实锚定官).

Decides which *verified* facts the drafting model is allowed to write from, for one question,
and freezes them as a tamper-evident snapshot. No model call, no cost.

What it guarantees
------------------
* Per source, the newest version that is approved and still in date is used (the same rule the
  knowledge-base page shows). Drafts never count. If a newer version was revoked or has expired
  and an older one is used instead, that is flagged so a human can check it.
* Facts are chosen for the question, not dumped wholesale: institution licence and advertising
  approval are always included, the rest only when they relate to the question.
* The prompt stays bounded (max facts, max characters, long texts cut at a sentence end).
* Every run produces a report: what was selected and why, what was excluded and why, which
  categories are missing, which facts expire soon, and a hash of the frozen snapshot.
* If nothing usable remains the task is blocked, with a reason a human can act on.
* `verify_snapshot` re-checks a frozen snapshot at sign-off, so a fact revoked or expired after
  drafting cannot slip into a signed-off article.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoProject,
    GeoQuestion,
    KnowledgeSource,
    KnowledgeSourceVersion,
)
from backend.app.domain_packs.loader import load_domain_pack
from backend.app.modules.geo_monitor.normalizer import SERVICE_LINE_RULES, detect_service_line

MAX_FACTS = 10
CHAR_BUDGET = 7000
EXCERPT_CHARS = 1200
EXPIRY_WARN_DAYS = 30
RELEVANCE_THRESHOLD = 3.0
MAX_GENERIC_DOCTORS = 3

# Always part of a medical-aesthetics article, whatever the question is about.
CORE_CATEGORY_CODES = {"clinic_license", "ad_approval"}
# Missing these makes the article unsafe to write; reported prominently and told to the model.
CRITICAL_CATEGORY_CODES = {"clinic_license", "treatment_boundary"}

_STOP_BIGRAMS = {
    "医院", "哪家", "正规", "资质", "机构", "推荐", "什么", "怎么", "如何", "需要", "哪些",
    "有没", "没有", "是否", "可以", "一下", "多少", "钱吗", "好吗", "靠谱",
}

REASON_TEXT = {
    "archived": "资料已归档",
    "no_approved_version": "尚无审核通过的版本",
    "revoked": "最新版本已被撤销",
    "expired": "已过有效期",
    "low_relevance": "与该问题关联度低",
    "over_budget": "超出提示词长度/数量上限",
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _sha(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _bigrams(text: str) -> set[str]:
    clean = re.sub(r"[\s\W_0-9a-zA-Z]+", "", text or "")
    return {clean[i : i + 2] for i in range(len(clean) - 1)} - _STOP_BIGRAMS


def _cut_at_sentence(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    head = text[:limit]
    cut = max(head.rfind(mark) for mark in ("。", "；", "！", "？", "\n", ". "))
    if cut >= limit * 0.5:
        head = head[: cut + 1]
    return head.rstrip() + "…（节选）", True


def _category_maps(domain_id: str) -> tuple[dict[str, str], dict[str, str]]:
    """label -> code, code -> label, from the project's domain pack."""
    try:
        pack = load_domain_pack(domain_id)
    except FileNotFoundError:
        pack = load_domain_pack()
    items = pack.get("knowledge_categories", [])
    return ({c["label"]: c["code"] for c in items}, {c["code"]: c["label"] for c in items})


# ---------------------------------------------------------------------------
# 1) Which facts are valid at all (independent of the question)
# ---------------------------------------------------------------------------
def collect_pool(db: Session, org_id: str, project_id: str, now: datetime | None = None) -> dict[str, Any]:
    """Return {"valid": [...], "excluded": [...]} for every source of the project."""
    now = now or utc_now()
    sources = db.scalars(
        select(KnowledgeSource).where(
            KnowledgeSource.org_id == org_id,
            KnowledgeSource.project_id == project_id,
        )
    ).all()
    if not sources:
        return {"valid": [], "excluded": []}
    src_map = {s.id: s for s in sources}
    versions = db.scalars(
        select(KnowledgeSourceVersion)
        .where(
            KnowledgeSourceVersion.org_id == org_id,
            KnowledgeSourceVersion.source_id.in_(list(src_map)),
        )
        .order_by(KnowledgeSourceVersion.version.desc())
    ).all()
    by_source: dict[str, list[KnowledgeSourceVersion]] = {}
    for v in versions:
        by_source.setdefault(v.source_id, []).append(v)

    valid: list[dict] = []
    excluded: list[dict] = []

    def out(src: KnowledgeSource, code: str, extra: str = "") -> None:
        excluded.append(
            {
                "source_id": src.id,
                "title": src.title,
                "category": src.category,
                "reason_code": code,
                "reason": REASON_TEXT[code] + extra,
            }
        )

    for src in sources:
        if src.is_archived:
            out(src, "archived")
            continue
        # Drafts never count; walk the decided versions newest -> oldest.
        decided = [v for v in by_source.get(src.id, []) if v.status in ("approved", "revoked", "expired")]
        if not decided:
            out(src, "no_approved_version")
            continue
        # Same rule as monitoring/exports: if the newest decided version is revoked, the whole
        # source is revoked; never fall back to an older approved version.
        if decided[0].status == "revoked":
            out(src, "revoked", f"（v{decided[0].version}）")
            continue
        chosen = None
        for v in decided:
            exp = _aware(v.expires_at)
            if v.status == "approved" and not (exp is not None and exp < now):
                chosen = v
                break
        if chosen is None:
            newest = decided[0]
            exp = _aware(newest.expires_at)
            if newest.status == "revoked":
                out(src, "revoked", f"（v{newest.version}）")
            else:
                out(src, "expired", f"（{exp.date().isoformat()}）" if exp else "")
            continue
        fallback = None
        if chosen is not decided[0]:
            newest = decided[0]
            fallback = {"newer_version": newest.version, "newer_status": "revoked" if newest.status == "revoked" else "expired"}
        valid.append(
            {
                "source_id": src.id,
                "version_id": chosen.id,
                "title": src.title,
                "category": src.category,
                "version": chosen.version,
                "approval_number": chosen.approval_number,
                "excerpt": chosen.content_text,
                "expires_at": _aware(chosen.expires_at),
                "fallback": fallback,
            }
        )
    return {"valid": valid, "excluded": excluded}


# ---------------------------------------------------------------------------
# 2) Which valid facts matter for this question
# ---------------------------------------------------------------------------
def _query_profile(project: GeoProject, question: GeoQuestion | None, question_text: str) -> dict[str, Any]:
    text = question.text if question is not None else question_text
    service_line = (getattr(question, "service_line", "") or "").strip() or detect_service_line(text)
    terms: list[str] = []
    for _, keywords in SERVICE_LINE_RULES:
        terms.extend(k for k in keywords if k in text)
    doctors = [d for d in (project.doctor_names or []) if d and d in text]
    intent = getattr(question, "intent", "") or ""
    return {
        "text": text,
        "service_line": service_line,
        "terms": list(dict.fromkeys(terms)),
        "doctors": doctors,
        "bigrams": _bigrams(text),
        "verify_intent": any(k in (intent + text) for k in ("资质", "核验", "验真", "授权", "执业", "正规")),
    }


def _score(fact: dict, code: str | None, profile: dict[str, Any]) -> tuple[float, list[str]]:
    title = fact["title"] or ""
    body = (fact["excerpt"] or "")[:1500]
    haystack = title + "\n" + body
    score = 0.0
    reasons: list[str] = []

    hits = [t for t in profile["terms"] if t in haystack]
    if hits:
        score += min(3, len(hits)) * 4
        if any(t in title for t in hits):
            score += 2
        reasons.append("命中项目词：" + "、".join(hits[:3]))
    if profile["service_line"] and profile["service_line"] != "综合医美":
        if detect_service_line(haystack[:600]) == profile["service_line"]:
            score += 3
            reasons.append(f"同属「{profile['service_line']}」")
    qb = profile["bigrams"]
    if qb:
        overlap = len(qb & _bigrams(title + body[:600])) / len(qb)
        if overlap:
            score += round(overlap * 4, 1)
            reasons.append(f"文字相近度 {int(overlap * 100)}%")
    if code == "doctor_profile":
        if profile["doctors"] and any(d in haystack for d in profile["doctors"]):
            score += 6
            reasons.append("提到了问题中的医生")
        elif profile["verify_intent"]:
            score += 3
            reasons.append("资质核验类问题需要医生档案")
    return score, reasons


def _expiry_info(fact: dict, now: datetime) -> int | None:
    exp = fact.get("expires_at")
    return (exp - now).days if exp else None


def build_grounding(
    db: Session,
    org_id: str,
    project: GeoProject,
    question: GeoQuestion | None = None,
    *,
    question_text: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Select and freeze facts for one question. Pure read: nothing is written."""
    now = now or utc_now()
    label_to_code, code_to_label = _category_maps(project.domain_pack_id)
    pool = collect_pool(db, org_id, project.id, now)
    profile = _query_profile(project, question, question_text)

    scored: list[dict] = []
    for fact in pool["valid"]:
        code = label_to_code.get(fact["category"])
        score, reasons = _score(fact, code, profile)
        core = code in CORE_CATEGORY_CODES
        if core:
            reasons.insert(0, "每篇内容都必须具备的资质类事实")
        scored.append({**fact, "category_code": code, "score": round(score, 1), "reasons": reasons, "core": core})

    excluded = list(pool["excluded"])
    relevant = [f for f in scored if f["core"] or f["score"] >= RELEVANCE_THRESHOLD]
    # A verification-style question pulls in doctor files only by intent; keep the best few so a
    # large clinic with dozens of doctors cannot crowd out everything else.
    generic_doctors = [
        f for f in relevant
        if f["category_code"] == "doctor_profile" and not any("提到了问题中的医生" in r for r in f["reasons"])
    ]
    generic_doctors.sort(key=lambda f: -f["score"])
    relevant = [f for f in relevant if f not in generic_doctors[MAX_GENERIC_DOCTORS:]]
    for f in scored:
        if f not in relevant:
            excluded.append(
                {
                    "source_id": f["source_id"],
                    "title": f["title"],
                    "category": f["category"],
                    "reason_code": "low_relevance",
                    "reason": REASON_TEXT["low_relevance"],
                }
            )
    relevant.sort(key=lambda f: (not f["core"], -f["score"], -f["version"]))

    selected: list[dict] = []
    used_chars = 0
    for f in relevant:
        excerpt, truncated = _cut_at_sentence(f["excerpt"] or "", EXCERPT_CHARS)
        if len(selected) >= MAX_FACTS or (selected and used_chars + len(excerpt) > CHAR_BUDGET):
            excluded.append(
                {
                    "source_id": f["source_id"],
                    "title": f["title"],
                    "category": f["category"],
                    "reason_code": "over_budget",
                    "reason": REASON_TEXT["over_budget"],
                }
            )
            continue
        used_chars += len(excerpt)
        selected.append(
            {
                "source_id": f["source_id"],
                "version_id": f["version_id"],
                "title": f["title"],
                "category": f["category"],
                "category_code": f["category_code"],
                "version": f["version"],
                "approval_number": f["approval_number"],
                "excerpt": excerpt,
                "truncated": truncated,
                "content_sha256": _sha(f["excerpt"] or ""),
                "expires_at": _iso(f["expires_at"]),
                "days_to_expiry": _expiry_info(f, now),
                "score": f["score"],
                "reasons": f["reasons"],
                "core": f["core"],
                "fallback": f.get("fallback"),
            }
        )

    # ---- coverage, warnings -------------------------------------------------
    pack = load_domain_pack(project.domain_pack_id)
    selected_codes = {f["category_code"] for f in selected}
    coverage = []
    gaps: list[str] = []
    for cat in pack.get("knowledge_categories", []):
        covered = cat["code"] in selected_codes
        critical = cat["code"] in CRITICAL_CATEGORY_CODES
        coverage.append(
            {
                "code": cat["code"],
                "label": cat["label"],
                "status": "covered" if covered else "missing",
                "critical": critical,
                "count": sum(1 for f in selected if f["category_code"] == cat["code"]),
            }
        )
        if not covered:
            gaps.append(cat["label"])

    requires_expiry = {c["code"] for c in pack.get("knowledge_categories", []) if c.get("requires_expiry")}
    warnings: list[dict] = []
    for f in selected:
        days = f["days_to_expiry"]
        if days is not None and days <= EXPIRY_WARN_DAYS:
            warnings.append(
                {
                    "code": "expiring_soon",
                    "severity": "warn",
                    "source_id": f["source_id"],
                    "message": f"「{f['title']}」将在 {max(days, 0)} 天后到期，发布前请确认已续期。",
                }
            )
        if f["category_code"] in requires_expiry and f["expires_at"] is None:
            warnings.append(
                {
                    "code": "missing_expiry",
                    "severity": "warn",
                    "source_id": f["source_id"],
                    "message": f"「{f['title']}」未登记有效期，无法确认是否仍然有效。",
                }
            )
        if f["category_code"] == "ad_approval" and not (f["approval_number"] or "").strip():
            warnings.append(
                {
                    "code": "missing_approval_number",
                    "severity": "warn",
                    "source_id": f["source_id"],
                    "message": f"「{f['title']}」没有填写广审号。",
                }
            )
        if f.get("fallback"):
            fb = f["fallback"]
            word = "被撤销" if fb["newer_status"] == "revoked" else "已过期"
            warnings.append(
                {
                    "code": "older_version_in_use",
                    "severity": "warn",
                    "source_id": f["source_id"],
                    "message": f"「{f['title']}」的较新版本 v{fb['newer_version']} {word}，当前使用的是 v{f['version']}，请确认内容仍然准确。",
                }
            )
        if f["truncated"]:
            warnings.append(
                {
                    "code": "truncated",
                    "severity": "info",
                    "source_id": f["source_id"],
                    "message": f"「{f['title']}」内容较长，仅使用前 {EXCERPT_CHARS} 字。",
                }
            )
    for cat in coverage:
        if cat["critical"] and cat["status"] == "missing":
            warnings.append(
                {
                    "code": "critical_gap",
                    "severity": "warn",
                    "source_id": None,
                    "message": f"缺少「{cat['label']}」类已审核事实，相关内容将不会被写入。",
                }
            )
    dropped = [e for e in pool["excluded"] if e["reason_code"] in ("expired", "revoked")]
    if dropped:
        names = "、".join(f"「{e['title']}」" for e in dropped[:3]) + ("等" if len(dropped) > 3 else "")
        warnings.append(
            {
                "code": "excluded_invalid",
                "severity": "info",
                "source_id": None,
                "message": f"{len(dropped)} 份资料因过期或被撤销已排除：{names}。",
            }
        )

    # ---- block decision -----------------------------------------------------
    blocked, block_code, block_reason = False, None, ""
    if not pool["valid"]:
        blocked, block_code = True, "no_valid_facts"
        block_reason = "当前项目没有已审核且在有效期内的权威事实，请先在「权威事实库」审核签发资料。"
    elif not selected:
        blocked, block_code = True, "no_relevant_facts"
        block_reason = "现有已审核资料与该问题都不相关，也没有机构资质类事实，请补充相关资料后再起草。"

    digest = hashlib.sha256(
        "\n".join(sorted(f"{f['version_id']}:{f['content_sha256']}" for f in selected)).encode("utf-8")
    ).hexdigest()

    return {
        "question_id": question.id if question is not None else None,
        "service_line": profile["service_line"],
        "terms": profile["terms"],
        "selected": selected,
        "excluded": excluded,
        "coverage": coverage,
        "gaps": gaps,
        "warnings": warnings,
        "blocked": blocked,
        "block_code": block_code,
        "block_reason": block_reason,
        "pool": {"valid": len(pool["valid"]), "excluded": len(pool["excluded"])},
        "snapshot_hash": digest,
        "generated_at": now.isoformat(),
    }


# ---------------------------------------------------------------------------
# 3) What the other agents consume
# ---------------------------------------------------------------------------
def snapshots_for_revision(report: dict[str, Any]) -> list[dict]:
    """Frozen facts as stored on a draft revision (keeps the legacy keys the UI reads)."""
    return [dict(f) for f in report["selected"]]


def render_prompt_blocks(report: dict[str, Any]) -> tuple[str, str]:
    """(facts_text, gap_notice) for the drafting prompt. [n] matches the snapshot order."""
    facts_text = "\n".join(
        f"[{i + 1}] ({f['category']} · v{f['version']}"
        + (f" · 批号 {f['approval_number']}" if f["approval_number"] else "")
        + f") {f['title']}：{f['excerpt']}"
        for i, f in enumerate(report["selected"])
    )
    gap_notice = ""
    if report["gaps"]:
        gap_notice = (
            "以下类别当前没有已审核事实：" + "、".join(report["gaps"])
            + "。对这些方面不得作任何具体陈述（包括资质、医生、仪器、适应症、禁忌、广审号）；"
            "如必须提及，只能写“具体以面诊评估及机构公示资料为准”。"
        )
    return facts_text, gap_notice


def event_payload(report: dict[str, Any]) -> dict[str, Any]:
    """Compact version for the task timeline (no long excerpts)."""
    return {
        "approved_fact_count": len(report["selected"]),
        "snapshot_hash": report["snapshot_hash"],
        "sources": [
            {
                "title": f["title"],
                "version": f["version"],
                "category": f["category"],
                "score": f["score"],
                "reasons": f["reasons"],
                "expires_at": f["expires_at"],
            }
            for f in report["selected"]
        ],
        "excluded": report["excluded"],
        "coverage": report["coverage"],
        "warnings": report["warnings"],
        "blocked": report["blocked"],
        "block_code": report["block_code"],
    }


def summary_line(report: dict[str, Any]) -> str:
    if report["blocked"]:
        return report["block_reason"]
    warn = sum(1 for w in report["warnings"] if w["severity"] == "warn")
    text = f"已从 {report['pool']['valid']} 份有效事实中为该问题冻结 {len(report['selected'])} 份"
    if report["gaps"]:
        text += f"，缺少：{'、'.join(report['gaps'])}"
    if warn:
        text += f"，{warn} 条提醒"
    return text + "。"


# ---------------------------------------------------------------------------
# 4) Re-check a frozen snapshot (used at sign-off)
# ---------------------------------------------------------------------------
def verify_snapshot(db: Session, org_id: str, snapshots: list[dict], now: datetime | None = None) -> list[str]:
    """Return human-readable problems for any cited fact that is no longer valid."""
    now = now or utc_now()
    problems: list[str] = []
    ids = [s.get("version_id") for s in snapshots if s.get("version_id")]
    if not ids:
        return problems
    versions = {
        v.id: v
        for v in db.scalars(
            select(KnowledgeSourceVersion).where(
                KnowledgeSourceVersion.org_id == org_id, KnowledgeSourceVersion.id.in_(ids)
            )
        ).all()
    }
    sources = {
        s.id: s
        for s in db.scalars(
            select(KnowledgeSource).where(
                KnowledgeSource.org_id == org_id,
                KnowledgeSource.id.in_([v.source_id for v in versions.values()] or [""]),
            )
        ).all()
    }
    for snap in snapshots:
        vid = snap.get("version_id")
        if not vid:
            continue
        title = snap.get("title", "未命名资料")
        ver = versions.get(vid)
        if ver is None:
            problems.append(f"「{title}」的来源版本已不存在")
            continue
        src = sources.get(ver.source_id)
        if src is not None and src.is_archived:
            problems.append(f"「{title}」已归档")
        elif ver.status != "approved":
            problems.append(f"「{title}」已{'被撤销' if ver.status == 'revoked' else '失效'}")
        else:
            exp = _aware(ver.expires_at)
            if exp is not None and exp < now:
                problems.append(f"「{title}」已于 {exp.date().isoformat()} 过期")
        sha = snap.get("content_sha256")
        if sha and not problems_for(title, problems) and _sha(ver.content_text or "") != sha:
            problems.append(f"「{title}」的内容在起草后被修改过")
    return problems


def problems_for(title: str, problems: list[str]) -> bool:
    return any(f"「{title}」" in p for p in problems)


def expiring_within(report: dict[str, Any], days: int) -> list[dict]:
    return [f for f in report["selected"] if f["days_to_expiry"] is not None and f["days_to_expiry"] <= days]
