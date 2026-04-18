# DSR Parser

Parse CPWD DSR PDF books into structured, searchable datasets.

This project was created because DSR rates are usually consumed from long PDF books that are hard to query programmatically and slow to use in day-to-day estimation workflows. Copy-paste from PDF is inconsistent, scanned pages break normal text extraction, and manual lookup increases errors.

The parser solves this by converting Volume 1 and Volume 2 PDFs into clean CSV/JSON outputs with item codes, chapters, descriptions, units, and rates. It also generates quality reports so extraction gaps can be identified quickly.

## Why this project came out

- DSR documents are large and not developer-friendly data sources.
- A lot of source PDFs are scanned, so standard PDF table parsers fail.
- Estimation and BOQ tooling needs reliable structured records, not raw PDF text.
- Manual extraction is time-consuming and error-prone.

## What problem it solves

- Converts unstructured/scanned DSR PDFs into machine-readable tabular data.
- Normalizes records into a consistent schema:
  - volume
  - chapter
  - item_code
  - description
  - unit
  - rate_rs
  - unit_of_rate
- Produces quality reports (missing fields, duplicates, chapter counts).
- Creates combined output across multiple input PDFs for downstream use.

## Project files

- `parse_dsr_ocr.py`
  - Main parser for scanned PDFs (recommended for Vol 1 + Vol 2).
  - Uses OCR + line parsing + chapter normalization.
- `parse_dsr_pdf.py`
  - Text-layer PDF parser (best when PDF already has selectable text).
  - Focused on Vol 1 style output.
- `ocr_output/`
  - Generated parsed CSVs, quality reports, and optional OCR text dumps.
- `index.html`
  - Local searchable UI to inspect exported DSR data.

## Requirements

### Python packages

Install in a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install pytesseract pdf2image pillow pdfplumber pandas
```

### System dependencies (required for OCR parser)

- Tesseract OCR installed and available in PATH
- Poppler tools installed and available in PATH (for `pdftoppm`)

If Tesseract is not in PATH, pass it explicitly with `--tesseract-cmd`.

## Parse Vol 1 and Vol 2 locally (recommended)

Place the two PDF files in the project root (or pass full paths):

- `Schedule_of_Rates_Vol_1_Civil.pdf`
- `Schedule_of_Rates_Vol_2_Civil.pdf`

Run:

```powershell
python parse_dsr_ocr.py --inputs Schedule_of_Rates_Vol_1_Civil.pdf Schedule_of_Rates_Vol_2_Civil.pdf --save-ocr-text
```

If needed (Windows example):

```powershell
python parse_dsr_ocr.py --inputs Schedule_of_Rates_Vol_1_Civil.pdf Schedule_of_Rates_Vol_2_Civil.pdf --tesseract-cmd "C:\Program Files\Tesseract-OCR\tesseract.exe"
```

### Useful test run (faster)

```powershell
python parse_dsr_ocr.py --inputs Schedule_of_Rates_Vol_1_Civil.pdf Schedule_of_Rates_Vol_2_Civil.pdf --pages 1-20 --max-pages 10
```

## Output files (OCR flow)

Generated in `ocr_output/`:

- `schedule_of_rates_vol_1_civil_ocr_parsed.csv`
- `schedule_of_rates_vol_1_civil_ocr_quality_report.json`
- `schedule_of_rates_vol_2_civil_ocr_parsed.csv`
- `schedule_of_rates_vol_2_civil_ocr_quality_report.json`
- `dsr_combined_ocr_parsed.csv`
- `dsr_combined_ocr_quality_report.json`
- Optional line dump: `*_ocr_lines.txt` when `--save-ocr-text` is used

## Alternative parser (text-based PDF)

Use this only when the PDF has a reliable text layer:

```powershell
python parse_dsr_pdf.py DSR_Vol_1_Civil.pdf --pages 10-80
```

Outputs include:

- `dsr_vol1_raw.csv`
- `dsr_vol1_clean.csv`
- `dsr_data_vol1.json`
- `dsr_data_vol1.js`

## Troubleshooting

- `TesseractNotFoundError`
  - Install Tesseract or pass `--tesseract-cmd`.
- `PDFInfoNotInstalledError`
  - Install Poppler and ensure `pdftoppm` is available in PATH.
- Very low extraction quality
  - Increase `--dpi` (for example 400), tune `--conf-threshold`, and inspect `*_ocr_lines.txt`.

## Notes

- Source PDFs are intentionally ignored in git (`Schedule_of_Rates_Vol_*.pdf`) and should be kept locally.
- Generated outputs under `ocr_output/` are data artifacts and can be regenerated anytime.
