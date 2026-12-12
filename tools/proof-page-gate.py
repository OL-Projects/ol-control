#!/usr/bin/env python3
"""Refuse a proof page that disagrees with the receipt it publishes beside it.

/preuves.html and /en/proof.html say, in public, "every source we cite, checked at
deploy", and they print the survey numbers in the HTML so a reader without
JavaScript (a crawler, an AI agent, a text browser) still sees them. Those numbers
are written by tools/build-proof-pages.py from receipts.json.

Measured 2026-12-12T09:16Z on the live host: the two pages printed
"6 of 10 sources answered as expected ... 3 refuse robots" while the /receipts.json
served from the SAME deploy said verified=7, refused=2. Cause: CI re-surveys the
sources (tools/receipts.py) and uploads the fresh JSON, but never recomposes the
pages, so the deploy pairs a fresh measurement with an old page. proof.py cannot see
it -- it proves a file's bytes match that file's hash, and a page compared with
itself can never reveal a contradiction with the file it links to.

So this gate reads the pair the way a visitor does: the HTML as text, the JSON as
data. It fails when
  (summary)  a printed counter differs from the count of rows carrying that state
  (stamp)    the survey time printed on the page is not the JSON's generated stamp
  (sources)  a measured source is not linked on the page, or a card is unaccounted
  (switcher) the FR/EN switch points somewhere other than the counterpart page
             (measured: both proof pages sent every language click to /status.html)
  (hreflang) the two pages are not each other's canonical/alternate

  python3 tools/proof-page-gate.py            # the committed pair
  python3 tools/proof-page-gate.py --live     # the bytes olcontrol.com serves now
  python3 tools/proof-page-gate.py --selftest # prove each refusal on a mutated copy

Exit 0 only when every check passes on every page.
"""
from __future__ import annotations

import argparse
import html as htmlmod
import json
import re
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

SITE = Path(__file__).resolve().parent.parent
RECEIPTS = "receipts.json"
PAGES = {
    "fr": {"path": "preuves.html", "canonical": "https://olcontrol.com/preuves.html",
           "counterpart": "/en/proof.html"},
    "en": {"path": "en/proof.html", "canonical": "https://olcontrol.com/en/proof.html",
           "counterpart": "/preuves.html"},
}
BASE_LIVE = "https://olcontrol.com/"

COUNTERS = ("pf-checks", "pf-verified", "pf-refused", "pf-unreachable")
COUNTER_KEYS = ("checks", "verified", "refused", "unreachable")
STATES = ("verified", "refused", "unreachable", "mismatch")


def as_int(text: str) -> int:
    """A printed counter back to its integer ('1 234' / '1,234' / '1\u202f234')."""
    digits = re.sub(r"[^0-9]", "", text or "")
    if not digits:
        raise ValueError(f"not a number: {text!r}")
    return int(digits)


def load(root: Path, page_key: str) -> tuple[str, dict]:
    page = (root / PAGES[page_key]["path"]).read_text(encoding="utf-8")
    doc = json.loads((root / RECEIPTS).read_text(encoding="utf-8"))
    return page, doc


def derived_summary(doc: dict) -> dict:
    """The counts a reader can recompute from the rows -- never trusts summary."""
    rows = doc.get("checks") or []
    out = {"checks": len(rows)}
    for state in STATES:
        out[state] = sum(1 for r in rows if (r.get("state") or "") == state)
    return out


def check_summary(page: str, doc: dict) -> list[str]:
    """Each printed counter must equal the count of rows carrying that state."""
    fails = []
    rows = doc.get("checks") or []
    if not rows:
        return ["(summary) receipts.json carries no rows: nothing to check against"]
    truth = derived_summary(doc)
    declared = doc.get("summary") or {}
    for key, value in declared.items():
        if key in truth and key != "checks" and value != truth[key]:
            fails.append(f"(summary) receipts.summary.{key}={value} but its rows say {truth[key]}")
    for aid, key in zip(COUNTERS, COUNTER_KEYS):
        m = re.search(r'<b id="%s">([^<]*)</b>' % re.escape(aid), page)
        if not m:
            fails.append(f"(summary) #{aid} is absent from the page: a reader without "
                         f"JavaScript would see no {key} figure at all")
            continue
        try:
            printed = as_int(m.group(1))
        except ValueError:
            fails.append(f"(summary) #{aid} prints {m.group(1)!r}, which is not a number")
            continue
        if printed != truth[key]:
            fails.append(f"(summary) #{aid} prints {printed} but the receipt's rows say {truth[key]}")
    return fails


def check_stamp(page: str, doc: dict) -> list[str]:
    """The survey time in the HTML must be the JSON's own generated stamp."""
    generated = str(doc.get("generated") or "")
    if not generated:
        return ["(stamp) receipts.json has no generated timestamp"]
    want = generated.replace("T", " ")[:16]
    m = re.search(r'<p class="pf-note" id="pf-stamp"[^>]*>(.*?)</p>', page, re.S)
    if not m:
        return ["(stamp) the page prints no survey stamp: staleness would be invisible"]
    printed = re.findall(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", m.group(1))
    if not printed:
        return [f"(stamp) the page's stamp carries no date/time (found {m.group(1)[:60]!r})"]
    if printed[0] != want:
        return [f"(stamp) the page says the survey was taken {printed[0]} but receipts.json "
                f"was generated {want}"]
    return []


def link_matches(target: str, wanted: str) -> bool:
    """Is `target` a link to `wanted`, allowing tracking parameters to be appended?

    Measured 2026-12-12: the checkout row is measured at
    https://buy.stripe.com/bJeeVf3QJ24Vdws4Q00Fi00?prefilled_amount=7499 and every
    page links it with &client_reference_id=prise_complete added by the checkout
    wiring. An exact-string test calls that a missing source; a substring test would
    accept any URL that merely starts the same way. So: same scheme, host and path,
    and every parameter the receipt declares present with the same value -- extra
    parameters are allowed, a changed prefilled_amount is not (that amount is money).
    """
    try:
        got, want = urlsplit(target), urlsplit(wanted)
    except ValueError:
        return False
    if (got.scheme, got.netloc, got.path) != (want.scheme, want.netloc, want.path):
        return False
    got_q = parse_qs(got.query)
    for key, values in parse_qs(want.query).items():
        if got_q.get(key) != values:
            return False
    return True


def check_sources(page: str, doc: dict) -> list[str]:
    """Every measured source is linked on the page, and every card is a measured row."""
    fails = []
    text = htmlmod.unescape(page)
    links = re.findall(r'href="([^"]+)"', text)
    rows = doc.get("checks") or []
    for row in rows:
        url = str(row.get("url") or "")
        if not url:
            fails.append(f"(sources) receipts row {row.get('id')!r} carries no url")
        elif not any(link_matches(l, url) for l in links):
            fails.append(f"(sources) {row.get('id')!r} is measured but not linked on the page: {url}")
    cards = text.count('<article class="pf-card">')
    if cards != len(rows):
        fails.append(f"(sources) the page prints {cards} cards for {len(rows)} measured sources")
    return fails


def lang_blocks(page: str) -> list[str]:
    return re.findall(r'<div class="lang"[^>]*>.*?</div>', page, re.S)


def check_switcher(page: str, page_key: str) -> list[str]:
    """The FR/EN switch must reach the counterpart page, never a third page."""
    fails = []
    blocks = lang_blocks(page)
    if not blocks:
        return ["(switcher) the page carries no language switch"]
    counterpart = PAGES[page_key]["counterpart"]
    other = "fr" if page_key == "en" else "en"
    for block in blocks:
        m = re.search(r'<a href="([^"]+)"[^>]*hreflang="%s"' % other, block)
        if not m:
            fails.append(f"(switcher) a language block offers no {other} link: {block[:90]}")
            continue
        href = m.group(1)
        if href != counterpart:
            fails.append(f"(switcher) the {other} switch points at {href}, not {counterpart} "
                         f"(a visitor asking for {other} lands on a different page)")
    for block in blocks:
        if "status.html" in block:
            fails.append(f"(switcher) a language block still routes through status.html: {block[:90]}")
    return fails


def check_hreflang(pages: dict[str, str]) -> list[str]:
    """Each proof page must be the other's declared alternate and its own canonical."""
    fails = []
    seen = {}
    for key, page in pages.items():
        canon = re.search(r'<link rel="canonical" href="([^"]+)"', page)
        alts = dict(re.findall(r'<link rel="alternate" hreflang="(fr-CA|en-CA|x-default)" href="([^"]+)"', page))
        if not canon:
            fails.append(f"(hreflang) {PAGES[key]['path']} declares no canonical")
            continue
        if canon.group(1) != PAGES[key]["canonical"]:
            fails.append(f"(hreflang) {PAGES[key]['path']} canonically names {canon.group(1)}")
        other = "en" if key == "fr" else "fr"
        want = PAGES[other]["canonical"]
        got = alts.get("en-CA" if other == "en" else "fr-CA")
        if got != want:
            fails.append(f"(hreflang) {PAGES[key]['path']} declares {other}={got}, expected {want}")
        seen[key] = canon.group(1)
    if len(seen) == 2 and seen["fr"] == seen["en"]:
        fails.append("(hreflang) both pages claim the same canonical: they are not a pair")
    return fails


def check_pair(root: Path) -> tuple[list[str], dict[str, str]]:
    fails: list[str] = []
    pages: dict[str, str] = {}
    for key in PAGES:
        page, doc = load(root, key)
        pages[key] = page
        fails += check_summary(page, doc)
        fails += check_stamp(page, doc)
        fails += check_sources(page, doc)
        fails += check_switcher(page, key)
    fails += check_hreflang(pages)
    return fails, pages


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={
        "user-agent": "OL-proof-gate/1.0 (+https://olcontrol.com; contact support@olcontrol.com)",
        "cache-control": "no-cache"})
    with urllib.request.urlopen(req, timeout=30) as r:
        if r.status != 200:
            raise RuntimeError(f"{url} answered {r.status}")
        return r.read().decode("utf-8", "replace")


def live_copy() -> Path:
    """Download the live pair into a temp root so the same checks run on live bytes."""
    tmp = Path(tempfile.mkdtemp(prefix="proof-live-"))
    (tmp / "en").mkdir()
    (tmp / RECEIPTS).write_text(fetch(BASE_LIVE + RECEIPTS), encoding="utf-8")
    for key in PAGES:
        (tmp / PAGES[key]["path"]).write_text(fetch(BASE_LIVE + PAGES[key]["path"]), encoding="utf-8")
    return tmp


def selftest() -> int:
    """Prove each refusal on a mutated copy; the clean copy must pass first."""
    root = SITE
    fails, _ = check_pair(root)
    if fails:
        print("SELFTEST cannot run: the committed pair already fails")
        for f in fails:
            print("  ", f)
        return 1
    print("selftest positive control: the committed pair passes")

    cases = [
        ("summary", "a printed counter raised by one",
         lambda t: re.sub(r'(<b id="pf-verified">)([^<]+)(</b>)',
                          lambda m: m.group(1) + str(as_int(m.group(2)) + 1) + m.group(3), t, count=1)),
        ("stamp", "the page's survey time moved by a year",
         lambda t: re.sub(r"(\d{4})-\d{2}-\d{2} \d{2}:\d{2}", "2020-01-01 00:00", t, count=1)),
        ("sources", "one measured source's card removed",
         lambda t: re.sub(r'<article class="pf-card">.*?</article>', "", t, count=1, flags=re.S)),
        ("switcher", "the FR/EN switch sent back to status.html",
         lambda t: re.sub(r'(<a href=")[^"]+("[^>]*hreflang="(?:fr|en)")', r"\1/status.html\2", t, count=1)),
    ]
    bad = 0
    for name, description, mutate in cases:
        tmp = Path(tempfile.mkdtemp(prefix="proof-selftest-"))
        (tmp / "en").mkdir()
        for f in [RECEIPTS] + [p["path"] for p in PAGES.values()]:
            shutil.copy(root / f, tmp / f)
        for key in PAGES:
            target = tmp / PAGES[key]["path"]
            text = target.read_text(encoding="utf-8")
            mut = mutate(text)
            if mut == text:
                print(f"  SELFTEST FAILED: mutation for {name} changed nothing ({description})")
                bad += 1
            target.write_text(mut, encoding="utf-8")
        fails, _ = check_pair(tmp)
        hit = [f for f in fails if f.startswith(f"({name})")]
        if hit:
            print(f"  refused {name}: {description}\n      -> {hit[0]}")
        else:
            print(f"  SELFTEST FAILED: {name} mutation was accepted ({description}); "
                  f"fails seen: {fails}")
            bad += 1
        shutil.rmtree(tmp, ignore_errors=True)
    # and a clean copy of the same tree must still pass, proving the refusals are
    # caused by the mutation and not by running the checks in a temp directory
    tmp = Path(tempfile.mkdtemp(prefix="proof-selftest-clean-"))
    (tmp / "en").mkdir()
    for f in [RECEIPTS] + [p["path"] for p in PAGES.values()]:
        shutil.copy(root / f, tmp / f)
    fails, _ = check_pair(tmp)
    if fails:
        print(f"  SELFTEST FAILED: the unmutated copy fails: {fails}")
        bad += 1
    else:
        print("  clean copy of the same tree passes: the refusals are caused by the mutation")
    shutil.rmtree(tmp, ignore_errors=True)
    print("selftest:", "OK" if not bad else f"{bad} FAILED")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="check the bytes olcontrol.com serves")
    ap.add_argument("--selftest", action="store_true", help="prove each refusal on a mutated copy")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    root = SITE
    label = "committed"
    if args.live:
        try:
            root = live_copy()
        except Exception as exc:                      # a gate that cannot run is a failure
            print(f"proof-page-gate: cannot read the live pair: {exc}")
            return 1
        label = "live"
    try:
        fails, _ = check_pair(root)
    finally:
        if args.live and root.exists():
            shutil.rmtree(root, ignore_errors=True)

    for f in fails:
        print("FAIL", f)
    doc_states = {}
    print(f"proof-page-gate ({label}): {len(fails)} failing check(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
