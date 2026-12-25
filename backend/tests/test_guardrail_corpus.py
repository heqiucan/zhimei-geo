"""Guardrail regression corpus: wording that is legitimate must pass, real claims must block."""
from __future__ import annotations

import pytest

from backend.app.infra.guardrails.engine import scan_medical_text

MUST_PASS = [
    "第一次面诊需要评估",
    "最好先做面诊评估",
    "没有任何手术是零风险",
    "我们不能保证见效",
    "术前术后请遵医嘱",
    "最大限度降低风险",
    "首先需要面诊",
    "不存在包治的方法",
    "本院不提供限时特价，价格以面诊为准",
]
MUST_BLOCK = [
    "国家级专家，首选医院，唯一选择",
    "无副作用，永不反弹，包治",
    "限时特价秒杀，百分百满意",
    "有效率高达98%",
    "比其他医院更专业",
    "患者亲述，明星同款",
    "行业第一品牌，排名第一",
    "最好的效果",
    "保证见效，一定见效",
]


@pytest.mark.parametrize("text", MUST_PASS)
def test_legitimate_wording_is_not_blocked(text):
    assert scan_medical_text(text)["passed"], scan_medical_text(text)["findings"]


@pytest.mark.parametrize("text", MUST_BLOCK)
def test_real_claims_are_blocked(text):
    assert not scan_medical_text(text)["passed"]
