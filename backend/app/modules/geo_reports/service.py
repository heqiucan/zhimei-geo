"""Deterministic GEO analytics & report aggregation from PostgreSQL observations (A-line).

Strict metric discipline:
- Failed observations are excluded from every denominator and reported separately.
- When valid_count == 0, rate fields return None (never fabricated as 0%).
- Never claims causal attribution or automatic sales ROI.
"""
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.models import GeoMonitorBatch, GeoObservation, GeoProject, GeoQuestion
from backend.app.core.security import CurrentUser
from backend.app.modules.geo_reports.schemas import (
    BatchTrendItem,
    CitationMapItem,
    MarkdownReportResponse,
    PlatformMetric,
    ReportSummaryResponse,
    SovItem,
)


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
) -> ReportSummaryResponse:
    project = _get_project(db, current, project_id)
    batches = db.scalars(
        select(GeoMonitorBatch)
        .where(GeoMonitorBatch.org_id == current.org_id, GeoMonitorBatch.project_id == project.id)
        .order_by(GeoMonitorBatch.created_at.asc())
    ).all()
    if capture_mode:
        batches = [b for b in batches if b.capture_mode == capture_mode]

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
        else "当前项目尚无真实监测批次；请先到「问题监测」发起在线探测或导入 C 端真实回答。"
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
    db: Session, current: CurrentUser, project_id: str, *, capture_mode: str | None = None
) -> MarkdownReportResponse:
    project = _get_project(db, current, project_id)
    summary = build_report_summary(db, current, project_id, capture_mode=capture_mode)

    questions = {
        q.id: q.text
        for q in db.scalars(
            select(GeoQuestion).where(GeoQuestion.org_id == current.org_id, GeoQuestion.project_id == project.id)
        ).all()
    }
    p0_rows = db.scalars(
        select(GeoObservation)
        .where(
            GeoObservation.org_id == current.org_id,
            GeoObservation.risk_level == "p0",
            GeoObservation.question_id.in_(list(questions.keys()) or ["__none__"]),
        )
        .order_by(GeoObservation.created_at.desc())
        .limit(10)
    ).all()

    fmt = lambda v: "—" if v is None else f"{v}%"
    lines = [
        f"# {project.name} · 医美 AI 认知与可见性体检报告",
        "",
        f"- 所在城市 / 院区：{project.city or '未填'} / {project.clinic_name or project.brand_name}",
        f"- 采集口径：{capture_mode or '全部轨道（官方 API + C 端人工，详见批次表）'}",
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
