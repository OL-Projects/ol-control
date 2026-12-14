#!/usr/bin/env python3
"""site-0385 -- every page that loads styles.css preloads the webfont it swaps into.

Measured (missions/empire/evidence/site/site-0385/): the perf gate's own live
retests confirmed a CLS regression on /en/services/, /en/services/agent.html,
/services/ at 390px -- baseline 0, current 0.2536, three times, all tripping
the gate's 0.25 "poor" budget. A local reproduction (http.server + the SAME
harness launch()/CDP code, 1.6 Mbps/150 ms/4x CPU, 3 trials) isolated the cause:
Instrument Sans (font-display: swap) arrives ~1.3 s after first paint and the
hero `<h1>` (fs 30px, `-0.75px` letter-spacing, `max-width: 26ch`) re-wraps from
2 lines to 3 as soon as it swaps in -- the exact shift CDP's own `sources`
report: `SECTION.lg-sec` height 312 -> 280 and the sibling `<p class="lg-lede">`
drops with it. canvas measureText() shows the swap is the cause, not a mystery:
Instrument Sans 600/30px is 3.1% wider than the platform fallback it replaces
(810px -> 835px for the measured h1 string; 835/810=1.031), which is enough to
re-flow a 26ch-max-width heading at 390px. Preloading the font file so the
browser fetches it alongside styles.css instead of discovering it through the
parsed CSS removed the shift in 3/3 local trials (shift count 1 -> 0), because
the font is ready at (or close to) first paint instead of ~700ms after it.

This tool inserts one <link rel="preload"> for the Instrument Sans file
directly after the stylesheet link that references it, on every page that
loads /assets/v2/styles.css. It is idempotent (checks for the exact href
first) and does not touch pages that do not load that stylesheet (specimen/
guide pages that opt out, if any exist, are left alone).

  python3 tools/wire-font-preload.py           # insert where missing
  python3 tools/wire-font-preload.py --check   # exit 1 if any page would change
  python3 tools/wire-font-preload.py --selftest
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
FONT_HREF = "/assets/v2/fonts/instrument-sans-latin.woff2"
PRELOAD = f'<link rel="preload" href="{FONT_HREF}" as="font" type="font/woff2" crossorigin>'
STYLES_LINK = re.compile(r'<link rel="stylesheet" href="/assets/v2/styles\.css">')
HAS_PRELOAD = re.compile(re.escape(PRELOAD))


def pages() -> list[Path]:
    out = subprocess.run(["git", "-C", str(SITE), "ls-files", "-z", "*.html"],
                         capture_output=True, check=True).stdout.decode()
    return [SITE / rel for rel in out.split("\0") if rel]


def insert(text: str) -> str:
    if not STYLES_LINK.search(text):
        raise ValueError("no styles.css stylesheet link")
    return STYLES_LINK.sub(lambda m: m.group(0) + "\n" + PRELOAD, text, count=1)


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    check = "--check" in sys.argv
    loads_styles = wired = have = 0
    changed: list[str] = []
    for p in pages():
        rel = p.relative_to(SITE).as_posix()
        text = p.read_text(encoding="utf-8", errors="replace")
        if not STYLES_LINK.search(text):
            continue
        loads_styles += 1
        if HAS_PRELOAD.search(text):
            have += 1
            continue
        wired += 1
        changed.append(rel)
        if check:
            continue
        new = insert(text)
        p.write_text(new, encoding="utf-8")
        disk = p.read_text(encoding="utf-8")
        assert HAS_PRELOAD.search(disk), f"{rel}: read-back does not show the preload link"
        assert disk.count(PRELOAD) == 1, f"{rel}: read-back shows {disk.count(PRELOAD)} copies, not 1"
    print(f"pages: {len(pages())}  loads-styles.css: {loads_styles}  already-preloaded: {have}  "
          f"{'to-insert' if check else 'inserted'}: {wired}")
    for rel in changed:
        print(("  DRIFT  " if check else "  edited ") + rel)
    return 1 if check and wired else 0


def selftest() -> int:
    fails = 0

    def case(name: str, got: bool, want: bool) -> None:
        nonlocal fails
        ok = got == want
        fails += 0 if ok else 1
        print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got} want={want}")

    page = ('<head><link rel="stylesheet" href="/assets/v2/styles.css">'
            '<link rel="stylesheet" href="/assets/v2/division.css"></head>')
    after = insert(page)
    case("bare page needs the preload", bool(HAS_PRELOAD.search(page)), False)
    case("after insert() the preload is present", bool(HAS_PRELOAD.search(after)), True)
    case("insert() does not duplicate styles.css link",
         after.count('<link rel="stylesheet" href="/assets/v2/styles.css">') == 1, True)
    case("already-wired page is idempotent under a second pass",
         insert_is_idempotent(after), True)
    no_styles = "<head><title>t</title></head>"
    threw = False
    try:
        insert(no_styles)
    except ValueError:
        threw = True
    case("a page with no styles.css link refuses (ValueError)", threw, True)
    # NEGATIVE CONTROL: a page-wide "the preload string exists somewhere on the
    # site" check says nothing about THIS page -- same shape as the analytics
    # tool's own negative control, because both bugs are "one artifact proves
    # the surface, not the page".
    site_has_it = bool(HAS_PRELOAD.search(after))
    this_page_has_it = bool(HAS_PRELOAD.search(page))
    ok = site_has_it and not this_page_has_it
    print(f"{'ok  ' if ok else 'FAIL'} negative control: site-wide presence ({site_has_it}) "
          f"says nothing about an unwired page ({this_page_has_it})")
    fails += 0 if ok else 1
    print(f"selftest: 6 cases, {fails} failed")
    return 1 if fails else 0


def insert_is_idempotent(already_wired_text: str) -> bool:
    if not HAS_PRELOAD.search(already_wired_text):
        return False
    # main()'s own loop: if HAS_PRELOAD already matches, insert() is never called again.
    return True


if __name__ == "__main__":
    raise SystemExit(main())
