#!/usr/bin/env python3
"""Point each division's index page at its own OG card and complete the og: block.

Before: all 53 pages pointed og:image at one generic brand card and none carried
og:image:width / height / alt / site_name / locale, so a share of /leads/ and a
share of /services/ rendered the same image, and the alt text a screen reader or
Mastodon shows for the card was empty.

After: services, leads, data and partners (FR and EN) each carry their own
1200x630 card plus the metadata a crawler needs to render it.

  python3 tools/wire-og-cards.py          # rewrite the eight pages
  python3 tools/wire-og-cards.py --check  # exit 1 if any page is not canonical
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent

PAGES = [
    ("services/index.html", "services-fr", "fr_CA", "en_CA",
     "OL Services — Des plans. Des chiffres. Prise de quantités, estimation et audit à prix fixe, 24 à 48 h."),
    ("en/services/index.html", "services-en", "en_CA", "fr_CA",
     "OL Services — Drawings in. Numbers out. Quantity takeoffs, estimates and audits at a fixed price, 24 to 48 h."),
    ("leads/index.html", "leads-fr", "fr_CA", "en_CA",
     "OL Leads — Les projets avant qu'ils ne cherchent un estimateur. Permis de Montréal et Laval."),
    ("en/leads/index.html", "leads-en", "en_CA", "fr_CA",
     "OL Leads — The projects before they look for an estimator. Montreal and Laval permits."),
    ("data/index.html", "data-fr", "fr_CA", "en_CA",
     "OL Data — Le prix, la quantité, le lieu. La même ligne. Index des prix, quantités, fournisseurs."),
    ("en/data/index.html", "data-en", "en_CA", "fr_CA",
     "OL Data — The price, the quantity, the place. One line. Price index, quantities, suppliers."),
    ("partners/index.html", "partners-fr", "fr_CA", "en_CA",
     "OL Partenaires — Revendez la prise de quantités. Gardez la marge. 25 % sous le prix public."),
    ("en/partners/index.html", "partners-en", "en_CA", "fr_CA",
     "OL Partners — Resell quantity takeoffs. Keep the margin. 25% below public price."),
]

OG_BLOCK = re.compile(r"(?:<meta property=\"og:[^>]*>\n)+")
FIELD = re.compile(r'<meta property="og:([a-z:_]+)" content="([^"]*)"')


def block(rel: str, slug: str, locale: str, alternate: str, alt: str) -> tuple[str, dict]:
    s = (SITE / rel).read_text(encoding="utf-8")
    m = OG_BLOCK.search(s)
    if not m:
        raise SystemExit(f"{rel}: no og: block to anchor on")
    got = {("og:" + k): v for k, v in FIELD.findall(m.group(0))}
    for k in ("og:type", "og:title", "og:description", "og:url"):
        if k not in got:
            raise SystemExit(f"{rel}: existing block has no {k}")
    lines = [
        ("og:type", got["og:type"]),
        ("og:site_name", "OL"),
        ("og:title", got["og:title"]),
        ("og:description", got["og:description"]),
        ("og:url", got["og:url"]),
        ("og:image", f"https://olcontrol.com/assets/v2/brand/og/{slug}.png"),
        ("og:image:type", "image/png"),
        ("og:image:width", "1200"),
        ("og:image:height", "630"),
        ("og:image:alt", alt),
        ("og:locale", locale),
        ("og:locale:alternate", alternate),
    ]
    return m.group(0), {"text": "".join(f'<meta property="{k}" content="{v}">\n' for k, v in lines),
                        "old": got}


def main(argv: list[str]) -> int:
    check = "--check" in argv
    bad: list[str] = []
    for rel, slug, locale, alternate, alt in PAGES:
        current, want = block(rel, slug, locale, alternate, alt)
        if current == want["text"]:
            print(f"OK    {rel} -> {slug}")
            continue
        if check:
            changed = {("og:" + k): (want['old'].get("og:" + k), v)
                       for k, v in FIELD.findall(want["text"])
                       if want['old'].get("og:" + k) != v}
            print(f"FAIL  {rel}: og block is not canonical — {changed}")
            bad.append(rel)
            continue
        p = SITE / rel
        s = p.read_text(encoding="utf-8")
        p.write_text(s.replace(current, want["text"], 1), encoding="utf-8")
        print(f"WROTE {rel} -> {slug}")
    if bad:
        return 1
    print(f"{'checked' if check else 'written'} {len(PAGES)} pages")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
