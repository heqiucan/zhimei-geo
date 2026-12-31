"""Deterministic domestic medical-aesthetics guardrail & privacy scanner (B-line owned).

Runs 100% locally without calling LLMs:
- Hard-blocks prohibited advertising/medical efficacy claims from Domain Pack YAML.
- Detects and blocks personal privacy patterns (Chinese mobile / ID card numbers).
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from backend.app.domain_packs.loader import load_domain_pack


@dataclass(frozen=True)
class GuardrailFinding:
    severity: str  # block | warn
    rule: str
    matched_text: str
    message: str


def scan_medical_text(text: str, domain_id: str = "medical_aesthetics_cn") -> dict:
    pack = load_domain_pack(domain_id)
    rules = pack.get("guardrails", {})
    findings: list[GuardrailFinding] = []

    for term in rules.get("hard_block_terms", []):
        if term and term in text:
            findings.append(
                GuardrailFinding(
                    severity="block",
                    rule="medical_ad_prohibited_term",
                    matched_text=term,
                    message=f"命中医疗广告/广告法红线禁用词「{term}」，需修改后方可签发。",
                )
            )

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
            }
            for item in findings
        ],
    }
