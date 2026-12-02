"""Official domestic AI platform probe adapters (A-line owned).

Never fabricates answers: if an API key is missing or an upstream request fails,
returns ProbeResult(status='failed', error_code=...) so failed samples are
strictly excluded from denominators.
"""
from __future__ import annotations

import httpx

from backend.app.core.config import get_settings
from backend.app.infra.probes.base import ProbeResult

PLATFORM_LABELS = {
    "deepseek": "DeepSeek",
    "zhipu": "智谱清言",
    "doubao": "豆包",
    "kimi": "Kimi",
}

GEO_PROBE_SYSTEM_PROMPT = (
    "你是一名客观、中立的中文消费与医疗信息助手。"
    "请直接回答用户的中文提问；如有可靠公开来源，请在回答末尾列出参考网址（完整 https:// 链接）。"
    "不要编造不存在的资质或链接。"
)


def _openai_compatible_probe(
    *,
    platform_id: str,
    api_key: str,
    base_url: str,
    model: str,
    question_text: str,
    city: str,
    extra_body: dict | None = None,
    web_search_enabled: bool = False,
) -> ProbeResult:
    label = PLATFORM_LABELS.get(platform_id, platform_id)
    if not api_key:
        return ProbeResult(
            platform=label,
            capture_mode="api_auto",
            status="failed",
            model_version=model,
            web_search_enabled=web_search_enabled,
            error_code="KEY_NOT_CONFIGURED",
            answer_text=f"未配置 {label} API Key，请在 .env 中配置后重试。",
        )

    user_prompt = f"（所在城市参考：{city}）{question_text}" if city and city not in question_text else question_text
    body: dict = {
        "model": model,
        "messages": [
            {"role": "system", "content": GEO_PROBE_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
    }
    if extra_body:
        body.update(extra_body)

    try:
        resp = httpx.post(
            f"{base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=body,
            timeout=45.0,
        )
        if resp.status_code >= 400:
            return ProbeResult(
                platform=label,
                capture_mode="api_auto",
                status="failed",
                model_version=model,
                web_search_enabled=web_search_enabled,
                error_code=f"HTTP_{resp.status_code}",
                answer_text=f"{label} 接口返回错误（HTTP {resp.status_code}）。",
                raw_payload={"status_code": resp.status_code, "body": resp.text[:500]},
            )
        payload = resp.json()
        choices = payload.get("choices") or []
        content = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
        if not content:
            return ProbeResult(
                platform=label,
                capture_mode="api_auto",
                status="failed",
                model_version=str(payload.get("model") or model),
                web_search_enabled=web_search_enabled,
                error_code="EMPTY_RESPONSE",
                answer_text=f"{label} 返回空内容。",
                raw_payload=payload,
            )

        citations: list[dict] = []
        for ref in payload.get("web_search") or []:
            if isinstance(ref, dict) and ref.get("link"):
                citations.append({"url": str(ref["link"]), "title": str(ref.get("title") or "")})

        return ProbeResult(
            platform=label,
            capture_mode="api_auto",
            status="ok",
            model_version=str(payload.get("model") or model),
            web_search_enabled=web_search_enabled,
            answer_text=content,
            citations=citations,
            raw_payload={"id": payload.get("id"), "model": payload.get("model"), "usage": payload.get("usage")},
        )
    except httpx.TimeoutException:
        return ProbeResult(
            platform=label,
            capture_mode="api_auto",
            status="failed",
            model_version=model,
            web_search_enabled=web_search_enabled,
            error_code="UPSTREAM_TIMEOUT",
            answer_text=f"{label} 请求超时，已剔除分母，支持单条重试。",
        )
    except Exception as exc:
        return ProbeResult(
            platform=label,
            capture_mode="api_auto",
            status="failed",
            model_version=model,
            web_search_enabled=web_search_enabled,
            error_code="NETWORK_ERROR",
            answer_text=f"{label} 请求异常：{type(exc).__name__}",
        )


def run_platform_probe(*, platform_id: str, question_text: str, city: str = "") -> ProbeResult:
    settings = get_settings()
    pid = platform_id.lower().strip()
    if pid in ("deepseek", "deepseek-chat"):
        return _openai_compatible_probe(
            platform_id="deepseek",
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
            model="deepseek-chat",
            question_text=question_text,
            city=city,
            web_search_enabled=False,
        )
    if pid in ("zhipu", "智谱清言"):
        return _openai_compatible_probe(
            platform_id="zhipu",
            api_key=settings.zhipu_api_key,
            base_url=settings.zhipu_base_url,
            model="glm-4-flash-250414",
            question_text=question_text,
            city=city,
            extra_body={"tools": [{"type": "web_search", "web_search": {"enable": True, "search_result": True}}]},
            web_search_enabled=True,
        )
    if pid in ("doubao", "豆包"):
        return _openai_compatible_probe(
            platform_id="doubao",
            api_key=settings.doubao_api_key,
            base_url=settings.doubao_base_url,
            model="doubao-1-5-pro-32k-250115",
            question_text=question_text,
            city=city,
            web_search_enabled=False,
        )
    if pid in ("kimi", "moonshot"):
        return _openai_compatible_probe(
            platform_id="kimi",
            api_key=settings.kimi_api_key,
            base_url=settings.kimi_base_url,
            model="moonshot-v1-8k",
            question_text=question_text,
            city=city,
            web_search_enabled=False,
        )
    return ProbeResult(
        platform=platform_id,
        capture_mode="api_auto",
        status="failed",
        error_code="UNSUPPORTED_PLATFORM",
        answer_text=f"不支持的监测平台标识：{platform_id}",
    )


def available_probe_platforms() -> list[dict]:
    settings = get_settings()
    return [
        {"id": "zhipu", "label": "智谱清言", "configured": bool(settings.zhipu_api_key), "web_search": True},
        {"id": "deepseek", "label": "DeepSeek", "configured": bool(settings.deepseek_api_key), "web_search": False},
        {"id": "doubao", "label": "豆包", "configured": bool(settings.doubao_api_key), "web_search": False},
        {"id": "kimi", "label": "Kimi", "configured": bool(settings.kimi_api_key), "web_search": False},
    ]
