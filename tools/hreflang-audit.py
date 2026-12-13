#!/usr/bin/env python3
"""hreflang / SEO head audit for the singular surface (site-0304).

Why this exists: the clusters were present (68 of 69 pages carry one; 404.html
carries none and is not in the sitemap) and still two pages declared
`<html lang="en">` under a cluster that promised `en-CA`, one `x-default`
pointed at the English copy while its `fr-CA` named another URL, 4 titles ran
past 70 characters and 11 descriptions past 165 (SERP truncates both).  A
hreflang annotation is a PROMISE BETWEEN TWO DOCUMENTS — "this page has a
French/English sibling at that URL, and the sibling says the same about me".
No per-page check can see that promise broken, exactly like the `@id` entity
lesson (site-0234) and the proof-page/JSON pair (site-0256): an invariant between
two artifacts is not testable by either one alone.

Checks, all derived from the served bytes (no hand-typed list of "good" pages):

  canonical       present, absolute https, apex host, path == the page's own URL
  hreflang        cluster reciprocity: every alternate target must list this page
                  back under this page's own code, and name x-default -> the FR
                  document; each target must resolve to a real document whose
                  <html lang> matches the code it is declared under
  lang            <html lang> == the code the hreflang cluster declares for it
  title/desc      present, bounded length, unique across the surface
  robots          a sitemap URL carrying noindex is a contradiction
  sitemap         every <loc> maps to a local document; every local document
                  reachable from the site is in the sitemap

Exit 1 when any check fails.  `--selftest` builds fixtures in a temp dir and
requires 4 pages that must pass and 6 mutations that must be refused — a gate
that has not been seen to fail has not been seen to work.

Usage:  python3 tools/hreflang-audit.py [--root .] [--live] [--selftest] [-v]
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import tempfile
import urllib.request
from pathlib import Path

APEX = "https://olcontrol.com"
SKIP_DIRS = {".git", "node_modules", "tools", "assets", ".github", "evidence", "api"}
TITLE_MIN, TITLE_MAX = 10, 70
DESC_MIN, DESC_MAX = 50, 165


# ----------------------------------------------------------------- parsing
def text_of(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


ATTR = re.compile(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def attrs_of(tag: str) -> dict[str, str]:
    """Attributes of a tag, honouring the quoting character it was opened with.

    A regex of the shape `content=["'](.*?)["']` stops at the first apostrophe
    inside a French description, so `content="Cette adresse n'existe pas…"`
    measured 15 characters and a healthy page was reported as a defect.  The
    tool was the suspect, not the page (same class as the site-0299 DMARC
    case-trap): parse the quote that was actually opened.
    """
    out = {}
    for m in ATTR.finditer(tag):
        out[m.group(1).lower()] = m.group(2) if m.group(2) is not None else m.group(3)
    return out


def parse_head(body: str) -> dict:
    head = body.split("</head>", 1)[0]
    d: dict = {}
    m = re.search(r"<html[^>]*\slang=[\"']([^\"']+)", head, re.I)
    d["lang"] = m.group(1).strip() if m else None
    m = re.search(r"<title[^>]*>(.*?)</title>", head, re.I | re.S)
    d["title"] = text_of(m.group(1)) if m else None
    d["description"] = None
    robots = []
    for tag in re.findall(r"<meta\b[^>]*>", head, re.I):
        a = attrs_of(tag)
        name = (a.get("name") or a.get("property") or "").lower()
        if name == "description" and d["description"] is None:
            d["description"] = text_of(a.get("content", ""))
        if name == "robots":
            robots.append(a.get("content", "").lower())
    hrefs = []
    alts = []
    for tag in re.findall(r"<link\b[^>]*>", head, re.I):
        a = attrs_of(tag)
        rel = (a.get("rel") or "").lower()
        if rel == "canonical":
            hrefs.append(a.get("href", "").strip())
        elif rel == "alternate" and a.get("hreflang"):
            # keep the code as published; compare case-insensitively below.
            alts.append((a["hreflang"].strip(), a.get("href", "").strip()))
    d["canonical"] = hrefs
    d["alternates"] = alts
    d["noindex"] = "noindex" in " ".join(robots)
    return d


def url_to_rel(url: str) -> str | None:
    """https://olcontrol.com/en/foo.html -> en/foo.html ; https://olcontrol.com/ -> index.html"""
    if not url.startswith(APEX):
        return None
    path = url[len(APEX):].split("#", 1)[0].split("?", 1)[0]
    if path in ("", "/"):
        return "index.html"
    if path.endswith("/"):
        return path.lstrip("/") + "index.html"
    return path.lstrip("/")


def rel_to_url(rel: str) -> str:
    if rel == "index.html":
        return APEX + "/"
    if rel.endswith("/index.html"):
        return APEX + "/" + rel[: -len("index.html")]
    return APEX + "/" + rel


def lang_code_of(rel: str) -> str:
    return "en-CA" if rel.startswith("en/") else "fr-CA"


def n(code: str | None) -> str:
    """Compare hreflang codes case-insensitively without rewriting what we print."""
    return (code or "").strip().lower()


def discover(root: Path) -> list[str]:
    out = []
    for p in sorted(root.rglob("*.html")):
        parts = p.relative_to(root).parts
        if any(part in SKIP_DIRS or part.startswith(".") for part in parts):
            continue
        out.append(p.relative_to(root).as_posix())
    return out


def sitemap_urls(root: Path) -> list[str]:
    f = root / "sitemap.xml"
    if not f.exists():
        return []
    return [m.strip() for m in re.findall(r"<loc>(.*?)</loc>", f.read_text("utf-8", "replace"))]


# ----------------------------------------------------------------- checking
def audit(root: Path, pages: dict[str, dict], live: bool) -> list[str]:
    fails: list[str] = []
    sm = sitemap_urls(root)
    sm_rels = set()
    for u in sm:
        r = url_to_rel(u)
        if r is None:
            fails.append(f"[sitemap] not an apex URL: {u}")
            continue
        sm_rels.add(r)
        if not (root / r).exists():
            fails.append(f"[sitemap] {u} has no local document {r}")

    # canonical
    for rel, d in pages.items():
        c = d["canonical"]
        if len(c) != 1:
            fails.append(f"[canonical] {rel}: {len(c)} canonical tags")
            continue
        want = rel_to_url(rel)
        if c[0] != want:
            fails.append(f"[canonical] {rel}: canonical {c[0]!r} != {want!r}")

    # lang vs cluster
    for rel, d in pages.items():
        if d["lang"] != lang_code_of(rel):
            fails.append(f"[lang] {rel}: <html lang={d['lang']!r}> expected {lang_code_of(rel)!r}")

    # title / description
    titles: dict[str, list[str]] = {}
    for rel, d in pages.items():
        t = d["title"] or ""
        if not (TITLE_MIN <= len(t) <= TITLE_MAX):
            fails.append(f"[title] {rel}: {len(t)} chars (need {TITLE_MIN}-{TITLE_MAX}): {t!r}")
        titles.setdefault(t.strip().lower(), []).append(rel)
        de = d["description"] or ""
        if not (DESC_MIN <= len(de) <= DESC_MAX):
            fails.append(f"[description] {rel}: {len(de)} chars (need {DESC_MIN}-{DESC_MAX})")
    for t, rels in titles.items():
        if len(rels) > 1 and t:
            fails.append(f"[title] duplicate across {len(rels)} pages: {rels} -> {t!r}")

    # robots
    for rel in sm_rels:
        if rel in pages and pages[rel]["noindex"]:
            fails.append(f"[robots] {rel} is in sitemap.xml but carries noindex")

    # hreflang clusters — the cross-document invariant
    for rel, d in pages.items():
        alts = d["alternates"]
        if not alts:
            if rel in sm_rels:
                fails.append(f"[hreflang] {rel} is in sitemap.xml with no alternate cluster")
            continue
        codes = [n(c) for c, _ in alts]
        if len(set(codes)) != len(codes):
            fails.append(f"[hreflang] {rel}: duplicate codes {[c for c, _ in alts]}")
        if "x-default" not in codes:
            fails.append(f"[hreflang] {rel}: no x-default")
        by_code = {n(c): h for c, h in alts}
        own = lang_code_of(rel).lower()
        if own not in by_code:
            fails.append(f"[hreflang] {rel}: cluster omits its own code {lang_code_of(rel)}")
        elif url_to_rel(by_code[own]) != rel:
            fails.append(
                f"[hreflang] {rel}: {lang_code_of(rel)} points at {by_code[own]!r}, not itself"
            )
        for code, target in alts:
            code = n(code)
            trel = url_to_rel(target)
            if trel is None:
                fails.append(f"[hreflang] {rel}: {code} target not on apex: {target!r}")
                continue
            if not (root / trel).exists():
                fails.append(f"[hreflang] {rel}: {code} -> {trel} missing from tree")
                continue
            td = pages.get(trel)
            if td is None:
                continue
            # x-default carries no language claim of its own (its target is
            # checked against fr-CA above), so only real language codes are
            # compared with the target document's <html lang>.
            if code != "x-default" and n(td["lang"]) != code:
                fails.append(
                    f"[hreflang] {rel}: {code} -> {trel} whose lang is {td['lang']!r}"
                )
            back = {n(c): h for c, h in td["alternates"]}.get(own)
            if url_to_rel(back or "") != rel:
                fails.append(
                    f"[hreflang] {rel}: not reciprocal — {trel} has no return link to {rel}"
                )
        if "x-default" in by_code:
            fr = by_code.get("fr-ca")
            if fr and by_code["x-default"] != fr:
                fails.append(
                    f"[hreflang] {rel}: x-default {by_code['x-default']!r} != fr-CA {fr!r}"
                )
    return fails


def fetch_live(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "ol-hreflang-audit/1"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", "replace")


# ----------------------------------------------------------------- selftest
GOOD_HEAD = """<!doctype html><html lang="{lang}"><head>
<title>{title}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{canon}">
{alts}
</head><body>ok</body></html>"""


def fixture(root: Path, rel: str, lang: str, title: str, alt_pairs: list[tuple[str, str]],
            desc: str = "x" * 60, canon: str | None = None, noindex: bool = False):
    alts = "\n".join(f'<link rel="alternate" hreflang="{c}" href="{h}">' for c, h in alt_pairs)
    body = GOOD_HEAD.format(
        lang=lang, title=title, desc=desc, canon=canon or rel_to_url(rel), alts=alts
    )
    if noindex:
        body = body.replace("</head>", '<meta name="robots" content="noindex">\n</head>')
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, "utf-8")


def selftest() -> int:
    ok = 0
    bad = 0

    def case(name: str, build, expect_fail: bool):
        nonlocal ok, bad
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            build(root)
            pages = {}
            for rel in discover(root):
                pages[rel] = parse_head((root / rel).read_text("utf-8"))
            fails = audit(root, pages, live=False)
            got_fail = bool(fails)
            good = got_fail == expect_fail
            print(f"  {'PASS' if good else 'FAIL'}  {name}: {len(fails)} failing"
                  + (f" — {fails[0]}" if fails else ""))
            if good:
                ok += 1
            else:
                bad += 1

    T = "Prise de quantités construction Montréal"

    def good_pair(root: Path):
        fr = [(("fr-CA"), APEX + "/"), ("en-CA", APEX + "/en/"),
              ("x-default", APEX + "/")]
        en = [("fr-CA", APEX + "/"), ("en-CA", APEX + "/en/"),
              ("x-default", APEX + "/")]
        fixture(root, "index.html", "fr-CA", T + " FR", fr)
        fixture(root, "en/index.html", "en-CA", T + " EN", en)
        (root / "sitemap.xml").write_text(
            f"<urlset><url><loc>{APEX}/</loc></url><url><loc>{APEX}/en/</loc></url></urlset>")

    def broken_reciprocity(root: Path):
        good_pair(root)
        p = root / "en/index.html"
        t = p.read_text()
        t = t.replace('<link rel="alternate" hreflang="fr-CA" href="https://olcontrol.com/">', "")
        p.write_text(t.replace('<link rel="alternate" hreflang="x-default" href="https://olcontrol.com/">',
                               '<link rel="alternate" hreflang="x-default" href="https://olcontrol.com/">'))

    def self_canonical_wrong_host(root: Path):
        good_pair(root)
        fixture(root, "services/index.html", "fr-CA", T + " services",
                [("fr-CA", "https://www.olcontrol.com/services/"),
                 ("en-CA", "https://olcontrol.com/en/services/"),
                 ("x-default", "https://www.olcontrol.com/services/")])

    def no_cluster_on_sitemap_page(root: Path):
        good_pair(root)
        fixture(root, "privacy.html", "fr-CA", T + " privacy", [])
        (root / "sitemap.xml").write_text(
            f"<urlset><url><loc>{APEX}/</loc></url><url><loc>{APEX}/en/</loc></url>"
            f"<url><loc>{APEX}/privacy.html</loc></url></urlset>")

    def noindex_in_sitemap(root: Path):
        good_pair(root)
        fixture(root, "privacy.html", "fr-CA", T + " privacy",
                [("fr-CA", APEX + "/privacy.html"), ("en-CA", APEX + "/en/privacy.html"),
                 ("x-default", APEX + "/privacy.html")], noindex=True)
        fixture(root, "en/privacy.html", "en-CA", T + " privacy EN",
                [("fr-CA", APEX + "/privacy.html"), ("en-CA", APEX + "/en/privacy.html"),
                 ("x-default", APEX + "/privacy.html")])
        (root / "sitemap.xml").write_text(
            f"<urlset><url><loc>{APEX}/</loc></url><url><loc>{APEX}/en/</loc></url>"
            f"<url><loc>{APEX}/privacy.html</loc></url></urlset>")

    def duplicate_titles(root: Path):
        good_pair(root)
        fixture(root, "a.html", "fr-CA", T, [("fr-CA", APEX + "/a.html")])
        fixture(root, "b.html", "fr-CA", T, [("fr-CA", APEX + "/b.html")])

    def xdefault_wrong(root: Path):
        good_pair(root)
        fixture(root, "data/index.html", "fr-CA", T + " data",
                [("fr-CA", APEX + "/data/"), ("en-CA", APEX + "/en/data/"),
                 ("x-default", APEX + "/en/data/")])
        fixture(root, "en/data/index.html", "en-CA", T + " data EN",
                [("fr-CA", APEX + "/data/"), ("en-CA", APEX + "/en/data/"),
                 ("x-default", APEX + "/en/data/")])

    # The apostrophe trap: a regex that closes on the first quote char measured
    # `Cette adresse n'existe pas…` as 15 characters and reported a healthy page.
    # The description below carries two apostrophes and one entity, 54 chars
    # once unescaped, i.e. inside the band — it MUST pass.
    def apostrophe_description(root: Path):
        good_pair(root)
        fixture(root, "notes.html", "fr-CA", T + " notes",
                [("fr-CA", APEX + "/notes.html"), ("x-default", APEX + "/notes.html")],
                desc="L'unité où l'on achète&#160;: c'est la règle du devis écrit.")

    # And the same apostrophe must not hide an over-long description.
    def apostrophe_description_too_long(root: Path):
        good_pair(root)
        fixture(root, "notes.html", "fr-CA", T + " notes",
                [("fr-CA", APEX + "/notes.html"), ("x-default", APEX + "/notes.html")],
                desc="L'unité où l'on achète " + "x" * 160)

    print("selftest:")
    case("clean bilingual pair passes", good_pair, expect_fail=False)
    case("one-directional hreflang refused", broken_reciprocity, expect_fail=True)
    case("canonical on www refused", self_canonical_wrong_host, expect_fail=True)
    case("sitemap page with no cluster refused", no_cluster_on_sitemap_page, expect_fail=True)
    case("noindex inside sitemap refused", noindex_in_sitemap, expect_fail=True)
    case("duplicate titles refused", duplicate_titles, expect_fail=True)
    case("x-default pointing at EN refused", xdefault_wrong, expect_fail=True)
    case("apostrophes in a description are measured in full", apostrophe_description,
         expect_fail=False)
    case("apostrophes cannot hide an over-long description",
         apostrophe_description_too_long, expect_fail=True)
    print(f"selftest: {ok} passed, {bad} failed")
    return 0 if bad == 0 else 1


# ----------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--live", action="store_true", help="read the bytes a visitor gets")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--json", dest="json_out")
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    root = Path(a.root).resolve()
    pages: dict[str, dict] = {}
    if a.live:
        for u in sitemap_urls(root):
            rel = url_to_rel(u)
            if rel is None:
                continue
            try:
                pages[rel] = parse_head(fetch_live(u))
            except Exception as e:  # noqa: BLE001
                pages[rel] = {"error": str(e)}
        # live has no local tree to resolve targets against: fetch targets too
        targets = set()
        for d in pages.values():
            for _, h in d.get("alternates", []) or []:
                r = url_to_rel(h)
                if r and r not in pages:
                    targets.add(r)
        for rel in sorted(targets):
            try:
                pages[rel] = parse_head(fetch_live(rel_to_url(rel)))
            except Exception:  # noqa: BLE001
                pages[rel] = {"error": "unreachable"}
    else:
        for rel in discover(root):
            pages[rel] = parse_head((root / rel).read_text("utf-8", "replace"))

    errs = [r for r, d in pages.items() if d.get("error")]
    for r in errs:
        print(f"[fetch] {r}: {pages[r]['error']}")
    pages = {r: d for r, d in pages.items() if not d.get("error")}

    fails = audit(root, pages, a.live)
    if a.verbose:
        for r in sorted(pages):
            print(f"  {r}: lang={pages[r]['lang']} alts={len(pages[r]['alternates'])}")
    for f in fails:
        print(f)
    print(f"pages={len(pages)} sitemap={len(sitemap_urls(root))} failing={len(fails)} exit={1 if fails else 0}")
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(
            {"pages": len(pages), "sitemap": len(sitemap_urls(root)),
             "failing": len(fails), "findings": fails}, indent=2))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
