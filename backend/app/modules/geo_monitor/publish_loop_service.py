"""Publish-to-reprobe business loop service (A-line owned, Batch 2).

Connects:
1. Published content / URL (linked to B-line `geo_publications` OR standalone website URL)
   + locked target questions + locked target platforms + frozen baseline snapshot;
2. Append-only lightweight website landing audit (`geo_site_audits`, 4 separated stages);
3. Targeted `post_publish` async reprobe reusing `scheduler.py` worker & quota guard;
4. Apples-to-apples before/after comparison strictly under the SAME `analysis_version`,
   SAME question set, and SAME platform set, with auditable Markdown report & sanitized filename.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import re
from urllib.parse import urlparse

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoDraft,
    GeoMonitorBatch,
    GeoObservation,
    GeoObservationAnalysis,
    GeoProject,
    GeoPublication,
    GeoPublishCampaign,
    GeoQuestion,
    GeoSiteAudit,
    Organization,
)
from backend.app.core.security import CurrentUser
from backend.app.infra.probes.parser import (
    CURRENT_ANALYSIS_VERSION,
    LEGACY_ANALYSIS_VERSION,
    analyze_answer,
)
from backend.app.infra.probes.providers import PLATFORM_LABELS
from backend.app.modules.geo_monitor.crawler_log_service import summarize_path_crawl_evidence
from backend.app.modules.geo_monitor.job_queue import enqueue_batch_jobs
from backend.app.modules.geo_monitor.scheduler import get_monitor_runtime
from backend.app.modules.geo_monitor.schemas import (
    PublishCampaignComparisonResponse,
    PublishCampaignCreateRequest,
    PublishCampaignItem,
    PublishCampaignReprobeResponse,
    PublishMetricPeriod,
    PublishQuestionDiffItem,
    PublicationRefItem,
    SiteAuditItem,
)
from backend.app.modules.geo_monitor.service import _normalize_platforms, _serialize_batch
from backend.app.modules.geo_monitor.site_audit_service import (
    build_four_stage_status,
    run_site_audit,
    validate_public_https_url,
)

_FILENAME_UNSAFE_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def sanitize_export_filename(raw: str, suffix: str = ".md") -> str:
    """Strip path traversal, slashes, and control characters from downloadable filenames (P2-11)."""
    base = (raw or "geo-report").replace("..", "")
    base = _FILENAME_UNSAFE_RE.sub("_", base).strip(" ._")
    if not base:
        base = "geo-report"
    return f"{base[:80]}{suffix}"


def _pct(num: int, denom: int) -> float | None:
    if denom <= 0:
        return None
    return round((num / denom) * 100, 1)


def _normalize_url_for_match(url: str) -> str:
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    host = (parsed.netloc or "").lower().removeprefix("www.")
    path = (parsed.path or "").rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{host}{path}{query}"


def _url_matches_target(cited_url: str, target_url: str) -> bool:
    norm_c = _normalize_url_for_match(cited_url)
    norm_t = _normalize_url_for_match(target_url)
    if not norm_c or not norm_t:
        return False
    return norm_c == norm_t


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


def _get_campaign(
    db: Session, current: CurrentUser, project_id: str, campaign_id: str
) -> tuple[GeoProject, GeoPublishCampaign]:
    project = _get_project(db, current, project_id)
    campaign = db.scalar(
        select(GeoPublishCampaign).where(
            GeoPublishCampaign.id == campaign_id,
            GeoPublishCampaign.org_id == current.org_id,
            GeoPublishCampaign.project_id == project.id,
        )
    )
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应发布验收闭环记录。")
    return project, campaign


def _platform_labels_for_ids(platform_ids: list[str]) -> list[str]:
    labels: list[str] = []
    for pid in platform_ids:
        lbl = PLATFORM_LABELS.get(pid, pid)
        if lbl not in labels:
            labels.append(lbl)
    return labels


def _extract_provider_urls(obs: GeoObservation) -> list[str]:
    raw = obs.raw_payload if isinstance(obs.raw_payload, dict) else {}
    urls = raw.get("provider_citation_urls")
    if isinstance(urls, list):
        return [str(u).strip() for u in urls if isinstance(u, str) and u.strip()]
    out: list[str] = []
    for c in obs.citations or []:
        if isinstance(c, dict) and c.get("source_type") == "provider_native" and c.get("url"):
            out.append(str(c["url"]).strip())
    return out


def _evaluate_obs_under_version(
    db: Session,
    *,
    project: GeoProject,
    observations: list[GeoObservation],
    analysis_version: str,
) -> dict[str, dict]:
    """Evaluate every valid observation under the exact locked `analysis_version` (never mutates DB)."""
    valid_obs = [o for o in observations if o.status == "ok"]
    if not valid_obs:
        return {}

    overlay_by_obs: dict[str, GeoObservationAnalysis] = {}
    if analysis_version != LEGACY_ANALYSIS_VERSION:
        obs_ids = [o.id for o in valid_obs]
        rows = list(
            db.scalars(
                select(GeoObservationAnalysis)
                .where(
                    GeoObservationAnalysis.org_id == project.org_id,
                    GeoObservationAnalysis.project_id == project.id,
                    GeoObservationAnalysis.analysis_version == analysis_version,
                    GeoObservationAnalysis.observation_id.in_(obs_ids),
                )
                .order_by(GeoObservationAnalysis.created_at.desc())
            ).all()
        )
        for r in rows:
            if r.observation_id not in overlay_by_obs:
                overlay_by_obs[r.observation_id] = r

    evaluated: dict[str, dict] = {}
    for obs in valid_obs:
        if analysis_version == LEGACY_ANALYSIS_VERSION:
            cits = [c for c in (obs.citations or []) if isinstance(c, dict)]
            official_cited = bool(obs.official_cited) or any(bool(c.get("is_official")) for c in cits)
            provider_cited = any(c.get("source_type") == "provider_native" for c in cits)
            inline_cited = any(c.get("source_type") != "provider_native" for c in cits)
            evaluated[obs.id] = {
                "obs_id": obs.id,
                "question_id": obs.question_id,
                "platform": obs.platform,
                "mentioned": bool(obs.mentioned),
                "brand_rank": obs.brand_rank,
                "cited": bool(obs.cited),
                "official_cited": official_cited,
                "provider_cited": provider_cited,
                "inline_url_cited": inline_cited,
                "citations": cits,
                "risk_level": obs.risk_level,
            }
            continue

        ov = overlay_by_obs.get(obs.id)
        if ov is not None:
            evaluated[obs.id] = {
                "obs_id": obs.id,
                "question_id": obs.question_id,
                "platform": obs.platform,
                "mentioned": bool(ov.mentioned),
                "brand_rank": ov.brand_rank,
                "cited": bool(ov.cited),
                "official_cited": bool(ov.official_cited),
                "provider_cited": bool(ov.provider_cited),
                "inline_url_cited": bool(ov.inline_url_cited),
                "citations": [c for c in (ov.citations or []) if isinstance(c, dict)],
                "risk_level": ov.risk_level,
            }
        else:
            # Deterministic local rules_v2 evaluation without mutating geo_observations
            parsed = analyze_answer(
                project=project,
                answer_text=obs.answer_text or "",
                explicit_citations=_extract_provider_urls(obs),
            )
            evaluated[obs.id] = {
                "obs_id": obs.id,
                "question_id": obs.question_id,
                "platform": obs.platform,
                "mentioned": bool(parsed["mentioned"]),
                "brand_rank": parsed["brand_rank"],
                "cited": bool(parsed["cited"]),
                "official_cited": bool(parsed["official_cited"]),
                "provider_cited": bool(parsed["provider_cited"]),
                "inline_url_cited": bool(parsed["inline_url_cited"]),
                "citations": parsed["citations"],
                "risk_level": parsed["risk_level"],
            }
    return evaluated


def _aggregate_period_snapshot(
    *,
    observations: list[GeoObservation],
    evaluated_map: dict[str, dict],
    target_question_ids: list[str],
    target_platform_labels: list[str],
    target_url: str,
    q_text_map: dict[str, str],
) -> dict:
    """Compute strictly scoped (question_id, platform) cross-section metrics."""
    q_set = set(target_question_ids)
    p_set = set(target_platform_labels)
    scoped = [o for o in observations if o.question_id in q_set and o.platform in p_set]
    valid = [o for o in scoped if o.status == "ok"]
    failed = [o for o in scoped if o.status != "ok"]

    # Latest valid observation per (question_id, platform)
    latest_by_pair: dict[tuple[str, str], dict] = {}
    for o in sorted(valid, key=lambda x: x.created_at):
        ev = evaluated_map.get(o.id)
        if ev is not None:
            latest_by_pair[(o.question_id, o.platform)] = ev

    snap_items = list(latest_by_pair.values())
    snap_cnt = len(snap_items)
    expected_pairs = len(target_question_ids) * len(target_platform_labels)

    mentions = sum(1 for x in snap_items if x["mentioned"])
    citations = sum(1 for x in snap_items if x["cited"])
    official_cites = sum(1 for x in snap_items if x["official_cited"])
    provider_cites = sum(1 for x in snap_items if x["provider_cited"])
    inline_cites = sum(1 for x in snap_items if x["inline_url_cited"])
    p0_cnt = sum(1 for x in snap_items if x["risk_level"] == "p0")

    target_url_hits = 0
    for x in snap_items:
        if any(_url_matches_target(str(c.get("url") or ""), target_url) for c in x["citations"]):
            target_url_hits += 1

    ranks = [int(x["brand_rank"]) for x in snap_items if x["brand_rank"] is not None]
    avg_rank = round(sum(ranks) / len(ranks), 2) if ranks else None
    top1 = sum(1 for r in ranks if r == 1)
    top3 = sum(1 for r in ranks if r <= 3)

    per_question: dict[str, dict] = {}
    for qid in target_question_ids:
        q_snaps = [x for x in snap_items if x["question_id"] == qid]
        q_ranks = [int(x["brand_rank"]) for x in q_snaps if x["brand_rank"] is not None]
        q_url_hits = sum(
            1
            for x in q_snaps
            if any(_url_matches_target(str(c.get("url") or ""), target_url) for c in x["citations"])
        )
        per_question[qid] = {
            "question_id": qid,
            "question_text": q_text_map.get(qid, qid),
            "pair_count": len(q_snaps),
            "mention_rate": _pct(sum(1 for x in q_snaps if x["mentioned"]), len(q_snaps)),
            "official_citation_rate": _pct(
                sum(1 for x in q_snaps if x["official_cited"]), len(q_snaps)
            ),
            "target_url_cited_count": q_url_hits,
            "avg_rank": round(sum(q_ranks) / len(q_ranks), 2) if q_ranks else None,
            "p0_count": sum(1 for x in q_snaps if x["risk_level"] == "p0"),
        }

    return {
        "expected_pairs": expected_pairs,
        "snapshot_pair_count": snap_cnt,
        "valid_sample_count": len(valid),
        "failed_sample_count": len(failed),
        "failure_rate": _pct(len(failed), len(valid) + len(failed)),
        "sampling_coverage_rate": min(100.0, _pct(snap_cnt, expected_pairs) or 0.0)
        if expected_pairs > 0
        else None,
        "mention_rate": _pct(mentions, snap_cnt),
        "citation_rate": _pct(citations, snap_cnt),
        "official_citation_rate": _pct(official_cites, snap_cnt),
        "provider_citation_rate": _pct(provider_cites, snap_cnt),
        "inline_url_citation_rate": _pct(inline_cites, snap_cnt),
        "target_url_cited_count": target_url_hits,
        "official_domain_cited_count": official_cites,
        "avg_brand_rank": avg_rank,
        "top1_rank_rate": _pct(top1, snap_cnt),
        "top3_rank_rate": _pct(top3, snap_cnt),
        "ranked_sample_count": len(ranks),
        "p0_count": p0_cnt,
        "p0_rate": _pct(p0_cnt, snap_cnt),
        "sample_ids": [x["obs_id"] for x in snap_items],
        "per_question": per_question,
    }


def _serialize_audit(audit: GeoSiteAudit) -> SiteAuditItem:
    return SiteAuditItem(
        id=audit.id,
        campaign_id=audit.campaign_id,
        target_url=audit.target_url,
        http_status=audit.http_status,
        final_url=audit.final_url,
        content_type=audit.content_type,
        page_accessible=bool(audit.page_accessible),
        page_access_status=audit.page_access_status,
        page_access_detail=audit.page_access_detail,
        content_published=bool(audit.content_published),
        jsonld_found=bool(audit.jsonld_found),
        jsonld_valid=bool(audit.jsonld_valid),
        jsonld_types=list(audit.jsonld_types or []),
        jsonld_matches_facts=bool(audit.jsonld_matches_facts),
        llms_txt_url=audit.llms_txt_url,
        llms_txt_status=audit.llms_txt_status,
        llms_txt_detail=audit.llms_txt_detail,
        robots_txt_status=audit.robots_txt_status,
        robots_rules=dict(audit.robots_rules or {}),
        editorial_suggestions=list(audit.editorial_suggestions or []),
        checks=list(audit.checks or []),
        created_at=audit.created_at.isoformat(),
    )


def _serialize_campaign(
    db: Session,
    *,
    project: GeoProject,
    campaign: GeoPublishCampaign,
) -> PublishCampaignItem:
    latest_audit = db.get(GeoSiteAudit, campaign.latest_audit_id) if campaign.latest_audit_id else None
    reprobe_batch = (
        db.get(GeoMonitorBatch, campaign.reprobe_batch_id) if campaign.reprobe_batch_id else None
    )

    target_url_hits = 0
    official_domain_hits = 0
    if reprobe_batch is not None and reprobe_batch.status not in ("queued", "running", "cancelling"):
        reprobe_obs = list(
            db.scalars(
                select(GeoObservation).where(
                    GeoObservation.org_id == project.org_id,
                    GeoObservation.batch_id == reprobe_batch.id,
                )
            ).all()
        )
        eval_map = _evaluate_obs_under_version(
            db,
            project=project,
            observations=reprobe_obs,
            analysis_version=campaign.baseline_analysis_version,
        )
        agg = _aggregate_period_snapshot(
            observations=reprobe_obs,
            evaluated_map=eval_map,
            target_question_ids=list(campaign.target_question_ids or []),
            target_platform_labels=_platform_labels_for_ids(list(campaign.target_platforms or [])),
            target_url=campaign.published_url,
            q_text_map={},
        )
        target_url_hits = agg["target_url_cited_count"]
        official_domain_hits = agg["official_domain_cited_count"]

    crawl_evidence = summarize_path_crawl_evidence(
        db,
        org_id=project.org_id,
        project_id=project.id,
        target_url=campaign.published_url,
    )
    stages = build_four_stage_status(
        latest_audit=latest_audit,
        reprobe_batch_status=reprobe_batch.status if reprobe_batch else None,
        target_url_cited_count=target_url_hits,
        official_domain_cited_count=official_domain_hits,
        crawl_evidence=crawl_evidence,
    )

    return PublishCampaignItem(
        id=campaign.id,
        project_id=campaign.project_id,
        publication_id=campaign.publication_id,
        draft_id=campaign.draft_id,
        revision_id=campaign.revision_id,
        title=campaign.title,
        channel=campaign.channel,
        published_url=campaign.published_url,
        published_at=campaign.published_at.isoformat(),
        target_question_ids=list(campaign.target_question_ids or []),
        target_platforms=list(campaign.target_platforms or []),
        baseline_analysis_version=campaign.baseline_analysis_version,
        baseline_window_days=campaign.baseline_window_days,
        baseline_cutoff_at=campaign.baseline_cutoff_at.isoformat(),
        baseline_snapshot=dict(campaign.baseline_snapshot or {}),
        latest_audit=_serialize_audit(latest_audit) if latest_audit else None,
        reprobe_batch_id=campaign.reprobe_batch_id,
        reprobe_batch_status=reprobe_batch.status if reprobe_batch else None,
        reprobe_batch_ids=list(campaign.reprobe_batch_ids or []),
        four_stage_status=stages,
        notes=campaign.notes,
        created_at=campaign.created_at.isoformat(),
        updated_at=campaign.updated_at.isoformat(),
    )


def list_project_publications_ref(
    db: Session, current: CurrentUser, project_id: str
) -> list[PublicationRefItem]:
    """Read-only bridge listing existing B-line `geo_publications` so A-line can link them seamlessly."""
    project = _get_project(db, current, project_id)
    rows = db.execute(
        select(GeoPublication, GeoDraft)
        .join(GeoDraft, GeoDraft.id == GeoPublication.draft_id)
        .where(
            GeoPublication.org_id == current.org_id,
            GeoDraft.project_id == project.id,
        )
        .order_by(GeoPublication.published_at.desc())
        .limit(100)
    ).all()
    return [
        PublicationRefItem(
            publication_id=pub.id,
            draft_id=draft.id,
            revision_id=pub.revision_id,
            question_id=draft.question_id,
            title=draft.title,
            channel=pub.channel,
            published_url=pub.published_url,
            published_at=pub.published_at.isoformat(),
        )
        for pub, draft in rows
    ]


def list_publish_campaigns(
    db: Session, current: CurrentUser, project_id: str
) -> list[PublishCampaignItem]:
    project = _get_project(db, current, project_id)
    campaigns = list(
        db.scalars(
            select(GeoPublishCampaign)
            .where(
                GeoPublishCampaign.org_id == current.org_id,
                GeoPublishCampaign.project_id == project.id,
            )
            .order_by(GeoPublishCampaign.created_at.desc())
            .limit(100)
        ).all()
    )
    return [_serialize_campaign(db, project=project, campaign=c) for c in campaigns]


def create_publish_campaign(
    db: Session,
    current: CurrentUser,
    project_id: str,
    payload: PublishCampaignCreateRequest,
) -> PublishCampaignItem:
    project = _get_project(db, current, project_id)

    pub_id: str | None = None
    draft_id: str | None = None
    revision_id: str | None = None
    published_url = (payload.published_url or "").strip()
    title = (payload.title or "").strip()
    channel = (payload.channel or "official_web").strip() or "official_web"
    published_at = utc_now()
    question_ids = list(dict.fromkeys(q.strip() for q in (payload.target_question_ids or []) if q.strip()))

    if payload.publication_id:
        row = db.execute(
            select(GeoPublication, GeoDraft)
            .join(GeoDraft, GeoDraft.id == GeoPublication.draft_id)
            .where(
                GeoPublication.id == payload.publication_id,
                GeoPublication.org_id == current.org_id,
                GeoDraft.project_id == project.id,
            )
        ).first()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="找不到对应的内容发布记录，请确认属于当前项目。",
            )
        pub_obj, draft_obj = row
        pub_id = pub_obj.id
        draft_id = draft_obj.id
        revision_id = pub_obj.revision_id
        published_url = published_url or pub_obj.published_url
        title = title or draft_obj.title
        channel = pub_obj.channel or channel
        published_at = pub_obj.published_at
        if draft_obj.question_id and draft_obj.question_id not in question_ids:
            question_ids.insert(0, draft_obj.question_id)

    if not published_url:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="请填写已发布页面的 https:// 链接。")
    try:
        published_url = validate_public_https_url(published_url, resolve_dns=False)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    if not title:
        title = f"发布验收 · {urlparse(published_url).path or urlparse(published_url).netloc}"

    if not question_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="请至少绑定 1 个目标监测问题，以便锁定基线与发布后复测。",
        )

    # Validate all bound questions belong to this org & project
    matched_qs = list(
        db.scalars(
            select(GeoQuestion).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.id.in_(question_ids),
            )
        ).all()
    )
    if len(matched_qs) != len(question_ids):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="部分绑定的目标问题不存在或不属于当前项目。",
        )
    q_text_map = {q.id: q.text for q in matched_qs}

    platforms = _normalize_platforms(payload.target_platforms)
    platform_labels = _platform_labels_for_ids(platforms)
    analysis_version = (
        payload.baseline_analysis_version
        if payload.baseline_analysis_version in (LEGACY_ANALYSIS_VERSION, CURRENT_ANALYSIS_VERSION)
        else CURRENT_ANALYSIS_VERSION
    )
    window_days = payload.baseline_window_days
    cutoff_at = utc_now()
    window_start = cutoff_at - timedelta(days=window_days)

    # Freeze baseline observations up to cutoff_at under locked analysis_version
    baseline_obs = list(
        db.scalars(
            select(GeoObservation)
            .where(
                GeoObservation.org_id == current.org_id,
                GeoObservation.question_id.in_(question_ids),
                GeoObservation.platform.in_(platform_labels),
                GeoObservation.created_at >= window_start,
                GeoObservation.created_at <= cutoff_at,
            )
            .order_by(GeoObservation.created_at.asc())
        ).all()
    )
    eval_map = _evaluate_obs_under_version(
        db,
        project=project,
        observations=baseline_obs,
        analysis_version=analysis_version,
    )
    baseline_snapshot = _aggregate_period_snapshot(
        observations=baseline_obs,
        evaluated_map=eval_map,
        target_question_ids=question_ids,
        target_platform_labels=platform_labels,
        target_url=published_url,
        q_text_map=q_text_map,
    )
    baseline_snapshot["window_start"] = window_start.isoformat()
    baseline_snapshot["window_end"] = cutoff_at.isoformat()

    campaign = GeoPublishCampaign(
        org_id=current.org_id,
        project_id=project.id,
        publication_id=pub_id,
        draft_id=draft_id,
        revision_id=revision_id,
        title=title[:200],
        channel=channel[:32],
        published_url=published_url[:500],
        published_at=published_at,
        target_question_ids=question_ids,
        target_platforms=platforms,
        baseline_analysis_version=analysis_version,
        baseline_window_days=window_days,
        baseline_cutoff_at=cutoff_at,
        baseline_snapshot=baseline_snapshot,
        notes=(payload.notes or "").strip(),
        created_by=current.user_id,
    )
    db.add(campaign)
    db.flush()

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_monitor.publish_loop_created",
        target_type="geo_publish_campaign",
        target_id=campaign.id,
        detail={
            "published_url": published_url,
            "publication_id": pub_id,
            "question_count": len(question_ids),
            "platforms": platforms,
            "baseline_analysis_version": analysis_version,
            "baseline_pairs": baseline_snapshot["snapshot_pair_count"],
        },
    )
    db.commit()
    db.refresh(campaign)
    return _serialize_campaign(db, project=project, campaign=campaign)


def trigger_publish_site_audit(
    db: Session,
    current: CurrentUser,
    project_id: str,
    campaign_id: str,
    *,
    resolve_dns: bool = True,
) -> SiteAuditItem:
    project, campaign = _get_campaign(db, current, project_id, campaign_id)
    audit = run_site_audit(
        db,
        project=project,
        target_url=campaign.published_url,
        campaign_id=campaign.id,
        audited_by=current.user_id,
        resolve_dns=resolve_dns,
    )
    campaign.latest_audit_id = audit.id
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_monitor.publish_site_audited",
        target_type="geo_publish_campaign",
        target_id=campaign.id,
        detail={
            "audit_id": audit.id,
            "target_url": audit.target_url,
            "page_accessible": audit.page_accessible,
            "page_access_status": audit.page_access_status,
            "content_published": audit.content_published,
            "jsonld_valid": audit.jsonld_valid,
            "llms_txt_status": audit.llms_txt_status,
        },
    )
    db.commit()
    db.refresh(audit)
    return _serialize_audit(audit)


def trigger_publish_reprobe(
    db: Session,
    current: CurrentUser,
    project_id: str,
    campaign_id: str,
) -> PublishCampaignReprobeResponse:
    project, campaign = _get_campaign(db, current, project_id, campaign_id)

    if campaign.reprobe_batch_id:
        existing_batch = db.get(GeoMonitorBatch, campaign.reprobe_batch_id)
        if existing_batch and existing_batch.status in ("queued", "running", "cancelling"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该发布闭环已有正在执行的复测批次，请等待完成后再发起新复测。",
            )

    question_ids = list(campaign.target_question_ids or [])
    questions = list(
        db.scalars(
            select(GeoQuestion).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.id.in_(question_ids),
            )
        ).all()
    )
    if not questions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该发布闭环绑定的目标问题不存在，无法发起复测。",
        )

    platforms = _normalize_platforms(list(campaign.target_platforms or []))
    planned = len(questions) * len(platforms)
    org = db.get(Organization, current.org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到所属企业账号。")
    if org.monthly_probe_used + planned > org.monthly_probe_quota:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"本月剩余监测额度不足（本次发布复测需 {planned} 条，"
                f"剩余 {max(0, org.monthly_probe_quota - org.monthly_probe_used)} 条）。"
            ),
        )

    batch = GeoMonitorBatch(
        org_id=current.org_id,
        project_id=project.id,
        capture_mode="api_auto",
        platforms=platforms,
        question_snapshot=[{"id": q.id, "text": q.text, "intent": q.intent, "city": q.city} for q in questions],
        status="queued",
        total_count=planned,
        valid_count=0,
        failed_count=0,
        schedule_id=None,
        trigger_source="post_publish",
        created_by=current.user_id,
    )
    db.add(batch)
    db.flush()
    enqueue_batch_jobs(
        db,
        batch=batch,
        jobs=[
            {
                "question_id": q.id,
                "question_text": q.text,
                "city": q.city or project.city or "",
                "platform_id": str(pid),
            }
            for q in questions
            for pid in platforms
        ],
    )

    campaign.reprobe_batch_id = batch.id
    history_ids = list(campaign.reprobe_batch_ids or [])
    history_ids.append(batch.id)
    campaign.reprobe_batch_ids = history_ids

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_monitor.publish_reprobe_queued",
        target_type="geo_publish_campaign",
        target_id=campaign.id,
        detail={
            "batch_id": batch.id,
            "planned": planned,
            "platforms": platforms,
            "question_count": len(questions),
            "trigger_source": "post_publish",
        },
    )
    db.commit()
    db.refresh(batch)
    db.refresh(campaign)

    get_monitor_runtime().submit_batch(batch.id)
    return PublishCampaignReprobeResponse(
        campaign=_serialize_campaign(db, project=project, campaign=campaign),
        batch=_serialize_batch(batch, p0_count=0),
    )


def _round_delta(after: float | None, before: float | None) -> float | None:
    if after is None or before is None:
        return None
    return round(after - before, 2)


def _build_comparison_markdown(
    *,
    project: GeoProject,
    campaign: GeoPublishCampaign,
    baseline: PublishMetricPeriod,
    reprobe: PublishMetricPeriod | None,
    deltas: dict,
    per_question_diffs: list[PublishQuestionDiffItem],
    four_stage_status: list[dict],
    audit_metadata: dict,
) -> str:
    def _fmt_pct(val: float | None) -> str:
        return "—" if val is None else f"{val}%"

    def _fmt_rank(val: float | None) -> str:
        return "—" if val is None else f"第 {val} 位"

    def _fmt_pp(val: float | None) -> str:
        if val is None:
            return "—"
        return f"{'+' if val >= 0 else ''}{val}pp"

    lines = [
        f"# {project.brand_name} · 发布后同口径复测对照报告",
        "",
        f"- **发布追踪标题**：{campaign.title}",
        f"- **发布链接**：{campaign.published_url}",
        f"- **发布渠道**：{campaign.channel}",
        f"- **发布时间**：{campaign.published_at.isoformat()}",
        f"- **生成时间**：{audit_metadata['generated_at']}",
        f"- **锁定分析口径**：`{audit_metadata['analysis_version']}`（基线与复测严格采用同一规则版本、同一问题集、同一平台集）",
        f"- **基线时间窗**：{audit_metadata['baseline_window_start']} ~ {audit_metadata['baseline_cutoff_at']}",
        f"- **复测批次**：`{audit_metadata['reprobe_batch_id'] or '尚未复测'}`（触发来源：`post_publish` / 采集方式：`{audit_metadata['capture_mode']}`）",
        "",
        "> **口径与归因说明**：本报告展示发布前后在固定问题集与固定平台上的实测变化，已排除算法版本切换与问题集漂移干扰；但外部 AI 回答受平台索引与模型波动影响，观察到的变化不等同于 100% 因果归因。",
        "",
        "## 一、四段独立验证状态",
        "",
    ]
    for st in four_stage_status:
        lines.append(f"- **{st['label']}**：`{st['status']}` — {st['detail']}")

    rank_delta = deltas.get("avg_brand_rank_delta")
    if rank_delta is None:
        rank_delta_str = "—"
    elif rank_delta > 0:
        rank_delta_str = f"提升 {rank_delta} 位"
    else:
        rank_delta_str = f"变化 {rank_delta} 位"

    url_delta = deltas.get("target_url_cited_delta")
    if url_delta is None:
        url_delta_str = "—"
    else:
        url_delta_str = f"{'+' if url_delta >= 0 else ''}{url_delta}"

    p0_delta = deltas.get("p0_count_delta")
    p0_delta_str = "—" if p0_delta is None else f"{'+' if p0_delta >= 0 else ''}{p0_delta}"

    reprobe_pair_str = (
        f"{reprobe.snapshot_pair_count}/{reprobe.expected_pairs}（覆盖 {_fmt_pct(reprobe.sampling_coverage_rate)}）"
        if reprobe
        else "待复测"
    )
    reprobe_fail_str = (
        f"{_fmt_pct(reprobe.failure_rate)}（{reprobe.failed_sample_count} 条）"
        if reprobe
        else "—"
    )

    lines.extend(
        [
            "",
            "## 二、同口径前后核心指标对比",
            "",
            "| 指标 | 发布前基线 | 发布后复测 | 变化 |",
            "|---|---|---|---|",
            f"| 有效截面（题×平台） | {baseline.snapshot_pair_count}/{baseline.expected_pairs}（覆盖 {_fmt_pct(baseline.sampling_coverage_rate)}） | {reprobe_pair_str} | — |",
            f"| 采样失败率 | {_fmt_pct(baseline.failure_rate)}（{baseline.failed_sample_count} 条） | {reprobe_fail_str} | — |",
            f"| 品牌提及率 | {_fmt_pct(baseline.mention_rate)} | {_fmt_pct(reprobe.mention_rate) if reprobe else '—'} | {_fmt_pp(deltas.get('mention_rate_pp'))} |",
            f"| 明确推荐位次均值 | {_fmt_rank(baseline.avg_brand_rank)} | {_fmt_rank(reprobe.avg_brand_rank) if reprobe else '—'} | {rank_delta_str} |",
            f"| 有效引用率 | {_fmt_pct(baseline.citation_rate)} | {_fmt_pct(reprobe.citation_rate) if reprobe else '—'} | {_fmt_pp(deltas.get('citation_rate_pp'))} |",
            f"| 官网引用率 | {_fmt_pct(baseline.official_citation_rate)} | {_fmt_pct(reprobe.official_citation_rate) if reprobe else '—'} | {_fmt_pp(deltas.get('official_citation_rate_pp'))} |",
            f"| 平台原生搜索引用率 | {_fmt_pct(baseline.provider_citation_rate)} | {_fmt_pct(reprobe.provider_citation_rate) if reprobe else '—'} | {_fmt_pp(deltas.get('provider_citation_rate_pp'))} |",
            f"| 命中本次发布 URL 次数 | {baseline.target_url_cited_count} | {reprobe.target_url_cited_count if reprobe else '—'} | {url_delta_str} |",
            f"| 高危 P0 事实冲突数 | {baseline.p0_count} | {reprobe.p0_count if reprobe else '—'} | {p0_delta_str} |",
            "",
            "## 三、逐题前后对照明细",
            "",
            "| 目标问题 | 基线提及率 | 复测提及率 | 提及变化 | 基线位次 | 复测位次 | 命中发布 URL | P0 变化 |",
            "|---|---|---|---|---|---|---|---|",
        ]
    )
    for row in per_question_diffs:
        safe_q = row.question_text.replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {safe_q} | {_fmt_pct(row.baseline_mention_rate)} | {_fmt_pct(row.reprobe_mention_rate)} | "
            f"{_fmt_pp(row.mention_delta_pp)} | {_fmt_rank(row.baseline_avg_rank)} | {_fmt_rank(row.reprobe_avg_rank)} | "
            f"{row.reprobe_target_url_cited_count} 次 | {row.baseline_p0_count} → {row.reprobe_p0_count} |"
        )

    lines.extend(
        [
            "",
            "## 四、可审计样本索引",
            "",
            f"- 基线截面样本 ID（{len(audit_metadata['baseline_sample_ids'])} 条）：`{', '.join(audit_metadata['baseline_sample_ids'][:50]) or '无'}`",
            f"- 复测截面样本 ID（{len(audit_metadata['reprobe_sample_ids'])} 条）：`{', '.join(audit_metadata['reprobe_sample_ids'][:50]) or '无'}`",
            "",
        ]
    )
    return "\n".join(lines)


def get_publish_comparison(
    db: Session,
    current: CurrentUser,
    project_id: str,
    campaign_id: str,
    *,
    reprobe_batch_id: str | None = None,
) -> PublishCampaignComparisonResponse:
    project, campaign = _get_campaign(db, current, project_id, campaign_id)

    question_ids = list(campaign.target_question_ids or [])
    platform_labels = _platform_labels_for_ids(list(campaign.target_platforms or []))
    qs = list(
        db.scalars(
            select(GeoQuestion).where(
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoQuestion.id.in_(question_ids),
            )
        ).all()
    )
    q_text_map = {q.id: q.text for q in qs}

    b_raw = dict(campaign.baseline_snapshot or {})
    baseline_period = PublishMetricPeriod(
        expected_pairs=int(b_raw.get("expected_pairs") or len(question_ids) * len(platform_labels)),
        snapshot_pair_count=int(b_raw.get("snapshot_pair_count") or 0),
        valid_sample_count=int(b_raw.get("valid_sample_count") or 0),
        failed_sample_count=int(b_raw.get("failed_sample_count") or 0),
        failure_rate=b_raw.get("failure_rate"),
        sampling_coverage_rate=b_raw.get("sampling_coverage_rate"),
        mention_rate=b_raw.get("mention_rate"),
        citation_rate=b_raw.get("citation_rate"),
        official_citation_rate=b_raw.get("official_citation_rate"),
        provider_citation_rate=b_raw.get("provider_citation_rate"),
        inline_url_citation_rate=b_raw.get("inline_url_citation_rate"),
        target_url_cited_count=int(b_raw.get("target_url_cited_count") or 0),
        official_domain_cited_count=int(b_raw.get("official_domain_cited_count") or 0),
        avg_brand_rank=b_raw.get("avg_brand_rank"),
        top1_rank_rate=b_raw.get("top1_rank_rate"),
        top3_rank_rate=b_raw.get("top3_rank_rate"),
        ranked_sample_count=int(b_raw.get("ranked_sample_count") or 0),
        p0_count=int(b_raw.get("p0_count") or 0),
        p0_rate=b_raw.get("p0_rate"),
        sample_ids=list(b_raw.get("sample_ids") or []),
    )

    target_batch_id = reprobe_batch_id or campaign.reprobe_batch_id
    reprobe_batch: GeoMonitorBatch | None = None
    if target_batch_id:
        reprobe_batch = db.scalar(
            select(GeoMonitorBatch).where(
                GeoMonitorBatch.id == target_batch_id,
                GeoMonitorBatch.org_id == current.org_id,
                GeoMonitorBatch.project_id == project.id,
            )
        )

    reprobe_period: PublishMetricPeriod | None = None
    reprobe_per_q: dict[str, dict] = {}
    if reprobe_batch is not None:
        r_obs = list(
            db.scalars(
                select(GeoObservation)
                .where(
                    GeoObservation.org_id == current.org_id,
                    GeoObservation.batch_id == reprobe_batch.id,
                )
                .order_by(GeoObservation.created_at.asc())
            ).all()
        )
        eval_map = _evaluate_obs_under_version(
            db,
            project=project,
            observations=r_obs,
            analysis_version=campaign.baseline_analysis_version,
        )
        r_raw = _aggregate_period_snapshot(
            observations=r_obs,
            evaluated_map=eval_map,
            target_question_ids=question_ids,
            target_platform_labels=platform_labels,
            target_url=campaign.published_url,
            q_text_map=q_text_map,
        )
        reprobe_per_q = r_raw["per_question"]
        reprobe_period = PublishMetricPeriod(
            expected_pairs=r_raw["expected_pairs"],
            snapshot_pair_count=r_raw["snapshot_pair_count"],
            valid_sample_count=r_raw["valid_sample_count"],
            failed_sample_count=r_raw["failed_sample_count"],
            failure_rate=r_raw["failure_rate"],
            sampling_coverage_rate=r_raw["sampling_coverage_rate"],
            mention_rate=r_raw["mention_rate"],
            citation_rate=r_raw["citation_rate"],
            official_citation_rate=r_raw["official_citation_rate"],
            provider_citation_rate=r_raw["provider_citation_rate"],
            inline_url_citation_rate=r_raw["inline_url_citation_rate"],
            target_url_cited_count=r_raw["target_url_cited_count"],
            official_domain_cited_count=r_raw["official_domain_cited_count"],
            avg_brand_rank=r_raw["avg_brand_rank"],
            top1_rank_rate=r_raw["top1_rank_rate"],
            top3_rank_rate=r_raw["top3_rank_rate"],
            ranked_sample_count=r_raw["ranked_sample_count"],
            p0_count=r_raw["p0_count"],
            p0_rate=r_raw["p0_rate"],
            sample_ids=r_raw["sample_ids"],
        )

    deltas: dict[str, float | int | None] = {
        "mention_rate_pp": _round_delta(
            reprobe_period.mention_rate if reprobe_period else None, baseline_period.mention_rate
        ),
        "citation_rate_pp": _round_delta(
            reprobe_period.citation_rate if reprobe_period else None, baseline_period.citation_rate
        ),
        "official_citation_rate_pp": _round_delta(
            reprobe_period.official_citation_rate if reprobe_period else None,
            baseline_period.official_citation_rate,
        ),
        "provider_citation_rate_pp": _round_delta(
            reprobe_period.provider_citation_rate if reprobe_period else None,
            baseline_period.provider_citation_rate,
        ),
        # Positive rank delta = moved UP (e.g. rank 4 -> rank 2 = +2.0)
        "avg_brand_rank_delta": (
            round(baseline_period.avg_brand_rank - reprobe_period.avg_brand_rank, 2)
            if (
                reprobe_period
                and reprobe_period.avg_brand_rank is not None
                and baseline_period.avg_brand_rank is not None
            )
            else None
        ),
        "p0_count_delta": (
            reprobe_period.p0_count - baseline_period.p0_count if reprobe_period else None
        ),
        "target_url_cited_delta": (
            reprobe_period.target_url_cited_count - baseline_period.target_url_cited_count
            if reprobe_period
            else None
        ),
    }

    baseline_per_q = b_raw.get("per_question") if isinstance(b_raw.get("per_question"), dict) else {}
    per_question_diffs: list[PublishQuestionDiffItem] = []
    for qid in question_ids:
        bq = baseline_per_q.get(qid) or {}
        rq = reprobe_per_q.get(qid) or {}
        bm = bq.get("mention_rate")
        rm = rq.get("mention_rate") if reprobe_period else None
        per_question_diffs.append(
            PublishQuestionDiffItem(
                question_id=qid,
                question_text=q_text_map.get(qid, bq.get("question_text") or qid),
                baseline_pair_count=int(bq.get("pair_count") or 0),
                reprobe_pair_count=int(rq.get("pair_count") or 0) if reprobe_period else 0,
                baseline_mention_rate=bm,
                reprobe_mention_rate=rm,
                mention_delta_pp=_round_delta(rm, bm),
                baseline_avg_rank=bq.get("avg_rank"),
                reprobe_avg_rank=rq.get("avg_rank") if reprobe_period else None,
                baseline_official_citation_rate=bq.get("official_citation_rate"),
                reprobe_official_citation_rate=rq.get("official_citation_rate") if reprobe_period else None,
                baseline_target_url_cited_count=int(bq.get("target_url_cited_count") or 0),
                reprobe_target_url_cited_count=int(rq.get("target_url_cited_count") or 0) if reprobe_period else 0,
                baseline_p0_count=int(bq.get("p0_count") or 0),
                reprobe_p0_count=int(rq.get("p0_count") or 0) if reprobe_period else 0,
            )
        )

    latest_audit = db.get(GeoSiteAudit, campaign.latest_audit_id) if campaign.latest_audit_id else None
    crawl_evidence = summarize_path_crawl_evidence(
        db,
        org_id=project.org_id,
        project_id=project.id,
        target_url=campaign.published_url,
    )
    four_stage = build_four_stage_status(
        latest_audit=latest_audit,
        reprobe_batch_status=reprobe_batch.status if reprobe_batch else None,
        target_url_cited_count=reprobe_period.target_url_cited_count if reprobe_period else 0,
        official_domain_cited_count=reprobe_period.official_domain_cited_count if reprobe_period else 0,
        crawl_evidence=crawl_evidence,
    )

    generated_at = utc_now().isoformat()
    audit_metadata = {
        "generated_at": generated_at,
        "analysis_version": campaign.baseline_analysis_version,
        "baseline_window_start": b_raw.get("window_start")
        or (campaign.baseline_cutoff_at - timedelta(days=campaign.baseline_window_days)).isoformat(),
        "baseline_cutoff_at": campaign.baseline_cutoff_at.isoformat(),
        "reprobe_batch_id": reprobe_batch.id if reprobe_batch else "",
        "reprobe_batch_status": reprobe_batch.status if reprobe_batch else "",
        "reprobe_finished_at": reprobe_batch.finished_at.isoformat()
        if (reprobe_batch and reprobe_batch.finished_at)
        else "",
        "capture_mode": reprobe_batch.capture_mode if reprobe_batch else "api_auto",
        "baseline_sample_ids": baseline_period.sample_ids,
        "reprobe_sample_ids": reprobe_period.sample_ids if reprobe_period else [],
        "methodology_note": (
            "对比严格锁定同一问题集、同一平台集与同一分析规则版本，反映发布后复测观察到的变化（非离线重算），"
            "但外部 AI 回答受索引节奏与模型波动影响，不等同于 100% 因果归因。"
        ),
    }

    md_filename = sanitize_export_filename(f"{project.brand_name}-{campaign.title}-发布复测对照报告", ".md")
    md_content = _build_comparison_markdown(
        project=project,
        campaign=campaign,
        baseline=baseline_period,
        reprobe=reprobe_period,
        deltas=deltas,
        per_question_diffs=per_question_diffs,
        four_stage_status=four_stage,
        audit_metadata=audit_metadata,
    )

    return PublishCampaignComparisonResponse(
        campaign=_serialize_campaign(db, project=project, campaign=campaign),
        baseline=baseline_period,
        reprobe=reprobe_period,
        deltas=deltas,
        per_question_diffs=per_question_diffs,
        four_stage_status=four_stage,
        audit_metadata=audit_metadata,
        markdown_filename=md_filename,
        markdown_content=md_content,
    )
