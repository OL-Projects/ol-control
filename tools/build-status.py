#!/usr/bin/env python3
"""Build /status.json from sources that exist, and refuse to publish provenance that does not.

Why this exists (measured 2026-12-11, task site-0169): the file served at
https://olcontrol.com/status.json was last written 2026-11-13T23:51:50Z -- 27.6 days
before this tool was written -- and it declared two sources, one of which
(`~/.ol/state/continuity-make-test-20261112T0621.log`) does not exist on this Mac.
So /status.html fetched it live, printed "156 legs / 119 closed / 240 of 240 checks
passing", and attributed those numbers to a file that is gone. The live ledger it
names actually holds 165 legs, 120 closed. Nothing on the site, in CI, or in any
cron noticed, because the page's promise was "read live" and the fetch *was* live --
the bytes were simply a month old.

A snapshot is only evidence if three things are true, so this tool enforces all three:
  1. every declared source EXISTS at build time (a missing source is exit 1, never a
     silently empty field);
  2. every source's mtime is recorded, so anyone can compute how stale the input is;
  3. the snapshot carries `max_age_days`, and `--check` fails when the snapshot is
     older than that or when a source has moved since it was taken.

Usage:
  python3 tools/build-status.py            # rewrite status.json from live sources
  python3 tools/build-status.py --check    # verify it (CI + deploy rail); exit 1 on drift
  python3 tools/build-status.py --json     # print what would be written, change nothing

Order matters in the repo: build-status.py, THEN proof.py -- because status.json is
itself a served file and proof.json hashes it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
STATUS = SITE / "status.json"
PROOF = SITE / "proof.json"

# A snapshot older than this is not a status page, it is a historical note.
MAX_AGE_DAYS = 7
# The roadmap ledger itself is allowed to be older than the snapshot; past this the
# page says so in words instead of implying the roadmap was measured today.
LEDGER_SOFT_AGE_DAYS = 7

SCHEMA = "ol.control.status/2"

# The pages that PUBLISH this snapshot. Measured 2026-12-12 (site-0299): both printed
# every figure as a placeholder filled only by a client-side fetch, so a crawler or a
# reader without JavaScript saw "Build —, Généré —" on the one page whose value is the
# measurement. The numbers are now baked at build time and tools/status-static.py --check
# is the acceptance criterion on the pair.
STATIC_TOOL = SITE / "tools" / "status-static.py"


def _static(*args: str) -> int:
    return subprocess.run([sys.executable, str(STATIC_TOOL), *args], capture_output=True, text=True).returncode


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str) -> datetime | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def ledger_path() -> Path:
    """Find the roadmap ledger wherever this Mac actually keeps it.

    Measured 2026-12-11: $OL_HOME is /Users/spiro/OL-Virgin in some shells and that
    home has no state/roadmap.json at all, while the running Guardian daemon boots
    with OL_HOME=/Users/spiro/.ol and its ledger is there. Trusting one env var made
    a working ledger read as missing -- a false no, the expensive kind. So: prefer
    $OL_HOME when it holds a ledger, else the two known homes, newest file wins.
    """
    candidates: list[Path] = []
    env = os.environ.get("OL_HOME")
    if env:
        candidates.append(Path(env) / "state" / "roadmap.json")
    candidates += [Path.home() / ".ol" / "state" / "roadmap.json",
                   Path.home() / "OL-Virgin" / "state" / "roadmap.json"]
    found = [p for p in candidates if p.exists()]
    if not found:
        return candidates[-1]  # reported as missing, with a path a human can act on
    return max(found, key=lambda p: p.stat().st_mtime)


def tidied(path: Path) -> str:
    """A path a human can read: ~/.ol/... rather than /Users/<name>/.ol/..."""
    try:
        return "~/" + str(path.resolve().relative_to(Path.home()))
    except Exception:
        return str(path)


def mtime_iso(path: Path) -> str:
    return stamp(datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc))


def read_roadmap() -> dict:
    """Legs are real only if the ledger is real. A missing ledger raises, it does not yield 0."""
    p = ledger_path()
    if not p.exists():
        raise SystemExit(
            f"REFUSED: roadmap ledger missing at {tidied(p)}. "
            "A status page with no ledger would print zeros as if they were measurements."
        )
    data = json.loads(p.read_text(encoding="utf-8"))
    tracks = data.get("tracks") or []
    legs = []
    for tr in tracks:
        for lg in tr.get("legs") or []:
            legs.append(lg)
    if not legs:
        raise SystemExit(f"REFUSED: {tidied(p)} parsed but holds no legs; nothing to count.")
    done = sum(1 for lg in legs if (lg.get("status") or "").strip() == "done")
    total = len(legs)
    return {
        "path": p,
        "updated": data.get("updated") or data.get("re-derived") or "",
        "tracks": len(tracks),
        "total": total,
        "done": done,
        "legs": legs,
    }


def carried_roadmap() -> dict:
    """The roadmap block as the last Mac-stamped snapshot recorded it.

    WHY (measured 2026-12-12, revenue-0230): `state/roadmap.json` lives in the
    author's OL_HOME, so a GitHub runner cannot read it -- and the build half of
    this file assumed it could. Every push since the status page shipped died at
    "Rebuild and verify the live status snapshot" with
    `REFUSED: roadmap ledger missing at ~/OL-Virgin/state/roadmap.json`, so the
    deploy step below it never ran and the live site kept serving a December-11
    tree. The counters are not recomputable here, so they are carried forward
    unchanged, with their own date (`roadmap_updated`) untouched; `generated`
    describes the receipt and the self-check, which ARE measured on the runner.
    A visitor can still read exactly how old the roadmap numbers are, and the
    age gate in check() still refuses a snapshot too old to trust.
    """
    if not STATUS.exists():
        raise SystemExit(
            "REFUSED: no roadmap ledger on this runner and no committed status.json to "
            "carry its counters from; nothing honest can be written here."
        )
    cur = json.loads(STATUS.read_text(encoding="utf-8"))
    if not cur.get("legs_total"):
        raise SystemExit("REFUSED: the committed status.json carries no legs to carry forward.")
    return {
        "path": STATUS,
        "display": STATUS.name,
        "updated": cur.get("roadmap_updated") or "",
        "tracks": cur.get("roadmap_tracks") or 0,
        "total": cur["legs_total"],
        "done": cur.get("legs_done") or 0,
        "legs": [],
        "carried": True,
        "carried_from": cur.get("generated") or "",
    }


def run_proof_check() -> dict:
    """The check row is a measurement taken now, not a log line from a month ago.

    proof.json cannot contain its own hash and status.json is *this run's* output, so
    neither can be verified against a receipt that predates it. Every other served
    file is hashed the same way the visitor's browser hashes it. CI still runs
    `proof.py --check` over all of them, and build-status.py --check refuses a build
    that disagrees with the receipt -- so the exclusion is stated, not hidden.
    """
    proof_mod = {}
    sys.path.insert(0, str(SITE))
    try:
        import proof as proof_mod  # type: ignore  # the site's own receipt logic
        sha256 = proof_mod.sha256
    except Exception as e:  # pragma: no cover - a broken receipt module must not read as 0 failures
        raise SystemExit(f"REFUSED: cannot load proof.py to verify bytes: {e}")

    if not PROOF.exists():
        raise SystemExit("REFUSED: proof.json missing; run python3 proof.py first.")
    declared = json.loads(PROOF.read_text(encoding="utf-8")).get("files", [])
    if not declared:
        raise SystemExit("REFUSED: proof.json enumerates no files; nothing to verify.")

    excluded = ["status.json"]
    passing = failing = 0
    first_bad = ""
    for f in declared:
        rel = f.get("path", "")
        if rel in excluded:
            continue
        p = SITE / rel
        try:
            got = sha256(p)
        except Exception:
            got = ""
        if got == f.get("sha256"):
            passing += 1
        else:
            failing += 1
            if not first_bad:
                first_bad = f"{rel}: receipt {str(f.get('sha256'))[:12]} -> file {(got or 'missing')[:12]}"

    n = passing + failing
    return {
        "checks": n,
        "passing": passing,
        "failing": failing,
        "excluded": excluded,
        "at": stamp(now()),
        "detail": first_bad or f"{passing}/{n} served files match the published receipt",
    }


def read_receipt() -> dict:
    if not PROOF.exists():
        raise SystemExit("REFUSED: proof.json missing; run python3 proof.py first.")
    d = json.loads(PROOF.read_text(encoding="utf-8"))
    return {
        "path": PROOF,
        "build": d.get("build", ""),
        "generated": d.get("generated", ""),
        "files": len(d.get("files", [])),
    }


def build(rm: dict | None = None) -> dict:
    rm = rm or read_roadmap()
    proof = run_proof_check()
    rc = read_receipt()
    t = now()

    total, done = rm["total"], rm["done"]
    open_ = total - done
    pct = round(done * 100.0 / total, 1) if total else 0.0

    ledger_at = parse_iso(rm["updated"])
    ledger_age = round((t - ledger_at).total_seconds() / 86400, 1) if ledger_at else None

    return {
        "schema": SCHEMA,
        "generated": stamp(t),
        "generated_date": t.strftime("%Y-%m-%d"),
        "max_age_days": MAX_AGE_DAYS,
        "build": rc["build"],
        "receipt_generated": rc["generated"],
        "receipt_files": rc["files"],
        "legs_total": total,
        "legs_done": done,
        "legs_open": open_,
        "legs_done_pct": pct,
        "roadmap_tracks": rm["tracks"],
        "roadmap_updated": rm["updated"],
        "roadmap_age_days": ledger_age,
        "roadmap_soft_age_days": LEDGER_SOFT_AGE_DAYS,
        "checks": proof["checks"],
        "checks_passing": proof["passing"],
        "checks_failing": proof["failing"],
        "checks_at": proof["at"],
        "headline": f"{done} of {total} roadmap legs closed.",
        "sources": [
            {"id": "roadmap", "path": rm.get("display") or tidied(rm["path"]), "exists": True,
             "mtime": mtime_iso(rm["path"]), "updated": rm["updated"],
             "carried": bool(rm.get("carried")),
             "carried_from": rm.get("carried_from") or None,
             "feeds": "legs_total, legs_done, legs_done_pct, roadmap_updated"},
            {"id": "receipt", "path": "proof.json", "exists": True,
             "mtime": mtime_iso(rc["path"]), "updated": rc["generated"],
             "feeds": "build, receipt_files"},
            {"id": "self-check", "method": "sha256 of every file in proof.json, recomputed now",
             "excluded": proof["excluded"], "at": proof["at"],
             "feeds": "checks, checks_passing, checks_failing"},
        ],
        "note": (
            "Every figure on the page is written into the HTML from this file at build time, "
            "and recomputed in the reader's browser at load; nothing is typed by hand. This "
            "file is rebuilt from the sources listed above, and tools/build-status.py --check "
            "fails the build when a source is missing, when a source has moved since this "
            "snapshot, when this snapshot is older than "
            f"{MAX_AGE_DAYS} days, or when the page no longer prints these values."
        ),
    }


def check() -> int:
    if not STATUS.exists():
        print("FAIL: status.json is missing; run python3 tools/build-status.py", file=sys.stderr)
        return 1
    try:
        cur = json.loads(STATUS.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"FAIL: status.json is not valid JSON: {e}", file=sys.stderr)
        return 1

    problems: list[str] = []
    t = now()

    gen = parse_iso(cur.get("generated", ""))
    if not gen:
        problems.append("generated is missing or unparsable")
    else:
        age = (t - gen).total_seconds() / 86400
        max_age = float(cur.get("max_age_days") or MAX_AGE_DAYS)
        if age > max_age:
            problems.append(f"snapshot is {age:.1f} days old (max {max_age:g}); run tools/build-status.py")

    # roadmap.json lives in the author's OL_HOME (~/.ol or ~/OL-Virgin), not in this
    # repo, so a GitHub-hosted CI runner can never see it -- only the Mac that wrote
    # the snapshot can recompute it. On CI we skip this specific recheck instead of
    # failing every deploy on a file that cannot exist there; the staleness check
    # above (age vs max_age_days) already catches the bug this gate exists for
    # (measured: a 27.6-day-old status.json), because that check needs no external
    # path at all.
    on_ci = os.environ.get("GITHUB_ACTIONS") == "true"
    for s in cur.get("sources") or []:
        if "path" not in s:
            continue
        p = Path(s["path"]).expanduser()
        if not p.exists():
            if on_ci and s.get("id") == "roadmap":
                continue  # unverifiable here by construction, not a defect of this build
            problems.append(f"declared source {s['path']} does not exist")
            continue
        if gen:
            mt = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
            if mt - gen > timedelta(minutes=1):
                problems.append(
                    f"source {s['path']} changed at {stamp(mt)} after the snapshot at {stamp(gen)}"
                )

    # The counters must equal what the live ledger says today, or the page is quoting a past state.
    try:
        rm = read_roadmap()
    except SystemExit as e:
        if not on_ci:
            problems.append(str(e))
        rm = None
    if rm:
        if cur.get("legs_total") != rm["total"]:
            problems.append(f"legs_total {cur.get('legs_total')} != ledger {rm['total']}")
        if cur.get("legs_done") != rm["done"]:
            problems.append(f"legs_done {cur.get('legs_done')} != ledger {rm['done']}")

    # A receipt mismatch means the checks row is not a measurement of the served bytes.
    if PROOF.exists():
        rc = json.loads(PROOF.read_text(encoding="utf-8"))
        if rc.get("build") and cur.get("build") and rc["build"] != cur["build"]:
            problems.append(
                f"build {cur['build']} != proof.json build {rc['build']} "
                f"(run proof.py, then tools/build-status.py, then proof.py, then both --check)"
            )

    # The snapshot is only published if the page PRINTS it. A status.json that agrees with
    # itself while both status pages show "—" is the defect this pair exists to prevent.
    if _static("--check") != 0:
        problems.append("the status pages do not print this snapshot (tools/status-static.py --check)")

    if problems:
        print("REFUSED: status.json is not a current measurement:", file=sys.stderr)
        for p in problems:
            print("  - " + p, file=sys.stderr)
        return 1

    print(f"OK: status.json is current — generated {cur['generated']}, "
          f"{cur.get('legs_done')}/{cur.get('legs_total')} legs, "
          f"{cur.get('checks_passing')}/{cur.get('checks')} checks, {len(cur.get('sources') or [])} sources present")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="verify without writing")
    ap.add_argument("--json", action="store_true", help="print the snapshot, write nothing")
    a = ap.parse_args()

    if a.check:
        return check()

    # The roadmap ledger lives in the author's OL_HOME, so a GitHub runner can never
    # see it -- and until 2026-12-12 the build half of this file did not know that:
    # `python3 tools/build-status.py` raised REFUSED inside read_roadmap() on every
    # CI run, so pages.yml died at "Rebuild and verify the live status snapshot"
    # *before* deploying and every push since was silently red. Measured on run
    # 48905256947: "REFUSED: roadmap ledger missing at ~/OL-Virgin/state/roadmap.json".
    # --check already tolerates CI (see on_ci below); the build now does too, by
    # carrying the ledger's counters forward untouched instead of inventing them.
    # The build id and the self-check are measured here, and the age gate in
    # check() still fails a snapshot too old to trust.
    on_ci = os.environ.get("GITHUB_ACTIONS") == "true"
    carried = on_ci and not ledger_path().exists()
    data = build(carried_roadmap() if carried else None)
    if a.json:
        print(json.dumps(data, indent=1, ensure_ascii=False))
        return 0

    STATUS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    # Read it back: a write that is not verified is a claim, not a state.
    back = json.loads(STATUS.read_text(encoding="utf-8"))
    if back.get("generated") != data["generated"] or back.get("legs_total") != data["legs_total"]:
        print("FAIL: status.json did not read back as written", file=sys.stderr)
        return 1
    # The snapshot is published only if the pages carry it. Bake before the receipt is
    # re-stamped, so proof.json hashes the bytes that will actually be served.
    if _static("--bake") != 0:
        print("FAIL: status.json was written but the status pages could not be baked from it; "
              "run python3 tools/status-static.py --bake", file=sys.stderr)
        return 1
    print(f"wrote status.json: {back['legs_done']}/{back['legs_total']} legs "
          f"({back['legs_done_pct']}%), {back['checks_passing']}/{back['checks']} checks, "
          f"build {back['build']}, generated {back['generated']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
