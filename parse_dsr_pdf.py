"""
DSR Vol 1 Civil 2023 — PDF → JSON + CSV Parser
================================================
Extracts all Schedule of Rate items from the CPWD DSR 2023 Vol 1 PDF
and outputs both a clean CSV and a ready-to-use dsr_data.js file.

Requirements:
    pip install pdfplumber pandas

Usage:
    python parse_dsr_pdf.py                          # uses default filename below
    python parse_dsr_pdf.py DSR_Vol_1_Civil.pdf      # pass PDF as argument
    python parse_dsr_pdf.py DSR_Vol_1_Civil.pdf --pages 10-50  # specific pages

Output files:
    dsr_vol1_raw.csv        — raw extracted rows (for review in Excel)
    dsr_vol1_clean.csv      — cleaned, structured data
    dsr_data_vol1.js        — ready to paste into your website
    dsr_data_vol1.json      — JSON format for any other use
"""

import re
import csv
import json
import sys
import os
import argparse
from pathlib import Path

try:
    import pdfplumber
except ImportError:
    print("\n  ❌  pdfplumber not found.")
    print("     Run:  pip install pdfplumber\n")
    sys.exit(1)

try:
    import pandas as pd
    HAS_PANDAS = True
except ImportError:
    HAS_PANDAS = False
    print("  ⚠  pandas not found — CSV cleaning will be basic.")
    print("     Run:  pip install pandas\n")


# ─── CONFIG ───────────────────────────────────────────────────────────────────
DEFAULT_PDF   = "DSR_Vol_1_Civil.pdf"
OUT_RAW_CSV   = "dsr_vol1_raw.csv"
OUT_CLEAN_CSV = "dsr_vol1_clean.csv"
OUT_JS        = "dsr_data_vol1.js"
OUT_JSON      = "dsr_data_vol1.json"
VOLUME        = "1"
# ──────────────────────────────────────────────────────────────────────────────

# ─── CHAPTER MAPPING (DSR Vol 1 chapter headings → clean names) ───────────────
CHAPTER_MAP = {
    "EARTH":          "Ch.1 — Earthwork",
    "SOILING":        "Ch.2 — Soiling & Lime Concrete",
    "LIME CONCRETE":  "Ch.2 — Soiling & Lime Concrete",
    "CEMENT CONCRET": "Ch.3 — Cement Concrete",
    "REINFORCED":     "Ch.4 — RCC Work",
    "SHUTTERING":     "Ch.5 — Centering & Shuttering",
    "REINFORCEMENT":  "Ch.6 — Reinforcement Steel",
    "BRICK":          "Ch.7 — Brick Masonry",
    "STONE WORK":     "Ch.8 — Stone Work",
    "CLADDING":       "Ch.9 — Cladding",
    "WOOD":           "Ch.10 — Wood & PVC Work",
    "STEEL WORK":     "Ch.11 — Steel Work",
    "FLOORING":       "Ch.12 — Flooring",
    "ROOFING":        "Ch.13 — Roofing",
    "DAMP PROOF":     "Ch.14 — Damp Proof Course",
    "PILE":           "Ch.15 — Pile Work",
    "ALUMINIUM":      "Ch.16 — Aluminium Work",
    "WATER PROOF":    "Ch.17 — Water Proofing",
    "RAIN WATER":     "Ch.18 — Rain Water Harvesting",
    "HERITAGE":       "Ch.19 — Heritage Buildings",
    "GLAZING":        "Ch.20 — Structural Glazing",
    "NEW TECHNOLOG":  "Ch.21 — New Technologies",
    "SANITARY":       "Ch.22 — Sanitary",
    "WATER SUPPLY":   "Ch.23 — Water Supply",
    "DRAINAGE":       "Ch.24 — Drainage",
    "ROAD":           "Ch.25 — Road Work",
    "DISMANTLING":    "Ch.26 — Dismantling",
    "REPAIR":         "Ch.27 — Repairs",
}

# Valid units in DSR
UNITS = {
    "cum", "sqm", "rmt", "kg", "mt", "each", "nos", "lump",
    "litre", "quintal", "set", "pair", "point", "ls",
    "per cum", "per sqm", "per rmt", "per kg",
}

# Regex patterns
RE_ITEM_CODE = re.compile(r'^(\d{1,2}\.\d{1,3}(?:\.\d{1,2})?(?:[a-zA-Z])?)\s*$|^(\d{1,2}\.\d{1,3}(?:\.\d{1,2})?(?:[a-zA-Z])?)\b')
RE_RATE      = re.compile(r'^[\d,]+\.\d{2}$')
RE_RATE_INL  = re.compile(r'([\d,]+\.\d{2})\s*$')
RE_NUMBER    = re.compile(r'^\d+$')
RE_HINDI     = re.compile(r'[\u0900-\u097F]')   # Devanagari unicode range


# ─── HELPERS ──────────────────────────────────────────────────────────────────

def clean_rate(s: str) -> float | None:
    """Convert '1,23,456.78' → 123456.78, or return None if not a rate."""
    try:
        return round(float(str(s).replace(',', '').strip()), 2)
    except (ValueError, AttributeError):
        return None


def is_rate(s: str) -> bool:
    if not s:
        return False
    return bool(RE_RATE.match(str(s).strip()))


def is_unit(s: str) -> bool:
    if not s:
        return False
    return str(s).strip().lower() in UNITS


def has_hindi(s: str) -> bool:
    return bool(RE_HINDI.search(str(s)))


def is_header_row(row: list) -> bool:
    """Detect table header rows like 'S.No | Description | Unit | Rate'."""
    if not row:
        return False
    combined = " ".join(str(c) for c in row if c).lower()
    header_keywords = ["description of item", "s.no", "sl.no", "unit rate",
                       "rate in rs", "schedule no", "item no"]
    return any(kw in combined for kw in header_keywords)


def is_chapter_heading(row: list) -> str | None:
    """If row looks like a chapter heading, return the clean chapter name."""
    if not row:
        return None
    # Chapter rows usually span full width — one cell filled, others empty
    non_empty = [c for c in row if c and str(c).strip()]
    if len(non_empty) != 1:
        return None
    text = str(non_empty[0]).strip().upper()
    if len(text) < 4 or len(text) > 120:
        return None
    for keyword, chapter_name in CHAPTER_MAP.items():
        if keyword in text:
            return chapter_name
    return None


def guess_chapter_from_code(code: str) -> str:
    """Fallback: derive chapter from item code prefix."""
    try:
        prefix = int(code.split('.')[0])
        chapters = [
            "Ch.1 — Earthwork", "Ch.2 — Soiling & Lime Concrete",
            "Ch.3 — Cement Concrete", "Ch.4 — RCC Work",
            "Ch.5 — Centering & Shuttering", "Ch.6 — Reinforcement Steel",
            "Ch.7 — Brick Masonry", "Ch.8 — Stone Work",
            "Ch.9 — Cladding", "Ch.10 — Wood & PVC Work",
            "Ch.11 — Steel Work", "Ch.12 — Flooring",
            "Ch.13 — Roofing",
        ]
        if 1 <= prefix <= len(chapters):
            return chapters[prefix - 1]
    except (ValueError, IndexError):
        pass
    return "General"


# ─── COLUMN DETECTOR ─────────────────────────────────────────────────────────

def detect_columns(sample_rows: list) -> dict:
    """
    Auto-detect which column index maps to:
    code, description, unit, rate
    by sampling the first 30 non-header rows.
    """
    if not sample_rows:
        return {"code": 0, "desc": 1, "unit": 2, "rate": 3}

    num_cols = max(len(r) for r in sample_rows)
    col_scores = {
        "code": {},
        "unit": {},
        "rate": {},
    }

    for row in sample_rows[:30]:
        for i, cell in enumerate(row):
            if not cell:
                continue
            s = str(cell).strip()
            if RE_ITEM_CODE.match(s):
                col_scores["code"][i] = col_scores["code"].get(i, 0) + 1
            if is_unit(s):
                col_scores["unit"][i] = col_scores["unit"].get(i, 0) + 1
            if is_rate(s):
                col_scores["rate"][i] = col_scores["rate"].get(i, 0) + 1

    def best(scores):
        return max(scores, key=scores.get) if scores else None

    code_col = best(col_scores["code"]) or 0
    unit_col = best(col_scores["unit"])
    rate_col = best(col_scores["rate"])

    # Description is the widest text column — not code/unit/rate
    special = {c for c in [code_col, unit_col, rate_col] if c is not None}
    desc_col = None
    max_len = 0
    for row in sample_rows[:20]:
        for i, cell in enumerate(row):
            if i in special or not cell:
                continue
            s = str(cell).strip()
            if len(s) > max_len and not has_hindi(s):
                max_len = len(s)
                desc_col = i

    result = {
        "code": code_col,
        "desc": desc_col if desc_col is not None else 1,
        "unit": unit_col if unit_col is not None else 2,
        "rate": rate_col if rate_col is not None else 3,
    }
    print(f"    Auto-detected columns: {result}")
    return result


# ─── MAIN EXTRACTOR ──────────────────────────────────────────────────────────

def extract_from_pdf(pdf_path: str, page_range: tuple = None) -> list[dict]:
    """
    Open PDF, iterate pages, extract tables, return list of item dicts.
    """
    records      = []
    raw_rows     = []
    current_ch   = "General"
    pending_desc = []  # accumulate multi-line descriptions
    pending_code = None
    pending_unit = ""
    col_map      = None

    print(f"\n  Opening: {pdf_path}")

    with pdfplumber.open(pdf_path) as pdf:
        total_pages = len(pdf.pages)
        print(f"  Total pages: {total_pages}")

        start_p = (page_range[0] - 1) if page_range else 0
        end_p   = page_range[1] if page_range else total_pages

        for page_num in range(start_p, min(end_p, total_pages)):
            page = pdf.pages[page_num]
            print(f"  Page {page_num + 1}/{total_pages} ...", end="\r")

            # ── Strategy 1: extract_table (bordered tables) ──────────────
            tables = page.extract_tables({
                "vertical_strategy":   "lines",
                "horizontal_strategy": "lines",
                "snap_tolerance":      4,
                "join_tolerance":      4,
            })

            # ── Strategy 2: fallback to text if no table found ───────────
            if not tables:
                tables = page.extract_tables({
                    "vertical_strategy":   "text",
                    "horizontal_strategy": "lines",
                    "snap_tolerance":      6,
                })

            for table in tables:
                if not table:
                    continue

                # Auto-detect columns from first page with data
                if col_map is None:
                    data_rows = [r for r in table if not is_header_row(r)]
                    if data_rows:
                        col_map = detect_columns(data_rows)

                for row in table:
                    if not row or all(not c for c in row):
                        continue

                    raw_rows.append(row)   # save for raw CSV

                    # Skip header rows
                    if is_header_row(row):
                        continue

                    # Check for chapter heading
                    ch = is_chapter_heading(row)
                    if ch:
                        current_ch = ch
                        continue

                    if col_map is None:
                        continue

                    # ── Extract cells using detected column positions ─────
                    def safe_get(idx):
                        if idx is None or idx >= len(row):
                            return ""
                        val = row[idx]
                        return str(val).strip() if val else ""

                    code_raw = safe_get(col_map["code"])
                    desc_raw = safe_get(col_map["desc"])
                    unit_raw = safe_get(col_map["unit"])
                    rate_raw = safe_get(col_map["rate"])

                    # Skip rows with Hindi in description
                    if has_hindi(desc_raw):
                        desc_raw = ""

                    # ── New item starts ───────────────────────────────────
                    code_match = RE_ITEM_CODE.match(code_raw)
                    if code_match:
                        # Save pending item first
                        if pending_code:
                            full_desc = " ".join(pending_desc).strip()
                            full_desc = re.sub(r'\s+', ' ', full_desc)
                            ch_name   = current_ch or guess_chapter_from_code(pending_code)
                            unit      = pending_unit or ""
                            uor       = f"per {unit}" if unit and not unit.lower().startswith("per") else unit
                            records.append({
                                "vol":          VOLUME,
                                "chapter":      ch_name,
                                "item_code":    pending_code,
                                "description":  full_desc,
                                "unit":         unit,
                                "rate_rs":      pending_rate,
                                "unit_of_rate": uor,
                            })

                        pending_code = code_raw.strip()
                        pending_desc = [desc_raw] if desc_raw else []
                        pending_unit = unit_raw.lower() if is_unit(unit_raw) else ""
                        pending_rate = clean_rate(rate_raw) if is_rate(rate_raw) else None

                        # Sometimes rate is inline in description
                        if pending_rate is None and desc_raw:
                            inl = RE_RATE_INL.search(desc_raw)
                            if inl:
                                pending_rate = clean_rate(inl.group(1))

                    # ── Continuation row (description wraps to next line) ─
                    elif pending_code:
                        if desc_raw and not has_hindi(desc_raw):
                            pending_desc.append(desc_raw)
                        if not pending_unit and is_unit(unit_raw):
                            pending_unit = unit_raw.lower()
                        if pending_rate is None and is_rate(rate_raw):
                            pending_rate = clean_rate(rate_raw)

    # Flush last item
    if pending_code:
        full_desc = " ".join(pending_desc).strip()
        full_desc = re.sub(r'\s+', ' ', full_desc)
        records.append({
            "vol":          VOLUME,
            "chapter":      current_ch,
            "item_code":    pending_code,
            "description":  full_desc,
            "unit":         pending_unit,
            "rate_rs":      pending_rate,
            "unit_of_rate": f"per {pending_unit}" if pending_unit else "",
        })

    print(f"\n  Extracted {len(records)} items from {len(raw_rows)} raw rows")
    return records, raw_rows


# ─── POST-PROCESS / CLEAN ────────────────────────────────────────────────────

def clean_records(records: list[dict]) -> list[dict]:
    """Apply post-processing cleanup to all records."""
    cleaned = []
    for r in records:
        # Clean description
        desc = r["description"]
        desc = re.sub(r'\s+', ' ', desc).strip()
        desc = re.sub(r'[^\x20-\x7E\u0900-\u097F]', '', desc)  # remove non-printable
        desc = re.sub(r'[\u0900-\u097F]+', '', desc)            # remove Hindi
        desc = desc.strip(' .,;-')

        # Clean unit
        unit = str(r["unit"]).strip().lower()
        unit_map = {
            "cu.m": "cum", "cu m": "cum", "m3": "cum",
            "sq.m": "sqm", "sq m": "sqm", "m2": "sqm",
            "r.m":  "rmt", "r.mt": "rmt", "rm": "rmt", "lm": "rmt",
            "kgs":  "kg",  "kgm": "kg",
            "no":   "nos", "no.": "nos", "number": "nos",
            "ea":   "each",
        }
        unit = unit_map.get(unit, unit)

        # Skip records with no description or obvious garbage
        if len(desc) < 5:
            continue
        if re.match(r'^[\d\s\.]+$', desc):
            continue

        cleaned.append({
            **r,
            "description":  desc,
            "unit":         unit,
            "unit_of_rate": f"per {unit}" if unit and not unit.startswith("per") else unit,
        })

    return cleaned


# ─── OUTPUT WRITERS ──────────────────────────────────────────────────────────

def write_raw_csv(raw_rows: list, path: str):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["col0","col1","col2","col3","col4","col5","col6","col7"])
        for row in raw_rows:
            # Pad/trim to 8 cols
            padded = (list(row) + [""] * 8)[:8]
            writer.writerow(padded)
    print(f"  ✅ Raw CSV  → {path}  ({len(raw_rows)} rows)")


def write_clean_csv(records: list[dict], path: str):
    fields = ["vol","chapter","item_code","description","unit","rate_rs","unit_of_rate"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)
    print(f"  ✅ Clean CSV → {path}  ({len(records)} items)")


def write_json(records: list[dict], path: str):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)
    print(f"  ✅ JSON      → {path}")


def write_js(records: list[dict], path: str):
    """Write as JavaScript array — paste directly into your website."""
    lines = ["// DSR 2023 Vol 1 Civil — Auto-generated by parse_dsr_pdf.py",
             "// CPWD Delhi Schedule of Rates 2023",
             f"// Total items: {len(records)}",
             "",
             "const DSR_DATA_VOL1 = ["]

    for r in records:
        rate_val = r['rate_rs'] if r['rate_rs'] is not None else 0
        line = (
            f"  {{vol:'{r['vol']}', ch:{json.dumps(r['chapter'])}, "
            f"code:{json.dumps(r['item_code'])}, "
            f"desc:{json.dumps(r['description'])}, "
            f"unit:{json.dumps(r['unit'])}, "
            f"rate:{rate_val}, "
            f"uor:{json.dumps(r['unit_of_rate'])}}},"
        )
        lines.append(line)

    lines.append("];")
    lines.append("")
    lines.append("// Export for use")
    lines.append("if (typeof module !== 'undefined') module.exports = DSR_DATA_VOL1;")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"  ✅ JS file   → {path}  (paste into your website)")


def print_summary(records: list[dict]):
    print("\n" + "═" * 65)
    print("  EXTRACTION SUMMARY")
    print("═" * 65)

    chapters = {}
    missing_rate = 0
    missing_unit = 0

    for r in records:
        ch = r["chapter"]
        chapters[ch] = chapters.get(ch, 0) + 1
        if not r["rate_rs"]:
            missing_rate += 1
        if not r["unit"]:
            missing_unit += 1

    for ch, count in chapters.items():
        bar = "█" * min(count, 30)
        print(f"  {ch[:40]:<40} {count:>4}  {bar}")

    print("─" * 65)
    print(f"  {'TOTAL ITEMS':<40} {len(records):>4}")
    print(f"  {'Missing rate (needs manual fix)':<40} {missing_rate:>4}")
    print(f"  {'Missing unit (needs manual fix)':<40} {missing_unit:>4}")
    print("═" * 65)

    print("\n  PREVIEW — First 3 items:\n")
    for r in records[:3]:
        print(f"  [{r['item_code']}]  {r['description'][:70]}")
        print(f"           Unit: {r['unit']}   Rate: ₹{r['rate_rs']}   Chapter: {r['chapter']}")
        print()


# ─── CLI ─────────────────────────────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="Parse CPWD DSR 2023 Vol 1 PDF → CSV + JSON + JS"
    )
    parser.add_argument(
        "pdf", nargs="?", default=DEFAULT_PDF,
        help=f"Path to DSR PDF (default: {DEFAULT_PDF})"
    )
    parser.add_argument(
        "--pages", type=str, default=None,
        help="Page range e.g. --pages 10-80  (useful for testing)"
    )
    parser.add_argument(
        "--no-js", action="store_true",
        help="Skip writing the .js output file"
    )
    return parser.parse_args()


# ─── ENTRY POINT ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    args = parse_args()

    print("\n" + "═" * 65)
    print("  DSR Vol 1 Civil 2023 — PDF Parser")
    print("  CPWD Delhi Schedule of Rates")
    print("═" * 65)

    page_range = None
    if args.pages:
        try:
            parts = args.pages.split("-")
            page_range = (int(parts[0]), int(parts[1]))
            print(f"  Page range: {page_range[0]} – {page_range[1]}")
        except Exception:
            print(f"  ⚠  Invalid --pages format, processing all pages.")

    # ── Extract ──────────────────────────────────────────────────
    records, raw_rows = extract_from_pdf(args.pdf, page_range)

    if not records:
        print("\n  ❌  No records extracted.")
        print("     Check that the PDF has a text layer (not scanned).")
        print("     Try: pip install pdfplumber  and re-run.\n")
        sys.exit(1)

    # ── Clean ─────────────────────────────────────────────────────
    print("\n  Cleaning records...")
    cleaned = clean_records(records)
    print(f"  Records after cleaning: {len(cleaned)} (removed {len(records)-len(cleaned)} noise rows)")

    # ── Summary ──────────────────────────────────────────────────
    print_summary(cleaned)

    # ── Write outputs ─────────────────────────────────────────────
    print("  Writing output files...")
    write_raw_csv(raw_rows, OUT_RAW_CSV)
    write_clean_csv(cleaned, OUT_CLEAN_CSV)
    write_json(cleaned, OUT_JSON)
    if not args.no_js:
        write_js(cleaned, OUT_JS)

    print("\n  ✅ Done! Next steps:")
    print(f"     1. Open {OUT_CLEAN_CSV} in Excel — review & fix blank rates")
    print(f"     2. Use {OUT_JS} directly in your website (replace DSR_DATA)")
    print(f"     3. Upload {OUT_CLEAN_CSV} back to Claude for Vol 2 merge\n")
