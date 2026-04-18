"""
DSR Vol 1 Civil 2023 - Text File Parser
=======================================
Parses the raw text export and produces:
1) structured CSV for website consumption
2) quality report JSON for measurable parser progress

Usage:
    python parse_dsr_vol1.py
    python parse_dsr_vol1.py my_input.txt
"""

from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

# --- CONFIG ------------------------------------------------------------------
INPUT_FILE = "777526980-DSR-Vol-1-Civil-2023-Compressed-2.txt"
OUTPUT_CSV = "dsr_vol1_parsed.csv"
OUTPUT_QUALITY_JSON = "dsr_vol1_quality_report.json"
DEBUG = False


CHAPTER_KEYWORDS = [
    "HIRE CHARGES OF PLANTS",
    "LABOUR",
    "MATERIALS",
    "CARRIAGE",
    "EARTH WORK",
    "EARTHWORK",
    "SOILING",
    "LIME CONCRETE",
    "CEMENT CONCRETE",
    "PLAIN CEMENT",
    "REINFORCED CEMENT",
    "RCC",
    "SHUTTERING",
    "CENTERING",
    "REINFORCEMENT",
    "BRICK WORK",
    "BRICK MASONRY",
    "MASONRY",
    "STONE WORK",
    "STONE MASONRY",
    "DAMP PROOF",
    "WATER PROOFING",
    "WATERPROOFING",
    "WOOD WORK",
    "CARPENTRY",
    "JOINERY",
    "STEEL WORK",
    "STRUCTURAL STEEL",
    "PILE WORK",
    "PILING",
    "PLUMBING",
    "SANITARY",
    "WATER SUPPLY",
    "DRAINAGE",
    "ROAD WORK",
    "DISMANTLING",
    "DEMOLISHING",
    "REPAIRS",
    "ALUMINIUM",
    "RAIN WATER",
    "HERITAGE",
    "GLAZING",
    "NEW TECHNOLOGIES",
]

UNIT_TOKENS = [
    "cum",
    "sqm",
    "rmt",
    "metre",
    "meter",
    "kg",
    "kilogram",
    "mt",
    "each",
    "nos",
    "10 nos",
    "100 nos",
    "100 nos.",
    "lump",
    "litre",
    "quintal",
    "set",
    "pair",
    "point",
    "day",
    "hour",
    "month",
    "cm",
    "mm",
    "tonne",
    "tonne km",
    "qtl",
    "km",
    "100 metre",
    "100 meter",
    "1000 nos",
    "1000 nos.",
    "1000nos",
    "100 m",
    "km/cum",
    "tonne/km",
    "no",
]

UNIT_CANONICAL = {re.sub(r"\s+", " ", unit.strip().lower()): unit.strip().lower() for unit in UNIT_TOKENS}
UNIT_PATTERN = "|".join(sorted((re.escape(u) for u in UNIT_TOKENS), key=len, reverse=True))

CODE_PATTERN = r"(?:\d{4}|\d{1,2}\.\d{1,3}(?:\.\d{1,2})?(?:\([a-zA-Z]\))?)"
CODE_LINE_RE = re.compile(rf"^\s*(?P<code>{CODE_PATTERN})\s+(?P<rest>.*?)\s*$")
EMBEDDED_4DIGIT_CODE_RE = re.compile(r"(?<!\S)(0\d{3})(?=\s+)")
RATE_TOKEN_RE = re.compile(r"-?[\d,]+(?:\.\d{1,2})?")
UNIT_RATE_END_RE = re.compile(
    rf"^(?P<desc>.*?)(?P<unit>{UNIT_PATTERN})\s+(?P<rate>-?[\d,]+(?:\.\d{{1,2}})?)\s*$",
    re.IGNORECASE,
)
UNIT_RATE_INLINE_RE = re.compile(
    rf"(?P<unit>{UNIT_PATTERN})\s+(?P<rate>-?[\d,]+(?:\.\d{{1,2}})?)(?:\s+|$)",
    re.IGNORECASE,
)
RATE_END_RE = re.compile(r"^(?P<desc>.*?)(?P<rate>-?[\d,]+(?:\.\d{1,2})?)\s*$")

SKIP_PATTERNS = [
    re.compile(r"^\s*$"),
    re.compile(r"^\s*\d+\s*$"),
    re.compile(r"^page\s+\d+", re.IGNORECASE),
    re.compile(r"^sl\.?\s*no", re.IGNORECASE),
    re.compile(r"^description\s+of\s+item", re.IGNORECASE),
    re.compile(r"^s\.?\s*no\.?\s+description", re.IGNORECASE),
    re.compile(r"^code\s+description\s+unit", re.IGNORECASE),
    re.compile(r"^unit\s+basic\s+rate", re.IGNORECASE),
    re.compile(r"^unit\s+rate", re.IGNORECASE),
    re.compile(r"cpwd|delhi schedule|nirman bhawan", re.IGNORECASE),
    re.compile(r"^\(rs\.?\)", re.IGNORECASE),
    re.compile(r"contd\.?$", re.IGNORECASE),
    re.compile(r"^note\s*[:-]", re.IGNORECASE),
    re.compile(r"^\*+\s*$"),
    re.compile(r"published under the authority", re.IGNORECASE),
    re.compile(r"all rights reserved", re.IGNORECASE),
    re.compile(r"^basic rates\s*:", re.IGNORECASE),
]

DATA_START_MARKERS = [
    "BASIC RATES",
]


def is_noise(line: str) -> bool:
    stripped = line.strip()
    for pat in SKIP_PATTERNS:
        if pat.search(stripped):
            return True
    return len(stripped) < 3


def normalize_spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def normalize_unit(unit: str) -> str:
    normalized = normalize_spaces(unit).lower()
    return UNIT_CANONICAL.get(normalized, normalized)


def clean_rate(rate_str: str) -> float | None:
    token = str(rate_str).strip().replace(",", "")
    if not token:
        return None
    try:
        value = float(token)
    except ValueError:
        return None
    if abs(value) < 0.01:
        return None
    return round(value, 2)


def looks_like_data_start(line: str) -> bool:
    upper = normalize_spaces(line).upper()
    return upper == "BASIC RATES"


def is_chapter_heading(line: str) -> bool:
    upper = line.strip().upper()
    if re.match(r"^\d", upper):
        return False
    if len(upper) < 8:
        return False
    alpha_chars = [c for c in upper if c.isalpha()]
    if not alpha_chars:
        return False
    upper_ratio = sum(1 for c in line.strip() if c.isupper()) / max(len(alpha_chars), 1)
    if upper_ratio < 0.65:
        return False
    return any(keyword in upper for keyword in CHAPTER_KEYWORDS)


def looks_like_section_heading(code: str, text: str, rate: float | None) -> bool:
    if code.isdigit():
        return False
    if rate is not None:
        return False
    if not text:
        return True
    upper_text = text.upper()
    alpha_chars = [c for c in upper_text if c.isalpha()]
    if not alpha_chars:
        return False
    upper_ratio = sum(1 for c in text if c.isupper()) / max(len(alpha_chars), 1)
    if upper_ratio < 0.65:
        return False
    if any(keyword in upper_text for keyword in CHAPTER_KEYWORDS):
        return True
    return len(text.split()) <= 10


def split_dense_item_line(line: str) -> list[str]:
    """Split single-line blobs that contain multiple 4-digit item codes."""
    if not re.match(r"^\s*0\d{3}\b", line):
        return [line]

    matches = list(EMBEDDED_4DIGIT_CODE_RE.finditer(line))
    if len(matches) <= 1:
        return [line]

    pieces: list[str] = []
    prefix = normalize_spaces(line[:matches[0].start()])
    if prefix:
        pieces.append(prefix)

    for idx, match in enumerate(matches):
        start = match.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(line)
        segment = normalize_spaces(line[start:end])
        if segment:
            pieces.append(segment)
    return pieces


def extract_desc_unit_rate(text: str) -> tuple[str, str, float | None]:
    """
    Extract best-effort description, unit, and rate from text.
    Handles both strict tail patterns and inline patterns.
    """
    normalized = normalize_spaces(text)
    if not normalized:
        return "", "", None

    strict = UNIT_RATE_END_RE.match(normalized)
    if strict:
        desc = normalize_spaces(strict.group("desc"))
        unit = normalize_unit(strict.group("unit"))
        rate = clean_rate(strict.group("rate"))
        return desc, unit, rate

    inline = UNIT_RATE_INLINE_RE.search(normalized)
    if inline:
        desc = normalize_spaces(normalized[:inline.start()])
        unit = normalize_unit(inline.group("unit"))
        rate = clean_rate(inline.group("rate"))
        return desc, unit, rate

    tail_rate = RATE_END_RE.match(normalized)
    if tail_rate:
        desc = normalize_spaces(tail_rate.group("desc"))
        rate = clean_rate(tail_rate.group("rate"))
        return desc, "", rate

    return normalized, "", None


def extract_unit_from_text(text: str) -> str:
    normalized = normalize_spaces(text)
    if not normalized:
        return ""
    inline = UNIT_RATE_INLINE_RE.search(normalized)
    if inline:
        return normalize_unit(inline.group("unit"))
    unit_only = re.search(rf"\b({UNIT_PATTERN})\b", normalized, re.IGNORECASE)
    if unit_only:
        return normalize_unit(unit_only.group(1))
    return ""


def prepare_clean_lines(raw_lines: list[str]) -> list[str]:
    """Normalize raw lines and split dense item blobs into parseable lines."""
    lines: list[str] = []
    for raw in raw_lines:
        line = raw.rstrip("\n").rstrip("\r")
        line = line.replace("\x0c", " ").replace("\x00", "")
        line = normalize_spaces(line)
        if not line:
            continue
        for part in split_dense_item_line(line):
            normalized = normalize_spaces(part)
            if normalized:
                lines.append(normalized)
    return lines


def parse_dsr_lines(lines: list[str]) -> list[dict]:
    """Parse normalized lines into DSR records."""
    records: list[dict] = []
    current_chapter = "General"
    current_code = ""
    current_desc: list[str] = []
    current_unit = ""
    current_rate: float | None = None
    data_started = False
    seen_basic_rates = False

    def flush_record():
        nonlocal current_code, current_desc, current_unit, current_rate
        if current_code:
            full_desc = normalize_spaces(" ".join(current_desc))
            if full_desc:
                unit = current_unit or extract_unit_from_text(full_desc)
                uor = unit if unit.startswith("per ") else (f"per {unit}" if unit else "")
                records.append(
                    {
                        "chapter": current_chapter,
                        "item_code": current_code,
                        "description": full_desc,
                        "unit": unit,
                        "rate_rs": "" if current_rate is None else current_rate,
                        "unit_of_rate": uor,
                    }
                )
        current_code = ""
        current_desc = []
        current_unit = ""
        current_rate = None

    for line in lines:
        if looks_like_data_start(line):
            seen_basic_rates = True
            if not data_started:
                continue

        if not data_started and seen_basic_rates and re.match(rf"^{CODE_PATTERN}\b", line):
            data_started = True

        if not data_started:
            continue

        if is_noise(line):
            if DEBUG:
                print(f"[SKIP] {line[:100]}")
            continue

        if is_chapter_heading(line):
            flush_record()
            current_chapter = line.title()
            if DEBUG:
                print(f"[CHAP] {current_chapter}")
            continue

        code_match = CODE_LINE_RE.match(line)
        if code_match:
            code = code_match.group("code")
            rest = normalize_spaces(code_match.group("rest"))
            desc, unit, rate = extract_desc_unit_rate(rest)

            if looks_like_section_heading(code, desc, rate):
                flush_record()
                current_chapter = desc.title() if desc else current_chapter
                if DEBUG:
                    print(f"[SECT] {code} -> {current_chapter}")
                continue

            flush_record()
            current_code = code
            if desc:
                current_desc.append(desc)
            if unit:
                current_unit = unit
            if rate is not None:
                current_rate = rate
            if DEBUG:
                print(f"[ITEM] {current_code} unit={current_unit} rate={current_rate}")
            continue

        if current_code:
            desc, unit, rate = extract_desc_unit_rate(line)
            if desc:
                current_desc.append(desc)
            if unit and not current_unit:
                current_unit = unit
            if rate is not None and current_rate is None:
                current_rate = rate

    flush_record()
    return records


def parse_dsr_txt(filepath: str) -> list[dict]:
    path = Path(filepath)
    if not path.exists():
        print(f"ERROR: file not found -> {filepath}")
        sys.exit(1)

    raw_lines: list[str] = []
    used_encoding = None
    for encoding in ("utf-8", "utf-8-sig", "latin-1", "cp1252"):
        try:
            with open(path, "r", encoding=encoding, errors="replace") as f:
                raw_lines = f.readlines()
            used_encoding = encoding
            break
        except Exception:
            continue

    if used_encoding is None:
        print("ERROR: unable to read input with supported encodings")
        sys.exit(1)

    print(f"  Opened with encoding: {used_encoding}")
    print(f"  Total raw lines: {len(raw_lines)}")

    lines = prepare_clean_lines(raw_lines)
    return parse_dsr_lines(lines)


def write_csv(records: list[dict], output_path: str):
    fieldnames = ["chapter", "item_code", "description", "unit", "rate_rs", "unit_of_rate"]
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)
    print(f"\n  Written {len(records)} items -> {output_path}")


def build_quality_report(records: list[dict]) -> dict:
    total = len(records)
    code_counts = Counter(r["item_code"] for r in records if r.get("item_code"))
    duplicate_codes = sorted([code for code, count in code_counts.items() if count > 1])
    chapter_counts = Counter(r.get("chapter", "General") or "General" for r in records)

    missing_code = sum(1 for r in records if not r.get("item_code"))
    missing_desc = sum(1 for r in records if not r.get("description"))
    missing_unit = sum(1 for r in records if not r.get("unit"))
    missing_rate = sum(1 for r in records if r.get("rate_rs") in ("", None))
    invalid_unit = sum(
        1
        for r in records
        if r.get("unit") and normalize_unit(r["unit"]) not in UNIT_CANONICAL
    )

    non_positive_rate = 0
    for r in records:
        rate = r.get("rate_rs")
        if isinstance(rate, (int, float)) and rate <= 0:
            non_positive_rate += 1

    def pct(value: int) -> float:
        return round((value / total) * 100, 2) if total else 0.0

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_records": total,
        "unique_item_codes": len(code_counts),
        "duplicate_item_code_count": len(duplicate_codes),
        "duplicate_item_codes_sample": duplicate_codes[:50],
        "missing": {
            "item_code": {"count": missing_code, "percent": pct(missing_code)},
            "description": {"count": missing_desc, "percent": pct(missing_desc)},
            "unit": {"count": missing_unit, "percent": pct(missing_unit)},
            "rate_rs": {"count": missing_rate, "percent": pct(missing_rate)},
        },
        "invalid_unit_count": invalid_unit,
        "non_positive_rate_count": non_positive_rate,
        "chapter_counts": dict(sorted(chapter_counts.items(), key=lambda kv: kv[0])),
    }


def write_quality_report(report: dict, output_path: str):
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=True, indent=2)
    print(f"  Quality report -> {output_path}")


def print_summary(records: list[dict], report: dict):
    print("\n" + "=" * 64)
    print("  PARSE SUMMARY")
    print("=" * 64)
    print(f"  Total items: {report['total_records']}")
    print(f"  Unique codes: {report['unique_item_codes']}")
    print(f"  Duplicate codes: {report['duplicate_item_code_count']}")
    print(f"  Missing unit: {report['missing']['unit']['count']} ({report['missing']['unit']['percent']}%)")
    print(f"  Missing rate: {report['missing']['rate_rs']['count']} ({report['missing']['rate_rs']['percent']}%)")
    print("-" * 64)

    chapter_counts = report.get("chapter_counts", {})
    for chapter, count in chapter_counts.items():
        print(f"  {chapter[:46]:<46} {count:>6}")

    print("=" * 64)
    print("  Preview (first 5 rows):")
    for row in records[:5]:
        print(f"    [{row['item_code']}] {row['description'][:80]}")
        print(f"      unit={row['unit']} rate={row['rate_rs']} chapter={row['chapter']}")


if __name__ == "__main__":
    input_file = sys.argv[1] if len(sys.argv) > 1 else INPUT_FILE

    print("\n" + "=" * 64)
    print("  DSR Vol 1 Civil 2023 - Text Parser")
    print("=" * 64)
    print(f"  Input : {input_file}")
    print(f"  Output: {OUTPUT_CSV}")
    print(f"  QA    : {OUTPUT_QUALITY_JSON}\n")

    parsed_records = parse_dsr_txt(input_file)
    quality_report = build_quality_report(parsed_records)
    write_csv(parsed_records, OUTPUT_CSV)
    write_quality_report(quality_report, OUTPUT_QUALITY_JSON)
    print_summary(parsed_records, quality_report)
