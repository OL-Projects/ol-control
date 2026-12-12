#!/usr/bin/env python3
"""Every price a page PRINTS must be the price its button CHARGES.

Measured 2026-12-11 (site-0218): the three guides closed on the sentence
"First takeoff free up to 1,000 sq ft, then $74.99. Standard estimate $1,450."
and then offered two links, neither of which collected either amount — the only
path was a form. A printed price with no payable link is a conversion leak, and
a prefilled_amount that disagrees with the printed price is worse: the buyer is
charged a different number than the one he clicked.

`site-paylink-check.py` (10-minute rail) proves the pay page against LIVE Stripe.
It reads six anchors on two pages. It cannot see a guide, a service page or a
partner page, and it runs after deploy. This gate is static, covers every served
HTML file, and runs BEFORE deploy, in CI, next to proof.py --check.

Invariants
  1. every buy.stripe.com link carries prefilled_amount and client_reference_id
  2. if the anchor's own text states a price, that price == prefilled_amount
  3. one client_reference_id never carries two different amounts in the tree
  4. a page that prints a checkout price states it exactly once per anchor
     (a "Pay $74.99" button whose href says 7499), so the pair can be machine-read

Money format handled: "$74.99", "$1,450", "74,99 $", "1 450 $", "1 450,00 $".

  python3 tools/paylink-consistency.py           # scan the repo, exit 1 on defect
  python3 tools/paylink-consistency.py --selftest # fixtures + negative control
"""
from __future__ import annotations

import html as html_mod
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent

STRIPE_RE = re.compile(r'href="(https://buy\.stripe\.com/[^"]+)"', re.I)
ANCHOR_RE = re.compile(r'<a\b([^>]*)>(.*?)</a>', re.S | re.I)
MONEY_RE = re.compile(
    r'\$\s*(?P<pre>\d{1,3}(?:[,\s\u00a0]\d{3})*(?:[.,]\d{2})?)'
    r'|(?P<post>\d{1,3}(?:[,\s\u00a0]\d{3})*(?:[.,]\d{2})?)\s*\$'
)


def to_cents(text: str) -> int | None:
    """'1 450,00' / '1,450.00' / '74,99' / '1 450' -> cents. Digits only, then place the dot."""
    t = text.replace("\u00a0", " ").strip()
    t = re.sub(r"\s+", "", t)
    if not t:
        return None
    # French: comma is the decimal separator, dot is thousands
    if "," in t and "." in t:
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")
        else:
            t = t.replace(",", "")
    elif "," in t:
        head, _, tail = t.rpartition(",")
        t = head + "." + tail if len(tail) != 3 else t.replace(",", "")
    elif t.count(".") > 1:
        t = t.replace(".", "")
    try:
        return int(round(float(t) * 100))
    except ValueError:
        return None


def price_in(text: str) -> set[int]:
    out = set()
    for m in MONEY_RE.finditer(html_mod.unescape(text)):
        raw = m.group("pre") or m.group("post")
        c = to_cents(raw)
        if c and c >= 100:      # $1.00 floor: below this it is a rate, not a charge
            out.add(c)
    return out


def params(href: str) -> dict:
    q = href.split("?", 1)[1] if "?" in href else ""
    d = {}
    for part in q.split("&amp;") if "&amp;" in q else q.split("&"):
        if "=" in part:
            k, v = part.split("=", 1)
            d[k] = v
    return d


def scan(pages: dict[str, str]) -> list[str]:
    """pages: {path: html}. Returns defect strings."""
    defects: list[str] = []
    seen_amount: dict[str, set[int]] = defaultdict(set)
    n_links = n_priced = 0
    for path, body in pages.items():
        for m in ANCHOR_RE.finditer(body):
            attrs, text = m.group(1), m.group(2)
            h = STRIPE_RE.search(attrs)
            if not h:
                continue
            href = html_mod.unescape(h.group(1))
            n_links += 1
            p = params(href)
            amt = p.get("prefilled_amount")
            ref = p.get("client_reference_id")
            if not amt or not amt.isdigit():
                defects.append(f"{path}: checkout link without prefilled_amount -> {href[:80]}")
                continue
            if not ref:
                defects.append(f"{path}: checkout link without client_reference_id -> {href[:80]}")
            seen_amount[ref or "?"].add(int(amt))
            printed = price_in(text)
            if printed:
                n_priced += 1
                if len(printed) > 1:
                    defects.append(
                        f"{path}: one button states {len(printed)} different prices "
                        f"{sorted(printed)} -> {href[:60]}")
                elif printed != {int(amt)}:
                    defects.append(
                        f"{path}: button prints {sorted(printed)[0]/100:.2f} "
                        f"but charges {int(amt)/100:.2f} -> {href[:60]}")
    for ref, amounts in sorted(seen_amount.items()):
        if len(amounts) > 1:
            defects.append(
                f"(drift) client_reference_id={ref} is used with "
                f"{len(amounts)} different amounts: {sorted(amounts)}")
    print(f"checked {n_links} checkout links, {n_priced} of them printing a price, "
          f"{len(seen_amount)} references, {len(pages)} pages")
    return defects


def served() -> dict[str, str]:
    out = subprocess.run(["git", "-C", str(SITE), "ls-files", "-z", "*.html"],
                         capture_output=True, check=True).stdout.decode()
    pages = {}
    for rel in out.split("\0"):
        if rel:
            pages[rel] = (SITE / rel).read_text(encoding="utf-8", errors="replace")
    return pages


FIXTURES = [
    ("good", '<a href="https://buy.stripe.com/abc?prefilled_amount=7499&amp;client_reference_id=x">Pay $74.99</a>', 0),
    ("good_fr", '<a href="https://buy.stripe.com/abc?prefilled_amount=145000&amp;client_reference_id=y">Payer 1 450 $</a>', 0),
    ("mismatch", '<a href="https://buy.stripe.com/abc?prefilled_amount=7499&amp;client_reference_id=x">Pay $1,450</a>', 1),
    ("no_amount", '<a href="https://buy.stripe.com/abc?client_reference_id=x">Pay $74.99</a>', 1),
    ("no_ref", '<a href="https://buy.stripe.com/abc?prefilled_amount=7499">Pay $74.99</a>', 1),
    ("two_prices", '<a href="https://buy.stripe.com/abc?prefilled_amount=7499&amp;client_reference_id=x">$25 or $74.99</a>', 1),
]


def selftest() -> int:
    fails = 0
    for name, body, want in FIXTURES:
        d = scan_without_print({name: body})
        got = 1 if d else 0
        ok = got == want
        fails += 0 if ok else 1
        print(f"{'ok  ' if ok else 'FAIL'} {name}: defects={len(d)} want={want}")
        for line in d:
            print("       " + line)
    # drift across two pages: same ref, two amounts
    drift = scan_without_print({
        "a": '<a href="https://buy.stripe.com/abc?prefilled_amount=7499&amp;client_reference_id=x">Pay $74.99</a>',
        "b": '<a href="https://buy.stripe.com/abc?prefilled_amount=2500&amp;client_reference_id=x">Pay $25</a>'})
    ok = any("drift" in d for d in drift)
    print(f"{'ok  ' if ok else 'FAIL'} drift_same_ref_two_amounts: {len(drift)} defect(s)")
    fails += 0 if ok else 1
    # NEGATIVE CONTROL: the test the guides passed before this tick -- "there is a link,
    # therefore the page sells" -- accepts the mismatch fixture.
    old = lambda b: bool(re.search(r'href="https://buy\.stripe\.com/', b))
    accepted = old(FIXTURES[2][1])
    print(f"{'ok  ' if accepted else 'FAIL'} negative control: the pre-2026-12-11 test "
          f"('a stripe link exists') accepts the mismatched button = {accepted}")
    fails += 0 if accepted else 1
    print(f"selftest: {len(FIXTURES) + 2} cases, {fails} failed")
    return 1 if fails else 0


def scan_without_print(pages):
    import io, contextlib
    with contextlib.redirect_stdout(io.StringIO()):
        return scan(pages)


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    defects = scan(served())
    if defects:
        print("REFUSED: printed prices and charged prices disagree:", file=sys.stderr)
        for d in defects:
            print("  " + d, file=sys.stderr)
        return 1
    print("OK — every printed price equals the amount its link charges")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
