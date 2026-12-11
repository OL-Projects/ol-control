#!/usr/bin/env python3
"""Exploration 3: strictly controlled package-length comparison.

Rule: two rows are comparable on package size only when their titles are
identical after deleting the length expression, and both carry a derived
length in feet. No diameter, no brand, no product-type mixing.
"""
import csv, re, statistics, collections, unicodedata

CAT = "assets/services/data/patrickmorin-plomberie-cat1261.csv"
rows = []
with open(CAT, newline="", encoding="utf-8-sig") as f:
    for r in csv.DictReader(f):
        try:
            r["_price"] = float(r["effective_price_cad"])
        except (TypeError, ValueError):
            r["_price"] = None
        try:
            r["_ft"] = float(r["length_ft_derived"]) if r["length_ft_derived"] else None
        except ValueError:
            r["_ft"] = None
        rows.append(r)

LEN = re.compile(r"\b(?:x\s*)?\d+(?:[.,]\d+)?\s*(?:pi|pieds?|ft)\b", re.I)


def key(t):
    t = unicodedata.normalize("NFKD", t or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = LEN.sub(" ", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())


print("samples with length:")
lf = [r for r in rows if r["_ft"] and r["_ft"] > 0 and r["_price"]]
print(len(lf))
for r in lf[:6]:
    print(f"  {r['pid']:12} {r['_ft']:6.1f} ft ${r['_price']:8.2f} | {r['title'][:70]} -> key={key(r['title'])[:50]}")

g = collections.defaultdict(list)
for r in lf:
    g[(r["brand"].strip().upper(), key(r["title"]))].append(r)

multi = [(k, v) for k, v in g.items() if len({r["_ft"] for r in v}) >= 2]
print(f"\ncontrolled groups (same product, >=2 lengths): {len(multi)}")
res = []
for k, v in multi:
    per = sorted(((r["_price"] / r["_ft"], r) for r in v), key=lambda t: t[0])
    lo, hi = per[0][0], per[-1][0]
    if lo <= 0:
        continue
    res.append((hi / lo, k, per))
res.sort(reverse=True)
print(f"groups with a measurable spread: {len(res)}")
if res:
    rr = sorted(x[0] for x in res)
    print(f"ratio median {statistics.median(rr):.3f} max {max(rr):.3f} min {min(rr):.3f}")
    print(f"groups where the longest package is the cheapest per foot: "
          f"{sum(1 for _, _, per in res if per[0][1]['_ft'] == max(x[1]['_ft'] for x in per))}")
for ratio, k, per in res[:8]:
    print(f"  x{ratio:.2f}  {k[0]} | {k[1][:50]}")
    for pf, r in per:
        print(f"      {r['_ft']:6.1f} ft  ${r['_price']:8.2f}  ${pf:.4f}/ft  {r['pid']}")
