"""Initialize or verify the PostgreSQL database and optional fictional demo org.

Usage:
    python scripts/init_db.py --check
    python scripts/init_db.py --seed-demo
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.core.config import get_settings
from backend.app.core.database import configure_database, get_session_factory
from backend.app.core.models import GeoProject, Membership, Organization, User
from backend.app.core.security import hash_password


def run_migrations() -> None:
    alembic_cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
    command.upgrade(alembic_cfg, "head")


def seed_fictional_demo() -> None:
    """Insert one clearly labeled fictional demo medical group if missing (never overwrites real data)."""
    session = get_session_factory()()
    try:
        existing = session.scalar(select(User).where(User.email == "admin@demo-clinic.local"))
        if existing:
            print("演示医美集团账号已存在，跳过初始化（未覆盖任何已有数据）。")
            return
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
            password_hash=hash_password("Demo@2026"),
            is_active=True,
        )
        session.add_all([org, admin])
        session.flush()
        session.add(Membership(org_id=org.id, user_id=admin.id, role="org_admin", allowed_project_ids=[]))
        session.add_all(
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
        session.commit()
        print("已初始化虚构演示集团：星悦医疗美容集团（演示账号 admin@demo-clinic.local / Demo@2026）。")
    finally:
        session.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="智媒 GEO 数据库检查与迁移脚本")
    parser.add_argument("--check", action="store_true", help="仅检查数据库连接，不写入数据")
    parser.add_argument("--seed-demo", action="store_true", help="迁移后写入一份虚构演示医美集团数据（幂等）")
    args = parser.parse_args()

    settings = get_settings()
    engine = configure_database(settings.database_url)
    with engine.connect() as conn:
        dialect = conn.dialect.name
        conn.execute(text("SELECT 1"))
        print(f"数据库连接成功：{dialect}")

    if args.check:
        return 0

    run_migrations()
    print("Alembic 迁移已更新至最新 head。")
    if args.seed_demo:
        seed_fictional_demo()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
