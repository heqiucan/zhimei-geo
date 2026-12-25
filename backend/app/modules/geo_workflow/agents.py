"""Agent registry & live observability for the 5-step GEO workflow (B-line).

Read-only layer on top of existing tables (geo_tasks / geo_task_events / geo_drafts /
geo_observations / knowledge). No migration required. Nothing here calls a paid model.
"""
from __future__ import annotations

from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.models import (
    GeoDraft,
    GeoObservation,
    GeoQuestion,
    GeoTask,
    GeoTaskEvent,
)
from backend.app.core.database import utc_now
from backend.app.core.security import CurrentUser
from backend.app.infra.guardrails.engine import scan_medical_text
from backend.app.infra.model_gateway.gateway import describe_routes
from backend.app.modules.geo_workflow import grounding, service
from backend.app.modules.geo_workflow import pipeline_logic as logic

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
        "role": "按平台取该问题最新监测样本，量化提及率/官方引用率，找出误述、竞品领先等缺口，并生成起草重点",
        "tagline": "先看清 AI 现在怎么说，再决定写什么。",
        "kind": "rules",
        "kind_label": "确定性规则",
        "tier": None,
        "engine": "确定性规则汇总（可升级 Fast 档深层归因）",
        "capabilities": ["每平台取最新样本", "提及率与官方信源引用率", "P0/P1 误述原因提取", "竞品排名领先识别", "输出起草重点"],
        "inputs": ["问题监测样本（平台回答、提及、风险等级）"],
        "outputs": ["结构化诊断（缺口/误述/竞品）", "起草重点（写入提示词）"],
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
        "capabilities": ["五类医美内容模板", "按渠道调整结构", "事实来源标注与溯源校验", "未通过时 1 次受控自动修订", "Token 记账与月额度熔断"],
        "inputs": ["事实快照", "诊断摘要", "模板类型与发布渠道"],
        "outputs": ["Markdown 初稿", "模型/Token/耗时记录"],
        "guardrails": ["禁止编造价格、参数、资质、疗效", "校验引用编号与数值是否有事实依据", "修订无改善则保留原稿", "失败不静默降级为假内容"],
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
        "capabilities": ["禁用词命中（识别否定/序数用法，减少误拦）", "隐私信息脱敏提示", "签发前二次复扫"],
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

# ---------------------------------------------------------------------------
# Presentation extras (static): accent colour, mascot, "how it works" walkthrough and a worked
# example per agent. Kept apart from AGENT_REGISTRY so the governance fields stay untouched.
# ---------------------------------------------------------------------------
AGENT_EXTRAS: dict[str, dict] = {
    "grounding": {
        "accent": "#3b82f6",
        "mascot": "anchor",
        "walkthrough": [
            {"title": "只取“可信”的资料", "body": "仅读取已审核签发、且仍在有效期内的权威事实版本，草稿和过期资料一律不看。"},
            {"title": "按问题挑最相关的", "body": "根据监测问题的关键词排序，最多挑出 12 份最相关的事实放进提示词。"},
            {"title": "冻结成快照", "body": "标题、版本、批文号被写进任务。之后资料库再修改，也不会改变这次起草的依据。"},
            {"title": "没有事实就停下", "body": "0 份可用事实时任务直接阻断，绝不让模型“凭感觉”写医美内容。"},
        ],
        "example": {
            "input": "问题：成都双眼皮修复面诊要查哪些资质？",
            "output": "[1] 成都院执业许可证 v2 · 批文 CD-PDY-2026\n[2] 医师执业注册信息 v1",
        },
    },
    "diagnosis": {
        "accent": "#14b8a6",
        "mascot": "radar",
        "walkthrough": [
            {"title": "每个平台取最新样本", "body": "同一问题在不同 AI 平台上各取最近一次有效回答，避免旧数据干扰。"},
            {"title": "量化两个比率", "body": "计算品牌提及率与官方信源引用率，一眼看出“有没有被说到、说得对不对来源”。"},
            {"title": "找出误述与竞品", "body": "提取 P0/P1 风险回答的误述原因，并统计排名领先的竞品。"},
            {"title": "输出起草重点", "body": "把缺口翻译成给起草师的重点清单，直接写入提示词。"},
        ],
        "example": {
            "input": "3 个平台的最新回答样本",
            "output": "提及率 33% · 官方引用率 0% · 1 项 P1 误述\n起草重点：补全资质与适用边界",
        },
    },
    "content": {
        "accent": "#8b5cf6",
        "mascot": "scribe",
        "walkthrough": [
            {"title": "带着事实写作", "body": "把冻结的事实快照和诊断重点一起交给 Strong 档模型，按所选模板与渠道结构起草。"},
            {"title": "每句话要有出处", "body": "要求用 [n] 标注事实来源，并校验引用编号和数值是否真的来自快照。"},
            {"title": "最多自动修订一次", "body": "护栏未通过时只做 1 次受控修订；如果修订没有变好，就保留原稿。"},
            {"title": "全程记账", "body": "模型、Token、耗时逐次落库，超出月额度会熔断，失败也不会悄悄换成假内容。"},
        ],
        "example": {
            "input": "事实快照 [1][2] + 诊断重点 + 模板：品项决策页",
            "output": "# 成都双眼皮修复资质核验指南\n星悦成都院具备美容外科资质 [1]……",
        },
    },
    "compliance": {
        "accent": "#f59e0b",
        "mascot": "shield",
        "walkthrough": [
            {"title": "本地规则扫描", "body": "草稿全文在本机规则引擎里跑一遍，不会发送给任何外部模型。"},
            {"title": "识别极限词与疗效承诺", "body": "命中“最好、永久、保证”等禁用词；对否定、序数等正常用法会放行，减少误拦。"},
            {"title": "发现隐私信息", "body": "手机号、身份证号等一旦出现就会标出，提醒脱敏。"},
            {"title": "签发前再扫一次", "body": "人工点击签发时会二次复扫，仍有拦截项则返回 HTTP 422。"},
        ],
        "example": {
            "input": "“本方案保证永久有效，预约 138…”",
            "output": "未通过：3 项拦截（保证 / 永久 / 手机号）",
        },
    },
    "human_review": {
        "accent": "#10b981",
        "mascot": "gatekeeper",
        "walkthrough": [
            {"title": "进入双栏审校台", "body": "草稿与上一版并排对比，护栏报告和事实来源就在手边。"},
            {"title": "医务 / 法务逐条把关", "body": "审核员可以评论、驳回或改稿，每次修改都生成不可变的新修订。"},
            {"title": "人来签字", "body": "只有人类合规员能点“签发”，AI 没有这个按钮。"},
            {"title": "留下完整审计链", "body": "冻结引用快照、记录外部发布链接，所有动作都写入审计日志。"},
        ],
        "example": {
            "input": "第 2 修订版 + 护栏报告（0 项拦截）",
            "output": "已签发 · 审计日志 #A-2041",
        },
    },
}

TREND_DAYS = 14
RECENT_RUN_LIMIT = 6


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
            "per_day": {},
        }
        for i in range(1, 6)
    }
    for e in events:
        b = buckets.get(e.step_index)
        if b is None:
            continue
        b["runs"] += 1
        b["tasks"].add(e.task_id)
        if e.created_at is not None:
            day = e.created_at.date()
            b["per_day"][day] = b["per_day"].get(day, 0) + 1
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

    today = utc_now().date()
    days = [today - timedelta(days=TREND_DAYS - 1 - i) for i in range(TREND_DAYS)]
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
            "trend": [b["per_day"].get(d, 0) for d in days],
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
    _pool = grounding.collect_pool(db, current.org_id, project.id)
    fact_count = len(_pool["valid"])
    _pool_excluded = len([e for e in _pool["excluded"] if e["reason_code"] in ("expired", "revoked")])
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
            ("ready", f"{fact_count} 份已审核事实可用" + (f"，{_pool_excluded} 份因过期/撤销等被排除" if _pool_excluded else ""))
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
                **AGENT_EXTRAS.get(a["id"], {}),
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
        "recent_runs": _recent_runs(db, current, project.id, events, q_map, question_of_task),
    }


def preview_grounding_facts(
    db: Session, current: CurrentUser, project_id: str, question_id: str | None = None
) -> dict:
    """What GroundingAgent would freeze right now. Zero model cost, nothing is written.

    Without a question: the whole valid pool plus what was excluded and why.
    With a question: the facts that would be selected for it, with scores and gaps.
    """
    project = service._get_project(db, current, project_id)
    question = None
    if question_id:
        question = db.scalar(
            select(GeoQuestion).where(
                GeoQuestion.id == question_id,
                GeoQuestion.org_id == current.org_id,
                GeoQuestion.project_id == project.id,
            )
        )
        if question is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应目标问题。")
    report = grounding.build_grounding(db, current.org_id, project, question)
    if question is None:
        # No question: show the whole valid pool, not a relevance-filtered subset.
        pool = grounding.collect_pool(db, current.org_id, project.id)
        items_src = [
            {
                "title": f["title"],
                "category": f["category"],
                "version": f["version"],
                "approval_number": f["approval_number"],
                "excerpt": f["excerpt"],
            }
            for f in pool["valid"]
        ]
        count = len(pool["valid"])
    else:
        items_src = report["selected"]
        count = len(report["selected"])
    return {
        "count": count,
        "items": [
            {
                "title": f["title"],
                "category": f["category"],
                "version": f["version"],
                "approval_number": f.get("approval_number") or "",
                "excerpt": (f["excerpt"] or "")[:140],
            }
            for f in items_src[:20]
        ],
        "question_id": question.id if question else None,
        "selected": [{k: v for k, v in f.items() if k != "excerpt"} for f in report["selected"]],
        "excluded": report["excluded"],
        "coverage": report["coverage"],
        "gaps": report["gaps"],
        "warnings": report["warnings"],
        "blocked": report["blocked"],
        "block_reason": report["block_reason"],
        "snapshot_hash": report["snapshot_hash"],
    }


def task_grounding(db: Session, current: CurrentUser, project_id: str, task_id: str) -> dict:
    """The grounding report frozen for a task (from its newest GroundingAgent event)."""
    project = service._get_project(db, current, project_id)
    task = db.scalar(
        select(GeoTask).where(
            GeoTask.id == task_id, GeoTask.org_id == current.org_id, GeoTask.project_id == project.id
        )
    )
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应优化任务。")
    event = db.scalar(
        select(GeoTaskEvent)
        .where(GeoTaskEvent.task_id == task.id, GeoTaskEvent.step_index == 1)
        .order_by(GeoTaskEvent.created_at.desc())
    )
    return {
        "task_id": task.id,
        "status": event.status if event else None,
        "summary": event.summary if event else "",
        "report": (event.payload if event else None) or {},
        "created_at": _iso(event.created_at) if event else None,
    }


def try_compliance_scan(db: Session, current: CurrentUser, project_id: str, text: str) -> dict:
    """Run the local guardrail on arbitrary text. Text is not stored and never sent to a model."""
    project = service._get_project(db, current, project_id)
    report = scan_medical_text(text, domain_id=project.domain_pack_id)
    report["char_count"] = len(text)
    return report


def _recent_runs(
    db: Session,
    current: CurrentUser,
    project_id: str,
    events: list[GeoTaskEvent],
    q_map: dict[str, str],
    question_of_task: dict[str, str],
) -> list[dict]:
    """Last few tasks as a 5-step status chain, so the UI can animate how far each one travelled."""
    order: list[str] = []
    for e in events:  # newest first
        if e.task_id not in order:
            order.append(e.task_id)
        if len(order) >= RECENT_RUN_LIMIT:
            break
    if not order:
        return []
    tasks = {
        t.id: t
        for t in db.scalars(
            select(GeoTask).where(
                GeoTask.org_id == current.org_id, GeoTask.project_id == project_id, GeoTask.id.in_(order)
            )
        ).all()
    }
    latest: dict[str, dict[int, str]] = {tid: {} for tid in order}
    for e in events:  # newest first -> first seen per step wins
        if e.task_id in latest and e.step_index not in latest[e.task_id]:
            latest[e.task_id][e.step_index] = e.status
    runs = []
    for tid in order:
        t = tasks.get(tid)
        if t is None:
            continue
        runs.append(
            {
                "task_id": tid,
                "status": t.status,
                "question_text": q_map.get(question_of_task.get(tid, ""), ""),
                "created_at": _iso(t.created_at),
                "steps": [
                    {"step": i, "agent_id": _AGENT_BY_STEP[i]["id"], "status": latest[tid].get(i, "idle")}
                    for i in range(1, 6)
                ],
            }
        )
    return runs


def task_trace(db: Session, current: CurrentUser, project_id: str, task_id: str) -> dict:
    """Step-by-step replay data for one task: who did what, how long it took, what it cost."""
    project = service._get_project(db, current, project_id)
    task = db.scalar(
        select(GeoTask).where(
            GeoTask.id == task_id, GeoTask.org_id == current.org_id, GeoTask.project_id == project.id
        )
    )
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应优化任务。")
    question = db.get(GeoQuestion, task.question_id)
    events = db.scalars(
        select(GeoTaskEvent).where(GeoTaskEvent.task_id == task.id).order_by(GeoTaskEvent.created_at.asc())
    ).all()

    by_step: dict[int, tuple[GeoTaskEvent, GeoTaskEvent | None]] = {}
    for idx, e in enumerate(events):
        nxt = events[idx + 1] if idx + 1 < len(events) else None
        by_step[e.step_index] = (e, nxt)  # last event per step wins

    steps = []
    total_ms = 0
    total_tokens = 0
    for i in range(1, 6):
        reg = _AGENT_BY_STEP[i]
        base = {
            "step": i,
            "agent_id": reg["id"],
            "agent_name": reg["name"],
            "codename": reg["codename"],
            "kind": reg["kind"],
        }
        if i not in by_step:
            steps.append({**base, "status": "idle", "summary": "", "duration_ms": None, "tokens": 0, "at": None})
            continue
        ev, nxt = by_step[i]
        payload = ev.payload or {}
        duration = payload.get("latency_ms")
        if not isinstance(duration, (int, float)) and nxt is not None and ev.created_at and nxt.created_at:
            duration = max(0.0, (nxt.created_at - ev.created_at).total_seconds() * 1000)
        duration_ms = round(duration) if isinstance(duration, (int, float)) else None
        tokens = int(payload.get("prompt_tokens") or 0) + int(payload.get("completion_tokens") or 0)
        total_ms += duration_ms or 0
        total_tokens += tokens
        steps.append(
            {**base, "status": ev.status, "summary": ev.summary, "duration_ms": duration_ms, "tokens": tokens, "at": _iso(ev.created_at)}
        )
    return {
        "task_id": task.id,
        "status": task.status,
        "question_text": question.text if question else "",
        "total_ms": total_ms,
        "total_tokens": total_tokens,
        "steps": steps,
    }


def preview_diagnosis(db: Session, current: CurrentUser, project_id: str, question_id: str | None) -> dict:
    """Run DiagnosisAgent's deterministic analysis on stored observations. Zero model cost, nothing written."""
    project = service._get_project(db, current, project_id)
    base = (
        select(GeoQuestion)
        .where(GeoQuestion.org_id == current.org_id, GeoQuestion.project_id == project.id)
    )
    if question_id:
        question = db.scalar(base.where(GeoQuestion.id == question_id))
        if question is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应监测问题。")
    else:
        question = db.scalar(
            base.join(GeoObservation, GeoObservation.question_id == GeoQuestion.id)
            .where(GeoObservation.status == "ok")
            .order_by(GeoObservation.created_at.desc())
            .limit(1)
        ) or db.scalar(base.order_by(GeoQuestion.created_at.desc()).limit(1))
        if question is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="当前项目还没有监测问题。")
    obs = db.scalars(
        select(GeoObservation)
        .where(
            GeoObservation.org_id == current.org_id,
            GeoObservation.question_id == question.id,
            GeoObservation.status == "ok",
        )
        .order_by(GeoObservation.created_at.desc())
        .limit(40)
    ).all()
    d = logic.build_diagnosis(service._observation_dicts(obs), brand_name=project.brand_name)
    return {
        "question_id": question.id,
        "question_text": question.text,
        **{
            k: d[k]
            for k in (
                "sample_count",
                "platforms",
                "mention_rate",
                "official_cited_rate",
                "p0_count",
                "p1_count",
                "gaps",
                "focus",
                "misstatements",
                "top_competitors",
                "summary",
            )
        },
    }
