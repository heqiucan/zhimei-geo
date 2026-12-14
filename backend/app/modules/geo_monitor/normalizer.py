"""Deterministic question normalizer, classifier, stemmer & cluster helper (A-line).

Pure-Python module with zero database dependency so it can be shared identically by:
- Alembic 0004 backfill migration
- CSV/XLSX/manual/fanout unified intake triage
- Existing question bank health checks & clustering
"""
from __future__ import annotations

import re
from dataclasses import dataclass

KNOWN_CITIES: tuple[str, ...] = (
    "上海", "北京", "广州", "深圳", "武汉", "南京", "成都", "杭州", "重庆",
    "西安", "苏州", "长沙", "郑州", "天津", "青岛", "厦门", "宁波", "合肥", "济南",
    "沈阳", "大连", "福州", "昆明", "哈尔滨", "长春", "太原", "石家庄", "无锡", "佛山",
    "东莞", "珠海", "温州", "泉州", "南宁", "贵阳", "南昌", "兰州", "常州", "南通",
    "徐州", "烟台", "扬州", "嘉兴", "绍兴", "金华", "台州", "惠州", "中山", "江门",
    "绵阳", "宜宾", "德阳", "海口", "三亚", "呼和浩特", "乌鲁木齐", "银川", "西宁",
)

PROVINCE_TO_CITIES: dict[str, tuple[str, ...]] = {
    "四川": ("成都", "绵阳", "宜宾", "德阳"),
    "广东": ("广州", "深圳", "佛山", "东莞", "珠海", "惠州", "中山", "江门"),
    "江苏": ("南京", "苏州", "无锡", "常州", "南通", "徐州", "扬州"),
    "浙江": ("杭州", "宁波", "温州", "嘉兴", "绍兴", "金华", "台州"),
    "湖北": ("武汉",),
    "湖南": ("长沙",),
    "河南": ("郑州",),
    "山东": ("青岛", "济南", "烟台"),
    "福建": ("厦门", "福州", "泉州"),
    "安徽": ("合肥",),
    "陕西": ("西安",),
    "辽宁": ("沈阳", "大连"),
    "海南": ("海口", "三亚"),
}

FOREIGN_LOCATIONS: tuple[str, ...] = ("日本", "韩国", "泰国", "新加坡", "台湾", "香港")
# Patterns where a country/region word describes style/origin of a product rather than location
FOREIGN_STYLE_ALLOW_RE = re.compile(
    r"(韩式|日式|台式|港式|韩国进口|日本进口|韩国玻尿酸|韩国水光|韩国肉毒|韩国假体|韩国微针)"
)

SERVICE_LINE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("眼部整形", ("双眼皮", "眼袋", "开眼角", "提眉", "卧蚕", "美眼", "眼综合", "眼修复", "上睑", "肿眼泡")),
    ("鼻部整形", ("隆鼻", "鼻综合", "鼻修复", "鼻翼", "鼻尖", "鼻头", "垫鼻", "肋骨鼻", "膨体", "鼻基底")),
    ("胸部整形", ("丰胸", "隆胸", "假体胸", "胸下垂", "缩胸", "乳头", "乳房", "傲诺拉", "曼托")),
    ("吸脂塑形", ("吸脂", "抽脂", "溶脂", "腰腹", "大腿", "马甲线", "塑形", "自体脂肪", "酷塑", "冷冻减脂", "瘦身")),
    ("注射微整", ("玻尿酸", "除皱针", "瘦脸针", "肉毒", "水光针", "填充", "胶原蛋白", "精灵耳", "童颜针", "少女针", "嗨体", "熊猫针", "泪沟", "法令纹")),
    ("光电抗衰祛斑", ("热玛吉", "超声炮", "皮秒", "光子嫩肤", "光子", "祛斑", "激光", "点阵", "抗衰", "拉皮", "热拉提", "黄金微针", "脱毛", "祛痘", "面部提升", "除皱", "收缩毛孔", "黑眼圈")),
    ("私密抗衰", ("私密", "阴道紧缩", "盆底", "缩阴")),
    ("口腔美容", ("种植牙", "正畸", "牙齿矫正", "贴面", "隐适美", "烤瓷牙", "美白牙")),
    ("毛发种植", ("植发", "发际线", "生发", "毛囊")),
)

# Common domestic medical-aesthetics chain brands for competitor query detection
COMMON_COMPETITOR_BRANDS: tuple[str, ...] = (
    "美莱", "艺星", "华美", "紫馨", "铜雀台", "米兰柏羽", "曙光", "伊美尔",
    "薇琳", "美贝尔", "鹏爱", "联合丽格", "丽格", "朗姿", "晶肤", "韩妃",
    "格莱美", "连天美", "娇点", "军大", "西区医院", "华西", "八大处", "九院",
)

HEADER_NOISE: set[str] = {
    "问题", "问题文本", "题目", "关键词", "搜索词", "高搜索词", "高搜索", "热搜词",
    "检索词", "核心词", "长尾词", "行业词", "品牌词", "竞品词", "意图", "意图分类",
    "优先级", "城市", "序号", "编号", "品项", "分类", "备注", "合计", "总计", "小计",
    "示例", "样例", "模板", "说明", "目录",
    "question", "questions", "keyword", "keywords", "intent", "priority", "city", "id", "tag", "note",
}

NOISE_EXACT_PATTERNS = re.compile(
    r"^(高搜索词?|热门?搜索词?|关键词列表|搜索词表|词表|表头|测试问题?\d*|demo\d*|sheet\d*)$",
    re.IGNORECASE,
)

QUESTION_CUES: tuple[str, ...] = (
    "多少", "哪家", "哪里", "哪个", "怎么", "如何", "好还是", "区别", "正规", "靠谱",
    "吗", "？", "?", "费用", "价格", "多少钱", "值得", "推荐", "多久", "危害", "副作用", "避坑",
)

# Ordered longest-first synonym replacements for canonical stem building
_STEM_SYNONYMS: tuple[tuple[str, str], ...] = (
    ("价格表", "价格"),
    ("价目表", "价格"),
    ("收费标准", "价格"),
    ("一般费用", "价格"),
    ("费用一般", "价格"),
    ("大概多少钱", "价格"),
    ("大约多少钱", "价格"),
    ("一般多少钱", "价格"),
    ("需要多少钱", "价格"),
    ("要多少钱", "价格"),
    ("花多少钱", "价格"),
    ("一次多少钱", "价格"),
    ("多少钱一次", "价格"),
    ("多少钱一针", "价格"),
    ("多少钱", "价格"),
    ("费用", "价格"),
    ("价钱", "价格"),
    ("花费", "价格"),
    ("收费", "价格"),
    ("贵不贵", "价格"),
    ("比较好的医院", "医院"),
    ("最好的医院", "医院"),
    ("正规的医院", "医院"),
    ("医疗美容医院", "医院"),
    ("美容整形医院", "医院"),
    ("整形美容医院", "医院"),
    ("整形医院", "医院"),
    ("美容医院", "医院"),
    ("正规医院", "医院"),
    ("医美机构", "医院"),
    ("整形机构", "医院"),
    ("医院哪家好", "医院"),
    ("哪家医院好", "医院"),
    ("医院推荐", "医院"),
    ("哪家正规", "医院"),
    ("哪家靠谱", "医院"),
    ("哪家好", "医院"),
    ("机构", "医院"),
    ("好还是", "对比"),
    ("哪个好", "对比"),
    ("哪种好", "对比"),
    ("哪一种好", "对比"),
    ("有什么区别", "对比"),
    ("区别是什么", "对比"),
    ("区别", "对比"),
    ("还是", "对比"),
    ("抽脂", "吸脂"),
    ("切割双眼皮", "双眼皮"),
    ("开双眼皮", "双眼皮"),
    ("割双眼皮", "双眼皮"),
    ("做双眼皮", "双眼皮"),
    ("切双眼皮", "双眼皮"),
    ("隆胸", "丰胸"),
    ("垫鼻子", "隆鼻"),
    ("垫鼻", "隆鼻"),
    ("做鼻子", "隆鼻"),
    ("注射除皱针", "除皱针"),
    ("打除皱针", "除皱针"),
    ("打水光针", "水光针"),
    ("打针丰胸", "注射丰胸"),
    ("皮秒激光祛斑", "皮秒祛斑"),
    ("激光祛斑", "祛斑"),
    ("做热玛吉", "热玛吉"),
    ("做超声炮", "超声炮"),
    ("瘦身减肥", "减肥"),
    ("吸脂减肥", "吸脂"),
    ("吸脂瘦身", "吸脂"),
)

_STEM_FILLERS: tuple[str, ...] = (
    "一般", "大概", "大约", "差不多", "左右", "请问", "想问", "一下", "一次", "一针",
    "需要", "通常", "到底", "究竟", "直接", "比较", "可以", "能够", "怎么", "如何",
    "的", "了", "吗", "呢", "呀", "啊", "吧", "么", "是", "在", "去", "做", "打", "割", "要", "和", "跟", "与", "好",
)

_STEM_ASPECT_TAGS: tuple[str, ...] = ("价格", "医院", "对比", "正规", "副作用", "危害", "恢复期", "维持多久")


@dataclass(frozen=True)
class QuestionAnalysis:
    normalized_stem: str
    service_line: str
    intent: str
    priority: str
    query_type: str  # generic | brand | competitor | cross_city | noise
    detected_city: str
    cross_city_name: str
    matched_brand_or_competitor: str
    is_short_seo: bool
    rewrite_suggestion: str
    cluster_label: str


def clean_question_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def normalize_city_name(city: str) -> str:
    c = (city or "").strip()
    for suffix in ("特别行政区", "自治区", "市", "省"):
        if len(c) > 2 and c.endswith(suffix):
            c = c[: -len(suffix)]
    return c


def detect_service_line(text: str, custom_service_lines: list[str] | None = None) -> str:
    if custom_service_lines:
        for custom in custom_service_lines:
            c = custom.strip()
            if c and len(c) >= 2 and c in text:
                return c
    for line_name, keywords in SERVICE_LINE_RULES:
        if any(kw in text for kw in keywords):
            return line_name
    return "综合医美"


def detect_intent_and_priority(text: str) -> tuple[str, str]:
    if re.search(r"\d+\s*元|靠谱|骗局|副作用|失败|后遗症|假货|避坑|危害", text):
        return "避坑与低价风险", "high"
    if any(k in text for k in ("好还是", "区别", "对比", "哪个好", "哪种好", "还是")):
        return "术式客观对比", "high"
    if any(k in text for k in ("正规", "资质", "验真", "授权", "执业")):
        return "资质核验", "high"
    if any(k in text for k in ("医院", "机构", "哪家", "推荐", "医生")):
        return "品类与城市找院", "high"
    if any(k in text for k in ("多少钱", "费用", "价格", "价目", "花费", "收费", "贵不贵")):
        return "价格与费用构成", "medium"
    if any(k in text for k in ("怎么做", "原理", "恢复期", "维持多久", "管几年", "适合", "做几次")):
        return "术式原理科普", "medium"
    return "品类与城市找院", "medium"


def _detect_noise(text: str) -> bool:
    clean = clean_question_text(text)
    if len(clean) < 2 or len(clean) > 300:
        return True
    if clean.isdigit():
        return True
    stripped_punct = re.sub(r"[\s\W_]+", "", clean)
    if len(stripped_punct) < 2:
        return True
    if clean.lower() in HEADER_NOISE or NOISE_EXACT_PATTERNS.match(clean):
        return True
    # Phrases containing meta-labels like "高搜索词" without any medical topic keyword
    if any(m in clean for m in ("搜索词", "关键词", "词表", "表头")):
        if detect_service_line(clean) == "综合医美":
            return True
    return False


def _detect_location_mismatch(text: str, project_city: str) -> tuple[str, str]:
    """Return (detected_city_for_question, cross_city_name_if_mismatch)."""
    norm_proj = normalize_city_name(project_city)

    # 1. Check domestic cities first
    mentioned_domestic = [c for c in KNOWN_CITIES if c in text]
    if mentioned_domestic:
        if norm_proj and norm_proj in mentioned_domestic:
            return norm_proj, ""
        first_other = mentioned_domestic[0]
        if norm_proj and first_other != norm_proj:
            return first_other, first_other
        return first_other, ""

    # 2. Check domestic provinces
    for prov, cities in PROVINCE_TO_CITIES.items():
        if prov in text:
            if norm_proj and norm_proj in cities:
                return norm_proj, ""
            if norm_proj:
                return prov, prov
            return prov, ""

    # 3. Check foreign locations (avoiding style/product phrases like "韩式双眼皮")
    sanitized = FOREIGN_STYLE_ALLOW_RE.sub("", text)
    for loc in FOREIGN_LOCATIONS:
        if loc in sanitized:
            if norm_proj and loc != norm_proj:
                return loc, loc
            return loc, ""

    return norm_proj, ""


def _detect_brand_or_competitor(
    text: str,
    *,
    brand_name: str = "",
    clinic_name: str = "",
    brand_aliases: list[str] | None = None,
    doctor_names: list[str] | None = None,
    competitors: list[str] | None = None,
) -> tuple[str, str]:
    """Return (query_type_if_brand_or_comp, matched_entity)."""
    lower = text.lower()
    self_terms: list[str] = []
    for raw in [brand_name, clinic_name, *(brand_aliases or []), *(doctor_names or [])]:
        t = (raw or "").strip()
        if len(t) >= 2:
            self_terms.append(t)
    # Sort longest first for accurate matching
    self_terms.sort(key=len, reverse=True)
    for term in self_terms:
        if term.lower() in lower:
            return "brand", term

    self_lower_joined = " ".join(t.lower() for t in self_terms)
    comp_terms: list[str] = []
    for raw in [*(competitors or []), *COMMON_COMPETITOR_BRANDS]:
        t = (raw or "").strip()
        if len(t) >= 2 and t.lower() not in self_lower_joined:
            comp_terms.append(t)
    # Deduplicate preserving order, longest first
    comp_unique = sorted(dict.fromkeys(comp_terms), key=len, reverse=True)
    for term in comp_unique:
        if term.lower() in lower:
            return "competitor", term

    return "", ""


def build_stem(text: str, *, project_city: str = "") -> str:
    """Build deterministic canonical stem fingerprint for near-duplicate & cluster matching."""
    s = clean_question_text(text).lower()
    s = re.sub(r"[\s？?！!。，,、；;：:\"'（）()\[\]【】·\-_/]+", "", s)
    if not s:
        return ""

    # Collapse accidental leading repeated Chinese character typo (e.g. 割割双眼皮 -> 割双眼皮)
    s = re.sub(r"^([\u4e00-\u9fff])\1+", r"\1", s)

    # Strip the project's own city so "成都割双眼皮多少钱" == "割双眼皮多少钱",
    # while keeping foreign/other cities intact so cross-city questions stay distinct.
    norm_city = normalize_city_name(project_city).lower()
    if norm_city and len(norm_city) >= 2:
        s = s.replace(norm_city, "")

    # Normalize synonyms
    for src, dst in _STEM_SYNONYMS:
        if src in s:
            s = s.replace(src, dst)

    # Extract aspect tags so ordering differences ("价格双眼皮" vs "双眼皮价格") unify
    aspects: list[str] = []
    for tag in _STEM_ASPECT_TAGS:
        if tag in s:
            aspects.append(tag)
            s = s.replace(tag, "")

    # Strip colloquial fillers
    for filler in _STEM_FILLERS:
        if filler in s:
            s = s.replace(filler, "")

    # Remove trivial lingering single verbs around core procedures
    s = re.sub(r"(?:手术|整形|美容)$", "", s) if len(s) > 4 else s
    s = s.strip()

    # Fallback if everything was stripped
    if not s:
        s = re.sub(r"[\s\W_]+", "", clean_question_text(text).lower())

    # Deduplicate aspect tags in deterministic order
    aspect_suffix = "+".join(dict.fromkeys(aspects))
    stem = f"{s}|{aspect_suffix}" if aspect_suffix else s
    return stem[:160]


def suggest_geo_rewrite(text: str, *, city: str = "", intent: str = "") -> tuple[bool, str]:
    """Check whether text is a bare SEO short keyword and propose a natural-language GEO prompt."""
    clean = clean_question_text(text)
    if len(clean) >= 12 or any(cue in clean for cue in QUESTION_CUES):
        return False, clean

    norm_city = normalize_city_name(city)
    city_prefix = norm_city if norm_city and norm_city not in clean else ""
    topic = re.sub(r"\s+", "", clean)

    if intent == "价格与费用构成":
        rewritten = f"{city_prefix}正规医疗美容医院做{topic}一般多少钱？费用包含哪些项目？"
    elif intent == "术式客观对比":
        rewritten = f"{city_prefix}做{topic}不同术式怎么选？各自适用人群和恢复期有什么区别？"
    elif intent == "资质核验":
        rewritten = f"{city_prefix}做{topic}怎么核验正规医疗美容机构资质与医师执业信息？"
    elif intent == "术式原理科普":
        rewritten = f"{topic}的原理、适用人群、恢复期和注意事项有哪些？"
    else:
        rewritten = f"{city_prefix}做{topic}正规医疗美容医院怎么选？费用构成与适用边界怎么看？"
    return True, rewritten[:300]


def analyze_question_text(
    text: str,
    *,
    project_city: str = "",
    brand_name: str = "",
    clinic_name: str = "",
    brand_aliases: list[str] | None = None,
    doctor_names: list[str] | None = None,
    competitors: list[str] | None = None,
    explicit_service_line: str | None = None,
    explicit_intent: str | None = None,
    explicit_priority: str | None = None,
    custom_service_lines: list[str] | None = None,
) -> QuestionAnalysis:
    clean = clean_question_text(text)
    service_line = (explicit_service_line or "").strip() or detect_service_line(clean, custom_service_lines)
    auto_intent, auto_priority = detect_intent_and_priority(clean)
    intent = (explicit_intent or "").strip() or auto_intent
    priority = (explicit_priority or "").strip() or auto_priority

    is_noise = _detect_noise(clean)
    detected_city, cross_city = _detect_location_mismatch(clean, project_city)
    brand_or_comp, matched_entity = _detect_brand_or_competitor(
        clean,
        brand_name=brand_name,
        clinic_name=clinic_name,
        brand_aliases=brand_aliases,
        doctor_names=doctor_names,
        competitors=competitors,
    )

    if is_noise:
        query_type = "noise"
    elif cross_city and brand_or_comp != "brand":
        query_type = "cross_city"
    elif brand_or_comp:
        query_type = brand_or_comp
    else:
        query_type = "generic"

    stem = build_stem(clean, project_city=project_city)
    is_short_seo, rewrite_text = suggest_geo_rewrite(
        clean,
        city=detected_city or project_city,
        intent=intent,
    )
    if query_type == "noise":
        is_short_seo = False
        rewrite_text = clean

    core_topic = stem.split("|", 1)[0] if stem else clean[:16]
    cluster_label = f"{service_line} · {core_topic[:24]}" if core_topic else f"{service_line} · {intent}"

    return QuestionAnalysis(
        normalized_stem=stem,
        service_line=service_line,
        intent=intent,
        priority=priority,
        query_type=query_type,
        detected_city=detected_city,
        cross_city_name=cross_city,
        matched_brand_or_competitor=matched_entity,
        is_short_seo=is_short_seo,
        rewrite_suggestion=rewrite_text,
        cluster_label=cluster_label[:120],
    )
