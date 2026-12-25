"""Production gate + security headers."""
from __future__ import annotations

import pytest

from backend.app.core.config import Settings
from backend.app.core.hardening import production_problems, validate_production_settings

GOOD = dict(
    app_env="production",
    dev_auto_login=False,
    allow_local_sqlite_fallback=False,
    database_url="postgresql+psycopg://u:p@db:5432/geo",
    cors_origins="https://geo.example.com",
    jwt_secret_key="x" * 40,
)


def _s(**over):
    return Settings(_env_file=None, **{**GOOD, **over})


def test_clean_production_settings_pass():
    assert production_problems(_s()) == []
    validate_production_settings(_s())


@pytest.mark.parametrize(
    "over, needle",
    [
        ({"dev_auto_login": True}, "DEV_AUTO_LOGIN"),
        ({"allow_local_sqlite_fallback": True}, "SQLITE_FALLBACK"),
        ({"database_url": "sqlite:///x.db"}, "PostgreSQL"),
        ({"cors_origins": "http://127.0.0.1:5173"}, "本机地址"),
        ({"cors_origins": "*"}, "*"),
        ({"cors_origins": "http://geo.example.com"}, "HTTPS"),
        ({"cors_origins": ""}, "为空"),
    ],
)
def test_unsafe_production_setting_is_rejected(over, needle):
    with pytest.raises(RuntimeError) as exc:
        validate_production_settings(_s(**over))
    assert needle in str(exc.value)


def test_development_is_not_restricted():
    validate_production_settings(_s(app_env="development", dev_auto_login=True))


def test_security_headers_present_and_docs_open_in_development(client):
    res = client.get("/api/health")
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert client.get("/docs").status_code == 200
