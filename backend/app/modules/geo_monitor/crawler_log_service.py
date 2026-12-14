"""Website crawler log ingestion, auditable UA catalog & Sitemap coverage (A-line owned, Batch 3 - Module 3).

Discipline:
- Every crawler identity rule cites its official documentation source and verification date (`verified_at`),
  and uses exact token-boundary UA matching (never vague substring guessing).
- Strips visitor IP addresses and URL query strings on ingest to protect visitor privacy.
- Reports strictly what was observed in the ingested log window; never claims "AI indexed" or "AI will recommend",
  and explicitly notes that unobserved paths may reflect CDN caching or log scope limits.
"""
from __future__ import annotations

from collections import defaultdict
import csv
from datetime import datetime, timezone
import io
import json
import re
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.core.audit import record_audit
from backend.app.core.database import utc_now
from backend.app.core.models import (
    GeoCrawlerEvent,
    GeoCrawlerLogBatch,
    GeoProject,
)
from backend.app.core.security import CurrentUser
from backend.app.modules.geo_monitor.schemas import (
    CrawlerBotStatItem,
    CrawlerLogImportResponse,
    CrawlerLogSummaryResponse,
    CrawlerPathStatItem,
    CrawlerRuleItem,
    SitemapCoveragePageItem,
    SitemapCoverageRequest,
    SitemapCoverageResponse,
)
from backend.app.modules.geo_monitor.site_audit_service import (
    _safe_http_get,
    validate_public_https_url,
)

RULE_CATALOG_VERSION = "crawler_rules_2026_12_10"
MAX_LOG_BYTES = 5 * 1024 * 1024
MAX_LOG_LINES = 20_000
MAX_SITEMAP_URLS = 2_000

CRAWLER_EVIDENCE_BOUNDARY_NOTE = (
    "证据边界说明：以下结果仅反映在所接入日志的时间段内观察到的爬虫请求记录，不等同于“AI 已收录”或“AI 会推荐”；"
    "未看到某页面请求也可能由 CDN 缓存命中、日志范围未覆盖或平台爬虫 UA 调整导致，不能直接定性为漏抓。"
)

# Auditable crawler UA identification catalog with official documentation sources and verification dates
CRAWLER_RULE_CATALOG: list[dict[str, str]] = [
    {
        "bot_id": "oai_searchbot",
        "bot_name": "OAI-SearchBot",
        "vendor": "OpenAI",
        "category": "ai_search",
        "ua_token": "OAI-SearchBot",
        "doc_source": "https://platform.openai.com/docs/bots",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "chatgpt_user",
        "bot_name": "ChatGPT-User",
        "vendor": "OpenAI",
        "category": "ai_search",
        "ua_token": "ChatGPT-User",
        "doc_source": "https://platform.openai.com/docs/bots",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "gptbot",
        "bot_name": "GPTBot",
        "vendor": "OpenAI",
        "category": "ai_training",
        "ua_token": "GPTBot",
        "doc_source": "https://platform.openai.com/docs/bots",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "perplexitybot",
        "bot_name": "PerplexityBot",
        "vendor": "Perplexity",
        "category": "ai_search",
        "ua_token": "PerplexityBot",
        "doc_source": "https://docs.perplexity.ai/guides/bots",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "claudebot",
        "bot_name": "ClaudeBot",
        "vendor": "Anthropic",
        "category": "ai_training",
        "ua_token": "ClaudeBot",
        "doc_source": "https://support.anthropic.com/",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "bytespider",
        "bot_name": "Bytespider",
        "vendor": "ByteDance（字节跳动/豆包生态）",
        "category": "ai_search",
        "ua_token": "Bytespider",
        "doc_source": "https://zhanzhang.toutiao.com/",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "baiduspider",
        "bot_name": "Baiduspider",
        "vendor": "Baidu（百度搜索/AI搜索）",
        "category": "traditional_search",
        "ua_token": "Baiduspider",
        "doc_source": "https://ziyuan.baidu.com/college/articleinfo?id=267",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "googlebot",
        "bot_name": "Googlebot",
        "vendor": "Google",
        "category": "traditional_search",
        "ua_token": "Googlebot",
        "doc_source": "https://developers.google.com/search/docs/crawling-indexing/overview-google-crawlers",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "bingbot",
        "bot_name": "Bingbot",
        "vendor": "Microsoft Bing",
        "category": "traditional_search",
        "ua_token": "bingbot",
        "doc_source": "https://www.bing.com/webmasters/help/which-crawlers-does-bing-use-8c184ec0",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "sogou_spider",
        "bot_name": "Sogou web spider",
        "vendor": "Sogou / Tencent（搜狗/腾讯搜索生态）",
        "category": "traditional_search",
        "ua_token": "Sogou web spider",
        "doc_source": "https://zhanzhang.sogou.com/",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "yisouspider",
        "bot_name": "YisouSpider",
        "vendor": "Alibaba / Quark（夸克/神马搜索）",
        "category": "traditional_search",
        "ua_token": "YisouSpider",
        "doc_source": "https://zhanzhang.sm.cn/",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "360spider",
        "bot_name": "360Spider",
        "vendor": "360 Search",
        "category": "traditional_search",
        "ua_token": "360Spider",
        "doc_source": "https://zhanzhang.so.com/",
        "verified_at": "2026-12-10",
    },
    {
        "bot_id": "applebot",
        "bot_name": "Applebot",
        "vendor": "Apple",
        "category": "traditional_search",
        "ua_token": "Applebot",
        "doc_source": "https://support.apple.com/en-us/119829",
        "verified_at": "2026-12-10",
    },
]

_COMPILED_BOT_RULES: list[tuple[re.Pattern[str], dict[str, str]]] = [
    (
        re.compile(rf"(?<![A-Za-z0-9]){re.escape(rule['ua_token'])}(?![A-Za-z0-9])", re.IGNORECASE),
        rule,
    )
    for rule in CRAWLER_RULE_CATALOG
]

# Standard Nginx / Apache Combined Access Log pattern (captures timestamp, path, status, user_agent; drops IP)
_NGINX_COMBINED_RE = re.compile(
    r'^\S+\s+\S+\s+\S+\s+\[(?P<ts>[^\]]+)\]\s+'
    r'"(?P<method>[A-Z]+)\s+(?P<target>\S+)(?:\s+HTTP/[^"]+)?"\s+'
    r'(?P<status>\d{3})\s+\S+(?:\s+"[^"]*"\s+"(?P<ua>[^"]*)")?'
)
_IPV4_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def _get_project(db: Session, current: CurrentUser, project_id: str) -> GeoProject:
    project = db.scalar(
        select(GeoProject).where(
            GeoProject.id == project_id,
            GeoProject.org_id == current.org_id,
        )
    )
    if project is None or not current.can_access_project(project.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到对应 GEO 项目。")
    return project


def normalize_log_path(raw_target: str) -> str:
    """Normalize a URL or path to a privacy-safe path without query string or fragment."""
    cleaned = (raw_target or "").strip()
    if not cleaned:
        return "/"
    if cleaned.startswith(("http://", "https://")):
        parsed = urlparse(cleaned)
        path = parsed.path or "/"
    else:
        path = cleaned.split("?", 1)[0].split("#", 1)[0]
    if not path.startswith("/"):
        path = f"/{path}"
    if len(path) > 1:
        path = path.rstrip("/")
    return path[:500]


def _sanitize_ua(raw_ua: str) -> str:
    cleaned = _IPV4_RE.sub("[ip]", (raw_ua or "").strip())
    return cleaned[:240]


def match_crawler_rule(user_agent: str) -> dict[str, str] | None:
    """Strictly match User-Agent against documented token-boundary rules."""
    if not user_agent:
        return None
    for pattern, rule in _COMPILED_BOT_RULES:
        if pattern.search(user_agent):
            return rule
    return None


def _parse_timestamp(raw: str | None) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    # Nginx format: 10/Dec/2026:10:00:00 +0800
    for fmt in ("%d/%b/%Y:%H:%M:%S %z", "%d/%b/%Y:%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            dt = datetime.strptime(text, fmt)
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _detect_log_format(raw_text: str, requested: str) -> str:
    req = (requested or "auto").strip().lower()
    if req in ("nginx_combined", "jsonl", "csv"):
        return req
    for line in raw_text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("{") and s.endswith("}"):
            return "jsonl"
        if _NGINX_COMBINED_RE.match(s):
            return "nginx_combined"
        if "," in s and any(tok in s.lower() for tok in ("user_agent", "ua", "status", "path", "url")):
            return "csv"
        break
    return "nginx_combined"


def _parse_log_records(raw_text: str, fmt: str) -> tuple[list[dict], int, int]:
    """Parse log lines into normalized records `(event_time, path, status, user_agent)`."""
    lines = [ln for ln in raw_text.splitlines() if ln.strip()]
    if len(lines) > MAX_LOG_LINES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"单次最多导入 {MAX_LOG_LINES} 行访问日志（当前 {len(lines)} 行），请分批导入。",
        )

    records: list[dict] = []
    ignored = 0

    if fmt == "jsonl":
        for line in lines:
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                ignored += 1
                continue
            if not isinstance(obj, dict):
                ignored += 1
                continue
            raw_path = str(
                obj.get("path")
                or obj.get("uri")
                or obj.get("request_uri")
                or obj.get("url")
                or obj.get("cs_uri_stem")
                or ""
            )
            raw_ua = str(
                obj.get("user_agent")
                or obj.get("ua")
                or obj.get("http_user_agent")
                or obj.get("cs_user_agent")
                or ""
            )
            raw_status = obj.get("status") or obj.get("status_code") or obj.get("http_status") or obj.get("sc_status")
            raw_ts = str(
                obj.get("timestamp")
                or obj.get("time")
                or obj.get("event_time")
                or obj.get("@timestamp")
                or obj.get("date")
                or ""
            )
            try:
                st_code = int(raw_status) if raw_status is not None else 200
            except (TypeError, ValueError):
                ignored += 1
                continue
            if not raw_path:
                ignored += 1
                continue
            records.append(
                {
                    "event_time": _parse_timestamp(raw_ts) or utc_now(),
                    "path": normalize_log_path(raw_path),
                    "status": st_code,
                    "user_agent": raw_ua,
                }
            )
        return records, len(lines), ignored

    if fmt == "csv":
        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        total_rows = 0
        for row in reader:
            total_rows += 1
            lowered = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
            raw_path = (
                lowered.get("path")
                or lowered.get("url")
                or lowered.get("uri")
                or lowered.get("request_uri")
                or ""
            )
            raw_ua = lowered.get("user_agent") or lowered.get("ua") or lowered.get("http_user_agent") or ""
            raw_status = lowered.get("status") or lowered.get("status_code") or lowered.get("http_status") or "200"
            raw_ts = lowered.get("timestamp") or lowered.get("time") or lowered.get("event_time") or ""
            try:
                st_code = int(raw_status)
            except ValueError:
                ignored += 1
                continue
            if not raw_path:
                ignored += 1
                continue
            records.append(
                {
                    "event_time": _parse_timestamp(raw_ts) or utc_now(),
                    "path": normalize_log_path(raw_path),
                    "status": st_code,
                    "user_agent": raw_ua,
                }
            )
        return records, total_rows, ignored

    # Default: nginx_combined
    for line in lines:
        m = _NGINX_COMBINED_RE.match(line)
        if not m:
            ignored += 1
            continue
        records.append(
            {
                "event_time": _parse_timestamp(m.group("ts")) or utc_now(),
                "path": normalize_log_path(m.group("target")),
                "status": int(m.group("status")),
                "user_agent": m.group("ua") or "",
            }
        )
    return records, len(lines), ignored


def list_crawler_rules() -> list[CrawlerRuleItem]:
    return [CrawlerRuleItem(**r) for r in CRAWLER_RULE_CATALOG]


def import_crawler_logs(
    db: Session,
    current: CurrentUser,
    project_id: str,
    *,
    raw_text: str,
    source_format: str = "auto",
    filename: str = "",
) -> CrawlerLogImportResponse:
    project = _get_project(db, current, project_id)
    if len(raw_text.encode("utf-8", errors="ignore")) > MAX_LOG_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="单次导入日志文件不能超过 5MB。",
        )
    if not raw_text.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="请提供非空的官网访问日志内容。")

    detected_fmt = _detect_log_format(raw_text, source_format)
    records, total_lines, ignored_lines = _parse_log_records(raw_text, detected_fmt)

    window_start: datetime | None = None
    window_end: datetime | None = None
    matched_events: list[dict] = []
    for rec in records:
        ts = rec["event_time"]
        if window_start is None or ts < window_start:
            window_start = ts
        if window_end is None or ts > window_end:
            window_end = ts
        rule = match_crawler_rule(rec["user_agent"])
        if rule is not None:
            matched_events.append({"rec": rec, "rule": rule})

    batch = GeoCrawlerLogBatch(
        org_id=current.org_id,
        project_id=project.id,
        source_format=detected_fmt,
        filename=(filename or "inline_log")[:200],
        rule_catalog_version=RULE_CATALOG_VERSION,
        window_start=window_start,
        window_end=window_end,
        total_lines=total_lines,
        matched_bot_events=len(matched_events),
        ignored_lines=ignored_lines,
        imported_by=current.user_id,
    )
    db.add(batch)
    db.flush()

    bot_counts: dict[str, int] = defaultdict(int)
    for item in matched_events:
        rec = item["rec"]
        rule = item["rule"]
        bot_counts[rule["bot_name"]] += 1
        db.add(
            GeoCrawlerEvent(
                org_id=current.org_id,
                project_id=project.id,
                batch_id=batch.id,
                requested_path=rec["path"],
                http_status=rec["status"],
                bot_id=rule["bot_id"],
                bot_name=rule["bot_name"],
                bot_vendor=rule["vendor"],
                bot_category=rule["category"],
                match_confidence="exact_ua_token",
                user_agent_excerpt=_sanitize_ua(rec["user_agent"]),
                event_time=rec["event_time"],
            )
        )

    record_audit(
        db,
        org_id=current.org_id,
        actor_user_id=current.user_id,
        action="geo_monitor.crawler_logs_imported",
        target_type="geo_crawler_log_batch",
        target_id=batch.id,
        detail={
            "source_format": detected_fmt,
            "total_lines": total_lines,
            "matched_bot_events": len(matched_events),
            "ignored_lines": ignored_lines,
            "rule_catalog_version": RULE_CATALOG_VERSION,
        },
    )
    db.commit()
    db.refresh(batch)

    return CrawlerLogImportResponse(
        batch_id=batch.id,
        source_format=batch.source_format,
        rule_catalog_version=batch.rule_catalog_version,
        window_start=batch.window_start.isoformat() if batch.window_start else None,
        window_end=batch.window_end.isoformat() if batch.window_end else None,
        total_lines=batch.total_lines,
        matched_bot_events=batch.matched_bot_events,
        ignored_lines=batch.ignored_lines,
        bots_detected=dict(bot_counts),
        evidence_boundary_note=CRAWLER_EVIDENCE_BOUNDARY_NOTE,
    )


def summarize_path_crawl_evidence(
    db: Session,
    *,
    org_id: str,
    project_id: str,
    target_url: str,
) -> dict:
    """Summarize ingested crawler log observations for a specific published URL path (Stage 3)."""
    batches = list(
        db.scalars(
            select(GeoCrawlerLogBatch).where(
                GeoCrawlerLogBatch.org_id == org_id,
                GeoCrawlerLogBatch.project_id == project_id,
            )
        ).all()
    )
    if not batches:
        return {
            "has_logs": False,
            "window_start": None,
            "window_end": None,
            "total_requests": 0,
            "ok_2xx_requests": 0,
            "error_requests": 0,
            "bots": [],
        }

    starts = [b.window_start for b in batches if b.window_start is not None]
    ends = [b.window_end for b in batches if b.window_end is not None]
    win_start = min(starts).isoformat() if starts else None
    win_end = max(ends).isoformat() if ends else None

    target_path = normalize_log_path(target_url)
    events = list(
        db.scalars(
            select(GeoCrawlerEvent).where(
                GeoCrawlerEvent.org_id == org_id,
                GeoCrawlerEvent.project_id == project_id,
                GeoCrawlerEvent.requested_path == target_path,
            )
        ).all()
    )
    ok_2xx = sum(1 for e in events if 200 <= int(e.http_status) < 300)
    err_cnt = sum(1 for e in events if int(e.http_status) >= 400)
    bots = sorted({e.bot_name for e in events})

    return {
        "has_logs": True,
        "window_start": win_start,
        "window_end": win_end,
        "total_requests": len(events),
        "ok_2xx_requests": ok_2xx,
        "error_requests": err_cnt,
        "bots": bots,
    }


def get_crawler_log_summary(
    db: Session, current: CurrentUser, project_id: str
) -> CrawlerLogSummaryResponse:
    project = _get_project(db, current, project_id)
    batches = list(
        db.scalars(
            select(GeoCrawlerLogBatch)
            .where(
                GeoCrawlerLogBatch.org_id == current.org_id,
                GeoCrawlerLogBatch.project_id == project.id,
            )
            .order_by(GeoCrawlerLogBatch.created_at.desc())
        ).all()
    )
    events = list(
        db.scalars(
            select(GeoCrawlerEvent)
            .where(
                GeoCrawlerEvent.org_id == current.org_id,
                GeoCrawlerEvent.project_id == project.id,
            )
            .order_by(GeoCrawlerEvent.event_time.desc())
        ).all()
    )

    starts = [b.window_start for b in batches if b.window_start is not None]
    ends = [b.window_end for b in batches if b.window_end is not None]

    by_bot: dict[str, dict] = {}
    by_path: dict[str, dict] = {}
    status_buckets: dict[str, int] = defaultdict(int)

    for ev in events:
        st = int(ev.http_status)
        if 200 <= st < 300:
            status_buckets["2xx"] += 1
        elif 300 <= st < 400:
            status_buckets["3xx"] += 1
        elif 400 <= st < 500:
            status_buckets["4xx"] += 1
        else:
            status_buckets["5xx"] += 1

        b = by_bot.get(ev.bot_id)
        if b is None:
            b = {
                "bot_id": ev.bot_id,
                "bot_name": ev.bot_name,
                "bot_vendor": ev.bot_vendor,
                "bot_category": ev.bot_category,
                "total_requests": 0,
                "ok_2xx_requests": 0,
                "error_requests": 0,
                "distinct_paths": set(),
                "latest_event_time": ev.event_time,
            }
            by_bot[ev.bot_id] = b
        b["total_requests"] += 1
        if 200 <= st < 300:
            b["ok_2xx_requests"] += 1
        elif st >= 400:
            b["error_requests"] += 1
        b["distinct_paths"].add(ev.requested_path)
        if ev.event_time > b["latest_event_time"]:
            b["latest_event_time"] = ev.event_time

        p = by_path.get(ev.requested_path)
        if p is None:
            p = {
                "path": ev.requested_path,
                "total_requests": 0,
                "ok_2xx_requests": 0,
                "error_requests": 0,
                "bots": set(),
                "latest_event_time": ev.event_time,
            }
            by_path[ev.requested_path] = p
        p["total_requests"] += 1
        if 200 <= st < 300:
            p["ok_2xx_requests"] += 1
        elif st >= 400:
            p["error_requests"] += 1
        p["bots"].add(ev.bot_name)
        if ev.event_time > p["latest_event_time"]:
            p["latest_event_time"] = ev.event_time

    bot_stats = [
        CrawlerBotStatItem(
            bot_id=v["bot_id"],
            bot_name=v["bot_name"],
            bot_vendor=v["bot_vendor"],
            bot_category=v["bot_category"],
            total_requests=v["total_requests"],
            ok_2xx_requests=v["ok_2xx_requests"],
            error_requests=v["error_requests"],
            distinct_path_count=len(v["distinct_paths"]),
            latest_event_time=v["latest_event_time"].isoformat(),
        )
        for v in sorted(by_bot.values(), key=lambda x: (-x["total_requests"], x["bot_name"]))
    ]
    top_paths = [
        CrawlerPathStatItem(
            path=v["path"],
            total_requests=v["total_requests"],
            ok_2xx_requests=v["ok_2xx_requests"],
            error_requests=v["error_requests"],
            bots=sorted(v["bots"]),
            latest_event_time=v["latest_event_time"].isoformat(),
        )
        for v in sorted(by_path.values(), key=lambda x: (-x["total_requests"], x["path"]))[:50]
    ]

    return CrawlerLogSummaryResponse(
        project_id=project.id,
        rule_catalog_version=RULE_CATALOG_VERSION,
        batch_count=len(batches),
        window_start=min(starts).isoformat() if starts else None,
        window_end=max(ends).isoformat() if ends else None,
        total_bot_events=len(events),
        distinct_paths_crawled=len(by_path),
        status_breakdown=dict(status_buckets),
        bot_breakdown=bot_stats,
        top_paths=top_paths,
        evidence_boundary_note=CRAWLER_EVIDENCE_BOUNDARY_NOTE,
    )


def _extract_sitemap_urls_from_xml(xml_text: str) -> list[str]:
    lowered = xml_text[:2000].lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        raise ValueError("Sitemap XML 包含禁止的 DOCTYPE/ENTITY 声明，已拒绝解析。")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"Sitemap XML 语法解析失败：{exc}") from exc

    urls: list[str] = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag == "loc" and elem.text and elem.text.strip():
            urls.append(elem.text.strip())
            if len(urls) >= MAX_SITEMAP_URLS:
                break
    return list(dict.fromkeys(urls))


def analyze_sitemap_coverage(
    db: Session,
    current: CurrentUser,
    project_id: str,
    payload: SitemapCoverageRequest,
    *,
    resolve_dns: bool = True,
) -> SitemapCoverageResponse:
    project = _get_project(db, current, project_id)
    urls: list[str] = [u.strip() for u in (payload.urls or []) if u and u.strip()]

    if payload.sitemap_url:
        try:
            validated = validate_public_https_url(payload.sitemap_url, resolve_dns=resolve_dns)
            res = _safe_http_get(validated, resolve_dns=resolve_dns)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        if not res["ok"] or res["status_code"] != 200:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"获取 Sitemap 失败（HTTP {res['status_code']}：{res['error']}）。",
            )
        try:
            xml_urls = _extract_sitemap_urls_from_xml(res["text"] or "")
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        urls = list(dict.fromkeys([*urls, *xml_urls]))

    urls = urls[:MAX_SITEMAP_URLS]
    if not urls:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="请提供可访问的 https:// Sitemap 地址或至少 1 条页面路径/URL。",
        )

    batches = list(
        db.scalars(
            select(GeoCrawlerLogBatch).where(
                GeoCrawlerLogBatch.org_id == current.org_id,
                GeoCrawlerLogBatch.project_id == project.id,
            )
        ).all()
    )
    starts = [b.window_start for b in batches if b.window_start is not None]
    ends = [b.window_end for b in batches if b.window_end is not None]

    events = list(
        db.scalars(
            select(GeoCrawlerEvent).where(
                GeoCrawlerEvent.org_id == current.org_id,
                GeoCrawlerEvent.project_id == project.id,
            )
        ).all()
    )
    events_by_path: dict[str, list[GeoCrawlerEvent]] = defaultdict(list)
    for ev in events:
        events_by_path[ev.requested_path].append(ev)

    pages: list[SitemapCoveragePageItem] = []
    seen_paths: set[str] = set()
    ok_pages = 0
    err_only_pages = 0
    unobserved_pages = 0

    for raw_u in urls:
        p = normalize_log_path(raw_u)
        if p in seen_paths:
            continue
        seen_paths.add(p)
        evs = events_by_path.get(p, [])
        ok_cnt = sum(1 for e in evs if 200 <= int(e.http_status) < 300)
        err_cnt = sum(1 for e in evs if int(e.http_status) >= 400)
        latest_t = max((e.event_time for e in evs), default=None)
        bots = sorted({e.bot_name for e in evs})
        if ok_cnt > 0:
            st = "observed_ok"
            ok_pages += 1
        elif err_cnt > 0:
            st = "observed_error"
            err_only_pages += 1
        elif evs:
            st = "observed_other"
            ok_pages += 1
        else:
            st = "not_observed"
            unobserved_pages += 1

        pages.append(
            SitemapCoveragePageItem(
                url=raw_u,
                path=p,
                status=st,
                total_requests=len(evs),
                ok_2xx_requests=ok_cnt,
                error_requests=err_cnt,
                bots=bots,
                latest_crawl_at=latest_t.isoformat() if latest_t else None,
            )
        )

    total_pages = len(pages)
    observed_total = total_pages - unobserved_pages
    coverage_rate = round((observed_total / total_pages) * 100, 1) if total_pages > 0 else None

    return SitemapCoverageResponse(
        project_id=project.id,
        has_crawler_logs=bool(batches),
        window_start=min(starts).isoformat() if starts else None,
        window_end=max(ends).isoformat() if ends else None,
        total_pages=total_pages,
        observed_crawl_pages=observed_total,
        ok_2xx_pages=ok_pages,
        error_only_pages=err_only_pages,
        unobserved_pages=unobserved_pages,
        observed_coverage_rate=coverage_rate,
        pages=pages,
        evidence_boundary_note=CRAWLER_EVIDENCE_BOUNDARY_NOTE,
    )
