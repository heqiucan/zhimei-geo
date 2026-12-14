"""Lightweight P0 misstatement webhook alert sender (A-line owned).

Supports WeCom (企业微信), DingTalk (钉钉), Feishu (飞书), and generic JSON webhooks.
Never exposes webhook tokens/keys in audit logs and never fails a batch on alert errors.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx

_BLOCKED_HOSTNAMES = frozenset({"localhost", "localhost.localdomain", "metadata.google.internal"})
_BLOCKED_HOST_SUFFIXES = (".local", ".internal", ".localhost")


def _assert_public_ip(ip_text: str) -> None:
    ip = ipaddress.ip_address(ip_text)
    if (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        raise ValueError("告警 Webhook 目标指向内网、环回或云元数据地址，已被 SSRF 防护拦截。")


def validate_webhook_url(url: str, *, resolve_dns: bool = False) -> str:
    cleaned = url.strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.netloc or not parsed.hostname:
        raise ValueError("告警 Webhook 必须使用 https:// 协议且包含合法域名。")
    if parsed.username or parsed.password:
        raise ValueError("告警 Webhook 禁止在 URL 中嵌入账号密码。")

    host = parsed.hostname.strip().lower().rstrip(".")
    if host in _BLOCKED_HOSTNAMES or any(host.endswith(suffix) for suffix in _BLOCKED_HOST_SUFFIXES):
        raise ValueError("告警 Webhook 禁止指向本地或内网保留域名（SSRF 防护）。")

    try:
        _assert_public_ip(host)
        return cleaned
    except ValueError as exc:
        # Distinguish "not an IP literal" from "IP literal was blocked as non-public"
        if "SSRF" in str(exc):
            raise

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError(f"告警 Webhook 域名无法解析：{host}") from exc
        if not infos:
            raise ValueError(f"告警 Webhook 域名无可用解析地址：{host}")
        for _family, _socktype, _proto, _canonname, sockaddr in infos:
            _assert_public_ip(str(sockaddr[0]))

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
        safe_url = validate_webhook_url(url, resolve_dns=True)
        resp = httpx.post(safe_url, json=payload, timeout=timeout_seconds, follow_redirects=False)
        ok = 200 <= resp.status_code < 300
        return {
            "sent": ok,
            "status_code": resp.status_code,
            "masked_url": masked,
            "error": "" if ok else f"HTTP {resp.status_code}: {resp.text[:200]}",
        }
    except ValueError as exc:
        return {
            "sent": False,
            "status_code": None,
            "masked_url": masked,
            "error": f"SSRF_BLOCKED: {exc}",
        }
    except Exception as exc:
        return {
            "sent": False,
            "status_code": None,
            "masked_url": masked,
            "error": f"{type(exc).__name__}: {exc}",
        }
