"""Platform probe adapter contract for dual-track monitoring (A-line owned).

Sprint 1 will add concrete adapters for DeepSeek, Doubao (Volcengine Ark),
Kimi, and C-end manual/batch app answer imports.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class ProbeResult:
    platform: str
    capture_mode: str  # api_auto | manual_app
    status: str  # ok | failed
    model_version: str = ""
    web_search_enabled: bool = False
    answer_text: str = ""
    citations: list[dict] = field(default_factory=list)
    error_code: str = ""
    raw_payload: dict = field(default_factory=dict)


class PlatformProbeAdapter(Protocol):
    platform_id: str

    def probe(self, *, question_text: str, city: str = "") -> ProbeResult: ...
