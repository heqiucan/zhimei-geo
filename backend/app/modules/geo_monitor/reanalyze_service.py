"""Immutable versioned offline reanalysis, brand disambiguation config, and human review (A-line).

Strict invariants:
1. Never mutates `geo_observations.answer_text` or legacy v1 fields.
2. Every reanalysis run writes append-only rows to `geo_observation_analyses` grouped by a
   single `reanalyze_run_id`, so dashboards never mix partial old/new derivations.
3. Explicitly distinguishes `mode = 'local_rules'` (zero LLM cost) vs `'rules_plus_llm'`,
   and `fact_snapshot_mode = 'as_of_observation'` (facts valid when the answer was captured)
   vs `'current_facts'`.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.database import utc_now
from backend.app.core.models import GeoObservation, GeoObservationAnalysis, GeoProject, GeoQuestion
from backend.app.core.security import CurrentUser
from backend.app.infra.probes.parser import (
    CURRENT_ANALYSIS_VERSION,
    LEGACY_ANALYSIS_VERSION,
    analyze_answer,
)
from backend.app.modules.geo_monitor.fact_check import (
    build_fast_fact_reviewer,
    load_approved_project_facts,
)
from backend.app.modules.geo_monitor.schemas import (
    AnalysisDiffItem,
    AnalysisRunSummary,
    CityScopedAliasRule,
    DisambiguationRulesPayload,
    DisambiguationRulesResponse,
    ObservationAnalysisItem,
    ObservationAnalysisReviewRequest,
    ReanalyzeRequest,
    ReanalyzeResponse,
)


def _get_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def _normalize_disambiguation_rules(raw: dict | None) -> dict:
    data = raw if isinstance(raw, dict) else {}
    excluded: list[str] = []
    seen_ex: set[str] = set()
    for item in data.get("excluded_entities") or []:
        s = str(item or "").strip()
        if s and s not in seen_ex:
            seen_ex.add(s)
            excluded.append(s)

    scoped: list[dict] = []
    seen_alias: set[str] = set()
    for entry in data.get("city_scoped_aliases") or []:
        if not isinstance(entry, dict):
            continue
        alias = str(entry.get("alias") or "").strip()
        cities = list(dict.fromkeys(str(c).strip() for c in (entry.get("cities") or []) if str(c).strip()))
        if alias and cities and alias not in seen_alias:
            seen_alias.add(alias)
            scoped.append({"alias": alias, "cities": cities})

    return {
        "excluded_entities": excluded,
        "city_scoped_aliases": scoped,
        "require_city_match_for_ambiguous": bool(data.get("require_city_match_for_ambiguous", False)),
    }


def get_disambiguation_rules(
    db: Session, current: CurrentUser, project_id: str
) -> DisambiguationRulesResponse:
    project = _get_project(db, current, project_id)
    rules = _normalize_disambiguation_rules(project.disambiguation_rules)
    return DisambiguationRulesResponse(
        project_id=project.id,
        brand_name=project.brand_name,
        clinic_name=project.clinic_name,
        city=project.city,
        brand_aliases=list(project.brand_aliases or []),
        excluded_entities=rules["excluded_entities"],
        city_scoped_aliases=[CityScopedAliasRule(**item) for item in rules["city_scoped_aliases"]],
        require_city_match_for_ambiguous=rules["require_city_match_for_ambiguous"],
    )


def update_disambiguation_rules(
    db: Session,
    current: CurrentUser,
    project_id: str,
    payload: DisambiguationRulesPayload,
) -> DisambiguationRulesResponse:
    project = _get_project(db, current, project_id)
    normalized = _normalize_disambiguation_rules(
        {
            "excluded_entities": payload.excluded_entities,
            "city_scoped_aliases": [item.model_dump() for item in payload.city_scoped_aliases],
            "require_city_match_for_ambiguous": payload.require_city_match_for_ambiguous,
        }
    )
    project.disambiguation_rules = normalized
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_monitor.disambiguation_rules_updated",
        target_type="geo_project",
        target_id=project.id,
        detail=normalized,
    )
    db.commit()
    db.refresh(project)
    return get_disambiguation_rules(db, current, project_id)


def _extract_stored_provider_citations(obs: GeoObservation) -> list[str]:
    raw = obs.raw_payload if isinstance(obs.raw_payload, dict) else {}
    if isinstance(raw.get("provider_citation_urls"), list):
        return [str(u).strip() for u in raw["provider_citation_urls"] if str(u).strip()]
    # Fallback for historical observations: preserve URLs previously marked provider_native
    # (or explicit manual citation URLs not appearing inline in answer_text)
    urls: list[str] = []
    answer = obs.answer_text or ""
    for cit in obs.citations or []:
        if not isinstance(cit, dict):
            continue
        u = str(cit.get("url") or "").strip()
        if not u:
            continue
        if cit.get("source_type") == "provider_native" or (obs.capture_mode == "manual_app" and u not in answer):
            urls.append(u)
    return list(dict.fromkeys(urls))


def _serialize_analysis(row: GeoObservationAnalysis, q_text: str = "", platform: str = "") -> ObservationAnalysisItem:
    return ObservationAnalysisItem(
        id=row.id,
        observation_id=row.observation_id,
        question_text=q_text,
        platform=platform,
        analysis_version=row.analysis_version,
        reanalyze_run_id=row.reanalyze_run_id,
        mode=row.mode,
        fact_snapshot_mode=row.fact_snapshot_mode,
        mention_status=row.mention_status,
        mentioned=row.mentioned,
        mention_evidence=list(row.mention_evidence or []),
        brand_rank=row.brand_rank,
        competitors_found=list(row.competitors_found or []),
        competitor_ranks=dict(row.competitor_ranks or {}),
        cited=row.cited,
        official_cited=row.official_cited,
        third_party_cited=row.third_party_cited,
        provider_cited=row.provider_cited,
        inline_url_cited=row.inline_url_cited,
        risk_level=row.risk_level,
        inaccurate_flag=row.inaccurate_flag,
        inaccurate_reason=row.inaccurate_reason,
        matched_fact_ids=list(row.matched_fact_ids or []),
        human_review_status=row.human_review_status,
        human_review_note=row.human_review_note,
        reviewed_by=row.reviewed_by,
        reviewed_at=row.reviewed_at.isoformat() if row.reviewed_at else None,
        created_at=row.created_at.isoformat(),
    )


def reanalyze_project_observations(
    db: Session,
    current: CurrentUser,
    project_id: str,
    payload: ReanalyzeRequest,
) -> ReanalyzeResponse:
    """Append a new immutable versioned analysis run over stored raw observations (never edits raw rows)."""
    project = _get_project(db, current, project_id)
    q_rows = list(
        db.scalars(
            select(GeoQuestion).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
            )
        ).all()
    )
    q_map = {q.id: q for q in q_rows}
    if not q_map:
        return ReanalyzeResponse(
            reanalyze_run_id="",
            analysis_version=CURRENT_ANALYSIS_VERSION,
            baseline_version=LEGACY_ANALYSIS_VERSION,
            mode=payload.mode,
            fact_snapshot_mode=payload.fact_snapshot_mode,
            total_reanalyzed=0,
        )

    stmt = (
        select(GeoObservation)
        .where(
            GeoObservation.org_id == current.org_id,
            GeoObservation.question_id.in_(list(q_map.keys())),
            GeoObservation.status == "ok",
        )
        .order_by(GeoObservation.created_at.asc())
    )
    if payload.batch_id:
        stmt = stmt.where(GeoObservation.batch_id == payload.batch_id)
    if payload.days is not None:
        cutoff = utc_now() - timedelta(days=payload.days)
        stmt = stmt.where(GeoObservation.created_at >= cutoff)
    if payload.limit:
        stmt = stmt.limit(payload.limit)

    obs_list = list(db.scalars(stmt).all())
    if not obs_list:
        return ReanalyzeResponse(
            reanalyze_run_id="",
            analysis_version=CURRENT_ANALYSIS_VERSION,
            baseline_version=LEGACY_ANALYSIS_VERSION,
            mode=payload.mode,
            fact_snapshot_mode=payload.fact_snapshot_mode,
            total_reanalyzed=0,
        )

    run_id = f"reana_{uuid.uuid4().hex[:12]}"
    llm_reviewer = (
        build_fast_fact_reviewer(db, org_id=current.org_id, project_id=project.id)
        if payload.mode == "rules_plus_llm"
        else None
    )
    cached_current_facts = (
        load_approved_project_facts(db, org_id=current.org_id, project_id=project.id, as_of=None)
        if payload.fact_snapshot_mode == "current_facts"
        else None
    )

    newly_mentioned = 0
    removed_mentions = 0
    marked_ambiguous = 0
    marked_excluded = 0
    p0_added = 0
    p0_removed = 0
    rank_changed = 0
    sample_diffs: list[AnalysisDiffItem] = []

    for obs in obs_list:
        facts = (
            cached_current_facts
            if cached_current_facts is not None
            else load_approved_project_facts(
                db,
                org_id=current.org_id,
                project_id=project.id,
                as_of=obs.created_at,
            )
        )
        explicit_urls = _extract_stored_provider_citations(obs)
        parsed = analyze_answer(
            project=project,
            answer_text=obs.answer_text,
            explicit_citations=explicit_urls,
            approved_facts=facts,
            llm_reviewer=llm_reviewer,
        )

        review_status = "pending_review" if parsed["mention_status"] == "ambiguous" else "none"
        analysis_row = GeoObservationAnalysis(
            org_id=current.org_id,
            project_id=project.id,
            observation_id=obs.id,
            analysis_version=CURRENT_ANALYSIS_VERSION,
            reanalyze_run_id=run_id,
            mode=payload.mode,
            fact_snapshot_mode=payload.fact_snapshot_mode,
            mention_status=parsed["mention_status"],
            mentioned=bool(parsed["mentioned"]),
            mention_evidence=parsed["mention_evidence"],
            brand_rank=parsed["brand_rank"],
            competitors_found=parsed["competitors_found"],
            competitor_ranks=parsed["competitor_ranks"],
            cited=bool(parsed["cited"]),
            official_cited=bool(parsed["official_cited"]),
            third_party_cited=bool(parsed["third_party_cited"]),
            provider_cited=bool(parsed["provider_cited"]),
            inline_url_cited=bool(parsed["inline_url_cited"]),
            citations=parsed["citations"],
            matched_fact_ids=parsed["matched_fact_ids"],
            sentiment=parsed["sentiment"],
            risk_level=parsed["risk_level"],
            inaccurate_flag=bool(parsed["inaccurate_flag"]),
            inaccurate_reason=parsed["inaccurate_reason"],
            fact_check=parsed["fact_check"],
            human_review_status=review_status,
        )
        db.add(analysis_row)

        v1_mentioned = bool(obs.mentioned)
        v2_mentioned = bool(parsed["mentioned"])
        v1_p0 = obs.risk_level == "p0"
        v2_p0 = parsed["risk_level"] == "p0"

        if not v1_mentioned and v2_mentioned:
            newly_mentioned += 1
        elif v1_mentioned and not v2_mentioned:
            removed_mentions += 1
        if parsed["mention_status"] == "ambiguous":
            marked_ambiguous += 1
        elif parsed["mention_status"] == "excluded":
            marked_excluded += 1
        if not v1_p0 and v2_p0:
            p0_added += 1
        elif v1_p0 and not v2_p0:
            p0_removed += 1
        if obs.brand_rank != parsed["brand_rank"]:
            rank_changed += 1

        changed = (
            v1_mentioned != v2_mentioned
            or v1_p0 != v2_p0
            or obs.brand_rank != parsed["brand_rank"]
            or parsed["mention_status"] in ("ambiguous", "excluded")
        )
        if changed and len(sample_diffs) < 30:
            q_obj = q_map.get(obs.question_id)
            sample_diffs.append(
                AnalysisDiffItem(
                    observation_id=obs.id,
                    question_id=obs.question_id,
                    question_text=q_obj.text if q_obj else obs.question_id,
                    platform=obs.platform,
                    v1_mentioned=v1_mentioned,
                    v2_mentioned=v2_mentioned,
                    v2_mention_status=parsed["mention_status"],
                    v1_risk_level=obs.risk_level,
                    v2_risk_level=parsed["risk_level"],
                    v1_brand_rank=obs.brand_rank,
                    v2_brand_rank=parsed["brand_rank"],
                    mention_evidence=parsed["mention_evidence"],
                )
            )

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_monitor.observations_reanalyzed",
        target_type="geo_project",
        target_id=project.id,
        detail={
            "reanalyze_run_id": run_id,
            "analysis_version": CURRENT_ANALYSIS_VERSION,
            "mode": payload.mode,
            "fact_snapshot_mode": payload.fact_snapshot_mode,
            "total_reanalyzed": len(obs_list),
            "newly_mentioned": newly_mentioned,
            "removed_mentions": removed_mentions,
            "marked_ambiguous": marked_ambiguous,
            "p0_added": p0_added,
            "p0_removed": p0_removed,
        },
    )
    db.commit()

    return ReanalyzeResponse(
        reanalyze_run_id=run_id,
        analysis_version=CURRENT_ANALYSIS_VERSION,
        baseline_version=LEGACY_ANALYSIS_VERSION,
        mode=payload.mode,
        fact_snapshot_mode=payload.fact_snapshot_mode,
        total_reanalyzed=len(obs_list),
        newly_mentioned=newly_mentioned,
        removed_mentions=removed_mentions,
        marked_ambiguous=marked_ambiguous,
        marked_excluded=marked_excluded,
        p0_added=p0_added,
        p0_removed=p0_removed,
        rank_changed=rank_changed,
        sample_diffs=sample_diffs,
    )


def list_analysis_runs(
    db: Session, current: CurrentUser, project_id: str
) -> list[AnalysisRunSummary]:
    project = _get_project(db, current, project_id)
    rows = list(
        db.scalars(
            select(GeoObservationAnalysis)
            .where(
                GeoObservationAnalysis.org_id == current.org_id,
                GeoObservationAnalysis.project_id == project.id,
            )
            .order_by(GeoObservationAnalysis.created_at.desc())
            .limit(5000)
        ).all()
    )
    grouped: dict[str, list[GeoObservationAnalysis]] = defaultdict(list)
    for row in rows:
        key = row.reanalyze_run_id or f"{row.analysis_version}_inline"
        grouped[key].append(row)

    summaries: list[AnalysisRunSummary] = []
    for run_key, items in grouped.items():
        newest = items[0]
        summaries.append(
            AnalysisRunSummary(
                reanalyze_run_id=newest.reanalyze_run_id,
                analysis_version=newest.analysis_version,
                mode=newest.mode,
                fact_snapshot_mode=newest.fact_snapshot_mode,
                observation_count=len(items),
                matched_count=sum(1 for r in items if r.mentioned),
                ambiguous_count=sum(1 for r in items if r.mention_status == "ambiguous"),
                p0_count=sum(1 for r in items if r.risk_level == "p0"),
                reviewed_count=sum(1 for r in items if r.human_review_status not in ("none", "pending_review")),
                created_at=newest.created_at.isoformat(),
            )
        )
    summaries.sort(key=lambda s: s.created_at, reverse=True)
    return summaries


def list_observation_analyses(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    run_id: str | None = None,
    mention_status: str | None = None,
    pending_only: bool = False,
    limit: int = 50,
) -> list[ObservationAnalysisItem]:
    project = _get_project(db, current, project_id)
    stmt = (
        select(GeoObservationAnalysis)
        .where(
            GeoObservationAnalysis.org_id == current.org_id,
            GeoObservationAnalysis.project_id == project.id,
        )
        .order_by(GeoObservationAnalysis.created_at.desc())
    )
    if run_id:
        stmt = stmt.where(GeoObservationAnalysis.reanalyze_run_id == run_id)
    if mention_status:
        stmt = stmt.where(GeoObservationAnalysis.mention_status == mention_status)
    if pending_only:
        stmt = stmt.where(GeoObservationAnalysis.human_review_status == "pending_review")

    rows = list(db.scalars(stmt.limit(max(1, min(200, limit)))).all())
    if not rows:
        return []
    obs_ids = list({r.observation_id for r in rows})
    obs_map = {
        o.id: o
        for o in db.scalars(
            select(GeoObservation).where(GeoObservation.id.in_(obs_ids))
        ).all()
    }
    q_ids = list({o.question_id for o in obs_map.values()})
    q_map = {
        q.id: q.text
        for q in db.scalars(
            select(GeoQuestion).where(GeoQuestion.id.in_(q_ids))
        ).all()
    } if q_ids else {}

    result: list[ObservationAnalysisItem] = []
    for row in rows:
        o = obs_map.get(row.observation_id)
        q_text = q_map.get(o.question_id, "") if o else ""
        plat = o.platform if o else ""
        result.append(_serialize_analysis(row, q_text=q_text, platform=plat))
    return result


def review_observation_analysis(
    db: Session,
    current: CurrentUser,
    project_id: str,
    analysis_id: str,
    payload: ObservationAnalysisReviewRequest,
) -> ObservationAnalysisItem:
    project = _get_project(db, current, project_id)
    row = db.scalar(
        select(GeoObservationAnalysis).where(
            GeoObservationAnalysis.id == analysis_id,
            GeoObservationAnalysis.org_id == current.org_id,
            GeoObservationAnalysis.project_id == project.id,
        )
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应分析记录。")

    prev_status = row.mention_status
    prev_risk = row.risk_level
    if payload.decision == "confirmed_match":
        row.mention_status = "matched"
        row.mentioned = True
        if row.risk_level == "p1" and "同名待确认" in (row.inaccurate_reason or ""):
            row.risk_level = "none" if row.cited else "p1"
            row.inaccurate_reason = "" if row.cited else "无引用信号：已提及品牌，但未附带可核验来源链接。"
    elif payload.decision == "confirmed_false_positive":
        row.mention_status = "excluded"
        row.mentioned = False
        row.brand_rank = None
        if row.inaccurate_flag:
            row.inaccurate_flag = False
        row.risk_level = "p1"
        row.inaccurate_reason = "人工复核确认为同名误判（非本院提及）。"
    elif payload.decision == "confirmed_p0":
        row.risk_level = "p0"
        row.inaccurate_flag = True
        row.sentiment = "negative"
        if payload.note.strip():
            row.inaccurate_reason = f"人工复核确认 P0：{payload.note.strip()}"
    elif payload.decision == "dismissed_p0":
        row.inaccurate_flag = False
        row.risk_level = "none" if (row.mentioned and row.cited) else "p1"
        row.sentiment = "positive" if (row.mentioned and row.cited) else "neutral"
        row.inaccurate_reason = f"人工复核排除 P0：{payload.note.strip()}" if payload.note.strip() else ""

    row.human_review_status = payload.decision
    row.human_review_note = payload.note.strip()
    row.reviewed_by = current.user_id
    row.reviewed_at = utc_now()

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_monitor.analysis_reviewed",
        target_type="geo_observation_analysis",
        target_id=row.id,
        detail={
            "observation_id": row.observation_id,
            "decision": payload.decision,
            "prev_mention_status": prev_status,
            "next_mention_status": row.mention_status,
            "prev_risk_level": prev_risk,
            "next_risk_level": row.risk_level,
            "note": row.human_review_note,
        },
    )
    db.commit()
    db.refresh(row)

    obs = db.get(GeoObservation, row.observation_id)
    q_text = ""
    plat = ""
    if obs is not None:
        plat = obs.platform
        q_obj = db.get(GeoQuestion, obs.question_id)
        q_text = q_obj.text if q_obj else ""
    return _serialize_analysis(row, q_text=q_text, platform=plat)
