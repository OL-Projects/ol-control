#!/usr/bin/env python3
"""A page's social type must be the type its own structured data claims (site-0417).

Measured 2026-12-14 on the tree at 177989d: 73 served pages each declared an
`og:type` and NOTHING compared it with that page's schema.org type.  Two
defects were sitting in the head the whole time:

  * 36 pages (the 28 /services/ + /en/services/ sub-pages, both /guides/
    indexes, both /start.html pages) declared `og:type=article` while their
    JSON-LD graph carried no Article node at all — WebPage, CollectionPage or
    Service.  The 28 service pages inherited the hard-coded `article` line in
    `scripts/a11-build-division-pages.py`'s HEAD template; the two guides
    indexes inherited the same constant from `tools/build-guides.py`'s
    `render()`.  A service page announced as an article is a wrong claim to
    every unfurler that reads Open Graph.
  * The 16 real Article pages (3 guides x2, 3 FR specimens, 7 EN specimens)
    declared `og:type=article` and published none of the article:* properties
    the Open Graph article type is documented with — `article:published_time`,
    `article:modified_time`, `article:section` — although the same three facts
    already sit in each page's own Article JSON-LD.  One fact, printed twice
    and checked to agree, is the same rule as site-0234 (@id entity) and
    site-0434 (jsonld link gate): a per-page presence check never sees the
    contradiction between two representations of the same claim.

Rules (a page is judged on its own bytes; `--live` judges the served bytes):
  OT001 og:type missing, empty, or declared more than once
  OT002 og:type is neither `article` nor `website`
  OT003 the page has an Article node; og:type must be `article`
  OT004 the page has no Article node; og:type must be `website`
  OT005 article:published_time missing or duplicated
  OT006 article:published_time != Article.datePublished
  OT007 article:modified_time missing or duplicated
  OT008 article:modified_time != Article.dateModified
  OT009 article:section missing or != Article.articleSection
  OT010 an Article node without datePublished/dateModified cannot be checked
  OT011 a non-article page carries stale article:* metadata

Usage:
  python3 tools/og-type-gate.py              # check the working tree
  python3 tools/og-type-gate.py --fix        # derive og:type + article:* from JSON-LD
  python3 tools/og-type-gate.py --live       # judge the served bytes of every sitemap URL
  python3 tools/og-type-gate.py --selftest   # fixtures, must-pass and must-refuse
"""
from __future__ import annotations

import html
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
HOST = "https://olcontrol.com"

META_RE = re.compile(r'<meta\s+(?:property|name)="([^"]+)"\s+content="([^"]*)"', re.I)
OGTYPE_RE = re.compile(r'^(\s*<meta\s+property="og:type"\s+content=")([^"]*)(".*)$')
ARTMETA_LINE_RE = re.compile(
    r'^\s*<meta\s+property="article:[a-z_]+"\s+content="[^"]*"\s*>\s*$', re.I)
LDJSON_RE = re.compile(
    r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S)
ALLOWED_TYPES = {"article", "website"}
ARTICLE_META_KEYS = ("article:published_time", "article:modified_time", "article:section")


# ------------------------------------------------------------------ parsing
def parse_metas(text: str) -> dict[str, list[str]]:
    got: dict[str, list[str]] = {}
    for k, v in META_RE.findall(text):
        got.setdefault(k.lower(), []).append(html.unescape(v.strip()))
    return got


def article_node(text: str) -> dict | None:
    """The page's Article node from any JSON-LD block, or None.  Raises on bad JSON."""
    for blob in LDJSON_RE.findall(text):
        try:
            doc = json.loads(blob)
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"invalid JSON-LD block: {e}")
        nodes = doc.get("@graph", [doc]) if isinstance(doc, dict) else doc
        if not isinstance(nodes, list):
            nodes = [nodes]
        for n in nodes:
            if not isinstance(n, dict):
                continue
            t = n.get("@type")
            if t == "Article" or (isinstance(t, list) and "Article" in t):
                return n
    return None


def expected_type(art: dict | None) -> str:
    return "article" if art else "website"


# -------------------------------------------------------------------- check
def check_text(text: str) -> list[tuple[str, str]]:
    bad: list[tuple[str, str]] = []

    def f(code: str, msg: str) -> None:
        bad.append((code, msg))

    try:
        art = article_node(text)
    except ValueError as e:
        f("OT012", str(e))
        return bad
    got = parse_metas(text)

    og = got.get("og:type", [])
    if not og:
        f("OT001", "og:type missing")
    elif len(og) > 1:
        f("OT001", f"og:type declared {len(og)} times: {og}")
    elif og[0] not in ALLOWED_TYPES:
        f("OT002", f"og:type {og[0]!r} is neither article nor website")

    want = expected_type(art)
    if og and len(og) == 1 and og[0] in ALLOWED_TYPES and og[0] != want:
        if art:
            f("OT003", f"Article node present but og:type is {og[0]!r} (must be 'article')")
        else:
            f("OT004", f"no Article node in JSON-LD but og:type is {og[0]!r} (must be 'website')")

    if art is not None:
        pub, mod, sec = (art.get("datePublished"), art.get("dateModified"),
                         art.get("articleSection"))
        if not pub or not mod:
            f("OT010", f"Article node lacks datePublished/dateModified "
                       f"(pub={pub!r}, mod={mod!r})")
        else:
            pvals = got.get("article:published_time", [])
            if not pvals:
                f("OT005", "article:published_time missing")
            elif len(pvals) > 1:
                f("OT005", f"article:published_time declared {len(pvals)} times")
            elif pvals[0] != pub:
                f("OT006", f"article:published_time {pvals[0]!r} != datePublished {pub!r}")
            mvals = got.get("article:modified_time", [])
            if not mvals:
                f("OT007", "article:modified_time missing")
            elif len(mvals) > 1:
                f("OT007", f"article:modified_time declared {len(mvals)} times")
            elif mvals[0] != mod:
                f("OT008", f"article:modified_time {mvals[0]!r} != dateModified {mod!r}")
        if sec:
            svals = got.get("article:section", [])
            if not svals:
                f("OT009", "article:section missing")
            elif len(svals) > 1:
                f("OT009", f"article:section declared {len(svals)} times")
            elif svals[0] != str(sec):
                f("OT009", f"article:section {svals[0]!r} != articleSection {sec!r}")
    else:
        stale = [k for k in ARTICLE_META_KEYS if k in got]
        if stale:
            f("OT011", f"non-article page carries {', '.join(stale)}")
    return bad


# ---------------------------------------------------------------------- fix
def _esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def fix_text(text: str) -> str:
    """Derive og:type and the article:* metas from the page's own JSON-LD. Idempotent."""
    art = article_node(text)
    want = expected_type(art)
    lines = text.split("\n")
    out: list[str] = []
    seen_type = False
    for ln in lines:
        m = OGTYPE_RE.match(ln)
        if m:
            if seen_type:
                continue  # drop duplicate og:type declarations
            seen_type = True
            out.append(m.group(1) + want + m.group(3))
            continue
        if ARTMETA_LINE_RE.match(ln):
            continue  # every article:* meta is re-derived below
        out.append(ln)
    if not seen_type:
        ins = f'<meta property="og:type" content="{want}">'
        for i, ln in enumerate(out):
            if '<link rel="canonical"' in ln:
                out.insert(i + 1, ins)
                break
        else:
            raise SystemExit("cannot place og:type: no <link rel=canonical> to anchor on")

    if art is None:
        return "\n".join(out)

    pub, mod, sec = art.get("datePublished"), art.get("dateModified"), art.get("articleSection")
    if not pub or not mod:
        raise SystemExit("Article node lacks datePublished/dateModified — stamp it first")
    metas = [
        f'<meta property="article:published_time" content="{_esc(pub)}">',
        f'<meta property="article:modified_time" content="{_esc(mod)}">',
    ]
    if sec:
        metas.append(f'<meta property="article:section" content="{_esc(sec)}">')
    # Anchor: after the twitter:image line (end of the social block), else
    # twitter:card, else og:locale:alternate, else og:type.
    anchors = ('name="twitter:image"', 'name="twitter:card"',
               'property="og:locale:alternate"', 'property="og:type"')
    for a in anchors:
        for i, ln in enumerate(out):
            if a in ln:
                out = out[:i + 1] + metas + out[i + 1:]
                break
        else:
            continue
        break
    else:
        raise SystemExit("cannot place article:* metas: no social meta to anchor on")
    return "\n".join(out)


# ------------------------------------------------------------------ selftest
def _fixture(ogtype, metas=(), nodes=()):
    # Canonical order the fix writes: og block, twitter block, then article:* metas.
    head = []
    if ogtype is not None:
        head.append(f'<meta property="og:type" content="{ogtype}">')
    head.append('<meta name="twitter:card" content="summary_large_image">')
    head.append('<meta name="twitter:image" content="https://olcontrol.com/og.png">')
    for k, v in metas:
        head.append(f'<meta property="article:{k}" content="{v}">')
    ld = json.dumps({"@context": "https://schema.org", "@graph": list(nodes)})
    return ('<!doctype html><html><head><link rel="canonical" href="https://olcontrol.com/x">\n'
            + "\n".join(head) + f'\n<script type="application/ld+json">{ld}</script>\n'
            + '</head><body></body></html>')


ARTICLE_NODE = {"@type": "Article", "datePublished": "2026-12-10",
                "dateModified": "2026-12-14", "articleSection": "Données de prix"}
WEBPAGE_NODE = {"@type": "WebPage"}
GOOD_METAS = (("published_time", "2026-12-10"), ("modified_time", "2026-12-14"),
              ("section", "Données de prix"))


def selftest() -> int:
    cases = []

    def case(name, text, want_codes):
        cases.append((name, text, want_codes))

    good_art = _fixture("article", GOOD_METAS, [WEBPAGE_NODE, ARTICLE_NODE])
    good_web = _fixture("website", (), [WEBPAGE_NODE])
    case("healthy article passes", good_art, [])
    case("healthy website passes", good_web, [])
    case("website page typed article -> OT004",
         _fixture("article", (), [WEBPAGE_NODE]), ["OT004"])
    case("article page typed website -> OT003",
         _fixture("website", GOOD_METAS, [WEBPAGE_NODE, ARTICLE_NODE]), ["OT003"])
    case("article page with no article:* metas -> OT005/OT007/OT009",
         _fixture("article", (), [WEBPAGE_NODE, ARTICLE_NODE]), ["OT005", "OT007", "OT009"])
    case("modified_time disagrees -> OT008",
         _fixture("article", (("published_time", "2026-12-10"),
                              ("modified_time", "2026-12-01"),
                              ("section", "Données de prix")),
                  [ARTICLE_NODE]), ["OT008"])
    case("published_time disagrees -> OT006",
         _fixture("article", (("published_time", "2026-01-01"),
                              ("modified_time", "2026-12-14"),
                              ("section", "Données de prix")),
                  [ARTICLE_NODE]), ["OT006"])
    case("section disagrees -> OT009",
         _fixture("article", (("published_time", "2026-12-10"),
                              ("modified_time", "2026-12-14"),
                              ("section", "Guides")),
                  [ARTICLE_NODE]), ["OT009"])
    case("duplicate published_time -> OT005",
         _fixture("article", GOOD_METAS + (("published_time", "2026-12-10"),),
                  [ARTICLE_NODE]), ["OT005"])
    case("stale article:* on a website page -> OT011",
         _fixture("website", (("published_time", "2026-12-10"),), [WEBPAGE_NODE]), ["OT011"])
    case("Article node without dates -> OT010",
         _fixture("article", (), [{"@type": "Article"}]), ["OT010"])
    case("og:type missing -> OT001", _fixture(None, (), [WEBPAGE_NODE]), ["OT001"])
    case("og:type outside the vocabulary -> OT002",
         _fixture("profile", (), [WEBPAGE_NODE]), ["OT002"])
    case("duplicate og:type -> OT001",
         _fixture("website", (), [WEBPAGE_NODE]).replace(
             '<meta property="og:type" content="website">',
             '<meta property="og:type" content="website">\n'
             '<meta property="og:type" content="website">'), ["OT001"])

    passed = failed = 0
    for name, text, want_codes in cases:
        got = [c for c, _ in check_text(text)]
        ok = sorted(got) == sorted(want_codes)
        if ok:
            passed += 1
        else:
            failed += 1
            print(f"FAIL {name}: got {got}, want {want_codes}")
            for c, d in check_text(text):
                print(f"      {c} {d}")

    # fix must repair every mutation above, and be idempotent.
    fix_pages = {
        "website typed article": _fixture("article", (), [WEBPAGE_NODE]),
        "article with no metas": _fixture("article", (), [WEBPAGE_NODE, ARTICLE_NODE]),
        "article with stale metas": _fixture(
            "website", (("published_time", "2020-01-01"), ("modified_time", "2020-01-01")),
            [WEBPAGE_NODE, ARTICLE_NODE]),
        "website with stale metas": _fixture("website", (("section", "x"),), [WEBPAGE_NODE]),
    }
    for name, text in fix_pages.items():
        once = fix_text(text)
        twice = fix_text(once)
        rem = check_text(once)
        if rem or once != twice:
            failed += 1
            print(f"FAIL fix [{name}]: remaining={rem} idempotent={once == twice}")
        else:
            passed += 1
    for name, text in (("healthy article untouched", good_art), ("healthy website untouched", good_web)):
        if fix_text(text) != text:
            failed += 1
            print(f"FAIL fix [{name}]: healthy page was modified")
        else:
            passed += 1
    print(f"selftest: {passed} passed, {failed} failed")
    return 1 if failed else 0


# -------------------------------------------------------------------- drives
def served_pages() -> list[str]:
    return sorted(str(p.relative_to(SITE)) for p in SITE.rglob("*.html")
                  if not any(part in {".git", ".github"} for part in p.parts))


def cmd_check() -> int:
    pages = served_pages()
    failing = 0
    total = 0
    for rel in pages:
        text = (SITE / rel).read_text(encoding="utf-8")
        bad = check_text(text)
        if bad:
            failing += 1
            for code, detail in bad:
                total += 1
                print(f"  {code} {rel}: {detail}")
    print(f"pages={len(pages)} failing_pages={failing} failures={total} "
          f"exit={1 if failing else 0}")
    return 1 if failing else 0


def cmd_fix() -> int:
    pages = served_pages()
    fixed = 0
    for rel in pages:
        p = SITE / rel
        text = p.read_text(encoding="utf-8")
        try:
            new = fix_text(text)
        except (ValueError, SystemExit) as e:
            print(f"  SKIP {rel}: {e}")
            continue
        if new != text:
            p.write_text(new, encoding="utf-8")
            fixed += 1
            print(f"  fixed {rel}")
    print(f"fixed={fixed}/{len(pages)}")
    return 0


def cmd_live() -> int:
    sm = (SITE / "sitemap.xml").read_text(encoding="utf-8")
    urls = re.findall(r"<loc>([^<]+)</loc>", sm)

    def one(u: str):
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "OL-og-type-gate/1"})
            with urllib.request.urlopen(req, timeout=25) as r:
                body = r.read().decode("utf-8", "replace")
                status = r.status
        except Exception as e:  # noqa: BLE001
            return u, None, [("HTTP", f"{type(e).__name__}: {e}")]
        return u, status, check_text(body)

    rows = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for u, status, bad in ex.map(one, urls):
            rows.append((u, status, bad))
    failing = sum(1 for _, _, bad in rows if bad)
    for u, status, bad in rows:
        if bad:
            for code, detail in bad:
                print(f"  {code} {u} [{status}]: {detail}")
    print(f"live urls={len(urls)} failing_urls={failing} exit={1 if failing else 0}")
    return 1 if failing else 0


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return selftest()
    if "--fix" in argv:
        return cmd_fix()
    if "--live" in argv:
        return cmd_live()
    return cmd_check()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
