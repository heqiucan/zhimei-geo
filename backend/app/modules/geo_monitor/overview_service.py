"""Multi-dimensional Brand Visibility Overview aggregation service (A-line owned).

Batch 1 Data Trust upgrades:
- Single backend source of truth: supports days + service_line + intent + platform + pool + analysis_version.
- Cross-section denominator: deduplicates to latest valid observation per (question_id, platform) pair
  so repeatedly probing one question cannot skew visibility metrics.
- Exposes 5 transparent core metrics + mutually exclusive citation split + provider vs inline citation split
  + separated explicit recommendation rank vs mention-volume rank + sampling coverage & failure rate.
- Reuses unified active approved fact query (`knowledge/fact_queries.py`).
- Joins `GeoQuestion` directly instead of building giant SQL `IN (...)` clauses.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoMonitorBatch,
    GeoObservation,
    GeoObservationAnalysis,
    GeoProject,
    GeoQuestion,
)
from backend.app.core.security import CurrentUser
from backend.app.infra.probes.parser import LEGACY_ANALYSIS_VERSION
from backend.app.modules.geo_monitor.evidence_service import serialize_observation
from backend.app.modules.geo_monitor.schemas import (
    IntentFacetItem,
    MonitorOverviewBatchTrend,
    MonitorOverviewPlatformMetric,
    MonitorOverviewResponse,
    NamedCountItem,
    ServiceLineFacetItem,
)
from backend.app.modules.knowledge.fact_queries import count_active_approved_facts

DEFAULT_PLATFORMS = ("DeepSeek", "智谱清言", "豆包", "Kimi", "千问", "元宝")
OVERVIEW_METRIC_VERSION = "overview_snapshot_v2"


def _get_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def data_fingerprint(db: Session, org_id: str, project_id: str) -> tuple:
    """Cheap summary of everything the overview reads; changes whenever the dashboard could change."""
    obs = db.execute(
        select(func.count(GeoObservation.id), func.max(GeoObservation.created_at))
        .join(GeoQuestion, GeoObservation.question_id == GeoQuestion.id)
        .where(GeoObservation.org_id == org_id, GeoQuestion.project_id == project_id)
    ).one()
    ana = db.execute(
        select(
            func.count(GeoObservationAnalysis.id),
            func.max(GeoObservationAnalysis.created_at),
            func.max(GeoObservationAnalysis.reviewed_at),  # human review edits a row in place
        ).where(
            GeoObservationAnalysis.org_id == org_id, GeoObservationAnalysis.project_id == project_id
        )
    ).one()
    qs = db.execute(
        select(func.count(GeoQuestion.id), func.max(GeoQuestion.updated_at)).where(
            GeoQuestion.org_id == org_id, GeoQuestion.project_id == project_id
        )
    ).one()
    return tuple(obs) + tuple(ana) + tuple(qs)


def _pct(num: int, denom: int) -> float | None:
    if denom <= 0:
        return None
    return round((num / denom) * 100, 1)


def _is_demo_project(project: GeoProject) -> bool:
    if get_settings().app_env == "share_preview":
        return True
    blob = f"{project.clinic_name or ''} {project.brand_name or ''}"
    return "虚构" in blob or "演示" in blob


def _effective_obs_view(obs: GeoObservation, overlay: GeoObservationAnalysis | None) -> dict:
    """Resolve effective metrics for one observation using either legacy/inline row or a versioned analysis overlay."""
    if overlay is not None:
        citations = list(overlay.citations or [])
        has_off = bool(overlay.official_cited) or any(
            isinstance(c, dict) and bool(c.get("is_official")) for c in citations
        )
        has_tp = bool(overlay.third_party_cited) or any(
            isinstance(c, dict) and not bool(c.get("is_official")) for c in citations
        )
        return {
            "id": obs.id,
            "batch_id": obs.batch_id,
            "question_id": obs.question_id,
            "platform": obs.platform,
            "status": obs.status,
            "mentioned": bool(overlay.mentioned),
            "mention_status": overlay.mention_status,
            "cited": bool(overlay.cited),
            "official_cited": has_off,
            "third_party_cited": has_tp,
            "provider_cited": bool(overlay.provider_cited),
            "inline_url_cited": bool(overlay.inline_url_cited),
            "brand_rank": overlay.brand_rank,
            "competitors_found": list(overlay.competitors_found or []),
            "risk_level": overlay.risk_level,
            "human_review_status": overlay.human_review_status,
            "created_at": obs.created_at,
        }

    citations = list(obs.citations or [])
    raw = obs.raw_payload if isinstance(obs.raw_payload, dict) else {}
    has_off = bool(obs.official_cited) or any(
        isinstance(c, dict) and bool(c.get("is_official")) for c in citations
    )
    has_tp = any(isinstance(c, dict) and not bool(c.get("is_official")) for c in citations)
    provider_cited = (
        bool(raw["provider_cited"])
        if "provider_cited" in raw
        else any(isinstance(c, dict) and c.get("source_type") == "provider_native" for c in citations)
    )
    inline_url_cited = (
        bool(raw["inline_url_cited"])
        if "inline_url_cited" in raw
        else any(
            isinstance(c, dict) and c.get("source_type") != "provider_native" for c in citations
        )
    )
    mention_status = str(raw.get("mention_status") or ("matched" if obs.mentioned else "not_mentioned"))
    return {
        "id": obs.id,
        "batch_id": obs.batch_id,
        "question_id": obs.question_id,
        "platform": obs.platform,
        "status": obs.status,
        "mentioned": bool(obs.mentioned),
        "mention_status": mention_status,
        "cited": bool(obs.cited),
        "official_cited": has_off,
        "third_party_cited": has_tp,
        "provider_cited": provider_cited,
        "inline_url_cited": inline_url_cited,
        "brand_rank": obs.brand_rank,
        "competitors_found": list(obs.competitors_found or []),
        "risk_level": obs.risk_level,
        "human_review_status": "none",
        "created_at": obs.created_at,
    }


def _apply_overlay_to_serialized_obs(item, overlay: GeoObservationAnalysis | None):
    if overlay is None:
        return item
    return item.model_copy(
        update={
            "mentioned": bool(overlay.mentioned),
            "cited": bool(overlay.cited),
            "official_cited": bool(overlay.official_cited),
            "third_party_cited": bool(overlay.third_party_cited),
            "brand_rank": overlay.brand_rank,
            "competitors_found": list(overlay.competitors_found or []),
            "competitor_ranks": dict(overlay.competitor_ranks or {}),
            "risk_level": overlay.risk_level,
            "inaccurate_flag": bool(overlay.inaccurate_flag),
            "inaccurate_reason": overlay.inaccurate_reason,
            "matched_fact_ids": list(overlay.matched_fact_ids or []),
        }
    )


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
    analysis_version: str | None = None,
    reanalyze_run_id: str | None = None,
) -> MonitorOverviewResponse:
    project = _get_project(db, current, project_id)
    org_id = current.org_id
    days = days if days in (7, 30, 90) else 30
    cutoff = utc_now() - timedelta(days=days)
    is_demo = _is_demo_project(project)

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

    # Discover available versioned analysis sets for this project
    stored_versions = list(
        db.scalars(
            select(GeoObservationAnalysis.analysis_version)
            .where(
                GeoObservationAnalysis.org_id == org_id,
                GeoObservationAnalysis.project_id == project.id,
            )
            .distinct()
        ).all()
    )
    available_versions = list(dict.fromkeys([LEGACY_ANALYSIS_VERSION, *sorted(stored_versions)]))

    # 2. Scoped questions matching service_line + intent + pool
    q_filters = [
        GeoQuestion.org_id == org_id,
        GeoQuestion.project_id == project.id,
    ]
    if service_line:
        q_filters.append(GeoQuestion.service_line == service_line)
    if intent:
        q_filters.append(GeoQuestion.intent == intent)
    if pool in ("benchmark", "active", "candidate"):
        q_filters.append(GeoQuestion.pool == pool)

    all_matching_qs = list(db.scalars(select(GeoQuestion).where(*q_filters)).all())
    active_canonical_count = sum(1 for q in all_matching_qs if q.is_active and q.is_canonical)
    q_map = {q.id: q for q in all_matching_qs}
    approved_fact_count = count_active_approved_facts(db, org_id=org_id, project_id=project.id)

    clean_platform = (platform or "").strip()
    is_single_platform = bool(clean_platform and clean_platform != "全平台")
    expected_pairs = active_canonical_count * (1 if is_single_platform else len(DEFAULT_PLATFORMS))

    if not q_map:
        return MonitorOverviewResponse(
            days=days,
            service_line=service_line or "",
            intent=intent or "",
            platform=clean_platform,
            pool=pool or "",
            metric_version=OVERVIEW_METRIC_VERSION,
            analysis_version=analysis_version or LEGACY_ANALYSIS_VERSION,
            reanalyze_run_id=reanalyze_run_id or "",
            available_analysis_versions=available_versions,
            is_demo_project=is_demo,
            question_count=active_canonical_count,
            expected_pair_count=expected_pairs,
            missing_platforms=list(DEFAULT_PLATFORMS),
            approved_fact_count=approved_fact_count,
            available_service_lines=available_service_lines,
            available_intents=available_intents,
            available_platforms=list(DEFAULT_PLATFORMS),
            platform_metrics=[
                MonitorOverviewPlatformMetric(platform=p) for p in DEFAULT_PLATFORMS
            ],
            batch_trends=[],
            observations=[],
        )

    # 3. Fetch observations via JOIN GeoQuestion (eliminates giant IN-clause, P2-20)
    obs_stmt = (
        select(GeoObservation)
        .join(GeoQuestion, GeoQuestion.id == GeoObservation.question_id)
        .where(
            *q_filters,
            GeoObservation.org_id == org_id,
            GeoObservation.created_at >= cutoff,
        )
        .order_by(GeoObservation.created_at.asc())
    )
    scoped_all_platform_obs = list(db.scalars(obs_stmt).all())

    # Resolve optional versioned analysis overlay (never mixes partial runs!)
    requested_version = (analysis_version or "").strip()
    effective_version = LEGACY_ANALYSIS_VERSION
    effective_run_id = (reanalyze_run_id or "").strip()
    overlay_map: dict[str, GeoObservationAnalysis] = {}

    if effective_run_id:
        run_rows = list(
            db.scalars(
                select(GeoObservationAnalysis).where(
                    GeoObservationAnalysis.org_id == org_id,
                    GeoObservationAnalysis.project_id == project.id,
                    GeoObservationAnalysis.reanalyze_run_id == effective_run_id,
                )
            ).all()
        )
        if run_rows:
            effective_version = run_rows[0].analysis_version
            overlay_map = {r.observation_id: r for r in run_rows}
    elif requested_version and requested_version != LEGACY_ANALYSIS_VERSION:
        latest_run_id = db.scalar(
            select(GeoObservationAnalysis.reanalyze_run_id)
            .where(
                GeoObservationAnalysis.org_id == org_id,
                GeoObservationAnalysis.project_id == project.id,
                GeoObservationAnalysis.analysis_version == requested_version,
            )
            .order_by(GeoObservationAnalysis.created_at.desc())
            .limit(1)
        )
        if latest_run_id is not None:
            effective_run_id = latest_run_id
            effective_version = requested_version
            run_rows = list(
                db.scalars(
                    select(GeoObservationAnalysis).where(
                        GeoObservationAnalysis.org_id == org_id,
                        GeoObservationAnalysis.project_id == project.id,
                        GeoObservationAnalysis.analysis_version == requested_version,
                        GeoObservationAnalysis.reanalyze_run_id == latest_run_id,
                    )
                ).all()
            )
            overlay_map = {r.observation_id: r for r in run_rows}

    seen_plats = list(DEFAULT_PLATFORMS)
    for o in scoped_all_platform_obs:
        if o.platform and o.platform not in seen_plats:
            seen_plats.append(o.platform)

    if is_single_platform:
        kpi_obs = [o for o in scoped_all_platform_obs if o.platform == clean_platform]
    else:
        kpi_obs = scoped_all_platform_obs

    valid_obs = [o for o in kpi_obs if o.status == "ok"]
    failed_obs = [o for o in kpi_obs if o.status != "ok"]
    valid_cnt = len(valid_obs)
    failed_cnt = len(failed_obs)
    failure_rate = _pct(failed_cnt, valid_cnt + failed_cnt)

    # 4. Build snapshot cross-section: latest valid observation per (question_id, platform)
    # Prevents probing 1 question 10 times from distorting visibility metrics (P1-04).
    snapshot_by_pair: dict[tuple[str, str], dict] = {}
    for o in valid_obs:
        view = _effective_obs_view(o, overlay_map.get(o.id))
        snapshot_by_pair[(o.question_id, o.platform)] = view

    snapshot_items = list(snapshot_by_pair.values())
    snap_cnt = len(snapshot_items)

    observed_valid_plats = {item["platform"] for item in snapshot_items}
    missing_platforms = (
        ([clean_platform] if clean_platform not in observed_valid_plats else [])
        if is_single_platform
        else [p for p in DEFAULT_PLATFORMS if p not in observed_valid_plats]
    )
    coverage_rate = (
        min(100.0, _pct(snap_cnt, expected_pairs) or 0.0) if expected_pairs > 0 else None
    )

    # 4b. Compute per-platform snapshot breakdown across ALL platforms (so platform bar chart stays complete even when one platform is selected)
    all_plat_snapshot: dict[str, dict[str, dict]] = defaultdict(dict)
    all_plat_valid_counts: dict[str, int] = defaultdict(int)
    all_plat_failed_counts: dict[str, int] = defaultdict(int)
    for o in scoped_all_platform_obs:
        pname = o.platform or ""
        if not pname:
            continue
        if o.status == "ok":
            all_plat_valid_counts[pname] += 1
            all_plat_snapshot[pname][o.question_id] = _effective_obs_view(o, overlay_map.get(o.id))
        else:
            all_plat_failed_counts[pname] += 1

    platform_metrics: list[MonitorOverviewPlatformMetric] = []
    for pname in seen_plats:
        p_snaps = list(all_plat_snapshot.get(pname, {}).values())
        p_snap_cnt = len(p_snaps)
        platform_metrics.append(
            MonitorOverviewPlatformMetric(
                platform=pname,
                snapshot_pair_count=p_snap_cnt,
                valid_count=all_plat_valid_counts.get(pname, 0),
                failed_count=all_plat_failed_counts.get(pname, 0),
                mention_rate=_pct(sum(1 for x in p_snaps if x["mentioned"]), p_snap_cnt),
                citation_rate=_pct(sum(1 for x in p_snaps if x["cited"]), p_snap_cnt),
                official_citation_rate=_pct(
                    sum(1 for x in p_snaps if x["official_cited"]), p_snap_cnt
                ),
            )
        )

    # 5. Compute the 5 transparent core metrics strictly over snapshot_items
    mentions = sum(1 for item in snapshot_items if item["mentioned"])
    ambiguous_mentions = sum(1 for item in snapshot_items if item["mention_status"] == "ambiguous")
    citations = sum(1 for item in snapshot_items if item["cited"])
    official_cites = sum(1 for item in snapshot_items if item["official_cited"])
    third_party_cites = sum(1 for item in snapshot_items if item["third_party_cited"])
    official_only = sum(
        1 for item in snapshot_items if item["official_cited"] and not item["third_party_cited"]
    )
    mixed_cites = sum(
        1 for item in snapshot_items if item["official_cited"] and item["third_party_cited"]
    )
    third_party_only = sum(
        1 for item in snapshot_items if not item["official_cited"] and item["third_party_cited"]
    )
    provider_cites = sum(1 for item in snapshot_items if item["provider_cited"])
    inline_url_cites = sum(1 for item in snapshot_items if item["inline_url_cited"])

    ranked_values = [int(item["brand_rank"]) for item in snapshot_items if item["brand_rank"] is not None]
    avg_brand_rank = round(sum(ranked_values) / len(ranked_values), 2) if ranked_values else None
    top1_hits = sum(1 for r in ranked_values if r == 1)
    top3_hits = sum(1 for r in ranked_values if r <= 3)

    # Separate mention-volume rank (entity mention leaderboard, distinct from explicit recommendation rank)
    comp_set = set(project.competitors or [])
    for item in snapshot_items:
        for c in item["competitors_found"]:
            comp_set.add(c)
    comp_set.discard(project.brand_name)
    mention_volume_rank: int | None = None
    mention_volume_total = 1 + len(comp_set)
    if snap_cnt > 0:
        entity_rows = [
            (project.brand_name, True, mentions),
            *[
                (
                    cname,
                    False,
                    sum(1 for item in snapshot_items if cname in item["competitors_found"]),
                )
                for cname in comp_set
            ],
        ]
        entity_rows.sort(key=lambda row: (-row[2], 0 if row[1] else 1, row[0]))
        for idx, row in enumerate(entity_rows, start=1):
            if row[1]:
                mention_volume_rank = idx
                break

    p0_items = [item for item in snapshot_items if item["risk_level"] == "p0"]
    p0_count = len(p0_items)
    p0_confirmed = sum(1 for item in p0_items if item["human_review_status"] == "confirmed_p0")
    p0_pending = p0_count - p0_confirmed

    # 6. Build chronological batch_trends scoped to current filters
    batch_ids = list({o.batch_id for o in kpi_obs})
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
        b_valid_views = [
            _effective_obs_view(o, overlay_map.get(o.id)) for o in b_obs if o.status == "ok"
        ]
        b_failed = len(b_obs) - len(b_valid_views)
        b_obj = batch_map.get(bid)
        created_dt = b_obj.created_at if b_obj else b_obs[0].created_at
        batch_trends.append(
            MonitorOverviewBatchTrend(
                id=bid,
                capture_mode=b_obj.capture_mode if b_obj else "api_auto",
                created_at=created_dt.isoformat(),
                valid_count=len(b_valid_views),
                failed_count=b_failed,
                mention_rate=_pct(sum(1 for v in b_valid_views if v["mentioned"]), len(b_valid_views)),
                citation_rate=_pct(sum(1 for v in b_valid_views if v["cited"]), len(b_valid_views)),
                p0_count=sum(1 for v in b_valid_views if v["risk_level"] == "p0"),
            )
        )

    # Return scoped observations (capped at newest 2000 for charts, with versioned overlay applied)
    chart_obs_source = kpi_obs[-2000:] if is_single_platform else scoped_all_platform_obs[-2000:]
    serialized_obs = [
        _apply_overlay_to_serialized_obs(serialize_observation(o, q_map), overlay_map.get(o.id))
        for o in chart_obs_source
    ]

    return MonitorOverviewResponse(
        days=days,
        service_line=service_line or "",
        intent=intent or "",
        platform=clean_platform,
        pool=pool or "",
        metric_version=OVERVIEW_METRIC_VERSION,
        analysis_version=effective_version,
        reanalyze_run_id=effective_run_id,
        available_analysis_versions=available_versions,
        is_demo_project=is_demo,
        question_count=active_canonical_count,
        snapshot_pair_count=snap_cnt,
        expected_pair_count=expected_pairs,
        sampling_coverage_rate=coverage_rate,
        missing_platforms=missing_platforms,
        valid_sample_count=valid_cnt,
        failed_sample_count=failed_cnt,
        failure_rate=failure_rate,
        mention_rate=_pct(mentions, snap_cnt),
        ambiguous_mention_count=ambiguous_mentions,
        citation_rate=_pct(citations, snap_cnt),
        official_citation_rate=_pct(official_cites, snap_cnt),
        third_party_citation_rate=_pct(third_party_cites, snap_cnt),
        official_only_citation_rate=_pct(official_only, snap_cnt),
        mixed_citation_rate=_pct(mixed_cites, snap_cnt),
        third_party_only_citation_rate=_pct(third_party_only, snap_cnt),
        provider_citation_rate=_pct(provider_cites, snap_cnt),
        inline_url_citation_rate=_pct(inline_url_cites, snap_cnt),
        avg_brand_rank=avg_brand_rank,
        top1_rank_rate=_pct(top1_hits, snap_cnt),
        top3_rank_rate=_pct(top3_hits, snap_cnt),
        ranked_sample_count=len(ranked_values),
        mention_volume_rank=mention_volume_rank,
        mention_volume_total_entities=mention_volume_total,
        p0_count=p0_count,
        p0_confirmed_count=p0_confirmed,
        p0_pending_count=p0_pending,
        p0_rate=_pct(p0_count, snap_cnt),
        approved_fact_count=approved_fact_count,
        available_service_lines=available_service_lines,
        available_intents=available_intents,
        available_platforms=seen_plats,
        platform_metrics=platform_metrics,
        batch_trends=batch_trends,
        observations=serialized_obs,
    )
