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

from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoDraft,
    GeoDraftRevision,
    GeoObservation,
    GeoProject,
    GeoPublication,
    GeoQuestion,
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
from backend.app.modules.geo_workflow.schemas import (
    DraftItem,
    DraftRevisionCreateRequest,
    PublicationCreateRequest,
    PublicationItem,
    TaskCreateRequest,
    TaskEventItem,
    TaskItem,
    TaskRunRequest,
)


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


def _approved_fact_snapshots(db: Session, org_id: str, project_id: str) -> list[dict]:
    sources = db.scalars(
        select(KnowledgeSource).where(
            KnowledgeSource.org_id == org_id,
            KnowledgeSource.project_id == project_id,
            KnowledgeSource.is_archived.is_(False),
        )
    ).all()
    if not sources:
        return []
    src_map = {s.id: s for s in sources}
    versions = db.scalars(
        select(KnowledgeSourceVersion)
        .where(
            KnowledgeSourceVersion.org_id == org_id,
            KnowledgeSourceVersion.source_id.in_(list(src_map.keys())),
            KnowledgeSourceVersion.status == "approved",
        )
        .order_by(KnowledgeSourceVersion.version.desc())
    ).all()

    now = utc_now()
    picked_by_source: dict[str, dict] = {}
    for v in versions:
        if v.source_id in picked_by_source:
            continue
        exp = _aware_utc(v.expires_at)
        if exp is not None and exp < now:
            continue
        src = src_map[v.source_id]
        picked_by_source[v.source_id] = {
            "source_id": src.id,
            "version_id": v.id,
            "title": src.title,
            "category": src.category,
            "version": v.version,
            "approval_number": v.approval_number,
            "excerpt": v.content_text,
        }
    return list(picked_by_source.values())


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
    q = db.scalar(
        select(GeoQuestion).where(
            GeoQuestion.id == payload.question_id,
            GeoQuestion.org_id == current.org_id,
            GeoQuestion.project_id == project.id,
        )
    )
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应目标问题。")

    facts = _approved_fact_snapshots(db, current.org_id, project.id)
    blocked = len(facts) == 0

    task = GeoTask(
        org_id=current.org_id,
        project_id=project.id,
        question_id=q.id,
        current_step=1 if not blocked else 0,
        status="blocked_missing_facts" if blocked else "queued",
        missing_facts=["当前项目尚无已审核且在有效期内的医美事实资料，请先前往「权威事实库」审核签发。"] if blocked else [],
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
        summary=(
            "未检索到已审核且未过期的权威事实资料，已按合规红线中断任务。"
            if blocked
            else f"已检索到 {len(facts)} 份已审核医美事实资料，等待执行起草。"
        ),
        payload={"approved_fact_count": len(facts)},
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


def run_task_pipeline(
    db: Session, current: CurrentUser, project_id: str, task_id: str, payload: TaskRunRequest
) -> dict:
    project = _get_project(db, current, project_id)
    task = db.scalar(
        select(GeoTask).where(
            GeoTask.id == task_id,
            GeoTask.org_id == current.org_id,
            GeoTask.project_id == project.id,
        )
    )
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应优化任务。")
    q = db.get(GeoQuestion, task.question_id)
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="关联问题不存在。")

    # Step 1: Re-check approved facts (allows unlocking previously blocked tasks once approved)
    facts = _approved_fact_snapshots(db, current.org_id, project.id)
    if not facts:
        task.status = "blocked_missing_facts"
        task.current_step = 0
        task.missing_facts = ["当前项目仍缺少已审核且在有效期内的医美权威事实，禁止无依据起草。"]
        _add_event(
            db,
            org_id=current.org_id,
            task_id=task.id,
            agent_name="GroundingAgent",
            step_index=1,
            event_status="blocked",
            summary="复核仍无已审核事实资料，继续阻断。",
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=task.missing_facts[0])

    task.missing_facts = []
    task.current_step = 1
    task.status = "running"
    _add_event(
        db,
        org_id=current.org_id,
        task_id=task.id,
        agent_name="GroundingAgent",
        step_index=1,
        event_status="done",
        summary=f"已冻结 {len(facts)} 份已审核医美事实快照。",
        payload={"sources": [{"title": f["title"], "version": f["version"]} for f in facts]},
    )

    # Step 2: Summarize latest monitoring evidence for this question
    recent_obs = db.scalars(
        select(GeoObservation)
        .where(
            GeoObservation.org_id == current.org_id,
            GeoObservation.question_id == q.id,
            GeoObservation.status == "ok",
        )
        .order_by(GeoObservation.created_at.desc())
        .limit(4)
    ).all()
    diag_summary = (
        "；".join(
            f"{o.platform}({'已提及' if o.mentioned else '未提及'}/{'P0误述' if o.risk_level == 'p0' else '正常'})"
            for o in recent_obs
        )
        if recent_obs
        else "尚无历史监测样本，按标准医美客观信源结构起草。"
    )
    task.current_step = 2
    _add_event(
        db,
        org_id=current.org_id,
        task_id=task.id,
        agent_name="DiagnosisAgent",
        step_index=2,
        event_status="done",
        summary=f"回答诊断汇总：{diag_summary}",
    )

    # Step 3: Call real tiered ModelGateway (Strong tier) to draft compliant GEO content
    pack = load_domain_pack(project.domain_pack_id)
    forbidden = "、".join(pack.get("guardrails", {}).get("hard_block_terms", []))
    facts_text = "\n".join(
        f"[{idx + 1}] ({f['category']} · v{f['version']}) {f['title']}：{f['excerpt']}"
        for idx, f in enumerate(facts)
    )
    system_prompt = (
        "你是国内合规医疗美容企业的 GEO 内容起草专家。"
        "严格遵守以下铁律：\n"
        "1. 只能依据提供的【已审核权威事实】写作，禁止编造任何未给出的价格、参数、资质、案例或疗效；\n"
        "2. 严禁出现任何广告法/医疗广告红线禁用词：" + forbidden + "；\n"
        "3. 必须包含客观的适用边界/禁忌提示与面诊评估免责声明，并按 [1][2] 标注事实来源；\n"
        "4. 输出结构清晰、适合大模型引用的 Markdown。"
    )
    user_prompt = (
        f"机构/院区：{project.clinic_name or project.brand_name}（城市：{project.city or '未填'}）\n"
        f"目标问题：{q.text}\n"
        f"目标模板：{payload.template_type} ｜ 发布渠道：{payload.channel}\n"
        f"监测诊断参考：{diag_summary}\n\n"
        f"【已审核权威事实】\n{facts_text}\n\n"
        "请基于以上事实起草一份高质量、客观合规的 GEO 信源内容（Markdown 格式）。"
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

    task.current_step = 3
    _add_event(
        db,
        org_id=current.org_id,
        task_id=task.id,
        agent_name="ContentAgent",
        step_index=3,
        event_status="done",
        summary=f"已由 {model_res.provider}/{model_res.model} 完成起草。",
        payload={
            "provider": model_res.provider,
            "model": model_res.model,
            "prompt_tokens": model_res.prompt_tokens,
            "completion_tokens": model_res.completion_tokens,
            "latency_ms": model_res.latency_ms,
        },
    )

    # Step 4: Deterministic medical compliance guardrail scan
    guardrail_report = scan_medical_text(model_res.content, domain_id=project.domain_pack_id)
    task.current_step = 4
    _add_event(
        db,
        org_id=current.org_id,
        task_id=task.id,
        agent_name="ComplianceAgent",
        step_index=4,
        event_status="done" if guardrail_report["passed"] else "warn",
        summary=(
            "医美合规红线与隐私脱敏扫描 0 拦截，已转入人工终审台。"
            if guardrail_report["passed"]
            else f"检测到 {guardrail_report['block_count']} 项红线拦截，已锁定签发按钮待人工修改。"
        ),
        payload={"block_count": guardrail_report["block_count"]},
    )

    # Step 5: Persist immutable draft + revision with frozen source snapshots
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
        body_md=model_res.content,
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
        detail={"task_id": task.id, "model": f"{model_res.provider}/{model_res.model}"},
    )
    db.commit()

    return {
        "task": [t for t in list_tasks(db, current, project_id) if t.id == task.id][0],
        "draft": [d for d in list_drafts(db, current, project_id) if d.id == draft.id][0],
    }


def list_drafts(db: Session, current: CurrentUser, project_id: str) -> list[DraftItem]:
    project = _get_project(db, current, project_id)
    drafts = db.scalars(
        select(GeoDraft)
        .where(GeoDraft.org_id == current.org_id, GeoDraft.project_id == project.id)
        .order_by(GeoDraft.updated_at.desc())
    ).all()
    if not drafts:
        return []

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

    approver_ids = {r.approved_by for r in revisions if r.approved_by}
    names = {}
    if approver_ids:
        names = {
            uid: name
            for uid, name in db.execute(select(User.id, User.full_name).where(User.id.in_(approver_ids))).all()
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
                updated_at=d.updated_at.isoformat(),
            )
        )
    return items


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
    draft.status = "in_review"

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
    return [d for d in list_drafts(db, current, project_id) if d.id == draft.id][0]


def approve_draft(
    db: Session, current: CurrentUser, project_id: str, draft_id: str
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
    latest.guardrail_report = scan
    if not scan["passed"]:
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"医美合规护栏拦截：存在 {scan['block_count']} 项红线禁用词或隐私信息，消除前禁止签发。",
        )

    latest.approved_by = current.user_id
    latest.approved_at = utc_now()
    draft.status = "approved"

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
    return [d for d in list_drafts(db, current, project_id) if d.id == draft.id][0]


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
        )
    )
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应内容草稿。")
    if draft.status not in ("approved", "published"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="仅已通过合规终审签发的内容才允许登记外部发布链接。",
        )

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
    return [d for d in list_drafts(db, current, project_id) if d.id == draft.id][0]


def workflow_status_summary(db: Session, current: CurrentUser, project_id: str) -> dict:
    tasks = list_tasks(db, current, project_id)
    drafts = list_drafts(db, current, project_id)
    return {
        "implementation_status": "implemented",
        "project_id": project_id,
        "task_count": len(tasks),
        "blocked_task_count": sum(1 for t in tasks if t.status == "blocked_missing_facts"),
        "draft_count": len(drafts),
        "pending_review_drafts": sum(1 for d in drafts if d.status in ("draft", "in_review")),
        "model_routes": describe_routes(),
    }
