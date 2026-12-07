"""Question bank lifecycle, faceted aggregation, paginated queries, intake triage & clustering (A-line)."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import Select, case, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from backend.app.core.audit import record_audit
from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoObservation,
    GeoProject,
    GeoQuestion,
    GeoQuestionCluster,
    Organization,
)
from backend.app.core.security import CurrentUser
from backend.app.modules.geo_monitor.importer import extract_import_rows
from backend.app.modules.geo_monitor.normalizer import (
    analyze_question_text,
    clean_question_text,
)
from backend.app.modules.geo_monitor.schemas import (
    EstimateCostRequest,
    EstimateCostResponse,
    IntakeCommitRequest,
    IntakeCommitResponse,
    IntakePreviewResponse,
    IntakeTriageItem,
    IntentFacetItem,
    NamedCountItem,
    PlatformStatusBadge,
    QuestionBatchActionRequest,
    QuestionBatchActionResponse,
    QuestionClusterDetailResponse,
    QuestionFacetsResponse,
    QuestionForkRequest,
    QuestionHealthSummary,
    QuestionItem,
    QuestionPagedResponse,
    QuestionRowItem,
    QuestionUpdateRequest,
    QuotaSnapshot,
    ServiceLineFacetItem,
)

CORE_PLATFORMS = ("DeepSeek", "智谱清言", "豆包", "Kimi")


def _get_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def serialize_question(q: GeoQuestion) -> QuestionItem:
    return QuestionItem(
        id=q.id,
        project_id=q.project_id,
        text=q.text,
        city=q.city,
        service_line=q.service_line,
        intent=q.intent,
        priority=q.priority,
        source_type=q.source_type,
        pool=q.pool or ("archived" if not q.is_active else "candidate"),
        query_type=q.query_type or "generic",
        cluster_id=q.cluster_id,
        is_canonical=bool(q.is_canonical),
        normalized_stem=q.normalized_stem or "",
        source_batch=q.source_batch or "",
        origin_text=q.origin_text or "",
        is_active=bool(q.is_active),
        created_at=q.created_at.isoformat(),
        updated_at=(q.updated_at or q.created_at).isoformat(),
    )


def _analyze_for_project(
    project: GeoProject,
    text: str,
    *,
    explicit_service_line: str | None = None,
    explicit_intent: str | None = None,
    explicit_priority: str | None = None,
    custom_service_lines: list[str] | None = None,
):
    return analyze_question_text(
        text,
        project_city=project.city or "",
        brand_name=project.brand_name or "",
        clinic_name=project.clinic_name or "",
        brand_aliases=list(project.brand_aliases or []),
        doctor_names=list(project.doctor_names or []),
        competitors=list(project.competitors or []),
        explicit_service_line=explicit_service_line,
        explicit_intent=explicit_intent,
        explicit_priority=explicit_priority,
        custom_service_lines=custom_service_lines,
    )


def _duplicate_stem_subquery(org_id: str, project_id: str):
    """Canonical active stems that appear >= 2 times (unmerged near-duplicate clusters)."""
    return (
        select(GeoQuestion.normalized_stem)
        .where(
            GeoQuestion.org_id == org_id,
            GeoQuestion.project_id == project_id,
            GeoQuestion.is_active.is_(True),
            GeoQuestion.is_canonical.is_(True),
            GeoQuestion.normalized_stem != "",
            GeoQuestion.query_type != "noise",
        )
        .group_by(GeoQuestion.normalized_stem)
        .having(func.count(GeoQuestion.id) > 1)
    )


def _apply_question_filters(
    stmt: Select,
    *,
    org_id: str,
    project_id: str,
    pool: str | None = None,
    service_line: str | None = None,
    intent: str | None = None,
    query_type: str | None = None,
    source_batch: str | None = None,
    priority: str | None = None,
    health_filter: str | None = None,
    obs_status: str | None = None,
    q: str | None = None,
    only_canonical: bool = True,
    recent_days: int | None = None,
) -> Select:
    stmt = stmt.where(GeoQuestion.org_id == org_id, GeoQuestion.project_id == project_id)

    # Pool / active lifecycle filter
    if pool == "archived":
        stmt = stmt.where(or_(GeoQuestion.is_active.is_(False), GeoQuestion.pool == "archived"))
    elif pool in ("benchmark", "active", "candidate"):
        stmt = stmt.where(GeoQuestion.is_active.is_(True), GeoQuestion.pool == pool)
    elif pool == "all_active" or not pool:
        stmt = stmt.where(GeoQuestion.is_active.is_(True))
    elif pool == "all":
        pass

    if recent_days and recent_days > 0:
        cutoff = utc_now() - timedelta(days=recent_days)
        stmt = stmt.where(GeoQuestion.created_at >= cutoff)

    if only_canonical and pool != "archived" and health_filter != "duplicate":
        stmt = stmt.where(GeoQuestion.is_canonical.is_(True))

    if service_line:
        stmt = stmt.where(GeoQuestion.service_line == service_line)
    if intent:
        stmt = stmt.where(GeoQuestion.intent == intent)
    if query_type:
        stmt = stmt.where(GeoQuestion.query_type == query_type)
    if source_batch:
        stmt = stmt.where(GeoQuestion.source_batch == source_batch)
    if priority:
        stmt = stmt.where(GeoQuestion.priority == priority)

    if health_filter == "cross_city":
        stmt = stmt.where(GeoQuestion.query_type == "cross_city", GeoQuestion.is_active.is_(True))
    elif health_filter == "noise":
        stmt = stmt.where(GeoQuestion.query_type == "noise", GeoQuestion.is_active.is_(True))
    elif health_filter == "competitor":
        stmt = stmt.where(GeoQuestion.query_type == "competitor", GeoQuestion.is_active.is_(True))
    elif health_filter == "duplicate":
        dup_sub = _duplicate_stem_subquery(org_id, project_id)
        stmt = stmt.where(
            GeoQuestion.is_active.is_(True),
            GeoQuestion.is_canonical.is_(True),
            GeoQuestion.normalized_stem.in_(dup_sub),
        )

    if obs_status == "sampled":
        stmt = stmt.where(
            exists(
                select(GeoObservation.id).where(
                    GeoObservation.org_id == org_id,
                    GeoObservation.question_id == GeoQuestion.id,
                    GeoObservation.status == "ok",
                )
            )
        )
    elif obs_status == "unsampled":
        stmt = stmt.where(
            ~exists(
                select(GeoObservation.id).where(
                    GeoObservation.org_id == org_id,
                    GeoObservation.question_id == GeoQuestion.id,
                    GeoObservation.status == "ok",
                )
            )
        )
    elif obs_status == "p0":
        stmt = stmt.where(
            exists(
                select(GeoObservation.id).where(
                    GeoObservation.org_id == org_id,
                    GeoObservation.question_id == GeoQuestion.id,
                    GeoObservation.status == "ok",
                    GeoObservation.risk_level == "p0",
                )
            )
        )

    if q and q.strip():
        like_pat = f"%{q.strip()}%"
        variant_alias = aliased(GeoQuestion)
        variant_match = exists(
            select(variant_alias.id).where(
                variant_alias.org_id == org_id,
                variant_alias.project_id == project_id,
                variant_alias.is_active.is_(True),
                variant_alias.cluster_id.is_not(None),
                variant_alias.cluster_id == GeoQuestion.cluster_id,
                variant_alias.text.ilike(like_pat),
            )
        )
        stmt = stmt.where(
            or_(
                GeoQuestion.text.ilike(like_pat),
                GeoQuestion.origin_text.ilike(like_pat),
                GeoQuestion.service_line.ilike(like_pat),
                GeoQuestion.intent.ilike(like_pat),
                GeoQuestion.source_batch.ilike(like_pat),
                variant_match,
            )
        )

    return stmt


def _enrich_question_rows(
    db: Session,
    *,
    org_id: str,
    project_id: str,
    questions: list[GeoQuestion],
) -> list[QuestionRowItem]:
    if not questions:
        return []

    q_ids = [q.id for q in questions]
    cluster_ids = list({q.cluster_id for q in questions if q.cluster_id})

    # 1. Cluster names & variant counts
    cluster_name_map: dict[str, str] = {}
    variant_count_map: dict[str, int] = {}
    if cluster_ids:
        for cid, cname in db.execute(
            select(GeoQuestionCluster.id, GeoQuestionCluster.name).where(
                GeoQuestionCluster.org_id == org_id,
                GeoQuestionCluster.project_id == project_id,
                GeoQuestionCluster.id.in_(cluster_ids),
            )
        ).all():
            cluster_name_map[str(cid)] = str(cname)

        for cid, cnt in db.execute(
            select(GeoQuestion.cluster_id, func.count(GeoQuestion.id))
            .where(
                GeoQuestion.org_id == org_id,
                GeoQuestion.project_id == project_id,
                GeoQuestion.is_active.is_(True),
                GeoQuestion.is_canonical.is_(False),
                GeoQuestion.cluster_id.in_(cluster_ids),
            )
            .group_by(GeoQuestion.cluster_id)
        ).all():
            if cid:
                variant_count_map[str(cid)] = int(cnt)

    # 2. Fetch observations for ONLY this page's questions (at most 100 IDs) ordered newest-first
    obs_rows = list(
        db.scalars(
            select(GeoObservation)
            .where(
                GeoObservation.org_id == org_id,
                GeoObservation.question_id.in_(q_ids),
            )
            .order_by(GeoObservation.created_at.desc())
        ).all()
    )

    obs_by_q: dict[str, list[GeoObservation]] = defaultdict(list)
    for obs in obs_rows:
        obs_by_q[obs.question_id].append(obs)

    result: list[QuestionRowItem] = []
    for q in questions:
        q_obs = obs_by_q.get(q.id, [])
        valid = [o for o in q_obs if o.status == "ok"]
        failed = [o for o in q_obs if o.status != "ok"]
        p0_cnt = sum(1 for o in valid if o.risk_level == "p0")

        score: int | None = None
        if valid:
            mention_rate = sum(1 for o in valid if o.mentioned) / len(valid)
            cite_rate = sum(1 for o in valid if o.cited) / len(valid)
            penalty = min(40, p0_cnt * 20)
            score = max(0, min(100, round(mention_rate * 65 + cite_rate * 35 - penalty)))

        # Latest observation per platform (plus previous rank for delta)
        plat_latest: dict[str, GeoObservation] = {}
        plat_prev_rank: dict[str, int | None] = {}
        for o in q_obs:
            if o.platform not in plat_latest:
                plat_latest[o.platform] = o
            elif o.status == "ok" and o.platform not in plat_prev_rank:
                plat_prev_rank[o.platform] = o.brand_rank

        badges: list[PlatformStatusBadge] = []
        ordered_plats = list(CORE_PLATFORMS) + [p for p in plat_latest if p not in CORE_PLATFORMS]
        for plat in ordered_plats:
            latest = plat_latest.get(plat)
            if latest is None:
                badges.append(PlatformStatusBadge(platform=plat, status="pending"))
                continue
            prev_r = plat_prev_rank.get(plat)
            delta = (
                (prev_r - latest.brand_rank)
                if (latest.status == "ok" and latest.brand_rank is not None and prev_r is not None)
                else None
            )
            badges.append(
                PlatformStatusBadge(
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
            )

        base = serialize_question(q)
        result.append(
            QuestionRowItem(
                **base.model_dump(),
                variant_count=variant_count_map.get(q.cluster_id, 0) if (q.cluster_id and q.is_canonical) else 0,
                cluster_name=cluster_name_map.get(q.cluster_id, "") if q.cluster_id else "",
                valid_obs_count=len(valid),
                failed_obs_count=len(failed),
                p0_count=p0_cnt,
                visibility_score=score,
                platform_statuses=badges,
            )
        )
    return result


def get_question_facets(db: Session, current: CurrentUser, project_id: str) -> QuestionFacetsResponse:
    project = _get_project(db, current, project_id)
    org_id = current.org_id

    # 1. Pool & active counts via single SQL aggregation
    pool_rows = db.execute(
        select(GeoQuestion.is_active, GeoQuestion.pool, GeoQuestion.is_canonical, func.count(GeoQuestion.id))
        .where(GeoQuestion.org_id == org_id, GeoQuestion.project_id == project.id)
        .group_by(GeoQuestion.is_active, GeoQuestion.pool, GeoQuestion.is_canonical)
    ).all()

    total_count = 0
    active_count = 0
    benchmark_count = 0
    active_pool_count = 0
    candidate_count = 0
    archived_count = 0
    canonical_active_count = 0
    variant_active_count = 0

    for is_act, pool_val, is_can, cnt in pool_rows:
        c = int(cnt)
        total_count += c
        if not is_act or pool_val == "archived":
            archived_count += c
            continue
        active_count += c
        if is_can:
            canonical_active_count += c
            if pool_val == "benchmark":
                benchmark_count += c
            elif pool_val == "active":
                active_pool_count += c
            else:
                candidate_count += c
        else:
            variant_active_count += c

    cutoff_7d = utc_now() - timedelta(days=7)
    recent_7d_count = int(
        db.scalar(
            select(func.count(GeoQuestion.id)).where(
                GeoQuestion.org_id == org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.is_active.is_(True),
                GeoQuestion.is_canonical.is_(True),
                GeoQuestion.created_at >= cutoff_7d,
            )
        )
        or 0
    )

    # 2. Query type & health counts (canonical active)
    qtype_rows = db.execute(
        select(GeoQuestion.query_type, func.count(GeoQuestion.id))
        .where(
            GeoQuestion.org_id == org_id,
            GeoQuestion.project_id == project.id,
            GeoQuestion.is_active.is_(True),
            GeoQuestion.is_canonical.is_(True),
        )
        .group_by(GeoQuestion.query_type)
    ).all()
    query_types = {str(qt or "generic"): int(cnt) for qt, cnt in qtype_rows}

    dup_rows = db.execute(
        select(GeoQuestion.normalized_stem, func.count(GeoQuestion.id))
        .where(
            GeoQuestion.org_id == org_id,
            GeoQuestion.project_id == project.id,
            GeoQuestion.is_active.is_(True),
            GeoQuestion.is_canonical.is_(True),
            GeoQuestion.normalized_stem != "",
            GeoQuestion.query_type != "noise",
        )
        .group_by(GeoQuestion.normalized_stem)
        .having(func.count(GeoQuestion.id) > 1)
    ).all()
    dup_groups = len(dup_rows)
    dup_q_count = sum(int(cnt) for _, cnt in dup_rows)

    health = QuestionHealthSummary(
        cross_city_count=query_types.get("cross_city", 0),
        duplicate_stem_groups=dup_groups,
        duplicate_question_count=dup_q_count,
        noise_count=query_types.get("noise", 0),
        competitor_count=query_types.get("competitor", 0),
    )

    # 3. Service line -> intent hierarchy (canonical active)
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
    for sl, intent_name, cnt in sl_intent_rows:
        sl_key = str(sl or "综合医美")
        in_key = str(intent_name or "品类与城市找院")
        c = int(cnt)
        sl_map[sl_key][in_key] = sl_map[sl_key].get(in_key, 0) + c
        intent_totals[in_key] += c

    service_lines = [
        ServiceLineFacetItem(
            name=sl_name,
            count=sum(intents_dict.values()),
            intents=[
                IntentFacetItem(name=iname, count=icnt)
                for iname, icnt in sorted(intents_dict.items(), key=lambda kv: (-kv[1], kv[0]))
            ],
        )
        for sl_name, intents_dict in sorted(sl_map.items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))
    ]
    intents_list = [
        NamedCountItem(name=iname, count=icnt)
        for iname, icnt in sorted(intent_totals.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    # 4. Source batches / topics (most recent 30 non-empty)
    batch_rows = db.execute(
        select(GeoQuestion.source_batch, func.count(GeoQuestion.id), func.max(GeoQuestion.created_at))
        .where(
            GeoQuestion.org_id == org_id,
            GeoQuestion.project_id == project.id,
            GeoQuestion.is_active.is_(True),
            GeoQuestion.source_batch != "",
        )
        .group_by(GeoQuestion.source_batch)
        .order_by(func.max(GeoQuestion.created_at).desc())
        .limit(30)
    ).all()
    source_batches = [NamedCountItem(name=str(name), count=int(cnt)) for name, cnt, _ in batch_rows]

    # 5. Organization monthly probe quota
    org = db.get(Organization, org_id)
    quota_total = int(org.monthly_probe_quota) if org else 3000
    quota_used = int(org.monthly_probe_used) if org else 0
    remaining = max(0, quota_total - quota_used)
    remaining_pct = round((remaining / quota_total) * 100, 1) if quota_total > 0 else 0.0

    return QuestionFacetsResponse(
        total_count=total_count,
        active_count=active_count,
        benchmark_count=benchmark_count,
        active_pool_count=active_pool_count,
        candidate_count=candidate_count,
        archived_count=archived_count,
        recent_7d_count=recent_7d_count,
        canonical_active_count=canonical_active_count,
        variant_active_count=variant_active_count,
        health=health,
        service_lines=service_lines,
        intents=intents_list,
        source_batches=source_batches,
        query_types=query_types,
        quota=QuotaSnapshot(
            monthly_probe_quota=quota_total,
            monthly_probe_used=quota_used,
            remaining=remaining,
            remaining_pct=remaining_pct,
        ),
    )


def list_questions_paged(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    pool: str | None = None,
    service_line: str | None = None,
    intent: str | None = None,
    query_type: str | None = None,
    source_batch: str | None = None,
    priority: str | None = None,
    health_filter: str | None = None,
    obs_status: str | None = None,
    q: str | None = None,
    only_canonical: bool = True,
    recent_days: int | None = None,
    sort: str = "smart",
    page: int = 1,
    page_size: int = 20,
) -> QuestionPagedResponse:
    project = _get_project(db, current, project_id)
    page = max(1, page)
    page_size = max(1, min(100, page_size))

    base_stmt = _apply_question_filters(
        select(GeoQuestion),
        org_id=current.org_id,
        project_id=project.id,
        pool=pool,
        service_line=service_line,
        intent=intent,
        query_type=query_type,
        source_batch=source_batch,
        priority=priority,
        health_filter=health_filter,
        obs_status=obs_status,
        q=q,
        only_canonical=only_canonical,
        recent_days=recent_days,
    )

    total = int(db.scalar(select(func.count()).select_from(base_stmt.subquery())) or 0)

    # Compute collapsed variant count in matching scope when only_canonical=True
    collapsed_variants = 0
    if only_canonical and pool != "archived" and health_filter != "duplicate":
        var_stmt = _apply_question_filters(
            select(func.count(GeoQuestion.id)),
            org_id=current.org_id,
            project_id=project.id,
            pool=pool,
            service_line=service_line,
            intent=intent,
            query_type=query_type,
            source_batch=source_batch,
            priority=priority,
            health_filter=health_filter,
            obs_status=None,
            q=q,
            only_canonical=False,
            recent_days=recent_days,
        ).where(GeoQuestion.is_canonical.is_(False))
        collapsed_variants = int(db.scalar(var_stmt) or 0)

    # Ordering
    if health_filter == "duplicate":
        ordered = base_stmt.order_by(GeoQuestion.normalized_stem.asc(), GeoQuestion.created_at.desc())
    elif sort == "newest":
        ordered = base_stmt.order_by(GeoQuestion.created_at.desc(), GeoQuestion.id.desc())
    elif sort == "oldest":
        ordered = base_stmt.order_by(GeoQuestion.created_at.asc(), GeoQuestion.id.asc())
    else:
        # "smart": P0 risk first, then sampled questions, then benchmark pool, then newest
        has_p0 = case(
            (
                exists(
                    select(GeoObservation.id).where(
                        GeoObservation.org_id == current.org_id,
                        GeoObservation.question_id == GeoQuestion.id,
                        GeoObservation.status == "ok",
                        GeoObservation.risk_level == "p0",
                    )
                ),
                0,
            ),
            else_=1,
        )
        has_ok = case(
            (
                exists(
                    select(GeoObservation.id).where(
                        GeoObservation.org_id == current.org_id,
                        GeoObservation.question_id == GeoQuestion.id,
                        GeoObservation.status == "ok",
                    )
                ),
                0,
            ),
            else_=1,
        )
        pool_rank = case(
            (GeoQuestion.pool == "benchmark", 0),
            (GeoQuestion.pool == "active", 1),
            (GeoQuestion.pool == "candidate", 2),
            else_=3,
        )
        ordered = base_stmt.order_by(has_p0, has_ok, pool_rank, GeoQuestion.created_at.desc())

    rows = list(db.scalars(ordered.offset((page - 1) * page_size).limit(page_size)).all())
    enriched = _enrich_question_rows(db, org_id=current.org_id, project_id=project.id, questions=rows)

    return QuestionPagedResponse(
        items=enriched,
        total=total,
        page=page,
        page_size=page_size,
        collapsed_variant_count=collapsed_variants,
    )


def get_question_detail(
    db: Session, current: CurrentUser, project_id: str, question_id: str
) -> QuestionClusterDetailResponse:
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

    enriched = _enrich_question_rows(db, org_id=current.org_id, project_id=project.id, questions=[q])[0]
    variants: list[QuestionItem] = []
    cluster_name = enriched.cluster_name
    if q.cluster_id:
        var_rows = list(
            db.scalars(
                select(GeoQuestion)
                .where(
                    GeoQuestion.org_id == current.org_id,
                    GeoQuestion.project_id == project.id,
                    GeoQuestion.cluster_id == q.cluster_id,
                    GeoQuestion.id != q.id,
                    GeoQuestion.is_active.is_(True),
                )
                .order_by(GeoQuestion.created_at.desc())
            ).all()
        )
        variants = [serialize_question(v) for v in var_rows]

    obs_count = int(
        db.scalar(
            select(func.count(GeoObservation.id)).where(
                GeoObservation.org_id == current.org_id,
                GeoObservation.question_id == q.id,
            )
        )
        or 0
    )

    return QuestionClusterDetailResponse(
        question=enriched,
        cluster_id=q.cluster_id,
        cluster_name=cluster_name,
        variants=variants,
        observation_count=obs_count,
        can_edit_text=(obs_count == 0),
    )


def update_question(
    db: Session,
    current: CurrentUser,
    project_id: str,
    question_id: str,
    payload: QuestionUpdateRequest,
) -> QuestionRowItem:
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

    changes: dict[str, object] = {}
    if payload.text is not None:
        cleaned = clean_question_text(payload.text)
        if not cleaned:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="问题文本不能为空。")
        if cleaned != q.text:
            obs_count = int(
                db.scalar(
                    select(func.count(GeoObservation.id)).where(
                        GeoObservation.org_id == current.org_id,
                        GeoObservation.question_id == q.id,
                    )
                )
                or 0
            )
            if obs_count > 0:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"该问题已有 {obs_count} 条历史观测证据，禁止直接改写文案以免破坏快照一致性；请使用「派生新问法并归档旧题」。",
                )
            if not q.origin_text:
                q.origin_text = q.text
            q.text = cleaned
            info = _analyze_for_project(project, cleaned)
            q.normalized_stem = info.normalized_stem
            if payload.query_type is None:
                q.query_type = info.query_type
            changes["text"] = cleaned

    if payload.city is not None:
        q.city = payload.city.strip()
        changes["city"] = q.city
    if payload.service_line is not None:
        q.service_line = payload.service_line.strip() or "综合医美"
        changes["service_line"] = q.service_line
    if payload.intent is not None:
        q.intent = payload.intent.strip() or "品类与城市找院"
        changes["intent"] = q.intent
    if payload.priority is not None:
        q.priority = payload.priority
        changes["priority"] = q.priority
    if payload.query_type is not None:
        q.query_type = payload.query_type
        changes["query_type"] = q.query_type
    if payload.source_batch is not None:
        q.source_batch = payload.source_batch.strip()[:80]
        changes["source_batch"] = q.source_batch
    if payload.pool is not None:
        q.pool = payload.pool
        q.is_active = payload.pool != "archived"
        changes["pool"] = q.pool

    q.updated_at = utc_now()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_question.updated",
        target_type="geo_question",
        target_id=q.id,
        detail={"changes": changes},
    )
    db.commit()
    db.refresh(q)
    return _enrich_question_rows(db, org_id=current.org_id, project_id=project.id, questions=[q])[0]


def fork_question(
    db: Session,
    current: CurrentUser,
    project_id: str,
    question_id: str,
    payload: QuestionForkRequest,
) -> QuestionRowItem:
    """Safely create a revised wording without mutating historical observations."""
    project = _get_project(db, current, project_id)
    old_q = db.scalar(
        select(GeoQuestion).where(
            GeoQuestion.id == question_id,
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
        )
    )
    if old_q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到原监测问题。")

    new_text = clean_question_text(payload.text)
    if not new_text:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="新问法不能为空。")

    info = _analyze_for_project(
        project,
        new_text,
        explicit_service_line=payload.service_line or old_q.service_line,
        explicit_intent=payload.intent or old_q.intent,
        explicit_priority=payload.priority or old_q.priority,
    )
    target_pool = payload.pool or (old_q.pool if old_q.pool in ("benchmark", "active", "candidate") else "benchmark")
    new_q = GeoQuestion(
        org_id=current.org_id,
        project_id=project.id,
        text=new_text,
        origin_text=old_q.text,
        city=info.detected_city or old_q.city or project.city or "",
        service_line=info.service_line,
        intent=info.intent,
        priority=payload.priority or old_q.priority,
        source_type="manual",
        pool=target_pool,
        query_type=info.query_type,
        cluster_id=old_q.cluster_id,
        is_canonical=True,
        normalized_stem=info.normalized_stem,
        source_batch=(payload.source_batch if payload.source_batch is not None else old_q.source_batch).strip()[:80],
        is_active=True,
    )
    db.add(new_q)
    db.flush()

    if old_q.cluster_id:
        cluster = db.get(GeoQuestionCluster, old_q.cluster_id)
        if cluster and cluster.canonical_question_id == old_q.id:
            cluster.canonical_question_id = new_q.id
            cluster.updated_at = utc_now()

    if payload.archive_original:
        old_q.pool = "archived"
        old_q.is_active = False
        old_q.is_canonical = False
        old_q.updated_at = utc_now()

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_question.forked",
        target_type="geo_question",
        target_id=new_q.id,
        detail={"forked_from": old_q.id, "archived_original": payload.archive_original},
    )
    db.commit()
    db.refresh(new_q)
    return _enrich_question_rows(db, org_id=current.org_id, project_id=project.id, questions=[new_q])[0]


def detach_cluster_variant(
    db: Session, current: CurrentUser, project_id: str, question_id: str
) -> QuestionRowItem:
    project = _get_project(db, current, project_id)
    q = db.scalar(
        select(GeoQuestion).where(
            GeoQuestion.id == question_id,
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
        )
    )
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应问题。")
    q.cluster_id = None
    q.is_canonical = True
    q.updated_at = utc_now()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_question.variant_detached",
        target_type="geo_question",
        target_id=q.id,
    )
    db.commit()
    db.refresh(q)
    return _enrich_question_rows(db, org_id=current.org_id, project_id=project.id, questions=[q])[0]


def _ensure_cluster_for_canonical(
    db: Session,
    *,
    org_id: str,
    project_id: str,
    canonical_q: GeoQuestion,
    cluster_name: str | None = None,
) -> GeoQuestionCluster:
    if canonical_q.cluster_id:
        existing = db.get(GeoQuestionCluster, canonical_q.cluster_id)
        if existing and existing.org_id == org_id and existing.project_id == project_id:
            if cluster_name and cluster_name.strip():
                existing.name = cluster_name.strip()[:120]
            existing.canonical_question_id = canonical_q.id
            existing.updated_at = utc_now()
            return existing

    name = (cluster_name or "").strip()[:120] or f"{canonical_q.service_line or '综合医美'} · {canonical_q.text[:24]}"
    cluster = GeoQuestionCluster(
        org_id=org_id,
        project_id=project_id,
        name=name,
        service_line=canonical_q.service_line or "综合医美",
        intent=canonical_q.intent or "品类与城市找院",
        canonical_question_id=canonical_q.id,
    )
    db.add(cluster)
    db.flush()
    canonical_q.cluster_id = cluster.id
    canonical_q.is_canonical = True
    return cluster


def batch_action_questions(
    db: Session,
    current: CurrentUser,
    project_id: str,
    payload: QuestionBatchActionRequest,
) -> QuestionBatchActionResponse:
    project = _get_project(db, current, project_id)
    now = utc_now()

    # Special one-click project-level duplicate auto-clustering
    if payload.action == "auto_cluster_duplicates":
        dup_stems = list(db.scalars(_duplicate_stem_subquery(current.org_id, project.id)).all())
        if not dup_stems:
            return QuestionBatchActionResponse(
                affected_count=0,
                action=payload.action,
                message="当前没有待合并的疑似同义重复题组。",
            )
        rows = list(
            db.scalars(
                select(GeoQuestion)
                .where(
                    GeoQuestion.org_id == current.org_id,
                    GeoQuestion.project_id == project.id,
                    GeoQuestion.is_active.is_(True),
                    GeoQuestion.is_canonical.is_(True),
                    GeoQuestion.normalized_stem.in_(dup_stems),
                )
                .order_by(GeoQuestion.created_at.asc())
            ).all()
        )
        by_stem: dict[str, list[GeoQuestion]] = defaultdict(list)
        for r in rows:
            by_stem[r.normalized_stem].append(r)

        # Prefer question with existing observations, then benchmark pool, then longest natural wording
        obs_counts = dict(
            db.execute(
                select(GeoObservation.question_id, func.count(GeoObservation.id))
                .where(
                    GeoObservation.org_id == current.org_id,
                    GeoObservation.question_id.in_([r.id for r in rows]),
                )
                .group_by(GeoObservation.question_id)
            ).all()
        )
        merged_variants = 0
        merged_groups = 0
        for stem, grp in by_stem.items():
            if len(grp) < 2:
                continue
            grp.sort(
                key=lambda item: (
                    0 if int(obs_counts.get(item.id, 0)) > 0 else 1,
                    0 if item.pool == "benchmark" else (1 if item.pool == "active" else 2),
                    0 if item.priority == "high" else 1,
                    -len(item.text),
                )
            )
            canonical = grp[0]
            cluster = _ensure_cluster_for_canonical(
                db, org_id=current.org_id, project_id=project.id, canonical_q=canonical
            )
            merged_groups += 1
            for variant in grp[1:]:
                variant.cluster_id = cluster.id
                variant.is_canonical = False
                variant.updated_at = now
                merged_variants += 1

        record_audit(
            db,
            org_id=current.org_id,
            actor_user_id=current.user_id,
            action="geo_questions.auto_clustered",
            target_type="geo_project",
            target_id=project.id,
            detail={"groups": merged_groups, "merged_variants": merged_variants},
        )
        db.commit()
        return QuestionBatchActionResponse(
            affected_count=merged_variants,
            action=payload.action,
            message=f"已自动归并 {merged_groups} 组同义话题，折叠 {merged_variants} 条重复变体。",
        )

    ids = list(dict.fromkeys([qid.strip() for qid in payload.question_ids if qid and qid.strip()]))
    if not ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请至少勾选一条监测问题。")

    rows = list(
        db.scalars(
            select(GeoQuestion).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.id.in_(ids),
            )
        ).all()
    )
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到可操作的监测问题。")

    cluster_id_out: str | None = None
    if payload.action == "move_pool":
        if not payload.pool:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请指定目标监测池。")
        for q in rows:
            q.pool = payload.pool
            q.is_active = True
            if payload.pool == "benchmark":
                q.priority = "high"
            q.updated_at = now
        msg = f"已将 {len(rows)} 道题移入「{payload.pool}」监测池。"

    elif payload.action == "update_category":
        for q in rows:
            if payload.service_line is not None and payload.service_line.strip():
                q.service_line = payload.service_line.strip()
            if payload.intent is not None and payload.intent.strip():
                q.intent = payload.intent.strip()
            if payload.query_type is not None:
                q.query_type = payload.query_type
            if payload.source_batch is not None:
                q.source_batch = payload.source_batch.strip()[:80]
            if payload.priority is not None:
                q.priority = payload.priority
            q.updated_at = now
        msg = f"已批量更新 {len(rows)} 道题的分类与标签。"

    elif payload.action == "merge_cluster":
        if len(rows) < 2:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="合并话题簇至少需要勾选 2 道问题。")
        canonical = next((r for r in rows if r.id == payload.canonical_question_id), rows[0])
        cluster = _ensure_cluster_for_canonical(
            db,
            org_id=current.org_id,
            project_id=project.id,
            canonical_q=canonical,
            cluster_name=payload.cluster_name,
        )
        cluster_id_out = cluster.id
        for q in rows:
            if q.id == canonical.id:
                continue
            q.cluster_id = cluster.id
            q.is_canonical = False
            q.updated_at = now
        msg = f"已将 {len(rows) - 1} 条同义问题合并到「{canonical.text[:24]}」下作为变体。"

    elif payload.action == "archive":
        for q in rows:
            q.pool = "archived"
            q.is_active = False
            q.updated_at = now
        msg = f"已归档停用 {len(rows)} 道问题（历史观测证据完整保留）。"

    elif payload.action == "restore":
        target_pool = payload.pool or "candidate"
        for q in rows:
            q.pool = target_pool
            q.is_active = True
            q.is_canonical = True
            q.updated_at = now
        msg = f"已恢复 {len(rows)} 道问题到「{target_pool}」监测池。"
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不支持的批量操作类型。")

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action=f"geo_questions.batch_{payload.action}",
        target_type="geo_project",
        target_id=project.id,
        detail={"count": len(rows), "cluster_id": cluster_id_out, "pool": payload.pool},
    )
    db.commit()
    return QuestionBatchActionResponse(
        affected_count=len(rows),
        action=payload.action,
        cluster_id=cluster_id_out,
        message=msg,
    )


def preview_intake(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    source_type: str = "manual",
    filename: str | None = None,
    raw_bytes: bytes | None = None,
    raw_text: str | None = None,
    rewrite_to_geo: bool = False,
    explicit_service_line: str | None = None,
    explicit_intent: str | None = None,
) -> IntakePreviewResponse:
    project = _get_project(db, current, project_id)
    if raw_bytes is None and not (raw_text and raw_text.strip()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请输入问题文本或上传 CSV / XLSX 文件。")
    if raw_bytes is not None and len(raw_bytes) > 5 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="单次上传文件不能超过 5 MB。")

    try:
        raw_entries = extract_import_rows(filename=filename, raw_bytes=raw_bytes, raw_text=raw_text)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # Load existing active + archived questions for stem & exact dedup
    existing_rows = list(
        db.scalars(
            select(GeoQuestion).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
            )
        ).all()
    )
    exact_map: dict[str, GeoQuestion] = {}
    stem_map: dict[str, GeoQuestion] = {}
    custom_service_lines: list[str] = []
    seen_sl: set[str] = set()
    for eq in existing_rows:
        exact_key = clean_question_text(eq.text).lower()
        if exact_key and (exact_key not in exact_map or eq.is_active):
            exact_map[exact_key] = eq
        if eq.normalized_stem:
            prev = stem_map.get(eq.normalized_stem)
            if prev is None or (eq.is_active and eq.is_canonical and not (prev.is_active and prev.is_canonical)):
                stem_map[eq.normalized_stem] = eq
        if eq.service_line and eq.service_line not in seen_sl:
            seen_sl.add(eq.service_line)
            custom_service_lines.append(eq.service_line)

    seen_in_batch_exact: set[str] = set()
    seen_in_batch_stem: dict[str, str] = {}
    triage_items: list[IntakeTriageItem] = []

    create_count = 0
    attach_variant_count = 0
    warning_count = 0
    blocked_count = 0

    for idx, (raw_cell, parsed_intent, parsed_prio) in enumerate(raw_entries[:1500]):
        clean = clean_question_text(raw_cell)
        if not clean:
            continue
        info = _analyze_for_project(
            project,
            clean,
            explicit_service_line=explicit_service_line,
            explicit_intent=explicit_intent or parsed_intent,
            explicit_priority=parsed_prio,
            custom_service_lines=custom_service_lines,
        )
        final_text = info.rewrite_suggestion if (rewrite_to_geo and info.is_short_seo) else clean
        was_rewritten = rewrite_to_geo and info.is_short_seo and (final_text != clean)
        exact_key = clean.lower()
        final_exact_key = final_text.lower()

        action: str
        selected = True
        matched_q_id: str | None = None
        matched_q_text = ""
        matched_archived = False

        if info.query_type == "noise":
            action = "skip_noise"
            selected = False
            blocked_count += 1
        elif exact_key in exact_map or final_exact_key in exact_map:
            mq = exact_map.get(exact_key) or exact_map[final_exact_key]
            action = "skip_duplicate"
            selected = False
            matched_q_id = mq.id
            matched_q_text = mq.text
            matched_archived = not mq.is_active
            blocked_count += 1
        elif exact_key in seen_in_batch_exact or final_exact_key in seen_in_batch_exact:
            action = "skip_duplicate"
            selected = False
            matched_q_text = "本批次内重复"
            blocked_count += 1
        elif info.query_type == "cross_city":
            action = "skip_cross_city"
            selected = False
            warning_count += 1
        elif info.normalized_stem and info.normalized_stem in stem_map:
            mq = stem_map[info.normalized_stem]
            matched_q_id = mq.id
            matched_q_text = mq.text
            matched_archived = not mq.is_active
            if mq.is_active:
                action = "attach_variant"
                selected = True
                attach_variant_count += 1
            else:
                action = "skip_duplicate"
                selected = False
                blocked_count += 1
        elif info.normalized_stem and info.normalized_stem in seen_in_batch_stem:
            action = "skip_duplicate"
            selected = False
            matched_q_text = f"与本批「{seen_in_batch_stem[info.normalized_stem]}」高度相似"
            blocked_count += 1
        else:
            action = "rewrite_create" if was_rewritten else "create"
            selected = True
            create_count += 1
            if info.query_type == "competitor":
                warning_count += 1

        seen_in_batch_exact.add(exact_key)
        seen_in_batch_exact.add(final_exact_key)
        if info.normalized_stem and action in ("create", "rewrite_create"):
            seen_in_batch_stem[info.normalized_stem] = final_text

        triage_items.append(
            IntakeTriageItem(
                index=idx,
                raw_text=clean,
                text=final_text,
                rewritten=was_rewritten,
                is_short_seo=info.is_short_seo,
                rewrite_suggestion=info.rewrite_suggestion,
                city=info.detected_city or project.city or "",
                service_line=info.service_line,
                intent=info.intent,
                priority=info.priority,  # type: ignore[arg-type]
                query_type=info.query_type,  # type: ignore[arg-type]
                cross_city_name=info.cross_city_name,
                matched_entity=info.matched_brand_or_competitor,
                normalized_stem=info.normalized_stem,
                action=action,  # type: ignore[arg-type]
                matched_question_id=matched_q_id,
                matched_question_text=matched_q_text,
                matched_is_archived=matched_archived,
                selected=selected,
            )
        )

    date_tag = utc_now().strftime("%Y%m%d")
    if source_type == "csv":
        base_name = (filename or "词表导入").rsplit(".", 1)[0][:24]
        suggested_batch = f"导入-{date_tag}-{base_name}"
        default_pool = "candidate"
    elif source_type == "fanout":
        suggested_batch = f"扇出-{date_tag}"
        default_pool = "benchmark"
    else:
        suggested_batch = f"手动-{date_tag}"
        default_pool = "benchmark" if len(triage_items) <= 10 else "candidate"

    return IntakePreviewResponse(
        filename=filename or ("pasted-text.csv" if source_type == "csv" else "manual-input"),
        source_type=source_type if source_type in ("manual", "csv", "fanout") else "manual",  # type: ignore[arg-type]
        raw_count=len(triage_items),
        create_count=create_count,
        attach_variant_count=attach_variant_count,
        warning_count=warning_count,
        blocked_count=blocked_count,
        suggested_batch=suggested_batch[:80],
        default_pool=default_pool,  # type: ignore[arg-type]
        items=triage_items,
    )


def commit_intake(
    db: Session,
    current: CurrentUser,
    project_id: str,
    payload: IntakeCommitRequest,
) -> IntakeCommitResponse:
    project = _get_project(db, current, project_id)
    source_batch = payload.source_batch.strip()[:80]
    created_ids: list[str] = []
    created_count = 0
    attached_variant_count = 0

    existing_exact = {
        clean_question_text(t).lower()
        for t in db.scalars(
            select(GeoQuestion.text).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.is_active.is_(True),
            )
        ).all()
    }

    for item in payload.items:
        clean = clean_question_text(item.text)
        if not clean or clean.lower() in existing_exact:
            continue
        existing_exact.add(clean.lower())
        info = _analyze_for_project(
            project,
            clean,
            explicit_service_line=item.service_line or None,
            explicit_intent=item.intent or None,
            explicit_priority=item.priority or None,
        )

        cluster_id: str | None = None
        is_canonical = True
        if item.action == "attach_variant" and item.attach_to_question_id:
            target = db.scalar(
                select(GeoQuestion).where(
                    GeoQuestion.id == item.attach_to_question_id,
                    GeoQuestion.org_id == current.org_id,
                    GeoQuestion.project_id == project.id,
                )
            )
            if target is not None:
                cluster = _ensure_cluster_for_canonical(
                    db, org_id=current.org_id, project_id=project.id, canonical_q=target
                )
                cluster_id = cluster.id
                is_canonical = False

        row = GeoQuestion(
            org_id=current.org_id,
            project_id=project.id,
            text=clean,
            origin_text=clean_question_text(item.origin_text) if item.origin_text else "",
            city=(item.city or info.detected_city or project.city or "").strip(),
            service_line=info.service_line,
            intent=info.intent,
            priority=item.priority or ("high" if payload.target_pool == "benchmark" else info.priority),
            source_type=payload.source_type,
            pool=payload.target_pool,
            query_type=item.query_type or info.query_type,
            cluster_id=cluster_id,
            is_canonical=is_canonical,
            normalized_stem=info.normalized_stem,
            source_batch=source_batch,
            is_active=True,
        )
        db.add(row)
        db.flush()
        created_ids.append(row.id)
        if is_canonical:
            created_count += 1
        else:
            attached_variant_count += 1

    if not created_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="所选问题均已存在或为空，未新增任何条目。")

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_questions.intake_committed",
        target_type="geo_project",
        target_id=project.id,
        detail={
            "source_type": payload.source_type,
            "target_pool": payload.target_pool,
            "source_batch": source_batch,
            "created_count": created_count,
            "attached_variant_count": attached_variant_count,
        },
    )
    db.commit()
    return IntakeCommitResponse(
        created_count=created_count,
        attached_variant_count=attached_variant_count,
        source_batch=source_batch,
        target_pool=payload.target_pool,
        created_ids=created_ids,
    )


def estimate_probe_cost(
    db: Session,
    current: CurrentUser,
    project_id: str,
    payload: EstimateCostRequest,
) -> EstimateCostResponse:
    project = _get_project(db, current, project_id)
    platforms = [p.strip() for p in payload.platforms if p and p.strip()]
    if not platforms:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请至少选择一个监测平台。")

    if payload.question_ids:
        q_ids = list(
            db.scalars(
                select(GeoQuestion.id).where(
                    GeoQuestion.org_id == current.org_id,
                    GeoQuestion.project_id == project.id,
                    GeoQuestion.is_active.is_(True),
                    GeoQuestion.id.in_(payload.question_ids),
                )
            ).all()
        )
    else:
        stmt = _apply_question_filters(
            select(GeoQuestion.id),
            org_id=current.org_id,
            project_id=project.id,
            pool=payload.pool or "all_active",
            service_line=payload.service_line,
            intent=payload.intent,
            query_type=payload.query_type,
            source_batch=payload.source_batch,
            q=payload.q,
            only_canonical=payload.only_canonical,
            recent_days=payload.recent_days,
        ).order_by(GeoQuestion.created_at.desc())
        q_ids = list(db.scalars(stmt).all())

    org = db.get(Organization, current.org_id)
    quota_total = int(org.monthly_probe_quota) if org else 3000
    quota_used = int(org.monthly_probe_used) if org else 0
    remaining = max(0, quota_total - quota_used)
    estimated = len(q_ids) * len(platforms)

    return EstimateCostResponse(
        question_count=len(q_ids),
        platform_count=len(platforms),
        estimated_probes=estimated,
        monthly_probe_quota=quota_total,
        monthly_probe_used=quota_used,
        remaining_quota=remaining,
        will_exceed_quota=estimated > remaining,
        matched_question_ids=q_ids[:2000],
    )
