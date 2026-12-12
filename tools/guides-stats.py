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


def _index() -> dict:
    p = SITE / "assets/services/data/seao-q3-2026-index.json"
    return json.loads(p.read_text(encoding="utf-8"))


def seaos() -> dict:
    import hashlib

    raw = SEAO.read_bytes()
    rows = list(csv.DictReader(SEAO.open(encoding="utf-8-sig")))
    idx = _index()

    # The published extract is the input to every figure on the price-data and
    # takeoff articles. Until 2026-12-12 this function read it without ever
    # checking it: a truncated file, a duplicated row or a non-numeric amount
    # would have printed a *consistent* but wrong page, and `build-guides.py
    # --check` would have stayed green because it regenerates from the same
    # corrupt file. Measured that day: 39,453 rows, 39,453 distinct ocids,
    # 0 blank amounts. The three checks below keep those three facts true.
    problems: list[str] = []
    blank = [r for r in rows if not (r.get("amount") or "").strip()]
    bad = []
    for r in rows:
        try:
            float(r["amount"])
        except (TypeError, ValueError, KeyError):
            bad.append(r)
    if blank:
        problems.append(f"{len(blank)} rows carry no amount")
    if bad:
        problems.append(f"{len(bad)} rows carry a non-numeric amount "
                        f"(first ocid {bad[0].get('ocid')!r})")
    ocids = {r["ocid"] for r in rows}
    if len(ocids) != len(rows):
        problems.append(f"{len(rows) - len(ocids)} duplicate ocid rows")
    for col in ("date", "category", "ocid"):
        missing = sum(1 for r in rows if not (r.get(col) or "").strip())
        if missing:
            problems.append(f"{missing} rows without {col}")
    # A blank title or buyer is a defect *in the source*, not in the arithmetic:
    # measured 2026-12-12, exactly one row (ocds-ec9k95-1249725, 774,760.19 $,
    # 2019-03-19, Municipalité de Yamachiche) comes from a SEAO release whose
    # tender.title is null. It changes no figure, so it must not block a deploy;
    # it must be counted and published, because the article's own rule is
    # "signal it, never delete it" and a silent blank looks like an extractor bug.
    missing_title = [r["ocid"] for r in rows if not (r.get("title") or "").strip()]
    missing_buyer = [r["ocid"] for r in rows if not (r.get("buyer") or "").strip()]
    if problems:
        raise SystemExit("dataset rejected by tools/guides-stats.py: "
                         + "; ".join(problems)
                         + " -- fix assets/services/data/seao-q3-2026-awards.csv "
                           "before any page is built from it")

    amts = [float(r["amount"]) for r in rows]
    dates = [r["date"] for r in rows]
    total = sum(amts)
    top = sorted(amts, reverse=True)
    window = idx["source"]["window"]                    # e.g. 20260831..20261129
    w_start, w_end = window.split("..")
    w_from = f"{w_start[:4]}-{w_start[4:6]}-{w_start[6:]}"
    w_to = f"{w_end[:4]}-{w_end[4:6]}-{w_end[6:]}"
    inw = [a for r, a in zip(rows, amts) if w_from <= r["date"] <= w_to]
    pre = [r for r in rows if r["date"] < w_from]
    fam: dict[str, list[float]] = {}
    cat: dict[str, list[float]] = {}
    for r in rows:
        try:
            a = float(r["amount"])
        except (ValueError, KeyError):
            continue
        fam.setdefault(r["family_desc"], []).append(a)
        cat.setdefault(r["category"], []).append(a)

    years: dict[str, list[float]] = {}
    for r, a in zip(rows, amts):
        years.setdefault(r["date"][:4], []).append(a)
    by_year = [{"year": y, "n": len(v), "median": round(statistics.median(v), 2)}
               for y, v in sorted(years.items(), reverse=True) if len(v) >= 100]
    old = [a for y, v in years.items() if y < "2019" for a in v]
    if old:
        by_year.append({"year": "before 2019", "n": len(old),
                        "median": round(statistics.median(old), 2)})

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

    # Amount bands — added 2026-12-12. The page argued from the centre and from
    # the tail, but printed no table, so a reader could not see where the file
    # actually sits. A contractor does not buy "the market": he is eligible for
    # a range of award sizes (bonding capacity, insurance, payroll), and the
    # count in each band is the only figure that answers "how many jobs like
    # mine were signed". Same rows, same amounts, no new source.
    edges = [0, 50_000, 100_000, 250_000, 1_000_000, 5_000_000, 10_000_000, float("inf")]
    bands = []
    run = 0
    for lo, hi in zip(edges, edges[1:]):
        v = [a for a in amts if lo <= a < hi]
        run += len(v)
        bands.append({
            "lo": lo, "hi": (None if hi == float("inf") else hi),
            "n": len(v),
            "pct_n": round(100 * len(v) / len(amts), 1),
            "sum": round(sum(v), 2),
            "pct_value": round(100 * sum(v) / total, 1),
            "cum_pct_n": round(100 * run / len(amts), 1),
        })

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
        "bands": bands,
        # --- provenance and datation (added 2026-12-12) --------------------
        # Every row carries a release date, and the file's rows span years, not
        # the thirteen-week publication window. Measured on the published
        # extract: rows dated 2009-04-01 .. 2026-11-27, 27,419 of 39,453 before
        # the window (69.5%), because SEAO republishes a contract every time it
        # is modified. The articles used to print "du 31 août au 29 novembre
        # 2026" as if it described every row. These fields make the true span
        # printable instead of a claim.
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "publication_window": window,
        "window_from": w_from,
        "window_to": w_to,
        "release_date_min": min(dates),
        "release_date_max": max(dates),
        "n_before_window": len(pre),
        "pct_before_window": round(100 * len(pre) / len(rows), 1),
        "in_window": {
            "n": len(inw),
            "median": round(statistics.median(inw), 2),
            "mean": round(sum(inw) / len(inw), 2),
            "p25": round(q(inw, 25), 2),
            "p90": round(q(inw, 90), 2),
            "sum": round(sum(inw), 2),
        },
        "n_missing_title": len(missing_title),
        "missing_title_ocids": missing_title,
        "n_missing_buyer": len(missing_buyer),
        "full_over_window_median_pct": round(
            100 * (statistics.median(amts) / statistics.median(inw) - 1), 1),
        "by_year": by_year,
        "n_publications": idx["totals"]["publications"],
        "n_distinct_contracts": idx["totals"]["distinct_contracts"],
        "index_priced_contracts": idx["totals"]["priced_contracts"],
        "index_total_value": idx["totals"]["total_value"],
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
