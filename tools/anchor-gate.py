#!/usr/bin/env python3
"""anchor-gate.py — every #fragment on a same-origin link must exist on its target.

WHY (measured 2026-12-14, site-0392): the FR Halifax specimen page
(`/specimens/prise-de-quantites-halifax-tapis.html`) linked its nav and footer to
`/#method` and `/#pricing` — the ENGLISH home-page anchors — while the FR home
page defines `id="methode"` and `id="prix"`. Six links (3 + 3) landed at the top
of the page. Every CI gate passed: `local-browser-pass.py` strips the fragment
before requesting (`href.split("#")[0]`), `jsonld-link-gate.py` only reads the
JSON-LD layer, `proof.py` hashes a file, the browser pass walked rendered
anchors but the fragment was dropped before the status check. Only the daily
live monitor (`site-linkcheck.py` v1.2 anchor gate) saw it — after the deploy,
where the cron reported `error` for the day.

So this gate reads the served tree before deploy: for every `href`/`src` whose
target is an HTML document in the tree, decode the fragment and require an
`id="…"` or `name="…"` on that document. It does NOT test whether the target
exists (site-linkcheck does that live, and other gates own it) — it counts a
missing target separately so it never silently swallows one.

Skipped by design: text fragments (`#:~:text=`, `#!`, `#~`, `#:`, `#+`), bare
`#`, non-HTML targets with a fragment (PDF `#page=2`, SVG `#view`), foreign
origins. A fragment on an internal target that is not a file in the tree is
reported as `targets_missing` (not gated).

  python3 tools/anchor-gate.py             # judge this tree, exit 0/1
  python3 tools/anchor-gate.py --selftest  # negative controls on a temp tree
"""
from __future__ import annotations

import re
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".git", ".github", "node_modules"}
SAME_HOSTS = {"olcontrol.com", "www.olcontrol.com"}
TEXT_FRAGMENT_PREFIXES = ("!", "~", ":", "+")


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []
        self.anchors: set[str] = set()

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        for key in ("href", "src"):
            v = d.get(key)
            if v:
                self.links.append(v.strip())
        for key in ("id", "name"):
            v = d.get(key)
            if v:
                self.anchors.add(v)


def parse(path: Path) -> _Links:
    p = _Links()
    p.feed(path.read_text(encoding="utf-8", errors="replace"))
    p.close()
    return p


def route_to_file(root: Path, path: str) -> Path | None:
    """Map a site route (/services/, /en/, /a.html, /404.html) to a file."""
    path = unquote(path)
    if not path.startswith("/"):
        return None
    rel = path.lstrip("/")
    cands = []
    if rel == "":
        cands = ["index.html"]
    elif rel.endswith("/"):
        cands = [rel + "index.html"]
    else:
        cands = [rel, rel + "/index.html"]
        if not rel.endswith(".html"):
            cands.append(rel + ".html")
    for c in cands:
        f = root / c
        if f.is_file():
            return f
    return None


def resolve(root: Path, page: Path, href: str) -> tuple[str, str, Path | None]:
    """Return (kind, fragment, target_file). kind: 'skip' | 'html' | 'other' | 'missing'."""
    raw = href.strip()
    if not raw or raw.startswith(("mailto:", "tel:", "javascript:", "data:", "sms:")):
        return ("skip", "", None)
    if raw.startswith("#"):
        frag = raw[1:]
        if not frag:
            return ("skip", "", None)
        return ("html", unquote(frag), page)
    if raw.startswith("//"):
        return ("skip", "", None)
    u = urlsplit(raw)
    if u.scheme in ("http", "https"):
        if u.netloc.lower() not in SAME_HOSTS:
            return ("skip", "", None)
        path = "/" + u.path.lstrip("/")
    elif u.scheme == "":
        if raw.startswith("/"):
            path = u.path
        else:
            rel_dir = page.parent.relative_to(root).as_posix()
            base = "https://olcontrol.com/" + (rel_dir + "/" if rel_dir != "." else "")
            path = urlsplit(urljoin(base, u.path)).path
    else:
        return ("skip", "", None)
    frag = unquote(u.fragment)
    if not frag:
        return ("skip", "", None)
    target = route_to_file(root, path)
    if target is None:
        return ("missing", frag, None)
    if target.suffix.lower() in (".html", ".htm"):
        return ("html", frag, target)
    return ("other", frag, None)


def judge(root: Path) -> dict:
    pages = sorted(p for p in root.rglob("*.html")
                   if not any(part in EXCLUDE_DIRS for part in p.parts))
    anchors: dict[Path, set[str]] = {}
    parsed: dict[Path, _Links] = {}
    for p in pages:
        l = parse(p)
        parsed[p] = l
        anchors[p] = l.anchors
    checked = 0
    broken = []
    missing = []
    for p in pages:
        rel = "/" + p.relative_to(root).as_posix()
        for href in parsed[p].links:
            kind, frag, target = resolve(root, p, href)
            if kind == "skip":
                continue
            if frag.startswith(TEXT_FRAGMENT_PREFIXES):
                continue
            if kind == "missing":
                missing.append({"from": rel, "href": href})
                continue
            if kind == "other" or target is None:
                continue
            checked += 1
            have = anchors.get(target)
            if have is None:
                have = parse(target).anchors
                anchors[target] = have
            if frag not in have:
                broken.append({"from": rel, "href": href,
                               "target": "/" + target.relative_to(root).as_posix(),
                               "fragment": frag})
    return {"pages": len(pages), "fragment_links": checked,
            "failing": len(broken), "broken": broken,
            "targets_missing": len(missing), "missing": missing}


def run(root: Path, quiet: bool = False) -> int:
    r = judge(root)
    if not quiet:
        print(f"mode=local pages={r['pages']} fragment_links={r['fragment_links']} "
              f"failing={r['failing']} targets_missing={r['targets_missing']}")
        for b in r["broken"]:
            print(f"  DEAD  {b['from']} -> {b['target']}#{b['fragment']}  (href={b['href']})")
    return 1 if r["failing"] else 0


def _write(base: Path, files: dict[str, str]) -> None:
    for rel, body in files.items():
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")


def selftest() -> int:
    import subprocess  # noqa: F401  (self-contained; we call judge() directly)
    cases = []

    def case(name: str, files: dict[str, str], expect_fail: int) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root, files)
            r = judge(root)
            ok = r["failing"] == expect_fail
            cases.append((name, ok, f"failing={r['failing']} expect={expect_fail}"
                                     f" broken={r['broken'][:2]}"))

    good = {
        "index.html": '<a href="/a.html#top">x</a><a href="#bottom">x</a>'
                      '<div id="bottom"></div><a name="legacy"></a>',
        "a.html": '<div id="top"></div><a href="/#bottom">x</a>'
                  '<a href="/services/#faq">x</a><a href="/#legacy">x</a>',
        "services/index.html": '<div id="faq"></div>',
    }
    case("clean tree passes", good, 0)
    case("FR page links to EN anchor that does not exist (site-0392 shape)", {
        **good,
        "specimens/x.html": '<a href="/#method">Methode</a>',
    }, 1)
    case("dead same-page anchor", {
        "index.html": '<a href="#nope">x</a>',
    }, 1)
    case("#name counts as an anchor", {
        "index.html": '<a href="#old">x</a><a name="old"></a>',
    }, 0)
    case("directory route resolves to index.html", {
        "index.html": '<a href="/services/#faq">x</a>',
        "services/index.html": '<div id="faq"></div>',
    }, 0)
    case("text fragment is not an id", {
        "index.html": '<a href="/#:~:text=bonjour">x</a>',
    }, 0)
    case("foreign origin fragment is not our promise", {
        "index.html": '<a href="https://example.com/x#missing">x</a>',
    }, 0)
    case("PDF #page= is not an HTML anchor", {
        "index.html": '<a href="/doc.pdf#page=2">x</a>',
        "doc.pdf": "%PDF-1.4",
    }, 0)
    case("absolute olcontrol.com URL is checked", {
        "index.html": '<a href="https://olcontrol.com/#prix">x</a>',
    }, 1)
    case("two dead anchors on one page are both named", {
        "index.html": '<a href="/#method">x</a><a href="/#pricing">y</a>',
    }, 2)

    ok = True
    for name, passed, detail in cases:
        print(f"{'PASS' if passed else 'FAIL'}  {name}  [{detail}]")
        ok = ok and passed
    print(f"selftest: {sum(1 for _, p, _ in cases if p)}/{len(cases)} "
          f"{'OK' if ok else 'FAILED'}")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return selftest()
    root = ROOT
    if "--root" in argv:
        i = argv.index("--root")
        root = Path(argv[i + 1]).resolve()
    return run(root)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
