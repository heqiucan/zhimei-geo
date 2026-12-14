"""Tiered model gateway with Fast/Strong routing, fallback, and token accounting (B-line).

Strict discipline:
- All outbound LLM calls go through this gateway and log to sys_model_calls.
- Checks organization monthly_token_quota before calling.
- Never silently fabricates fake content on error; raises ModelGatewayError explicitly.
"""
from __future__ import annotations

from dataclasses import dataclass
import time

import httpx
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.models import ModelCallLog, Organization


class ModelGatewayError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ModelRoute:
    tier: str
    primary: str
    fallback: str


@dataclass(frozen=True)
class ModelResult:
    provider: str
    model: str
    content: str
    prompt_tokens: int | None
    completion_tokens: int | None
    latency_ms: int


def _spec_parts(spec: str) -> tuple[str, str]:
    spec = (spec or "").strip()
    if not spec:
        return "", ""
    if ":" in spec:
        provider, model = spec.split(":", 1)
        return provider.strip().lower(), model.strip()
    return "deepseek", spec


def describe_routes() -> list[dict]:
    settings = get_settings()
    keys = {
        "deepseek": bool(settings.deepseek_api_key),
        "zhipu": bool(settings.zhipu_api_key),
        "doubao": bool(settings.doubao_api_key),
        "kimi": bool(settings.kimi_api_key),
        "ernie": bool(settings.ernie_api_key),
    }
    routes = [
        ModelRoute(tier="fast", primary=settings.model_fast_primary, fallback=settings.model_fast_fallback),
        ModelRoute(tier="strong", primary=settings.model_strong_primary, fallback=settings.model_strong_fallback),
    ]
    out = []
    for r in routes:
        p_provider, p_model = _spec_parts(r.primary)
        f_provider, f_model = _spec_parts(r.fallback)
        out.append(
            {
                "tier": r.tier,
                "primary": r.primary,
                "fallback": r.fallback or None,
                "live_keys_configured": dict(keys),
                "primary_provider": p_provider,
                "primary_model": p_model,
                "primary_key_ready": bool(keys.get(p_provider)),
                "fallback_provider": f_provider or None,
                "fallback_model": f_model or None,
                "fallback_key_ready": bool(keys.get(f_provider)) if f_provider else False,
            }
        )
    return out


def _resolve_provider(spec: str) -> tuple[str, str, str, str]:
    settings = get_settings()
    if ":" in spec:
        provider, model = spec.split(":", 1)
    else:
        provider, model = "deepseek", spec
    provider = provider.strip().lower()
    model = model.strip()
    if provider == "deepseek":
        # "deepseek-chat" is retired; an old .env value maps to the current model.
        if model in ("", "deepseek-chat"):
            model = settings.deepseek_model
        return "deepseek", model, settings.deepseek_api_key, settings.deepseek_base_url
    if provider == "zhipu":
        return "zhipu", model or "glm-4-flash-250414", settings.zhipu_api_key, settings.zhipu_base_url
    if provider == "doubao":
        return "doubao", model or "doubao-1-5-pro-32k-250115", settings.doubao_api_key, settings.doubao_base_url
    if provider == "kimi":
        return "kimi", model or "moonshot-v1-8k", settings.kimi_api_key, settings.kimi_base_url
    if provider == "ernie":
        return "ernie", model or settings.ernie_model, settings.ernie_api_key, settings.ernie_base_url
    raise ModelGatewayError(f"不支持的模型提供方：{provider}", status_code=400)


def _invoke_once(
    *,
    provider: str,
    model: str,
    api_key: str,
    base_url: str,
    system_prompt: str,
    user_prompt: str,
) -> ModelResult:
    if not api_key:
        raise ModelGatewayError(f"未配置 {provider} API Key，请在 .env 中配置后重试。", status_code=400)

    started = time.monotonic()
    try:
        resp = httpx.post(
            f"{base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.3,
                **({"thinking": {"type": "disabled"}} if provider == "deepseek" else {}),
            },
            timeout=60.0,
        )
    except httpx.TimeoutException as exc:
        raise ModelGatewayError(f"{provider}/{model} 调用超时，未生成内容。", status_code=504) from exc
    except Exception as exc:
        raise ModelGatewayError(f"{provider}/{model} 网络异常：{type(exc).__name__}", status_code=502) from exc

    latency_ms = int((time.monotonic() - started) * 1000)
    if resp.status_code >= 400:
        raise ModelGatewayError(
            f"{provider}/{model} 返回错误（HTTP {resp.status_code}）。",
            status_code=502,
        )

    payload = resp.json()
    choices = payload.get("choices") or []
    content = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
    if not content:
        raise ModelGatewayError(f"{provider}/{model} 返回空内容。", status_code=502)

    usage = payload.get("usage") or {}
    p_tok = usage.get("prompt_tokens") if isinstance(usage.get("prompt_tokens"), int) else None
    c_tok = usage.get("completion_tokens") if isinstance(usage.get("completion_tokens"), int) else None
    return ModelResult(
        provider=provider,
        model=str(payload.get("model") or model),
        content=content,
        prompt_tokens=p_tok,
        completion_tokens=c_tok,
        latency_ms=latency_ms,
    )


def call_tiered_model(
    db: Session,
    *,
    org_id: str,
    project_id: str | None,
    tier: str,
    operation: str,
    system_prompt: str,
    user_prompt: str,
) -> ModelResult:
    org = db.get(Organization, org_id)
    if org is not None and org.monthly_token_used >= org.monthly_token_quota:
        raise ModelGatewayError("已达到当前企业月度 Token 配额上限，已触发成本熔断。", status_code=400)

    settings = get_settings()
    candidates = (
        [settings.model_fast_primary, settings.model_fast_fallback]
        if tier == "fast"
        else [settings.model_strong_primary, settings.model_strong_fallback]
    )
    candidates = [c.strip() for c in candidates if c and c.strip()]
    if not candidates:
        candidates = [f"deepseek:{settings.deepseek_model}"]

    last_err: ModelGatewayError | None = None
    for spec in candidates:
        provider, model, api_key, base_url = _resolve_provider(spec)
        try:
            result = _invoke_once(
                provider=provider,
                model=model,
                api_key=api_key,
                base_url=base_url,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
            db.add(
                ModelCallLog(
                    org_id=org_id,
                    project_id=project_id,
                    tier=tier,
                    provider=result.provider,
                    model=result.model,
                    operation=operation,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    latency_ms=result.latency_ms,
                    outcome="ok",
                )
            )
            if org is not None:
                added = (result.prompt_tokens or 0) + (result.completion_tokens or 0)
                org.monthly_token_used += added
            db.flush()
            return result
        except ModelGatewayError as exc:
            last_err = exc
            db.add(
                ModelCallLog(
                    org_id=org_id,
                    project_id=project_id,
                    tier=tier,
                    provider=provider,
                    model=model,
                    operation=operation,
                    outcome="timeout" if exc.status_code == 504 else "failed",
                    error_message=str(exc),
                )
            )
            db.flush()

    assert last_err is not None
    raise last_err
