"""Application settings loaded from environment / .env file."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8020
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    # Default targets local PostgreSQL; override in .env with real credentials.
    database_url: str = "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/zhimei_geo"

    jwt_secret_key: str = "dev-only-change-me-in-production-32bytes-minimum"
    jwt_expire_minutes: int = 720
    auth_provider: str = "local_jwt"

    # Local development ergonomics (strictly ignored when APP_ENV != 'development'):
    dev_auto_login: bool = True
    allow_local_sqlite_fallback: bool = True

    model_fast_primary: str = "deepseek:deepseek-chat"
    model_fast_fallback: str = ""
    model_strong_primary: str = "deepseek:deepseek-chat"
    model_strong_fallback: str = ""

    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    zhipu_api_key: str = ""
    zhipu_base_url: str = "https://open.bigmodel.cn/api/paas/v4"
    doubao_api_key: str = ""
    doubao_base_url: str = "https://ark.cn-beijing.volces.com/api/v3"
    kimi_api_key: str = ""
    kimi_base_url: str = "https://api.moonshot.cn/v1"

    alert_webhook_url: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
