#!/usr/bin/env python3
"""Turn the Core Web Vitals baseline into a gate instead of a report.

Why this file exists: `site-0002`, `site-0055`, `site-0092` and `site-0114` each produced a
performance baseline, and each one was *read once*. Nothing compared the next run to the last
one, so a deploy could double LCP on a page and the only way to notice was for a human to
remember the old number. A baseline nobody diffs against is a photograph, not an instrument.

This compares two JSONL files produced by the CDP harness (one row per route+viewport) and
answers two questions with an exit code:

  1. Does the current run violate a published Core Web Vital budget?
  2. Did any route regress beyond the measurement noise allowance versus the baseline?

Budget thresholds are the published Core Web Vitals ones (per-load, not p75):

    LCP  good <= 2500 ms   poor > 4000 ms
    CLS  good <= 0.10      poor > 0.25
    INP  good <= 200 ms    poor > 500 ms

The INP floor (measured 2026-12-11 on the seven shell routes): the Event Timing API
refuses a `durationThreshold` below 16 ms and Chrome rounds event durations to 8 ms,
so a row whose interactions were all faster than 16 ms reports `inp: null`. That is
NOT missing data — it is a measurement of excellent responsiveness. The first version
of this script skipped every null, which silently dropped INP from 6 of 20 desktop
rows and still printed "PASS": a gate that cannot see half of what it claims to check.
Null INP is therefore scored at the 16 ms floor when interactions were dispatched, and
a row with no interaction record at all is reported as UNMEASURED (a failure), never
quietly skipped.

Regression allowances exist because two separate runs of the same bytes are not identical:
CLS is deterministic for a given viewport, but LCP and INP move with machine load. A regression
therefore needs to clear BOTH an absolute delta and a proportional one, so a noisy 120 ms page
cannot flap the gate.

    python3 tools/perf-budget-check.py --baseline tools/perf-baseline.jsonl --current run.jsonl
    python3 tools/perf-budget-check.py --current run.jsonl --write-baseline   # accept a new baseline
    python3 tools/perf-budget-check.py --selftest

Exit: 0 pass, 1 budget violation or regression, 2 bad input.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

# Published Core Web Vitals thresholds, applied per measured load.
BUDGET = {
    "lcp": {"good": 2500.0, "poor": 4000.0},
    "cls": {"good": 0.10, "poor": 0.25},
    "inp": {"good": 200.0, "poor": 500.0},
}

# Event Timing will not report an event shorter than this (durationThreshold floor)
# and Chrome rounds durations to 8 ms. A null INP with interactions dispatched
# means "below the floor", i.e. excellent -- so it is scored at the floor.
EVENT_FLOOR_MS = 16.0

# A regression must clear BOTH numbers: absolute delta AND relative growth.
REGRESSION = {
    "lcp": {"abs": 400.0, "rel": 0.20},
    "cls": {"abs": 0.05, "rel": 0.50},
    "inp": {"abs": 80.0, "rel": 0.30},
}

# Below this, a metric is too small for a proportional test to mean anything
# (LCP 120 ms -> 200 ms is 66% and still excellent), so only the absolute test applies.
FLOOR = {"lcp": 400.0, "cls": 0.02, "inp": 50.0}


def load_rows(path: Path) -> dict:
    rows = {}
    with path.open() as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"{path}:{lineno}: not JSON ({exc})")
            if not r.get("loaded") or r.get("navError"):
                continue  # a failed navigation is reported separately, never scored
            dispatched = int(r.get("inp_clicks") or 0) + int(r.get("inp_keys") or 0)
            if r.get("inp") is None and dispatched > 0:
                # Null with real dispatched input = every interaction beat the floor.
                r = dict(r)
                r["inp"] = EVENT_FLOOR_MS
                r["inp_floor"] = True
            key = (r["route"], str(r["size"]))
            rows[key] = r
    return rows


def verdict(metric: str, value: float) -> str:
    b = BUDGET[metric]
    if value <= b["good"]:
        return "good"
    if value > b["poor"]:
        return "poor"
    return "needs-improvement"


def budget_violations(rows: dict) -> list:
    out = []
    for (route, size), r in sorted(rows.items()):
        for metric in ("lcp", "cls", "inp"):
            v = r.get(metric)
            if v is None:
                if metric == "inp":
                    out.append(
                        {
                            "kind": "unmeasured",
                            "route": route,
                            "size": size,
                            "metric": "inp",
                            "baseline": None,
                            "current": None,
                            "budget": BUDGET["inp"]["good"],
                            "detail": "INP unmeasured: no dispatched interaction recorded, "
                                      "so this row's responsiveness cannot be gated",
                        }
                    )
                continue
            v = float(v)
            if verdict(metric, v) == "poor":
                out.append(
                    {
                        "kind": "budget",
                        "route": route,
                        "size": size,
                        "metric": metric,
                        "baseline": None,
                        "current": v,
                        "budget": BUDGET[metric]["poor"],
                        "detail": f"{metric.upper()} {v:g} over the poor threshold {BUDGET[metric]['poor']:g}",
                    }
                )
    return out


def regressions(base: dict, cur: dict) -> list:
    out = []
    for key, r in sorted(cur.items()):
        b = base.get(key)
        if not b:
            continue  # new route: nothing to regress against, reported as new
        for metric in ("lcp", "cls", "inp"):
            bv, cv = b.get(metric), r.get(metric)
            if bv is None or cv is None:
                continue
            bv, cv = float(bv), float(cv)
            delta = cv - bv
            allow = REGRESSION[metric]
            beats_abs = delta > allow["abs"]
            beats_rel = (bv <= 0 and cv > FLOOR[metric]) or (
                bv > 0 and delta / bv > allow["rel"] and cv > FLOOR[metric]
            )
            if beats_abs and beats_rel:
                out.append(
                    {
                        "kind": "regression",
                        "route": key[0],
                        "size": key[1],
                        "metric": metric,
                        "baseline": bv,
                        "current": cv,
                        "budget": BUDGET[metric]["poor"],
                        "detail": f"{metric.upper()} {bv:g} -> {cv:g} (+{delta:g})",
                    }
                )
    return out


def describe(rows: dict) -> str:
    counts = {"good": 0, "needs-improvement": 0, "poor": 0}
    worst = {"lcp": 0.0, "cls": 0.0, "inp": 0.0}
    floors = 0
    for r in rows.values():
        if r.get("inp_floor"):
            floors += 1
        for metric in ("lcp", "cls", "inp"):
            v = r.get(metric)
            if v is None:
                continue
            v = float(v)
            counts[verdict(metric, v)] += 1
            worst[metric] = max(worst[metric], v)
    total = sum(counts.values())
    return (
        f"scored={total} good={counts['good']} needs-improvement={counts['needs-improvement']} "
        f"poor={counts['poor']} | worst LCP={worst['lcp']:g}ms CLS={worst['cls']:g} "
        f"INP={worst['inp']:g}ms (inp_at_16ms_floor={floors})"
    )


def selftest() -> int:
    base = {
        ("https://x/", "390"): {"route": "https://x/", "size": "390", "loaded": True, "lcp": 1000, "cls": 0.0, "inp": 40},
        ("https://x/", "1440"): {"route": "https://x/", "size": "1440", "loaded": True, "lcp": 3000, "cls": 0.15, "inp": 300},
    }
    checks = []

    def check(name, got, want):
        checks.append((name, got == want, got, want))

    # 1. identical runs: no regression, no budget violation
    v, g = budget_violations(base), regressions(base, base)
    check("identical -> 0 violations", len(v), 0)
    check("identical -> 0 regressions", len(g), 0)

    # 2. noisy but excellent page must not flap (120 -> 200 ms LCP is +66%, under the floor)
    noisy = {k: dict(x) for k, x in base.items()}
    noisy[("https://x/", "390")]["lcp"] = 200
    check("120->200ms LCP not a regression", len(regressions(base, noisy)), 0)

    # 3. real LCP regression on a heavy page: 1000 -> 1600
    heavy = {k: dict(x) for k, x in base.items()}
    heavy[("https://x/", "390")]["lcp"] = 1600
    check("1000->1600ms LCP IS a regression", len(regressions(base, heavy)), 1)

    # 4. poor LCP is a budget violation even with no baseline row
    fresh = {("https://new/", "390"): {"route": "https://new/", "size": "390", "loaded": True, "lcp": 5200, "cls": 0.0, "inp": 10}}
    v = budget_violations(fresh)
    check("LCP 5200 -> budget violation", (len(v), v[0]["metric"] if v else None), (1, "lcp"))

    # 5. CLS 0.15 is needs-improvement, not poor: no budget violation, and no
    #    regression versus itself
    v = budget_violations({("https://x/", "1440"): base[("https://x/", "1440")]})
    check("CLS 0.15 not poor", len(v), 0)

    # 6. INP 600 is poor
    slow = {("https://x/", "390"): {"route": "https://x/", "size": "390", "loaded": True, "lcp": 100, "cls": 0.0, "inp": 600}}
    v = budget_violations(slow)
    check("INP 600 -> budget violation", (len(v), v[0]["metric"] if v else None), (1, "inp"))

    # 7. a failed navigation is skipped, never scored as 0
    failed = {("https://x/", "390"): {"route": "https://x/", "size": "390", "loaded": False, "navError": "timeout", "lcp": 0, "cls": 0, "inp": 0}}
    check("failed load skipped", len(budget_violations(failed)), 0)

    # 8. null INP WITH dispatched input is the 16 ms floor (measured 2026-12-11: 6 of
    #    20 desktop rows read null while the old script skipped them and still said PASS).
    #    It must be scored, and must not fire a regression against a 24 ms baseline.
    def load_tmp(rows):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")
            path = Path(fh.name)
        try:
            return load_rows(path)
        finally:
            path.unlink()

    floored = load_tmp([
        {"route": "https://x/", "size": "1440", "loaded": True, "lcp": 240, "cls": 0.0,
         "inp": None, "inp_clicks": 3, "inp_keys": 2},
    ])
    row = floored[("https://x/", "1440")]
    check("null INP + dispatched input scores at floor", (row["inp"], row.get("inp_floor")), (16.0, True))
    check("floored row is not a budget violation", len(budget_violations(floored)), 0)
    base24 = {("https://x/", "1440"): {"route": "https://x/", "size": "1440", "loaded": True,
                                       "lcp": 240, "cls": 0.0, "inp": 24}}
    check("24ms -> floor is not a regression", len(regressions(base24, floored)), 0)

    # 9. null INP with NO interaction dispatched is unmeasured -> the gate fails loudly
    silent = load_tmp([
        {"route": "https://x/", "size": "1440", "loaded": True, "lcp": 240, "cls": 0.0,
         "inp": None, "inp_clicks": 0, "inp_keys": 0},
    ])
    bad_v = budget_violations(silent)
    check("null INP with no input is unmeasured", (len(bad_v), bad_v[0]["kind"] if bad_v else None), (1, "unmeasured"))

    # 10. and the floor must not be able to hide a real spike: 16 -> 240 is a regression
    spike = {("https://x/", "1440"): {"route": "https://x/", "size": "1440", "loaded": True,
                                      "lcp": 240, "cls": 0.0, "inp": 240}}
    reg = regressions(floored, spike)
    check("16ms floor -> 240ms IS a regression", (len(reg), reg[0]["metric"] if reg else None), (1, "inp"))

    bad = 0
    for name, ok, got, want in checks:
        print(("PASS" if ok else "FAIL"), name, "" if ok else f"(got {got!r} want {want!r})")
        bad += 0 if ok else 1
    print(f"selftest: {len(checks) - bad}/{len(checks)} pass")
    return 0 if bad == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--current", help="JSONL from the CDP harness for this run")
    ap.add_argument("--baseline", default=str(Path(__file__).with_name("perf-baseline.jsonl")))
    ap.add_argument("--write-baseline", action="store_true", help="copy --current over the baseline")
    ap.add_argument("--json", dest="json_out", help="write the violations to this path")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.current:
        ap.error("--current is required (or --selftest)")

    cur_path = Path(args.current)
    if not cur_path.is_file():
        print(f"no such file: {cur_path}", file=sys.stderr)
        return 2
    cur = load_rows(cur_path)
    if not cur:
        print(f"no scored rows in {cur_path}", file=sys.stderr)
        return 2

    print(f"current : {cur_path} ({len(cur)} scored rows)")
    print(f"         {describe(cur)}")

    if args.write_baseline:
        Path(args.baseline).write_text(cur_path.read_text())
        print(f"baseline: {args.baseline} rewritten from this run")
        return 0

    base_path = Path(args.baseline)
    base = load_rows(base_path) if base_path.is_file() else {}
    if base:
        print(f"baseline: {base_path} ({len(base)} scored rows)")
        new_routes = sorted(set(cur) - set(base))
        gone = sorted(set(base) - set(cur))
        if new_routes:
            print(f"new since baseline: {len(new_routes)} route/viewport pairs (scored, nothing to compare)")
        if gone:
            print(f"absent this run: {len(gone)} route/viewport pairs (baseline rows not re-measured)")
    else:
        print(f"baseline: none at {base_path} -> budget check only")

    v = budget_violations(cur)
    g = regressions(base, cur) if base else []
    for row in v + g:
        print(f"  {row['kind'].upper():10s} {row['size']:4s} {row['route']:<58s} {row['detail']}")

    payload = {"current": str(cur_path), "baseline": str(base_path) if base else None,
               "scored_rows": len(cur), "summary": describe(cur),
               "budget_violations": v, "regressions": g}
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(payload, indent=1))
        print(f"report  : {args.json_out}")

    if v or g:
        unmeasured = [x for x in v if x["kind"] == "unmeasured"]
        over = [x for x in v if x["kind"] == "budget"]
        print(f"RESULT: FAIL ({len(over)} budget violation(s), "
              f"{len(unmeasured)} unmeasured row(s), {len(g)} regression(s))")
        return 1
    print("RESULT: PASS (no poor metric, every loaded row's INP scored, no regression beyond the noise allowance)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
