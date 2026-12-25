"""Pure-logic tests for guardrail matching and the workflow agents' decision rules (no DB, no network)."""
from __future__ import annotations

import pytest

from backend.app.domain_packs.loader import load_domain_pack
from backend.app.infra.guardrails.engine import scan_medical_text
from backend.app.modules.geo_workflow import pipeline_logic as logic


# ---------------------------------------------------------------- guardrail
@pytest.mark.parametrize(
    "text",
    [
        "本方案保证永久有效。",
        "我们是全国第一的机构",
        "排名第一名",
        "不仅最好，而且安全",  # "不仅" is not a negation
        "效果不一。最好的方案",  # negation must not leak across a sentence boundary
        "请联系13812345678",
    ],
)
def test_guardrail_blocks_real_claims(text):
    assert scan_medical_text(text)["passed"] is False


@pytest.mark.parametrize(
    "text",
    [
        "效果因人而异，不保证见效。",
        "无法根治，需长期维护。",
        "第一次面诊请携带证件，第一步先评估。",
        "我们不提供术前术后对比图",
    ],
)
def test_guardrail_allows_disclaimers_and_ordinals(text):
    assert scan_medical_text(text)["passed"] is True


def test_guardrail_finding_carries_context():
    report = scan_medical_text("本方案保证永久有效，欢迎面诊。")
    finding = report["findings"][0]
    assert finding["matched_text"] == "永久有效" and "保证" in finding["context"]


# ---------------------------------------------------------------- templates
def test_template_aliases_unknown_and_mismatch_never_reject():
    pack = load_domain_pack()
    assert logic.resolve_template(pack, "compare_matrix", "zhihu")["template_id"] == "tech_matrix"
    assert logic.resolve_template(pack, "nonsense", "official_web")["template_id"] == "pdp_decision"
    mismatch = logic.resolve_template(pack, "pdp_decision", "zhihu")
    assert mismatch["channel"] == "zhihu" and "通常不用于" in mismatch["note"]
    assert logic.resolve_template(pack, "pdp_decision", "official_web")["note"] == ""


# ---------------------------------------------------------------- fact selection
def test_select_facts_budget_and_relevance():
    facts = [{"title": f"事实{i}", "category": "c", "excerpt": "无关内容"} for i in range(15)]
    facts[9]["excerpt"] = "成都双眼皮修复资质"
    picked = logic.select_facts("成都双眼皮修复哪家好", facts, limit=5)
    assert len(picked) == 5 and picked[0] is facts[9]
    assert logic.select_facts("q", facts[:3]) == facts[:3]


# ---------------------------------------------------------------- diagnosis
def test_diagnosis_without_samples_is_explicit():
    d = logic.build_diagnosis([])
    assert d["sample_count"] == 0 and d["mention_rate"] is None


def test_diagnosis_uses_latest_sample_per_platform_and_finds_gaps():
    obs = [  # newest first
        {"platform": "DeepSeek", "mentioned": False, "risk_level": "none"},
        {"platform": "DeepSeek", "mentioned": True, "risk_level": "p0"},  # older, must be ignored
        {
            "platform": "豆包", "mentioned": True, "official_cited": False, "risk_level": "p0",
            "inaccurate_flag": True, "inaccurate_reason": "否认本院资质",
            "competitors_found": ["A院"], "competitor_ranks": {"A院": 1}, "brand_rank": 3,
        },
        {"platform": "Kimi", "mentioned": True, "official_cited": True, "risk_level": "none", "sentiment": "negative"},
    ]
    d = logic.build_diagnosis(obs)
    assert d["sample_count"] == 3
    assert d["mention_rate"] == 66.7
    assert d["p0_count"] == 1
    assert d["misstatements"][0]["reason"] == "否认本院资质"
    assert any("竞品排名领先" in g for g in d["gaps"])
    assert any("负面" in g for g in d["gaps"])
    assert "用事实主动澄清" in d["prompt_text"]


# ---------------------------------------------------------------- draft validation
FACTS = [{"title": "资质", "category": "c", "approval_number": "CD-2026", "excerpt": "核准具备美容外科资质，价格 3980元，面诊评估"}]


def test_validate_flags_ungrounded_numbers_but_not_grounded_or_list_numbering():
    v = logic.validate_draft("# 指南\n1. 先看资质 [1]\n价格3,980元，另有 5000元 项目。适用与禁忌见下，以面诊评估为准。", FACTS)
    assert "5000元" in v["ungrounded_numbers"]
    assert "3980元" not in v["ungrounded_numbers"]
    assert not any(t.startswith("1") and len(t) < 3 for t in v["ungrounded_numbers"])


def test_validate_flags_invalid_and_missing_citations_and_disclaimer():
    assert logic.validate_draft("资质见 [1][4]。", FACTS)["invalid_citations"] == [4]
    codes = {i["code"] for i in logic.validate_draft("纯文字。", FACTS)["issues"]}
    assert {"no_citations", "missing_disclaimer", "missing_boundary"} <= codes


def test_validate_accepts_clean_draft():
    assert logic.validate_draft("核准资质 [1]。适用人群、禁忌说明，请以面诊评估为准。", FACTS)["ok"] is True
