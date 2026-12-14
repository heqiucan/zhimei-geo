"""Cited external content extraction & approved-fact gap analysis (A-line owned, Batch 3 - Module 2).

Discipline:
- Reuses SSRF-safe public HTTPS fetcher from `site_audit_service.py` (blocks private/loopback/metadata IPs,
  HTTP, login walls, anti-bot pages, and empty SPA shells; never invents analysis when fetch fails).
- Strictly treats competitor / external cited content as *research material only*; the clinic's own active
  approved facts (`knowledge/fact_queries.py`) remain the sole factual source for content drafting.
- Never claims to have reverse-engineered internal LLM platform ranking/citation algorithms.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
import re

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoCitationGapAnalysis,
    GeoObservation,
    GeoProject,
    GeoQuestion,
)
from backend.app.core.security import CurrentUser
from backend.app.infra.probes.parser import classify_domain
from backend.app.modules.geo_monitor.schemas import (
    CitationGapAnalyzeRequest,
    CitationGapCandidateItem,
    CitationGapItem,
)
from backend.app.modules.geo_monitor.site_audit_service import (
    _ANTIBOT_TEXT_HINTS,
    _LOGIN_TEXT_HINTS,
    _extract_visible_text,
    _safe_http_get,
    validate_public_https_url,
)
from backend.app.modules.knowledge.fact_queries import query_active_approved_versions

RESEARCH_DISCLAIMER = (
    "合规与研究边界声明：被引外部/竞品正文仅作信息结构与证据缺口研究材料，"
    "本院已审核权威事实库才是对外创作的唯一事实依据（严禁照抄或未经核验套用外部表述）；"
    "本分析提出的是内容缺口假设，不代表逆向解析了大模型平台的内部引用算法。"
)

EVIDENCE_DIMENSIONS: list[dict] = [
    {
        "key": "qualification",
        "label": "机构执业资质与广审依据",
        "cues": ("执业许可证", "卫健委", "医疗机构", "登记号", "广审", "医疗广告审查", "正规医疗", "资质查询", "整形外科"),
        "fact_categories": ("qualification", "license", "credential", "clinic"),
    },
    {
        "key": "doctor",
        "label": "主诊医师背景与执业履历",
        "cues": ("主诊医师", "主任医师", "副主任医师", "执业医师", "医生简介", "从业经验", "医师执业", "擅长项目", "专家团队"),
        "fact_categories": ("doctor", "physician", "team"),
    },
    {
        "key": "equipment",
        "label": "正品仪器授权与验真路径",
        "cues": ("官方授权", "四维验真", "扫码验真", "正品认证", "仪器型号", "耗材验真", "热玛吉", "超声炮", "超皮秒", "光子嫩肤", "NMPA", "械字号"),
        "fact_categories": ("equipment", "device", "product"),
    },
    {
        "key": "pricing",
        "label": "费用构成与透明价格说明",
        "cues": ("费用构成", "价格区间", "收费标准", "参考价", "明码标价", "发数", "剂量", "按部位", "透明消费", "隐形消费"),
        "fact_categories": ("pricing", "price", "fee"),
    },
    {
        "key": "recovery",
        "label": "恢复周期与术后护理指引",
        "cues": ("恢复期", "术后护理", "消肿", "注意事项", "停工期", "复诊", "冰敷", "防晒", "术后管理"),
        "fact_categories": ("aftercare", "recovery", "post_op", "faq"),
    },
    {
        "key": "risk_boundary",
        "label": "适应症、禁忌症与风险边界",
        "cues": ("适应症", "禁忌症", "个体差异", "因人而异", "风险提示", "副作用", "不适合", "以面诊为准", "并发症"),
        "fact_categories": ("risk", "compliance", "contraindication", "aftercare", "faq"),
    },
    {
        "key": "consultation",
        "label": "术前检测与面诊评估流程",
        "cues": ("面诊", "术前评估", "皮肤检测", "VISIA", "方案制定", "预约流程", "诊疗流程"),
        "fact_categories": ("process", "service", "consultation", "faq"),
    },
]

_FAQ_RE = re.compile(r"(?:Q\d*[:：]|问[:：]|常见问题|FAQ|[？?]\s*[\n\r]|答[:：])", re.IGNORECASE)
_LIST_STEP_RE = re.compile(r"(?:^|\s)(?:[1-9][.、\)）]|[①②③④⑤]|步骤\s*[1-9一二三])")
_COMPARE_RE = re.compile(r"(?:对比|区别|优缺点|如何选择|避坑|维度)")


def _get_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(
            GeoProject.id == project_id,
            GeoProject.org_id == current.org_id,
        )
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def _serialize_gap(row: GeoCitationGapAnalysis) -> CitationGapItem:
    return CitationGapItem(
        id=row.id,
        project_id=row.project_id,
        question_id=row.question_id,
        target_url=row.target_url,
        domain=row.domain,
        channel_label=row.channel_label,
        cited_count=int(row.cited_count or 0),
        cited_platforms=list(row.cited_platforms or []),
        fetch_status=row.fetch_status,
        http_status=row.http_status,
        fetch_detail=row.fetch_detail,
        page_title=row.page_title,
        headings=list(row.headings or []),
        text_excerpt=row.text_excerpt,
        structure_signals=list(row.structure_signals or []),
        detected_evidence_types=list(row.detected_evidence_types or []),
        supported_by_approved_facts=list(row.supported_by_approved_facts or []),
        missing_in_approved_facts=list(row.missing_in_approved_facts or []),
        recommended_action=row.recommended_action,
        action_items=list(row.action_items or []),
        research_disclaimer=row.research_disclaimer or RESEARCH_DISCLAIMER,
        created_at=row.created_at.isoformat(),
    )


def list_cited_external_candidates(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    days: int = 30,
    limit: int = 30,
) -> list[CitationGapCandidateItem]:
    """Aggregate real frequently cited non-official URLs from valid monitoring observations."""
    project = _get_project(db, current, project_id)
    cutoff = utc_now() - timedelta(days=max(1, min(365, days)))

    rows = db.execute(
        select(GeoObservation, GeoQuestion.text)
        .join(GeoQuestion, GeoQuestion.id == GeoObservation.question_id)
        .where(
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
            GeoObservation.org_id == current.org_id,
            GeoObservation.status == "ok",
            GeoObservation.created_at >= cutoff,
        )
        .order_by(GeoObservation.created_at.desc())
    ).all()

    buckets: dict[str, dict] = {}
    for obs, q_text in rows:
        for cit in obs.citations or []:
            if not isinstance(cit, dict):
                continue
            url = str(cit.get("url") or "").strip()
            if not url or not url.startswith("https://"):
                continue
            classified = classify_domain(url, project.official_domains or [])
            if bool(cit.get("is_official")) or classified["is_official"]:
                continue
            b = buckets.get(url)
            if b is None:
                b = {
                    "url": url,
                    "domain": str(cit.get("domain") or classified["domain"]),
                    "channel_label": str(cit.get("channel_label") or classified["channel_label"]),
                    "cited_count": 0,
                    "provider_native_count": 0,
                    "inline_text_count": 0,
                    "platforms": set(),
                    "question_ids": [],
                    "question_texts": [],
                }
                buckets[url] = b
            b["cited_count"] += 1
            if cit.get("source_type") == "provider_native":
                b["provider_native_count"] += 1
            else:
                b["inline_text_count"] += 1
            if obs.platform:
                b["platforms"].add(obs.platform)
            if obs.question_id not in b["question_ids"]:
                b["question_ids"].append(obs.question_id)
            if q_text and q_text not in b["question_texts"] and len(b["question_texts"]) < 5:
                b["question_texts"].append(q_text)

    if not buckets:
        return []

    # Attach latest existing gap analysis if this URL was already researched
    urls = list(buckets.keys())
    existing_analyses = list(
        db.scalars(
            select(GeoCitationGapAnalysis)
            .where(
                GeoCitationGapAnalysis.org_id == current.org_id,
                GeoCitationGapAnalysis.project_id == project.id,
                GeoCitationGapAnalysis.target_url.in_(urls),
            )
            .order_by(GeoCitationGapAnalysis.created_at.desc())
        ).all()
    )
    latest_by_url: dict[str, GeoCitationGapAnalysis] = {}
    for a in existing_analyses:
        if a.target_url not in latest_by_url:
            latest_by_url[a.target_url] = a

    ordered = sorted(
        buckets.values(),
        key=lambda item: (-item["cited_count"], -item["provider_native_count"], item["url"]),
    )[:limit]

    result: list[CitationGapCandidateItem] = []
    for item in ordered:
        latest = latest_by_url.get(item["url"])
        result.append(
            CitationGapCandidateItem(
                target_url=item["url"],
                domain=item["domain"],
                channel_label=item["channel_label"],
                cited_count=item["cited_count"],
                provider_native_count=item["provider_native_count"],
                inline_text_count=item["inline_text_count"],
                cited_platforms=sorted(item["platforms"]),
                question_ids=item["question_ids"][:10],
                sample_questions=item["question_texts"],
                latest_analysis_id=latest.id if latest else None,
                latest_recommended_action=latest.recommended_action if latest else None,
            )
        )
    return result


def _detect_structure_signals(title: str, plain_text: str, headings: list[str]) -> list[str]:
    signals: list[str] = []
    if headings:
        signals.append(f"清晰小标题层级（共 {len(headings)} 个 H1-H3 标题）")
    if _FAQ_RE.search(plain_text):
        signals.append("包含问答/FAQ 句式结构")
    if _LIST_STEP_RE.search(plain_text):
        signals.append("包含编号清单或分步骤说明")
    if _COMPARE_RE.search(f"{title} {plain_text}"):
        signals.append("包含横向对比或选院避坑维度")
    return signals


def _extract_evidence_dimensions(plain_text: str) -> list[dict]:
    detected: list[dict] = []
    for dim in EVIDENCE_DIMENSIONS:
        hits = [cue for cue in dim["cues"] if cue in plain_text]
        if hits:
            detected.append(
                {
                    "key": dim["key"],
                    "label": dim["label"],
                    "matched_cues": hits[:6],
                }
            )
    return detected


def _match_approved_facts_for_dimension(
    dim: dict,
    *,
    project: GeoProject,
    active_facts: list[tuple],
) -> list[dict]:
    """Return active approved KnowledgeSource records supporting `dim`."""
    dim_cats = set(dim["fact_categories"])
    dim_cues = dim["cues"]
    doctor_names = [d.strip() for d in (project.doctor_names or []) if d and d.strip()]
    matched: list[dict] = []
    for src, ver in active_facts:
        cat = (src.category or "").strip().lower()
        body = f"{src.title or ''} {ver.content_text or ''} {ver.approval_number or ''}"
        cat_match = cat in dim_cats
        extra_match = False
        if dim["key"] == "qualification" and (ver.approval_number or "").strip():
            extra_match = True
        elif dim["key"] == "doctor" and any(d in body for d in doctor_names):
            extra_match = True
        elif any(cue in body for cue in dim_cues):
            # Require either matching category or explicit cue overlap in approved text
            extra_match = True
        if cat_match or extra_match:
            matched.append(
                {
                    "source_id": src.id,
                    "title": src.title,
                    "category": src.category,
                    "approval_number": ver.approval_number or "",
                }
            )
    return matched


def _lookup_citation_context(
    db: Session,
    *,
    org_id: str,
    project_id: str,
    target_url: str,
) -> tuple[int, list[str], str | None]:
    """Check how often `target_url` appeared in this project's valid observations."""
    rows = list(
        db.scalars(
            select(GeoObservation)
            .join(GeoQuestion, GeoQuestion.id == GeoObservation.question_id)
            .where(
                GeoQuestion.org_id == org_id,
                GeoQuestion.project_id == project_id,
                GeoObservation.org_id == org_id,
                GeoObservation.status == "ok",
            )
            .order_by(GeoObservation.created_at.desc())
            .limit(1000)
        ).all()
    )
    count = 0
    platforms: set[str] = set()
    first_qid: str | None = None
    norm_target = target_url.rstrip("/")
    for obs in rows:
        for cit in obs.citations or []:
            if not isinstance(cit, dict):
                continue
            u = str(cit.get("url") or "").strip().rstrip("/")
            if u == norm_target:
                count += 1
                if obs.platform:
                    platforms.add(obs.platform)
                if first_qid is None:
                    first_qid = obs.question_id
                break
    return count, sorted(platforms), first_qid


def analyze_cited_url_gap(
    db: Session,
    current: CurrentUser,
    project_id: str,
    payload: CitationGapAnalyzeRequest,
    *,
    resolve_dns: bool = True,
) -> CitationGapItem:
    """Safely fetch a cited external URL, extract evidence coverage, and diff against approved facts."""
    project = _get_project(db, current, project_id)
    clean_url = (payload.target_url or "").strip()

    question_id: str | None = None
    if payload.question_id:
        q = db.scalar(
            select(GeoQuestion).where(
                GeoQuestion.id == payload.question_id,
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
            )
        )
        if q is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到指定的监测问题。")
        question_id = q.id

    cited_count, cited_platforms, inferred_qid = _lookup_citation_context(
        db,
        org_id=current.org_id,
        project_id=project.id,
        target_url=clean_url,
    )
    if question_id is None:
        question_id = inferred_qid

    classified = classify_domain(clean_url, project.official_domains or [])
    domain = classified["domain"]
    channel_label = classified["channel_label"]

    # 1. SSRF validation
    try:
        validated_url = validate_public_https_url(clean_url, resolve_dns=resolve_dns)
    except ValueError as exc:
        row = GeoCitationGapAnalysis(
            org_id=current.org_id,
            project_id=project.id,
            question_id=question_id,
            target_url=clean_url[:500],
            domain=domain[:160],
            channel_label=channel_label[:64],
            cited_count=cited_count,
            cited_platforms=cited_platforms,
            fetch_status="blocked_ssrf",
            fetch_detail=str(exc),
            recommended_action="manual_review_fetch_blocked",
            action_items=[f"目标 URL 未通过公网 HTTPS/SSRF 安全校验（{exc}），已拒绝抓取。"],
            research_disclaimer=RESEARCH_DISCLAIMER,
            created_by=current.user_id,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize_gap(row)

    # 2. Fetch page safely
    try:
        res = _safe_http_get(validated_url, resolve_dns=resolve_dns)
    except ValueError as exc:
        row = GeoCitationGapAnalysis(
            org_id=current.org_id,
            project_id=project.id,
            question_id=question_id,
            target_url=validated_url[:500],
            domain=domain[:160],
            channel_label=channel_label[:64],
            cited_count=cited_count,
            cited_platforms=cited_platforms,
            fetch_status="blocked_ssrf",
            fetch_detail=str(exc),
            recommended_action="manual_review_fetch_blocked",
            action_items=[f"页面跳转目标未通过 SSRF 安全校验（{exc}），已中止抓取。"],
            research_disclaimer=RESEARCH_DISCLAIMER,
            created_by=current.user_id,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize_gap(row)

    http_status = res["status_code"]
    raw_html = res["text"] or ""
    fetch_status = "network_error"
    fetch_detail = res["error"] or ""
    page_title = ""
    plain_text = ""
    headings: list[str] = []

    if res["redirected_to_login"]:
        fetch_status = "login_wall"
    elif not res["ok"]:
        fetch_status = "network_error"
    elif http_status != 200:
        fetch_status = "http_error"
        fetch_detail = f"目标页面返回 HTTP {http_status}，无法提取公开正文。"
    else:
        page_title, plain_text, headings = _extract_visible_text(raw_html)
        low_head = f"{page_title} {plain_text[:400]}".lower()
        if any(hint in low_head for hint in _ANTIBOT_TEXT_HINTS) and len(plain_text) < 400:
            fetch_status = "anti_bot"
            fetch_detail = "目标站点返回反爬/人机验证页，拒绝自动化读取（请人工浏览研究，禁止绕过反爬）。"
        elif any(hint in low_head for hint in _LOGIN_TEXT_HINTS) and len(plain_text) < 250:
            fetch_status = "login_wall"
            fetch_detail = "目标页面需登录后查看正文，请人工查阅。"
        elif len(plain_text) < 40:
            fetch_status = "empty_shell"
            fetch_detail = f"可见正文仅 {len(plain_text)} 字符（疑似前端动态渲染空壳页），无法自动提取内容。"
        else:
            fetch_status = "ok"
            fetch_detail = f"已安全抓取公开正文（约 {len(plain_text)} 字符）。"

    if fetch_status != "ok":
        row = GeoCitationGapAnalysis(
            org_id=current.org_id,
            project_id=project.id,
            question_id=question_id,
            target_url=validated_url[:500],
            domain=domain[:160],
            channel_label=channel_label[:64],
            cited_count=cited_count,
            cited_platforms=cited_platforms,
            fetch_status=fetch_status,
            http_status=http_status,
            fetch_detail=fetch_detail,
            page_title=page_title[:300],
            recommended_action="manual_review_fetch_blocked",
            action_items=[f"未能自动获取公开正文（原因：{fetch_detail}）；建议人工核阅后对照本院事实库整理缺口。"],
            research_disclaimer=RESEARCH_DISCLAIMER,
            created_by=current.user_id,
        )
        db.add(row)
        db.flush()
        record_audit(
            db,
            org_id=current.org_id,
            actor_user_id=current.user_id,
            action="geo_monitor.citation_gap_analyzed",
            target_type="geo_citation_gap_analysis",
            target_id=row.id,
            detail={"target_url": validated_url, "fetch_status": fetch_status},
        )
        db.commit()
        db.refresh(row)
        return _serialize_gap(row)

    # 3. Extract structure & medical evidence dimensions and compare against active approved facts
    structure_signals = _detect_structure_signals(page_title, plain_text, headings)
    detected_dims = _extract_evidence_dimensions(plain_text)
    active_facts = query_active_approved_versions(db, org_id=current.org_id, project_id=project.id)

    dim_by_key = {d["key"]: d for d in EVIDENCE_DIMENSIONS}
    supported: list[dict] = []
    missing: list[dict] = []
    for item in detected_dims:
        dim_def = dim_by_key[item["key"]]
        matched_facts = _match_approved_facts_for_dimension(
            dim_def, project=project, active_facts=active_facts
        )
        if matched_facts:
            supported.append(
                {
                    "key": item["key"],
                    "label": item["label"],
                    "matched_cues": item["matched_cues"],
                    "approved_facts": matched_facts[:5],
                }
            )
        else:
            missing.append(
                {
                    "key": item["key"],
                    "label": item["label"],
                    "matched_cues": item["matched_cues"],
                    "reason": "对方正文涵盖该类信息，但本院当前有效已审核事实库中暂未匹配到对应权威依据。",
                }
            )

    action_items: list[str] = []
    if missing:
        missing_labels = "、".join(m["label"] for m in missing)
        action_items.append(
            f"【先补权威事实】本院已审核事实库暂缺「{missing_labels}」对应依据；请先向院区医务/法务收集并审核入库，严禁在无依据情况下照抄外部页面表述。"
        )
    if supported:
        sup_labels = "、".join(s["label"] for s in supported)
        fact_titles = list(
            dict.fromkeys(
                f["title"] for s in supported for f in s["approved_facts"][:2] if f.get("title")
            )
        )[:4]
        action_items.append(
            f"【可更新或新写合规页面】本院在「{sup_labels}」已有已审核依据（如：{'、'.join(fact_titles)}），可据此补充官网直答段落与结构化页面，并在上线后通过「发布验收与复测闭环」验证。"
        )
    if not detected_dims:
        action_items.append("该外部页面未检测到明显的医美专业证据维度，建议仅作常规舆情留档观察。")

    if not detected_dims:
        recommended_action = "monitor_only"
    elif missing and len(missing) > len(supported):
        recommended_action = "add_approved_fact_first"
    elif missing and not supported:
        recommended_action = "add_approved_fact_first"
    else:
        recommended_action = "update_or_create_page"

    row = GeoCitationGapAnalysis(
        org_id=current.org_id,
        project_id=project.id,
        question_id=question_id,
        target_url=validated_url[:500],
        domain=domain[:160],
        channel_label=channel_label[:64],
        cited_count=cited_count,
        cited_platforms=cited_platforms,
        fetch_status="ok",
        http_status=http_status,
        fetch_detail=fetch_detail,
        page_title=page_title[:300],
        headings=headings[:15],
        text_excerpt=plain_text[:600],
        structure_signals=structure_signals,
        detected_evidence_types=detected_dims,
        supported_by_approved_facts=supported,
        missing_in_approved_facts=missing,
        recommended_action=recommended_action,
        action_items=action_items,
        research_disclaimer=RESEARCH_DISCLAIMER,
        created_by=current.user_id,
    )
    db.add(row)
    db.flush()

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_monitor.citation_gap_analyzed",
        target_type="geo_citation_gap_analysis",
        target_id=row.id,
        detail={
            "target_url": validated_url,
            "fetch_status": "ok",
            "detected_count": len(detected_dims),
            "supported_count": len(supported),
            "missing_count": len(missing),
            "recommended_action": recommended_action,
        },
    )
    db.commit()
    db.refresh(row)
    return _serialize_gap(row)


def list_citation_gap_analyses(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    question_id: str | None = None,
    recommended_action: str | None = None,
    limit: int = 50,
) -> list[CitationGapItem]:
    project = _get_project(db, current, project_id)
    stmt = (
        select(GeoCitationGapAnalysis)
        .where(
            GeoCitationGapAnalysis.org_id == current.org_id,
            GeoCitationGapAnalysis.project_id == project.id,
        )
        .order_by(GeoCitationGapAnalysis.created_at.desc())
        .limit(max(1, min(100, limit)))
    )
    if question_id:
        stmt = stmt.where(GeoCitationGapAnalysis.question_id == question_id)
    if recommended_action:
        stmt = stmt.where(GeoCitationGapAnalysis.recommended_action == recommended_action)
    rows = list(db.scalars(stmt).all())
    return [_serialize_gap(r) for r in rows]
