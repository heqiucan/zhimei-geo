"""Pure, database-free logic behind the workflow agents.

Keeping this free of SQLAlchemy/FastAPI means every rule here is unit-testable in isolation.
`service.py` owns I/O (DB, model gateway); this module owns *decisions*:

- resolve_template   : validate/normalise template + channel against the domain pack
- select_facts       : choose the most relevant approved facts within a prompt budget
- build_diagnosis    : turn raw monitoring observations into a structured gap analysis
- validate_draft     : deterministic grounding checks on an LLM draft (zero LLM cost)
- build_*_prompt     : prompt construction for the Content agent and its repair pass
"""
from __future__ import annotations

from collections import Counter
import re
from typing import Any, Iterable

DEFAULT_TEMPLATE = "pdp_decision"
DEFAULT_CHANNEL = "official_web"

# The frontend AI Studio sends legacy template ids; map them to the domain-pack ids.
TEMPLATE_ALIASES: dict[str, str] = {
    "compare_matrix": "tech_matrix",
    "risk_checklist": "city_checklist",
}

TEMPLATE_BRIEFS: dict[str, str] = {
    "pdp_decision": (
        "结构：①一句话结论（机构/项目是什么、适合谁）；②适用边界与禁忌情形；"
        "③关键资质/参数表（仅限事实中出现的字段）；④面诊评估流程；⑤FAQ（3-5 问）；⑥合规提示。"
    ),
    "tech_matrix": (
        "结构：①选择维度说明；②客观横评表格（只比较事实中有依据的维度，缺失维度写“资料未披露”）；"
        "③各方案适用人群与禁忌；④决策建议（强调以面诊评估为准）；⑤合规提示。不得贬低任何同行。"
    ),
    "city_checklist": (
        "结构：①为什么要核验；②编号核验清单（资质、授权、设备/耗材验真、医师备案，每条给核查方式）；"
        "③常见风险信号；④本院可公开核验的信息（仅限事实）；⑤合规提示。"
    ),
    "zhihu_qa": (
        "结构：①直接回答问题的开篇结论；②分点论述（每点附 [n] 来源）；③适用边界与风险；"
        "④客观建议；⑤声明：个体差异，以执业医师面诊为准。语气专业克制，不做营销。"
    ),
    "doctor_video_brief": (
        "结构：口播脚本，每段不超过 40 字，共 6-10 段；开头抛出观众常见疑问，中间讲清事实与边界，"
        "结尾提示面诊评估。附字幕版文本，每段末尾标注事实来源 [n]。"
    ),
}

CHANNEL_BRIEFS: dict[str, str] = {
    "official_web": "渠道：机构官网。标题含机构名+项目+城市；小标题清晰、段落短，便于大模型摘录引用。",
    "wechat_oa": "渠道：微信公众号。导语简洁，小标题带序号，段落不超过 4 行，文末提示面诊评估。",
    "zhihu": "渠道：知乎。先给结论再展开，分点清晰，避免营销口吻与导流话术。",
    "douyin_toutiao": "渠道：抖音/头条。口语化短句，信息密度高，不使用夸张修饰词。",
}


def resolve_template(pack: dict[str, Any], template_type: str, channel: str) -> dict[str, Any]:
    """Normalise the requested template/channel against the domain pack.

    Never rejects (the UI must keep working); instead records *why* a value was changed in `note`.
    """
    templates = {t.get("id"): t for t in pack.get("content_templates", []) if isinstance(t, dict)}
    requested = (template_type or "").strip() or DEFAULT_TEMPLATE
    notes: list[str] = []

    tid = TEMPLATE_ALIASES.get(requested, requested)
    if tid != requested:
        notes.append(f"模板 {requested} 已映射为 {tid}")
    if tid not in templates and tid not in TEMPLATE_BRIEFS:
        notes.append(f"未知模板 {requested}，已回退为 {DEFAULT_TEMPLATE}")
        tid = DEFAULT_TEMPLATE

    chan = (channel or "").strip() or DEFAULT_CHANNEL
    if chan not in CHANNEL_BRIEFS:
        notes.append(f"未知渠道 {chan}，已按 {DEFAULT_CHANNEL} 结构起草")
        brief_channel = DEFAULT_CHANNEL
    else:
        brief_channel = chan
    declared = (templates.get(tid) or {}).get("channels") or []
    if declared and chan not in declared:
        notes.append(f"模板 {tid} 通常不用于渠道 {chan}（推荐：{'、'.join(declared)}）")

    meta = templates.get(tid) or {}
    return {
        "template_id": tid,
        "label": meta.get("label", tid),
        "layer": meta.get("layer", ""),
        "template_brief": TEMPLATE_BRIEFS.get(tid, TEMPLATE_BRIEFS[DEFAULT_TEMPLATE]),
        "channel": chan,
        "channel_brief": CHANNEL_BRIEFS[brief_channel],
        "note": "；".join(notes),
    }


# ---------------------------------------------------------------------------
# Fact selection
# ---------------------------------------------------------------------------

def _bigrams(text: str) -> set[str]:
    compact = re.sub(r"\s+", "", text or "")
    return {compact[i : i + 2] for i in range(len(compact) - 1)}


def select_facts(question_text: str, facts: list[dict], *, limit: int = 12) -> list[dict]:
    """Keep at most `limit` facts, preferring those that overlap the target question.

    Order of the returned list is the citation order [1]..[n]; it is stable for equal scores.
    """
    if len(facts) <= limit:
        return list(facts)
    q = _bigrams(question_text)
    scored = []
    for idx, f in enumerate(facts):
        haystack = _bigrams(f"{f.get('title', '')}{f.get('category', '')}{f.get('excerpt', '')}")
        scored.append((-len(q & haystack), idx, f))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [f for _, _, f in scored[:limit]]


# ---------------------------------------------------------------------------
# Diagnosis (deterministic, zero LLM cost)
# ---------------------------------------------------------------------------

def latest_per_platform(observations: Iterable[dict], *, max_platforms: int = 8) -> list[dict]:
    """`observations` must be newest-first. Keep the most recent sample for each platform."""
    seen: set[str] = set()
    out: list[dict] = []
    for o in observations:
        plat = str(o.get("platform") or "")
        if not plat or plat in seen:
            continue
        seen.add(plat)
        out.append(o)
        if len(out) >= max_platforms:
            break
    return out


def build_diagnosis(observations: list[dict], *, brand_name: str = "") -> dict[str, Any]:
    """Structured gap analysis from the latest sample per platform."""
    obs = latest_per_platform(observations)
    if not obs:
        text = "尚无历史监测样本，按标准医美客观信源结构起草（先发布事实，再观察 AI 回答变化）。"
        return {
            "sample_count": 0,
            "platforms": [],
            "mention_rate": None,
            "official_cited_rate": None,
            "p0_count": 0,
            "p1_count": 0,
            "misstatements": [],
            "top_competitors": [],
            "gaps": ["no_data"],
            "focus": ["按标准结构起草，覆盖资质、适用边界、禁忌、面诊流程"],
            "summary": text,
            "prompt_text": text,
        }

    n = len(obs)
    mentioned = [o for o in obs if o.get("mentioned")]
    not_mentioned = [str(o["platform"]) for o in obs if not o.get("mentioned")]
    official = [o for o in mentioned if o.get("official_cited")]
    p0 = [o for o in obs if o.get("risk_level") == "p0"]
    p1 = [o for o in obs if o.get("risk_level") == "p1"]

    misstatements = [
        {
            "platform": str(o["platform"]),
            "severity": str(o.get("risk_level")),
            "reason": str(o.get("inaccurate_reason") or "").strip() or "存在事实误述（无详细说明）",
        }
        for o in obs
        if o.get("risk_level") in ("p0", "p1") or o.get("inaccurate_flag")
    ]

    comp_counter: Counter[str] = Counter()
    for o in obs:
        for name in o.get("competitors_found") or []:
            comp_counter[str(name)] += 1
    top_competitors = [{"name": k, "count": v} for k, v in comp_counter.most_common(5)]

    outranked: list[str] = []
    for o in obs:
        ranks = o.get("competitor_ranks") or {}
        brand_rank = o.get("brand_rank")
        best_comp = min(ranks.values()) if ranks else None
        if best_comp is not None and (brand_rank is None or brand_rank > best_comp):
            outranked.append(str(o["platform"]))

    gaps: list[str] = []
    focus: list[str] = []
    if not_mentioned:
        gaps.append(f"未提及品牌：{'、'.join(not_mentioned)}")
        focus.append("开篇明确“机构全称 + 城市 + 项目”，让模型能把问题与本机构关联")
    if mentioned and not official:
        gaps.append("被提及但官方信源未被引用")
        focus.append("加入可核验的资质/备案编号，并说明官方核验入口")
    if misstatements:
        gaps.append(f"存在 {len(misstatements)} 处事实误述")
        for m in misstatements[:3]:
            focus.append(f"用事实主动澄清（{m['platform']}）：{m['reason'][:60]}")
    if outranked:
        gaps.append(f"竞品排名领先：{'、'.join(outranked)}")
        focus.append("提供可对比的客观维度（资质、设备授权、适用边界），不得贬低同行")
    if any(o.get("sentiment") == "negative" for o in obs):
        gaps.append("存在负面倾向回答")
        focus.append("正面回应常见顾虑（风险、恢复期、面诊评估）")
    if not gaps:
        gaps.append("当前样本表现正常")
        focus.append("巩固已有优势，补充更细的适用边界与 FAQ")

    mention_rate = round(len(mentioned) / n * 100, 1)
    official_rate = round(len(official) / len(mentioned) * 100, 1) if mentioned else 0.0
    per_platform = [
        {
            "platform": str(o["platform"]),
            "mentioned": bool(o.get("mentioned")),
            "brand_rank": o.get("brand_rank"),
            "risk_level": str(o.get("risk_level") or "none"),
            "official_cited": bool(o.get("official_cited")),
            "sentiment": str(o.get("sentiment") or "neutral"),
        }
        for o in obs
    ]
    summary = (
        f"{n} 个平台样本：提及率 {mention_rate}%，官方信源引用率 {official_rate}%，"
        f"P0 误述 {len(p0)}，P1 {len(p1)}。主要缺口：{'；'.join(gaps)}"
    )
    lines = [f"- {s}" for s in focus]
    prompt_text = f"{summary}\n本次内容应重点解决：\n" + "\n".join(lines)
    return {
        "sample_count": n,
        "platforms": per_platform,
        "mention_rate": mention_rate,
        "official_cited_rate": official_rate,
        "p0_count": len(p0),
        "p1_count": len(p1),
        "misstatements": misstatements,
        "top_competitors": top_competitors,
        "gaps": gaps,
        "focus": focus,
        "summary": summary,
        "prompt_text": prompt_text,
    }


# ---------------------------------------------------------------------------
# Draft validation (deterministic grounding checks)
# ---------------------------------------------------------------------------

_CITE_RE = re.compile(r"\[(\d{1,3})\]")
_LIST_PREFIX_RE = re.compile(r"(?m)^\s*\d+[.、)）]\s*")
_URL_RE = re.compile(r"https?://\S+")
_NUMBER_RE = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(%|％|万元|元|万|年|个月|月|天|周|次|ml|mL|ML|cc|mm|cm|kg|岁|分钟|小时|倍|针|焦|J|g)"
)
_DISCLAIMER_HINTS = ("面诊", "个体差异", "执业医师", "医生评估", "以医生")
_BOUNDARY_HINTS = ("适用", "禁忌", "不适合", "不建议", "慎用")


def _norm_numbers(text: str) -> str:
    return re.sub(r"(?<=\d)[,，\s](?=\d)", "", text or "")


def validate_draft(body_md: str, facts: list[dict]) -> dict[str, Any]:
    """Check an LLM draft against the frozen facts. Pure function, no I/O.

    Issues are warnings for the human reviewer (and triggers for the bounded repair pass);
    only the guardrail scan can block signing.
    """
    n_facts = len(facts)
    body = body_md or ""
    cited = sorted({int(m) for m in _CITE_RE.findall(body)})
    invalid = [c for c in cited if c < 1 or c > n_facts]
    valid_cited = [c for c in cited if 1 <= c <= n_facts]
    uncited_facts = [i for i in range(1, n_facts + 1) if i not in valid_cited]

    facts_blob = _norm_numbers(
        " ".join(f"{f.get('title', '')} {f.get('approval_number', '')} {f.get('excerpt', '')}" for f in facts)
    )
    scrubbed = _URL_RE.sub(" ", _CITE_RE.sub(" ", _LIST_PREFIX_RE.sub("", body)))
    scrubbed = _norm_numbers(scrubbed)
    ungrounded: list[str] = []
    for num, unit in _NUMBER_RE.findall(scrubbed):
        if not re.search(rf"(?<![\d.]){re.escape(num)}(?!\d)", facts_blob):
            token = f"{num}{unit}"
            if token not in ungrounded:
                ungrounded.append(token)

    has_disclaimer = any(h in body for h in _DISCLAIMER_HINTS)
    has_boundary = any(h in body for h in _BOUNDARY_HINTS)

    issues: list[dict[str, str]] = []
    if not cited:
        issues.append({"code": "no_citations", "message": "正文没有任何 [n] 事实来源标注。"})
    if invalid:
        issues.append(
            {
                "code": "invalid_citation",
                "message": f"引用了不存在的事实编号 {invalid}（可用范围 1-{n_facts}）。",
            }
        )
    if ungrounded:
        issues.append(
            {
                "code": "ungrounded_number",
                "message": f"出现事实库中找不到依据的数值：{'、'.join(ungrounded[:8])}。",
            }
        )
    if not has_disclaimer:
        issues.append({"code": "missing_disclaimer", "message": "缺少“个体差异/以面诊评估为准”类提示。"})
    if not has_boundary:
        issues.append({"code": "missing_boundary", "message": "缺少适用边界或禁忌提示。"})

    return {
        "citations_used": valid_cited,
        "invalid_citations": invalid,
        "uncited_fact_indexes": uncited_facts,
        "ungrounded_numbers": ungrounded,
        "has_disclaimer": has_disclaimer,
        "has_boundary": has_boundary,
        "issues": issues,
        "ok": not issues,
    }


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

def format_facts_for_prompt(facts: list[dict], *, per_fact_chars: int = 1500) -> str:
    lines = []
    for idx, f in enumerate(facts):
        approval = f"（证号：{f['approval_number']}）" if f.get("approval_number") else ""
        excerpt = str(f.get("excerpt") or "")
        if len(excerpt) > per_fact_chars:
            excerpt = excerpt[:per_fact_chars] + "…（已截断）"
        lines.append(f"[{idx + 1}] ({f.get('category', '')} · v{f.get('version', '')}) {f.get('title', '')}{approval}：{excerpt}")
    return "\n".join(lines)


def build_system_prompt(forbidden_terms: Iterable[str]) -> str:
    return (
        "你是国内合规医疗美容企业的 GEO 内容起草专家。"
        "严格遵守以下铁律：\n"
        "1. 只能依据提供的【已审核权威事实】写作，禁止编造任何未给出的价格、参数、资质、案例或疗效；\n"
        "2. 严禁出现任何广告法/医疗广告红线禁用词：" + "、".join(t for t in forbidden_terms if t) + "；\n"
        "3. 必须包含客观的适用边界/禁忌提示与面诊评估免责声明，并按 [1][2] 标注事实来源，"
        "编号只能使用事实清单里存在的编号；\n"
        "4. 事实中没有的信息，写“以面诊/官方公示为准”，不要猜测；\n"
        "5. 输出结构清晰、适合大模型引用的 Markdown。"
    )


def build_user_prompt(
    *,
    clinic: str,
    city: str,
    question: str,
    tpl: dict[str, Any],
    diagnosis_prompt: str,
    facts_text: str,
) -> str:
    return (
        f"机构/院区：{clinic}（城市：{city or '未填'}）\n"
        f"目标问题：{question}\n"
        f"模板：{tpl['label'] or tpl['template_id']} ｜ 发布渠道：{tpl['channel']}\n"
        f"{tpl['template_brief']}\n{tpl['channel_brief']}\n\n"
        f"【监测诊断】\n{diagnosis_prompt}\n\n"
        f"【已审核权威事实】\n{facts_text}\n\n"
        "请基于以上事实起草一份高质量、客观合规的 GEO 信源内容（Markdown 格式）。"
    )


def build_repair_prompt(
    *,
    draft_md: str,
    findings: list[dict],
    issues: list[dict],
    facts_text: str,
) -> str:
    problems: list[str] = []
    for f in findings:
        if f.get("severity") == "block":
            ctx = f"（上下文：…{f['context']}…）" if f.get("context") else ""
            problems.append(f"- 红线：{f.get('message', '')}{ctx}")
    for i in issues:
        problems.append(f"- 校验：{i['message']}")
    return (
        "下面的草稿未通过合规与溯源校验。请只修复列出的问题，保持其余内容、结构与语气不变，"
        "不得新增事实清单之外的信息，输出完整修订后的 Markdown 全文，不要任何解释。\n\n"
        "【需要修复的问题】\n" + "\n".join(problems) + "\n\n"
        f"【已审核权威事实】\n{facts_text}\n\n【待修复草稿】\n{draft_md}"
    )
