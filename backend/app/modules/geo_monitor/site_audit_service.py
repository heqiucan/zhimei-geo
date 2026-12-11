"""Lightweight website publication landing verifier (A-line owned, Batch 2).

Discipline:
- Enforces strict SSRF protection (https:// only, DNS resolution check rejecting private/loopback/link-local/
  metadata IPs, manual redirect validation max 2 hops, 10s timeout, 2MB body cap).
- Strictly verifies *landing readiness*, NOT AI ranking/citation guarantees.
- Never accepts HTTP 200 blindly for HTML pages or `/llms.txt`: detects login walls, anti-bot pages,
  empty SPA shells, and HTML error pages masquerading as 200 `/llms.txt`.
- Keeps four stages strictly separated:
  1. page_accessible -> 2. content_published -> 3. crawl_observed (not yet connected) -> 4. citation_observed
"""
from __future__ import annotations

from html import unescape
import json
import re
import socket
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from sqlalchemy.orm import Session

from backend.app.core.models import GeoProject, GeoSiteAudit
from backend.app.modules.geo_monitor.alerts import (
    _BLOCKED_HOSTNAMES,
    _BLOCKED_HOST_SUFFIXES,
    _assert_public_ip,
)
from backend.app.modules.knowledge.fact_queries import query_active_approved_versions

MAX_AUDIT_BODY_BYTES = 2 * 1024 * 1024
AUDIT_TIMEOUT_SECONDS = 10.0
MAX_REDIRECTS = 2
AUDIT_USER_AGENT = "ZhimeiGEO-SiteAudit/1.0 (+verification-only)"

ROBOTS_CHECK_AGENTS = ("Bytespider", "Baiduspider", "GPTBot", "OAI-SearchBot", "*")

_SCRIPT_STYLE_RE = re.compile(
    r"<(script|style|noscript|svg)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL
)
_JSONLD_SCRIPT_RE = re.compile(
    r"<script\b[^>]*type\s*=\s*['\"]application/ld\+json['\"][^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_HEADING_RE = re.compile(r"<h[1-3][^>]*>(.*?)</h[1-3]>", re.IGNORECASE | re.DOTALL)
_WHITESPACE_RE = re.compile(r"\s+")

_LOGIN_PATH_HINTS = ("/login", "/signin", "/sign-in", "/auth", "/passport", "/sso")
_LOGIN_TEXT_HINTS = ("请先登录", "账号登录", "扫码登录", "立即登录", "sign in", "log in", "login required")
_ANTIBOT_TEXT_HINTS = (
    "安全验证",
    "请完成验证",
    "人机验证",
    "访问过于频繁",
    "just a moment",
    "verify you are human",
    "attention required",
    "cloudflare",
    "captcha",
)
_HTML_SHELL_MARKERS = ("<!doctype html", "<html", "<head", "<body")
_DISCLAIMER_HINTS = ("面诊", "因人而异", "个体差异", "执业医师", "适应症", "禁忌", "风险提示")


def validate_public_https_url(url: str, *, resolve_dns: bool = True) -> str:
    """Validate that an audit target URL is public HTTPS and safe from SSRF."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("验收目标 URL 不能为空。")
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.netloc or not parsed.hostname:
        raise ValueError("验收目标 URL 必须使用 https:// 协议且包含合法域名。")
    if parsed.username or parsed.password:
        raise ValueError("验收目标 URL 禁止包含账号或密码。")

    host = parsed.hostname.strip().lower().rstrip(".")
    if host in _BLOCKED_HOSTNAMES or any(host.endswith(suffix) for suffix in _BLOCKED_HOST_SUFFIXES):
        raise ValueError("目标域名指向本地或内网保留地址，已被 SSRF 防护拦截。")

    try:
        _assert_public_ip(host)
        return cleaned
    except ValueError as exc:
        if "SSRF" in str(exc):
            raise ValueError("目标 IP 属于内网、环回或云元数据网段，已被 SSRF 防护拦截。") from exc

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError(f"目标域名无法解析：{host}") from exc
        if not infos:
            raise ValueError(f"目标域名无可用解析地址：{host}")
        for _family, _socktype, _proto, _canonname, sockaddr in infos:
            try:
                _assert_public_ip(str(sockaddr[0]))
            except ValueError as exc:
                raise ValueError(
                    f"目标域名 {host} 解析到内网/环回/云元数据地址，已被 SSRF 防护拦截。"
                ) from exc

    return cleaned


def _safe_http_get(
    url: str,
    *,
    resolve_dns: bool = True,
    max_bytes: int = MAX_AUDIT_BODY_BYTES,
) -> dict:
    """Fetch a public HTTPS URL safely with manual redirect validation and size cap."""
    current_url = validate_public_https_url(url, resolve_dns=resolve_dns)
    headers = {"User-Agent": AUDIT_USER_AGENT, "Accept": "text/html,text/plain,application/xhtml+xml,*/*;q=0.8"}

    try:
        with httpx.Client(timeout=AUDIT_TIMEOUT_SECONDS, follow_redirects=False) as client:
            for _hop in range(MAX_REDIRECTS + 1):
                resp = client.get(current_url, headers=headers)
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = (resp.headers.get("location") or "").strip()
                    if not location:
                        return {
                            "ok": False,
                            "status_code": resp.status_code,
                            "final_url": current_url,
                            "content_type": resp.headers.get("content-type", ""),
                            "text": "",
                            "error": f"HTTP {resp.status_code} 跳转缺少 Location 响应头。",
                            "redirected_to_login": False,
                        }
                    next_url = urljoin(current_url, location)
                    next_path = (urlparse(next_url).path or "").lower()
                    if any(hint in next_path for hint in _LOGIN_PATH_HINTS):
                        return {
                            "ok": False,
                            "status_code": resp.status_code,
                            "final_url": next_url,
                            "content_type": resp.headers.get("content-type", ""),
                            "text": "",
                            "error": f"页面跳转至登录页（{next_url}），外部抓取无法读取正文。",
                            "redirected_to_login": True,
                        }
                    current_url = validate_public_https_url(next_url, resolve_dns=resolve_dns)
                    continue

                raw_bytes = resp.content[:max_bytes]
                encoding = resp.encoding or "utf-8"
                try:
                    text = raw_bytes.decode(encoding, errors="replace")
                except LookupError:
                    text = raw_bytes.decode("utf-8", errors="replace")
                return {
                    "ok": True,
                    "status_code": resp.status_code,
                    "final_url": current_url,
                    "content_type": resp.headers.get("content-type", ""),
                    "text": text,
                    "error": "",
                    "redirected_to_login": False,
                }
            return {
                "ok": False,
                "status_code": None,
                "final_url": current_url,
                "content_type": "",
                "text": "",
                "error": f"跳转次数超过上限（{MAX_REDIRECTS} 次）。",
                "redirected_to_login": False,
            }
    except ValueError:
        raise
    except httpx.TimeoutException:
        return {
            "ok": False,
            "status_code": None,
            "final_url": current_url,
            "content_type": "",
            "text": "",
            "error": f"请求超时（超过 {int(AUDIT_TIMEOUT_SECONDS)} 秒）。",
            "redirected_to_login": False,
        }
    except Exception as exc:
        return {
            "ok": False,
            "status_code": None,
            "final_url": current_url,
            "content_type": "",
            "text": "",
            "error": f"网络抓取失败：{type(exc).__name__}",
            "redirected_to_login": False,
        }


def _extract_visible_text(html_text: str) -> tuple[str, str, list[str]]:
    title_m = _TITLE_RE.search(html_text)
    title = _WHITESPACE_RE.sub(" ", unescape(_TAG_RE.sub(" ", title_m.group(1)))).strip() if title_m else ""
    headings = [
        _WHITESPACE_RE.sub(" ", unescape(_TAG_RE.sub(" ", h))).strip()
        for h in _HEADING_RE.findall(html_text)
    ]
    headings = [h for h in headings if h]
    cleaned = _SCRIPT_STYLE_RE.sub(" ", html_text)
    plain = _WHITESPACE_RE.sub(" ", unescape(_TAG_RE.sub(" ", cleaned))).strip()
    return title, plain, headings


def _flatten_jsonld_objects(data: object) -> list[dict]:
    found: list[dict] = []
    if isinstance(data, dict):
        if isinstance(data.get("@graph"), list):
            for item in data["@graph"]:
                found.extend(_flatten_jsonld_objects(item))
        found.append(data)
    elif isinstance(data, list):
        for item in data:
            found.extend(_flatten_jsonld_objects(item))
    return found


def _analyze_jsonld(
    html_text: str,
    *,
    project: GeoProject,
    approved_approval_numbers: list[str],
    approved_titles: list[str],
) -> dict:
    blocks = _JSONLD_SCRIPT_RE.findall(html_text)
    if not blocks:
        return {
            "found": False,
            "valid": False,
            "types": [],
            "matches_facts": False,
            "detail": "页面未发现 <script type=\"application/ld+json\"> 结构化数据。",
        }

    parsed_objs: list[dict] = []
    parse_errors = 0
    for raw_block in blocks:
        snippet = unescape(raw_block).strip()
        if not snippet:
            parse_errors += 1
            continue
        try:
            obj = json.loads(snippet)
            parsed_objs.extend(_flatten_jsonld_objects(obj))
        except json.JSONDecodeError:
            parse_errors += 1

    types: list[str] = []
    for obj in parsed_objs:
        t = obj.get("@type")
        if isinstance(t, str) and t.strip():
            types.append(t.strip())
        elif isinstance(t, list):
            for item in t:
                if isinstance(item, str) and item.strip():
                    types.append(item.strip())
    types = list(dict.fromkeys(types))

    valid = bool(parsed_objs) and parse_errors == 0
    serialized = json.dumps(parsed_objs, ensure_ascii=False)

    brand_tokens = [
        tok.strip()
        for tok in [project.brand_name, project.clinic_name, *(project.brand_aliases or []), *(project.doctor_names or [])]
        if tok and tok.strip()
    ]
    brand_hit = any(tok in serialized for tok in brand_tokens)
    approval_hit = any(num in serialized for num in approved_approval_numbers if num)
    title_hit = any(t[:6] in serialized for t in approved_titles if len(t) >= 4)
    matches_facts = bool(valid and (brand_hit or approval_hit or title_hit))

    if not valid:
        detail = f"发现 {len(blocks)} 处 JSON-LD，但存在 {parse_errors} 处 JSON 语法解析错误。"
    elif matches_facts:
        hit_notes: list[str] = []
        if brand_hit:
            hit_notes.append("院区/品牌/医师名称一致")
        if approval_hit:
            hit_notes.append("命中已审核广审号/批准文号")
        elif title_hit:
            hit_notes.append("命中已审核事实主题")
        detail = f"解析通过（类型：{', '.join(types) or '未声明 @type'}），{'、'.join(hit_notes)}。"
    else:
        detail = (
            f"JSON-LD 语法有效（类型：{', '.join(types) or '未声明 @type'}），"
            "但未匹配到本院品牌名、主诊医师或已审核资质编号，请核对是否与批准资料一致。"
        )

    return {
        "found": True,
        "valid": valid,
        "types": types,
        "matches_facts": matches_facts,
        "detail": detail,
    }


def _audit_llms_txt(
    origin: str,
    *,
    project: GeoProject,
    resolve_dns: bool,
) -> dict:
    llms_url = f"{origin.rstrip('/')}/llms.txt"
    try:
        res = _safe_http_get(llms_url, resolve_dns=resolve_dns, max_bytes=256 * 1024)
    except ValueError as exc:
        return {"url": llms_url, "status": "error", "detail": str(exc)}

    if not res["ok"]:
        return {"url": llms_url, "status": "error", "detail": res["error"]}

    code = res["status_code"]
    body = (res["text"] or "").strip()
    ctype = (res["content_type"] or "").lower()
    if code != 200:
        return {"url": llms_url, "status": "missing", "detail": f"返回 HTTP {code}，未部署 /llms.txt。"}

    lower_head = body[:600].lower()
    if "text/html" in ctype or any(marker in lower_head for marker in _HTML_SHELL_MARKERS):
        return {
            "url": llms_url,
            "status": "invalid_html",
            "detail": "虽然返回 HTTP 200，但内容是 HTML 页面（疑似站点 SPA 回退页或错误页），并非有效 llms.txt。",
        }

    if len(body) < 40:
        return {
            "url": llms_url,
            "status": "empty",
            "detail": f"文件内容过短（仅 {len(body)} 字符），缺少有效机构与资料索引内容。",
        }

    brand_tokens = [t.strip() for t in [project.brand_name, project.clinic_name, *(project.brand_aliases or [])] if t and t.strip()]
    has_brand = any(t in body for t in brand_tokens)
    has_structure = ("#" in body) or ("http" in body) or ("\n" in body)
    note = (
        f"有效文本（{len(body)} 字符），{'已包含本院标识' if has_brand else '未检测到本院品牌词'}；"
        "注：llms.txt 为文件约定，存在不代表目标 AI 平台已抓取或必然引用。"
    )
    return {
        "url": llms_url,
        "status": "valid" if (has_brand or has_structure) else "empty",
        "detail": note,
    }


def _audit_robots_txt(
    origin: str,
    *,
    target_url: str,
    resolve_dns: bool,
) -> dict:
    robots_url = f"{origin.rstrip('/')}/robots.txt"
    try:
        res = _safe_http_get(robots_url, resolve_dns=resolve_dns, max_bytes=256 * 1024)
    except ValueError as exc:
        return {"status": "error", "rules": {}, "detail": str(exc)}

    if not res["ok"]:
        return {"status": "error", "rules": {}, "detail": res["error"]}

    if res["status_code"] == 404:
        return {
            "status": "missing",
            "rules": {agent: "no_robots_file" for agent in ROBOTS_CHECK_AGENTS},
            "detail": "站点未部署 /robots.txt（按标准默认不限制公开路径抓取）。",
        }
    if res["status_code"] != 200:
        return {
            "status": "error",
            "rules": {},
            "detail": f"/robots.txt 返回 HTTP {res['status_code']}，无法确认爬虫策略。",
        }

    body = res["text"] or ""
    if any(marker in body[:400].lower() for marker in _HTML_SHELL_MARKERS):
        return {
            "status": "error",
            "rules": {},
            "detail": "/robots.txt 返回 HTML 页面而非标准 robots 规则。",
        }

    parser = RobotFileParser()
    parser.parse(body.splitlines())
    rules: dict[str, str] = {}
    blocked_agents: list[str] = []
    for agent in ROBOTS_CHECK_AGENTS:
        allowed = parser.can_fetch(agent, target_url)
        rules[agent] = "allowed" if allowed else "disallowed"
        if not allowed:
            blocked_agents.append(agent)

    if blocked_agents:
        detail = f"目标路径对以下爬虫被 Disallow：{', '.join(blocked_agents)}（其余常见爬虫允许）。"
    else:
        detail = "目标路径对常见检索爬虫（Bytespider / Baiduspider / GPTBot / OAI-SearchBot / *）均允许访问。"
    return {"status": "checked", "rules": rules, "detail": detail}


def run_site_audit(
    db: Session,
    *,
    project: GeoProject,
    target_url: str,
    campaign_id: str | None = None,
    audited_by: str | None = None,
    resolve_dns: bool = True,
) -> GeoSiteAudit:
    """Execute a live SSRF-safe landing verification audit and persist append-only record."""
    clean_url = (target_url or "").strip()

    # Load active approved facts from unified single source of truth (P1-12)
    active_facts = query_active_approved_versions(db, org_id=project.org_id, project_id=project.id)
    approved_approval_numbers = [v.approval_number.strip() for _, v in active_facts if (v.approval_number or "").strip()]
    approved_titles = [s.title.strip() for s, _ in active_facts if (s.title or "").strip()]

    checks: list[dict] = []
    editorial_suggestions: list[str] = []

    # 1. Validate URL against SSRF rules
    try:
        validated_url = validate_public_https_url(clean_url, resolve_dns=resolve_dns)
    except ValueError as exc:
        audit = GeoSiteAudit(
            org_id=project.org_id,
            project_id=project.id,
            campaign_id=campaign_id,
            target_url=clean_url,
            page_accessible=False,
            page_access_status="blocked_ssrf",
            page_access_detail=str(exc),
            content_published=False,
            checks=[
                {
                    "key": "page_accessible",
                    "label": "页面可访问性（SSRF 安全校验）",
                    "passed": False,
                    "status": "blocked_ssrf",
                    "detail": str(exc),
                }
            ],
            audited_by=audited_by,
        )
        db.add(audit)
        db.flush()
        return audit

    parsed_target = urlparse(validated_url)
    origin = f"{parsed_target.scheme}://{parsed_target.netloc}"

    # 2. Fetch target page
    try:
        page_res = _safe_http_get(validated_url, resolve_dns=resolve_dns)
    except ValueError as exc:
        audit = GeoSiteAudit(
            org_id=project.org_id,
            project_id=project.id,
            campaign_id=campaign_id,
            target_url=validated_url,
            page_accessible=False,
            page_access_status="blocked_ssrf",
            page_access_detail=str(exc),
            content_published=False,
            checks=[
                {
                    "key": "page_accessible",
                    "label": "页面可访问性（跳转目标 SSRF 校验）",
                    "passed": False,
                    "status": "blocked_ssrf",
                    "detail": str(exc),
                }
            ],
            audited_by=audited_by,
        )
        db.add(audit)
        db.flush()
        return audit

    http_status = page_res["status_code"]
    final_url = page_res["final_url"] or validated_url
    content_type = page_res["content_type"] or ""
    raw_html = page_res["text"] or ""

    page_accessible = False
    page_access_status = "network_error"
    page_access_detail = page_res["error"] or ""
    title = ""
    plain_text = ""
    headings: list[str] = []

    if page_res["redirected_to_login"]:
        page_access_status = "login_wall"
    elif not page_res["ok"]:
        page_access_status = "network_error"
    elif http_status != 200:
        page_access_status = "http_error"
        page_access_detail = f"页面返回 HTTP {http_status}（非 200 正常正文）。"
    else:
        title, plain_text, headings = _extract_visible_text(raw_html)
        low_head = f"{title} {plain_text[:400]}".lower()
        if any(hint in low_head for hint in _ANTIBOT_TEXT_HINTS) and len(plain_text) < 400:
            page_access_status = "anti_bot"
            page_access_detail = "页面返回疑似人机验证/反爬拦截页，外部抓取无法读取正文。"
        elif any(hint in low_head for hint in _LOGIN_TEXT_HINTS) and len(plain_text) < 250:
            page_access_status = "login_wall"
            page_access_detail = "页面返回登录拦截内容，未对匿名访客公开正文。"
        elif len(plain_text) < 40:
            page_access_status = "empty_shell"
            page_access_detail = (
                f"虽然返回 HTTP 200，但可见正文仅 {len(plain_text)} 字符（疑似前端空壳 SPA 未做服务端渲染）。"
            )
        else:
            page_accessible = True
            page_access_status = "ok"
            page_access_detail = f"HTTP 200 正常返回公开正文（标题「{title[:40] or '无'}」，约 {len(plain_text)} 字符）。"

    checks.append(
        {
            "key": "page_accessible",
            "label": "页面可访问与正文核验",
            "passed": page_accessible,
            "status": page_access_status,
            "detail": page_access_detail,
        }
    )

    # 3. JSON-LD check
    jsonld = (
        _analyze_jsonld(
            raw_html,
            project=project,
            approved_approval_numbers=approved_approval_numbers,
            approved_titles=approved_titles,
        )
        if page_accessible
        else {
            "found": False,
            "valid": False,
            "types": [],
            "matches_facts": False,
            "detail": "因目标页面未正常返回正文，跳过 JSON-LD 校验。",
        }
    )
    checks.append(
        {
            "key": "jsonld",
            "label": "JSON-LD 结构化数据与批准资料一致性",
            "passed": bool(jsonld["valid"] and jsonld["matches_facts"]),
            "status": "ok" if (jsonld["valid"] and jsonld["matches_facts"]) else ("warn" if jsonld["valid"] else "missing"),
            "detail": jsonld["detail"],
        }
    )

    # 4. /llms.txt check (real content validation)
    llms = _audit_llms_txt(origin, project=project, resolve_dns=resolve_dns)
    checks.append(
        {
            "key": "llms_txt",
            "label": "站点 /llms.txt 有效内容校验",
            "passed": llms["status"] == "valid",
            "status": llms["status"],
            "detail": llms["detail"],
        }
    )

    # 5. /robots.txt check
    robots = _audit_robots_txt(origin, target_url=final_url, resolve_dns=resolve_dns)
    robots_disallowed = [k for k, v in (robots["rules"] or {}).items() if v == "disallowed"]
    checks.append(
        {
            "key": "robots_txt",
            "label": "robots.txt 目标路径爬虫规则",
            "passed": robots["status"] in ("checked", "missing") and not robots_disallowed,
            "status": "blocked" if robots_disallowed else robots["status"],
            "detail": robots["detail"],
        }
    )

    # 6. Content published determination & honest editorial suggestions (BLUF is editorial advice only)
    brand_tokens = [
        t.strip()
        for t in [project.brand_name, project.clinic_name, *(project.brand_aliases or [])]
        if t and t.strip()
    ]
    body_mentions_brand = any(t in plain_text for t in brand_tokens)
    content_published = bool(page_accessible and body_mentions_brand and len(plain_text) >= 60)

    checks.append(
        {
            "key": "content_published",
            "label": "目标正文包含本院品牌与实质内容",
            "passed": content_published,
            "status": "ok" if content_published else "missing",
            "detail": (
                "正文已包含本院标识且长度充足，符合内容已上线验收条件。"
                if content_published
                else "未在公开正文中检测到本院品牌/院区名称或正文内容过短，请确认页面已正确发布。"
            ),
        }
    )

    if page_accessible:
        lead_text = plain_text[:240]
        if not any(t in lead_text for t in brand_tokens):
            editorial_suggestions.append(
                "【编辑建议】首段（前 240 字）建议直接给出明确结论并点出本院规范名称，便于读者与检索系统快速理解（编辑可读性建议，不构成 AI 引用承诺）。"
            )
        if not headings:
            editorial_suggestions.append(
                "【编辑建议】页面缺少 H1/H2/H3 标题层级，建议按「直接回答 → 资质与医生依据 → 适应症与风险边界」组织小标题。"
            )
        if not any(hint in plain_text for hint in _DISCLAIMER_HINTS):
            editorial_suggestions.append(
                "【合规建议】医美科普/机构介绍页建议补充必要限制说明（如个体差异、适应症评估、以执业医师面诊为准）。"
            )
        if not jsonld["valid"]:
            editorial_suggestions.append(
                "【结构化建议】当前页面未部署有效 JSON-LD，可从「权威事实库 → 机器可读导出」核对广审号后嵌入页面。"
            )
        elif not jsonld["matches_facts"]:
            editorial_suggestions.append(
                "【一致性建议】JSON-LD 已存在，但未与本院已审核事实/广审号匹配，建议核对避免线上与批准口径不一致。"
            )
        if llms["status"] != "valid":
            editorial_suggestions.append(
                "【补充建议】站点暂未部署有效的 /llms.txt（仅作辅助信息约定，是否被平台读取需以后续日志与引用复测为准）。"
            )
        if robots_disallowed:
            editorial_suggestions.append(
                f"【抓取策略提醒】robots.txt 当前拦截了 {', '.join(robots_disallowed)}，如希望被对应检索服务抓取请与运维核对放行策略。"
            )

    audit = GeoSiteAudit(
        org_id=project.org_id,
        project_id=project.id,
        campaign_id=campaign_id,
        target_url=validated_url,
        http_status=http_status,
        final_url=final_url,
        content_type=content_type[:120],
        page_accessible=page_accessible,
        page_access_status=page_access_status,
        page_access_detail=page_access_detail,
        content_published=content_published,
        jsonld_found=bool(jsonld["found"]),
        jsonld_valid=bool(jsonld["valid"]),
        jsonld_types=list(jsonld["types"]),
        jsonld_matches_facts=bool(jsonld["matches_facts"]),
        llms_txt_url=llms["url"],
        llms_txt_status=llms["status"],
        llms_txt_detail=llms["detail"],
        robots_txt_status=robots["status"],
        robots_rules=robots["rules"],
        editorial_suggestions=editorial_suggestions,
        checks=checks,
        audited_by=audited_by,
    )
    db.add(audit)
    db.flush()
    return audit


def build_four_stage_status(
    *,
    latest_audit: GeoSiteAudit | None,
    reprobe_batch_status: str | None,
    target_url_cited_count: int,
    official_domain_cited_count: int,
    crawl_evidence: dict | None = None,
) -> list[dict]:
    """Build explicit 4-stage verification pipeline (never collapses into a single 'GEO Done' badge)."""
    if latest_audit is None:
        s1 = {"key": "page_accessible", "label": "1. 页面可访问", "status": "pending", "detail": "尚未执行官网验收"}
        s2 = {"key": "content_published", "label": "2. 内容已发布", "status": "pending", "detail": "尚未核验正文与结构化数据"}
    else:
        s1 = {
            "key": "page_accessible",
            "label": "1. 页面可访问",
            "status": "passed" if latest_audit.page_accessible else "failed",
            "detail": latest_audit.page_access_detail or latest_audit.page_access_status,
        }
        s2 = {
            "key": "content_published",
            "label": "2. 内容已发布",
            "status": "passed" if latest_audit.content_published else "failed",
            "detail": (
                f"正文已上线 · JSON-LD {'通过' if latest_audit.jsonld_valid else '缺失/异常'} · llms.txt {latest_audit.llms_txt_status}"
                if latest_audit.content_published
                else "页面正文或本院标识尚未通过发布核验"
            ),
        }

    if not crawl_evidence or not crawl_evidence.get("has_logs"):
        s3 = {
            "key": "crawl_observed",
            "label": "3. 观察到抓取",
            "status": "not_connected",
            "detail": "暂未接入客户官网爬虫日志（可在「爬虫日志导入」接口上传 Nginx/CDN 日志后自动关联）",
        }
    else:
        total_req = int(crawl_evidence.get("total_requests") or 0)
        ok_req = int(crawl_evidence.get("ok_2xx_requests") or 0)
        err_req = int(crawl_evidence.get("error_requests") or 0)
        bots = [str(b) for b in (crawl_evidence.get("bots") or [])]
        win_start = str(crawl_evidence.get("window_start") or "")[:10]
        win_end = str(crawl_evidence.get("window_end") or "")[:10]
        win_label = f"{win_start}~{win_end}" if (win_start and win_end) else "所接入日志时间段"
        if ok_req > 0:
            s3 = {
                "key": "crawl_observed",
                "label": "3. 观察到抓取",
                "status": "passed",
                "detail": (
                    f"在所接入日志时间段（{win_label}）内，观察到该路径被 {'、'.join(bots[:4])} "
                    f"请求 {total_req} 次（2xx {ok_req} 次）；注：仅表示观察到爬虫请求，不等同于已收录"
                ),
            }
        elif err_req > 0:
            s3 = {
                "key": "crawl_observed",
                "label": "3. 观察到抓取",
                "status": "failed",
                "detail": (
                    f"在所接入日志时间段（{win_label}）内，{'、'.join(bots[:4])} 请求了该路径 {total_req} 次，"
                    f"但均为异常状态码（4xx/5xx {err_req} 次），请排查权限或路径配置"
                ),
            }
        else:
            s3 = {
                "key": "crawl_observed",
                "label": "3. 观察到抓取",
                "status": "not_observed",
                "detail": (
                    f"在所接入日志时间段（{win_label}）内未观察到该路径的爬虫请求"
                    "（也可能受 CDN 缓存命中、日志范围或爬虫 UA 变动影响）"
                ),
            }

    if not reprobe_batch_status:
        s4 = {
            "key": "citation_observed",
            "label": "4. 观察到引用",
            "status": "pending",
            "detail": "尚未发起发布后定向复测",
        }
    elif reprobe_batch_status in ("queued", "running", "cancelling"):
        s4 = {
            "key": "citation_observed",
            "label": "4. 观察到引用",
            "status": "running",
            "detail": "发布后定向复测执行中，完成后自动核验引用命中",
        }
    elif target_url_cited_count > 0:
        s4 = {
            "key": "citation_observed",
            "label": "4. 观察到引用",
            "status": "passed",
            "detail": f"复测中观察到目标 URL 被引用 {target_url_cited_count} 次（官网域名合计 {official_domain_cited_count} 次）",
        }
    elif official_domain_cited_count > 0:
        s4 = {
            "key": "citation_observed",
            "label": "4. 观察到引用",
            "status": "partial",
            "detail": f"复测中观察到本院官网域名被引用 {official_domain_cited_count} 次，但尚未精确命中本次发布 URL",
        }
    else:
        s4 = {
            "key": "citation_observed",
            "label": "4. 观察到引用",
            "status": "not_observed",
            "detail": "最近一次复测尚未观察到本次发布 URL 或官网域名引用",
        }

    return [s1, s2, s3, s4]
