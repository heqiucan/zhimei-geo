"""Observation parser with rank extraction, official/external citation split, and two-tier fact verification (A-line).

Design principles:
1. Layer 1 runs 100% locally at zero LLM cost: entity mentions, recommendation rank positions,
   official vs third-party citation classification, high-risk medical misstatement cues, and
   rule-based comparison against approved & unexpired authoritative facts.
2. Layer 2 (optional fast-tier LLM review) is ONLY invoked when Layer 1 detects a suspected
   conflict with approved facts, and gracefully falls back to Layer 1 on missing keys,
   quota limits, or upstream errors.
"""
from __future__ import annotations

from collections.abc import Callable
import re
from urllib.parse import urlparse

from backend.app.core.models import GeoProject

URL_PATTERN = re.compile(r"https?://[^\s\)\]>\"'，。；、]+")
CURRENT_ANALYSIS_VERSION = "rules_v2"
LEGACY_ANALYSIS_VERSION = "legacy_v1"

_CN_MAJOR_CITIES = (
    "北京", "上海", "广州", "深圳", "杭州", "南京", "苏州", "成都", "重庆", "武汉",
    "西安", "长沙", "郑州", "天津", "青岛", "宁波", "厦门", "福州", "济南", "合肥",
    "大连", "沈阳", "昆明", "哈尔滨", "佛山", "东莞", "无锡", "常州", "珠海", "三亚",
    "海口", "石家庄", "太原", "南昌", "贵阳", "南宁", "长春", "兰州", "乌鲁木齐",
    "温州", "泉州", "烟台", "徐州", "南通", "嘉兴", "绍兴", "金华", "台州",
)
_CLAUSE_SPLIT_RE = re.compile(r"(?:[。！？；;\n]+|但是|不过|然而|相反|(?<![不非])但)")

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

# Deterministic high-severity misstatement signals (Layer 1 P0 hard cues)
MISSTATEMENT_CUES = [
    "生活美容会所",
    "无医疗资质",
    "无执业资质",
    "无医疗执业",
    "非正规",
    "渠道医院",
    "暂无法确认",
    "不是正规医疗机构",
    "无官方授权",
    "非官方认证",
    "无正品授权",
    "黑诊所",
    "非法行医",
    "无证行医",
    "无证经营",
    "资质造假",
    "吊销执业",
    "假仪器",
    "山寨仪器",
    "套牌机构",
    "未查到广审",
    "无广审号",
]

# Negation prefixes immediately preceding a P0 cue that indicate clarification rather than accusation
_CUE_NEGATION_PREFIXES = (
    "并非",
    "不是",
    "不属于",
    "区别于",
    "不同于",
    "绝非",
    "不构成",
    "不存在",
    "并无",
    "绝无",
    "否认",
)


def _find_unnegated_cues(text: str, cues: list[str]) -> list[str]:
    """Return cues that appear in `text` without an immediate Chinese negation prefix."""
    if not text:
        return []
    hits: list[str] = []
    for cue in cues:
        cursor = 0
        found_positive = False
        while True:
            idx = text.find(cue, cursor)
            if idx == -1:
                break
            prefix = text[max(0, idx - 6) : idx].rstrip("：:、，, \t")
            negated = any(prefix.endswith(neg) for neg in _CUE_NEGATION_PREFIXES) or (
                not cue.startswith("非") and prefix.endswith("非")
            )
            if not negated:
                found_positive = True
                break
            cursor = idx + len(cue)
        if found_positive:
            hits.append(cue)
    return hits

# Negative disqualification cues that prevent treating a mention as a positive recommendation rank
NEGATIVE_RANK_CUES = (
    "不建议",
    "慎选",
    "谨慎选择",
    "避坑",
    "避雷",
    "拉黑",
    "生活美容会所",
    "无医疗资质",
    "无执业资质",
    "非正规",
    "不是正规",
    "暂无法确认",
    "黑诊所",
    "无证行医",
    "非法行医",
    "吊销",
    "假仪器",
    "山寨仪器",
)

# Softer conflict / negation triggers that warrant Layer 2 fast-model fact verification
SOFT_CONFLICT_CUES = (
    "质疑",
    "传闻",
    "非官方",
    "无授权",
    "未认证",
    "没有授权",
    "已离职",
    "非本院",
    "不具备",
    "无资格",
    "水货",
    "假货",
    "已停业",
    "已过期",
    "资质存疑",
    "虚假宣传",
    "冒用",
    "并非",
    "不属于",
    "没有医疗",
    "无行医",
    "未查到",
)

DEVICE_KEYWORDS = (
    "热玛吉",
    "超声炮",
    "超皮秒",
    "皮秒",
    "光子嫩肤",
    "黄金微针",
    "欧洲之星",
    "Fotona",
    "热拉提",
    "酷塑",
    "乔雅登",
    "瑞蓝",
    "保妥适",
    "吉适",
    "艾维岚",
    "伊妍仕",
    "濡白天使",
    "嗨体",
    "水光针",
)

CN_NUM_MAP = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}

CIRCLED_NUM_MAP = {
    "①": 1,
    "②": 2,
    "③": 3,
    "④": 4,
    "⑤": 5,
    "⑥": 6,
    "⑦": 7,
    "⑧": 8,
    "⑨": 9,
    "⑩": 10,
}

# Match structured list item starts on a line: "1.", "1、", "(1)", "①", "一、", "第1名", "Top 1", "### 2."
_NUMBERED_LINE_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:[-*•]\s*)?(?:"
    r"第\s*(?P<di>[1-9]\d?)\s*[名位条个]?(?:[：:、.\s]|$)"
    r"|(?P<arabic>[1-9]\d?)\s*[.、\)）]\s*"
    r"|[（(](?P<paren>[1-9]\d?)[）)]\s*"
    r"|Top\s*(?P<top>[1-9]\d?)\b\s*[:：、.\-]?\s*"
    r"|[（(]?(?P<cn>[一二三四五六七八九十])[）)]?[、.：:]\s*"
    r"|(?P<circled>[①②③④⑤⑥⑦⑧⑨⑩])\s*"
    r")",
    re.IGNORECASE,
)

# Inline circled numbers or discourse rank markers within a single paragraph
_INLINE_RANK_SPLIT_RE = re.compile(
    r"(?:(?P<circled>[①②③④⑤⑥⑦⑧⑨⑩])"
    r"|(?P<first>首先|第一[位名条]?[：:、，,\s]?)"
    r"|(?P<second>其次|第二[位名条]?[：:、，,\s]?)"
    r"|(?P<third>第三[位名条]?[：:、，,\s]?|再次[：:、，,\s]?)"
    r"|(?P<fourth>第四[位名条]?[：:、，,\s]?)"
    r"|(?P<fifth>第五[位名条]?[：:、，,\s]?))"
)

_BULLET_LINE_RE = re.compile(r"^\s*[-*•]\s+")

FactReviewerFn = Callable[[str, list[dict]], dict | None]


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


def _dedup_terms(terms: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in terms:
        t = (raw or "").strip()
        if t and t not in seen:
            seen.add(t)
            cleaned.append(t)
    # Match longer phrases first
    return sorted(cleaned, key=len, reverse=True)


def _split_clauses_with_spans(text: str) -> list[tuple[int, int, str]]:
    """Split Chinese text into clauses respecting sentence delimiters and contrast markers."""
    if not text:
        return []
    spans: list[tuple[int, int, str]] = []
    start = 0
    for m in _CLAUSE_SPLIT_RE.finditer(text):
        end = m.start()
        if end > start:
            spans.append((start, end, text[start:end]))
        start = m.end()
    if start < len(text):
        spans.append((start, len(text), text[start:]))
    return spans


def _enclosing_clause(clauses: list[tuple[int, int, str]], pos: int) -> tuple[int, int, str]:
    for c_start, c_end, c_text in clauses:
        if c_start <= pos < c_end:
            return c_start, c_end, c_text
    return 0, 0, ""


def _extract_cities(text: str) -> list[str]:
    return [c for c in _CN_MAJOR_CITIES if c in text]


def _normalize_city(raw: str | None) -> str:
    cleaned = (raw or "").strip()
    if cleaned.endswith("市") and len(cleaned) >= 3:
        return cleaned[:-1]
    return cleaned


def evaluate_brand_mentions(project: GeoProject, text: str) -> dict:
    """Clause-level brand recognition & homonym disambiguation with traceable evidence."""
    if not text:
        return {
            "mention_status": "not_mentioned",
            "mentioned": False,
            "mention_evidence": [],
            "matched_clauses": [],
            "matched_positions": [],
        }

    rules = getattr(project, "disambiguation_rules", None) or {}
    if not isinstance(rules, dict):
        rules = {}

    excluded_entities = _dedup_terms(
        [str(x) for x in (rules.get("excluded_entities") or []) if isinstance(x, str) and x.strip()]
    )
    require_city_for_ambiguous = bool(rules.get("require_city_match_for_ambiguous", False))
    city_scoped_map: dict[str, set[str]] = {}
    for entry in rules.get("city_scoped_aliases") or []:
        if isinstance(entry, dict) and entry.get("alias"):
            alias_str = str(entry["alias"]).strip()
            cities = {_normalize_city(str(c)) for c in (entry.get("cities") or []) if str(c).strip()}
            if alias_str and cities:
                city_scoped_map[alias_str] = cities

    project_city = _normalize_city(getattr(project, "city", ""))
    clinic_name = (getattr(project, "clinic_name", "") or "").strip()
    brand_terms = _dedup_terms(
        [
            project.brand_name,
            clinic_name,
            *(project.brand_aliases or []),
            *(project.doctor_names or []),
        ]
    )

    clauses = _split_clauses_with_spans(text)
    all_text_cities = set(_extract_cities(text))

    # Pre-locate excluded entity spans so a homonym like "杭州星悦" only excludes that exact span
    excluded_spans: list[tuple[int, int, str]] = []
    for ex in excluded_entities:
        cursor = 0
        while True:
            idx = text.find(ex, cursor)
            if idx == -1:
                break
            excluded_spans.append((idx, idx + len(ex), ex))
            cursor = idx + len(ex)

    # Locate candidate brand term occurrences (longest-first, non-overlapping spans)
    occupied: list[tuple[int, int]] = []
    raw_hits: list[tuple[int, int, str]] = []
    for term in brand_terms:
        cursor = 0
        while True:
            idx = text.find(term, cursor)
            if idx == -1:
                break
            end = idx + len(term)
            if not any(not (end <= s or idx >= e) for s, e in occupied):
                occupied.append((idx, end))
                raw_hits.append((idx, end, term))
            cursor = end
    raw_hits.sort(key=lambda item: item[0])

    evidence: list[dict] = []
    matched_clauses: list[str] = []
    matched_positions: list[int] = []

    for start, end, term in raw_hits:
        _cs, _ce, clause = _enclosing_clause(clauses, start)
        clause_excerpt = clause.strip()[:160]

        # 1. Explicit excluded homonym overlap (only excludes this occurrence, not the whole text)
        hit_excluded = next(
            (ex_label for ex_s, ex_e, ex_label in excluded_spans if not (end <= ex_s or start >= ex_e)),
            None,
        )
        if hit_excluded is not None:
            evidence.append(
                {
                    "term": term,
                    "start": start,
                    "end": end,
                    "clause": clause_excerpt,
                    "status": "excluded",
                    "reason": f"命中已配置的同名异体排除实体「{hit_excluded}」",
                }
            )
            continue

        # 2. City-scoped alias / cross-city homonym check (clause-local!)
        clause_cities = set(_extract_cities(clause))
        allowed_cities = city_scoped_map.get(term)
        is_full_clinic_with_city = bool(
            clinic_name and term == clinic_name and project_city and project_city in clinic_name
        )

        if allowed_cities:
            other_cities = sorted(c for c in clause_cities if c not in allowed_cities)
            if other_cities:
                evidence.append(
                    {
                        "term": term,
                        "start": start,
                        "end": end,
                        "clause": clause_excerpt,
                        "status": "excluded",
                        "reason": f"分句指向异城（{'、'.join(other_cities)}），与别名「{term}」限定城市不符",
                    }
                )
                continue
            if not (clause_cities & allowed_cities) and not (all_text_cities & allowed_cities):
                evidence.append(
                    {
                        "term": term,
                        "start": start,
                        "end": end,
                        "clause": clause_excerpt,
                        "status": "ambiguous",
                        "reason": f"别名「{term}」限定城市（{'/'.join(sorted(allowed_cities))}），但上下文未出现限定城市，待人工确认",
                    }
                )
                continue

        if project_city and not is_full_clinic_with_city:
            other_cities = sorted(c for c in clause_cities if c != project_city)
            if other_cities and project_city not in clause_cities:
                evidence.append(
                    {
                        "term": term,
                        "start": start,
                        "end": end,
                        "clause": clause_excerpt,
                        "status": "ambiguous",
                        "reason": f"所在分句出现异城（{'、'.join(other_cities)}）且未标明本院城市「{project_city}」，疑似同名异地机构，待人工确认",
                    }
                )
                continue
            if (
                require_city_for_ambiguous
                and term != clinic_name
                and project_city not in term
                and project_city not in clause_cities
                and project_city not in all_text_cities
            ):
                evidence.append(
                    {
                        "term": term,
                        "start": start,
                        "end": end,
                        "clause": clause_excerpt,
                        "status": "ambiguous",
                        "reason": f"仅命中简称「{term}」且全文缺少城市「{project_city}」限定，待人工确认",
                    }
                )
                continue

        # 3. Confirmed brand mention
        evidence.append(
            {
                "term": term,
                "start": start,
                "end": end,
                "clause": clause_excerpt,
                "status": "matched",
                "reason": f"确认命中本院标识「{term}」",
            }
        )
        matched_positions.append(start)
        if clause and clause not in matched_clauses:
            matched_clauses.append(clause)

    if matched_positions:
        mention_status = "matched"
        mentioned = True
    elif any(ev["status"] == "ambiguous" for ev in evidence):
        mention_status = "ambiguous"
        mentioned = False
    elif any(ev["status"] == "excluded" for ev in evidence):
        mention_status = "excluded"
        mentioned = False
    else:
        mention_status = "not_mentioned"
        mentioned = False

    return {
        "mention_status": mention_status,
        "mentioned": mentioned,
        "mention_evidence": evidence,
        "matched_clauses": matched_clauses,
        "matched_positions": matched_positions,
    }


def _is_negative_context(text: str, pos: int, term_len: int) -> bool:
    """Return True if the mention sits inside a strong negative/disqualification clause."""
    # Bound window to the enclosing clause (respecting sentence punctuation AND contrast conjunctions)
    clauses = _split_clauses_with_spans(text)
    _cs, _ce, clause = _enclosing_clause(clauses, pos)
    if not clause:
        left_bound = max(0, pos - 32)
        right_bound = min(len(text), pos + term_len + 42)
        clause = text[left_bound:right_bound]
    return any(cue in clause for cue in NEGATIVE_RANK_CUES)


def _find_positive_positions(text: str, terms: list[str]) -> list[int]:
    positions: list[int] = []
    for term in terms:
        start = 0
        while True:
            idx = text.find(term, start)
            if idx == -1:
                break
            if not _is_negative_context(text, idx, len(term)):
                positions.append(idx)
            start = idx + len(term)
    return sorted(set(positions))


def _extract_numbered_rank(match: re.Match[str]) -> int | None:
    for group in ("di", "arabic", "paren", "top"):
        val = match.group(group)
        if val:
            return int(val)
    cn = match.group("cn")
    if cn and cn in CN_NUM_MAP:
        return CN_NUM_MAP[cn]
    circled = match.group("circled")
    if circled and circled in CIRCLED_NUM_MAP:
        return CIRCLED_NUM_MAP[circled]
    return None


def _build_structured_blocks(text: str) -> list[tuple[int, str]]:
    """Extract (rank_index, block_text) pairs from numbered lists, bullets, or inline markers."""
    lines = text.splitlines()
    numbered_blocks: list[tuple[int, list[str]]] = []
    for line in lines:
        stripped = line.strip()
        m = _NUMBERED_LINE_RE.match(line)
        if m:
            rank = _extract_numbered_rank(m)
            if rank is not None and 1 <= rank <= 30:
                numbered_blocks.append((rank, [stripped]))
                continue
        if numbered_blocks:
            if not stripped:
                # Blank line ends the current list block unless next line starts a new item
                numbered_blocks[-1][1].append("")
            else:
                numbered_blocks[-1][1].append(stripped)

    if len(numbered_blocks) >= 2:
        # Clean trailing empty lines from each multi-line numbered block
        return [(r, "\n".join(part for part in parts if part).strip()) for r, parts in numbered_blocks]

    # Strategy 1b: inline circled numbers or discourse markers ("首先...其次...第三...")
    inline_matches = list(_INLINE_RANK_SPLIT_RE.finditer(text))
    if len(inline_matches) >= 2:
        blocks: list[tuple[int, str]] = []
        for idx, m in enumerate(inline_matches):
            end = inline_matches[idx + 1].start() if idx + 1 < len(inline_matches) else len(text)
            seg = text[m.start() : end].strip()
            if m.group("circled"):
                rank = CIRCLED_NUM_MAP[m.group("circled")]
            elif m.group("first"):
                rank = 1
            elif m.group("second"):
                rank = 2
            elif m.group("third"):
                rank = 3
            elif m.group("fourth"):
                rank = 4
            elif m.group("fifth"):
                rank = 5
            else:
                rank = idx + 1
            blocks.append((rank, seg))
        return blocks

    # Strategy 1c: unordered markdown bullets ("- 机构A：...")
    bullet_lines = [line.strip() for line in lines if _BULLET_LINE_RE.match(line)]
    if len(bullet_lines) >= 2:
        return [(idx + 1, b) for idx, b in enumerate(bullet_lines)]

    return []


def extract_entity_ranks(
    *,
    text: str,
    brand_terms: list[str],
    competitors: list[str],
) -> tuple[int | None, dict[str, int]]:
    """Extract recommendation rank positions for the brand and each configured competitor.

    Returns (brand_rank, competitor_ranks) where 1 means top/first pick.
    Entities appearing only inside negative/disqualification clauses receive no rank.
    """
    if not text:
        return None, {}

    self_terms = _dedup_terms(brand_terms)
    comp_list = _dedup_terms(competitors)

    entity_terms: dict[str, list[str]] = {"__SELF__": self_terms}
    for comp in comp_list:
        entity_terms[comp] = [comp]

    # 1. Try structured list / discourse markers first
    blocks = _build_structured_blocks(text)
    if blocks:
        assigned: dict[str, int] = {}
        for rank_idx, block_text in blocks:
            for key, terms in entity_terms.items():
                if not terms:
                    continue
                if _find_positive_positions(block_text, terms):
                    prev = assigned.get(key)
                    if prev is None or rank_idx < prev:
                        assigned[key] = rank_idx
        if assigned:
            brand_rank = assigned.pop("__SELF__", None)
            return brand_rank, assigned

    # 2. Fallback: order of earliest positive mention across paragraphs/sentences
    first_pos: list[tuple[int, str]] = []
    for key, terms in entity_terms.items():
        if not terms:
            continue
        positions = _find_positive_positions(text, terms)
        if positions:
            first_pos.append((positions[0], key))

    if not first_pos:
        return None, {}

    first_pos.sort(key=lambda item: item[0])
    assigned_fallback: dict[str, int] = {}
    for idx, (_pos, key) in enumerate(first_pos, start=1):
        assigned_fallback[key] = idx

    brand_rank = assigned_fallback.pop("__SELF__", None)
    return brand_rank, assigned_fallback


def _normalize_approved_facts(
    approved_facts: list[dict] | None,
    approved_fact_texts: list[str] | list[dict] | None,
) -> list[dict]:
    normalized: list[dict] = []
    raw_items: list[dict | str] = []
    if approved_facts:
        raw_items.extend(approved_facts)
    elif approved_fact_texts:
        raw_items.extend(approved_fact_texts)

    for idx, item in enumerate(raw_items):
        if isinstance(item, dict):
            normalized.append(
                {
                    "source_id": str(item.get("source_id") or item.get("id") or f"fact_{idx + 1}"),
                    "version_id": str(item.get("version_id") or ""),
                    "version": int(item.get("version") or 1),
                    "title": str(item.get("title") or "").strip(),
                    "category": str(item.get("category") or "").strip(),
                    "content_text": str(item.get("content_text") or item.get("text") or "").strip(),
                    "approval_number": str(item.get("approval_number") or "").strip(),
                }
            )
        elif isinstance(item, str) and item.strip():
            normalized.append(
                {
                    "source_id": f"fact_{idx + 1}",
                    "version_id": "",
                    "version": 1,
                    "title": "",
                    "category": "",
                    "content_text": item.strip(),
                    "approval_number": "",
                }
            )
    return normalized


def _screen_against_approved_facts(
    *,
    project: GeoProject,
    text: str,
    mentioned: bool,
    hit_cues: list[str],
    facts: list[dict],
) -> dict:
    """Layer 1 zero-cost rule comparison against approved & unexpired project facts."""
    matched_ids: list[str] = []
    conflict_ids: list[str] = []
    suspected_ids: list[str] = []
    conflict_reasons: list[str] = []
    aligned_ids: list[str] = []

    if not mentioned or not facts:
        return {
            "matched_fact_ids": [],
            "conflict_fact_ids": [],
            "suspected_fact_ids": [],
            "aligned_fact_ids": [],
            "rule_conflict_reasons": [],
            "needs_llm_review": False,
        }

    has_soft_cue = any(cue in text for cue in SOFT_CONFLICT_CUES)
    has_qual_neg = any(
        cue in text
        for cue in ("生活美容", "无医疗资质", "无执业", "非正规", "不是正规", "暂无法确认", "未查到广审", "无广审号", "黑诊所", "吊销")
    )
    has_auth_neg = any(
        cue in text
        for cue in ("无官方授权", "非官方认证", "无正品授权", "无授权", "没有授权", "假仪器", "山寨仪器", "假货", "水货")
    )
    has_doc_neg = any(
        cue in text
        for cue in ("已离职", "非本院", "无行医", "无执业资格", "无资格", "冒充", "不属于")
    )

    for fact in facts:
        sid = fact["source_id"]
        blob = f"{fact['title']} {fact['category']} {fact['content_text']} {fact['approval_number']}"
        category = fact["category"]
        approval = fact["approval_number"]

        is_conflict = False
        is_suspected = False
        is_aligned = False

        # 1. Approval number & clinic qualification checks
        if approval and approval in text:
            is_aligned = True
        if (
            "资质" in category
            or "广审" in category
            or approval
            or any(k in blob for k in ("医疗机构执业许可证", "卫健委", "广审号"))
        ):
            if has_qual_neg:
                is_conflict = True
                conflict_reasons.append(
                    f"与已审核事实「{fact['title'] or sid}」冲突：本院已登记正规医疗/广审资质，但回答含资质否定表述。"
                )
            elif any(k in text for k in ("卫健委", "执业许可", "正规医疗", "四维验真", "广审")):
                is_aligned = True

        # 2. Authorized medical devices / pharmaceuticals checks
        fact_devices = [dev for dev in DEVICE_KEYWORDS if dev in blob]
        if fact_devices or "仪器" in category or "药械" in category:
            overlapping_devices = [dev for dev in fact_devices if dev in text]
            if overlapping_devices and has_auth_neg:
                is_conflict = True
                conflict_reasons.append(
                    f"与已审核事实「{fact['title'] or sid}」冲突：本院已获{'/'.join(overlapping_devices)}官方授权，但回答否认授权或质疑真伪。"
                )
            elif overlapping_devices and any(k in text for k in ("官方授权", "正品", "认证机构", "验真")):
                is_aligned = True
            elif overlapping_devices and has_soft_cue:
                is_suspected = True

        # 3. Doctor credential checks
        fact_doctors = [doc for doc in (project.doctor_names or []) if doc and doc in blob]
        if fact_doctors or "医生" in category:
            mentioned_docs = [doc for doc in fact_doctors if doc in text]
            if mentioned_docs:
                # Check if doctor is falsely attributed to a competitor or denied practice right
                comp_near = any(c in text for c in (project.competitors or []) if c)
                if has_doc_neg:
                    is_conflict = True
                    conflict_reasons.append(
                        f"与已审核医生档案「{fact['title'] or sid}」冲突：回答对{'/'.join(mentioned_docs)}执业状态或资格存在误述。"
                    )
                elif has_soft_cue or comp_near:
                    is_suspected = True
                else:
                    is_aligned = True

        # 4. General topic overlap + soft conflict cues (e.g., price / boundary / contraindication disputes)
        if not is_conflict and not is_suspected and has_soft_cue:
            # Check if title tokens (2+ chars) overlap with answer text
            title_tokens = [tok for tok in re.split(r"[\s·、，,：:（）()\-/]+", fact["title"]) if len(tok) >= 2]
            if any(tok in text for tok in title_tokens):
                is_suspected = True

        if is_conflict:
            conflict_ids.append(sid)
            matched_ids.append(sid)
        elif is_suspected:
            suspected_ids.append(sid)
            matched_ids.append(sid)
        elif is_aligned:
            aligned_ids.append(sid)
            matched_ids.append(sid)

    # Also trigger LLM review when soft conflict cues exist alongside facts even if keyword overlap was partial
    needs_llm_review = bool(suspected_ids or (has_soft_cue and not hit_cues and facts))
    return {
        "matched_fact_ids": list(dict.fromkeys(matched_ids)),
        "conflict_fact_ids": list(dict.fromkeys(conflict_ids)),
        "suspected_fact_ids": list(dict.fromkeys(suspected_ids)),
        "aligned_fact_ids": list(dict.fromkeys(aligned_ids)),
        "rule_conflict_reasons": conflict_reasons,
        "needs_llm_review": needs_llm_review,
    }


def analyze_answer(
    *,
    project: GeoProject,
    answer_text: str,
    explicit_citations: list[str] | None = None,
    approved_fact_texts: list[str] | list[dict] | None = None,
    approved_facts: list[dict] | None = None,
    llm_reviewer: FactReviewerFn | None = None,
) -> dict:
    text = answer_text or ""
    disamb = evaluate_brand_mentions(project, text)
    mention_status: str = disamb["mention_status"]
    mentioned: bool = disamb["mentioned"]
    mention_evidence: list[dict] = disamb["mention_evidence"]
    matched_clauses: list[str] = disamb["matched_clauses"]

    matched_terms = list(
        dict.fromkeys(ev["term"] for ev in mention_evidence if ev.get("status") == "matched" and ev.get("term"))
    )
    competitors_found = [c for c in (project.competitors or []) if c and c in text]

    # Only extract brand rank from confirmed matched brand terms (never from excluded/ambiguous homonyms)
    brand_rank, competitor_ranks = extract_entity_ranks(
        text=text,
        brand_terms=matched_terms if mentioned else [],
        competitors=list(project.competitors or []),
    )

    # Separate native provider search citations vs inline URLs self-written in model text (P0-10)
    explicit_clean = [u.strip() for u in (explicit_citations or []) if u and u.strip()]
    explicit_set = set(explicit_clean)
    inline_clean = [u.strip() for u in URL_PATTERN.findall(text) if u and u.strip()]
    raw_urls = list(dict.fromkeys([*explicit_clean, *inline_clean]))
    citations: list[dict] = []
    for u in raw_urls:
        item = classify_domain(u, project.official_domains or [])
        item["source_type"] = "provider_native" if u in explicit_set else "inline_text"
        citations.append(item)

    cited = len(citations) > 0
    official_cited = any(c["is_official"] for c in citations)
    third_party_cited = any(not c["is_official"] for c in citations)
    provider_cited = any(c["source_type"] == "provider_native" for c in citations)
    inline_url_cited = any(c["source_type"] == "inline_text" for c in citations)

    # Scope Layer-1 P0 hard cues to confirmed brand clauses (prevents competitor-negative bleed, P1-11)
    # and skip clarified/negated phrases such as "并非生活美容会所"
    brand_scoped_text = "\n".join(matched_clauses) if matched_clauses else ""
    hit_cues = _find_unnegated_cues(brand_scoped_text, MISSTATEMENT_CUES)
    facts = _normalize_approved_facts(approved_facts, approved_fact_texts)
    fact_screen = _screen_against_approved_facts(
        project=project,
        text=brand_scoped_text or text,
        mentioned=mentioned,
        hit_cues=hit_cues,
        facts=facts,
    )

    matched_fact_ids = list(fact_screen["matched_fact_ids"])
    conflict_fact_ids = list(fact_screen["conflict_fact_ids"])
    rule_conflict_reasons = list(fact_screen["rule_conflict_reasons"])

    # Layer 2: Optional fast-model review ONLY when Layer 1 flags suspected fact conflict
    model_reviewed = False
    model_verdict: dict | None = None
    fallback_reason = ""
    if mentioned and facts and llm_reviewer is not None and fact_screen["needs_llm_review"]:
        candidate_id_set = set(fact_screen["suspected_fact_ids"] or fact_screen["conflict_fact_ids"])
        candidate_facts = [f for f in facts if not candidate_id_set or f["source_id"] in candidate_id_set][:8]
        try:
            verdict = llm_reviewer(text, candidate_facts)
            if isinstance(verdict, dict) and "has_conflict" in verdict:
                model_reviewed = True
                model_verdict = verdict
                valid_fact_id_set = {f["source_id"] for f in facts}
                llm_cids = [
                    str(fid)
                    for fid in (verdict.get("conflicting_fact_ids") or [])
                    if str(fid) in valid_fact_id_set
                ]
                if verdict.get("has_conflict"):
                    for fid in llm_cids:
                        if fid not in conflict_fact_ids:
                            conflict_fact_ids.append(fid)
                        if fid not in matched_fact_ids:
                            matched_fact_ids.append(fid)
            else:
                fallback_reason = "llm_reviewer_empty_or_invalid"
        except Exception as exc:
            fallback_reason = f"llm_reviewer_error:{type(exc).__name__}"

    # Final risk & misstatement synthesis
    model_confirmed_p0 = bool(
        model_reviewed
        and model_verdict
        and model_verdict.get("has_conflict")
        and str(model_verdict.get("severity") or "p0").lower() == "p0"
    )
    model_confirmed_p1 = bool(
        model_reviewed
        and model_verdict
        and model_verdict.get("has_conflict")
        and str(model_verdict.get("severity") or "").lower() == "p1"
    )

    inaccurate_flag = bool(mentioned and (hit_cues or conflict_fact_ids or model_confirmed_p0))
    if inaccurate_flag:
        risk_level = "p0"
        sentiment = "negative"
        if model_confirmed_p0 and str(model_verdict.get("reason") or "").strip():
            reason = f"权威事实冲突（模型复核确认 P0）：{str(model_verdict['reason']).strip()}"
        elif rule_conflict_reasons:
            reason = rule_conflict_reasons[0]
        else:
            reason = f"疑似高危误述/资质混淆：回答包含风险表述（{'、'.join(hit_cues)}），请对照已审核资质核验。"
    elif model_confirmed_p1:
        risk_level = "p1"
        sentiment = "neutral"
        reason = f"疑似表述偏差（模型复核 P1）：{str((model_verdict or {}).get('reason') or '请核对已审核事实表述。').strip()}"
    elif mention_status == "ambiguous":
        risk_level = "p1"
        reason = "同名待确认：回答出现疑似异城/简称同名提及，需人工确认是否属于本院。"
        sentiment = "neutral"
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

    fact_check_detail = {
        "approved_fact_count": len(facts),
        "matched_fact_ids": matched_fact_ids,
        "conflict_fact_ids": conflict_fact_ids,
        "aligned_fact_ids": fact_screen["aligned_fact_ids"],
        "model_reviewed": model_reviewed,
        "model_verdict": model_verdict,
        "fallback_reason": fallback_reason,
    }

    return {
        "analysis_version": CURRENT_ANALYSIS_VERSION,
        "mention_status": mention_status,
        "mentioned": mentioned,
        "mention_evidence": mention_evidence,
        "cited": cited,
        "official_cited": official_cited,
        "third_party_cited": third_party_cited,
        "provider_cited": provider_cited,
        "inline_url_cited": inline_url_cited,
        "citations": citations,
        "brand_rank": brand_rank,
        "competitors_found": competitors_found,
        "competitor_ranks": competitor_ranks,
        "matched_fact_ids": matched_fact_ids,
        "sentiment": sentiment,
        "risk_level": risk_level,
        "inaccurate_flag": inaccurate_flag,
        "inaccurate_reason": reason,
        "fact_check": fact_check_detail,
    }
