"""Tiered model gateway contract (Fast / Strong routing + fallback, B-line owned).

Sprint 2 will plug live HTTP calls to DeepSeek / Doubao / Kimi with strict
JSON schema validation and sys_model_calls accounting. Failures raise explicitly
without silently falling back to fake templates.
"""
from __future__ import annotations

from dataclasses import dataclass

from backend.app.core.config import get_settings


@dataclass(frozen=True)
class ModelRoute:
    tier: str
    primary: str
    fallback: str


def describe_routes() -> list[dict]:
    settings = get_settings()
    routes = [
        ModelRoute(tier="fast", primary=settings.model_fast_primary, fallback=settings.model_fast_fallback),
        ModelRoute(tier="strong", primary=settings.model_strong_primary, fallback=settings.model_strong_fallback),
    ]
    return [
        {
            "tier": r.tier,
            "primary": r.primary,
            "fallback": r.fallback or None,
            "live_keys_configured": {
                "deepseek": bool(settings.deepseek_api_key),
                "zhipu": bool(settings.zhipu_api_key),
                "doubao": bool(settings.doubao_api_key),
                "kimi": bool(settings.kimi_api_key),
            },
        }
        for r in routes
    ]
