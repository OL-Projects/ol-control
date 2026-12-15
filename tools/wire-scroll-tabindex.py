#!/usr/bin/env python3
"""Every horizontally scrollable box must be reachable by keyboard (WCAG 2.1.1).

Measured 2026-12-15 (site-0432): axe-core over the 62 sitemap URLs the deploy
gate had never audited found `scrollable-region-focusable` on 28 routes at the
390 px viewport -- every `<div class="lg-scroll">` table wrapper, the two
`<div class="scroll">` tables on the diptera specimen, and the three `<pre>`
command blocks on /preuves.html and /en/proof.html. At 1440 px only the long
`<pre>` overflowed; at 390 px the tables do too. A scroll container with no
focusable content cannot be scrolled by a keyboard user: the text past the
first column is unreachable without a mouse.

Fix: `tabindex="0"` on the scroll container itself. That puts it in the tab
order (the site's global `:focus-visible` ring makes the focus visible), and
the arrow keys scroll the region. The attribute is on the wrapper that owns
`overflow-x:auto` -- a class on the element that cannot scroll is not a scroll
box (site-0270).

The generator strings in the repo are the source of these wrappers; this tool
is idempotent so it can run at deploy, and `--check` makes a regenerated page
that lost the attribute a failing deploy instead of a quiet regression.

  python3 tools/wire-scroll-tabindex.py           # add tabindex="0" where missing
  python3 tools/wire-scroll-tabindex.py --check   # exit 1 if any page would change
  python3 tools/wire-scroll-tabindex.py --selftest
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent

# The elements that own overflow-x:auto on this surface:
#   .lg-scroll  (division.css:78)  -- table wrappers on guides/services/specimens
#   .scroll     (specimen-diptera inline CSS) -- table wrappers
#   <pre>       (proof pages' .pf-code pre overflow-x:auto; start/download)
SCROLL_CLASSES = ("lg-scroll", "scroll")

TAG = re.compile(r"<(div|pre)\b([^>]*)>", re.I)


def _class_tokens(attrs: str) -> list[str]:
    m = re.search(r'\bclass\s*=\s*"([^"]*)"', attrs)
    return m.group(1).split() if m else []


def _needs(el: str, attrs: str) -> bool:
    if re.search(r"\btabindex\s*=", attrs):
        return False
    if el.lower() == "pre":
        return True
    return any(t in SCROLL_CLASSES for t in _class_tokens(attrs))


def scan(text: str) -> list[tuple[int, str]]:
    """Return [(offset, tag_text)] for scroll containers missing tabindex."""
    out = []
    for m in TAG.finditer(text):
        el, attrs = m.group(1), m.group(2)
        if _needs(el, attrs):
            out.append((m.start(), m.group(0)))
    return out


def apply(text: str) -> str:
    """Insert tabindex="0" before the closing > of each missing scroll container."""
    out, last = [], 0
    for start, tag in scan(text):
        out.append(text[last:start])
        out.append(tag[:-1].rstrip() + ' tabindex="0">')
        last = start + len(tag)
    out.append(text[last:])
    return "".join(out)


def pages() -> list[Path]:
    r = subprocess.run(["git", "-C", str(SITE), "ls-files", "-z", "*.html"],
                       capture_output=True, check=True)
    return [SITE / rel for rel in r.stdout.decode().split("\0") if rel]


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    check = "--check" in sys.argv
    drift, edited = [], []
    total = 0
    for p in pages():
        text = p.read_text(encoding="utf-8", errors="replace")
        hits = scan(text)
        if not hits:
            continue
        total += len(hits)
        rel = p.relative_to(SITE).as_posix()
        drift.append((rel, len(hits)))
        if check:
            continue
        new = apply(text)
        p.write_text(new, encoding="utf-8")
        disk = p.read_text(encoding="utf-8")
        if scan(disk):
            print(f"  STILL-MISSING {rel}: read-back still reports {len(scan(disk))}")
            return 1
        if disk.count('tabindex="0"') < text.count('tabindex="0"') + len(hits):
            print(f"  READBACK {rel}: expected {len(hits)} new tabindex")
            return 1
        edited.append(rel)
    print(f"pages: {len(pages())}  containers-needing-tabindex: {total}  "
          f"{'to-fix' if check else 'fixed'}: {len(drift)}")
    for rel, n in drift:
        print(("  DRIFT  " if check else "  edited ") + f"{rel} ({n})")
    return 1 if check and drift else 0


def selftest() -> int:
    fails = 0

    def case(name: str, text: str, want: bool) -> None:
        nonlocal fails
        got = bool(scan(text))
        ok = got == want
        fails += 0 if ok else 1
        print(f"{'ok  ' if ok else 'FAIL'} {name}: needs_fix={got} want={want}")

    a = '<div class="lg-scroll"><table><tr><td>x</td></tr></table></div>'
    b = '<div class="scroll"><table></table></div>'
    c = "<pre><code>curl -s https://olcontrol.com/receipts.json</code></pre>"
    case("a .lg-scroll wrapper without tabindex needs one", a, True)
    case("a .scroll wrapper without tabindex needs one", b, True)
    case("a <pre> without tabindex needs one", c, True)
    case("after apply the wrapper is clean", apply(a), False)
    case("after apply the pre is clean", apply(c), False)
    case("apply is idempotent", apply(apply(a)), False)
    case("a wrapper that already has tabindex is left alone", '<div class="lg-scroll" tabindex="0">', False)
    case("a div that is not a scroll container is not touched", '<div class="wrap"><p>x</p></div>', False)
    case("class token must match exactly (lg-scroll-x is not lg-scroll)",
         '<div class="lg-scroll-x"><table></table></div>', False)
    # negative control: a fixed sibling page does not make this page fixed
    site_has_fix = not scan(apply(a))
    page_still_bare = bool(scan(a))
    print(f"{'ok  ' if site_has_fix and page_still_bare else 'FAIL'} negative control: "
          f"a surface-wide check ({site_has_fix}) says nothing about this page ({page_still_bare})")
    fails += 0 if (site_has_fix and page_still_bare) else 1
    print(f"selftest: 10 cases, {fails} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
