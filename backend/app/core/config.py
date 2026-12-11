"""Application settings loaded from environment / .env file."""
from functools import lru_cache
import logging
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DEV_JWT_SECRET = "dev-only-change-me-in-production-32bytes-minimum"
_DEV_ENVIRONMENTS = frozenset({"development", "dev", "test", "testing", "share_preview"})
logger = logging.getLogger(__name__)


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

    jwt_secret_key: str = DEFAULT_DEV_JWT_SECRET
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


def validate_jwt_secret(settings: Settings) -> None:
    """Reject default or weak JWT secrets outside local development/test environments."""
    env = (settings.app_env or "").strip().lower()
    secret = (settings.jwt_secret_key or "").strip()
    is_weak = secret == DEFAULT_DEV_JWT_SECRET or len(secret.encode("utf-8")) < 32
    if not is_weak:
        return
    if env not in _DEV_ENVIRONMENTS:
        raise RuntimeError(
            "安全拒绝启动：生产环境严禁使用默认或短于 32 字节的 JWT_SECRET_KEY，请通过环境变量注入强随机密钥。"
        )
    logger.warning("Running with default/weak JWT_SECRET_KEY in %s mode; never use this in production.", env or "dev")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
