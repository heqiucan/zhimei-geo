"""Agent registry & live observability for the 5-step GEO workflow (B-line).

Read-only layer on top of existing tables (geo_tasks / geo_task_events / geo_drafts /
geo_observations / knowledge). No migration required. Nothing here calls a paid model.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.models import (
    GeoDraft,
    GeoObservation,
    GeoQuestion,
    GeoTask,
    GeoTaskEvent,
)
from backend.app.core.security import CurrentUser
from backend.app.infra.guardrails.engine import scan_medical_text
from backend.app.infra.model_gateway.gateway import describe_routes
from backend.app.modules.geo_workflow import service

# ---------------------------------------------------------------------------
# Static registry: who each agent is, what it may do, and what it must never do.
# ---------------------------------------------------------------------------
AGENT_REGISTRY: list[dict] = [
    {
        "id": "grounding",
        "step": 1,
        "event_name": "GroundingAgent",
        "name": "事实锚定官",
        "codename": "Anchor",
        "role": "只读取已审核、未过期的权威事实，并冻结成快照",
        "tagline": "没有事实，就没有内容。",
        "kind": "retrieval",
        "kind_label": "事实检索",
        "tier": None,
        "engine": "PostgreSQL 精确检索（后续可叠加 pgvector）",
        "capabilities": ["筛选已审核版本", "过滤过期资料", "冻结事实快照", "缺事实时阻断任务"],
        "inputs": ["权威事实库（已审核版本）"],
        "outputs": ["事实快照 [1][2]…", "阻断原因（若无事实）"],
        "guardrails": ["0 条事实强制阻断", "不读取草稿/未审核版本", "不调用任何大模型"],
        "try_it": "facts_preview",
    },
    {
        "id": "diagnosis",
        "step": 2,
        "event_name": "DiagnosisAgent",
        "name": "缺口诊断师",
        "codename": "Insight",
        "role": "读取该问题最近的监测样本，判断品牌是否被提及、是否有 P0 误述",
        "tagline": "先看清 AI 现在怎么说，再决定写什么。",
        "kind": "rules",
        "kind_label": "确定性规则",
        "tier": None,
        "engine": "确定性规则汇总（可升级 Fast 档深层归因）",
        "capabilities": ["汇总最近 4 条监测样本", "识别未提及", "标注 P0 资质误述"],
        "inputs": ["问题监测样本（平台回答、提及、风险等级）"],
        "outputs": ["诊断摘要（写入起草提示词）"],
        "guardrails": ["只读监测数据", "无样本时按标准医美信源结构起草"],
        "try_it": None,
    },
    {
        "id": "content",
        "step": 3,
        "event_name": "ContentAgent",
        "name": "合规起草师",
        "codename": "Scribe",
        "role": "严格依据冻结的事实快照，起草带 [n] 溯源标注的 Markdown 初稿",
        "tagline": "每一句话都要有出处。",
        "kind": "llm",
        "kind_label": "大模型 · Strong 档",
        "tier": "strong",
        "engine": "分级模型网关（DeepSeek / 智谱 主备）",
        "capabilities": ["五类医美内容模板", "按渠道调整结构", "事实来源标注", "Token 记账与月额度熔断"],
        "inputs": ["事实快照", "诊断摘要", "模板类型与发布渠道"],
        "outputs": ["Markdown 初稿", "模型/Token/耗时记录"],
        "guardrails": ["禁止编造价格、参数、资质、疗效", "提示词内置广告法禁用词", "失败不静默降级为假内容"],
        "try_it": "model_route",
    },
    {
        "id": "compliance",
        "step": 4,
        "event_name": "ComplianceAgent",
        "name": "红线审查官",
        "codename": "Sentinel",
        "role": "扫描广告法极限词、疗效承诺与手机号/身份证等隐私信息",
        "tagline": "不过红线，不进终审。",
        "kind": "rules",
        "kind_label": "本地规则引擎 · 0 成本",
        "tier": None,
        "engine": "本地确定性规则引擎（可叠加 Fast 档句级核验）",
        "capabilities": ["禁用词命中", "隐私信息脱敏提示", "签发前二次复扫"],
        "inputs": ["草稿正文"],
        "outputs": ["护栏报告（通过/拦截 + 命中明细）"],
        "guardrails": ["有拦截则签发返回 HTTP 422", "文本不发送给外部模型"],
        "try_it": "compliance_scan",
    },
    {
        "id": "human_review",
        "step": 5,
        "event_name": "HumanReview",
        "name": "终审门禁",
        "codename": "Gatekeeper",
        "role": "草稿进入双栏审校台，由医务/法务合规员人工终审签发",
        "tagline": "AI 起草，人来签字。",
        "kind": "human",
        "kind_label": "人工终审",
        "tier": None,
        "engine": "不可变修订链 + 审计留痕",
        "capabilities": ["双栏对比修订", "冻结引用快照", "签发与外部发布回链登记"],
        "inputs": ["草稿修订版", "护栏报告"],
        "outputs": ["已签发草稿", "审计日志"],
        "guardrails": ["AI 不能代签", "护栏未通过则禁止签发"],
        "try_it": "review_queue",
    },
]

_AGENT_BY_STEP = {a["step"]: a for a in AGENT_REGISTRY}
_FINISHED = {"done", "warn", "blocked", "failed"}


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def _agent_stats(events: list[GeoTaskEvent]) -> dict[int, dict]:
    """Aggregate per step_index from newest-first events."""
    buckets: dict[int, dict] = {
        i: {
            "runs": 0,
            "done": 0,
            "warn": 0,
            "blocked": 0,
            "failed": 0,
            "pending": 0,
            "latencies": [],
            "tokens": 0,
            "tasks": set(),
            "last_run_at": None,
        }
        for i in range(1, 6)
    }
    for e in events:
        b = buckets.get(e.step_index)
        if b is None:
            continue
        b["runs"] += 1
        b["tasks"].add(e.task_id)
        if e.status in ("done", "warn", "blocked", "failed"):
            b[e.status] += 1
        else:
            b["pending"] += 1
        if b["last_run_at"] is None:
            b["last_run_at"] = e.created_at  # newest first
        p = e.payload or {}
        if isinstance(p.get("latency_ms"), (int, float)):
            b["latencies"].append(float(p["latency_ms"]))
        b["tokens"] += int(p.get("prompt_tokens") or 0) + int(p.get("completion_tokens") or 0)

    out: dict[int, dict] = {}
    for step, b in buckets.items():
        finished = b["done"] + b["warn"] + b["blocked"] + b["failed"]
        out[step] = {
            "runs": b["runs"],
            "tasks_reached": len(b["tasks"]),
            "done": b["done"],
            "warn": b["warn"],
            "blocked": b["blocked"],
            "failed": b["failed"],
            "pending": b["pending"],
            "success_rate": round(b["done"] / finished * 100, 1) if finished else None,
            "avg_latency_ms": round(sum(b["latencies"]) / len(b["latencies"])) if b["latencies"] else None,
            "total_tokens": b["tokens"],
            "last_run_at": _iso(b["last_run_at"]),
        }
    return out


def agents_overview(db: Session, current: CurrentUser, project_id: str) -> dict:
    project = service._get_project(db, current, project_id)

    rows = db.execute(
        select(GeoTaskEvent, GeoTask.question_id)
        .join(GeoTask, GeoTaskEvent.task_id == GeoTask.id)
        .where(GeoTask.org_id == current.org_id, GeoTask.project_id == project.id)
        .order_by(GeoTaskEvent.created_at.desc())
        .limit(2000)
    ).all()
    events = [r[0] for r in rows]
    question_of_task = {r[0].task_id: r[1] for r in rows}
    stats = _agent_stats(events)

    q_map = {
        q.id: q.text
        for q in db.scalars(
            select(GeoQuestion).where(GeoQuestion.org_id == current.org_id, GeoQuestion.project_id == project.id)
        ).all()
    }

    # ---- live health signals (cheap, read-only) ----
    fact_count = len(service._approved_fact_snapshots(db, current.org_id, project.id))
    obs_count = (
        db.scalar(
            select(func.count(GeoObservation.id))
            .join(GeoQuestion, GeoObservation.question_id == GeoQuestion.id)
            .where(
                GeoObservation.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
                GeoObservation.status == "ok",
            )
        )
        or 0
    )
    routes = describe_routes()
    strong = next((r for r in routes if r["tier"] == "strong"), None)
    strong_ready = bool(strong and (strong["primary_key_ready"] or strong["fallback_key_ready"]))
    pending_review = (
        db.scalar(
            select(func.count(GeoDraft.id)).where(
                GeoDraft.org_id == current.org_id,
                GeoDraft.project_id == project.id,
                GeoDraft.status.in_(("draft", "in_review")),
            )
        )
        or 0
    )

    health = {
        "grounding": (
            ("ready", f"{fact_count} 份已审核事实可用")
            if fact_count
            else ("blocked", "缺少已审核事实，任务将被阻断")
        ),
        "diagnosis": (
            ("ready", f"{obs_count} 条有效监测样本")
            if obs_count
            else ("attention", "暂无监测样本，将按标准结构起草")
        ),
        "content": (
            ("ready", "主/备模型 Key 已就绪")
            if strong_ready
            else ("offline", "Strong 档主/备模型缺少对应 API Key")
        ),
        "compliance": ("ready", "本地规则引擎在线"),
        "human_review": (
            ("attention", f"{pending_review} 份草稿等待终审")
            if pending_review
            else ("ready", "无待终审草稿")
        ),
    }

    agents = []
    for a in AGENT_REGISTRY:
        state, note = health[a["id"]]
        agents.append(
            {
                **{k: v for k, v in a.items() if k != "event_name"},
                "health": state,
                "health_note": note,
                "stats": stats[a["step"]],
            }
        )

    # ---- recent activity feed (newest first) ----
    activity = []
    for e in events[:15]:
        ag = _AGENT_BY_STEP.get(e.step_index)
        activity.append(
            {
                "id": e.id,
                "task_id": e.task_id,
                "agent_id": ag["id"] if ag else "",
                "agent_name": ag["name"] if ag else e.agent_name,
                "step_index": e.step_index,
                "status": e.status,
                "summary": e.summary,
                "question_text": q_map.get(question_of_task.get(e.task_id, ""), ""),
                "created_at": _iso(e.created_at),
            }
        )

    # ---- funnel: how many tasks reached / survived each step ----
    total_tasks = (
        db.scalar(
            select(func.count(GeoTask.id)).where(GeoTask.org_id == current.org_id, GeoTask.project_id == project.id)
        )
        or 0
    )
    completed_tasks = (
        db.scalar(
            select(func.count(GeoTask.id)).where(
                GeoTask.org_id == current.org_id,
                GeoTask.project_id == project.id,
                GeoTask.status == "completed",
            )
        )
        or 0
    )

    return {
        "project_id": project.id,
        "total_tasks": total_tasks,
        "completed_tasks": completed_tasks,
        "agents": agents,
        "activity": activity,
    }


def preview_grounding_facts(db: Session, current: CurrentUser, project_id: str) -> dict:
    """What GroundingAgent would freeze right now. Zero model cost."""
    project = service._get_project(db, current, project_id)
    facts = service._approved_fact_snapshots(db, current.org_id, project.id)
    return {
        "count": len(facts),
        "items": [
            {
                "title": f["title"],
                "category": f["category"],
                "version": f["version"],
                "approval_number": f.get("approval_number") or "",
                "excerpt": (f["excerpt"] or "")[:140],
            }
            for f in facts[:20]
        ],
    }


def try_compliance_scan(db: Session, current: CurrentUser, project_id: str, text: str) -> dict:
    """Run the local guardrail on arbitrary text. Text is not stored and never sent to a model."""
    project = service._get_project(db, current, project_id)
    report = scan_medical_text(text, domain_id=project.domain_pack_id)
    report["char_count"] = len(text)
    return report
