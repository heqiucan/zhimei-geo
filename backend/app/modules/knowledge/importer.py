"""Zero-dependency batch document importer for authoritative medical-aesthetics facts (A-line).

Supports:
- CSV / TSV / TXT (UTF-8-BOM / UTF-8 / GB18030 / GBK / UTF-16)
- XLSX spreadsheets (stdlib zipfile + ElementTree, incl. Excel serial dates)
- DOCX Word documents (stdlib zipfile + ElementTree: paragraphs, headings & tables)
- PDF documents (optional pypdf fast-path + stdlib FlateDecode text-stream extractor)

Mandatory compliance gate:
- Runs B-line `scan_medical_text` on every parsed chunk (blocks CN mobile & ID cards; surfaces ad-law warnings).
- Applies additional deterministic patient medical-record privacy rules (病历号 / 住院号 / 门诊号 / 患者姓名等).
- Any privacy-blocked item is strictly barred from persistence.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import io
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib

from backend.app.infra.guardrails.engine import scan_medical_text

DEFAULT_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("主诊医生执业档案", ("主诊医师", "主诊医生", "医师", "医生", "主任", "执业证号", "医师资格", "从业经验", "擅长")),
    ("正品仪器与药械授权", ("热玛吉", "超声炮", "皮秒", "光子", "授权", "验真", "器械", "注册证", "国械注", "药械", "正品", "玻尿酸", "假体")),
    ("广审号与有效期凭证", ("广审", "医广", "广告审查", "批件", "核准文号")),
    ("项目适用边界与禁忌症", ("禁忌", "适用人群", "不适合", "注意事项", "恢复期", "副作用", "风险", "术后护理", "价目", "价格", "收费", "面诊流程")),
    ("机构执业资质", ("执业许可证", "医疗机构执业", "卫健委", "诊疗科目", "医疗资质", "医院资质", "执业登记", "PDY")),
)

APPROVAL_NUMBER_RE = re.compile(
    r"((?:[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼])?医广[【\[\(]\d{4}[】\]\)]第?[\w\-]+号"
    r"|PDY[\-\s]?\d{4}[\-\s]?\d+"
    r"|国械注[进准]\d{6,}"
    r"|(?:登记号|执业证号|广审号|批准文号|备案号|授权编号)[：:\s]*([A-Za-z0-9\-\u4e00-\u9fff【】]+))"
)

DATE_EXTRACT_RE = re.compile(
    r"(?:有效期(?:至|截止)?|截止日期|到期日|valid\s*until)[：:\s]*(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?",
    re.IGNORECASE,
)
BARE_DATE_RE = re.compile(r"^(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?$")

# Additional medical-record privacy patterns beyond B-line mobile & ID-card patterns
PATIENT_RECORD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("patient_record_id", re.compile(r"(?:病历号|住院号|门诊号|就诊卡号|医保卡号)[：:\s]*[A-Za-z0-9\-]{4,}")),
    ("patient_identity", re.compile(r"(?:患者姓名|求美者姓名|就诊人|病人姓名)[：:\s]*[\u4e00-\u9fff]{2,4}")),
    ("patient_case_sheet", re.compile(r"(?:患者病历|门诊病历|住院病历|个人病史记录|术前体检报告).{0,30}(?:性别|年龄|电话|住址|诊断)")),
)

STRUCTURED_HEADER_ALIASES: dict[str, set[str]] = {
    "title": {"标题", "资料标题", "名称", "文档标题", "事实标题", "title", "name"},
    "category": {"分类", "医美信源分类", "类别", "category", "type"},
    "approval_number": {"凭证号", "广审号", "登记号", "执业证号", "授权编号", "approval_number", "credential"},
    "expires_at": {"有效期", "有效期至", "截止日期", "到期日", "expires_at", "valid_until"},
    "content": {"正文", "客观事实正文", "内容", "详情", "描述", "content", "content_text", "body"},
}


@dataclass
class ParsedFactCandidate:
    index: int
    title: str
    category: str
    approval_number: str
    expires_at: datetime | None
    content_text: str
    expiry_status: str  # valid | expiring_soon | expired
    privacy_blocked: bool = False
    privacy_reasons: list[str] = field(default_factory=list)
    guardrail_warnings: list[str] = field(default_factory=list)
    duplicate_existing: bool = False


def _decode_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _parse_date_value(raw: str) -> datetime | None:
    s = (raw or "").strip()
    if not s:
        return None
    # Excel serial date (e.g. 46022 -> 2025-12-31 23:59:59+08:00 stored as UTC)
    cn_tz = timezone(timedelta(hours=8))
    if re.fullmatch(r"\d{5}(?:\.\d+)?", s):
        try:
            serial = float(s)
            if 30000 <= serial <= 70000:
                dt = datetime(1899, 12, 30, tzinfo=cn_tz) + timedelta(days=int(serial))
                return dt.replace(hour=23, minute=59, second=59).astimezone(timezone.utc)
        except ValueError:
            pass
    m = BARE_DATE_RE.match(s) or DATE_EXTRACT_RE.search(s)
    if m:
        try:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            return datetime(y, mo, d, 23, 59, 59, tzinfo=cn_tz).astimezone(timezone.utc)
        except ValueError:
            return None
    try:
        parsed = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def _extract_approval_number(text: str) -> str:
    m = APPROVAL_NUMBER_RE.search(text or "")
    if not m:
        return ""
    return (m.group(2) or m.group(1) or "").strip()[:80]


def _extract_expiry_from_text(text: str) -> datetime | None:
    m = DATE_EXTRACT_RE.search(text or "")
    if not m:
        return None
    try:
        cn_tz = timezone(timedelta(hours=8))
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), 23, 59, 59, tzinfo=cn_tz).astimezone(timezone.utc)
    except ValueError:
        return None


def _classify_category(text: str, allowed_categories: list[str], explicit: str = "") -> str:
    if explicit and explicit.strip():
        cleaned = explicit.strip()
        if not allowed_categories or cleaned in allowed_categories:
            return cleaned
        for allowed in allowed_categories:
            if cleaned in allowed or allowed in cleaned:
                return allowed

    for cat_name, keywords in DEFAULT_CATEGORY_RULES:
        if any(kw in text for kw in keywords):
            if not allowed_categories or cat_name in allowed_categories:
                return cat_name
    return allowed_categories[0] if allowed_categories else "机构执业资质"


def _compute_expiry_status(expires_at: datetime | None, expiring_soon_days: int = 30) -> str:
    if expires_at is None:
        return "valid"
    aware = expires_at.replace(tzinfo=timezone.utc) if expires_at.tzinfo is None else expires_at.astimezone(timezone.utc)
    now = datetime.now(timezone.utc)
    if aware < now:
        return "expired"
    if aware <= now + timedelta(days=expiring_soon_days):
        return "expiring_soon"
    return "valid"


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
            vals: list[str] = []
            for cell in row_el:
                if not (cell.tag.endswith("}c") or cell.tag == "c"):
                    continue
                ctype = cell.attrib.get("t", "")
                val = ""
                if ctype == "s":
                    v_el = next((c for c in cell if c.tag.endswith("}v") or c.tag == "v"), None)
                    if v_el is not None and v_el.text and v_el.text.isdigit():
                        idx = int(v_el.text)
                        if 0 <= idx < len(shared_strings):
                            val = shared_strings[idx]
                elif ctype == "inlineStr":
                    val = "".join(el.text or "" for el in cell.iter() if el.tag.endswith("}t") or el.tag == "t")
                else:
                    v_el = next((c for c in cell if c.tag.endswith("}v") or c.tag == "v"), None)
                    if v_el is not None and v_el.text:
                        val = v_el.text
                vals.append(val.strip())
            if any(vals):
                rows.append(vals)
    return rows


def _extract_docx_records(raw_bytes: bytes) -> tuple[list[list[str]], list[tuple[str, str]]]:
    """Return (table_rows, paragraph_sections[(heading, body)])."""
    table_rows: list[list[str]] = []
    sections: list[tuple[str, str]] = []
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("无效的 DOCX 文档：缺少 word/document.xml。")
        root = ET.fromstring(zf.read("word/document.xml"))

    body = next((el for el in root if el.tag.endswith("}body") or el.tag == "body"), root)
    current_heading = ""
    current_lines: list[str] = []

    def _flush_section() -> None:
        nonlocal current_heading, current_lines
        body_text = "\n".join(line for line in current_lines if line.strip()).strip()
        if body_text and len(body_text) >= 5:
            title = current_heading or body_text.splitlines()[0][:40]
            sections.append((title[:160], body_text))
        current_lines = []

    for child in body:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "tbl":
            _flush_section()
            for tr in child:
                if tr.tag.rsplit("}", 1)[-1] != "tr":
                    continue
                row_vals: list[str] = []
                for tc in tr:
                    if tc.tag.rsplit("}", 1)[-1] != "tc":
                        continue
                    cell_text = "".join(
                        t.text or "" for t in tc.iter() if t.tag.rsplit("}", 1)[-1] == "t"
                    ).strip()
                    row_vals.append(cell_text)
                if any(row_vals):
                    table_rows.append(row_vals)
        elif tag == "p":
            p_text = "".join(
                t.text or "" for t in child.iter() if t.tag.rsplit("}", 1)[-1] == "t"
            ).strip()
            if not p_text:
                if current_lines:
                    _flush_section()
                    current_heading = ""
                continue
            style_val = ""
            for el in child.iter():
                if el.tag.rsplit("}", 1)[-1] == "pStyle":
                    for k, v in el.attrib.items():
                        if k.endswith("val") or k == "val":
                            style_val = v
                            break
            is_heading = (
                "heading" in style_val.lower()
                or "title" in style_val.lower()
                or bool(re.match(r"^(?:第[一二三四五六七八九十\d]+[章节条]|[一二三四五六七八九十]+、|#{1,3}\s+)", p_text))
            )
            if is_heading and len(p_text) <= 80:
                _flush_section()
                current_heading = re.sub(r"^#{1,3}\s+", "", p_text).strip()
            else:
                current_lines.append(p_text)
    _flush_section()
    return table_rows, sections


def _decode_pdf_literal(raw_str: bytes) -> str:
    # Handle basic PDF escape sequences inside (...)
    out = bytearray()
    i = 0
    n = len(raw_str)
    while i < n:
        ch = raw_str[i]
        if ch == 0x5C and i + 1 < n:  # backslash
            nxt = raw_str[i + 1]
            esc_map = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("("): 40, ord(")"): 41, ord("\\"): 92}
            if nxt in esc_map:
                out.append(esc_map[nxt])
                i += 2
                continue
        out.append(ch)
        i += 1
    if out.startswith(b"\xfe\xff"):
        return out[2:].decode("utf-16-be", errors="ignore")
    for enc in ("utf-8", "gb18030", "latin-1"):
        try:
            return out.decode(enc)
        except UnicodeDecodeError:
            continue
    return out.decode("utf-8", errors="ignore")


def _decode_pdf_hex(hex_bytes: bytes) -> str:
    cleaned = re.sub(rb"\s+", b"", hex_bytes)
    if len(cleaned) % 2 == 1:
        cleaned += b"0"
    try:
        raw = bytes.fromhex(cleaned.decode("ascii"))
    except ValueError:
        return ""
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="ignore")
    if len(raw) >= 2 and len(raw) % 2 == 0 and raw[0] in (0x00, 0x30, 0x4E, 0x50, 0x60, 0x70, 0x80, 0x90, 0xFF):
        try:
            decoded = raw.decode("utf-16-be")
            if any("\u4e00" <= c <= "\u9fff" or c.isalnum() for c in decoded):
                return decoded
        except UnicodeDecodeError:
            pass
    return _decode_bytes(raw)


def _extract_pdf_text(raw_bytes: bytes) -> str:
    # 1. Fast path if pypdf is installed in deployment environment
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]

        reader = PdfReader(io.BytesIO(raw_bytes))
        pages_text = [(p.extract_text() or "").strip() for p in reader.pages]
        joined = "\n\n".join(t for t in pages_text if t)
        if joined:
            return joined
    except Exception:
        pass

    # 2. Zero-dependency stdlib PDF stream text extractor (uncompressed + FlateDecode)
    if not raw_bytes.lstrip().startswith(b"%PDF"):
        raise ValueError("无效的 PDF 文件格式（文件头不是 %PDF）。")

    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw_bytes, flags=re.DOTALL):
        stream_data = match.group(1)
        candidates = [stream_data]
        try:
            candidates.insert(0, zlib.decompress(stream_data))
        except Exception:
            pass
        for data in candidates:
            if b"BT" not in data and b"Tj" not in data and b"TJ" not in data:
                continue
            extracted_parts: list[str] = []
            # Match literal strings (...) Tj or hex strings <...> Tj or arrays [...] TJ
            for tok in re.finditer(rb"\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]{2,}>", data):
                raw_tok = tok.group(0)
                if raw_tok.startswith(b"("):
                    txt = _decode_pdf_literal(raw_tok[1:-1])
                else:
                    txt = _decode_pdf_hex(raw_tok[1:-1])
                if txt and any(c.isalnum() or "\u4e00" <= c <= "\u9fff" for c in txt):
                    extracted_parts.append(txt)
            if extracted_parts:
                chunks.append("".join(extracted_parts))
                break

    full_text = "\n\n".join(c.strip() for c in chunks if c.strip())
    if len(re.sub(r"\s+", "", full_text)) < 5:
        raise ValueError("未能从该 PDF 中提取到可复制文本（可能为纯扫描图片版 PDF，请转为可复制文本 PDF 或 DOCX/CSV 后导入）。")
    return full_text


def _split_unstructured_text(text: str) -> list[tuple[str, str]]:
    """Split markdown / plain text into (title, content) fact drafts."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    # Split by blank lines or markdown headings
    blocks = re.split(r"\n{2,}|(?=^#{1,3}\s+)", normalized, flags=re.MULTILINE)
    sections: list[tuple[str, str]] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        first = re.sub(r"^#{1,3}\s+", "", lines[0]).strip()
        if len(lines) >= 2 and len(first) <= 80:
            title = first
            body = "\n".join(lines[1:]).strip()
        else:
            joined = "\n".join(lines).strip()
            # Check "标题：正文" single-line format
            colon_match = re.match(r"^([^：:\n]{2,40})[：:]\s*(.{5,})$", joined, flags=re.DOTALL)
            if colon_match:
                title = colon_match.group(1).strip()
                body = colon_match.group(2).strip()
            else:
                title = first[:40]
                body = joined
        if len(body) >= 5:
            sections.append((title[:160], body[:20000]))
    return sections


def _parse_table_rows(rows: list[list[str]]) -> list[dict[str, str]]:
    if not rows:
        return []

    # Check if row 0 is a recognizable header row
    header = [c.strip().lower() for c in rows[0]]
    col_map: dict[str, int] = {}
    for field_name, aliases in STRUCTURED_HEADER_ALIASES.items():
        for idx, h in enumerate(header):
            if h in aliases:
                col_map[field_name] = idx
                break

    records: list[dict[str, str]] = []
    if "content" in col_map or "title" in col_map:
        data_rows = rows[1:]
        for row in data_rows:
            def _get(fname: str) -> str:
                idx = col_map.get(fname)
                return row[idx].strip() if (idx is not None and idx < len(row)) else ""

            title = _get("title")
            content = _get("content")
            if not content and title:
                content = title
            if not title and content:
                title = content[:40]
            if len(content) < 5:
                continue
            records.append(
                {
                    "title": title[:160],
                    "category": _get("category"),
                    "approval_number": _get("approval_number"),
                    "expires_at": _get("expires_at"),
                    "content_text": content[:20000],
                }
            )
        return records

    # Headerless 2+ column rows: col0=title, last/longest col=content
    for row in rows:
        non_empty = [c.strip() for c in row if c.strip()]
        if not non_empty:
            continue
        if len(non_empty) == 1:
            if len(non_empty[0]) >= 5:
                records.append({"title": non_empty[0][:40], "content_text": non_empty[0][:20000]})
        else:
            title = non_empty[0][:160]
            body = "；".join(non_empty[1:])
            if len(body) >= 5:
                records.append({"title": title, "content_text": body[:20000]})
    return records


def _scan_privacy_and_guardrails(
    *,
    title: str,
    content_text: str,
    domain_pack_id: str,
) -> tuple[bool, list[str], list[str]]:
    full = f"{title}\n{content_text}"
    scan = scan_medical_text(full, domain_id=domain_pack_id)
    privacy_reasons: list[str] = []
    guardrail_warnings: list[str] = []

    for finding in scan["findings"]:
        rule = str(finding["rule"])
        if rule.startswith("privacy_"):
            privacy_reasons.append(f"{finding['message']}（命中：{finding['matched_text']}）")
        else:
            guardrail_warnings.append(f"{finding['message']}（词项：{finding['matched_text']}）")

    for pname, pat in PATIENT_RECORD_PATTERNS:
        m = pat.search(full)
        if m:
            raw_hit = m.group(0)
            masked = raw_hit[:4] + "****" if len(raw_hit) > 4 else raw_hit
            privacy_reasons.append(f"检测到疑似患者病历/个人敏感信息（{pname}：{masked}），严禁录入公开事实库。")

    return bool(privacy_reasons), privacy_reasons, guardrail_warnings


def parse_knowledge_import(
    *,
    filename: str | None,
    raw_bytes: bytes | None,
    raw_text: str | None,
    allowed_categories: list[str],
    domain_pack_id: str,
    existing_titles: set[str],
    max_items: int = 200,
) -> list[ParsedFactCandidate]:
    """Parse CSV/XLSX/DOCX/PDF/text into privacy-checked, categorized fact draft candidates."""
    lower_name = (filename or "").lower().strip()
    raw_records: list[dict[str, str]] = []

    if raw_bytes is not None:
        if lower_name.endswith(".docx"):
            try:
                tbl_rows, sections = _extract_docx_records(raw_bytes)
            except zipfile.BadZipFile as exc:
                raise ValueError("无法解析该 .docx 文件，请确认文件未损坏且未加密。") from exc
            raw_records.extend(_parse_table_rows(tbl_rows))
            for title, body in sections:
                raw_records.append({"title": title, "content_text": body})
        elif lower_name.endswith(".xlsx"):
            try:
                tbl_rows = _extract_xlsx_rows(raw_bytes)
            except zipfile.BadZipFile as exc:
                raise ValueError("无法解析该 .xlsx 文件，请确认文件未损坏且未加密。") from exc
            raw_records.extend(_parse_table_rows(tbl_rows))
        elif lower_name.endswith(".pdf") or raw_bytes.lstrip().startswith(b"%PDF"):
            pdf_text = _extract_pdf_text(raw_bytes)
            for title, body in _split_unstructured_text(pdf_text):
                raw_records.append({"title": title, "content_text": body})
        else:
            decoded = _decode_bytes(raw_bytes)
            lines = decoded.splitlines()
            if not lines or not decoded.strip():
                raise ValueError("文件内容为空，请检查后重新上传。")
            first_line = lines[0]
            if lower_name.endswith((".csv", ".tsv")) or "," in first_line or "\t" in first_line:
                delim = "\t" if "\t" in first_line else ","
                try:
                    reader = csv.reader(io.StringIO(decoded.replace("，", ",") if delim == "," else decoded), delimiter=delim)
                    tbl_rows = [[c.strip() for c in r] for r in reader if any(c.strip() for c in r)]
                except csv.Error as exc:
                    raise ValueError("无法解析该表格文件，请确认是 UTF-8/GBK 编码的 CSV 或 TSV。") from exc
                parsed_tbl = _parse_table_rows(tbl_rows)
                if parsed_tbl:
                    raw_records.extend(parsed_tbl)
                else:
                    for title, body in _split_unstructured_text(decoded):
                        raw_records.append({"title": title, "content_text": body})
            else:
                for title, body in _split_unstructured_text(decoded):
                    raw_records.append({"title": title, "content_text": body})
    elif raw_text and raw_text.strip():
        first_line = raw_text.strip().splitlines()[0]
        if "\t" in first_line or ("," in first_line and any(h in first_line.lower() for h in ("标题", "正文", "title", "content"))):
            delim = "\t" if "\t" in first_line else ","
            try:
                reader = csv.reader(io.StringIO(raw_text.strip()), delimiter=delim)
                tbl_rows = [[c.strip() for c in r] for r in reader if any(c.strip() for c in r)]
            except csv.Error as exc:
                raise ValueError("无法解析粘贴的表格内容，请检查分隔符与引号。") from exc
            raw_records.extend(_parse_table_rows(tbl_rows))
        else:
            for title, body in _split_unstructured_text(raw_text):
                raw_records.append({"title": title, "content_text": body})

    existing_lower = {t.strip().lower() for t in existing_titles if t and t.strip()}
    seen_titles: set[str] = set()
    candidates: list[ParsedFactCandidate] = []

    for rec in raw_records[:max_items]:
        title = (rec.get("title") or "").strip()[:160]
        content_text = (rec.get("content_text") or "").strip()[:20000]
        if not title or len(content_text) < 5:
            continue

        combined = f"{title}\n{content_text}"
        category = _classify_category(combined, allowed_categories, explicit=rec.get("category") or "")
        approval_number = (rec.get("approval_number") or "").strip()[:80] or _extract_approval_number(combined)
        expires_at = _parse_date_value(rec.get("expires_at") or "") or _extract_expiry_from_text(combined)
        expiry_status = _compute_expiry_status(expires_at)

        privacy_blocked, privacy_reasons, guardrail_warnings = _scan_privacy_and_guardrails(
            title=title,
            content_text=content_text,
            domain_pack_id=domain_pack_id,
        )
        t_key = title.lower()
        is_dup = t_key in existing_lower or t_key in seen_titles
        seen_titles.add(t_key)

        candidates.append(
            ParsedFactCandidate(
                index=len(candidates),
                title=title,
                category=category,
                approval_number=approval_number,
                expires_at=expires_at,
                content_text=content_text,
                expiry_status=expiry_status,
                privacy_blocked=privacy_blocked,
                privacy_reasons=privacy_reasons,
                guardrail_warnings=guardrail_warnings,
                duplicate_existing=is_dup,
            )
        )

    return candidates
