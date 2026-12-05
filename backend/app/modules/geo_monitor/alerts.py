"""Lightweight P0 misstatement webhook alert sender (A-line owned).

Supports WeCom (企业微信), DingTalk (钉钉), Feishu (飞书), and generic JSON webhooks.
Never exposes webhook tokens/keys in audit logs and never fails a batch on alert errors.
"""
from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx


def validate_webhook_url(url: str) -> str:
    cleaned = url.strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("告警 Webhook 地址必须为合法的 http:// 或 https:// 链接。")
    return cleaned


def mask_webhook_url(url: str) -> str:
    """Redact sensitive tokens from query params or hook path segments for audit logs."""
    cleaned = url.strip()
    if not cleaned:
        return ""
    try:
        parsed = urlparse(cleaned)
        path_parts = parsed.path.split("/")
        masked_parts: list[str] = []
        for idx, part in enumerate(path_parts):
            if idx > 0 and path_parts[idx - 1].lower() in ("hook", "hooks", "send") and len(part) > 6:
                masked_parts.append(f"{part[:3]}***{part[-3:]}")
            else:
                masked_parts.append(part)
        masked_query_pairs: list[tuple[str, str]] = []
        for k, v in parse_qsl(parsed.query, keep_blank_values=True):
            if any(tok in k.lower() for tok in ("key", "token", "secret", "sign")):
                masked_query_pairs.append((k, "***"))
            else:
                masked_query_pairs.append((k, v))
        return urlunparse(
            (
                parsed.scheme,
                parsed.netloc,
                "/".join(masked_parts),
                "",
                urlencode(masked_query_pairs),
                "",
            )
        )
    except Exception:
        return "***"


def build_p0_webhook_payload(
    *,
    url: str,
    project_name: str,
    brand_name: str,
    schedule_name: str | None,
    batch_id: str,
    valid_count: int,
    failed_count: int,
    p0_samples: list[dict[str, str]],
) -> dict:
    host = (urlparse(url).hostname or "").lower()
    source_label = f"定时巡检「{schedule_name}」" if schedule_name else "在线监测批次"
    lines = [
        f"### 【智媒 GEO · P0 资质误述告警】",
        f"- 项目：{project_name}（品牌：{brand_name}）",
        f"- 来源：{source_label}（批次 `{batch_id}`）",
        f"- 统计：有效样本 {valid_count} 条，失败剔除 {failed_count} 条，**命中 P0 误述 {len(p0_samples)} 条**",
    ]
    for sample in p0_samples[:5]:
        q_text = sample.get("question_text", "")[:60]
        platform = sample.get("platform", "")
        reason = sample.get("reason", "疑似误述")[:80]
        lines.append(f"- [{platform}] {q_text} → {reason}")
    if len(p0_samples) > 5:
        lines.append(f"- 其余 {len(p0_samples) - 5} 条请前往「回答与信源记录」核查。")

    markdown_text = "\n".join(lines)

    if "qyapi.weixin.qq.com" in host:
        return {"msgtype": "markdown", "markdown": {"content": markdown_text}}
    if "oapi.dingtalk.com" in host:
        return {
            "msgtype": "markdown",
            "markdown": {"title": f"智媒 GEO P0 误述告警（{len(p0_samples)}条）", "text": markdown_text},
        }
    if "open.feishu.cn" in host or "open.larksuite.com" in host:
        return {"msgtype": "text", "content": {"text": markdown_text.replace("### ", "").replace("**", "")}}

    return {
        "event": "geo_monitor.p0_misstatement_alert",
        "project_name": project_name,
        "brand_name": brand_name,
        "schedule_name": schedule_name,
        "batch_id": batch_id,
        "valid_count": valid_count,
        "failed_count": failed_count,
        "p0_count": len(p0_samples),
        "p0_samples": p0_samples[:10],
        "summary_markdown": markdown_text,
    }


def send_p0_alert_webhook(
    *,
    url: str,
    project_name: str,
    brand_name: str,
    schedule_name: str | None,
    batch_id: str,
    valid_count: int,
    failed_count: int,
    p0_samples: list[dict[str, str]],
    timeout_seconds: float = 10.0,
) -> dict:
    masked = mask_webhook_url(url)
    payload = build_p0_webhook_payload(
        url=url,
        project_name=project_name,
        brand_name=brand_name,
        schedule_name=schedule_name,
        batch_id=batch_id,
        valid_count=valid_count,
        failed_count=failed_count,
        p0_samples=p0_samples,
    )
    try:
        resp = httpx.post(url, json=payload, timeout=timeout_seconds)
        ok = 200 <= resp.status_code < 300
        return {
            "sent": ok,
            "status_code": resp.status_code,
            "masked_url": masked,
            "error": "" if ok else f"HTTP {resp.status_code}: {resp.text[:200]}",
        }
    except Exception as exc:
        return {
            "sent": False,
            "status_code": None,
            "masked_url": masked,
            "error": f"{type(exc).__name__}: {exc}",
        }
