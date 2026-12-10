#!/usr/bin/env python3
"""Give the priced /services/ sub-pages a complete, honest OG card.

Measured 2026-12-10 with tools/local-browser-pass.py: six pages that sell a
product -- intel FR/EN, loi96 FR/EN, ops-audit FR/EN -- carried og:title,
og:description, og:image, og:image:width/height and nothing else. A share of
those URLs produced a preview with no locale, no alt text, no site name, and a
generic 1200x630 brand image instead of a division card, so Facebook/LinkedIn
had no language to render and a screen reader had nothing to announce.

Everything written here is either copied from the page's own title/description
or is the division card the page belongs to (assets/v2/brand/og/services-*.png,
rendered by tools/og-cards.py). Nothing is invented.

Idempotent: a second run changes no bytes.

  python3 tools/fix-subpage-og.py            # write
  python3 tools/fix-subpage-og.py --check    # exit 1 if any page would change
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
CARD = "https://olcontrol.com/assets/v2/brand/og/services-%s.png"

# path -> (lang, og:image:alt). Alt text restates the page's own claim.
PAGES = {
    "services/intel.html": ("fr", "Veille de projets — les permis déposés à Montréal et à Laval, leurs valeurs et leurs références."),
    "en/services/intel.html": ("en", "Project watch — permits filed in Montreal and Laval, their values and permit references."),
    "services/loi96-site-web.html": ("fr", "420 sites québécois mesurés : quelle version linguistique est réellement servie."),
    "en/services/loi96-website.html": ("en", "420 Quebec sites measured: which language version is actually served."),
    "services/ops-audit.html": ("fr", "Audit technique à prix fixe : un dépôt, une API ou un flux de travail, chaque constat lié à une ligne."),
    "en/services/ops-audit.html": ("en", "Fixed-price technical audit: one repo, API or workflow, each finding tied to a line."),
}

LOCALE = {"fr": ("fr_CA", "en_CA"), "en": ("en_CA", "fr_CA")}

TAG_RE = re.compile(r'<meta\s+property="([^"]+)"\s+content="([^"]*)"\s*/?>', re.I)


def existing(html: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in TAG_RE.finditer(html)}


def fix(path: Path, lang: str, alt: str, write: bool) -> list[str]:
    html = path.read_text(encoding="utf-8")
    have = existing(html)
    card = CARD % lang
    loc, alt_loc = LOCALE[lang]
    wanted = {
        "og:image": card,
        "og:image:type": "image/png",
        "og:image:alt": alt,
        "og:locale": loc,
        "og:locale:alternate": alt_loc,
        "og:site_name": "OL",
    }
    changes = [f"{k}: {have.get(k)!r} -> {v!r}" for k, v in wanted.items() if have.get(k) != v]
    if not changes or not write:
        return changes

    new = html
    # 1. replace the values of tags that exist
    for k, v in wanted.items():
        new = re.sub(r'(<meta\s+property="' + re.escape(k) + r'"\s+content=")[^"]*(")',
                     lambda m, v=v: m.group(1) + v + m.group(2), new, count=1)
    # 2. append the tags that do not exist, right before twitter:card
    missing = [k for k in wanted if k not in have]
    if missing:
        block = "\n".join(f'<meta property="{k}" content="{wanted[k]}">' for k in missing)
        m = re.search(r'<meta name="twitter:card"', new)
        if not m:
            raise SystemExit(f"{path}: no twitter:card anchor to insert before")
        new = new[: m.start()] + block + "\n" + new[m.start():]
    path.write_text(new, encoding="utf-8")

    # read-back: the bytes on disk must now carry every wanted tag
    again = existing(path.read_text(encoding="utf-8"))
    bad = [k for k, v in wanted.items() if again.get(k) != v]
    if bad:
        raise SystemExit(f"{path}: read-back lost {bad}")
    return changes


def main() -> int:
    check = "--check" in sys.argv
    touched = 0
    for rel, (lang, alt) in PAGES.items():
        p = SITE / rel
        if not p.is_file():
            print(f"  MISSING {rel}")
            return 2
        changes = fix(p, lang, alt, write=not check)
        if changes:
            touched += 1
            print(f"  {'DRIFT ' if check else 'edited'} {rel}  ({len(changes)} change(s))")
            for c in changes:
                print(f"            {c}")
        else:
            print(f"  ok     {rel}")
    print(f"\n{len(PAGES)} page(s), {touched} {'would change' if check else 'changed'}")
    return 1 if (check and touched) else 0


if __name__ == "__main__":
    raise SystemExit(main())
