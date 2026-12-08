"""Read-only observability for the tiered model gateway & monthly quota (B-line).

Builds one payload for the "模型路由与额度" page from existing tables:
sys_organizations (quota counters) + sys_model_calls (every gateway call).
No migration. Never calls a model.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.database import utc_now
from backend.app.core.models import ModelCallLog, Organization
from backend.app.core.security import CurrentUser
from backend.app.infra.model_gateway.gateway import describe_routes
from backend.app.modules.geo_workflow import service

SERIES_DAYS = 14
TIER_PURPOSE = {
    "fast": "高频轻量：诊断归因、句级核验",
    "strong": "深度起草：合规内容生成",
}


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _tokens(row: ModelCallLog) -> int:
    return int(row.prompt_tokens or 0) + int(row.completion_tokens or 0)


def _pct(used: int, quota: int) -> float:
    return round(used / quota * 100, 1) if quota > 0 else 0.0


def _level(used: int, quota: int) -> str:
    if quota <= 0:
        return "ok"
    ratio = used / quota
    if ratio >= 1:
        return "blown"
    if ratio >= 0.95:
        return "critical"
    if ratio >= 0.8:
        return "warn"
    return "ok"


def _bucket() -> dict:
    return {"calls": 0, "ok": 0, "failed": 0, "tokens": 0, "latencies": [], "last_used": None}


def _add(bucket: dict, row: ModelCallLog) -> None:
    bucket["calls"] += 1
    if row.outcome == "ok":
        bucket["ok"] += 1
        bucket["tokens"] += _tokens(row)
        if row.latency_ms is not None:
            bucket["latencies"].append(row.latency_ms)
    else:
        bucket["failed"] += 1
    ts = _utc(row.created_at)
    if bucket["last_used"] is None or ts > bucket["last_used"]:
        bucket["last_used"] = ts


def _finish(bucket: dict, **extra) -> dict:
    lat = bucket["latencies"]
    return {
        **extra,
        "calls": bucket["calls"],
        "ok": bucket["ok"],
        "failed": bucket["failed"],
        "success_rate": round(bucket["ok"] / bucket["calls"] * 100, 1) if bucket["calls"] else None,
        "tokens": bucket["tokens"],
        "avg_latency_ms": round(sum(lat) / len(lat)) if lat else None,
        "last_used_at": bucket["last_used"].isoformat() if bucket["last_used"] else None,
    }


def gateway_overview(db: Session, current: CurrentUser, project_id: str) -> dict:
    project = service._get_project(db, current, project_id)
    org = db.get(Organization, current.org_id)

    now = utc_now()
    now = _utc(now)
    month_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    since = min(month_start, now - timedelta(days=SERIES_DAYS))

    logs = db.scalars(
        select(ModelCallLog)
        .where(ModelCallLog.org_id == current.org_id, ModelCallLog.created_at >= since)
        .order_by(ModelCallLog.created_at.desc())
        .limit(5000)
    ).all()
    month_logs = [r for r in logs if _utc(r.created_at) >= month_start]

    # ---------------- aggregates (this month, whole organisation) ----------------
    by_tier: dict[str, dict] = defaultdict(_bucket)
    by_model: dict[tuple[str, str], dict] = defaultdict(_bucket)
    by_op: dict[str, dict] = defaultdict(_bucket)
    month_total = _bucket()
    project_tokens = 0
    unreported_usage = 0
    for r in month_logs:
        _add(by_tier[r.tier], r)
        _add(by_model[(r.provider, r.model)], r)
        _add(by_op[r.operation], r)
        _add(month_total, r)
        if r.project_id == project.id and r.outcome == "ok":
            project_tokens += _tokens(r)
        if r.outcome == "ok" and r.prompt_tokens is None and r.completion_tokens is None:
            unreported_usage += 1

    log_tokens = month_total["tokens"]

    # ---------------- quota ----------------
    token_quota = org.monthly_token_quota if org else 0
    token_used = org.monthly_token_used if org else 0
    probe_quota = org.monthly_probe_quota if org else 0
    probe_used = org.monthly_probe_used if org else 0

    elapsed_days = max(1.0, (now - month_start).total_seconds() / 86400)
    daily_avg = log_tokens / elapsed_days
    remaining = max(0, token_quota - token_used)
    quota = {
        "token_quota": token_quota,
        "token_used": token_used,
        "token_remaining": remaining,
        "token_pct": _pct(token_used, token_quota),
        "token_level": _level(token_used, token_quota),
        "log_tokens_this_month": log_tokens,
        "project_tokens_this_month": project_tokens,
        "daily_avg_tokens": round(daily_avg),
        "projected_month_tokens": round(daily_avg * days_in_month),
        "days_left_at_pace": round(remaining / daily_avg, 1) if daily_avg > 0 else None,
        "days_left_in_month": max(0, days_in_month - now.day),
        "probe_quota": probe_quota,
        "probe_used": probe_used,
        "probe_remaining": max(0, probe_quota - probe_used),
        "probe_pct": _pct(probe_used, probe_quota),
        "probe_level": _level(probe_used, probe_quota),
    }

    # ---------------- routes ----------------
    routes = []
    for r in describe_routes():
        tier_stats = _finish(by_tier[r["tier"]] if r["tier"] in by_tier else _bucket())

        def node(provider: str | None, model: str | None, key_ready: bool) -> dict | None:
            if not provider:
                return None
            b = by_model.get((provider, model or ""))
            return _finish(b if b else _bucket(), provider=provider, model=model, key_ready=key_ready)

        routes.append(
            {
                "tier": r["tier"],
                "purpose": TIER_PURPOSE.get(r["tier"], ""),
                "primary": node(r["primary_provider"], r["primary_model"], r["primary_key_ready"]),
                "fallback": node(r["fallback_provider"], r["fallback_model"], r["fallback_key_ready"]),
                "stats": tier_stats,
            }
        )

    # ---------------- daily series (last 14 days, zero-filled) ----------------
    per_day: dict[str, dict] = defaultdict(lambda: {"tokens": 0, "calls": 0, "failed": 0})
    for r in logs:
        d = _utc(r.created_at).date().isoformat()
        per_day[d]["calls"] += 1
        if r.outcome == "ok":
            per_day[d]["tokens"] += _tokens(r)
        else:
            per_day[d]["failed"] += 1
    today = now.date()
    series = []
    for i in range(SERIES_DAYS - 1, -1, -1):
        day = (today - timedelta(days=i)).isoformat()
        series.append({"date": day, **per_day.get(day, {"tokens": 0, "calls": 0, "failed": 0})})

    # ---------------- recent calls (this project) ----------------
    recent_rows = [r for r in logs if r.project_id == project.id][:12]
    recent = [
        {
            "id": r.id,
            "created_at": _utc(r.created_at).isoformat(),
            "tier": r.tier,
            "provider": r.provider,
            "model": r.model,
            "operation": r.operation,
            "outcome": r.outcome,
            "tokens": _tokens(r) if r.outcome == "ok" else None,
            "latency_ms": r.latency_ms,
            "error_message": r.error_message or "",
        }
        for r in recent_rows
    ]

    # ---------------- alerts ----------------
    alerts: list[dict] = []

    def alert(level: str, title: str, detail: str) -> None:
        alerts.append({"level": level, "title": title, "detail": detail})

    lvl = quota["token_level"]
    if lvl == "blown":
        alert("danger", "Token 月度额度已用尽", "网关已触发成本熔断，所有模型调用会被拒绝，直到额度恢复。")
    elif lvl == "critical":
        alert("danger", "Token 额度即将用尽", f"已用 {quota['token_pct']}%，剩余 {remaining:,} tokens。")
    elif lvl == "warn":
        alert("warn", "Token 额度已超过 80%", f"已用 {quota['token_pct']}%，请评估是否需要扩容。")
    if quota["days_left_at_pace"] is not None and quota["days_left_at_pace"] < quota["days_left_in_month"] and lvl == "ok":
        alert(
            "warn",
            "按当前速度，额度撑不到月底",
            f"预计 {quota['days_left_at_pace']} 天后用尽，本月还剩 {quota['days_left_in_month']} 天。",
        )
    if token_used > log_tokens * 1.05 + 1000:
        alert(
            "warn",
            "额度计数器大于本月实际调用记录",
            f"计数器 {token_used:,} vs 本月调用记录 {log_tokens:,}。当前代码只累加、不按月重置，可能是上月用量未清零。",
        )
    if quota["probe_level"] in ("warn", "critical", "blown"):
        alert("warn", "监测探针额度偏低", f"已用 {quota['probe_pct']}%，剩余 {quota['probe_remaining']} 条。")

    for rt in routes:
        label = "Fast" if rt["tier"] == "fast" else "Strong"
        if rt["primary"] is None or not rt["primary"]["key_ready"]:
            alert("danger", f"{label} 档主模型缺少 API Key", "请在 .env 中配置对应服务商的 Key，否则该档位调用必然失败。")
        if rt["fallback"] is None:
            alert("warn", f"{label} 档未配置备用模型", "主模型一旦故障或超时，调用将直接失败，没有自动降级。")
        elif not rt["fallback"]["key_ready"]:
            alert("warn", f"{label} 档备用模型缺少 API Key", "备用路由当前无法生效。")
    fast = next((r for r in routes if r["tier"] == "fast"), None)
    if fast and fast["stats"]["calls"] == 0:
        alert("info", "Fast 档本月 0 次调用", "目前没有 Agent 使用 Fast 档，所有模型成本都在 Strong 档。")

    day_ago = now - timedelta(hours=24)
    last24 = [r for r in logs if _utc(r.created_at) >= day_ago]
    if len(last24) >= 5:
        bad = sum(1 for r in last24 if r.outcome != "ok")
        if bad / len(last24) > 0.2:
            alert("warn", "近 24 小时失败率偏高", f"{bad} / {len(last24)} 次调用失败或超时。")
    if unreported_usage:
        alert("info", "部分调用未返回 Token 用量", f"{unreported_usage} 次成功调用缺少 usage 字段，Token 统计可能偏低。")

    order = {"danger": 0, "warn": 1, "info": 2}
    alerts.sort(key=lambda a: order[a["level"]])

    return {
        "project_id": project.id,
        "generated_at": now.isoformat(),
        "quota": quota,
        "routes": routes,
        "totals": _finish(month_total),
        "by_model": sorted(
            (_finish(b, provider=k[0], model=k[1]) for k, b in by_model.items()),
            key=lambda x: x["tokens"],
            reverse=True,
        ),
        "by_operation": sorted(
            (_finish(b, operation=k) for k, b in by_op.items()), key=lambda x: x["tokens"], reverse=True
        ),
        "series": series,
        "recent_calls": recent,
        "alerts": alerts,
    }
