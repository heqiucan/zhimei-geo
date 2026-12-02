"""Hot-pluggable YAML domain pack loader (B-line owned)."""
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

PACK_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=16)
def load_domain_pack(domain_id: str = "medical_aesthetics_cn") -> dict[str, Any]:
    for path in sorted(PACK_DIR.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("domain_id") == domain_id:
            return data
    raise FileNotFoundError(f"Domain pack not found: {domain_id}")


def list_domain_packs() -> list[dict[str, Any]]:
    packs: list[dict[str, Any]] = []
    for path in sorted(PACK_DIR.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("domain_id"):
            packs.append(data)
    return packs
