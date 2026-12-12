#!/usr/bin/env python3
"""Complete the OG block on every served page from the page's own division.

Takes what each page already says (title, description, type) and rewrites only
the fields that are missing, empty or wrong: og:site_name, og:url, og:image,
og:image:type, og:image:width/height (read from the PNG, never typed by hand),
og:image:alt, og:locale, og:locale:alternate. The card for a page comes from
tools/og-audit.py's declared map, so the two files cannot disagree.

  python3 tools/wire-og-complete.py --dry-run   # show what would change
  python3 tools/wire-og-complete.py             # write

Idempotent: a page that is already canonical is left byte-for-byte untouched.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

SITE = Path(__file__).resolve().parent.parent

# --- the single source of truth for page -> card, shared with og-audit.py ----
import importlib.util

_spec = importlib.util.spec_from_file_location("ogaudit", SITE / "tools/og-audit.py")
ogaudit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ogaudit)  # type: ignore[union-attr]

# Alt text for pages whose existing alt is a stub. Anything longer than this map
# is kept: the division pages carry hand-written alts that are better than a
# generated one, and rewriting them would be churn, not a fix.
ALTS = {
    "guides/index.html":
        "OL — Guides : mesurer dans l'unité d'achat, estimer en cinq lignes, lire une médiane.",
    "en/guides/index.html":
        "OL — Guides: measure in the buying unit, estimate in five lines, read a median.",
}

FIELD = re.compile(r'^<meta\s+(?:property|name)="(og:[a-z:_]+|twitter:[a-z:_]+)"\s+content="([^"]*)"\s*>$', re.I)
ALT_LINK = re.compile(r'^<link\s+rel="alternate"\s+hreflang="x-default"[^>]*>$', re.I)
CANON = re.compile(r'^<link\s+rel="canonical"[^>]*>$', re.I)


def wanted(rel: str, text: str) -> dict[str, str]:
    got: dict[str, str] = {}
    for line in text.splitlines():
        m = FIELD.match(line.strip())
        if m:
            got.setdefault(m.group(1).lower(), m.group(2).strip())
    langs = "en" if rel.startswith("en/") else "fr"
    card = ogaudit.expected_card(rel)
    card_rel = ("assets/v2/brand/og-1200x630.png" if card == ogaudit.BRAND
                else f"assets/v2/brand/og/{card}.png")
    size = ogaudit.png_size(SITE / card_rel)
    if size is None:
        raise SystemExit(f"{rel}: card {card_rel} is missing or not a PNG — render it first")
    title = (got.get("og:title") or "").strip()
    if not title:
        raise SystemExit(f"{rel}: no og:title to anchor the block on")
    existing_alt = (got.get("og:image:alt") or "").strip()
    alt = ALTS.get(rel) or (existing_alt if len(existing_alt) >= 24 else title)
    out = {
        "og:type": got.get("og:type") or "website",
        "og:site_name": "OL",
        "og:title": title,
        "og:description": got.get("og:description") or "",
        "og:url": ogaudit.canonical_url(rel),
        "og:image": f"{ogaudit.HOST}/{card_rel}",
        "og:image:type": "image/png",
        "og:image:width": str(size[0]),
        "og:image:height": str(size[1]),
        "og:image:alt": alt,
        "og:locale": "en_CA" if langs == "en" else "fr_CA",
        "og:locale:alternate": "fr_CA" if langs == "en" else "en_CA",
        # site-0253: twitter:card already existed on every page but stood
        # outside this managed block, so a card change could leave it behind.
        # twitter:image never existed anywhere (measured 0/68) -- X falls back
        # to og:image, LinkedIn/Slack/Discord/iMessage are not guaranteed to.
        "twitter:card": got.get("twitter:card") or "summary_large_image",
        "twitter:image": f"{ogaudit.HOST}/{card_rel}",
    }
    if not out["og:description"]:
        raise SystemExit(f"{rel}: no og:description; refusing to invent one")
    return out


def rewrite(rel: str, text: str) -> tuple[str, list[str]]:
    want = wanted(rel, text)
    lines = text.splitlines()
    changed: list[str] = []
    kept: list[str] = []
    seen: set[str] = set()

    for line in lines:
        m = FIELD.match(line.strip())
        if m and (m.group(1).lower().startswith("og:") or m.group(1).lower().startswith("twitter:")):
            k = m.group(1).lower()
            seen.add(k)
            if k in want:
                if want[k] != m.group(2).strip():
                    changed.append(f"{k}: {m.group(2)!r} -> {want[k]!r}")
            else:
                changed.append(f"{k}: dropped (not part of the canonical block)")
            continue
        kept.append(line)

    for k, v in want.items():
        if k not in seen:
            changed.append(f"{k}: added {v!r}")

    # twitter:* fields use name=, not property= -- that is the convention
    # Twitter/X documents and the attribute every page already carried before
    # this tool existed; og:* fields keep property= (the Open Graph spec).
    block = "".join(
        f'<meta name="{k}" content="{v}">\n' if k.startswith("twitter:")
        else f'<meta property="{k}" content="{v}">\n'
        for k, v in want.items()
    )

    # Re-insert where the block belongs: after the x-default alternate link if
    # the page has one, else after canonical, else after description.
    anchors = [i for i, l in enumerate(kept) if ALT_LINK.match(l.strip())]
    if not anchors:
        anchors = [i for i, l in enumerate(kept) if CANON.match(l.strip())]
    if not anchors:
        anchors = [i for i, l in enumerate(kept) if 'name="description"' in l]
    if not anchors:
        raise SystemExit(f"{rel}: nowhere to anchor the og block")
    at = anchors[0] + 1
    new = kept[:at] + [block.rstrip("\n")] + kept[at:]
    out = "\n".join(new)
    if text.endswith("\n"):
        out += "\n"
    if not changed and out != text:
        changed.append("block re-ordered")
    return out, changed


def main(argv: list[str]) -> int:
    dry = "--dry-run" in argv
    pages = sorted(str(p.relative_to(SITE)) for p in SITE.rglob("*.html")
                   if not any(part in {".git", ".github"} for part in p.parts))
    touched = 0
    for rel in pages:
        p = SITE / rel
        text = p.read_text(encoding="utf-8")
        out, changed = rewrite(rel, text)
        if not changed and out == text:
            continue
        touched += 1
        print(f"{'WOULD' if dry else 'WROTE'} {rel}  ({len(changed)} field(s))")
        for c in changed[:6]:
            print(f"    {c}")
        if not dry:
            p.write_text(out, encoding="utf-8")
    print(f"{'would touch' if dry else 'touched'} {touched}/{len(pages)} pages")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
