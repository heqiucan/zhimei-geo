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
    doubao_model: str = "doubao-1-5-pro-32k-250115"
    doubao_web_search_enabled: bool = False
    kimi_api_key: str = ""
    kimi_base_url: str = "https://api.moonshot.cn/v1"
    kimi_model: str = "moonshot-v1-8k"
    kimi_web_search_enabled: bool = True

    alert_webhook_url: str = ""

    # Lightweight in-process monitor scheduler & async batch probe limits
    monitor_scheduler_enabled: bool = True
    monitor_scheduler_poll_seconds: int = 60
    monitor_probe_concurrency: int = 4
    monitor_max_concurrent_batches: int = 2
    monitor_fact_llm_review_enabled: bool = True

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
