"""Deterministic GEO analytics & report aggregation from PostgreSQL observations (A-line).

Strict metric discipline:
- Failed observations are excluded from every denominator and reported separately.
- When valid_count == 0, rate fields return None (never fabricated as 0%).
- Never claims causal attribution or automatic sales ROI.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.models import (
    GeoMonitorBatch,
    GeoObservation,
    GeoProject,
    GeoQuestion,
    KnowledgeSource,
    KnowledgeSourceVersion,
)
from backend.app.core.security import CurrentUser
from backend.app.modules.geo_reports.schemas import (
    BatchTrendItem,
    CitationMapItem,
    MarkdownReportResponse,
    PlatformMetric,
    ReportSummaryResponse,
    SovItem,
)


# Date filters are calendar days in China Standard Time; timestamps are stored in UTC.
CST = timezone(timedelta(hours=8))


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _in_range(dt: datetime, date_from: date | None, date_to: date | None) -> bool:
    day = _utc(dt).astimezone(CST).date()
    return (date_from is None or day >= date_from) and (date_to is None or day <= date_to)


def _pct(num: int, denom: int) -> float | None:
    if denom <= 0:
        return None
    return round((num / denom) * 100, 1)


def _get_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def build_report_summary(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    capture_mode: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> ReportSummaryResponse:
    project = _get_project(db, current, project_id)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="开始日期不能晚于结束日期。")
    batches = db.scalars(
        select(GeoMonitorBatch)
        .where(GeoMonitorBatch.org_id == current.org_id, GeoMonitorBatch.project_id == project.id)
        .order_by(GeoMonitorBatch.created_at.asc())
    ).all()
    if capture_mode:
        batches = [b for b in batches if b.capture_mode == capture_mode]
    if date_from or date_to:
        batches = [b for b in batches if _in_range(b.created_at, date_from, date_to)]

    batch_ids = [b.id for b in batches]
    obs_list: list[GeoObservation] = []
    if batch_ids:
        obs_list = list(
            db.scalars(
                select(GeoObservation)
                .where(
                    GeoObservation.org_id == current.org_id,
                    GeoObservation.batch_id.in_(batch_ids),
                )
                .order_by(GeoObservation.created_at.asc())
            ).all()
        )

    valid_obs = [o for o in obs_list if o.status == "ok"]
    failed_obs = [o for o in obs_list if o.status != "ok"]
    mentions = sum(1 for o in valid_obs if o.mentioned)
    citations = sum(1 for o in valid_obs if o.cited)
    p0_count = sum(1 for o in valid_obs if o.risk_level == "p0")

    # Platform breakdown
    platforms_seen: list[str] = list(dict.fromkeys([o.platform for o in obs_list]))
    platform_breakdown: list[PlatformMetric] = []
    for plat in platforms_seen:
        p_all = [o for o in obs_list if o.platform == plat]
        p_valid = [o for o in p_all if o.status == "ok"]
        p_failed = len(p_all) - len(p_valid)
        p_m = sum(1 for o in p_valid if o.mentioned)
        p_c = sum(1 for o in p_valid if o.cited)
        platform_breakdown.append(
            PlatformMetric(
                platform=plat,
                valid_count=len(p_valid),
                failed_count=p_failed,
                mention_count=p_m,
                citation_count=p_c,
                mention_rate=_pct(p_m, len(p_valid)),
                citation_rate=_pct(p_c, len(p_valid)),
            )
        )

    # AI Citation Source Map
    cite_buckets: dict[tuple[str, str, bool], dict] = {}
    for o in valid_obs:
        for c in o.citations or []:
            if not isinstance(c, dict):
                continue
            domain = str(c.get("domain") or "unknown")
            ch = str(c.get("channel_label") or "其他外部网站")
            is_off = bool(c.get("is_official"))
            key = (ch, domain, is_off)
            if key not in cite_buckets:
                cite_buckets[key] = {"count": 0, "platforms": set()}
            cite_buckets[key]["count"] += 1
            cite_buckets[key]["platforms"].add(o.platform)

    total_cites = sum(v["count"] for v in cite_buckets.values())
    citation_map = [
        CitationMapItem(
            channel=f"{ch} ({domain})",
            domain=domain,
            count=bucket["count"],
            share=round((bucket["count"] / total_cites) * 100, 1) if total_cites else 0.0,
            platforms=sorted(bucket["platforms"]),
            is_official=is_off,
        )
        for (ch, domain, is_off), bucket in sorted(
            cite_buckets.items(), key=lambda kv: kv[1]["count"], reverse=True
        )
    ]

    # Share of Voice (Self vs Competitors)
    sov_list: list[SovItem] = [
        SovItem(
            name=f"{project.brand_name}（我方）",
            count=mentions,
            rate=_pct(mentions, len(valid_obs)),
            is_self=True,
        )
    ]
    for comp in project.competitors or []:
        comp_hits = sum(1 for o in valid_obs if comp in (o.competitors_found or []))
        sov_list.append(
            SovItem(
                name=comp,
                count=comp_hits,
                rate=_pct(comp_hits, len(valid_obs)),
                is_self=False,
            )
        )
    sov_list.sort(key=lambda item: (item.rate is not None, item.rate or 0.0), reverse=True)

    # Batch trends
    obs_by_batch: dict[str, list[GeoObservation]] = {bid: [] for bid in batch_ids}
    for o in obs_list:
        obs_by_batch.setdefault(o.batch_id, []).append(o)

    batch_trends: list[BatchTrendItem] = []
    for b in batches[-12:]:
        b_obs = obs_by_batch.get(b.id, [])
        b_valid = [o for o in b_obs if o.status == "ok"]
        b_failed = len(b_obs) - len(b_valid)
        b_m = sum(1 for o in b_valid if o.mentioned)
        b_c = sum(1 for o in b_valid if o.cited)
        b_p0 = sum(1 for o in b_valid if o.risk_level == "p0")
        batch_trends.append(
            BatchTrendItem(
                id=b.id,
                capture_mode=b.capture_mode,
                created_at=b.created_at.isoformat(),
                total_count=len(b_obs),
                valid_count=len(b_valid),
                failed_count=b_failed,
                mention_rate=_pct(b_m, len(b_valid)),
                citation_rate=_pct(b_c, len(b_valid)),
                p0_count=b_p0,
            )
        )

    note = (
        "所有指标均由 PostgreSQL 原始监测证据确定性计算；失败样本已剔除分母，缺失值显示“—”。咨询与成交归因仅支持机构 CRM 手工回填，不自动伪造。"
        if obs_list
        else (
            "所选时间范围内没有监测批次。"
            if date_from or date_to
            else "当前项目尚无真实监测批次；请先到「问题监测」发起在线探测或导入 C 端真实回答。"
        )
    )

    return ReportSummaryResponse(
        project_id=project.id,
        total_observations=len(obs_list),
        valid_observations=len(valid_obs),
        failed_observations=len(failed_obs),
        mention_rate=_pct(mentions, len(valid_obs)),
        citation_rate=_pct(citations, len(valid_obs)),
        p0_misstatement_count=p0_count,
        platform_breakdown=platform_breakdown,
        citation_map=citation_map,
        sov_list=sov_list,
        batch_trends=batch_trends,
        note=note,
    )


def export_markdown_report(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    capture_mode: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> MarkdownReportResponse:
    project = _get_project(db, current, project_id)
    summary = build_report_summary(
        db, current, project_id, capture_mode=capture_mode, date_from=date_from, date_to=date_to
    )

    questions = {
        q.id: q.text
        for q in db.scalars(
            select(GeoQuestion).where(GeoQuestion.org_id == current.org_id, GeoQuestion.project_id == project.id)
        ).all()
    }
    # Evidence must follow the same track and date filters as the numbers above.
    p0_rows = [
        o
        for o in db.scalars(
            select(GeoObservation)
            .where(
                GeoObservation.org_id == current.org_id,
                GeoObservation.risk_level == "p0",
                GeoObservation.question_id.in_(list(questions.keys()) or ["__none__"]),
            )
            .order_by(GeoObservation.created_at.desc())
        ).all()
        if (not capture_mode or o.capture_mode == capture_mode) and _in_range(o.created_at, date_from, date_to)
    ][:10]

    fmt = lambda v: "—" if v is None else f"{v}%"
    lines = [
        f"# {project.name} · 医美 AI 认知与可见性体检报告",
        "",
        f"- 所在城市 / 院区：{project.city or '未填'} / {project.clinic_name or project.brand_name}",
        f"- 采集口径：{capture_mode or '全部轨道（官方 API + C 端人工，详见批次表）'}",
        f"- 统计区间：{date_from or '最早'} 至 {date_to or '最新'}（北京时间）",
        f"- 有效样本 / 全部样本：{summary.valid_observations} / {summary.total_observations}（失败 {summary.failed_observations} 条已剔除分母）",
        f"- 品牌提及率：**{fmt(summary.mention_rate)}** ｜ 来源引用率：**{fmt(summary.citation_rate)}** ｜ P0 疑似误述：**{summary.p0_misstatement_count} 条**",
        "",
        "## 一、各平台可见性对比",
        *(
            [
                f"- {p.platform}：有效 {p.valid_count} 条（失败 {p.failed_count} 条）｜ 提及率 {fmt(p.mention_rate)} ｜ 引用率 {fmt(p.citation_rate)}"
                for p in summary.platform_breakdown
            ]
            or ["- 暂无监测样本"]
        ),
        "",
        "## 二、AI 引用信源地图（投放渠道参考）",
        *(
            [f"- {c.channel}：占比 {c.share}%（出现 {c.count} 次，平台：{' / '.join(c.platforms)}）" for c in summary.citation_map]
            or ["- 暂无外部引用链接记录"]
        ),
        "",
        "## 三、同题集竞品可见性对照（SOV）",
        *(
            [f"- {s.name}：{fmt(s.rate)}（提及 {s.count} 次）" for s in summary.sov_list]
            or ["- 暂无竞品对照样本"]
        ),
        "",
        "## 四、P0 高危误述证据摘录",
        *(
            [
                f"### [{o.platform} · {o.capture_mode}] {questions.get(o.question_id, o.question_id)}\n> {o.answer_text}\n\n诊断：{o.inaccurate_reason}\n"
                for o in p0_rows
            ]
            or ["- 当前未检出 P0 高危误述记录。"]
        ),
        "",
        "## 五、归因与统计边界",
        summary.note,
    ]
    return MarkdownReportResponse(
        filename=f"{project.brand_name}-医美GEO体检报告.md",
        content_md="\n".join(lines),
    )


def build_diagnosis(db: Session, current: CurrentUser, project_id: str, *, batch_id: str | None = None) -> dict:
    """Rule-based findings from stored monitoring evidence. No model call, nothing invented."""
    project = _get_project(db, current, project_id)
    batch = None
    if batch_id:
        batch = db.scalar(
            select(GeoMonitorBatch).where(
                GeoMonitorBatch.id == batch_id,
                GeoMonitorBatch.org_id == current.org_id,
                GeoMonitorBatch.project_id == project.id,
            )
        )
        if batch is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应诊断批次。")

    questions = db.scalars(
        select(GeoQuestion).where(GeoQuestion.org_id == current.org_id, GeoQuestion.project_id == project.id)
    ).all()
    q_text = {q.id: q.text for q in questions}
    active_questions = sum(1 for q in questions if q.is_active)

    batch_ids = (
        [batch.id]
        if batch
        else list(
            db.scalars(
                select(GeoMonitorBatch.id).where(
                    GeoMonitorBatch.org_id == current.org_id, GeoMonitorBatch.project_id == project.id
                )
            ).all()
        )
    )
    observations = (
        list(
            db.scalars(
                select(GeoObservation).where(
                    GeoObservation.org_id == current.org_id, GeoObservation.batch_id.in_(batch_ids)
                )
            ).all()
        )
        if batch_ids
        else []
    )
    valid = [o for o in observations if o.status == "ok"]
    failed = len(observations) - len(valid)
    mentions = sum(1 for o in valid if o.mentioned)
    cited = sum(1 for o in valid if o.cited)
    p0 = [o for o in valid if o.risk_level == "p0"]

    now = datetime.now(timezone.utc)
    versions = db.execute(
        select(KnowledgeSourceVersion.source_id, KnowledgeSourceVersion.expires_at)
        .join(KnowledgeSource, KnowledgeSource.id == KnowledgeSourceVersion.source_id)
        .where(
            KnowledgeSource.org_id == current.org_id,
            KnowledgeSource.project_id == project.id,
            KnowledgeSource.is_archived.is_(False),
            KnowledgeSourceVersion.status == "approved",
        )
    ).all()
    fact_count = len({sid for sid, expires in versions if expires is None or _utc(expires) >= now})

    issues: list[dict] = []

    def add(code: str, severity: str, title: str, evidence: str, suggestion: str, action: str, ids=()):
        issues.append(
            {
                "code": code,
                "severity": severity,
                "title": title,
                "evidence": evidence,
                "suggestion": suggestion,
                "action": action,
                "question_ids": list(ids),
            }
        )

    if fact_count == 0:
        add("no_facts", "high", "没有可用的权威事实", "已审核且未过期的事实资料为 0 份。",
            "先在权威事实库录入并审核机构资质、医师与设备资料，否则无法生成内容。", "knowledge")
    if active_questions == 0:
        add("no_questions", "high", "没有监测问题", "启用中的监测问题为 0 个。",
            "添加求美者常问的问题后再发起诊断。", "monitor")
    elif not valid:
        add("no_samples", "high", "还没有有效的诊断样本", f"有效回答 0 条，失败 {failed} 条。",
            "配置至少一个 AI 平台的 API Key 后发起诊断，或手工导入 App 端回答。", "diagnose")

    if p0:
        add("p0_misstatement", "high", "AI 回答中有高危误述", f"{len(p0)} 条回答被标记为 P0。",
            "核对原文后，围绕对应问题发布带资质依据的更正内容。", "monitor",
            dict.fromkeys(o.question_id for o in p0))

    if valid:
        rate = _pct(mentions, len(valid))
        if rate < 60:
            add("low_mention", "high" if rate < 30 else "medium", "品牌提及率偏低",
                f"{len(valid)} 条有效回答中提及 {mentions} 条（{rate}%）。",
                "针对未提及的问题发布结构化、可引用的事实内容。", "optimize")

        hit = {o.question_id for o in valid if o.mentioned}
        missed = [qid for qid in dict.fromkeys(o.question_id for o in valid) if qid not in hit]
        if missed:
            sample = "；".join(q_text.get(qid, qid) for qid in missed[:3])
            add("missed_questions", "medium", f"{len(missed)} 个问题从未提及本品牌", f"例如：{sample}",
                "为这些问题逐个创建优化任务。", "optimize", missed)

        by_platform: dict[str, list[GeoObservation]] = {}
        for o in valid:
            by_platform.setdefault(o.platform, []).append(o)
        silent = [name for name, rows in by_platform.items() if not any(o.mentioned for o in rows)]
        if silent and mentions:
            add("silent_platform", "medium", "部分平台完全没有提及", "、".join(silent) + " 的回答中没有出现本品牌。",
                "查看这些平台引用的来源，优先在同类渠道发布内容。", "reports")

        if not project.official_domains:
            add("no_official_domain", "low", "未登记官方网站域名", "无法判断 AI 是否引用了官网。",
                "在院区资料中补充官方域名。", "projects")
        elif cited == 0:
            add("official_never_cited", "medium", "官网从未被引用", f"{len(valid)} 条有效回答中官网引用为 0。",
                "在官网发布可被引用的资质与项目页面。", "optimize")

        ahead = []
        for name in project.competitors or []:
            hits = sum(1 for o in valid if name in (o.competitors_found or []))
            if hits > mentions:
                ahead.append(f"{name}（{hits} 次）")
        if ahead:
            add("competitor_ahead", "medium", "竞品出现次数高于本品牌", f"本品牌 {mentions} 次；" + "、".join(ahead),
                "对比竞品被提及的问题，补齐对应内容。", "reports")

    if failed and valid:
        add("failed_samples", "low", "部分样本采集失败", f"{failed} 条失败，已从比例分母中剔除。",
            "在问题监测中重试失败样本。", "monitor")

    platforms = []
    for name in dict.fromkeys(o.platform for o in observations):
        rows = [o for o in valid if o.platform == name]
        hits = sum(1 for o in rows if o.mentioned)
        platforms.append(
            {"platform": name, "valid_count": len(rows), "mention_count": hits, "mention_rate": _pct(hits, len(rows))}
        )

    order = {"high": 0, "medium": 1, "low": 2}
    issues.sort(key=lambda i: order[i["severity"]])
    return {
        "basis": "rule_based",
        "project_id": project.id,
        "batch_id": batch.id if batch else None,
        "valid_count": len(valid),
        "failed_count": failed,
        "mention_count": mentions,
        "mention_rate": _pct(mentions, len(valid)),
        "citation_rate": _pct(cited, len(valid)),
        "p0_count": len(p0),
        "approved_fact_count": fact_count,
        "question_count": active_questions,
        "platforms": platforms,
        "issues": issues,
    }
