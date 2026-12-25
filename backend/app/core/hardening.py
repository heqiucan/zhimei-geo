"""Production safety gate and HTTP security headers.

`validate_production_settings` makes the server REFUSE to start in production with development
leftovers (auto-login, SQLite fallback, localhost CORS, ...). A wrong setting stops the deploy
instead of silently shipping an open door.
"""
from __future__ import annotations

from backend.app.core.config import Settings

_LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "[::1]")


def is_production(settings: Settings) -> bool:
    return settings.app_env.strip().lower() == "production"


def production_problems(settings: Settings) -> list[str]:
    """Human-readable list of settings that are unsafe for a production deployment."""
    problems: list[str] = []
    if settings.dev_auto_login:
        problems.append("DEV_AUTO_LOGIN 必须为 false（否则任何人无需密码即可进入演示账号）。")
    if settings.allow_local_sqlite_fallback:
        problems.append("ALLOW_LOCAL_SQLITE_FALLBACK 必须为 false（数据库故障时不得悄悄切到本地文件库）。")
    if settings.database_url.startswith("sqlite"):
        problems.append("DATABASE_URL 必须指向 PostgreSQL，不能使用 SQLite。")
    origins = settings.cors_origin_list
    if not origins:
        problems.append("CORS_ORIGINS 为空：请填写正式站点域名（https://...）。")
    for origin in origins:
        if origin == "*":
            problems.append("CORS_ORIGINS 不能包含 *。")
        elif any(host in origin for host in _LOCAL_HOSTS):
            problems.append(f"CORS_ORIGINS 含本机地址 {origin}：生产环境只应填写正式域名。")
        elif origin.startswith("http://"):
            problems.append(f"CORS_ORIGINS 含非 HTTPS 地址 {origin}。")
    return problems


def validate_production_settings(settings: Settings) -> None:
    if not is_production(settings):
        return
    problems = production_problems(settings)
    if problems:
        raise RuntimeError("生产环境配置不安全，拒绝启动：\n- " + "\n- ".join(problems))


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
HSTS = "max-age=31536000; includeSubDomains"
