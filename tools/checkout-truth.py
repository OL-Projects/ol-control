#!/usr/bin/env python3
"""revenue-0230 — checkout truth gate.

Hard gate over the built site tree. Its unique job (price==amount is already
owned by tools/paylink-consistency.py) is ATTRIBUTION and the BARE LINK:

  BARE_LINK      a published buy.stripe.com URL with no query string.
                 Stripe opens such a link at the customer-chosen amount, so it
                 charges an amount no page publishes.
  NO_AMOUNT      a link with no prefilled_amount.
  NO_REFERENCE   a link with no client_reference_id -> a charge that cannot be
                 attributed to a tier, a job or a customer.
  REF_AMBIGUOUS  one reference used for two different amounts.
  PRICE_MISMATCH the amount on the button's own label is not the link amount.

Usage: checkout-truth.py [site_root]   exit 0 = PASS, 1 = FAIL
"""
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else "/Users/spiro/OL-CONTROL-SITE/repo")
HREF = re.compile(r'https://buy\.stripe\.com/[A-Za-z0-9]+(?:\?[^"\'\s<>]*)?')
# French and English money, both thousands and decimal separators:
#   "74,99 $"  "1 450 $"  "1 087,50 $ CA"  "25 $"  "149 $"
MONEY = re.compile(r"(\d{1,3}(?:[\s\u00a0\u202f]\d{3})+|\d+)(?:[.,](\d{2}))?\s*\$")
SKIP = {"tools", ".git", "assets", "node_modules"}


def money(match):
    """('1 087', '50') -> 108750 cents."""
    whole = re.sub(r"[\s\u00a0\u202f]", "", match.group(1))
    cents = match.group(2) or "00"
    try:
        return int(whole) * 100 + int(cents)
    except ValueError:
        return None


def main():
    defects, checked, refs, pages = [], 0, {}, 0
    for p in sorted(ROOT.rglob("*.html")):
        if any(part in SKIP for part in p.relative_to(ROOT).parts):
            continue
        pages += 1
        body = p.read_text(encoding="utf-8", errors="replace")
        rel = str(p.relative_to(ROOT))
        for m in HREF.finditer(body):
            checked += 1
            href = html.unescape(m.group(0))
            if "?" not in href:
                defects.append(f"{rel}: BARE_LINK {href}")
                continue
            q = dict(kv.split("=", 1) for kv in href.split("?", 1)[1].split("&") if "=" in kv)
            amt, ref = q.get("prefilled_amount"), q.get("client_reference_id")
            if not amt or not amt.isdigit():
                defects.append(f"{rel}: NO_AMOUNT {href}")
                continue
            if not ref:
                defects.append(f"{rel}: NO_REFERENCE {href}")
                continue
            refs.setdefault(ref, set()).add(int(amt))
            close = body.find("</a>", m.end())
            label = body[m.end(): close] if close != -1 else ""
            found = [money(x) for x in MONEY.finditer(label)]
            found = [x for x in found if x]
            if found and int(amt) not in found:
                defects.append(f"{rel}: PRICE_MISMATCH button={found} link={amt} ref={ref}")

    for ref, amts in sorted(refs.items()):
        if len(amts) > 1:
            defects.append(f"REF_AMBIGUOUS {ref} -> {sorted(amts)}")

    out = {
        "root": str(ROOT),
        "pages_scanned": pages,
        "links_checked": checked,
        "distinct_refs": {k: sorted(v) for k, v in sorted(refs.items())},
        "defect_count": len(defects),
        "defects": defects,
        "verdict": "PASS" if not defects else "FAIL",
    }
    print(json.dumps(out, indent=1))
    return 0 if not defects else 1


if __name__ == "__main__":
    sys.exit(main())
