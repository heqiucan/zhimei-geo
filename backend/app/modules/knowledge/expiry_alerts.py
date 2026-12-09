"""Expiring & expired credential background scanner and Webhook alert dispatcher (A-line).

Uses append-only `sys_audit_logs` (`action = 'kb_source.expiry_alerted'`) for 24h alert
deduplication — zero extra tables or Alembic migrations required.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.config import get_settings
from backend.app.core.database import utc_now
from backend.app.core.models import (
    AuditLog,
    GeoMonitorSchedule,
    GeoProject,
    KnowledgeSource,
    KnowledgeSourceVersion,
)
from backend.app.modules.geo_monitor.alerts import mask_webhook_url, validate_webhook_url

logger = logging.getLogger(__name__)
EXPIRING_SOON_DAYS = 30


def _aware_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def send_expiry_alert_webhook(
    *,
    webhook_url: str,
    project_name: str,
    expiring_items: list[dict],
    expired_items: list[dict],
) -> tuple[bool, str]:
    target = (webhook_url or "").strip() or get_settings().alert_webhook_url.strip()
    if not target:
        return False, "NO_WEBHOOK_CONFIGURED"

    try:
        safe_target = validate_webhook_url(target, resolve_dns=True)
    except ValueError as exc:
        logger.warning("KB expiry webhook blocked by SSRF guard (%s): %s", mask_webhook_url(target), exc)
        return False, "SSRF_BLOCKED"

    lines = [f"【智媒 GEO · 医美证照到期预警】院区项目：{project_name}"]
    if expired_items:
        lines.append(f"• 已过期（已自动从官网导出及创作引用剔除）：{len(expired_items)} 份")
        for it in expired_items[:5]:
            lines.append(f"  - [{it['category']}] {it['title']}（到期日：{it['expires_at'][:10]}）")
    if expiring_items:
        lines.append(f"• 30 天内临期预警（请尽快续期升版）：{len(expiring_items)} 份")
        for it in expiring_items[:5]:
            lines.append(f"  - [{it['category']}] {it['title']}（剩余 {it['days_until_expiry']} 天）")

    summary_text = "\n".join(lines)
    payload = {
        "msgtype": "text",
        "text": {"content": summary_text},
        "msg_type": "text",
        "content": {"text": summary_text},
        "zhimei_geo_event": {
            "event": "kb_credential_expiry_alert",
            "project_name": project_name,
            "expired_count": len(expired_items),
            "expiring_soon_count": len(expiring_items),
        },
    }
    try:
        with httpx.Client(timeout=8.0, follow_redirects=False) as client:
            resp = client.post(safe_target, json=payload)
            if 200 <= resp.status_code < 300:
                return True, f"HTTP_{resp.status_code}"
            return False, f"HTTP_{resp.status_code}"
    except Exception as exc:
        logger.warning("KB expiry webhook failed: %s", exc)
        return False, type(exc).__name__


def check_expiring_credentials_once(
    db: Session,
    *,
    org_id: str | None = None,
    project_id: str | None = None,
    within_days: int = EXPIRING_SOON_DAYS,
    force: bool = False,
) -> dict:
    """Scan active approved credentials for expiring_soon / expired items and alert once per 24h."""
    now = utc_now()
    soon_cutoff = now + timedelta(days=within_days)
    dedup_since = now - timedelta(hours=24)

    src_stmt = select(KnowledgeSource).where(KnowledgeSource.is_archived.is_(False))
    if org_id:
        src_stmt = src_stmt.where(KnowledgeSource.org_id == org_id)
    if project_id:
        src_stmt = src_stmt.where(KnowledgeSource.project_id == project_id)
    sources = list(db.scalars(src_stmt).all())
    if not sources:
        return {"checked_sources": 0, "expiring_soon_count": 0, "expired_count": 0, "alerted_count": 0, "webhook_sent": False}

    src_map = {s.id: s for s in sources}
    versions = list(
        db.scalars(
            select(KnowledgeSourceVersion)
            .where(KnowledgeSourceVersion.source_id.in_(list(src_map.keys())))
            .order_by(KnowledgeSourceVersion.version.desc())
        ).all()
    )
    latest_ver_by_src: dict[str, KnowledgeSourceVersion] = {}
    for v in versions:
        if v.source_id not in latest_ver_by_src:
            latest_ver_by_src[v.source_id] = v

    # Collect recently alerted source IDs (within 24h)
    recently_alerted: set[str] = set()
    if not force:
        recent_logs = db.scalars(
            select(AuditLog.target_id).where(
                AuditLog.action == "kb_source.expiry_alerted",
                AuditLog.created_at >= dedup_since,
                AuditLog.target_id.in_(list(src_map.keys())),
            )
        ).all()
        recently_alerted = {str(tid) for tid in recent_logs if tid}

    by_project: dict[str, dict[str, list[dict]]] = {}
    expiring_total = 0
    expired_total = 0
    newly_alerted = 0

    for sid, src in src_map.items():
        ver = latest_ver_by_src.get(sid)
        if ver is None or ver.expires_at is None:
            continue
        # Only alert active approved credentials (or already-approved credentials that crossed expiry)
        if ver.status not in ("approved", "expired"):
            continue
        exp = _aware_utc(ver.expires_at)
        if exp is None:
            continue
        days_left = (exp - now).days
        if exp < now:
            state = "expired"
            expired_total += 1
        elif exp <= soon_cutoff:
            state = "expiring_soon"
            expiring_total += 1
        else:
            continue

        if sid in recently_alerted:
            continue

        bucket = by_project.setdefault(
            src.project_id,
            {"expiring": [], "expired": [], "pending": [], "org_id": src.org_id},  # type: ignore[dict-item]
        )
        entry = {
            "source_id": src.id,
            "title": src.title,
            "category": src.category,
            "approval_number": ver.approval_number,
            "expires_at": exp.isoformat(),
            "days_until_expiry": days_left,
            "expiry_status": state,
        }
        if state == "expired":
            bucket["expired"].append(entry)
        else:
            bucket["expiring"].append(entry)
        bucket["pending"].append(entry)

    webhook_sent = False
    audit_written = False
    for pid, bucket in by_project.items():
        proj = db.get(GeoProject, pid)
        if proj is None:
            continue
        # Prefer project schedule webhook if present, else global ALERT_WEBHOOK_URL
        sched_hook = db.scalar(
            select(GeoMonitorSchedule.p0_alert_webhook).where(
                GeoMonitorSchedule.project_id == pid,
                GeoMonitorSchedule.is_archived.is_(False),
                GeoMonitorSchedule.p0_alert_webhook != "",
            )
        )
        ok, status_code = send_expiry_alert_webhook(
            webhook_url=sched_hook or "",
            project_name=proj.name,
            expiring_items=bucket["expiring"],
            expired_items=bucket["expired"],
        )
        if ok:
            webhook_sent = True

        # Only persist 24h dedup audit entries after delivery succeeds (or when no webhook is configured).
        # If webhook delivery fails, do NOT suppress alerts for 24h — record failure and retry next cycle.
        if ok or status_code == "NO_WEBHOOK_CONFIGURED":
            for entry in bucket["pending"]:
                record_audit(
                    db,
                    org_id=str(bucket["org_id"]),
                    actor_user_id=None,
                    action="kb_source.expiry_alerted",
                    target_type="kb_source",
                    target_id=entry["source_id"],
                    detail={**entry, "delivery_status": status_code},
                )
                newly_alerted += 1
                audit_written = True
        else:
            record_audit(
                db,
                org_id=str(bucket["org_id"]),
                actor_user_id=None,
                action="kb_source.expiry_alert_failed",
                target_type="geo_project",
                target_id=pid,
                detail={
                    "reason": status_code,
                    "source_ids": [e["source_id"] for e in bucket["pending"]],
                },
            )
            audit_written = True

    if audit_written:
        db.commit()

    return {
        "checked_sources": len(sources),
        "expiring_soon_count": expiring_total,
        "expired_count": expired_total,
        "alerted_count": newly_alerted,
        "webhook_sent": webhook_sent,
    }
