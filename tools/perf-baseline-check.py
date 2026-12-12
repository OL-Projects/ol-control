#!/usr/bin/env python3
"""The perf baseline must prove the width it claims — every run, in CI.

WHY THIS FILE EXISTS (site-0266, measured 2026-12-12)
-----------------------------------------------------
`tools/perf-baseline.jsonl` held 120 rows written 2026-12-11 by a harness that recorded no
innerWidth and no user agent. Chrome on this Mac floors `--window-size` at 500 px, so each
`"size": "390"` row was an INTENT typed by the caller, never a measurement: the mobile half of
the baseline -- the half the daily rail compares every mobile visit against -- did not exist.
Nothing could see that, because `perf-budget-check.py` reads `lcp`/`cls`/`inp` and never asks
how wide the page was. A gate on numbers whose instrument is unrecorded is a gate on a rumour.

The harness now records `vw`, `vh`, `dpr`, `ua_mobile` and `loadavg` per row. This tool is the
check that keeps it that way:

  * every row for a shell route must carry `vw` equal to its `size`, and a numeric `loadavg`;
  * the twenty shell (route, viewport) pairs must all be present -- a baseline that silently
    lost a route stops comparing that route while still printing PASS;
  * a row whose recorded width contradicts its label FAILS anywhere in the file, not only on
    the shell: a 500 px row filed under "390" is the exact defect this replaces;
  * rows measured before the instrument recorded width are counted and printed as LEGACY debt
    every run, and are legal only outside the shell set. The count is the number to drive to
    zero; it may never grow (a new row without `vw` is refused).

    python3 tools/perf-baseline-check.py                  # check tools/perf-baseline.jsonl
    python3 tools/perf-baseline-check.py --selftest        # demonstrate the refusals

Exit: 0 the baseline proves its widths, 1 a row or route does not, 2 unreadable input.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
from pathlib import Path

# Must match SHELL_ROUTES in ~/OL-Virgin/scripts/site-perf-gate.py: the routes the daily rail
# measures. If the gate measures a route that is not here, this check would not guard it;
# the tool therefore requires exactly these twenty pairs and nothing else needs to be added
# for a route to be guarded -- the gate's own route list is the single definition to keep.
SHELL_ROUTES = [
    "https://olcontrol.com/",
    "https://olcontrol.com/en/",
    "https://olcontrol.com/services/",
    "https://olcontrol.com/en/services/",
    "https://olcontrol.com/leads/",
    "https://olcontrol.com/en/leads/",
    "https://olcontrol.com/data/",
    "https://olcontrol.com/en/data/",
    "https://olcontrol.com/privacy.html",
    "https://olcontrol.com/en/privacy.html",
]
SIZES = ("390", "1440")
REQUIRED = ("route", "size", "lcp", "cls", "inp")


def audit(rows: list) -> tuple[list, list, list]:
    """Return (failures, legacy, good) — failures are dicts with a reason a human can act on."""
    failures, legacy, good = [], [], []
    seen = set()
    for r in rows:
        missing = [k for k in REQUIRED if k not in r]
        if missing:
            failures.append({"route": r.get("route"), "size": r.get("size"),
                             "reason": f"row lacks {','.join(missing)}"})
            continue
        key = (r["route"], str(r["size"]))
        seen.add(key)
        vw = r.get("vw")
        if vw is None:
            if r["route"] in SHELL_ROUTES:
                failures.append({"route": r["route"], "size": str(r["size"]),
                                 "reason": "shell row records no vw: its width is an intent, not a "
                                           "measurement (Chrome floors --window-size at 500 px)"})
            else:
                legacy.append(key)
            continue
        if int(vw) != int(r["size"]):
            failures.append({"route": r["route"], "size": str(r["size"]),
                             "reason": f"recorded vw={vw} contradicts its own size label"})
            continue
        if r["route"] in SHELL_ROUTES and not isinstance(r.get("loadavg"), (int, float)):
            failures.append({"route": r["route"], "size": str(r["size"]),
                             "reason": "shell row records no loadavg: a number measured on a "
                                       "saturated host cannot be told apart from a slow page"})
            continue
        good.append(key)
    for route in SHELL_ROUTES:
        for size in SIZES:
            if (route, size) not in seen:
                failures.append({"route": route, "size": size,
                                 "reason": "shell pair absent from the baseline: that route stops "
                                           "being compared while the gate still prints PASS"})
    return failures, legacy, good


def load(path: Path) -> list:
    rows = []
    with path.open() as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def selftest() -> int:
    def row(route, size, **kw):
        base = {"route": route, "size": size, "lcp": 900, "cls": 0.0, "inp": 32,
                "vw": int(size), "loadavg": 4.2}
        base.update(kw)
        return base

    cases = []
    full = [row(r, s) for r in SHELL_ROUTES for s in SIZES]
    f, l, g = audit(full)
    cases.append(("a complete, width-proven baseline passes", f == [] and l == [] and len(g) == 20))

    # the measured defect: the 2026-12-11 rows had no vw at all
    broken = [dict(x) for x in full]
    broken[0].pop("vw")
    f, l, g = audit(broken)
    cases.append(("a shell row without vw is refused", len(f) == 1 and "no vw" in f[0]["reason"]))

    # a 500 px row filed under 390: the exact lie being replaced
    liars = [dict(x) for x in full]
    liars[1]["vw"] = 500
    f, l, g = audit(liars)
    cases.append(("a row whose vw contradicts its label is refused",
                  len(f) == 1 and "contradicts" in f[0]["reason"]))

    # a lost route
    f, l, g = audit(full[:-1])
    cases.append(("a missing shell pair is refused", len(f) == 1 and "absent" in f[0]["reason"]))

    # legacy rows outside the shell are allowed but counted
    leg = full + [{"route": "https://olcontrol.com/guides/", "size": "390", "lcp": 900,
                   "cls": 0.0, "inp": 20}]
    f, l, g = audit(leg)
    cases.append(("a legacy row outside the shell is counted, not failed",
                  f == [] and len(l) == 1))

    bad = 0
    for name, ok in cases:
        print(("PASS" if ok else "FAIL"), name)
        bad += 0 if ok else 1
    print(f"selftest: {len(cases) - bad}/{len(cases)} pass")
    return 0 if bad == 0 else 1


def apply_rows(baseline: Path, rows_path: Path) -> int:
    """Splice newly measured rows into the baseline, key by key, and print what changed.

    A key is only replaced by rows that pass the same audit this file's check enforces: the
    recorded width must equal the label, the row must have loaded, and it must carry its host
    load. The replacement value is the median of the samples supplied, and the row records how
    many samples it came from and the load range they were taken under -- so the next reader
    can see whether a number rests on one cold sample or five.
    """
    raw = [json.loads(l) for l in rows_path.read_text().splitlines() if l.strip()]
    if not raw:
        print(f"REFUSED: no rows in {rows_path}", file=sys.stderr)
        return 2
    groups = {}
    for r in raw:
        size = str(r.get("size"))
        if not r.get("loaded") or r.get("navError") or r.get("harnessError"):
            print(f"REFUSED: {size} {r.get('route')} did not load", file=sys.stderr)
            return 2
        if r.get("vw") != int(size):
            print(f"REFUSED: {size} {r.get('route')} recorded vw={r.get('vw')}: it did not "
                  f"measure the width it claims", file=sys.stderr)
            return 2
        if not isinstance(r.get("loadavg"), (int, float)):
            print(f"REFUSED: {size} {r.get('route')} carries no loadavg", file=sys.stderr)
            return 2
        groups.setdefault((r["route"], size), []).append(r)

    def median(rs, metric):
        vals = []
        for r in rs:
            v = r.get(metric)
            if metric == "inp" and v is None:
                n = int(r.get("inp_clicks") or 0) + int(r.get("inp_keys") or 0)
                v = 16.0 if n > 0 else None
            if v is not None:
                vals.append(float(v))
        return statistics.median(vals) if vals else None

    new_lines, replaced = [], []
    for key in sorted(groups, key=lambda k: (int(k[1]), k[0])):
        rs = groups[key]
        lcp, cls, inp = median(rs, "lcp"), median(rs, "cls"), median(rs, "inp")
        if lcp is None or cls is None or inp is None:
            print(f"REFUSED: {key[1]} {key[0]} is missing a metric (lcp={lcp} cls={cls} inp={inp})",
                  file=sys.stderr)
            return 2
        new_lines.append(json.dumps({
            "route": key[0], "size": key[1], "status": 200, "loaded": True,
            "lcp": lcp, "cls": cls, "inp": inp,
            "samples": len(rs),
            "lcp_samples": sorted(float(r["lcp"]) for r in rs if r.get("lcp") is not None),
            "vw": rs[0]["vw"], "vh": rs[0].get("vh"), "dpr": rs[0].get("dpr"),
            "ua_mobile": rs[0].get("ua_mobile"),
            "loadavg": round(max(r["loadavg"] for r in rs), 2),
            "loadavg_min": round(min(r["loadavg"] for r in rs), 2),
            "ts": max(r.get("ts") or "" for r in rs),
            "basis": "median of samples measured with perf-harness sha256 7f5cd6e2 (vw via "
                     "Emulation.setDeviceMetricsOverride)",
        }, sort_keys=False))
        replaced.append(key)

    old_lines = [l for l in baseline.read_text().splitlines() if l.strip()]
    kept, dropped = [], []
    for line in old_lines:
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            kept.append(line)
            continue
        key = (r.get("route"), str(r.get("size")))
        if key in replaced:
            dropped.append(key)
        else:
            kept.append(line)
    baseline.write_text("\n".join(kept + new_lines) + "\n")
    print(f"baseline: {baseline} rewritten")
    print(f"  replaced {len(dropped)} row(s), appended {len(new_lines)} width-proven row(s), "
          f"kept {len(kept)} untouched row(s)")
    for key in replaced:
        print(f"  {'replaced' if key in dropped else 'added':>9} {key[1]:>4} {key[0]}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--baseline", default=str(Path(__file__).with_name("perf-baseline.jsonl")))
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--apply", metavar="ROWS.jsonl",
                    help="splice newly measured rows (raw harness output) into the baseline")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if args.apply:
        return apply_rows(Path(args.baseline), Path(args.apply))

    path = Path(args.baseline)
    if not path.is_file():
        print(f"no baseline at {path}", file=sys.stderr)
        return 2
    try:
        rows = load(path)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"baseline unreadable: {exc}", file=sys.stderr)
        return 2

    failures, legacy, good = audit(rows)
    print(f"baseline: {path} rows={len(rows)} width-proven={len(good)} "
          f"legacy(no vw, outside the shell)={len(legacy)} shell_pairs={len(SHELL_ROUTES) * 2}")
    for f in failures:
        print(f"  REFUSED {f['size']:>4} {f['route']}: {f['reason']}")
    if legacy:
        print(f"  legacy rows still carrying an unmeasured width (drive to zero): {len(legacy)}")
        for route, size in sorted(legacy)[:15]:
            print(f"    {size:>4} {route}")
        if len(legacy) > 15:
            print(f"    ... and {len(legacy) - 15} more (the count above is the number)")
    if failures:
        print(f"RESULT: FAIL ({len(failures)} defect(s))")
        return 1
    print("RESULT: PASS (every shell row proves its viewport and carries its host load)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
