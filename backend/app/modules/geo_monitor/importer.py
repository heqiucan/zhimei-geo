"""Zero-dependency CSV/TSV/XLSX medical-aesthetics question bank importer (A-line).

Supports:
- CSV files exported from Chinese Windows Excel (UTF-8-BOM / UTF-8 / GB18030 / GBK)
- Native .xlsx spreadsheets (parsed via stdlib zipfile + ElementTree)
- Multi-column keyword dumps (e.g. Col A & Col B both containing search terms)
- Structured CSV rows (text, intent, priority)
- Tab-separated pasted spreadsheet text
- Automatic deduplication, city/service-line/intent classification, and optional SEO -> GEO rewrite
"""
from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from backend.app.modules.geo_monitor.normalizer import (
    HEADER_NOISE,
    KNOWN_CITIES,
    SERVICE_LINE_RULES,
    detect_intent_and_priority,
    detect_service_line,
    suggest_geo_rewrite,
)

KNOWN_INTENTS = {
    "品类与城市找院", "资质核验", "术式客观对比", "价格与费用构成",
    "避坑与低价风险", "避坑与价格构成", "术式原理科普",
}

PRIORITY_MAP = {
    "high": "high",
    "高": "high",
    "medium": "medium",
    "中": "medium",
    "low": "low",
    "低": "low",
}

QUESTION_CUES = ("多少", "哪家", "哪里", "哪个", "怎么", "如何", "好还是", "区别", "正规", "靠谱", "吗", "？", "?", "费用", "价格", "多少钱")


@dataclass
class ParsedQuestionCandidate:
    text: str
    original_text: str
    city: str
    service_line: str
    intent: str
    priority: str
    rewritten: bool = False


def decode_text_bytes(raw_bytes: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "utf-16"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _extract_xlsx_rows(raw_bytes: bytes) -> list[list[str]]:
    rows: list[list[str]] = []
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    parts = [el.text or "" for el in si.iter() if el.tag.endswith("}t") or el.tag == "t"]
                    shared_strings.append("".join(parts))

        sheet_names = sorted(
            name for name in zf.namelist()
            if name.startswith("xl/worksheets/sheet") and name.endswith(".xml")
        )
        if not sheet_names:
            return rows

        sheet_root = ET.fromstring(zf.read(sheet_names[0]))
        for row_el in sheet_root.iter():
            if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
                continue
            row_vals: list[str] = []
            for cell in row_el:
                if not (cell.tag.endswith("}c") or cell.tag == "c"):
                    continue
                cell_type = cell.attrib.get("t", "")
                val_text = ""
                if cell_type == "s":
                    v_el = next((c for c in cell if c.tag.endswith("}v") or c.tag == "v"), None)
                    if v_el is not None and v_el.text and v_el.text.isdigit():
                        idx = int(v_el.text)
                        if 0 <= idx < len(shared_strings):
                            val_text = shared_strings[idx]
                elif cell_type == "inlineStr":
                    val_text = "".join(
                        el.text or "" for el in cell.iter() if el.tag.endswith("}t") or el.tag == "t"
                    )
                else:
                    v_el = next((c for c in cell if c.tag.endswith("}v") or c.tag == "v"), None)
                    if v_el is not None and v_el.text:
                        val_text = v_el.text
                cleaned = val_text.strip()
                if cleaned:
                    row_vals.append(cleaned)
            if row_vals:
                rows.append(row_vals)
    return rows


def _extract_delimited_rows(text: str) -> list[list[str]]:
    cleaned_text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned_text:
        return []

    sample_lines = [line for line in cleaned_text.split("\n")[:20] if line.strip()]
    has_tabs = any("\t" in line for line in sample_lines)

    rows: list[list[str]] = []
    if has_tabs:
        for line in cleaned_text.split("\n"):
            cells = [c.strip() for c in line.split("\t") if c.strip()]
            if cells:
                rows.append(cells)
        return rows

    # Use csv.reader supporting both English comma and full-width Chinese comma
    normalized = cleaned_text.replace("，", ",")
    reader = csv.reader(io.StringIO(normalized))
    for row in reader:
        cells = [c.strip() for c in row if c.strip()]
        if cells:
            rows.append(cells)
    return rows


def _is_structured_row(cells: list[str]) -> bool:
    if len(cells) < 2 or len(cells) > 4:
        return False
    second = cells[1].strip()
    third = cells[2].strip().lower() if len(cells) >= 3 else ""
    if second in KNOWN_INTENTS or second.lower() in PRIORITY_MAP:
        return True
    if third in PRIORITY_MAP:
        return True
    return False


def _detect_city(text: str, default_city: str) -> str:
    for c in KNOWN_CITIES:
        if c in text:
            return c
    return default_city


def _detect_service_line(text: str) -> str:
    for line_name, keywords in SERVICE_LINE_RULES:
        if any(kw in text for kw in keywords):
            return line_name
    return "综合医美"


def _detect_intent_and_priority(text: str) -> tuple[str, str]:
    if re.search(r"\d+\s*元|靠谱|骗局|副作用|失败|后遗症|假货|避坑", text):
        return "避坑与低价风险", "high"
    if any(k in text for k in ("好还是", "区别", "对比", "哪个好", "还是")):
        return "术式客观对比", "high"
    if any(k in text for k in ("正规", "资质", "验真", "授权", "执业")):
        return "资质核验", "high"
    if any(k in text for k in ("医院", "机构", "哪家", "推荐", "医生")):
        return "品类与城市找院", "high"
    if any(k in text for k in ("多少钱", "费用", "价格", "价目", "花费", "收费")):
        return "价格与费用构成", "medium"
    if any(k in text for k in ("怎么做", "原理", "恢复期", "维持多久", "适合")):
        return "术式原理科普", "medium"
    return "品类与城市找院", "medium"


def _maybe_rewrite_to_geo(text: str, city: str) -> tuple[str, bool]:
    # Leave already-conversational questions intact
    if len(text) >= 12 or any(cue in text for cue in QUESTION_CUES):
        return text, False
    city_prefix = city if city and city not in text else ""
    clean_topic = re.sub(r"\s+", "", text)
    if city_prefix:
        return f"{city_prefix}做{clean_topic}正规医疗美容医院怎么选？费用构成与适用边界怎么看？", True
    return f"{clean_topic}正规医疗美容医院怎么选？适用人群、恢复期与费用构成怎么看？", True


def _norm_dedupe_key(text: str) -> str:
    s = re.sub(r"[\s？?！!。，,、；;：:\"'（）()\[\]]+", "", text.lower())
    return s


def extract_import_rows(
    *,
    filename: str | None = None,
    raw_bytes: bytes | None = None,
    raw_text: str | None = None,
) -> list[tuple[str, str | None, str | None]]:
    """Extract raw (text, explicit_intent, explicit_priority) tuples from CSV/TSV/XLSX or pasted text."""
    rows: list[list[str]] = []
    lower_name = (filename or "").lower().strip()

    if raw_bytes is not None:
        if lower_name.endswith(".xlsx") or raw_bytes[:2] == b"PK":
            try:
                rows = _extract_xlsx_rows(raw_bytes)
            except zipfile.BadZipFile as exc:
                raise ValueError("无法解析该 .xlsx 文件，请确认文件未损坏且未加密。") from exc
        else:
            decoded = decode_text_bytes(raw_bytes)
            rows = _extract_delimited_rows(decoded)
    elif raw_text:
        rows = _extract_delimited_rows(raw_text)

    raw_cells: list[tuple[str, str | None, str | None]] = []
    for cells in rows:
        if _is_structured_row(cells):
            text_cell = cells[0].strip()
            intent_cell = cells[1].strip() if cells[1].strip() not in PRIORITY_MAP else None
            prio_raw = (
                cells[2].strip().lower()
                if len(cells) >= 3
                else (cells[1].strip().lower() if cells[1].strip().lower() in PRIORITY_MAP else "")
            )
            prio_cell = PRIORITY_MAP.get(prio_raw)
            raw_cells.append((text_cell, intent_cell, prio_cell))
        else:
            for cell in cells:
                raw_cells.append((cell.strip(), None, None))
    return raw_cells


def parse_and_classify_import(
    *,
    filename: str | None,
    raw_bytes: bytes | None,
    raw_text: str | None,
    default_city: str,
    existing_texts: set[str],
    rewrite_to_geo: bool = False,
    max_items: int = 2000,
) -> dict:
    """Parse uploaded CSV/XLSX/TXT or pasted text into cleaned, classified GEO questions."""
    raw_cells = extract_import_rows(filename=filename, raw_bytes=raw_bytes, raw_text=raw_text)

    existing_keys = {_norm_dedupe_key(t) for t in existing_texts}
    seen_keys: set[str] = set()

    candidates: list[ParsedQuestionCandidate] = []
    skipped_noise = 0
    skipped_duplicate_in_file = 0
    skipped_existing = 0

    for text_raw, explicit_intent, explicit_priority in raw_cells:
        clean = re.sub(r"\s+", " ", text_raw).strip()
        if len(clean) < 2 or len(clean) > 300:
            skipped_noise += 1
            continue
        if clean.lower() in HEADER_NOISE or clean.isdigit():
            skipped_noise += 1
            continue

        city = _detect_city(clean, default_city)
        final_text, was_rewritten = _maybe_rewrite_to_geo(clean, city) if rewrite_to_geo else (clean, False)
        key = _norm_dedupe_key(final_text)
        if not key:
            skipped_noise += 1
            continue
        if key in existing_keys:
            skipped_existing += 1
            continue
        if key in seen_keys:
            skipped_duplicate_in_file += 1
            continue
        seen_keys.add(key)

        auto_intent, auto_priority = detect_intent_and_priority(clean)
        service_line = detect_service_line(clean)
        candidates.append(
            ParsedQuestionCandidate(
                text=final_text[:300],
                original_text=clean,
                city=city,
                service_line=service_line,
                intent=explicit_intent or auto_intent,
                priority=explicit_priority or auto_priority,
                rewritten=was_rewritten,
            )
        )
        if len(candidates) >= max_items:
            break

    service_breakdown: dict[str, int] = {}
    intent_breakdown: dict[str, int] = {}
    for c in candidates:
        service_breakdown[c.service_line] = service_breakdown.get(c.service_line, 0) + 1
        intent_breakdown[c.intent] = intent_breakdown.get(c.intent, 0) + 1

    return {
        "raw_cell_count": len(raw_cells),
        "ready_count": len(candidates),
        "skipped_noise": skipped_noise,
        "skipped_duplicate_in_file": skipped_duplicate_in_file,
        "skipped_existing": skipped_existing,
        "service_breakdown": service_breakdown,
        "intent_breakdown": intent_breakdown,
        "candidates": candidates,
    }
