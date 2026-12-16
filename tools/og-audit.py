#!/usr/bin/env python3
"""Every page must carry a complete OG block, pointing at its own division's card.

What this replaces: the per-division card was wired by hand on eight pages, and
`tools/local-browser-pass.py` only ever inspected those eight. The other 55 served
pages were never checked, so a page could ship with an empty `og:image:alt`, no
declared dimensions, or a *different division's* card and nothing would notice.

Measured 2026-12-10 before this file existed: of 63 served pages, 39 had no
`og:image:alt`, 26 had no `og:image:type`, 30 service sub-pages pointed a
share at the generic brand card while `/services/` pointed at the services card,
and `/guides/` advertised itself with the *services* card.

Rules (page path -> expected card are declared, not guessed):
  * every served HTML page needs og:type, og:site_name, og:title,
    og:description, og:url, og:image, og:image:type, og:image:width,
    og:image:height, og:image:alt, og:locale, twitter:card
  * og:url must equal the canonical URL of that file's path
  * og:image must resolve to a real PNG on disk whose pixel size equals the
    declared og:image:width x og:image:height (declared 1200x630 on a 1024x512
    file is the defect this catches)
  * og:image must be the card of the page's own division
  * og:locale must match the page language (en/ tree -> en_CA, else fr_CA)

  python3 tools/og-audit.py                 # audit the working tree
  python3 tools/og-audit.py --live          # also fetch each card URL and
                                            # compare its sha256 to the disk file
  python3 tools/og-audit.py --json out.json # machine-readable report
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
import sys
import urllib.request
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
HOST = "https://olcontrol.com"
BRAND = "og-1200x630"
REQUIRED = ["og:type", "og:site_name", "og:title", "og:description", "og:url",
            "og:image", "og:image:type", "og:image:width", "og:image:height",
            "og:image:alt", "og:locale"]

# site-0253: measured 2026-12-12 -- 0/68 pages declared twitter:image. X falls
# back to og:image when it is absent, but that fallback is an X-specific
# behaviour, not a shared standard; other unfurlers (LinkedIn, Slack, Discord,
# iMessage) read what is declared and some do not fall back at all. Every page
# already states a correct og:image, so the fix is to say the same thing twice,
# not to invent anything. twitter:image is now required and must equal og:image
# (OG011 refuses a *mismatched* twitter:image; OG013 refuses an absent one).

# path prefix -> card stem. Order matters: first match wins.
DIVISIONS = [
    ("en/services/", "services-en"),
    ("services/", "services-fr"),
    ("en/leads/", "leads-en"),
    ("leads/", "leads-fr"),
    ("en/data/", "data-en"),
    ("data/", "data-fr"),
    ("en/partners/", "partners-en"),
    ("partners/", "partners-fr"),
]

ARTICLES = {
    "en/proof.html": "proof-en",
    "preuves.html": "proof-fr",
    "en/guides/index.html": "guides-en",
    "guides/index.html": "guides-fr",
    "en/guides/takeoff.html": "guides-takeoff-en",
    "guides/prise-de-quantites.html": "guides-takeoff-fr",
    "en/guides/estimating.html": "guides-estimating-en",
    "guides/estimation.html": "guides-estimating-fr",
    "en/guides/price-data.html": "guides-price-en",
    "guides/donnees-de-prix.html": "guides-price-fr",
    # Published specimen takeoffs (revenue-0109): articles, not division pages, and
    # they carry the takeoff card their guide sibling carries. Without these two rows
    # they fall through to the brand card and every deploy is refused (OG006 x2,
    # measured 2026-12-11T02:03:42Z run 48695105505).
    "en/specimens/chambly-roof-takeoff.html": "guides-takeoff-en",
    "specimens/prise-de-quantites-chambly-toiture.html": "guides-takeoff-fr",
    # site-0177: two catalogue-measurement specimens, each with its own card
    # (tools/build-catalogue-articles.py, tools/og-cards.py spec-collisions-en /
    # spec-package-en). EN-only — no FR sibling exists, same policy as price-data.
    "en/specimens/catalogue-name-collisions.html": "spec-collisions-en",
    "en/specimens/package-length-cost.html": "spec-package-en",
    # site-0212: the EV-charger specimen on a live federal tender had no head
    # metadata at all (12 findings) and would have refused every deploy.
    "en/specimens/ev-charger-takeoff-1000273230.html": "spec-ev-charger-en",
    # site-0287: the diptera collections-room specimen (tender ESC-2627-143)
    # carried its own card at render time but was never added here, so the
    # audit's expected-card lookup would have fallen through to BRAND and
    # the page's own spec-diptera-en card would have refused the deploy.
    "en/specimens/diptera-collections-takeoff-esc-2627-143.html": "spec-diptera-en",
    # site-0446: three specimens (Chambly roof, Prince Albert washroom floor,
    # Halifax carpet) had their own card family added -- they had been on the
    # shared guides-takeoff card. The ARTICLES map must name the page's own
    # card, or og-audit falls back to guides-takeoff and refuses OG006.
    "specimens/prise-de-quantites-chambly-toiture.html": "spec-chambly-fr",
    "en/specimens/chambly-roof-takeoff.html": "spec-chambly-en",
    "specimens/prise-de-quantites-prince-albert-planchers.html": "spec-prince-albert-fr",
    "en/specimens/prince-albert-washroom-floor-takeoff.html": "spec-prince-albert-en",
    "specimens/prise-de-quantites-halifax-tapis.html": "spec-halifax-fr",
    "en/specimens/halifax-carpet-takeoff-w0100-19174579.html": "spec-halifax-en",
    # revenue-0433: Jasper Cultural Use Area specimen (5P468-26-0343/A), a tender WITH drawings.
    # site-0475: it shipped with no card entry here and fell through to the shared
    # guides-takeoff-{fr,en} card (og-audit's own fallback), so both pages
    # advertised the GUIDE rather than this tender -- same defect site-0446 fixed
    # for the three earlier specimens. Each specimen gets its own card family.
    "en/specimens/jasper-cultural-use-area-takeoff-5p468-26-0343.html": "spec-jasper-en",
    "specimens/prise-de-quantites-jasper-0433.html": "spec-jasper-fr",
    # revenue-0504: DFO Blocking Wharf Repairs 30008647 (Eastern Passage NS) specimen.
    "specimens/prise-de-quantites-eastern-passage-0504.html": "spec-eastern-passage-fr",
    "en/specimens/eastern-passage-blocking-wharf-takeoff-30008647.html": "spec-eastern-passage-en",
}


def expected_card(rel: str) -> str:
    if rel in ARTICLES:
        return ARTICLES[rel]
    for prefix, card in DIVISIONS:
        if rel.startswith(prefix):
            return card
    return BRAND


def canonical_url(rel: str) -> str:
    if rel == "index.html":
        return HOST + "/"
    if rel.endswith("/index.html"):
        return HOST + "/" + rel[: -len("index.html")]
    return HOST + "/" + rel


def png_size(path: Path):
    with path.open("rb") as fh:
        head = fh.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


META = re.compile(r'<meta\s+(?:property|name)="(og:[a-z:_]+|twitter:[a-z:_]+)"\s+content="([^"]*)"', re.I)


def parse(text: str) -> dict:
    got: dict[str, list[str]] = {}
    for k, v in META.findall(text):
        got.setdefault(k.lower(), []).append(v.strip())
    return got


def audit_page(rel: str) -> list[dict]:
    p = SITE / rel
    text = p.read_text(encoding="utf-8")
    got = parse(text)
    langs = "en" if rel.startswith("en/") else "fr"
    want_locale = "en_CA" if langs == "en" else "fr_CA"
    want_alt_locale = "fr_CA" if langs == "en" else "en_CA"
    want_card = expected_card(rel)
    want_url = canonical_url(rel)
    bad: list[dict] = []

    def f(code: str, msg: str):
        bad.append({"page": rel, "code": code, "detail": msg})

    for key in REQUIRED:
        vals = got.get(key, [])
        if not vals:
            f("OG001", f"{key} missing")
        elif not vals[0]:
            f("OG001", f"{key} empty")
        if len(vals) > 1:
            f("OG010", f"{key} declared {len(vals)} times: {vals}")

    one = {k: v[0] for k, v in got.items() if v}

    if one.get("og:url") and one["og:url"] != want_url:
        f("OG002", f"og:url {one['og:url']} != canonical {want_url}")

    img = one.get("og:image", "")
    if img:
        if not img.startswith(HOST + "/"):
            f("OG003", f"og:image not on {HOST}: {img}")
        else:
            rel_img = img[len(HOST) + 1:]
            fp = SITE / rel_img
            if not fp.is_file():
                f("OG004", f"og:image file missing on disk: {rel_img}")
            else:
                real = png_size(fp)
                if real is None:
                    f("OG004", f"og:image is not a PNG: {rel_img}")
                else:
                    w, h = one.get("og:image:width", ""), one.get("og:image:height", "")
                    # A missing dimension is OG001's finding; this code is only
                    # for a *declared* size that disagrees with the pixels.
                    if w and h and (w, h) != (str(real[0]), str(real[1])):
                        f("OG005", f"declared {w}x{h} but {rel_img} is {real[0]}x{real[1]}")
            stem = rel_img.rsplit("/", 1)[-1].removesuffix(".png")
            if stem != want_card:
                f("OG006", f"card {stem} is not this page's division card {want_card}")

    if one.get("og:locale") and one["og:locale"] != want_locale:
        f("OG007", f"og:locale {one['og:locale']} != {want_locale} for {langs}")
    alt = one.get("og:locale:alternate")
    if alt and alt != want_alt_locale:
        f("OG007", f"og:locale:alternate {alt} != {want_alt_locale}")

    if one.get("og:image:type") and one["og:image:type"] != "image/png":
        f("OG008", f"og:image:type {one['og:image:type']} != image/png")

    tw = got.get("twitter:card", [])
    if not tw:
        f("OG009", "twitter:card missing")
    elif tw[0] != "summary_large_image":
        f("OG009", f"twitter:card {tw[0]} != summary_large_image")
    twi = got.get("twitter:image", [])
    if not twi:
        f("OG013", "twitter:image missing (X falls back to og:image, but "
                    "LinkedIn/Slack/Discord/iMessage are not guaranteed to)")
    elif img and twi[0] != img:
        f("OG011", f"twitter:image {twi[0]} != og:image {img}")

    # A tag after </head> is ignored by some clients and parsed by others; either
    # way it is not metadata. Cheap, and it catches a whole class of bad edits.
    head_end = text.lower().find("</head>")
    first_og = text.lower().find("og:image")
    if head_end != -1 and first_og != -1 and first_og > head_end:
        f("OG012", "og:image is declared after </head>")
    return bad


def audit_live(cards: list[str]) -> list[dict]:
    out = []
    for rel in cards:
        url = f"{HOST}/{rel}"
        rec = {"card": rel, "url": url}
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "OL-og-audit/1"})
            with urllib.request.urlopen(req, timeout=25) as r:
                body = r.read()
                rec["status"] = r.status
                rec["content_type"] = r.headers.get("Content-Type")
            rec["bytes"] = len(body)
            rec["sha256_live"] = hashlib.sha256(body).hexdigest()
            local = SITE / rel
            rec["sha256_disk"] = hashlib.sha256(local.read_bytes()).hexdigest()
            rec["match"] = rec["sha256_live"] == rec["sha256_disk"]
            if body[:8] == b"\x89PNG\r\n\x1a\n":
                rec["dims"] = list(struct.unpack(">II", body[16:24]))
        except Exception as e:  # 404 included: that is the finding, not a crash
            rec["error"] = f"{type(e).__name__}: {e}"
            rec["match"] = False
        out.append(rec)
    return out


def main(argv: list[str]) -> int:
    live = "--live" in argv
    json_out = argv[argv.index("--json") + 1] if "--json" in argv else None

    pages = sorted(str(p.relative_to(SITE)) for p in SITE.rglob("*.html")
                   if not any(part in {".git", ".github"} for part in p.parts))
    fails: list[dict] = []
    for rel in pages:
        fails += audit_page(rel)

    cards = sorted({expected_card(p) for p in pages})
    card_files = [f"assets/v2/brand/{c}.png" if c == BRAND else f"assets/v2/brand/og/{c}.png"
                  for c in cards]
    missing_cards = [c for c in card_files if not (SITE / c).is_file()]

    live_rows = audit_live(card_files) if live else []

    report = {
        "pages": len(pages),
        "cards_expected": card_files,
        "cards_missing": missing_cards,
        "defects": fails,
        "live": live_rows,
    }
    if json_out:
        Path(json_out).write_text(json.dumps(report, indent=1, ensure_ascii=False))

    by_code: dict[str, int] = {}
    for d in fails:
        by_code[d["code"]] = by_code.get(d["code"], 0) + 1
    print(f"pages={len(pages)} cards={len(card_files)} defects={len(fails)} "
          f"by_code={json.dumps(by_code, sort_keys=True)}")
    for c in missing_cards:
        print(f"MISSING CARD {c}")
    for d in fails[:40]:
        print(f"  {d['code']} {d['page']}: {d['detail']}")
    if len(fails) > 40:
        print(f"  ... {len(fails) - 40} more")
    if live:
        ok = sum(1 for r in live_rows if r.get("match") and r.get("status") == 200)
        print(f"live cards: {ok}/{len(live_rows)} 200+sha256-match")
        for r in live_rows:
            if not (r.get("match") and r.get("status") == 200):
                print(f"  LIVE-FAIL {r['card']} {r.get('status', r.get('error'))} match={r.get('match')}")
    return 1 if (fails or missing_cards) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
