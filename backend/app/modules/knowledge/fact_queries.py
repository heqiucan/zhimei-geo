"""Single source of truth for resolving active approved knowledge facts (A-line).

Unifies the previously divergent definitions across overview_service, fact_check,
expiry_alerts, and knowledge/service, and supports point-in-time (`as_of`) lookups
so offline reanalysis checks historical answers against facts valid at that moment.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.database import utc_now
from backend.app.core.models import KnowledgeSource, KnowledgeSourceVersion


def aware_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def resolve_effective_approved_version(
    versions_desc: list[KnowledgeSourceVersion],
    *,
    as_of: datetime | None = None,
    include_expired: bool = False,
) -> KnowledgeSourceVersion | None:
    """Resolve the active approved version for one source from version-descending rows.

    Rules (single truth across all modules):
    1. If `as_of` is given, ignore versions created after `as_of`.
    2. If the newest eligible version is `revoked`, the source is revoked -> None.
    3. Pick the newest eligible `approved` (or `expired` when `include_expired=True`) version.
    4. Unless `include_expired=True`, exclude versions with `expires_at <= check_time`.
    """
    check_time = aware_utc(as_of) or utc_now()
    eligible = versions_desc
    cutoff = aware_utc(as_of)
    if cutoff is not None:
        eligible = [
            v
            for v in versions_desc
            if (aware_utc(v.created_at) or cutoff) <= cutoff
            and (v.status != "approved" or (aware_utc(v.approved_at) or aware_utc(v.created_at) or cutoff) <= cutoff)
        ]

    if not eligible:
        return None
    if eligible[0].status == "revoked":
        return None

    allowed_statuses = ("approved", "expired") if include_expired else ("approved",)
    candidate = next((v for v in eligible if v.status in allowed_statuses), None)
    if candidate is None:
        return None

    if not include_expired and candidate.expires_at is not None:
        exp = aware_utc(candidate.expires_at)
        if exp is not None and exp <= check_time:
            return None

    return candidate


def query_active_approved_versions(
    db: Session,
    *,
    org_id: str,
    project_id: str,
    as_of: datetime | None = None,
    include_expired: bool = False,
) -> list[tuple[KnowledgeSource, KnowledgeSourceVersion]]:
    """Return `(source, active_approved_version)` pairs valid at `as_of` (default: now)."""
    sources = list(
        db.scalars(
            select(KnowledgeSource)
            .where(
                KnowledgeSource.org_id == org_id,
                KnowledgeSource.project_id == project_id,
                KnowledgeSource.is_archived.is_(False),
            )
            .order_by(KnowledgeSource.created_at.desc())
        ).all()
    )
    if not sources:
        return []

    source_ids = [s.id for s in sources]
    all_versions = list(
        db.scalars(
            select(KnowledgeSourceVersion)
            .where(
                KnowledgeSourceVersion.org_id == org_id,
                KnowledgeSourceVersion.source_id.in_(source_ids),
            )
            .order_by(KnowledgeSourceVersion.source_id, KnowledgeSourceVersion.version.desc())
        ).all()
    )

    versions_by_source: dict[str, list[KnowledgeSourceVersion]] = {}
    for ver in all_versions:
        versions_by_source.setdefault(ver.source_id, []).append(ver)

    results: list[tuple[KnowledgeSource, KnowledgeSourceVersion]] = []
    for src in sources:
        vlist = versions_by_source.get(src.id) or []
        effective = resolve_effective_approved_version(
            vlist,
            as_of=as_of,
            include_expired=include_expired,
        )
        if effective is not None:
            results.append((src, effective))
    return results


def count_active_approved_facts(
    db: Session,
    *,
    org_id: str,
    project_id: str,
    as_of: datetime | None = None,
) -> int:
    return len(
        query_active_approved_versions(
            db,
            org_id=org_id,
            project_id=project_id,
            as_of=as_of,
            include_expired=False,
        )
    )
