
"""Application settings loaded from environment / .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DEV_JWT_SECRET = "dev-only-change-me-in-production-32bytes-minimum"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8020

    # Frontend CORS
    cors_origins: str = (
        "http://127.0.0.1:5173,http://localhost:5173"
    )

    # Database
    database_url: str = (
        "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/zhimei_geo"
    )

    # Authentication
    jwt_secret_key: str = DEFAULT_DEV_JWT_SECRET
    jwt_expire_minutes: int = 720
    auth_provider: str = "local_jwt"

    # Local development
    dev_auto_login: bool = True
    allow_local_sqlite_fallback: bool = True

    # GEO monitoring scheduler
    monitor_scheduler_enabled: bool = True
    monitor_scheduler_poll_seconds: int = 30
    monitor_probe_concurrency: int = 3
    monitor_max_concurrent_batches: int = 2
    monitor_fact_llm_review_enabled: bool = True

    # Workflow ContentAgent: one bounded auto-revision when the first draft fails guardrails/grounding
    workflow_auto_repair_enabled: bool = True

    # AI model configuration
    model_fast_primary: str = "deepseek:deepseek-flash"
    model_fast_fallback: str = ""
    model_strong_primary: str = "deepseek:deepseek-flash"
    model_strong_fallback: str = ""

    # AI provider API keys
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"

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
    qwen_api_key: str = ""
    qwen_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    qwen_model: str = "qwen-plus"
    qwen_web_search_enabled: bool = True
    yuanbao_api_key: str = ""
    yuanbao_base_url: str = "https://api.hunyuan.cloud.tencent.com/v1"
    yuanbao_model: str = "hunyuan-turbos-latest"
    yuanbao_web_search_enabled: bool = True

    ernie_api_key: str = ""
    ernie_base_url: str = "https://qianfan.baidubce.com/v2"
    ernie_model: str = "ernie-4.5-8k-preview"

    # Notifications
    alert_webhook_url: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def validate_jwt_secret(settings: Settings) -> None:
    """Validate JWT secret configuration outside development."""

    if settings.app_env.lower() != "development":
        if len(settings.jwt_secret_key) < 32:
            raise RuntimeError(
                "JWT_SECRET_KEY must be at least 32 characters "
                "in non-development environments."
            )

        if settings.jwt_secret_key == DEFAULT_DEV_JWT_SECRET:
            raise RuntimeError(
                "You must configure a secure JWT_SECRET_KEY "
                "before running in production."
            )
