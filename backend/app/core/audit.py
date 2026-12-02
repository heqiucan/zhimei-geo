"""Append-only enterprise audit trail helper."""
from typing import Any

from sqlalchemy.orm import Session

from backend.app.core.models import AuditLog


def record_audit(
    db: Session,
    *,
    org_id: str,
    actor_user_id: str | None,
    action: str,
    target_type: str,
    target_id: str,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        org_id=org_id,
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        detail=detail or {},
    )
    db.add(entry)
    return entry
