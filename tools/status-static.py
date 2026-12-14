#!/usr/bin/env python3
"""The status page must PRINT the snapshot it was built from — not fetch it after load.

Why this exists (measured 2026-12-12, task site-0299): /status.html and /en/status.html
published every measured value as an em-dash placeholder:

  <span>Build <b id="sv-build">—</b></span>
  <span>Généré <b id="sv-gen">—</b></span>
  <span><b id="sv-count">—</b></span>
  <div class="sv-grid" id="sv-grid" hidden> <b id="sv-legs">—</b> ...

and filled them ONLY after two client-side fetches (/proof.json, /status.json). Measured
that day: `grep -c b7dedda status.html` -> 0, `grep -c 186 status.html` -> 0,
`grep -c 72.7 status.html` -> 0. The page's lede claims "the numbers below are read live",
and on a machine with JavaScript they are — but a crawler, an AI agent, a reader without
JavaScript, or a reader whose fetch is blocked/CORS-refused sees a status page whose every
figure is "—". The one page whose entire value is a published measurement published none,
and section 02 was `hidden`, so it was not even laid out.

This is the site-0256 lesson ("the proof pages print their survey in the HTML — that is
the copy a crawler, an AI agent and a no-JS reader see") applied to the last page that had
never been converted: its sibling pages were rebuilt from the survey; this one was not.

So: the numbers are BAKED at build time from the very files the page cites, the JS refresh
stays as a live upgrade on top, and this tool is the acceptance criterion on the pair:
  --bake      write the values into status.html and en/status.html from status.json+proof.json
  --check     fail when a slot is still "—", when a baked value disagrees with the snapshot,
              or when the grid is hidden again (CI, fatal)
  --live      read the bytes a visitor actually gets (olcontrol.com) and apply the same rules,
              comparing each baked value to the snapshot served from the same deploy
  --selftest  four fixtures: one that must pass, three mutations that must be refused

A value that is baked at deploy time is a claim about that deploy; --live therefore compares
the page against the /status.json served beside it, not against a local file.

Usage:
  python3 tools/status-static.py --bake
  python3 tools/status-static.py --check
  python3 tools/status-static.py --live
  python3 tools/status-static.py --selftest
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent

PAGES = {
    "fr": ("status.html", {"count": "fichiers", "lede": "Dernière mesure de la feuille de route : ",
                           "headline": "{done} des {total} legs de la feuille de route sont fermés.",
                           "note_roadmap": "Feuille de route arrêtée au ", "note_roadmap_age": " ; elle avait ",
                           "note_roadmap_age_end": " jours au moment de cette mesure.",
                           "note_checks": "Vérifications exécutées le ",
                           "note_snapshot": "Instantané pris le ",
                           "stale": "ce n'est pas une mesure du jour — la page le dit au lieu de le masquer"}),
    "en": ("en/status.html", {"count": "files", "lede": "Roadmap last measured: ",
                              "headline": "{done} of {total} roadmap legs closed.",
                              "note_roadmap": "Roadmap last updated ", "note_roadmap_age": "; it was ",
                              "note_roadmap_age_end": " days old when this measurement was taken.",
                              "note_checks": "Checks run ",
                              "note_snapshot": "Snapshot taken ",
                              "stale": "this is not a measurement of today — the page says so instead of hiding it"}),
}

SLOTS = ("sv-build", "sv-gen", "sv-count", "sv-legs", "sv-done", "sv-pct", "sv-checks", "sv-pass")
DASH = "\u2014"


# ---------------------------------------------------------------- reading a page
def parse_page(text: str) -> dict:
    """Pull the published slots out of the served HTML, exactly as a no-JS reader sees them."""
    got = {}
    for sid in SLOTS:
        # sv-legs/sv-done/sv-checks are <b>; sv-pct/sv-pass are <span> nested inside the
        # label cell. Both are published to the reader; the tag is not the point.
        m = re.search(r'<(b|span) id="%s">(.*?)</\1>' % sid, text, re.S)
        got[sid] = None if m is None else re.sub(r"\s+", " ", m.group(2)).strip()
    m = re.search(r'<div class="sv-grid" id="sv-grid"([^>]*)>', text)
    got["grid"] = None if m is None else m.group(1).strip()
    m = re.search(r'<p class="lede" id="sv-status-lede">(.*?)</p>', text, re.S)
    got["lede"] = None if m is None else re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r'<p class="sv-note" id="sv-status-note"([^>]*)>(.*?)</p>', text, re.S)
    got["note_attr"] = None if m is None else m.group(1).strip()
    got["note"] = None if m is None else re.sub(r"\s+", " ", m.group(2)).strip()
    return got


# ---------------------------------------------------------------- what the page must say
def headline_text(data: dict, lang: str) -> str:
    """The opening sentence of the provenance note, in the page's own language.

    Measured 2026-12-14 (site-0357): the note's first sentence came from
    status.json's `headline`, a single English string, so the French page printed
    "120 of 165 roadmap legs closed." -- and this tool enforced it, because the
    expected note was built from the same English field on both languages. The
    sentence is now derived from the counts in the language of the page; the
    counts are the same two slots the page already prints.
    """
    w = PAGES[lang][1]
    done, total = data.get("legs_done"), data.get("legs_total")
    if done is None or total is None:
        return str(data.get("headline") or "")
    return w["headline"].format(done=done, total=total)


def expected(data: dict, proof: dict, lang: str) -> dict:
    w = PAGES[lang][1]
    build = str(data.get("build") or "")
    return {
        "sv-build": build[:12],
        "sv-gen": str(data.get("receipt_generated") or ""),
        "sv-count": "%s %s" % (data.get("receipt_files"), w["count"]),
        "sv-legs": str(data.get("legs_total")),
        "sv-done": str(data.get("legs_done")),
        "sv-pct": str(data.get("legs_done_pct")),
        "sv-checks": str(data.get("checks")),
        "sv-pass": str(data.get("checks_passing")),
        "_lede": w["lede"] + str(data.get("generated_date") or "") + ".",
        "_note_parts": [
            headline_text(data, lang),
            w["note_snapshot"] + str(data.get("generated") or "") + ".",
            w["note_roadmap"] + str(data.get("roadmap_updated") or "")[:10] + w["note_roadmap_age"]
            + str(data.get("roadmap_age_days")) + w["note_roadmap_age_end"],
            w["note_checks"] + str(data.get("checks_at") or "")[:10] + ".",
        ],
    }


def verify(text: str, data: dict, proof: dict, lang: str) -> list[str]:
    got, exp = parse_page(text), expected(data, proof, lang)
    name = PAGES[lang][0]
    bad: list[str] = []

    for sid in SLOTS:
        if got[sid] is None:
            bad.append("%s: slot %s missing from the markup" % (name, sid))
        elif got[sid] == DASH:
            bad.append("%s: %s is still the %r placeholder — the page prints no measurement"
                       % (name, sid, DASH))
        elif got[sid] != exp[sid]:
            bad.append("%s: %s says %r, the snapshot says %r" % (name, sid, got[sid], exp[sid]))

    if got["grid"] is None:
        bad.append("%s: the sv-grid section is gone" % name)
    elif "hidden" in got["grid"].split():
        bad.append("%s: sv-grid is hidden again, so a reader without JavaScript sees no numbers" % name)

    if got["lede"] is None:
        bad.append("%s: sv-status-lede missing" % name)
    elif got["lede"] != exp["_lede"]:
        bad.append("%s: lede says %r, expected %r" % (name, got["lede"], exp["_lede"]))

    if got["note"] is None or not got["note"]:
        bad.append("%s: sv-status-note is empty — the page hides how old the measurement is" % name)
    else:
        for part in exp["_note_parts"]:
            if part and part not in got["note"]:
                bad.append("%s: note does not carry %r" % (name, part[:70]))
        # a note in the wrong language is a defect on a bilingual shell: measured
        # 2026-12-14 (site-0357) the FR page printed "120 of 165 roadmap legs
        # closed." and every check passed, because both languages expected the same
        # English string out of status.json.
        for other in PAGES:
            if other == lang:
                continue
            foreign = headline_text(data, other)
            if foreign and foreign != exp["_note_parts"][0] and foreign in got["note"]:
                bad.append("%s: the note carries the %s sentence %r — language leak"
                           % (name, other, foreign[:70]))
        if got["note_attr"] and "hidden" in got["note_attr"].split():
            bad.append("%s: sv-status-note is hidden, so its provenance is not read" % name)
    return bad


# ---------------------------------------------------------------- baking
def render(text: str, data: dict, proof: dict, lang: str) -> str:
    exp = expected(data, proof, lang)
    out = text
    for sid in SLOTS:
        out, n = re.subn(r'(<(?:b|span) id="%s">)(.*?)(</(?:b|span)>)' % sid,
                         lambda m: m.group(1) + exp[sid] + m.group(3), out, count=1, flags=re.S)
        if n != 1:
            raise SystemExit("REFUSED: cannot find %s in %s" % (sid, PAGES[lang][0]))
    out, n = re.subn(r'(<p class="lede" id="sv-status-lede">)(.*?)(</p>)',
                     lambda m: m.group(1) + exp["_lede"] + m.group(3), out, count=1, flags=re.S)
    if n != 1:
        raise SystemExit("REFUSED: cannot find sv-status-lede in %s" % PAGES[lang][0])
    # The grid and the provenance note are laid out for a static reader; the JS only upgrades
    # them. `hidden` here means "nothing to show until a fetch lands", which is the defect.
    out, n = re.subn(r'<div class="sv-grid" id="sv-grid"[^>]*>', '<div class="sv-grid" id="sv-grid">', out, count=1)
    if n != 1:
        raise SystemExit("REFUSED: cannot find sv-grid in %s" % PAGES[lang][0])
    note = " ".join(p for p in exp["_note_parts"] if p)
    warn = (data.get("roadmap_age_days") or 0) > (data.get("roadmap_soft_age_days") or 7)
    if warn:
        note += ' <span class="sv-stale">' + PAGES[lang][1]["stale"] + "</span>"
    out, n = re.subn(r'(<p class="sv-note" id="sv-status-note")([^>]*)>(.*?)(</p>)',
                     lambda m: m.group(1) + m.group(2).replace(" hidden", "") + ">" + note + m.group(4),
                     out, count=1, flags=re.S)
    if n != 1:
        raise SystemExit("REFUSED: cannot find sv-status-note in %s" % PAGES[lang][0])
    return out


def load(root: Path) -> tuple[dict, dict]:
    status = json.loads((root / "status.json").read_text(encoding="utf-8"))
    proof_path = root / "proof.json"
    proof = json.loads(proof_path.read_text(encoding="utf-8")) if proof_path.exists() else {}
    return status, proof


def bake(root: Path = SITE) -> int:
    data, proof = load(root)
    changed = []
    for lang, (rel, _) in PAGES.items():
        p = root / rel
        before = p.read_text(encoding="utf-8")
        after = render(before, data, proof, lang)
        if after != before:
            p.write_text(after, encoding="utf-8")
            changed.append(rel)
        back = p.read_text(encoding="utf-8")
        if back != after:
            print("FAIL: %s did not read back as written" % rel, file=sys.stderr)
            return 1
    bad = []
    for lang, (rel, _) in PAGES.items():
        bad += verify((root / rel).read_text(encoding="utf-8"), data, proof, lang)
    if bad:
        print("FAIL: the baked pages still do not carry the snapshot:", file=sys.stderr)
        for b in bad:
            print("  - " + b, file=sys.stderr)
        return 1
    print("baked %d status page(s) from status.json: build %s, %s/%s legs, %s/%s checks"
          % (2, str(data.get("build"))[:12], data.get("legs_done"), data.get("legs_total"),
             data.get("checks_passing"), data.get("checks")))
    if changed:
        print("  rewritten: " + ", ".join(changed) + "  (re-run proof.py: these are served files)")
    return 0


def check_local(root: Path = SITE) -> int:
    data, proof = load(root)
    bad = []
    for lang, (rel, _) in PAGES.items():
        bad += verify((root / rel).read_text(encoding="utf-8"), data, proof, lang)
    if bad:
        print("REFUSED: the status pages do not print the snapshot they were built from:", file=sys.stderr)
        for b in bad:
            print("  - " + b, file=sys.stderr)
        print("  fix: python3 tools/build-status.py && python3 tools/status-static.py --bake && python3 proof.py",
              file=sys.stderr)
        return 1
    print("OK: both status pages print the snapshot they were built from "
          "(%d slots each, grid visible, note carrying its provenance)" % len(SLOTS))
    return 0


# ---------------------------------------------------------------- live
BASE = "https://olcontrol.com"


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"user-agent": "OL-status-static-gate", "cache-control": "no-cache"})
    with urllib.request.urlopen(req, timeout=45) as r:
        return r.read().decode("utf-8", "replace")


def check_live() -> int:
    try:
        status = json.loads(fetch(BASE + "/status.json"))
        proof = json.loads(fetch(BASE + "/proof.json"))
    except (urllib.error.URLError, ValueError) as e:
        print("REFUSED: cannot read the live snapshot (%s); an unreadable check is a failure, not a pass" % e,
              file=sys.stderr)
        return 1
    # The build a baked page names must be the build the served receipt names: same deploy.
    if status.get("build") and proof.get("build") and status["build"] != proof["build"]:
        print("REFUSED: live status.json build %r != live proof.json build %r"
              % (status["build"], proof["build"]), file=sys.stderr)
        return 1
    bad = []
    for lang, (rel, _) in PAGES.items():
        try:
            text = fetch("%s/%s" % (BASE, rel))
        except urllib.error.URLError as e:
            bad.append("%s: HTTP fetch failed (%s)" % (rel, e))
            continue
        bad += verify(text, status, proof, lang)
    if bad:
        print("REFUSED: the live status pages do not print the snapshot served beside them:", file=sys.stderr)
        for b in bad:
            print("  - " + b, file=sys.stderr)
        return 1
    print("OK: live status pages print the live snapshot — build %s, %s/%s legs, %s/%s checks"
          % (str(status.get("build"))[:12], status.get("legs_done"), status.get("legs_total"),
             status.get("checks_passing"), status.get("checks")))
    return 0


# ---------------------------------------------------------------- selftest
SAMPLE = """<p class="lede" id="sv-status-lede">—</p>
<span>Build <b id="sv-build">—</b></span><span>Generated <b id="sv-gen">—</b></span>
<span><b id="sv-count">—</b></span>
<div class="sv-grid" id="sv-grid" hidden><b id="sv-legs">—</b><b id="sv-done">—</b><b id="sv-pct">—</b>
<b id="sv-checks">—</b><b id="sv-pass">—</b></div>
<p class="sv-note" id="sv-status-note" hidden></p>"""


def selftest() -> int:
    data = {"build": "abcdef1234567890", "receipt_generated": "2026-12-12T22:31:29Z",
            "receipt_files": 187, "legs_total": 165, "legs_done": 120, "legs_done_pct": 72.7,
            "checks": 186, "checks_passing": 186, "generated_date": "2026-12-12",
            "generated": "2026-12-12T22:31:40Z", "headline": "120 of 165 roadmap legs closed.",
            "roadmap_updated": "2026-11-26T13:20Z", "roadmap_age_days": 16.4,
            "roadmap_soft_age_days": 7, "checks_at": "2026-12-12T22:31:40Z"}
    baked = render(SAMPLE, data, {}, "en")
    cases = []

    cases.append(("render passes", verify(baked, data, {}, "en"), 0))
    cases.append(("placeholder left", verify(SAMPLE, data, {}, "en"), 1))
    mutated = baked.replace(">165<", ">170<", 1)
    cases.append(("wrong leg count", verify(mutated, data, {}, "en"), 1))
    regressed = baked.replace('<div class="sv-grid" id="sv-grid">', '<div class="sv-grid" id="sv-grid" hidden>', 1)
    cases.append(("grid hidden again", verify(regressed, data, {}, "en"), 1))
    lying = baked.replace(">186<", ">240<", 1)
    cases.append(("checks disagree", verify(lying, data, {}, "en"), 1))

    # the FR page must be French: rendered from the same snapshot, it must pass, and
    # the English sentence in its note must be refused (measured defect 2026-12-14)
    baked_fr = render(SAMPLE, data, {}, "fr")
    cases.append(("fr render passes", verify(baked_fr, data, {}, "fr"), 0))
    en_sentence = "120 of 165 roadmap legs closed."
    leaked = baked_fr.replace(headline_text(data, "fr"), en_sentence, 1)
    cases.append(("fr page carries EN sentence", verify(leaked, data, {}, "fr"), 1))

    ok = 0
    for name, problems, want_fail in cases:
        failed = 1 if problems else 0
        good = failed == want_fail
        ok += good
        print("%s %-22s -> %s%s" % ("PASS" if good else "FAIL", name,
                                    "refused: " + problems[0][:60] if problems else "accepted",
                                    "" if good else "   (expected %s)" % ("refusal" if want_fail else "acceptance")))
    print("%d/%d selftest cases" % (ok, len(cases)))
    return 0 if ok == len(cases) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bake", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.live:
        return check_live()
    if a.check:
        return check_local()
    if a.bake:
        return bake()
    print("usage: --bake | --check | --live | --selftest", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
