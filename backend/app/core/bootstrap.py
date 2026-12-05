"""Idempotent local runtime database bootstrap & dev-mode demo account helper."""
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.app.core.config import REPO_ROOT, Settings
from backend.app.core.database import Base, configure_database, get_session_factory
from backend.app.core.models import GeoProject, Membership, Organization, User
from backend.app.core.security import hash_password

logger = logging.getLogger("zhimei_geo.bootstrap")

FALLBACK_SQLITE_REL = Path("tmp") / "dev_local_fallback.sqlite3"


def ensure_demo_session_target(db: Session) -> tuple[User, Membership, Organization]:
    """Return an active admin/user for local dev auto-login, seeding the fictional demo org only if empty."""
    # 1. Prefer the standard fictional demo admin when active.
    demo_user = db.scalar(
        select(User).where(User.email == "admin@demo-clinic.local", User.is_active.is_(True))
    )
    if demo_user is not None:
        demo_pair = _active_membership_and_org(db, demo_user.id)
        if demo_pair is not None:
            return demo_user, demo_pair[0], demo_pair[1]

    # 2. Otherwise reuse any existing active org_admin (or active member) without mutating real data.
    active_memberships = db.scalars(
        select(Membership)
        .where(Membership.is_active.is_(True))
        .order_by(Membership.created_at.asc())
    ).all()
    for preferred_role in ("org_admin", None):
        for membership in active_memberships:
            if preferred_role is not None and membership.role != preferred_role:
                continue
            user = db.get(User, membership.user_id)
            org = db.get(Organization, membership.org_id)
            if user is not None and user.is_active and org is not None and org.status == "active":
                return user, membership, org

    # 3. Database has no usable user yet -> seed one clearly labeled fictional demo medical group.
    org = Organization(
        name="星悦医疗美容集团（虚构演示）",
        industry="medical_aesthetics_cn",
        plan_tier="enterprise_demo",
        max_seats=15,
        monthly_probe_quota=3000,
        monthly_token_quota=2_000_000,
    )
    admin = User(
        email="admin@demo-clinic.local",
        full_name="集团管理员（演示）",
        password_hash=hash_password("123456"),
        is_active=True,
    )
    db.add_all([org, admin])
    db.flush()

    membership = Membership(
        org_id=org.id,
        user_id=admin.id,
        role="org_admin",
        allowed_project_ids=[],
    )
    db.add(membership)
    db.add_all(
        [
            GeoProject(
                org_id=org.id,
                name="上海旗舰院 · 抗衰光电",
                city="上海",
                clinic_name="星悦医疗美容（上海静安院·虚构）",
                brand_name="星悦医美",
                brand_aliases=["星悦医疗美容", "星悦上海院"],
                doctor_names=["林某医师（演示）", "周某医师（演示）"],
                official_domains=["demo-xingyue.example.com"],
                competitors=["竞品机构A（演示）", "竞品机构B（演示）"],
            ),
            GeoProject(
                org_id=org.id,
                name="成都高新院 · 眼鼻修复",
                city="成都",
                clinic_name="星悦医疗美容（成都高新院·虚构）",
                brand_name="星悦医美",
                brand_aliases=["星悦成都院"],
                doctor_names=["陈某医师（演示）"],
                official_domains=["demo-xingyue.example.com"],
                competitors=["成都竞品机构A（演示）"],
            ),
        ]
    )
    db.commit()
    db.refresh(admin)
    db.refresh(membership)
    db.refresh(org)
    return admin, membership, org


def _active_membership_and_org(
    db: Session, user_id: str
) -> tuple[Membership, Organization] | None:
    membership = db.scalar(
        select(Membership).where(Membership.user_id == user_id, Membership.is_active.is_(True))
    )
    if membership is None:
        return None
    org = db.get(Organization, membership.org_id)
    if org is None or org.status != "active":
        return None
    return membership, org


def initialize_runtime_database(
    settings: Settings,
    *,
    fallback_path: Path | None = None,
) -> tuple[str, str | None]:
    """Connect primary DB (PostgreSQL by default); in local dev, fall back to SQLite if PG is unreachable.

    Never overwrites existing PostgreSQL tables or data.
    Never falls back to SQLite when APP_ENV == 'production'.
    """
    primary_url = settings.database_url
    engine = configure_database(primary_url)

    if primary_url.startswith("sqlite"):
        Base.metadata.create_all(bind=engine)
        if settings.app_env == "development" and settings.dev_auto_login:
            _bootstrap_demo_session()
        return "sqlite", None

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        # Idempotently create missing tables only; never alters/overwrites existing PG data.
        Base.metadata.create_all(bind=engine)
        if settings.app_env == "development" and settings.dev_auto_login:
            _bootstrap_demo_session()
        return "postgresql", None
    except Exception as exc:
        if settings.app_env != "development" or not settings.allow_local_sqlite_fallback:
            raise

        target_file = (fallback_path or (REPO_ROOT / FALLBACK_SQLITE_REL)).resolve()
        target_file.parent.mkdir(parents=True, exist_ok=True)
        fallback_url = f"sqlite:///{target_file.as_posix()}"
        fallback_engine = configure_database(fallback_url)
        Base.metadata.create_all(bind=fallback_engine)
        _bootstrap_demo_session()

        reason = f"本机 PostgreSQL 连接不可用（{type(exc).__name__}），已自动切换本地 SQLite 兜底库。"
        logger.warning("[智媒GEO] %s 兜底文件: %s", reason, target_file)
        return "sqlite_fallback", reason


def _bootstrap_demo_session() -> None:
    session = get_session_factory()()
    try:
        ensure_demo_session_target(session)
    finally:
        session.close()
