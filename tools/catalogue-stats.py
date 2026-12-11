#!/usr/bin/env python3
"""Every number the two catalogue measurements print, computed from the raw capture.

Source: assets/services/data/patrickmorin-plomberie-cat1261.csv — 1,791 plumbing
SKUs captured from the supplier's own search API on 2026-12-10T19:35:42Z
(category 1261). Vendored into the repo from
missions/empire/evidence/data/data-0060/ so CI can rebuild the pages from its own
bytes (the lesson of 2026-12-11: a build that reads an absolute path outside the
repo fails on the runner and the surface never ships).

Two measurements, both about the same failure: a catalogue is not a price list.

  1. NAME COLLISIONS — two different products, same brand, same printed name,
     different price. Grouping is (brand, normalised title) so a collision is
     never explained away by a different maker or a different item.
  2. PACKAGE LENGTH — the same product at several lengths, compared per foot.
     Grouping is (brand, title with ONLY the length expression removed), so the
     spread measured is package size and nothing else (diameter, model, finish
     all stay in the key).

Nothing here is hand-typed. If a number in an article cannot be produced by this
script, the article is wrong.

  python3 tools/catalogue-stats.py                 # print JSON
  python3 tools/catalogue-stats.py --write PATH    # write JSON to PATH
"""
from __future__ import annotations

import collections
import csv
import json
import re
import statistics
import sys
import unicodedata
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
CAT = SITE / "assets/services/data/patrickmorin-plomberie-cat1261.csv"

# The length expression, and only it: "x 12 pi", "12 pi", "X 150 pi", "12 pieds".
LEN_EXPR = re.compile(r"\b(?:x\s*)?\d+(?:[.,]\d+)?\s*(?:pi|pieds?|ft)\b", re.I)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return " ".join(s.split())


def load() -> list[dict]:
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
            try:
                r["_inv"] = int(float(r["inventory_15"])) if r["inventory_15"] else 0
            except ValueError:
                r["_inv"] = 0
            r["_brand"] = (r["brand"] or "").strip().upper()
            rows.append(r)
    return rows


def pct(n: int, d: int) -> float:
    return round(100.0 * n / d, 1) if d else 0.0


# --------------------------------------------------------------- 1. collisions
def collisions(rows: list[dict]) -> dict:
    priced = [r for r in rows if r["_price"] is not None]
    groups = collections.defaultdict(list)
    for r in priced:
        groups[(r["_brand"], norm(r["title"]))].append(r)

    coll = {k: v for k, v in groups.items() if len({x["pid"] for x in v}) >= 2}
    spread = []
    for k, v in coll.items():
        ps = [x["_price"] for x in v]
        lo, hi = min(ps), max(ps)
        if lo > 0 and hi / lo > 1.0001:
            spread.append((hi / lo, k, v))
    spread.sort(key=lambda t: -t[0])
    ratios = sorted(t[0] for t in spread)

    def display(v) -> str:
        """The name as the supplier prints it (most common raw title in the group)."""
        return collections.Counter(x["title"] for x in v).most_common(1)[0][0]

    def row_of(x):
        return {"pid": x["pid"], "price": round(x["_price"], 2), "inv": x["_inv"],
                "title": x["title"], "url": x["url"]}

    # The cost of picking the wrong id: ten units of the most expensive collision
    # in this capture, bought at the wrong end of the name.
    ten = None
    if spread:
        ratio, k, v = spread[0]
        ps = sorted(x["_price"] for x in v)
        ten = {"qty": 10, "name": k[1], "brand": k[0] or "(none)",
               "cheap_pid": min(v, key=lambda x: x["_price"])["pid"],
               "dear_pid": max(v, key=lambda x: x["_price"])["pid"],
               "cheap_unit": round(ps[0], 2), "dear_unit": round(ps[-1], 2),
               "cheap_total": round(ps[0] * 10, 2), "dear_total": round(ps[-1] * 10, 2),
               "delta": round((ps[-1] - ps[0]) * 10, 2),
               "ratio": round(ps[-1] / ps[0], 2)}

    return {
        "priced_rows": len(priced),
        "distinct_names": len(groups),
        "collision_groups": len(coll),
        "rows_in_collisions": sum(len(v) for v in coll.values()),
        "rows_in_collisions_pct": pct(sum(len(v) for v in coll.values()), len(priced)),
        "groups_with_spread": len(spread),
        "both_stocked": sum(1 for _, _, v in spread if sum(1 for x in v if x["_inv"] > 0) >= 2),
        "ratio_median": round(statistics.median(ratios), 2) if ratios else None,
        "ratio_p90": round(ratios[int(len(ratios) * 0.9)], 2) if ratios else None,
        "ratio_max": round(max(ratios), 2) if ratios else None,
        "wrong_id": {**ten, "display": display(spread[0][2])} if ten else None,
        "by_brand": [{"brand": b or "(none)", "groups": n}
                     for b, n in collections.Counter(k[0] for _, k, _ in spread).most_common(6)],
        "max_examples": [
            {"ratio": round(ratio, 2), "brand": k[0] or "(none)", "name": k[1],
             "display": display(v),
             "items": [row_of(x) for x in sorted(v, key=lambda x: x["_price"])]}
            for ratio, k, v in spread[:8]
        ],
    }


# --------------------------------------------------------------- 2. length
def package_length(rows: list[dict]) -> dict:
    lf = [r for r in rows if r["_price"] is not None and r["_ft"] and r["_ft"] > 0]
    groups = collections.defaultdict(list)
    for r in lf:
        key = (r["_brand"], norm(LEN_EXPR.sub(" ", r["title"])))
        groups[key].append(r)
    multi = {k: v for k, v in groups.items() if len({x["_ft"] for x in v}) >= 2}

    res = []
    for k, v in multi.items():
        per = sorted(((x["_price"] / x["_ft"], x) for x in v), key=lambda t: t[0])
        lo, hi = per[0][0], per[-1][0]
        if lo > 0:
            res.append((hi / lo, k, per))
    res.sort(key=lambda t: -t[0])
    ratios = sorted(t[0] for t in res)
    # The longest package is the cheapest per foot when the member with the most
    # feet is also the member with the lowest price per foot.
    longest_cheapest = sum(
        1 for _, _, per in res
        if per[0][1]["_ft"] == max(x[1]["_ft"] for x in per))
    longest_priciest = sum(
        1 for _, _, per in res
        if per[-1][1]["_ft"] == max(x[1]["_ft"] for x in per))

    def row_of(x, ft):
        return {"pid": x["pid"], "price": round(x["_price"], 2), "ft": ft,
                "per_ft": round(x["_price"] / ft, 4), "title": x["title"]}

    def display(v) -> str:
        return collections.Counter(x["title"] for x in v).most_common(1)[0][0]

    return {
        "rows_with_length": len(lf),
        "groups": len(multi),
        "ratio_median": round(statistics.median(ratios), 3) if ratios else None,
        "ratio_max": round(max(ratios), 3) if ratios else None,
        "ratio_min": round(min(ratios), 3) if ratios else None,
        "groups_flat": sum(1 for r in ratios if r < 1.0001),
        "longest_cheapest": longest_cheapest,
        "longest_cheapest_pct": pct(longest_cheapest, len(res)),
        "longest_priciest": longest_priciest,
        "groups_measured": len(res),
        "examples": [
            {"ratio": round(ratio, 2), "brand": k[0] or "(none)", "name": k[1],
             "display": display(multi[k]),
             "items": [row_of(x, x["_ft"]) for pf, x in per]}
            for ratio, k, per in res[:8]
        ],
    }


# --------------------------------------------------------------- 3. baskets
def cheapest_basket(sizes: list[tuple[float, float]], need: float) -> dict:
    """Unbounded integer knapsack over feet: cheapest way to buy AT LEAST `need`."""
    step = 1.0
    target = int(need / step)
    INF = float("inf")
    best = [INF] * (target + 1)
    pick = [None] * (target + 1)
    best[0] = 0.0
    for i in range(target + 1):
        if best[i] == INF:
            continue
        for ft, price in sizes:
            j = min(target, i + int(ft / step))
            if best[i] + price < best[j] - 1e-9:
                best[j] = best[i] + price
                pick[j] = (i, ft, price)
    # reconstruct
    counts = collections.Counter()
    i = target
    while i > 0 and pick[i]:
        prev, ft, price = pick[i]
        counts[ft] += 1
        i = prev
    delivered = sum(ft * n for ft, n in counts.items())
    return {"cost": round(best[target], 2), "counts": {str(k): v for k, v in sorted(counts.items())},
            "delivered": delivered}


def baskets(rows: list[dict], length_block: dict) -> list[dict]:
    """Concrete baskets, read from the capture — not chosen by hand."""
    lf = [r for r in rows if r["_price"] is not None and r["_ft"] and r["_ft"] > 0]
    groups = collections.defaultdict(list)
    for r in lf:
        groups[(r["_brand"], norm(LEN_EXPR.sub(" ", r["title"])))].append(r)

    out = []
    for key, v in groups.items():
        lens = {x["_ft"] for x in v}
        if len(lens) < 2:
            continue
        # one representative price per length (lowest price at that length)
        sizes = sorted((ft, min(x["_price"] for x in v if x["_ft"] == ft)) for ft in lens)
        need = 5 * min(lens) if min(lens) > 0 else 0
        if need <= 0:
            continue
        b = cheapest_basket(sizes, need)
        single = {str(ft): round(price, 2) for ft, price in sizes}
        # cost of buying the need entirely in the smallest, and entirely in the largest
        small_ft, small_price = sizes[0]
        big_ft, big_price = sizes[-1]
        all_small = -(-need // small_ft) * small_price
        all_big = -(-need // big_ft) * big_price
        out.append({
            "name": key[1], "brand": key[0] or "(none)",
            "pids": sorted({x["pid"] for x in v}),
            "sizes": {str(ft): round(p, 2) for ft, p in sizes},
            "need_ft": need,
            "all_smallest": {"ft": small_ft, "count": int(-(-need // small_ft)),
                             "cost": round(all_small, 2)},
            "all_largest": {"ft": big_ft, "count": int(-(-need // big_ft)),
                            "cost": round(all_big, 2)},
            "cheapest": b,
            "premium_smallest_only_pct": round(100 * (all_small - b["cost"]) / b["cost"], 1) if b["cost"] else None,
            "premium_largest_only_pct": round(100 * (all_big - b["cost"]) / b["cost"], 1) if b["cost"] else None,
            "mixed_basket_wins": b["cost"] < min(all_small, all_big) - 1e-9,
        })
    out.sort(key=lambda d: -(d["premium_largest_only_pct"] or -999))
    return out[:8]


def main() -> int:
    rows = load()
    captured = collections.Counter(r["captured_at_utc"] for r in rows)
    doc = {
        "source": {
            "file": "assets/services/data/patrickmorin-plomberie-cat1261.csv",
            "rows": len(rows),
            "priced": sum(1 for r in rows if r["_price"] is not None),
            "captured_at_utc": captured.most_common(1)[0][0] if captured else None,
            "captured_at_consensus": len(captured) == 1,
            "categories": sorted({r["category_path_fr"] for r in rows})[:6],
            "source_api": sorted({r["source_api"] for r in rows})[:2],
        },
        "collisions": collisions(rows),
        "length": package_length(rows),
    }
    doc["baskets"] = baskets(rows, doc["length"])
    blob = json.dumps(doc, indent=1, ensure_ascii=False)
    if "--write" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--write") + 1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(blob + "\n", encoding="utf-8")
        print(f"wrote {out} ({len(blob)} bytes)")
    else:
        print(blob)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
