"""Diagnose remaining gaps in Vol 1 text-file output."""
import csv

rows = list(csv.DictReader(open('ocr_output_v2/dsr_combined_ocr_parsed.csv', 'r', encoding='utf-8')))
missing_rate = [r for r in rows if not r.get('rate_rs', '').strip()]
missing_unit = [r for r in rows if not r.get('unit', '').strip()]

print(f"Total: {len(rows)}, Missing rate: {len(missing_rate)}, Missing unit: {len(missing_unit)}")

# Group missing rates by chapter
from collections import Counter
ch_counts = Counter(r['chapter'] for r in missing_rate)
print("\n=== Missing Rate by Chapter ===")
for ch, cnt in ch_counts.most_common():
    print(f"  {ch:40s} {cnt}")

print("\n=== Sample missing-rate items ===")
for r in missing_rate[:25]:
    desc = r['description'][:100]
    print(f"  {r['item_code']:12s} ch={r['chapter'][:25]:25s} unit={r['unit']:10s} | {desc}")

print("\n=== Sample missing-unit items ===")
for r in missing_unit[:20]:
    desc = r['description'][:100]
    print(f"  {r['item_code']:12s} ch={r['chapter'][:25]:25s} rate={str(r['rate_rs']):10s} | {desc}")
