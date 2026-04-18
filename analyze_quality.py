"""Quick quality gap analysis script."""
import csv

rows = list(csv.DictReader(open('ocr_output/dsr_combined_ocr_parsed.csv', 'r', encoding='utf-8')))
missing_rate = [r for r in rows if not r.get('rate_rs', '').strip()]
missing_unit = [r for r in rows if not r.get('unit', '').strip()]
both_missing = [r for r in rows if not r.get('rate_rs', '').strip() and not r.get('unit', '').strip()]

print(f"Total records: {len(rows)}")
print(f"Missing rate: {len(missing_rate)}  ({len(missing_rate)*100/len(rows):.1f}%)")
print(f"Missing unit: {len(missing_unit)}  ({len(missing_unit)*100/len(rows):.1f}%)")
print(f"Both missing: {len(both_missing)}  ({len(both_missing)*100/len(rows):.1f}%)")

# Breakdown by volume
for vol in ['Vol 1', 'Vol 2']:
    vol_rows = [r for r in rows if r['volume'] == vol]
    vol_mr = [r for r in vol_rows if not r.get('rate_rs', '').strip()]
    vol_mu = [r for r in vol_rows if not r.get('unit', '').strip()]
    print(f"\n--- {vol} ---")
    print(f"  Total: {len(vol_rows)}")
    print(f"  Missing rate: {len(vol_mr)}  ({len(vol_mr)*100/len(vol_rows):.1f}%)")
    print(f"  Missing unit: {len(vol_mu)}  ({len(vol_mu)*100/len(vol_rows):.1f}%)")

print("\n=== Sample rows MISSING RATE ===")
for r in missing_rate[:15]:
    desc = r['description'][:90]
    print(f"  [{r['volume']}] {r['chapter'][:30]:30s} | {r['item_code']:12s} | unit={r['unit']:8s} | {desc}")

print("\n=== Sample rows MISSING UNIT ===")
for r in missing_unit[:15]:
    desc = r['description'][:90]
    print(f"  [{r['volume']}] {r['chapter'][:30]:30s} | {r['item_code']:12s} | rate={str(r['rate_rs']):8s} | {desc}")

# Duplicate analysis
from collections import Counter
codes = Counter((r['volume'], r['item_code']) for r in rows)
dups = {k: v for k, v in codes.items() if v > 1}
print(f"\n=== Duplicate item_codes (same vol): {len(dups)} ===")
for (vol, code), count in sorted(dups.items())[:20]:
    matching = [r for r in rows if r['volume'] == vol and r['item_code'] == code]
    print(f"  [{vol}] {code} x{count}")
    for m in matching:
        print(f"    ch={m['chapter'][:25]}  desc={m['description'][:70]}")

# Short/suspicious descriptions
short = [r for r in rows if len(r.get('description', '')) < 10]
print(f"\n=== Very short descriptions (<10 chars): {len(short)} ===")
for r in short[:15]:
    print(f"  [{r['volume']}] {r['item_code']:12s} | {r['description']!r}")
