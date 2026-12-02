"""Isolated test fixtures; never touches the developer's local PostgreSQL data."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend.app.core.database import Base, get_engine, get_session_factory
from backend.app.core.models import Membership, Organization, User
from backend.app.core.security import hash_password
from backend.app.main import create_app


@pytest.fixture()
def client(tmp_path: Path):
    test_db_url = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'test_isolated.sqlite3'}"
    app = create_app(database_url=test_db_url)
    engine = get_engine()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture()
def seeded_orgs(client):
    """Create two isolated medical-aesthetics groups (Org A and Org B)."""
    session = get_session_factory()()
    try:
        org_a = Organization(name="集团A（测试）", max_seats=2, monthly_probe_quota=1000)
        org_b = Organization(name="集团B（测试）", max_seats=5, monthly_probe_quota=1000)
        admin_a = User(email="admin_a@test.local", full_name="A管理员", password_hash=hash_password("PassA@123"))
        admin_b = User(email="admin_b@test.local", full_name="B管理员", password_hash=hash_password("PassB@123"))
        session.add_all([org_a, org_b, admin_a, admin_b])
        session.flush()
        session.add_all(
            [
                Membership(org_id=org_a.id, user_id=admin_a.id, role="org_admin"),
                Membership(org_id=org_b.id, user_id=admin_b.id, role="org_admin"),
            ]
        )
        session.commit()
        return {"org_a": org_a.id, "org_b": org_b.id}
    finally:
        session.close()
