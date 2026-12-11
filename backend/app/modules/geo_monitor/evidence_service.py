"""Observation pagination, collapsed failure aggregation & multi-platform comparison matrix (A-line)."""
from __future__ import annotations

from collections import defaultdict

from fastapi import HTTPException, status
from sqlalchemy import Select, String, case, cast, func, or_, select
from sqlalchemy.orm import Session

from backend.app.core.models import GeoMonitorBatch, GeoObservation, GeoProject, GeoQuestion
from backend.app.core.security import CurrentUser
from backend.app.modules.geo_monitor.schemas import (
    EvidenceMatrixResponse,
    EvidenceMatrixRow,
    EvidenceSummaryMetrics,
    FailureGroupItem,
    ObservationItem,
    ObservationsPagedResponse,
    PlatformStatusBadge,
    QuestionHistoryPlatformPoint,
    QuestionHistoryPoint,
    QuestionHistoryResponse,
)

CORE_PLATFORMS = ("DeepSeek", "智谱清言", "豆包", "Kimi", "千问", "元宝")


def _get_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def serialize_observation(obs: GeoObservation, q_map: dict[str, GeoQuestion]) -> ObservationItem:
    q = q_map.get(obs.question_id)
    citations = obs.citations or []
    official_cited = bool(obs.official_cited) or any(
        isinstance(c, dict) and bool(c.get("is_official")) for c in citations
    )
    third_party_cited = any(
        isinstance(c, dict) and not bool(c.get("is_official")) for c in citations
    )
    raw = obs.raw_payload or {}
    fact_check = raw.get("fact_check") if isinstance(raw, dict) and isinstance(raw.get("fact_check"), dict) else {}
    return ObservationItem(
        id=obs.id,
        batch_id=obs.batch_id,
        question_id=obs.question_id,
        question_text=q.text if q else obs.question_id,
        question_city=q.city if q else "",
        question_intent=q.intent if q else "",
        platform=obs.platform,
        capture_mode=obs.capture_mode,
        model_version=obs.model_version,
        web_search_enabled=obs.web_search_enabled,
        status=obs.status,
        error_code=obs.error_code,
        answer_text=obs.answer_text,
        citations=citations,
        mentioned=obs.mentioned,
        cited=obs.cited,
        official_cited=official_cited,
        third_party_cited=third_party_cited,
        brand_rank=obs.brand_rank,
        competitors_found=obs.competitors_found or [],
        competitor_ranks=obs.competitor_ranks or {},
        matched_fact_ids=obs.matched_fact_ids or [],
        fact_check=fact_check,
        sentiment=obs.sentiment,
        risk_level=obs.risk_level,
        inaccurate_flag=obs.inaccurate_flag,
        inaccurate_reason=obs.inaccurate_reason,
        created_at=obs.created_at.isoformat(),
    )


def _apply_obs_filters(
    stmt: Select,
    *,
    org_id: str,
    project_id: str,
    batch_id: str | None = None,
    platform: str | None = None,
    capture_mode: str | None = None,
    risk_level: str | None = None,
    status_filter: str | None = None,
    mentioned: bool | None = None,
    question_id: str | None = None,
    service_line: str | None = None,
    intent: str | None = None,
    q: str | None = None,
) -> Select:
    stmt = stmt.join(GeoQuestion, GeoObservation.question_id == GeoQuestion.id).where(
        GeoObservation.org_id == org_id,
        GeoQuestion.org_id == org_id,
        GeoQuestion.project_id == project_id,
    )
    if batch_id:
        stmt = stmt.where(GeoObservation.batch_id == batch_id)
    if platform:
        stmt = stmt.where(GeoObservation.platform == platform)
    if capture_mode:
        stmt = stmt.where(GeoObservation.capture_mode == capture_mode)
    if risk_level:
        stmt = stmt.where(GeoObservation.risk_level == risk_level)
    if status_filter:
        stmt = stmt.where(GeoObservation.status == status_filter)
    if mentioned is not None:
        stmt = stmt.where(GeoObservation.mentioned.is_(mentioned))
    if question_id:
        stmt = stmt.where(GeoObservation.question_id == question_id)
    if service_line:
        stmt = stmt.where(GeoQuestion.service_line == service_line)
    if intent:
        stmt = stmt.where(GeoQuestion.intent == intent)
    if q and q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                GeoQuestion.text.ilike(pat),
                GeoObservation.answer_text.ilike(pat),
                GeoObservation.error_code.ilike(pat),
                cast(GeoObservation.competitors_found, String).ilike(pat),
            )
        )
    return stmt


def _build_failure_groups(
    db: Session,
    *,
    org_id: str,
    project_id: str,
    batch_id: str | None = None,
    platform: str | None = None,
    capture_mode: str | None = None,
    question_id: str | None = None,
    service_line: str | None = None,
    intent: str | None = None,
    q: str | None = None,
) -> list[FailureGroupItem]:
    stmt = _apply_obs_filters(
        select(
            GeoObservation.batch_id,
            GeoObservation.platform,
            GeoObservation.error_code,
            func.count(GeoObservation.id),
            func.max(GeoObservation.created_at),
        ),
        org_id=org_id,
        project_id=project_id,
        batch_id=batch_id,
        platform=platform,
        capture_mode=capture_mode,
        status_filter="failed",
        question_id=question_id,
        service_line=service_line,
        intent=intent,
        q=q,
    ).group_by(GeoObservation.batch_id, GeoObservation.platform, GeoObservation.error_code)
    stmt = stmt.order_by(func.max(GeoObservation.created_at).desc(), func.count(GeoObservation.id).desc())

    rows = db.execute(stmt).all()
    return [
        FailureGroupItem(
            batch_id=str(bid),
            platform=str(plat),
            error_code=str(err or "UNKNOWN_ERROR"),
            count=int(cnt),
            latest_created_at=latest_dt.isoformat() if latest_dt else "",
        )
        for bid, plat, err, cnt, latest_dt in rows
    ]


def list_observations_paged(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    batch_id: str | None = None,
    platform: str | None = None,
    capture_mode: str | None = None,
    risk_level: str | None = None,
    status_filter: str | None = None,
    mentioned: bool | None = None,
    question_id: str | None = None,
    service_line: str | None = None,
    intent: str | None = None,
    q: str | None = None,
    exclude_failed: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> ObservationsPagedResponse:
    project = _get_project(db, current, project_id)
    page = max(1, page)
    page_size = max(1, min(100, page_size))

    # Totals across valid / failed under current non-status filter
    counts_stmt = _apply_obs_filters(
        select(GeoObservation.status, func.count(GeoObservation.id)),
        org_id=current.org_id,
        project_id=project.id,
        batch_id=batch_id,
        platform=platform,
        capture_mode=capture_mode,
        risk_level=risk_level,
        status_filter=None,
        mentioned=mentioned,
        question_id=question_id,
        service_line=service_line,
        intent=intent,
        q=q,
    ).group_by(GeoObservation.status)
    status_counts = {str(st): int(cnt) for st, cnt in db.execute(counts_stmt).all()}
    valid_total = status_counts.get("ok", 0)
    failed_total = sum(cnt for st, cnt in status_counts.items() if st != "ok")

    effective_status = status_filter or ("ok" if exclude_failed else None)
    base_stmt = _apply_obs_filters(
        select(GeoObservation),
        org_id=current.org_id,
        project_id=project.id,
        batch_id=batch_id,
        platform=platform,
        capture_mode=capture_mode,
        risk_level=risk_level,
        status_filter=effective_status,
        mentioned=mentioned,
        question_id=question_id,
        service_line=service_line,
        intent=intent,
        q=q,
    )
    total = int(db.scalar(select(func.count()).select_from(base_stmt.subquery())) or 0)
    rows = list(
        db.scalars(
            base_stmt.order_by(GeoObservation.created_at.desc(), GeoObservation.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )

    q_ids = list({o.question_id for o in rows})
    q_map: dict[str, GeoQuestion] = {}
    if q_ids:
        for q_row in db.scalars(
            select(GeoQuestion).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.id.in_(q_ids),
            )
        ).all():
            q_map[q_row.id] = q_row

    failure_groups = _build_failure_groups(
        db,
        org_id=current.org_id,
        project_id=project.id,
        batch_id=batch_id,
        platform=platform,
        capture_mode=capture_mode,
        question_id=question_id,
        service_line=service_line,
        intent=intent,
        q=q,
    )

    return ObservationsPagedResponse(
        items=[serialize_observation(o, q_map) for o in rows],
        total=total,
        page=page,
        page_size=page_size,
        valid_total=valid_total,
        failed_total=failed_total,
        failure_groups=failure_groups,
    )


def list_evidence_matrix(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    batch_id: str | None = None,
    platform: str | None = None,
    capture_mode: str | None = None,
    risk_level: str | None = None,
    status_filter: str | None = None,
    question_id: str | None = None,
    service_line: str | None = None,
    intent: str | None = None,
    q: str | None = None,
    include_only_failed_questions: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> EvidenceMatrixResponse:
    project = _get_project(db, current, project_id)
    page = max(1, page)
    page_size = max(1, min(100, page_size))

    # Summary metrics over filtered scope
    summary_obs = list(
        db.scalars(
            _apply_obs_filters(
                select(GeoObservation),
                org_id=current.org_id,
                project_id=project.id,
                batch_id=batch_id,
                platform=platform,
                capture_mode=capture_mode,
                risk_level=risk_level,
                status_filter=status_filter,
                question_id=question_id,
                service_line=service_line,
                intent=intent,
                q=q,
            )
        ).all()
    )
    valid_obs = [o for o in summary_obs if o.status == "ok"]
    failed_obs = [o for o in summary_obs if o.status != "ok"]
    official_cnt = sum(
        1
        for o in valid_obs
        if o.official_cited or any(isinstance(c, dict) and bool(c.get("is_official")) for c in (o.citations or []))
    )
    third_party_cnt = sum(
        1
        for o in valid_obs
        if any(isinstance(c, dict) and not bool(c.get("is_official")) for c in (o.citations or []))
    )
    p0_total = sum(1 for o in valid_obs if o.risk_level == "p0")
    distinct_q_all = len({o.question_id for o in summary_obs})

    summary = EvidenceSummaryMetrics(
        total_observations=len(summary_obs),
        valid_observations=len(valid_obs),
        failed_observations=len(failed_obs),
        official_cited_rate=round((official_cnt / len(valid_obs)) * 100, 1) if valid_obs else None,
        third_party_cited_rate=round((third_party_cnt / len(valid_obs)) * 100, 1) if valid_obs else None,
        p0_count=p0_total,
        distinct_questions=distinct_q_all,
    )

    failure_groups = _build_failure_groups(
        db,
        org_id=current.org_id,
        project_id=project.id,
        batch_id=batch_id,
        platform=platform,
        capture_mode=capture_mode,
        question_id=question_id,
        service_line=service_line,
        intent=intent,
        q=q,
    )

    # Group by question_id with priority ordering (P0 first, then valid_count > 0, then latest timestamp)
    effective_status = status_filter
    if not effective_status and not include_only_failed_questions:
        # Default matrix only shows questions with valid observations; pure-failed rows are collapsed in failure_groups
        effective_status = "ok"

    grouped_stmt = (
        _apply_obs_filters(
            select(
                GeoObservation.question_id,
                func.max(GeoObservation.created_at).label("latest_at"),
                func.sum(case((GeoObservation.status == "ok", 1), else_=0)).label("valid_cnt"),
                func.sum(case((GeoObservation.status != "ok", 1), else_=0)).label("failed_cnt"),
                func.sum(
                    case(
                        ((GeoObservation.status == "ok") & (GeoObservation.risk_level == "p0"), 1),
                        else_=0,
                    )
                ).label("p0_cnt"),
            ),
            org_id=current.org_id,
            project_id=project.id,
            batch_id=batch_id,
            platform=platform,
            capture_mode=capture_mode,
            risk_level=risk_level,
            status_filter=effective_status,
            question_id=question_id,
            service_line=service_line,
            intent=intent,
            q=q,
        )
        .group_by(GeoObservation.question_id)
    )
    total_q = int(db.scalar(select(func.count()).select_from(grouped_stmt.subquery())) or 0)

    page_groups = db.execute(
        grouped_stmt.order_by(
            func.sum(
                case(
                    ((GeoObservation.status == "ok") & (GeoObservation.risk_level == "p0"), 1),
                    else_=0,
                )
            ).desc(),
            func.max(GeoObservation.created_at).desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    if not page_groups:
        return EvidenceMatrixResponse(
            items=[],
            total=total_q,
            page=page,
            page_size=page_size,
            failure_groups=failure_groups,
            summary=summary,
        )

    page_q_ids = [str(row[0]) for row in page_groups]
    q_map = {
        row.id: row
        for row in db.scalars(
            select(GeoQuestion).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.id.in_(page_q_ids),
            )
        ).all()
    }

    # Fetch observations for ONLY this page's questions (ordered newest-first)
    obs_stmt = select(GeoObservation).where(
        GeoObservation.org_id == current.org_id,
        GeoObservation.question_id.in_(page_q_ids),
    )
    if batch_id:
        obs_stmt = obs_stmt.where(GeoObservation.batch_id == batch_id)
    if capture_mode:
        obs_stmt = obs_stmt.where(GeoObservation.capture_mode == capture_mode)
    obs_rows = list(db.scalars(obs_stmt.order_by(GeoObservation.created_at.desc())).all())
    obs_by_q: dict[str, list[GeoObservation]] = defaultdict(list)
    for o in obs_rows:
        obs_by_q[o.question_id].append(o)

    matrix_rows: list[EvidenceMatrixRow] = []
    for qid, latest_dt, valid_cnt, failed_cnt, p0_cnt in page_groups:
        qid_str = str(qid)
        q_obj = q_map.get(qid_str)
        q_obs = obs_by_q.get(qid_str, [])

        plat_latest: dict[str, GeoObservation] = {}
        plat_prev_rank: dict[str, int | None] = {}
        for o in q_obs:
            if o.platform not in plat_latest:
                plat_latest[o.platform] = o
            elif o.status == "ok" and o.platform not in plat_prev_rank:
                plat_prev_rank[o.platform] = o.brand_rank

        platforms_dict: dict[str, PlatformStatusBadge] = {}
        for plat in list(CORE_PLATFORMS) + [p for p in plat_latest if p not in CORE_PLATFORMS]:
            latest = plat_latest.get(plat)
            if latest is None:
                platforms_dict[plat] = PlatformStatusBadge(platform=plat, status="pending")
                continue
            prev_r = plat_prev_rank.get(plat)
            delta = (
                (prev_r - latest.brand_rank)
                if (latest.status == "ok" and latest.brand_rank is not None and prev_r is not None)
                else None
            )
            platforms_dict[plat] = PlatformStatusBadge(
                platform=plat,
                status=latest.status,
                mentioned=bool(latest.mentioned),
                cited=bool(latest.cited),
                official_cited=bool(latest.official_cited),
                brand_rank=latest.brand_rank,
                rank_delta=delta,
                risk_level=latest.risk_level,
                error_code=latest.error_code or "",
                observation_id=latest.id,
                created_at=latest.created_at.isoformat(),
            )

        matrix_rows.append(
            EvidenceMatrixRow(
                question_id=qid_str,
                question_text=q_obj.text if q_obj else qid_str,
                service_line=q_obj.service_line if q_obj else "",
                intent=q_obj.intent if q_obj else "",
                pool=q_obj.pool if q_obj else "candidate",
                query_type=q_obj.query_type if q_obj else "generic",
                latest_at=latest_dt.isoformat() if latest_dt else "",
                valid_count=int(valid_cnt or 0),
                failed_count=int(failed_cnt or 0),
                p0_count=int(p0_cnt or 0),
                platforms=platforms_dict,
            )
        )

    return EvidenceMatrixResponse(
        items=matrix_rows,
        total=total_q,
        page=page,
        page_size=page_size,
        failure_groups=failure_groups,
        summary=summary,
    )


def list_question_observations(
    db: Session,
    current: CurrentUser,
    project_id: str,
    question_id: str,
    *,
    limit: int = 80,
) -> list[ObservationItem]:
    project = _get_project(db, current, project_id)
    q = db.scalar(
        select(GeoQuestion).where(
            GeoQuestion.id == question_id,
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
        )
    )
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应监测问题。")

    rows = list(
        db.scalars(
            select(GeoObservation)
            .where(
                GeoObservation.org_id == current.org_id,
                GeoObservation.question_id == q.id,
            )
            .order_by(GeoObservation.created_at.desc())
            .limit(max(1, min(200, limit)))
        ).all()
    )
    return [serialize_observation(o, {q.id: q}) for o in rows]


def get_question_history(
    db: Session,
    current: CurrentUser,
    project_id: str,
    question_id: str,
    *,
    limit_batches: int = 30,
) -> QuestionHistoryResponse:
    """Return chronological per-batch exposure, citation & rank trend for a single question."""
    project = _get_project(db, current, project_id)
    q = db.scalar(
        select(GeoQuestion).where(
            GeoQuestion.id == question_id,
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
        )
    )
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应监测问题。")

    obs_rows = list(
        db.scalars(
            select(GeoObservation)
            .where(
                GeoObservation.org_id == current.org_id,
                GeoObservation.question_id == q.id,
            )
            .order_by(GeoObservation.created_at.asc(), GeoObservation.id.asc())
        ).all()
    )

    if not obs_rows:
        return QuestionHistoryResponse(
            question_id=q.id,
            question_text=q.text,
            service_line=q.service_line or "综合医美",
            intent=q.intent or "品类与城市找院",
            total_rounds=0,
            total_valid=0,
            total_failed=0,
            points=[],
        )

    batch_ids = list({o.batch_id for o in obs_rows})
    batch_map = {
        b.id: b
        for b in db.scalars(
            select(GeoMonitorBatch).where(
                GeoMonitorBatch.org_id == current.org_id,
                GeoMonitorBatch.id.in_(batch_ids),
            )
        ).all()
    }

    grouped: dict[str, list[GeoObservation]] = defaultdict(list)
    for o in obs_rows:
        grouped[o.batch_id].append(o)

    def _batch_sort_key(bid: str):
        b = batch_map.get(bid)
        if b is not None and b.created_at is not None:
            return b.created_at
        return grouped[bid][0].created_at

    ordered_bids = sorted(grouped.keys(), key=_batch_sort_key)[-max(1, min(100, limit_batches)) :]
    same_day_counts: dict[str, int] = defaultdict(int)
    for bid in ordered_bids:
        dt = _batch_sort_key(bid)
        same_day_counts[dt.strftime("%m-%d")] += 1

    seen_day: dict[str, int] = defaultdict(int)
    points: list[QuestionHistoryPoint] = []
    total_valid = 0
    total_failed = 0

    for bid in ordered_bids:
        items = grouped[bid]
        dt = _batch_sort_key(bid)
        day_str = dt.strftime("%m-%d")
        seen_day[day_str] += 1
        label = f"{day_str} #{seen_day[day_str]}" if same_day_counts[day_str] > 1 else day_str

        # Deduplicate per platform inside the same batch (keep latest retry observation)
        latest_per_plat: dict[str, GeoObservation] = {}
        for item in items:
            latest_per_plat[item.platform] = item
        dedup_items = list(latest_per_plat.values())

        valid = [o for o in dedup_items if o.status == "ok"]
        failed = [o for o in dedup_items if o.status != "ok"]
        total_valid += len(valid)
        total_failed += len(failed)

        mention_rate = round((sum(1 for o in valid if o.mentioned) / len(valid)) * 100, 1) if valid else None
        citation_rate = round((sum(1 for o in valid if o.cited) / len(valid)) * 100, 1) if valid else None
        official_rate = (
            round(
                (
                    sum(
                        1
                        for o in valid
                        if o.official_cited
                        or any(isinstance(c, dict) and bool(c.get("is_official")) for c in (o.citations or []))
                    )
                    / len(valid)
                )
                * 100,
                1,
            )
            if valid
            else None
        )
        ranks = [int(o.brand_rank) for o in valid if isinstance(o.brand_rank, int) and o.brand_rank > 0]
        best_rank = min(ranks) if ranks else None
        avg_rank = round(sum(ranks) / len(ranks), 1) if ranks else None
        p0_cnt = sum(1 for o in valid if o.risk_level == "p0")

        plat_points = [
            QuestionHistoryPlatformPoint(
                platform=o.platform,
                status=o.status,
                mentioned=bool(o.mentioned),
                cited=bool(o.cited),
                official_cited=bool(o.official_cited),
                brand_rank=o.brand_rank,
                risk_level=o.risk_level,
                error_code=o.error_code or "",
            )
            for o in dedup_items
        ]
        points.append(
            QuestionHistoryPoint(
                batch_id=bid,
                date=dt.strftime("%Y-%m-%d"),
                label=label,
                created_at=dt.isoformat(),
                valid_count=len(valid),
                failed_count=len(failed),
                mention_rate=mention_rate,
                citation_rate=citation_rate,
                official_citation_rate=official_rate,
                best_rank=best_rank,
                avg_rank=avg_rank,
                p0_count=p0_cnt,
                platforms=plat_points,
            )
        )

    valid_points = [p for p in points if p.valid_count > 0]
    latest_vp = valid_points[-1] if valid_points else None
    prev_vp = valid_points[-2] if len(valid_points) >= 2 else None

    mention_delta = (
        round((latest_vp.mention_rate - prev_vp.mention_rate), 1)
        if (latest_vp and prev_vp and latest_vp.mention_rate is not None and prev_vp.mention_rate is not None)
        else None
    )
    rank_delta = (
        (prev_vp.best_rank - latest_vp.best_rank)
        if (latest_vp and prev_vp and latest_vp.best_rank is not None and prev_vp.best_rank is not None)
        else None
    )

    return QuestionHistoryResponse(
        question_id=q.id,
        question_text=q.text,
        service_line=q.service_line or "综合医美",
        intent=q.intent or "品类与城市找院",
        total_rounds=len(points),
        total_valid=total_valid,
        total_failed=total_failed,
        latest_mention_rate=latest_vp.mention_rate if latest_vp else None,
        latest_citation_rate=latest_vp.citation_rate if latest_vp else None,
        latest_best_rank=latest_vp.best_rank if latest_vp else None,
        mention_delta_pp=mention_delta,
        rank_delta=rank_delta,
        points=points,
    )
