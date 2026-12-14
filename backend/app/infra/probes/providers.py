"""Official domestic AI platform probe adapters (A-line owned).

Never fabricates answers: if an API key is missing or an upstream request fails,
returns ProbeResult(status='failed', error_code=...) so failed samples are
strictly excluded from denominators.
"""
from __future__ import annotations

import logging
import random
import time

import httpx

from backend.app.core.config import get_settings
from backend.app.infra.probes.base import ProbeResult

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})
NON_RETRYABLE_429_MARKERS = (
    "exceeded_current_quota",
    "insufficient_quota",
    "quota_exceeded",
    "account_overdue",
    "balance",
    "arrearage",
    "余额不足",
    "欠费",
)
PROBE_MAX_RETRIES = 2
PROBE_RETRY_BASE_DELAY_SECONDS = 1.0
PROBE_RETRY_MAX_DELAY_SECONDS = 8.0

PLATFORM_LABELS = {
    "deepseek": "DeepSeek",
    "zhipu": "智谱清言",
    "doubao": "豆包",
    "kimi": "Kimi",
    "qwen": "千问",
    "yuanbao": "元宝",
    "ernie": "文心一言",
}

GEO_PROBE_SYSTEM_PROMPT = (
    "你是一名客观、中立的中文消费与医疗信息助手。"
    "请基于真实公开信息直接、客观回答用户的中文提问，不要编造不存在的机构资质、医生履历或网址。"
)


def _extract_provider_citations(payload: dict) -> list[dict]:
    """Extract normalized citation dicts from Zhipu, Volcengine Ark (Doubao), and Moonshot (Kimi)."""
    seen: set[str] = set()
    citations: list[dict] = []

    def _add(url: str, title: str = "") -> None:
        cleaned = (url or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            citations.append({"url": cleaned, "title": (title or "").strip()})

    # 1. Zhipu top-level web_search array
    for ref in payload.get("web_search") or []:
        if isinstance(ref, dict) and ref.get("link"):
            _add(str(ref["link"]), str(ref.get("title") or ""))

    # 2. Volcengine Ark / Moonshot / Qwen / Hunyuan references or search_results arrays
    search_info = payload.get("search_info")
    if isinstance(search_info, dict):
        for ref in search_info.get("search_results") or []:
            if isinstance(ref, dict):
                url = ref.get("url") or ref.get("link") or ref.get("site_url") or ""
                if url:
                    _add(str(url), str(ref.get("title") or ref.get("name") or ""))

    for key in ("references", "search_results", "citations"):
        for ref in payload.get(key) or []:
            if isinstance(ref, str):
                _add(ref)
            elif isinstance(ref, dict):
                url = ref.get("url") or ref.get("link") or ref.get("site_url") or ""
                if url:
                    _add(str(url), str(ref.get("title") or ref.get("name") or ""))

    # 3. Choice message annotations (OpenAI / Ark / Kimi url_citation shape)
    choices = payload.get("choices") or []
    if choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        for ann in msg.get("annotations") or []:
            if not isinstance(ann, dict):
                continue
            url_cit = ann.get("url_citation") if isinstance(ann.get("url_citation"), dict) else ann
            if isinstance(url_cit, dict) and url_cit.get("url"):
                _add(str(url_cit["url"]), str(url_cit.get("title") or ""))

    return citations


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    try:
        seconds = float(header_value.strip())
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return 0.0
    return min(PROBE_RETRY_MAX_DELAY_SECONDS, seconds)


def _is_retryable_http_response(status_code: int, body_text: str) -> bool:
    if status_code not in RETRYABLE_STATUS_CODES:
        return False
    if status_code == 429:
        lowered = (body_text or "").lower()
        if any(marker in lowered for marker in NON_RETRYABLE_429_MARKERS):
            return False
    return True


def _compute_backoff_seconds(attempt: int, retry_after: float | None = None) -> float:
    if retry_after is not None:
        return min(PROBE_RETRY_MAX_DELAY_SECONDS, max(0.0, retry_after))
    base = PROBE_RETRY_BASE_DELAY_SECONDS * (2**attempt)
    jitter = random.uniform(0.0, 0.35)
    return min(PROBE_RETRY_MAX_DELAY_SECONDS, base + jitter)


def _post_with_retry(
    endpoint: str,
    *,
    headers: dict[str, str],
    body: dict,
    platform_label: str,
    timeout: float = 45.0,
    max_retries: int | None = None,
) -> tuple[httpx.Response, int]:
    retries_allowed = PROBE_MAX_RETRIES if max_retries is None else max(0, max_retries)
    for attempt in range(retries_allowed + 1):
        try:
            resp = httpx.post(endpoint, headers=headers, json=body, timeout=timeout)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            if attempt < retries_allowed:
                delay = _compute_backoff_seconds(attempt)
                logger.warning(
                    "Probe %s transient error (%s), retrying %d/%d after %.2fs",
                    platform_label,
                    type(exc).__name__,
                    attempt + 1,
                    retries_allowed,
                    delay,
                )
                time.sleep(delay)
                continue
            raise

        if _is_retryable_http_response(resp.status_code, resp.text) and attempt < retries_allowed:
            retry_after = _parse_retry_after(resp.headers.get("Retry-After"))
            delay = _compute_backoff_seconds(attempt, retry_after=retry_after)
            logger.warning(
                "Probe %s got HTTP %d, retrying %d/%d after %.2fs",
                platform_label,
                resp.status_code,
                attempt + 1,
                retries_allowed,
                delay,
            )
            time.sleep(delay)
            continue

        return resp, attempt

    raise RuntimeError("unreachable")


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
    support_builtin_tool_loop: bool = False,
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

    # Keep original user question unmodified (P0-10: no city prompt injection); store city as metadata only.
    user_prompt = question_text
    messages: list[dict] = [
        {"role": "system", "content": GEO_PROBE_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    collected_citations: list[dict] = []
    seen_citation_urls: set[str] = set()
    max_rounds = 3 if support_builtin_tool_loop else 1
    last_payload: dict = {}
    total_retries = 0

    try:
        for _round in range(max_rounds):
            body: dict = {
                "model": model,
                "messages": messages,
                "temperature": 0.2,
            }
            if extra_body:
                body.update(extra_body)

            resp, retries_used = _post_with_retry(
                endpoint,
                headers=headers,
                body=body,
                platform_label=label,
                timeout=45.0,
            )
            total_retries += retries_used
            if resp.status_code >= 400:
                return ProbeResult(
                    platform=label,
                    capture_mode="api_auto",
                    status="failed",
                    model_version=model,
                    web_search_enabled=web_search_enabled,
                    error_code=f"HTTP_{resp.status_code}",
                    answer_text=f"{label} 接口返回错误（HTTP {resp.status_code}）。",
                    raw_payload={
                        "status_code": resp.status_code,
                        "body": resp.text[:500],
                        **({"retries": total_retries} if total_retries > 0 else {}),
                    },
                )

            payload = resp.json()
            last_payload = payload
            for cit in _extract_provider_citations(payload):
                if cit["url"] not in seen_citation_urls:
                    seen_citation_urls.add(cit["url"])
                    collected_citations.append(cit)

            choices = payload.get("choices") or []
            choice0 = choices[0] if choices and isinstance(choices[0], dict) else {}
            message = choice0.get("message") or {}
            finish_reason = str(choice0.get("finish_reason") or "")
            tool_calls = message.get("tool_calls") or []

            # Moonshot Kimi $web_search builtin_function two-round tool loop
            if support_builtin_tool_loop and finish_reason == "tool_calls" and tool_calls:
                messages.append(message)
                for tc in tool_calls:
                    if not isinstance(tc, dict):
                        continue
                    fn = tc.get("function") or {}
                    tc_name = str(fn.get("name") or "$web_search")
                    tc_args = fn.get("arguments")
                    if not isinstance(tc_args, str):
                        tc_args = "{}"
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(tc.get("id") or ""),
                            "name": tc_name,
                            "content": tc_args,
                        }
                    )
                continue

            content = (message.get("content") or "").strip()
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

            return ProbeResult(
                platform=label,
                capture_mode="api_auto",
                status="ok",
                model_version=str(payload.get("model") or model),
                web_search_enabled=web_search_enabled,
                answer_text=content,
                citations=collected_citations,
                raw_payload={
                    "id": payload.get("id"),
                    "model": payload.get("model"),
                    "usage": payload.get("usage"),
                    "provider_citation_urls": [c["url"] for c in collected_citations if isinstance(c, dict) and c.get("url")],
                    **({"question_city_meta": city} if city else {}),
                    **({"retries": total_retries} if total_retries > 0 else {}),
                },
            )

        return ProbeResult(
            platform=label,
            capture_mode="api_auto",
            status="failed",
            model_version=str(last_payload.get("model") or model),
            web_search_enabled=web_search_enabled,
            error_code="TOOL_LOOP_EXCEEDED",
            answer_text=f"{label} 联网工具调用轮次超限，未返回最终回答。",
            raw_payload={"id": last_payload.get("id")},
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
            model=(getattr(settings, "deepseek_model", "") or "").strip() or "deepseek-flash",
            question_text=question_text,
            city=city,
            # Thinking is on by default and would slow down and raise the cost of every probe.
            extra_body={"thinking": {"type": "disabled"}},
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
        doubao_model = (settings.doubao_model or "").strip() or "doubao-1-5-pro-32k-250115"
        doubao_ws = bool(settings.doubao_web_search_enabled)
        return _openai_compatible_probe(
            platform_id="doubao",
            api_key=settings.doubao_api_key,
            base_url=settings.doubao_base_url,
            model=doubao_model,
            question_text=question_text,
            city=city,
            extra_body={"web_search_options": {}} if doubao_ws else None,
            web_search_enabled=doubao_ws,
        )
    if pid in ("kimi", "moonshot"):
        kimi_model = (settings.kimi_model or "").strip() or "moonshot-v1-8k"
        kimi_ws = bool(settings.kimi_web_search_enabled)
        kimi_extra = (
            {"tools": [{"type": "builtin_function", "function": {"name": "$web_search"}}]}
            if kimi_ws
            else None
        )
        return _openai_compatible_probe(
            platform_id="kimi",
            api_key=settings.kimi_api_key,
            base_url=settings.kimi_base_url,
            model=kimi_model,
            question_text=question_text,
            city=city,
            extra_body=kimi_extra,
            web_search_enabled=kimi_ws,
            support_builtin_tool_loop=kimi_ws,
        )
    if pid in ("ernie", "文心一言"):
        return _openai_compatible_probe(
            platform_id="ernie",
            api_key=getattr(settings, "ernie_api_key", ""),
            base_url=getattr(settings, "ernie_base_url", "https://qianfan.baidubce.com/v2"),
            model=(settings.ernie_model or "").strip() or "ernie-4.5-8k-preview",
            question_text=question_text,
            city=city,
            web_search_enabled=False,
        )
    if pid in ("qwen", "千问", "通义千问", "dashscope"):
        qwen_model = (settings.qwen_model or "").strip() or "qwen-plus"
        qwen_ws = bool(settings.qwen_web_search_enabled)
        return _openai_compatible_probe(
            platform_id="qwen",
            api_key=settings.qwen_api_key,
            base_url=settings.qwen_base_url,
            model=qwen_model,
            question_text=question_text,
            city=city,
            extra_body={"enable_search": True} if qwen_ws else None,
            web_search_enabled=qwen_ws,
        )
    if pid in ("yuanbao", "元宝", "腾讯元宝", "hunyuan", "混元", "腾讯混元"):
        yuanbao_model = (settings.yuanbao_model or "").strip() or "hunyuan-turbos-latest"
        yuanbao_ws = bool(settings.yuanbao_web_search_enabled)
        return _openai_compatible_probe(
            platform_id="yuanbao",
            api_key=settings.yuanbao_api_key,
            base_url=settings.yuanbao_base_url,
            model=yuanbao_model,
            question_text=question_text,
            city=city,
            extra_body={"enable_enhancement": True} if yuanbao_ws else None,
            web_search_enabled=yuanbao_ws,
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
        {
            "id": "zhipu",
            "label": "智谱清言",
            "configured": bool(settings.zhipu_api_key),
            "web_search": True,
            "model": "glm-4-flash-250414",
        },
        {
            "id": "deepseek",
            "label": "DeepSeek",
            "configured": bool(settings.deepseek_api_key),
            "web_search": False,
            "model": (getattr(settings, "deepseek_model", "") or "").strip() or "deepseek-flash",
        },
        {
            "id": "doubao",
            "label": "豆包",
            "configured": bool(settings.doubao_api_key),
            "web_search": bool(settings.doubao_web_search_enabled),
            "model": (settings.doubao_model or "").strip() or "doubao-1-5-pro-32k-250115",
        },
        {
            "id": "kimi",
            "label": "Kimi",
            "configured": bool(settings.kimi_api_key),
            "web_search": bool(settings.kimi_web_search_enabled),
            "model": (settings.kimi_model or "").strip() or "moonshot-v1-8k",
        },
        {
            "id": "qwen",
            "label": "千问",
            "configured": bool(settings.qwen_api_key),
            "web_search": bool(settings.qwen_web_search_enabled),
            "model": (settings.qwen_model or "").strip() or "qwen-plus",
        },
        {
            "id": "yuanbao",
            "label": "元宝",
            "configured": bool(settings.yuanbao_api_key),
            "web_search": bool(settings.yuanbao_web_search_enabled),
            "model": (settings.yuanbao_model or "").strip() or "hunyuan-turbos-latest",
        },
        {
            "id": "ernie",
            "label": "文心一言",
            "configured": bool(getattr(settings, "ernie_api_key", "")),
            "web_search": False,
            "model": (getattr(settings, "ernie_model", "") or "").strip() or "ernie-4.5-8k-preview",
        },
    ]
