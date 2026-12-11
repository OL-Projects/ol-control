#!/usr/bin/env python3
"""Every number the /guides/ articles print, computed from the raw files.

Two sources, both dated:

  1. assets/services/data/seao-q3-2026-awards.csv -- the site's own published
     extract of SEAO weekly awards files (CC BY 4.0). 39,453 rows.
  2. assets/services/data/patrickmorin-plomberie-cat1261.csv -- 1,791 plumbing
     SKUs captured from the supplier's own search API on 2026-12-10T19:35:42Z,
     vendored into the repo from
     missions/empire/evidence/data/data-0060/dataset-patrickmorin-plomberie-cat1261.csv
     (identical sha256). Both sources are repo-relative so the deploy can
     reproduce these numbers: an absolute path outside the repo made the
     /guides/ build impossible on CI.

Nothing here is a hand-typed figure: run this script and compare. If a number in
an article cannot be produced by this script, the article is wrong.

  python3 tools/guides-stats.py            # print JSON
  python3 tools/guides-stats.py --write PATH
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
SEAO = SITE / "assets/services/data/seao-q3-2026-awards.csv"
CAT = SITE / "assets/services/data/patrickmorin-plomberie-cat1261.csv"
# Provenance: the capture this file was vendored from (2026-12-10T20:39Z, sha256
# c2c62b9e2bff91fa43082667def3265df539913b7bb71b03b3d57fc6289726a9) lives at
# missions/empire/evidence/data/data-0060/. It is copied INTO the repo because a
# site that cannot be built from its own bytes cannot be deployed: measured
# 2026-12-11 — the Pages run for c04d0b7 failed in 12 s because this script
# read that absolute path, which no CI runner has, so /guides/ never shipped.


def q(v: list[float], p: float) -> float:
    """Linear-interpolated percentile on a sorted copy (numpy-free, explicit)."""
    s = sorted(v)
    if not s:
        return 0.0
    k = (len(s) - 1) * p / 100.0
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def seaos() -> dict:
    rows = list(csv.DictReader(SEAO.open(encoding="utf-8-sig")))
    amts = [float(r["amount"]) for r in rows if r["amount"].strip()]
    total = sum(amts)
    top = sorted(amts, reverse=True)
    fam: dict[str, list[float]] = {}
    cat: dict[str, list[float]] = {}
    for r in rows:
        try:
            a = float(r["amount"])
        except (ValueError, KeyError):
            continue
        fam.setdefault(r["family_desc"], []).append(a)
        cat.setdefault(r["category"], []).append(a)

    families = []
    for k, v in sorted(fam.items(), key=lambda kv: -len(kv[1])):
        if len(v) < 200:
            continue
        families.append({
            "family": k, "n": len(v), "median": round(statistics.median(v), 2),
            "p25": round(q(v, 25), 2), "p75": round(q(v, 75), 2),
            "max": round(max(v), 2),
        })

    cats = {k: {"n": len(v), "median": round(statistics.median(v), 2),
                "sum": round(sum(v), 2)} for k, v in sorted(cat.items())}

    return {
        "source": "assets/services/data/seao-q3-2026-awards.csv",
        "n": len(rows),
        "n_distinct_ocid": len({r["ocid"] for r in rows}),
        "sum": round(total, 2),
        "mean": round(total / len(amts), 2),
        "median": round(statistics.median(amts), 2),
        "p25": round(q(amts, 25), 2),
        "p75": round(q(amts, 75), 2),
        "p90": round(q(amts, 90), 2),
        "mean_over_median": round((total / len(amts)) / statistics.median(amts), 3),
        "n_under_1000": sum(1 for a in amts if a < 1000),
        "n_under_10000": sum(1 for a in amts if a < 10000),
        "n_over_10m": sum(1 for a in amts if a > 10_000_000),
        "n_over_100m": sum(1 for a in amts if a > 100_000_000),
        "top1_share_pct": round(100 * top[0] / total, 2),
        "top10_share_pct": round(100 * sum(top[:10]) / total, 2),
        "top100_share_pct": round(100 * sum(top[:100]) / total, 2),
        "max": round(top[0], 2),
        "families": families,
        "categories": cats,
    }


def catalogue() -> dict:
    rows = list(csv.DictReader(CAT.open(encoding="utf-8-sig")))

    def fnum(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None

    priced = [(r, fnum(r["price_cad_list"]), fnum(r["effective_price_cad"]))
              for r in rows]
    withprice = [(r, a, b) for r, a, b in priced if a and b]
    onsale = [(r, a, b) for r, a, b in withprice if b < a - 0.005]

    def sku(pid):
        for r, a, b in withprice:
            if r["pid"] == pid:
                return {"pid": pid, "title": r["title"], "list": a,
                        "effective": b, "length_ft": fnum(r["length_ft_derived"]),
                        "per_ft": fnum(r["price_per_ft_effective"]),
                        "inventory": fnum(r["inventory_15"])}
        return None

    # Same product, three packaged lengths of the same 1/2" SUPERPEX (10/50/100 ft)
    # -- the measured ladder the takeoff article uses to show that a unit price is
    # a function of package size. OXYPEX is a different product line and is kept
    # apart, so the comparison stays like-for-like.
    superpex = [sku(p) for p in ("1159176", "1159178", "1159179")]
    superpex = [p for p in superpex if p]
    oxypex = [sku(p) for p in ("1158183", "1158182")]
    oxypex = [p for p in oxypex if p]
    wh = [sku(p) for p in ("0135203", "0135204", "0135208", "0135209")]
    wh = [p for p in wh if p]

    return {
        "source": str(CAT.relative_to(SITE)),
        "captured_at_utc": rows[0]["captured_at_utc"],
        "n": len(rows),
        "n_distinct_pid": len({r["pid"] for r in rows}),
        "n_priced": len(withprice),
        "n_on_sale": len(onsale),
        "share_on_sale_pct": round(100 * len(onsale) / len(withprice), 1),
        "pex_ladder": superpex,
        "pex_per_ft_penalty_pct": round(
            100 * (superpex[0]["per_ft"] / superpex[-1]["per_ft"] - 1), 1)
        if superpex else None,
        "oxypex_ladder": oxypex,
        "oxypex_per_ft_penalty_pct": round(
            100 * (oxypex[0]["per_ft"] / oxypex[-1]["per_ft"] - 1), 1)
        if len(oxypex) == 2 else None,
        "water_heater_ladder": wh,
        "abs_4in_12ft": sku("ABS4"),
    }


def bom() -> dict:
    """A three-fixture bathroom group, priced from the catalogue by pid.

    Every line is a real SKU in the capture, so the total is arithmetic on the
    supplier's own prices -- not an industry average. Quantities are the
    measured takeoff; the point of the table is that the quantity and the
    price are two separate statements.
    """
    rows = {r["pid"]: r for r in csv.DictReader(CAT.open(encoding="utf-8-sig"))}
    lines = [
        ("ABS4", 3, "4 in. ABS pipe, 12 ft"),
        ("0068221", 3, "4 in. ABS 90, male"),
        ("0068849", 2, "4 in. ABS 45, short"),
        ("0068090", 1, "4 in. ABS sanitary tee"),
        ("0068081", 1, "4 x 4 x 2 in. sanitary tee"),
        ("ABS2", 2, "2 in. ABS pipe, 12 ft"),
        ("0068099", 4, "2 in. ABS 90"),
        ("0068125", 2, "2 in. ABS 45"),
        ("ABS112", 1, "1-1/2 in. ABS pipe, 12 ft"),
        ("0068098", 6, "1-1/2 in. ABS 90"),
        ("0068124", 4, "1-1/2 in. ABS 45"),
        ("0068176", 1, "1-1/2 in. ABS P-trap"),
        ("0173115", 1, "ABS cement"),
        ("1159182", 1, '3/4 in. SUPERPEX, 100 ft'),
        ("1159179", 1, '1/2 in. SUPERPEX, 100 ft'),
        ("2940478", 6, '3/4 in. PEX elbow'),
        ("2940476", 10, '1/2 in. PEX elbow'),
        ("2940445", 2, '1/2 in. PEX ball valve'),
    ]
    out, total = [], 0.0
    for pid, qty, desc in lines:
        r = rows.get(pid)
        if r is None:
            out.append({"pid": pid, "desc": desc, "qty": qty,
                        "unit": None, "ext": None, "inventory": None,
                        "missing": True})
            continue
        unit = float(r["effective_price_cad"])
        ext = round(unit * qty, 2)
        total += ext
        out.append({"pid": pid, "desc": desc, "qty": qty, "unit": unit,
                    "ext": ext, "inventory": float(r["inventory_15"] or 0),
                    "title": r["title"], "missing": False})
    return {"lines": out, "total": round(total, 2),
            "n_lines": len(out),
            "any_missing": any(l["missing"] for l in out)}


def pex_supply_scenarios() -> dict:
    """The same 140 ft of 1/2 in. SUPERPEX, bought three different ways."""
    rows = {r["pid"]: r for r in csv.DictReader(CAT.open(encoding="utf-8-sig"))}
    cut = float(rows["1159176"]["effective_price_cad"])     # 10 ft
    roll = float(rows["1159179"]["effective_price_cad"])    # 100 ft
    a = {"name": "14 x 10 ft", "pieces": 14, "cost": round(14 * cut, 2),
         "delivered_ft": 140}
    b = {"name": "1 x 100 ft + 4 x 10 ft", "pieces": 5,
         "cost": round(roll + 4 * cut, 2), "delivered_ft": 140}
    c = {"name": "2 x 100 ft", "pieces": 2,
         "cost": round(2 * roll, 2), "delivered_ft": 200}
    cheapest = min(a["cost"], b["cost"], c["cost"])
    for s in (a, b, c):
        s["premium_pct"] = round(100 * (s["cost"] / cheapest - 1), 1)
        s["per_ft"] = round(s["cost"] / s["delivered_ft"], 4)
    return {"quantity_ft": 140, "scenarios": [a, b, c],
            "cheapest": b["name"]}


def derived(s: dict, c: dict) -> dict:
    """Ratios the articles quote, computed here so no figure is hand-typed."""
    cats = s["categories"]
    fam = {f["family"].split(" - ")[0]: f for f in s["families"]}
    c01, s3 = fam["C01"], fam["S3"]
    wh = {p["pid"]: p for p in c["water_heater_ladder"]}
    el = {}

    def ratio(a, b):
        return round(a / b, 2)

    # two AQUA-DYNAMIC PEX elbows whose titles differ only by a hyphen/comma
    rows = {r["pid"]: r for r in csv.DictReader(CAT.open(encoding="utf-8-sig"))}

    def price(pid):
        return float(rows[pid]["effective_price_cad"])

    el["elbow_34_ratio"] = ratio(price("2940525"), price("2940478"))
    el["elbow_12_ratio"] = ratio(price("2940518"), price("2940476"))
    return {
        "works_over_services_median": ratio(cats["works"]["median"],
                                            cats["services"]["median"]),
        "c01_p75_over_p25": ratio(c01["p75"], c01["p25"]),
        "c01_median_over_s3_median": ratio(c01["median"], s3["median"]),
        "c01_max_over_median": ratio(c01["max"], c01["median"]),
        "wh_40_to_60_60gal_delta": round(wh["0135204"]["effective"]
                                         - wh["0135203"]["effective"], 2),
        "wh_40_to_60_pct": round(100 * (wh["0135204"]["effective"]
                                        / wh["0135203"]["effective"] - 1), 1),
        "wh_warranty_40_pct": round(100 * (wh["0135208"]["effective"]
                                           / wh["0135203"]["effective"] - 1), 1),
        "wh_warranty_60_pct": round(100 * (wh["0135209"]["effective"]
                                           / wh["0135204"]["effective"] - 1), 1),
        "elbow_34_price_ratio": el["elbow_34_ratio"],
        "elbow_12_price_ratio": el["elbow_12_ratio"],
    }


def main() -> int:
    seao_ = seaos()
    cat_ = catalogue()
    out = {
        "generated_at_utc": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "seao": seao_,
        "catalogue": cat_,
        "derived": derived(seao_, cat_),
        "bom": bom(),
        "pex_scenarios": pex_supply_scenarios(),
    }
    blob = json.dumps(out, indent=1, ensure_ascii=False)
    if "--write" in sys.argv:
        Path(sys.argv[sys.argv.index("--write") + 1]).write_text(blob + "\n",
                                                                encoding="utf-8")
    print(blob)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
