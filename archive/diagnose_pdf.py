"""
DSR PDF Diagnostic Tool
========================
Run this FIRST before the main parser to understand exactly what
pdfplumber sees in your PDF — text, lines, tables, layout.

Usage:
    python diagnose_pdf.py Schedule_of_Rates_Vol_1_Civil.pdf

It will print a detailed report and save a sample to diagnose_output.txt
"""

import sys
import json
from pathlib import Path

try:
    import pdfplumber
except ImportError:
    print("Run: pip install pdfplumber")
    sys.exit(1)

PDF_FILE    = sys.argv[1] if len(sys.argv) > 1 else "Schedule_of_Rates_Vol_1_Civil.pdf"
TEST_PAGES  = [5, 6, 7, 8, 9, 10]   # pages to inspect (1-indexed)
OUT_FILE    = "diagnose_output.txt"

lines_out = []

def log(msg=""):
    print(msg)
    lines_out.append(str(msg))

log("=" * 70)
log(f"  DSR PDF DIAGNOSTIC")
log(f"  File: {PDF_FILE}")
log("=" * 70)

with pdfplumber.open(PDF_FILE) as pdf:
    total = len(pdf.pages)
    log(f"\n  Total pages: {total}")
    log(f"  Testing pages: {TEST_PAGES}\n")

    for page_num in TEST_PAGES:
        if page_num > total:
            continue

        page = pdf.pages[page_num - 1]   # 0-indexed
        log("─" * 70)
        log(f"  PAGE {page_num}  (size: {round(page.width)} x {round(page.height)} pts)")
        log("─" * 70)

        # ── 1. RAW TEXT (most important) ─────────────────────────────────
        raw_text = page.extract_text()
        if raw_text:
            log(f"\n  [RAW TEXT] First 800 chars:")
            log("  " + raw_text[:800].replace('\n', '\n  '))
        else:
            log("\n  [RAW TEXT] ❌ NONE — page may be image/scanned")

        # ── 2. WORDS with positions ───────────────────────────────────────
        words = page.extract_words()
        log(f"\n  [WORDS] Found {len(words)} words on page")
        if words:
            log(f"  First 10 words with positions:")
            for w in words[:10]:
                log(f"    x0={round(w['x0'],1):>6}  top={round(w['top'],1):>6}  "
                    f"text='{w['text']}'")

        # ── 3. LINES / RULES (table borders) ─────────────────────────────
        h_lines = [l for l in page.horizontal_edges if l.get('width', 0) > 0 or l.get('linewidth', 0) > 0]
        v_lines = [l for l in page.vertical_edges   if l.get('width', 0) > 0 or l.get('linewidth', 0) > 0]
        log(f"\n  [LINES] Horizontal: {len(h_lines)}  |  Vertical: {len(v_lines)}")
        if h_lines:
            log(f"  Sample H-lines: {h_lines[:3]}")
        if v_lines:
            log(f"  Sample V-lines: {v_lines[:3]}")

        # ── 4. TABLE EXTRACTION — try every strategy ──────────────────────
        log(f"\n  [TABLE STRATEGIES]")

        strategies = [
            ("lines",        {"vertical_strategy": "lines",  "horizontal_strategy": "lines"}),
            ("lines_strict", {"vertical_strategy": "lines",  "horizontal_strategy": "lines",
                              "snap_tolerance": 3, "join_tolerance": 3}),
            ("text+lines",   {"vertical_strategy": "text",   "horizontal_strategy": "lines"}),
            ("text+text",    {"vertical_strategy": "text",   "horizontal_strategy": "text",
                              "min_words_vertical": 2, "min_words_horizontal": 1}),
            ("explicit",     {"vertical_strategy": "explicit",
                              "explicit_vertical_lines": [50, 150, 380, 420, 480, 540],
                              "horizontal_strategy": "text",
                              "min_words_horizontal": 1}),
        ]

        for name, settings in strategies:
            try:
                tables = page.extract_tables(settings)
                row_count = sum(len(t) for t in tables) if tables else 0
                log(f"    {name:<20} → {len(tables) if tables else 0} tables, "
                    f"{row_count} rows")
                if tables and row_count > 0:
                    # Show first 3 rows of first table
                    log(f"      First table sample (3 rows):")
                    for row in tables[0][:3]:
                        log(f"        {row}")
            except Exception as e:
                log(f"    {name:<20} → ERROR: {e}")

        # ── 5. CHARS (individual characters with x/y positions) ──────────
        chars = page.chars
        log(f"\n  [CHARS] Total character objects: {len(chars)}")
        if chars:
            # Show unique x-positions (these are column boundaries)
            x_positions = sorted(set(round(c['x0']) for c in chars))
            log(f"  Unique x0 positions (potential column boundaries):")
            log(f"  {x_positions[:30]}")

            # Show unique font sizes
            sizes = sorted(set(round(c.get('size', 0), 1) for c in chars))
            log(f"  Font sizes on page: {sizes}")

        log("")

    # ── FINAL RECOMMENDATION ─────────────────────────────────────────────
    log("=" * 70)
    log("  WHAT TO DO NEXT")
    log("=" * 70)
    log("""
  Based on output above:

  A) If [RAW TEXT] shows readable English text:
     → PDF has a text layer ✅
     → Use the 'words by position' approach (parse_dsr_words.py)

  B) If [TABLE STRATEGIES] shows rows > 0 for any strategy:
     → Note which strategy name worked
     → Tell Claude which strategy worked

  C) If [CHARS] shows x0 positions like [50, 150, 380, 420, 480]:
     → Columns are at those x-coordinates
     → Tell Claude those numbers

  D) If [RAW TEXT] is empty / gibberish:
     → PDF is scanned/image-based
     → Need OCR: pip install pytesseract + Tesseract

  Upload diagnose_output.txt to Claude with your findings.
    """)

# Save to file
with open(OUT_FILE, "w", encoding="utf-8") as f:
    f.write("\n".join(lines_out))

print(f"\n  Full output saved to: {OUT_FILE}")
print(f"  ⬆  Upload '{OUT_FILE}' to Claude for next steps.\n")
