"""
OCR table extraction pipeline for scanned DSR PDFs.

This script extracts text lines from scanned pages using Tesseract OCR,
then applies embedded parsing logic to generate structured records.

Usage:
    python parse_dsr_ocr.py
    python parse_dsr_ocr.py --inputs Schedule_of_Rates_Vol_1_Civil.pdf Schedule_of_Rates_Vol_2_Civil.pdf
    python parse_dsr_ocr.py --pages 1-20 --max-pages 10 --save-ocr-text

Requirements:
    pip install pytesseract pdf2image Pillow

System dependencies:
    1) Tesseract OCR binary installed and available in PATH.
    2) Poppler installed (pdf2image needs pdftoppm).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

try:
    import pytesseract
    from pytesseract import Output
except Exception:
    print("ERROR: pytesseract is not installed. Run: pip install pytesseract")
    sys.exit(1)

try:
    from pdf2image import convert_from_path, pdfinfo_from_path
    from pdf2image.exceptions import PDFInfoNotInstalledError
except Exception:
    print("ERROR: pdf2image is not installed. Run: pip install pdf2image")
    sys.exit(1)


DEFAULT_INPUTS = [
    "Schedule_of_Rates_Vol_1_Civil.pdf",
    "Schedule_of_Rates_Vol_2_Civil.pdf",
]

VOL1_SUBHEADS = {
    1: "Carriage of Materials",
    2: "Earth Work",
    3: "Mortar",
    4: "Concrete Work",
    5: "Reinforced Cement Concrete",
    6: "Masonry Work",
    7: "Stone Work",
    8: "Cladding Work",
    9: "Wood and PVC Work",
    10: "Steel Work",
    11: "Flooring",
    12: "Roofing",
}

VOL2_SUBHEADS = {
    13: "Finishing",
    14: "Repairs to Building",
    15: "Dismantling and Demolishing",
    16: "Road Work",
    17: "Sanitary Installations",
    18: "Water Supply",
    19: "Drainage",
    20: "Pile Work",
    21: "Aluminium Work",
    22: "Water Proofing",
    23: "Rain Water Harvesting & Tubewells",
    24: "Conservation of Heritage Buildings",
    25: "Structural Glazing Aluminium Composite Panel",
    26: "New Technologies and Materials",
}

VOL1_BASE_CATEGORIES = [
    "Hire Charges of Plants & Machinery",
    "Labour",
    "Materials",
]

VOL2_EXTRA_CATEGORIES = [
    "General",
    "Cement Consumption Statement",
    "Bitumen Consumption Statement",
]

VOL1_ALLOWED_CHAPTERS = set(VOL1_BASE_CATEGORIES) | set(VOL1_SUBHEADS.values())
VOL2_ALLOWED_CHAPTERS = set(VOL2_EXTRA_CATEGORIES) | set(VOL2_SUBHEADS.values())

VOL1_FALLBACK_KEYWORDS = [
    ("hire charges", "Hire Charges of Plants & Machinery"),
    ("labour", "Labour"),
    ("materials", "Materials"),
    ("carriage", "Carriage of Materials"),
    ("earth", "Earth Work"),
    ("mortar", "Mortar"),
    ("concrete", "Concrete Work"),
    ("reinforced", "Reinforced Cement Concrete"),
    ("masonry", "Masonry Work"),
    ("stone", "Stone Work"),
    ("cladding", "Cladding Work"),
    ("wood", "Wood and PVC Work"),
    ("p.v.c", "Wood and PVC Work"),
    ("pvc", "Wood and PVC Work"),
    ("steel", "Steel Work"),
    ("floor", "Flooring"),
    ("roof", "Roofing"),
]

VOL2_FALLBACK_KEYWORDS = [
    ("finishing", "Finishing"),
    ("repairs", "Repairs to Building"),
    ("dismantling", "Dismantling and Demolishing"),
    ("demolishing", "Dismantling and Demolishing"),
    ("road", "Road Work"),
    ("sanitary", "Sanitary Installations"),
    ("water supply", "Water Supply"),
    ("drainage", "Drainage"),
    ("pile", "Pile Work"),
    ("aluminium", "Aluminium Work"),
    ("water proof", "Water Proofing"),
    ("rain water", "Rain Water Harvesting & Tubewells"),
    ("tubewell", "Rain Water Harvesting & Tubewells"),
    ("heritage", "Conservation of Heritage Buildings"),
    ("structural glazing", "Structural Glazing Aluminium Composite Panel"),
    ("new technologies", "New Technologies and Materials"),
]

# Embedded parsing core from parse_dsr_vol1.py
CORE_DEBUG = False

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
            if CORE_DEBUG:
                print(f"[SKIP] {line[:100]}")
            continue

        if is_chapter_heading(line):
            flush_record()
            current_chapter = line.title()
            if CORE_DEBUG:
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
                if CORE_DEBUG:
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
            if CORE_DEBUG:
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


@dataclass
class OcrWord:
    text: str
    x: int
    y: int
    w: int
    h: int
    conf: float

    @property
    def y_center(self) -> float:
        return self.y + (self.h / 2.0)


def normalize_token(text: str) -> str:
    text = text.strip()
    text = text.replace("\u2018", "'").replace("\u2019", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2013", "-").replace("\u2014", "-")
    text = text.replace("\u00b7", ".")
    text = text.replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def parse_page_range(page_range: str | None) -> tuple[int, int] | None:
    if not page_range:
        return None
    match = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", page_range)
    if not match:
        raise ValueError("Invalid --pages format. Use start-end, e.g. 1-25")
    start, end = int(match.group(1)), int(match.group(2))
    if start < 1 or end < start:
        raise ValueError("Invalid --pages values")
    return (start, end)


def detect_volume_label(pdf_path: Path) -> str:
    name = pdf_path.name.lower()
    match = re.search(r"vol[\s_\-]*(\d+)", name)
    if match:
        return f"Vol {match.group(1)}"
    return "Vol Unknown"


def infer_subhead_number(item_code: str) -> int | None:
    code = (item_code or "").strip()
    if not code:
        return None

    dotted = re.match(r"^(\d{1,2})\.", code)
    if dotted:
        return int(dotted.group(1))

    if not code.isdigit():
        return None

    if len(code) == 4 and code.startswith("0"):
        return None

    if len(code) >= 3:
        first_two = int(code[:2])
        if 10 <= first_two <= 26:
            return first_two

        first_one = int(code[0])
        if 1 <= first_one <= 9:
            return first_one

    return None


def infer_subhead_from_fallback(fallback: str) -> int | None:
    text = (fallback or "").strip().lower()
    if not text:
        return None
    match = re.search(r"sub\s*head\s*:\s*(\d{1,2})", text)
    if not match:
        return None
    return int(match.group(1))


def map_chapter_from_fallback(volume_lc: str, fallback: str) -> str | None:
    text = (fallback or "").strip().lower()
    if not text:
        return None

    subhead = infer_subhead_from_fallback(text)
    if subhead is not None:
        if "vol 1" in volume_lc and subhead in VOL1_SUBHEADS:
            return VOL1_SUBHEADS[subhead]
        if "vol 2" in volume_lc and subhead in VOL2_SUBHEADS:
            return VOL2_SUBHEADS[subhead]

    keyword_map = VOL1_FALLBACK_KEYWORDS if "vol 1" in volume_lc else VOL2_FALLBACK_KEYWORDS
    for keyword, chapter in keyword_map:
        if keyword in text:
            return chapter

    return None


def normalize_label(text: str) -> str:
    lowered = (text or "").strip().lower()
    lowered = lowered.replace("&", " and ")
    lowered = re.sub(r"[^a-z0-9]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def map_statement_chapter(volume_lc: str, item_code: str, fallback: str) -> str | None:
    if "vol 2" not in volume_lc:
        return None

    text = (fallback or "").strip().lower()
    sub_from_fallback = infer_subhead_from_fallback(text)
    sub_from_code = infer_subhead_number(item_code)

    if "bitumen consumption" in text or "statement d" in text:
        return "Bitumen Consumption Statement"

    if "coefficient" in text or "cement consumption" in text or "statement c" in text:
        return "Cement Consumption Statement"

    if sub_from_fallback is not None and 1 <= sub_from_fallback <= 12:
        return "Cement Consumption Statement"

    if sub_from_code is not None and 1 <= sub_from_code <= 12:
        return "Cement Consumption Statement"

    return None


def map_known_allowed_label(volume_lc: str, fallback: str) -> str | None:
    normalized = normalize_label(fallback)
    if not normalized:
        return None

    allowed = VOL1_ALLOWED_CHAPTERS if "vol 1" in volume_lc else VOL2_ALLOWED_CHAPTERS
    for chapter in sorted(allowed, key=len, reverse=True):
        chapter_norm = normalize_label(chapter)
        if normalized == chapter_norm or chapter_norm in normalized:
            return chapter
    return None


def canonical_chapter(item_code: str, volume: str, fallback: str) -> str:
    code = (item_code or "").strip()
    volume_lc = (volume or "").lower()

    if "vol 1" in volume_lc and code.isdigit() and len(code) == 4:
        code_num = int(code)
        if code_num < 100:
            return "Hire Charges of Plants & Machinery"
        if code_num < 200:
            return "Labour"
        return "Materials"

    subhead = infer_subhead_number(code)
    if subhead is not None:
        if "vol 1" in volume_lc and subhead in VOL1_SUBHEADS:
            return VOL1_SUBHEADS[subhead]
        if "vol 2" in volume_lc and subhead in VOL2_SUBHEADS:
            return VOL2_SUBHEADS[subhead]

    fallback_mapped = map_chapter_from_fallback(volume_lc, fallback)
    if fallback_mapped:
        return fallback_mapped

    statement_mapped = map_statement_chapter(volume_lc, code, fallback)
    if statement_mapped:
        return statement_mapped

    allowed_label = map_known_allowed_label(volume_lc, fallback)
    if allowed_label:
        return allowed_label

    if "vol 1" in volume_lc:
        return "Materials"

    if "vol 2" in volume_lc:
        return "General"

    return "General"


def get_pdf_page_count(pdf_path: Path) -> int:
    info = pdfinfo_from_path(str(pdf_path))
    return int(info.get("Pages", 0))


def extract_words_from_image(image, conf_threshold: float, lang: str, tesseract_config: str) -> list[OcrWord]:
    data = pytesseract.image_to_data(
        image,
        output_type=Output.DICT,
        lang=lang,
        config=tesseract_config,
    )

    words: list[OcrWord] = []
    count = len(data.get("text", []))
    for i in range(count):
        text = normalize_token(data["text"][i])
        if not text:
            continue

        conf_raw = str(data.get("conf", ["-1"])[i]).strip()
        try:
            conf = float(conf_raw)
        except ValueError:
            continue
        if conf < conf_threshold:
            continue

        words.append(
            OcrWord(
                text=text,
                x=int(data["left"][i]),
                y=int(data["top"][i]),
                w=int(data["width"][i]),
                h=int(data["height"][i]),
                conf=conf,
            )
        )
    return words


def group_words_into_lines(words: list[OcrWord], y_tolerance: int) -> list[str]:
    if not words:
        return []

    sorted_words = sorted(words, key=lambda w: (w.y_center, w.x))
    groups: list[list[OcrWord]] = []
    group_centers: list[float] = []

    for word in sorted_words:
        placed = False
        for idx, center in enumerate(group_centers):
            if abs(word.y_center - center) <= y_tolerance:
                groups[idx].append(word)
                group_centers[idx] = (group_centers[idx] + word.y_center) / 2.0
                placed = True
                break

        if not placed:
            groups.append([word])
            group_centers.append(word.y_center)

    line_texts: list[str] = []
    ordered = sorted(zip(group_centers, groups), key=lambda item: item[0])

    for _, group in ordered:
        ordered_words = sorted(group, key=lambda w: w.x)
        parts: list[str] = []
        for word in ordered_words:
            if not parts:
                parts.append(word.text)
            else:
                parts.append(" ")
                parts.append(word.text)
        line = normalize_token("".join(parts))
        if line:
            line_texts.append(line)

    return line_texts


def ocr_pdf_to_lines(
    pdf_path: Path,
    dpi: int,
    page_range: tuple[int, int] | None,
    max_pages: int | None,
    conf_threshold: float,
    y_tolerance: int,
    lang: str,
    tesseract_config: str,
) -> tuple[list[str], dict]:
    total_pages = get_pdf_page_count(pdf_path)
    if total_pages <= 0:
        raise RuntimeError(f"Could not determine page count for {pdf_path.name}")

    start_page = page_range[0] if page_range else 1
    end_page = page_range[1] if page_range else total_pages
    end_page = min(end_page, total_pages)

    page_numbers = list(range(start_page, end_page + 1))
    if max_pages is not None and max_pages > 0:
        page_numbers = page_numbers[:max_pages]

    all_lines: list[str] = []
    ocr_pages = 0
    total_words = 0

    for page_no in page_numbers:
        images = convert_from_path(
            str(pdf_path),
            dpi=dpi,
            first_page=page_no,
            last_page=page_no,
            grayscale=True,
            thread_count=1,
            fmt="png",
        )
        if not images:
            continue

        words = extract_words_from_image(
            images[0],
            conf_threshold=conf_threshold,
            lang=lang,
            tesseract_config=tesseract_config,
        )
        lines = group_words_into_lines(words, y_tolerance=y_tolerance)

        all_lines.extend(lines)
        ocr_pages += 1
        total_words += len(words)

        print(f"  OCR page {page_no}: {len(lines)} lines, {len(words)} words")

    stats = {
        "input_pdf": pdf_path.name,
        "total_pdf_pages": total_pages,
        "ocr_pages_processed": ocr_pages,
        "ocr_lines_extracted": len(all_lines),
        "ocr_words_kept": total_words,
        "dpi": dpi,
        "conf_threshold": conf_threshold,
        "y_tolerance": y_tolerance,
        "lang": lang,
        "tesseract_config": tesseract_config,
    }
    return all_lines, stats


def write_records_csv(records: list[dict], output_path: Path):
    fieldnames = ["volume", "chapter", "item_code", "description", "unit", "rate_rs", "unit_of_rate"]
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)


def write_json(data: dict, output_path: Path):
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=True, indent=2)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OCR-based table extraction for DSR scanned PDFs")
    parser.add_argument("--inputs", nargs="+", default=DEFAULT_INPUTS, help="Input PDF files")
    parser.add_argument("--output-dir", default="ocr_output", help="Directory for generated outputs")
    parser.add_argument("--dpi", type=int, default=350, help="Image render DPI for OCR")
    parser.add_argument("--pages", type=str, default=None, help="Page range, e.g. 1-20")
    parser.add_argument("--max-pages", type=int, default=None, help="Limit pages for quick test runs")
    parser.add_argument("--conf-threshold", type=float, default=35.0, help="Min OCR confidence")
    parser.add_argument("--y-tolerance", type=int, default=12, help="Vertical tolerance for line grouping")
    parser.add_argument("--lang", type=str, default="eng", help="Tesseract OCR language")
    parser.add_argument("--tesseract-cmd", type=str, default=None, help="Optional full path to tesseract.exe")
    parser.add_argument(
        "--tesseract-config",
        type=str,
        default="--oem 1 --psm 6",
        help="Raw Tesseract config string",
    )
    parser.add_argument("--save-ocr-text", action="store_true", help="Save line-level OCR text dump")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if args.tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = args.tesseract_cmd

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    page_range = parse_page_range(args.pages)

    print("\n" + "=" * 72)
    print("  DSR OCR Extractor")
    print("=" * 72)
    print(f"  Output directory : {output_dir}")
    print(f"  Inputs           : {', '.join(args.inputs)}")
    print(f"  DPI              : {args.dpi}")
    print(f"  OCR conf >=      : {args.conf_threshold}")
    if page_range:
        print(f"  Pages            : {page_range[0]}-{page_range[1]}")
    if args.max_pages:
        print(f"  Max pages        : {args.max_pages}")

    all_records: list[dict] = []

    for input_item in args.inputs:
        pdf_path = Path(input_item)
        if not pdf_path.exists():
            print(f"\nERROR: Input not found: {pdf_path}")
            return 1

        volume = detect_volume_label(pdf_path)
        print("\n" + "-" * 72)
        print(f"Processing {pdf_path.name} ({volume})")
        print("-" * 72)

        try:
            ocr_lines, ocr_stats = ocr_pdf_to_lines(
                pdf_path=pdf_path,
                dpi=args.dpi,
                page_range=page_range,
                max_pages=args.max_pages,
                conf_threshold=args.conf_threshold,
                y_tolerance=args.y_tolerance,
                lang=args.lang,
                tesseract_config=args.tesseract_config,
            )
        except PDFInfoNotInstalledError:
            print("\nERROR: Poppler is not installed or not in PATH.")
            print("Install Poppler for Windows and ensure pdftoppm is available in PATH.")
            return 1
        except pytesseract.TesseractNotFoundError:
            print("\nERROR: Tesseract OCR binary not found.")
            print("Install Tesseract and add it to PATH, or pass --tesseract-cmd.")
            return 1

        if args.save_ocr_text:
            text_dump = output_dir / f"{pdf_path.stem}_ocr_lines.txt"
            text_dump.write_text("\n".join(ocr_lines), encoding="utf-8")
            print(f"  Saved OCR lines -> {text_dump.name}")

        # The shared parser starts after a known marker and first item code.
        # Prepending this marker keeps Vol 1 behavior and unlocks Vol 2 parsing.
        prepared_lines = prepare_clean_lines(["BASIC RATES", *ocr_lines])
        parsed = parse_dsr_lines(prepared_lines)

        records_with_volume: list[dict] = []
        for row in parsed:
            item = dict(row)
            item["volume"] = volume
            item["chapter"] = canonical_chapter(
                item_code=item.get("item_code", ""),
                volume=volume,
                fallback=item.get("chapter", "General"),
            )
            records_with_volume.append(item)

        all_records.extend(records_with_volume)

        stem = pdf_path.stem.lower()
        csv_path = output_dir / f"{stem}_ocr_parsed.csv"
        report_path = output_dir / f"{stem}_ocr_quality_report.json"

        write_records_csv(records_with_volume, csv_path)

        report = build_quality_report(records_with_volume)
        report["ocr"] = ocr_stats
        report["volume"] = volume
        report["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(report, report_path)

        print(f"  Parsed records   : {len(records_with_volume)}")
        print(f"  Output CSV       : {csv_path.name}")
        print(f"  Quality report   : {report_path.name}")

    if all_records:
        combined_csv = output_dir / "dsr_combined_ocr_parsed.csv"
        combined_report = output_dir / "dsr_combined_ocr_quality_report.json"

        write_records_csv(all_records, combined_csv)
        report = build_quality_report(all_records)
        report["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
        report["source_pdfs"] = args.inputs
        write_json(report, combined_report)

        print("\n" + "=" * 72)
        print(f"Combined records   : {len(all_records)}")
        print(f"Combined CSV       : {combined_csv}")
        print(f"Combined report    : {combined_report}")
        print("=" * 72)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
