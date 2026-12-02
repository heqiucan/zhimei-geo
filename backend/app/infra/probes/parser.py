"""Deterministic zero-cost observation parser (A-line owned).

Extracts brand/doctor/competitor mentions, citation URLs & domain categories
(for AI Citation Source Map), and P0 medical misstatement risk signals locally
without spending LLM tokens.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from backend.app.core.models import GeoProject

URL_PATTERN = re.compile(r"https?://[^\s\)\]>\"'，。；、]+")

DOMAIN_CHANNELS: list[tuple[str, str]] = [
    ("zhihu.com", "知乎问答"),
    ("mp.weixin.qq.com", "微信公众号"),
    ("weixin.qq.com", "微信生态"),
    ("toutiao.com", "头条/抖音生态"),
    ("douyin.com", "抖音生态"),
    ("xiaohongshu.com", "小红书"),
    ("soyoung.com", "新氧垂类"),
    ("gengmei.com", "更美垂类"),
    ("dianping.com", "大众点评"),
    ("meituan.com", "美团医美"),
    ("baidu.com", "百度生态"),
]

MISSTATEMENT_CUES = [
    "生活美容会所",
    "无医疗资质",
    "非正规",
    "渠道医院",
    "暂无法确认",
    "不是正规医疗机构",
    "无官方授权",
]


def classify_domain(url: str, official_domains: list[str]) -> dict:
    parsed = urlparse(url)
    host = (parsed.netloc or "").lower().removeprefix("www.")
    clean_officials = [d.lower().removeprefix("www.") for d in official_domains if d]
    is_official = any(host == d or host.endswith(f".{d}") for d in clean_officials)
    if is_official:
        channel_label = "机构官网"
    else:
        channel_label = next(
            (label for suffix, label in DOMAIN_CHANNELS if host == suffix or host.endswith(f".{suffix}")),
            "其他外部网站",
        )
    return {
        "domain": host or "unknown",
        "channel_label": channel_label,
        "url": url,
        "is_official": is_official,
    }


def analyze_answer(
    *,
    project: GeoProject,
    answer_text: str,
    explicit_citations: list[str] | None = None,
    approved_fact_texts: list[str] | None = None,
) -> dict:
    text = answer_text or ""
    brand_terms = [
        project.brand_name,
        project.clinic_name,
        *(project.brand_aliases or []),
        *(project.doctor_names or []),
    ]
    mentioned = any(term and term in text for term in brand_terms)
    competitors_found = [c for c in (project.competitors or []) if c and c in text]

    raw_urls = list(dict.fromkeys([*(explicit_citations or []), *URL_PATTERN.findall(text)]))
    citations = [classify_domain(u.strip(), project.official_domains or []) for u in raw_urls if u.strip()]
    cited = len(citations) > 0

    hit_cues = [cue for cue in MISSTATEMENT_CUES if cue in text]
    inaccurate_flag = bool(mentioned and hit_cues)
    if inaccurate_flag:
        risk_level = "p0"
        reason = f"疑似高危误述/资质混淆：回答包含风险表述（{'、'.join(hit_cues)}），请对照已审核资质核验。"
        sentiment = "negative"
    elif not mentioned:
        risk_level = "p1"
        reason = "覆盖缺口：当前回答未提及目标品牌或院区。"
        sentiment = "neutral"
    elif not cited:
        risk_level = "p1"
        reason = "无引用信号：已提及品牌，但未附带可核验来源链接。"
        sentiment = "neutral"
    else:
        risk_level = "none"
        reason = ""
        sentiment = "positive"

    _ = approved_fact_texts  # Reserved for deeper semantic conflict checks in Sprint 2
    return {
        "mentioned": mentioned,
        "cited": cited,
        "citations": citations,
        "competitors_found": competitors_found,
        "sentiment": sentiment,
        "risk_level": risk_level,
        "inaccurate_flag": inaccurate_flag,
        "inaccurate_reason": reason,
    }
