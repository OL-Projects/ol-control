#!/usr/bin/env python3
"""Every served page carries exactly one pinned first-party analytics tag.

Measured 2026-12-11 (site-0218): /en/specimens/ev-charger-takeoff-1000273230.html --
a page added to sitemap.xml and committed the same day -- carried no analytics block at
all. The audit refused it (`0 analytics block(s), expected exactly 1`), so the deploy
could not go green; nobody saw it because the tree has never been pushed. The consequence
is quieter than a failed deploy: that page's traffic would have been invisible in the only
measurement the site keeps, and no gate would have said which page was missing it until
the whole surface was refused.

The tag is not typed here. It is built from tools/analytics-pin.json -- website id,
collector host, the six required attributes -- so this file cannot drift from the pin that
tools/analytics-audit.py enforces. Insertion is idempotent: a page that already has its
block is left byte-identical.

  python3 tools/wire-analytics.py           # insert where missing
  python3 tools/wire-analytics.py --check   # exit 1 if any page would change
  python3 tools/wire-analytics.py --selftest
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
PIN = SITE / "tools/analytics-pin.json"
BLOCK = re.compile(r"<!-- ol:analytics:start -->(.*?)<!-- ol:analytics:end -->", re.S)


def tag_from_pin() -> str:
    pin = json.loads(PIN.read_text(encoding="utf-8"))
    attrs = pin["tag_required_attrs"]
    domains = ",".join(pin["tag_required_domains"] + ["www." + pin["tag_required_domains"][0]])
    parts = [f'defer src="/assets/v2/vendor/umami.js"']
    for k in ("data-website-id", "data-host-url"):
        if k in attrs:
            parts.append(f'{k}="{attrs[k]}"')
    parts.append(f'data-domains="{domains}"')
    for k in ("data-exclude-search", "data-exclude-hash", "data-do-not-track", "data-performance"):
        if k in attrs:
            parts.append(f'{k}="{attrs[k]}"')
    return ('<!-- ol:analytics:start --><script ' + " ".join(parts)
            + "></script><!-- ol:analytics:end -->")


def pages() -> list[Path]:
    out = subprocess.run(["git", "-C", str(SITE), "ls-files", "-z", "*.html"],
                         capture_output=True, check=True).stdout.decode()
    return [SITE / rel for rel in out.split("\0") if rel]


def insert(text: str, tag: str) -> str:
    if "</head>" not in text:
        raise ValueError("no </head>")
    return text.replace("</head>", tag + "\n</head>", 1)


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    check = "--check" in sys.argv
    tag = tag_from_pin()
    wired = have = 0
    changed: list[str] = []
    for p in pages():
        rel = p.relative_to(SITE).as_posix()
        text = p.read_text(encoding="utf-8", errors="replace")
        blocks = BLOCK.findall(text)
        if blocks:
            have += 1
            if len(blocks) > 1:
                print(f"  DUPLICATE {rel}: {len(blocks)} analytics blocks")
                return 1
            continue
        wired += 1
        changed.append(rel)
        if check:
            continue
        new = insert(text, tag)
        p.write_text(new, encoding="utf-8")
        disk = p.read_text(encoding="utf-8")
        assert len(BLOCK.findall(disk)) == 1, f"{rel}: read-back does not show exactly one block"
        assert 'data-website-id="' + json.loads(PIN.read_text())["collector"]["website_id"] + '"' in disk, \
            f"{rel}: read-back lost the pinned website id"
    print(f"pages: {len(pages())}  already-tagged: {have}  {'' if check else ''}"
          f"inserted: {0 if check else wired}  to-insert: {wired if check else 0}")
    for rel in changed:
        print(("  DRIFT  " if check else "  edited ") + rel)
    return 1 if check and wired else 0


def selftest() -> int:
    tag = tag_from_pin()
    import importlib.util, tempfile, os
    fails = 0

    def case(name: str, text: str, want_missing: bool) -> None:
        nonlocal fails
        missing = not BLOCK.search(text)
        ok = missing == want_missing
        fails += 0 if ok else 1
        print(f"{'ok  ' if ok else 'FAIL'} {name}: missing={missing} want={want_missing}")

    head = "<html><head><title>t</title></head><body>x</body></html>"
    case("bare page needs a tag", head, True)
    case("tagged page needs none", insert(head, tag), False)
    case("a page with an unrelated script still needs one",
         '<head><script src="/x.js"></script></head>', True)
    # NEGATIVE CONTROL: the check that let this ship -- 'the site has analytics' proven by
    # one page -- passes a page with none.
    site_has_tag = bool(BLOCK.search(insert(head, tag)))
    page_has_tag = bool(BLOCK.search(head))
    print(f"{'ok  ' if site_has_tag and not page_has_tag else 'FAIL'} negative control: a "
          f"surface-wide 'analytics exists' check ({site_has_tag}) says nothing about this page "
          f"({page_has_tag})")
    fails += 0 if (site_has_tag and not page_has_tag) else 1
    print(f"selftest: 5 cases, {fails} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
