"""Deterministic domestic medical-aesthetics guardrail & privacy scanner (B-line owned).

Runs 100% locally without calling LLMs:
- Hard-blocks prohibited advertising/medical efficacy claims from Domain Pack YAML.
- Detects and blocks personal privacy patterns (Chinese mobile / ID card numbers).

Matching is context-aware to avoid blocking legitimate compliance wording:
- A banned term directly preceded by a negation ("不保证见效", "无法根治") is a disclaimer, not a claim.
- The ordinal "第一" used as a sequence word ("第一次", "第一步", "第一时间") is not a ranking claim.
Everything else is still a hard block.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from backend.app.domain_packs.loader import load_domain_pack

# Negation words that, when they sit right before a banned term inside the same clause,
# turn it into a disclaimer ("不保证见效", "无法根治", "并非最好").
_NEGATIONS = (
    "不", "无", "没有", "未", "非", "并非", "无法", "难以", "勿", "切勿", "禁止", "避免", "杜绝",
)
# "不仅最好" / "不但最好" are NOT negations of the claim.
_NOT_NEGATIONS = ("不仅", "不但", "不光", "不止")
_CLAUSE_SPLIT = re.compile(r"[，。！？；,.!?;:：、\s]")
_NEGATION_WINDOW = 4

# Characters that, directly after "第一", make it an ordinal/sequence word rather than a ranking claim.
_ORDINAL_FOLLOWERS: dict[str, str] = {"第一": "次步个天周章节条阶段时间批轮期季项点眼"}


@dataclass(frozen=True)
class GuardrailFinding:
    severity: str  # block | warn
    rule: str
    matched_text: str
    message: str
    context: str = ""


def _is_negated(text: str, start: int) -> bool:
    window = text[max(0, start - _NEGATION_WINDOW):start]
    window = _CLAUSE_SPLIT.split(window)[-1]
    for phrase in _NOT_NEGATIONS:
        window = window.replace(phrase, "")
    return any(neg in window for neg in _NEGATIONS)


def _is_ordinal_usage(term: str, text: str, end: int) -> bool:
    followers = _ORDINAL_FOLLOWERS.get(term)
    return bool(followers) and end < len(text) and text[end] in followers


# "没有任何手术是零风险" / "不存在绝对安全": a longer-range negation of the claim.
_LONG_NEGATIONS = ("没有任何", "不存在", "没有哪", "没有一种", "没有一个", "不会有", "并不存在")
_LONG_NEGATION_WINDOW = 12
# "最好先做面诊" = advice ("had better"), not a superlative claim.
_ADVICE_FOLLOWERS: dict[str, tuple[str, ...]] = {"最好": ("先", "是", "能", "在", "避免", "提前", "尽量", "不要", "别", "带", "选择先")}

# Claim categories that plain word lists miss. Each pattern is blocking unless negated.
# (rule, regex, message)
CLAIM_PATTERNS: tuple[tuple[str, str, str], ...] = (
    ("ad_superlative_authority", r"国家级|世界级|顶尖|首选|唯一(?:选择|指定|推荐|授权)?|独家|领先(?:全国|行业)|行业(?:第一|领先)|排名第一",
     "绝对化/权威背书用语，需删除或改为有来源的客观陈述。"),
    ("ad_efficacy_guarantee", r"无副作用|零副作用|永不反弹|不反弹|包治|包好|一定(?:见效|有效|变美)|百分之百|百分百|100\s*%\s*(?:有效|满意|成功)|保证(?:有效|效果|满意|变美)",
     "疗效/安全性承诺用语，医疗广告不得保证疗效。"),
    ("ad_inducement", r"限时特价|秒杀|抢购|优惠倒计时|免费(?:体验|做|整)|0元|零元|红包|返现",
     "促销诱导用语，医疗广告不得利用价格优惠诱导消费。"),
    ("ad_efficacy_statistic", r"(?:有效率|满意度|成功率|治愈率|好评率)[^，。；\n]{0,6}\d+(?:\.\d+)?\s*(?:%|％|成)",
     "疗效/满意度统计数据需有已审核来源，不得自行给出。"),
    ("ad_comparison", r"(?:比|优于|胜过|碾压)(?:其他|别的|同行|其它)[^，。；\n]{0,8}(?:更|好|强|专业|安全)",
     "与其他机构比较优劣属违规比较广告。"),
    ("ad_testimonial", r"患者(?:亲述|自述|口碑)|明星同款|网红同款|真实案例|顾客见证|术后日记",
     "患者证言/名人效应属医疗广告禁止内容。"),
)


def _is_long_negated(text: str, start: int) -> bool:
    window = text[max(0, start - _LONG_NEGATION_WINDOW):start]
    window = _CLAUSE_SPLIT.split(window)[-1]
    return any(neg in window for neg in _LONG_NEGATIONS)


def _is_advice_usage(term: str, text: str, end: int) -> bool:
    return any(text.startswith(f, end) for f in _ADVICE_FOLLOWERS.get(term, ()))


def _find_violation(term: str, text: str) -> int | None:
    """Index of the first occurrence of `term` that is a genuine claim, or None."""
    pos = text.find(term)
    while pos != -1:
        end = pos + len(term)
        if (
            not _is_negated(text, pos)
            and not _is_long_negated(text, pos)
            and not _is_ordinal_usage(term, text, end)
            and not _is_advice_usage(term, text, end)
        ):
            return pos
        pos = text.find(term, pos + 1)
    return None


def scan_medical_text(text: str, domain_id: str = "medical_aesthetics_cn") -> dict:
    pack = load_domain_pack(domain_id)
    rules = pack.get("guardrails", {})
    findings: list[GuardrailFinding] = []

    for term in rules.get("hard_block_terms", []):
        if not term:
            continue
        pos = _find_violation(term, text)
        if pos is None:
            continue
        findings.append(
            GuardrailFinding(
                severity="block",
                rule="medical_ad_prohibited_term",
                matched_text=term,
                message=f"命中医疗广告/广告法红线禁用词「{term}」，需修改后方可签发。",
                context=text[max(0, pos - 12): pos + len(term) + 12].replace("\n", " "),
            )
        )

    for rule, pattern, message in CLAIM_PATTERNS:
        for match in re.finditer(pattern, text):
            if _is_negated(text, match.start()) or _is_long_negated(text, match.start()):
                continue
            findings.append(
                GuardrailFinding(
                    severity="block",
                    rule=rule,
                    matched_text=match.group(0),
                    message=f"命中「{match.group(0)}」：{message}",
                    context=text[max(0, match.start() - 12): match.end() + 12].replace("\n", " "),
                )
            )
            break  # one finding per rule keeps the report readable

    for key, pattern in rules.get("privacy_patterns", {}).items():
        for match in re.finditer(pattern, text):
            masked = match.group(0)[:3] + "****" + match.group(0)[-2:]
            findings.append(
                GuardrailFinding(
                    severity="block",
                    rule=f"privacy_{key}",
                    matched_text=masked,
                    message=f"检测到疑似个人敏感隐私信息（{key}），严禁录入知识库或发送外部模型。",
                )
            )

    blocked = any(item.severity == "block" for item in findings)
    return {
        "domain_id": domain_id,
        "passed": not blocked,
        "block_count": sum(1 for item in findings if item.severity == "block"),
        "findings": [
            {
                "severity": item.severity,
                "rule": item.rule,
                "matched_text": item.matched_text,
                "message": item.message,
                **({"context": item.context} if item.context else {}),
            }
            for item in findings
        ],
    }
