"""Multi-dimensional Brand Visibility Overview aggregation service (A-line owned).

Supports server-side filtering by days (7 | 30 | 90) + service_line + intent + platform + pool.
Kept cleanly inside A-line's geo_monitor module so B-line's geo_projects CRUD router stays untouched.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoMonitorBatch,
    GeoObservation,
    GeoProject,
    GeoQuestion,
    KnowledgeSource,
    KnowledgeSourceVersion,
)
from backend.app.core.security import CurrentUser
from backend.app.modules.geo_monitor.evidence_service import serialize_observation
from backend.app.modules.geo_monitor.schemas import (
    IntentFacetItem,
    MonitorOverviewBatchTrend,
    MonitorOverviewResponse,
    NamedCountItem,
    ServiceLineFacetItem,
)

DEFAULT_PLATFORMS = ("DeepSeek", "智谱清言", "豆包", "Kimi", "千问", "元宝")


def _get_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def _pct(num: int, denom: int) -> float | None:
    if denom <= 0:
        return None
    return round((num / denom) * 100, 1)


def _count_approved_unexpired_facts(db: Session, org_id: str, project_id: str) -> int:
    source_ids = list(
        db.scalars(
            select(KnowledgeSource.id).where(
                KnowledgeSource.org_id == org_id,
                KnowledgeSource.project_id == project_id,
                KnowledgeSource.is_archived.is_(False),
            )
        ).all()
    )
    if not source_ids:
        return 0
    versions = list(
        db.scalars(
            select(KnowledgeSourceVersion)
            .where(
                KnowledgeSourceVersion.org_id == org_id,
                KnowledgeSourceVersion.source_id.in_(source_ids),
                KnowledgeSourceVersion.status == "approved",
            )
            .order_by(KnowledgeSourceVersion.version.desc())
        ).all()
    )
    now = utc_now()
    seen: set[str] = set()
    valid_count = 0
    for v in versions:
        if v.source_id in seen:
            continue
        seen.add(v.source_id)
        if v.expires_at is not None:
            exp = v.expires_at.replace(tzinfo=timezone.utc) if v.expires_at.tzinfo is None else v.expires_at
            if exp <= now:
                continue
        valid_count += 1
    return valid_count


def build_monitor_overview(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    days: int = 30,
    service_line: str | None = None,
    intent: str | None = None,
    platform: str | None = None,
    pool: str | None = None,
) -> MonitorOverviewResponse:
    project = _get_project(db, current, project_id)
    org_id = current.org_id
    days = days if days in (7, 30, 90) else 30
    cutoff = utc_now() - timedelta(days=days)

    # 1. Dynamic service_line -> intent facets across all active canonical questions
    sl_intent_rows = db.execute(
        select(GeoQuestion.service_line, GeoQuestion.intent, func.count(GeoQuestion.id))
        .where(
            GeoQuestion.org_id == org_id,
            GeoQuestion.project_id == project.id,
            GeoQuestion.is_active.is_(True),
            GeoQuestion.is_canonical.is_(True),
        )
        .group_by(GeoQuestion.service_line, GeoQuestion.intent)
    ).all()
    sl_map: dict[str, dict[str, int]] = defaultdict(dict)
    intent_totals: dict[str, int] = defaultdict(int)
    for sl, iname, cnt in sl_intent_rows:
        sl_key = str(sl or "综合医美")
        in_key = str(iname or "品类与城市找院")
        c = int(cnt)
        sl_map[sl_key][in_key] = sl_map[sl_key].get(in_key, 0) + c
        intent_totals[in_key] += c

    available_service_lines = [
        ServiceLineFacetItem(
            name=sl_name,
            count=sum(intents_dict.values()),
            intents=[
                IntentFacetItem(name=in_name, count=icnt)
                for in_name, icnt in sorted(intents_dict.items(), key=lambda kv: (-kv[1], kv[0]))
            ],
        )
        for sl_name, intents_dict in sorted(sl_map.items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))
    ]
    available_intents = [
        NamedCountItem(name=in_name, count=icnt)
        for in_name, icnt in sorted(intent_totals.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    # 2. Scoped questions matching service_line + intent + pool
    q_stmt = select(GeoQuestion).where(
        GeoQuestion.org_id == org_id,
        GeoQuestion.project_id == project.id,
    )
    if service_line:
        q_stmt = q_stmt.where(GeoQuestion.service_line == service_line)
    if intent:
        q_stmt = q_stmt.where(GeoQuestion.intent == intent)
    if pool in ("benchmark", "active", "candidate"):
        q_stmt = q_stmt.where(GeoQuestion.pool == pool)

    all_matching_qs = list(db.scalars(q_stmt).all())
    active_canonical_count = sum(1 for q in all_matching_qs if q.is_active and q.is_canonical)
    q_map = {q.id: q for q in all_matching_qs}

    approved_fact_count = _count_approved_unexpired_facts(db, org_id, project.id)

    if not q_map:
        return MonitorOverviewResponse(
            days=days,
            service_line=service_line or "",
            intent=intent or "",
            platform=platform or "",
            pool=pool or "",
            question_count=active_canonical_count,
            approved_fact_count=approved_fact_count,
            available_service_lines=available_service_lines,
            available_intents=available_intents,
            available_platforms=list(DEFAULT_PLATFORMS),
            batch_trends=[],
            observations=[],
        )

    # 3. Fetch observations in time window for scoped questions
    obs_stmt = (
        select(GeoObservation)
        .where(
            GeoObservation.org_id == org_id,
            GeoObservation.question_id.in_(list(q_map.keys())),
            GeoObservation.created_at >= cutoff,
        )
        .order_by(GeoObservation.created_at.asc())
    )
    scoped_all_platform_obs = list(db.scalars(obs_stmt).all())

    seen_plats = list(DEFAULT_PLATFORMS)
    for o in scoped_all_platform_obs:
        if o.platform and o.platform not in seen_plats:
            seen_plats.append(o.platform)

    # Apply optional platform filter for KPIs; keep all-platform observations if platform == ""
    clean_platform = (platform or "").strip()
    if clean_platform and clean_platform != "全平台":
        kpi_obs = [o for o in scoped_all_platform_obs if o.platform == clean_platform]
    else:
        kpi_obs = scoped_all_platform_obs

    valid_obs = [o for o in kpi_obs if o.status == "ok"]
    failed_obs = [o for o in kpi_obs if o.status != "ok"]
    valid_cnt = len(valid_obs)

    mentions = sum(1 for o in valid_obs if o.mentioned)
    citations = sum(1 for o in valid_obs if o.cited)
    official_cites = sum(
        1
        for o in valid_obs
        if o.official_cited or any(isinstance(c, dict) and bool(c.get("is_official")) for c in (o.citations or []))
    )
    third_party_cites = sum(
        1
        for o in valid_obs
        if any(isinstance(c, dict) and not bool(c.get("is_official")) for c in (o.citations or []))
    )
    p0_count = sum(1 for o in valid_obs if o.risk_level == "p0")

    # 4. Build chronological batch_trends scoped to current service_line + intent + days
    batch_ids = list({o.batch_id for o in scoped_all_platform_obs})
    batch_map: dict[str, GeoMonitorBatch] = {}
    if batch_ids:
        for b in db.scalars(
            select(GeoMonitorBatch)
            .where(
                GeoMonitorBatch.org_id == org_id,
                GeoMonitorBatch.project_id == project.id,
                GeoMonitorBatch.id.in_(batch_ids),
            )
            .order_by(GeoMonitorBatch.created_at.asc())
        ).all():
            batch_map[b.id] = b

    obs_by_batch: dict[str, list[GeoObservation]] = defaultdict(list)
    for o in kpi_obs:
        obs_by_batch[o.batch_id].append(o)

    ordered_bids = sorted(
        obs_by_batch.keys(),
        key=lambda bid: (batch_map[bid].created_at if bid in batch_map else obs_by_batch[bid][0].created_at),
    )
    batch_trends: list[MonitorOverviewBatchTrend] = []
    for bid in ordered_bids:
        b_obs = obs_by_batch[bid]
        b_valid = [o for o in b_obs if o.status == "ok"]
        b_failed = len(b_obs) - len(b_valid)
        b_obj = batch_map.get(bid)
        created_dt = b_obj.created_at if b_obj else b_obs[0].created_at
        batch_trends.append(
            MonitorOverviewBatchTrend(
                id=bid,
                capture_mode=b_obj.capture_mode if b_obj else "api_auto",
                created_at=created_dt.isoformat(),
                valid_count=len(b_valid),
                failed_count=b_failed,
                mention_rate=_pct(sum(1 for o in b_valid if o.mentioned), len(b_valid)),
                citation_rate=_pct(sum(1 for o in b_valid if o.cited), len(b_valid)),
                p0_count=sum(1 for o in b_valid if o.risk_level == "p0"),
            )
        )

    # Return scoped observations (capped cleanly at newest 2000 for frontend trend & competitor charts)
    serialized_obs = [serialize_observation(o, q_map) for o in scoped_all_platform_obs[-2000:]]

    return MonitorOverviewResponse(
        days=days,
        service_line=service_line or "",
        intent=intent or "",
        platform=clean_platform,
        pool=pool or "",
        question_count=active_canonical_count,
        valid_sample_count=valid_cnt,
        failed_sample_count=len(failed_obs),
        mention_rate=_pct(mentions, valid_cnt),
        citation_rate=_pct(citations, valid_cnt),
        official_citation_rate=_pct(official_cites, valid_cnt),
        third_party_citation_rate=_pct(third_party_cites, valid_cnt),
        p0_count=p0_count,
        approved_fact_count=approved_fact_count,
        available_service_lines=available_service_lines,
        available_intents=available_intents,
        available_platforms=seen_plats,
        batch_trends=batch_trends,
        observations=serialized_obs,
    )
