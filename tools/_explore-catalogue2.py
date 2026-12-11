#!/usr/bin/env python3
"""Exploration 2: brand-aware collisions, and the size/package structure."""
import csv, re, statistics, collections, unicodedata

CAT = "assets/services/data/patrickmorin-plomberie-cat1261.csv"
rows = []
with open(CAT, newline="", encoding="utf-8-sig") as f:
    for r in csv.DictReader(f):
        try:
            r["_price"] = float(r["effective_price_cad"])
        except (TypeError, ValueError):
            r["_price"] = None
        rows.append(r)


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return " ".join(s.split())


priced = [r for r in rows if r["_price"] is not None]
for r in rows:
    r["_key"] = (r["brand"].strip().upper(), norm(r["title"]))
    r["_inv"] = int(float(r["inventory_15"])) if r["inventory_15"] else 0

# --- 1. brand-aware exact collisions
g = collections.defaultdict(list)
for r in priced:
    g[r["_key"]].append(r)
dup = {k: v for k, v in g.items() if len(v) > 1}
spread = []
for k, v in dup.items():
    ps = sorted(x["_price"] for x in v)
    if ps[0] > 0 and ps[-1] / ps[0] > 1.0001:
        spread.append((ps[-1] / ps[0], k, v))
print(f"brand-aware dup groups: {len(dup)} of {len(g)} names; rows in them {sum(len(v) for v in dup.values())}")
print(f"groups with a real price spread: {len(spread)}")
r = sorted(x[0] for x in spread)
if r:
    print(f"ratio median {statistics.median(r):.2f} p90 {r[int(len(r)*0.9)]:.2f} max {max(r):.2f}")
    print("both stocked (>0 inventory) in:", sum(1 for _, _, v in spread
          if sum(1 for x in v if x["_inv"] > 0) >= 2))
spread.sort(reverse=True)
for ratio, k, v in spread[:6]:
    print(f"  x{ratio:.1f}  {k[0]} | {k[1][:60]}")
    for x in v:
        print(f"      {x['pid']} ${x['_price']:.2f} inv={x['_inv']} {x['title'][:60]}")

# --- 2. same item, several package sizes -> price per base unit
def strip_sizes(t):
    t = norm(t)
    t = re.sub(r"\b\d+(?:\s\d+)?\s*(?:pi|po|pied|pieds|ft|mm|cm|m|gal|l|ml|oz|lb|g|kg|w|v|a|amp|tons?|tonnes?|lpi|nb|un|unite)\b", " ", t)
    t = re.sub(r"\b\d+(?:[.,]\d+)?\b", " ", t)
    return " ".join(t.split())


groups = collections.defaultdict(list)
for r in rows:
    if r["_price"] is None:
        continue
    groups[(r["brand"].strip().upper(), strip_sizes(r["title"]))].append(r)

withmulti = [(k, v) for k, v in groups.items() if len(v) >= 2]
print(f"\nitem groups (size-stripped, brand-aware) with >=2 members: {len(withmulti)}")

# unit-of-measure spread on products carrying length_ft_derived
lf = [r for r in rows if r["length_ft_derived"] and r["_price"] is not None]
lg = collections.defaultdict(list)
for r in lf:
    try:
        f = float(r["length_ft_derived"])
    except ValueError:
        continue
    if f <= 0:
        continue
    lg[(r["brand"].strip().upper(), strip_sizes(r["title"]))].append((f, r["_price"], r))
comps = [(k, v) for k, v in lg.items() if len(v) >= 2]
print(f"length-measured groups with >=2 package sizes: {len(comps)}")
out = []
for k, v in comps:
    perfts = sorted(((p / f, f, p, r) for f, p, r in v), key=lambda t: t[0])
    lo, hi = perfts[0][0], perfts[-1][0]
    if lo > 0:
        out.append((hi / lo, k, perfts))
out.sort(reverse=True)
for ratio, k, perfts in out[:6]:
    print(f"  x{ratio:.2f}  {k[0]} | {k[1][:55]}")
    for pf, f, p, r in perfts:
        print(f"      {f:6.1f} ft  ${p:8.2f}  ${pf:.4f}/ft  {r['pid']}")
