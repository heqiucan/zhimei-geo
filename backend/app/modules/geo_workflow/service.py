"""Domain service for deterministic 5-step GEO workflow & compliant content review (B-line).

Core invariants:
1. GroundingAgent only reads approved, unexpired kb_source_versions; zero approved facts
   strictly blocks the task (status='blocked_missing_facts') instead of hallucinating.
2. ContentAgent calls the real ModelGateway; failures are persisted as task events and
   returned explicitly without silent fallback to fake copy.
3. ComplianceAgent runs deterministic medical-aesthetics guardrails on every draft revision;
   approval is strictly rejected (HTTP 422) if any hard block finding remains.
4. Draft revisions and publications are append-only with frozen source snapshots and audit logs.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.config import get_settings
from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoDraft,
    GeoDraftRevision,
    GeoObservation,
    GeoProject,
    GeoPublication,
    GeoPublishPlan,
    GeoQuestion,
    GeoReviewComment,
    GeoTask,
    GeoTaskEvent,
    KnowledgeSource,
    KnowledgeSourceVersion,
    User,
)
from backend.app.core.security import CurrentUser
from backend.app.domain_packs.loader import load_domain_pack
from backend.app.infra.guardrails.engine import scan_medical_text
from backend.app.infra.model_gateway.gateway import ModelGatewayError, call_tiered_model, describe_routes
from backend.app.modules.geo_workflow import pipeline_logic as logic
from backend.app.modules.geo_workflow import grounding
from backend.app.modules.geo_workflow.schemas import (
    CommentCreateRequest,
    DraftCreateRequest,
    DraftItem,
    DraftRevisionCreateRequest,
    PublicationCreateRequest,
    PublicationItem,
    PublishPlanCreateRequest,
    PublishPlanItem,
    RejectRequest,
    ReviewCommentItem,
    TaskCreateRequest,
    TaskEventItem,
    TaskItem,
    TaskRunRequest,
)


logger = logging.getLogger(__name__)

# Task states from which a pipeline run may (re)start. awaiting_review/completed are NOT here:
# re-running them would silently create a duplicate draft and burn tokens.
RUNNABLE_TASK_STATUSES = frozenset({"queued", "blocked_missing_facts", "failed", "paused"})
STALE_RUNNING_AFTER = timedelta(minutes=10)
MAX_PROMPT_FACTS = 12


def _aware_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _get_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(GeoProject.id == project_id, GeoProject.org_id == current.org_id)
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def _ensure_project_active(project: GeoProject) -> None:
    if project.status == "archived":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="该院区项目已停用，请先重新启用。")


def _get_draft(db: Session, current: CurrentUser, project: GeoProject, draft_id: str) -> GeoDraft:
    draft = db.scalar(
        select(GeoDraft).where(
            GeoDraft.id == draft_id,
            GeoDraft.org_id == current.org_id,
            GeoDraft.project_id == project.id,
        ).with_for_update()
    )
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应内容草稿。")
    return draft


def _add_comment(db: Session, current: CurrentUser, draft: GeoDraft, kind: str, body: str = "") -> None:
    db.add(
        GeoReviewComment(
            org_id=current.org_id,
            draft_id=draft.id,
            revision=draft.current_revision,
            kind=kind,
            body=body.strip(),
            author_id=current.user_id,
        )
    )


def _cancel_open_plans(db: Session, draft: GeoDraft) -> None:
    """Plans belong to an approved revision; any change of content or verdict voids them."""
    for plan in db.scalars(
        select(GeoPublishPlan).where(GeoPublishPlan.draft_id == draft.id, GeoPublishPlan.status == "planned")
    ).all():
        plan.status = "cancelled"


def _one_draft(db: Session, current: CurrentUser, project_id: str, draft_id: str) -> DraftItem:
    return [d for d in list_drafts(db, current, project_id)[0] if d.id == draft_id][0]


def _approved_fact_snapshots(db: Session, org_id: str, project_id: str) -> list[dict]:
    """Every currently valid fact of the project (used when a human picks sources by hand)."""
    facts = []
    for f in grounding.collect_pool(db, org_id, project_id)["valid"]:
        exp = f.get("expires_at")
        facts.append(
            {
                "source_id": f["source_id"],
                "version_id": f["version_id"],
                "title": f["title"],
                "category": f["category"],
                "version": f["version"],
                "approval_number": f["approval_number"],
                "excerpt": f["excerpt"],
                "content_sha256": grounding._sha(f["excerpt"] or ""),
                "expires_at": exp.isoformat() if exp else None,
            }
        )
    return facts


def _add_event(
    db: Session,
    *,
    org_id: str,
    task_id: str,
    agent_name: str,
    step_index: int,
    event_status: str,
    summary: str,
    payload: dict | None = None,
) -> None:
    db.add(
        GeoTaskEvent(
            org_id=org_id,
            task_id=task_id,
            agent_name=agent_name,
            step_index=step_index,
            status=event_status,
            summary=summary,
            payload=payload or {},
        )
    )


def _serialize_task(task: GeoTask, q_map: dict[str, str], events: list[GeoTaskEvent]) -> TaskItem:
    return TaskItem(
        id=task.id,
        project_id=task.project_id,
        question_id=task.question_id,
        question_text=q_map.get(task.question_id, task.question_id),
        current_step=task.current_step,
        status=task.status,
        draft_id=task.draft_id,
        missing_facts=task.missing_facts or [],
        events=[
            TaskEventItem(
                id=e.id,
                agent_name=e.agent_name,
                step_index=e.step_index,
                status=e.status,
                summary=e.summary,
                payload=e.payload or {},
                created_at=e.created_at.isoformat(),
            )
            for e in events
        ],
        created_at=task.created_at.isoformat(),
        updated_at=task.updated_at.isoformat(),
    )


def list_tasks(db: Session, current: CurrentUser, project_id: str) -> list[TaskItem]:
    project = _get_project(db, current, project_id)
    tasks = db.scalars(
        select(GeoTask)
        .where(GeoTask.org_id == current.org_id, GeoTask.project_id == project.id)
        .order_by(GeoTask.updated_at.desc())
    ).all()
    if not tasks:
        return []
    q_map = {
        q.id: q.text
        for q in db.scalars(
            select(GeoQuestion).where(GeoQuestion.org_id == current.org_id, GeoQuestion.project_id == project.id)
        ).all()
    }
    task_ids = [t.id for t in tasks]
    all_events = db.scalars(
        select(GeoTaskEvent)
        .where(GeoTaskEvent.org_id == current.org_id, GeoTaskEvent.task_id.in_(task_ids))
        .order_by(GeoTaskEvent.created_at.asc())
    ).all()
    events_by_task: dict[str, list[GeoTaskEvent]] = {tid: [] for tid in task_ids}
    for e in all_events:
        events_by_task[e.task_id].append(e)
    return [_serialize_task(t, q_map, events_by_task.get(t.id, [])) for t in tasks]


def create_task(
    db: Session, current: CurrentUser, project_id: str, payload: TaskCreateRequest
) -> TaskItem:
    project = _get_project(db, current, project_id)
    _ensure_project_active(project)
    q = db.scalar(
        select(GeoQuestion).where(
            GeoQuestion.id == payload.question_id,
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
        )
    )
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应目标问题。")

    report = grounding.build_grounding(db, current.org_id, project, q)
    blocked = report["blocked"]

    task = GeoTask(
        org_id=current.org_id,
        project_id=project.id,
        question_id=q.id,
        current_step=1 if not blocked else 0,
        status="blocked_missing_facts" if blocked else "queued",
        missing_facts=[report["block_reason"]] if blocked else [],
        created_by=current.user_id,
    )
    db.add(task)
    db.flush()

    _add_event(
        db,
        org_id=current.org_id,
        task_id=task.id,
        agent_name="GroundingAgent",
        step_index=1,
        event_status="blocked" if blocked else "done",
        summary=grounding.summary_line(report),
        payload=grounding.event_payload(report),
    )
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_task.created",
        target_type="geo_task",
        target_id=task.id,
        detail={"question_id": q.id, "status": task.status},
    )
    db.commit()
    return [t for t in list_tasks(db, current, project_id) if t.id == task.id][0]


def _check_task_runnable(db: Session, task: GeoTask) -> None:
    """Refuse to start a run that would duplicate work or race with a run in progress."""
    if task.status in RUNNABLE_TASK_STATUSES:
        return
    if task.status == "running":
        updated = _aware_utc(task.updated_at)
        if updated is not None and utc_now() - updated > STALE_RUNNING_AFTER:
            return  # a crashed/abandoned run: allow a retry instead of locking the task forever
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该任务正在执行中，请稍候再查看结果。")
    draft = db.get(GeoDraft, task.draft_id) if task.draft_id else None
    if draft is not None and draft.status == "rejected":
        return  # reviewer rejected the draft: a fresh draft is the expected next step
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="该任务已生成草稿，请在「审校台」处理；如需重新起草，请先驳回当前草稿。",
    )


def _observation_dicts(observations: list[GeoObservation]) -> list[dict]:
    return [
        {
            "platform": o.platform,
            "mentioned": o.mentioned,
            "brand_rank": o.brand_rank,
            "official_cited": o.official_cited,
            "risk_level": o.risk_level,
            "inaccurate_flag": o.inaccurate_flag,
            "inaccurate_reason": o.inaccurate_reason,
            "competitors_found": o.competitors_found or [],
            "competitor_ranks": o.competitor_ranks or {},
            "sentiment": o.sentiment,
        }
        for o in observations
    ]


def _mark_task_failed(db: Session, org_id: str, task_id: str, summary: str) -> None:
    task = db.get(GeoTask, task_id)
    if task is None:
        return
    task.status = "failed"
    _add_event(
        db,
        org_id=org_id,
        task_id=task_id,
        agent_name="ContentAgent",
        step_index=3,
        event_status="failed",
        summary=summary,
    )
    db.commit()


def run_task_pipeline(
    db: Session, current: CurrentUser, project_id: str, task_id: str, payload: TaskRunRequest
) -> dict:
    project = _get_project(db, current, project_id)
    _ensure_project_active(project)
    task = db.scalar(
        select(GeoTask)
        .where(
            GeoTask.id == task_id,
            GeoTask.org_id == current.org_id,
            GeoTask.project_id == project.id,
        )
        .with_for_update()
    )
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应优化任务。")
    q = db.get(GeoQuestion, task.question_id)
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="关联问题不存在。")
    _check_task_runnable(db, task)

    # Step 1: Re-select and freeze facts for this question (facts may have changed since the task was created)
    report = grounding.build_grounding(db, current.org_id, project, q)
    if report["blocked"]:
        task.status = "blocked_missing_facts"
        task.current_step = 0
        task.missing_facts = [report["block_reason"]]
        _add_event(
            db,
            org_id=current.org_id,
            task_id=task.id,
            agent_name="GroundingAgent",
            step_index=1,
            event_status="blocked",
            summary=grounding.summary_line(report),
            payload=grounding.event_payload(report),
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=report["block_reason"])

    facts = grounding.snapshots_for_revision(report)
    task.missing_facts = []
    task.current_step = 1
    task.status = "running"
    _add_event(
        db,
        org_id=current.org_id,
        task_id=task.id,
        agent_name="GroundingAgent",
        step_index=1,
        event_status="warn" if any(w["severity"] == "warn" for w in report["warnings"]) else "done",
        summary=grounding.summary_line(report),
        payload=grounding.event_payload(report),
    )
    # Claim the task before the slow model call so a double-click / second tab gets a 409
    # instead of a second paid generation.
    db.commit()

    claimed_task_id = task.id
    try:
        return _run_agents_after_grounding(db, current, project, task, q, facts, report, payload)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - never leave a task stuck in "running"
        logger.exception("workflow pipeline crashed for task %s", claimed_task_id)
        db.rollback()
        _mark_task_failed(
            db, current.org_id, claimed_task_id, f"流水线内部错误（{type(exc).__name__}），任务已标记失败，可重试。"
        )
        raise HTTPException(status_code=500, detail="流水线执行出现内部错误，任务已标记失败，请重试。") from exc


def _run_agents_after_grounding(
    db: Session,
    current: CurrentUser,
    project: GeoProject,
    task: GeoTask,
    q: GeoQuestion,
    facts: list[dict],
    report: dict,
    payload: TaskRunRequest,
) -> dict:
    project_id = project.id

    # ---- Step 2 · DiagnosisAgent: structured, deterministic gap analysis (no LLM) ----
    recent_obs = db.scalars(
        select(GeoObservation)
        .where(
            GeoObservation.org_id == current.org_id,
            GeoObservation.question_id == q.id,
            GeoObservation.status == "ok",
        )
        .order_by(GeoObservation.created_at.desc())
        .limit(40)
    ).all()
    diagnosis = logic.build_diagnosis(_observation_dicts(recent_obs), brand_name=project.brand_name)
    task.current_step = 2
    _add_event(
        db,
        org_id=current.org_id,
        task_id=task.id,
        agent_name="DiagnosisAgent",
        step_index=2,
        event_status="done",
        summary=f"回答诊断汇总：{diagnosis['summary']}",
        payload={
            "diagnosis": {
                k: diagnosis[k]
                for k in (
                    "sample_count",
                    "mention_rate",
                    "official_cited_rate",
                    "p0_count",
                    "p1_count",
                    "gaps",
                    "focus",
                    "misstatements",
                    "top_competitors",
                )
            }
        },
    )

    # ---- Step 3 · ContentAgent: one Strong-tier call, optionally one bounded repair pass ----
    pack = load_domain_pack(project.domain_pack_id)
    tpl = logic.resolve_template(pack, payload.template_type, payload.channel)
    forbidden = pack.get("guardrails", {}).get("hard_block_terms", [])
    facts_text, gap_notice = grounding.render_prompt_blocks(report)
    if gap_notice:
        facts_text += f"\n\n【事实缺口】{gap_notice}\n（缺口部分不得编造，请写“资料未披露”或建议面诊确认。）"
    system_prompt = logic.build_system_prompt(forbidden)
    user_prompt = logic.build_user_prompt(
        clinic=project.clinic_name or project.brand_name,
        city=project.city or "",
        question=q.text,
        tpl=tpl,
        diagnosis_prompt=diagnosis["prompt_text"],
        facts_text=facts_text,
    )

    try:
        model_res = call_tiered_model(
            db,
            org_id=current.org_id,
            project_id=project.id,
            tier="strong",
            operation="geo_content_draft",
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
    except ModelGatewayError as exc:
        task.status = "failed"
        _add_event(
            db,
            org_id=current.org_id,
            task_id=task.id,
            agent_name="ContentAgent",
            step_index=3,
            event_status="failed",
            summary=f"模型调用失败（未静默降级）：{exc}",
        )
        db.commit()
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    content = model_res.content
    guardrail_report = scan_medical_text(content, domain_id=project.domain_pack_id)
    validation = logic.validate_draft(content, facts)
    prompt_tokens = model_res.prompt_tokens or 0
    completion_tokens = model_res.completion_tokens or 0
    latency_ms = model_res.latency_ms
    attempts = 1
    repair_info: dict | None = None

    needs_repair = (not guardrail_report["passed"]) or bool(
        validation["invalid_citations"] or validation["ungrounded_numbers"]
    )
    if needs_repair and get_settings().workflow_auto_repair_enabled:
        attempts = 2
        try:
            fix = call_tiered_model(
                db,
                org_id=current.org_id,
                project_id=project.id,
                tier="strong",
                operation="geo_content_repair",
                system_prompt=system_prompt,
                user_prompt=logic.build_repair_prompt(
                    draft_md=content,
                    findings=guardrail_report["findings"],
                    issues=validation["issues"],
                    facts_text=facts_text,
                ),
            )
            prompt_tokens += fix.prompt_tokens or 0
            completion_tokens += fix.completion_tokens or 0
            latency_ms += fix.latency_ms
            new_report = scan_medical_text(fix.content, domain_id=project.domain_pack_id)
            new_validation = logic.validate_draft(fix.content, facts)
            before = (guardrail_report["block_count"], len(validation["issues"]))
            after = (new_report["block_count"], len(new_validation["issues"]))
            accepted = after < before  # fewer redlines first, then fewer grounding issues
            repair_info = {
                "attempted": True,
                "accepted": accepted,
                "blocks_before": before[0],
                "blocks_after": after[0],
                "issues_before": before[1],
                "issues_after": after[1],
            }
            if accepted:
                content, guardrail_report, validation = fix.content, new_report, new_validation
        except ModelGatewayError as exc:
            # The first draft already exists and is safe to hand to a human: keep it, record why.
            repair_info = {"attempted": True, "accepted": False, "error": str(exc)}

    task.current_step = 3
    _add_event(
        db,
        org_id=current.org_id,
        task_id=task.id,
        agent_name="ContentAgent",
        step_index=3,
        event_status="done",
        summary=(
            f"已由 {model_res.provider}/{model_res.model} 完成起草"
            + ("，并经 1 次自动修订。" if repair_info and repair_info.get("accepted") else "。")
            + (f"（{tpl['note']}）" if tpl["note"] else "")
        ),
        payload={
            "provider": model_res.provider,
            "model": model_res.model,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "latency_ms": latency_ms,
            "attempts": attempts,
            "template": {"id": tpl["template_id"], "channel": tpl["channel"], "note": tpl["note"]},
            **({"repair": repair_info} if repair_info else {}),
        },
    )

    # ---- Step 4 · ComplianceAgent: guardrail result (already computed on the final text) ----
    guardrail_report = {
        **guardrail_report,
        "grounding": validation,
        **({"repair": repair_info} if repair_info else {}),
    }
    task.current_step = 4
    clean = guardrail_report["passed"] and validation["ok"]
    if clean:
        compliance_summary = "医美合规红线与隐私脱敏扫描 0 拦截，溯源校验通过，已转入人工终审台。"
    elif guardrail_report["passed"]:
        compliance_summary = (
            f"红线扫描 0 拦截，但溯源校验有 {len(validation['issues'])} 项提示，已转入人工终审台重点核对。"
        )
    else:
        compliance_summary = f"检测到 {guardrail_report['block_count']} 项红线拦截，已锁定签发按钮待人工修改。"
    _add_event(
        db,
        org_id=current.org_id,
        task_id=task.id,
        agent_name="ComplianceAgent",
        step_index=4,
        event_status="done" if clean else "warn",
        summary=compliance_summary,
        payload={
            "block_count": guardrail_report["block_count"],
            "validation_issue_codes": [i["code"] for i in validation["issues"]],
        },
    )

    # ---- Step 5 · persist immutable draft + revision with frozen source snapshots ----
    draft = GeoDraft(
        org_id=current.org_id,
        project_id=project.id,
        question_id=q.id,
        template_type=payload.template_type,
        channel=payload.channel,
        title=f"{project.clinic_name or project.brand_name} · {q.text[:60]}",
        current_revision=1,
        status="in_review",
    )
    db.add(draft)
    db.flush()

    rev = GeoDraftRevision(
        org_id=current.org_id,
        draft_id=draft.id,
        revision=1,
        body_md=content,
        source_snapshots=facts,
        guardrail_report=guardrail_report,
        created_by=current.user_id,
    )
    db.add(rev)
    db.flush()

    task.draft_id = draft.id
    task.current_step = 5
    task.status = "awaiting_review"
    _add_event(
        db,
        org_id=current.org_id,
        task_id=task.id,
        agent_name="HumanReview",
        step_index=5,
        event_status="current",
        summary=f"草稿 {draft.id} (v1) 已入库，等待医务/法务合规员终审签发。",
    )
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_task.draft_generated",
        target_type="geo_draft",
        target_id=draft.id,
        detail={
            "task_id": task.id,
            "model": f"{model_res.provider}/{model_res.model}",
            "attempts": attempts,
            "repair_accepted": bool(repair_info and repair_info.get("accepted")),
        },
    )
    db.commit()

    return {
        "task": [t for t in list_tasks(db, current, project_id) if t.id == task.id][0],
        "draft": _one_draft(db, current, project_id, draft.id),
    }


def list_drafts(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    status_filter: str | None = None,
    channel: str | None = None,
    q: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> tuple[list[DraftItem], int]:
    """Return (page of drafts, total matching the filters)."""
    project = _get_project(db, current, project_id)
    conditions = [GeoDraft.org_id == current.org_id, GeoDraft.project_id == project.id]
    if status_filter:
        conditions.append(GeoDraft.status == status_filter)
    if channel:
        conditions.append(GeoDraft.channel == channel)
    if q and q.strip():
        conditions.append(GeoDraft.title.icontains(q.strip(), autoescape=True))
    total = db.scalar(select(func.count(GeoDraft.id)).where(*conditions)) or 0
    stmt = select(GeoDraft).where(*conditions).order_by(GeoDraft.updated_at.desc()).offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    drafts = db.scalars(stmt).all()
    if not drafts:
        return [], total

    draft_ids = [d.id for d in drafts]
    revisions = db.scalars(
        select(GeoDraftRevision)
        .where(GeoDraftRevision.org_id == current.org_id, GeoDraftRevision.draft_id.in_(draft_ids))
        .order_by(GeoDraftRevision.revision.desc())
    ).all()
    rev_by_draft: dict[str, list[GeoDraftRevision]] = {did: [] for did in draft_ids}
    for r in revisions:
        rev_by_draft[r.draft_id].append(r)

    pubs = db.scalars(
        select(GeoPublication)
        .where(GeoPublication.org_id == current.org_id, GeoPublication.draft_id.in_(draft_ids))
        .order_by(GeoPublication.published_at.desc())
    ).all()
    pub_by_draft: dict[str, list[GeoPublication]] = {did: [] for did in draft_ids}
    for p in pubs:
        pub_by_draft[p.draft_id].append(p)

    comments = db.scalars(
        select(GeoReviewComment)
        .where(GeoReviewComment.org_id == current.org_id, GeoReviewComment.draft_id.in_(draft_ids))
        .order_by(GeoReviewComment.created_at.asc())
    ).all()
    plans = db.scalars(
        select(GeoPublishPlan)
        .where(GeoPublishPlan.org_id == current.org_id, GeoPublishPlan.draft_id.in_(draft_ids))
        .order_by(GeoPublishPlan.scheduled_at.asc())
    ).all()

    user_ids = {r.approved_by for r in revisions if r.approved_by} | {c.author_id for c in comments if c.author_id}
    names = {}
    if user_ids:
        names = {
            uid: name
            for uid, name in db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids))).all()
        }

    items: list[DraftItem] = []
    for d in drafts:
        rlist = rev_by_draft.get(d.id, [])
        if not rlist:
            continue
        latest = rlist[0]
        prev = rlist[1] if len(rlist) > 1 else None
        items.append(
            DraftItem(
                id=d.id,
                project_id=d.project_id,
                question_id=d.question_id,
                template_type=d.template_type,
                channel=d.channel,
                title=d.title,
                current_revision=d.current_revision,
                status=d.status,
                body_md=latest.body_md,
                previous_body_md=prev.body_md if prev else None,
                source_snapshots=latest.source_snapshots or [],
                guardrail_report=latest.guardrail_report or {},
                approved_by_name=names.get(latest.approved_by) if latest.approved_by else None,
                approved_at=latest.approved_at.isoformat() if latest.approved_at else None,
                publications=[
                    PublicationItem(
                        id=p.id,
                        draft_id=p.draft_id,
                        revision_id=p.revision_id,
                        channel=p.channel,
                        published_url=p.published_url,
                        published_at=p.published_at.isoformat(),
                    )
                    for p in pub_by_draft.get(d.id, [])
                ],
                comments=[
                    ReviewCommentItem(
                        id=c.id,
                        revision=c.revision,
                        kind=c.kind,
                        body=c.body,
                        author_name=names.get(c.author_id) if c.author_id else None,
                        created_at=_aware_utc(c.created_at).isoformat(),
                    )
                    for c in comments
                    if c.draft_id == d.id
                ],
                publish_plans=[
                    PublishPlanItem(
                        id=p.id,
                        channel=p.channel,
                        scheduled_at=_aware_utc(p.scheduled_at).isoformat(),
                        note=p.note,
                        status=p.status,
                        created_at=_aware_utc(p.created_at).isoformat(),
                    )
                    for p in plans
                    if p.draft_id == d.id
                ],
                rejection_reason=next(
                    (c.body for c in reversed(comments) if c.draft_id == d.id and c.kind == "reject"), None
                )
                if d.status == "rejected"
                else None,
                updated_at=d.updated_at.isoformat(),
            )
        )
    return items, total


def create_draft_revision(
    db: Session,
    current: CurrentUser,
    project_id: str,
    draft_id: str,
    payload: DraftRevisionCreateRequest,
) -> DraftItem:
    project = _get_project(db, current, project_id)
    draft = db.scalar(
        select(GeoDraft).where(
            GeoDraft.id == draft_id,
            GeoDraft.org_id == current.org_id,
            GeoDraft.project_id == project.id,
        )
    )
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应内容草稿。")

    prev = db.scalar(
        select(GeoDraftRevision).where(
            GeoDraftRevision.draft_id == draft.id,
            GeoDraftRevision.revision == draft.current_revision,
        )
    )
    next_rev_num = draft.current_revision + 1
    guardrail_report = scan_medical_text(payload.body_md, domain_id=project.domain_pack_id)

    if payload.title:
        draft.title = payload.title.strip()
    if payload.channel:
        draft.channel = payload.channel.strip()
    draft.current_revision = next_rev_num
    draft.status = "in_review" if payload.submit else "draft"
    _cancel_open_plans(db, draft)

    rev = GeoDraftRevision(
        org_id=current.org_id,
        draft_id=draft.id,
        revision=next_rev_num,
        body_md=payload.body_md,
        source_snapshots=prev.source_snapshots if prev else [],
        guardrail_report=guardrail_report,
        created_by=current.user_id,
    )
    db.add(rev)
    db.flush()
    if payload.submit:
        _add_comment(db, current, draft, "submit")
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_draft.revision_created",
        target_type="geo_draft_revision",
        target_id=rev.id,
        detail={"draft_id": draft.id, "revision": next_rev_num, "passed": guardrail_report["passed"]},
    )
    db.commit()
    return _one_draft(db, current, project_id, draft.id)


def approve_draft(
    db: Session, current: CurrentUser, project_id: str, draft_id: str
) -> DraftItem:
    project = _get_project(db, current, project_id)
    draft = db.scalar(
        select(GeoDraft).where(
            GeoDraft.id == draft_id,
            GeoDraft.org_id == current.org_id,
            GeoDraft.project_id == project.id,
        ).with_for_update()
    )
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应内容草稿。")

    if draft.status != "in_review":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="仅「待审核」状态的稿件可以审核通过。")

    latest = db.scalar(
        select(GeoDraftRevision).where(
            GeoDraftRevision.draft_id == draft.id,
            GeoDraftRevision.revision == draft.current_revision,
        )
    )
    if latest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到当前修订版。")

    # Re-scan defensively before final legal sign-off
    scan = scan_medical_text(latest.body_md, domain_id=project.domain_pack_id)
    # Re-scan replaces the verdict but keeps the grounding/repair notes recorded at generation time.
    latest.guardrail_report = {**(latest.guardrail_report or {}), **scan}
    if not scan["passed"]:
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"医美合规护栏拦截：存在 {scan['block_count']} 项红线禁用词或隐私信息，消除前禁止签发。",
        )

    stale = grounding.verify_snapshot(db, current.org_id, latest.source_snapshots or [])
    if stale:
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="稿件引用的事实已不再有效，不能签发：" + "；".join(stale) + "。请更新事实库后重新起草或修订。",
        )

    latest.approved_by = current.user_id
    latest.approved_at = utc_now()
    draft.status = "approved"
    _add_comment(db, current, draft, "approve")

    linked_tasks = db.scalars(
        select(GeoTask).where(GeoTask.org_id == current.org_id, GeoTask.draft_id == draft.id)
    ).all()
    for t in linked_tasks:
        t.status = "completed"
        _add_event(
            db,
            org_id=current.org_id,
            task_id=t.id,
            agent_name="HumanReview",
            step_index=5,
            event_status="done",
            summary=f"审校员 {current.full_name} 已终审签发草稿 v{latest.revision}。",
        )

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_draft.approved",
        target_type="geo_draft_revision",
        target_id=latest.id,
        detail={"draft_id": draft.id, "revision": latest.revision},
    )
    db.commit()
    return _one_draft(db, current, project_id, draft.id)


def record_publication(
    db: Session,
    current: CurrentUser,
    project_id: str,
    draft_id: str,
    payload: PublicationCreateRequest,
) -> DraftItem:
    project = _get_project(db, current, project_id)
    draft = db.scalar(
        select(GeoDraft).where(
            GeoDraft.id == draft_id,
            GeoDraft.org_id == current.org_id,
            GeoDraft.project_id == project.id,
        ).with_for_update()
    )
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应内容草稿。")
    if draft.status not in ("approved", "published"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="仅已通过合规终审签发的内容才允许登记外部发布链接。",
        )
    published_url = payload.published_url.strip()
    already = db.scalar(
        select(GeoPublication.id).where(
            GeoPublication.draft_id == draft.id,
            GeoPublication.channel == payload.channel,
            GeoPublication.published_url == published_url,
        )
    )
    if already is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该渠道下已登记过相同的发布链接。")

    latest = db.scalar(
        select(GeoDraftRevision).where(
            GeoDraftRevision.draft_id == draft.id,
            GeoDraftRevision.revision == draft.current_revision,
        )
    )
    assert latest is not None

    pub = GeoPublication(
        org_id=current.org_id,
        draft_id=draft.id,
        revision_id=latest.id,
        channel=payload.channel,
        published_url=payload.published_url.strip(),
        recorded_by=current.user_id,
    )
    db.add(pub)
    draft.status = "published"
    for plan in db.scalars(
        select(GeoPublishPlan).where(
            GeoPublishPlan.draft_id == draft.id,
            GeoPublishPlan.channel == payload.channel,
            GeoPublishPlan.status == "planned",
        )
    ).all():
        plan.status = "done"
    db.flush()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_publication.recorded",
        target_type="geo_publication",
        target_id=pub.id,
        detail={"draft_id": draft.id, "channel": pub.channel, "url": pub.published_url},
    )
    db.commit()
    return _one_draft(db, current, project_id, draft.id)


def workflow_status_summary(db: Session, current: CurrentUser, project_id: str) -> dict:
    tasks = list_tasks(db, current, project_id)
    drafts, _ = list_drafts(db, current, project_id)
    return {
        "implementation_status": "implemented",
        "project_id": project_id,
        "task_count": len(tasks),
        "blocked_task_count": sum(1 for t in tasks if t.status == "blocked_missing_facts"),
        "draft_count": len(drafts),
        "pending_review_drafts": sum(1 for d in drafts if d.status in ("draft", "in_review")),
        "model_routes": describe_routes(),
    }


def create_draft(db: Session, current: CurrentUser, project_id: str, payload: DraftCreateRequest) -> DraftItem:
    """Save hand-written or edited studio content without calling any model."""
    project = _get_project(db, current, project_id)
    _ensure_project_active(project)
    question = db.scalar(
        select(GeoQuestion).where(
            GeoQuestion.id == payload.question_id,
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
        )
    )
    if question is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应目标问题。")

    # Snapshot in the order the caller picked, so [1][2] citations keep their meaning.
    by_id = {f["source_id"]: f for f in _approved_fact_snapshots(db, current.org_id, project.id)}
    facts = [by_id[sid] for sid in payload.source_ids if sid in by_id]
    report = scan_medical_text(payload.body_md, domain_id=project.domain_pack_id)

    draft = GeoDraft(
        org_id=current.org_id,
        project_id=project.id,
        question_id=question.id,
        template_type=payload.template_type,
        channel=payload.channel,
        title=payload.title.strip(),
        current_revision=1,
        status="in_review" if payload.submit else "draft",
    )
    db.add(draft)
    db.flush()
    db.add(
        GeoDraftRevision(
            org_id=current.org_id,
            draft_id=draft.id,
            revision=1,
            body_md=payload.body_md,
            source_snapshots=facts,
            guardrail_report=report,
            created_by=current.user_id,
        )
    )
    if payload.submit:
        _add_comment(db, current, draft, "submit")
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_draft.created",
        target_type="geo_draft",
        target_id=draft.id,
        detail={"status": draft.status, "passed": report["passed"]},
    )
    db.commit()
    return _one_draft(db, current, project_id, draft.id)


def submit_draft(db: Session, current: CurrentUser, project_id: str, draft_id: str) -> DraftItem:
    project = _get_project(db, current, project_id)
    draft = _get_draft(db, current, project, draft_id)
    if draft.status != "draft":
        detail = (
            "已驳回的稿件需修改并保存新版本后再提交。"
            if draft.status == "rejected"
            else "仅「草稿」状态的稿件可以提交审核。"
        )
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)
    draft.status = "in_review"
    _add_comment(db, current, draft, "submit")
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_draft.submitted",
        target_type="geo_draft",
        target_id=draft.id,
    )
    db.commit()
    return _one_draft(db, current, project_id, draft.id)


def reject_draft(
    db: Session, current: CurrentUser, project_id: str, draft_id: str, payload: RejectRequest
) -> DraftItem:
    project = _get_project(db, current, project_id)
    draft = _get_draft(db, current, project, draft_id)
    if draft.status not in ("in_review", "approved"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="仅「待审核」或尚未发布的「审核通过」稿件可以驳回。"
        )
    reason = payload.reason.strip()
    if len(reason) < 2:
        raise HTTPException(status_code=422, detail="请填写驳回原因。")

    latest = db.scalar(
        select(GeoDraftRevision).where(
            GeoDraftRevision.draft_id == draft.id,
            GeoDraftRevision.revision == draft.current_revision,
        )
    )
    if latest is not None:
        latest.approved_by = None
        latest.approved_at = None
    draft.status = "rejected"
    _cancel_open_plans(db, draft)
    _add_comment(db, current, draft, "reject", reason)
    for task in db.scalars(
        select(GeoTask).where(GeoTask.org_id == current.org_id, GeoTask.draft_id == draft.id)
    ).all():
        task.status = "awaiting_review"
        _add_event(
            db,
            org_id=current.org_id,
            task_id=task.id,
            agent_name="HumanReview",
            step_index=5,
            event_status="warn",
            summary=f"审校员 {current.full_name} 驳回草稿 v{draft.current_revision}：{reason}",
        )
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_draft.rejected",
        target_type="geo_draft",
        target_id=draft.id,
        detail={"revision": draft.current_revision, "reason": reason},
    )
    db.commit()
    return _one_draft(db, current, project_id, draft.id)


def add_review_comment(
    db: Session, current: CurrentUser, project_id: str, draft_id: str, payload: CommentCreateRequest
) -> DraftItem:
    project = _get_project(db, current, project_id)
    draft = _get_draft(db, current, project, draft_id)
    if not payload.body.strip():
        raise HTTPException(status_code=422, detail="评论内容不能为空。")
    _add_comment(db, current, draft, "comment", payload.body)
    db.commit()
    return _one_draft(db, current, project_id, draft.id)


def create_publish_plan(
    db: Session, current: CurrentUser, project_id: str, draft_id: str, payload: PublishPlanCreateRequest
) -> DraftItem:
    project = _get_project(db, current, project_id)
    draft = _get_draft(db, current, project, draft_id)
    if draft.status not in ("approved", "published"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="仅审核通过的内容可以安排发布。")
    when = _aware_utc(payload.scheduled_at)
    if when <= utc_now():
        raise HTTPException(status_code=422, detail="计划发布时间必须晚于当前时间。")
    plan = GeoPublishPlan(
        org_id=current.org_id,
        draft_id=draft.id,
        channel=payload.channel,
        scheduled_at=when,
        note=payload.note.strip(),
        created_by=current.user_id,
    )
    db.add(plan)
    db.flush()
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_publish_plan.created",
        target_type="geo_publish_plan",
        target_id=plan.id,
        detail={"draft_id": draft.id, "channel": plan.channel},
    )
    db.commit()
    return _one_draft(db, current, project_id, draft.id)


def cancel_publish_plan(
    db: Session, current: CurrentUser, project_id: str, draft_id: str, plan_id: str
) -> DraftItem:
    project = _get_project(db, current, project_id)
    draft = _get_draft(db, current, project, draft_id)
    plan = db.scalar(
        select(GeoPublishPlan).where(
            GeoPublishPlan.id == plan_id,
            GeoPublishPlan.draft_id == draft.id,
            GeoPublishPlan.org_id == current.org_id,
        )
    )
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应发布计划。")
    if plan.status != "planned":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该发布计划已结束，无法取消。")
    plan.status = "cancelled"
    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_publish_plan.cancelled",
        target_type="geo_publish_plan",
        target_id=plan.id,
    )
    db.commit()
    return _one_draft(db, current, project_id, draft.id)
