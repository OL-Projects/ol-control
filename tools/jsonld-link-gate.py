#!/usr/bin/env python3
"""Every pointer a JSON-LD node publishes is a URL that must resolve.

Measured 2026-12-13 on the working tree: 11 `Offer.url` values named a fragment
that does not exist in the document they agree with --

  /partners/index.html     4 offers -> .../partners/#tarif    (page id is "tarifs")
  /en/partners/index.html  4 offers -> .../en/partners/#pricing (page id is "rates")
  /en/index.html           3 offers -> .../en/#prix          (page id is "pricing")

Every other gate passed on those bytes. `structured-data-audit.py` checks that a
price exists and equals the printed one; it never asks where the offer's link
goes. `og-audit.py` reads meta tags. `proof.py` hashes a file. A fragment that
names nothing is invisible to all of them, and the reader it costs is the one
who clicks a rich result on the price: they land at the top of the page instead
of on the rate table.

Two limits of the instrument, both paid for in this tick:

  * `@id` is an RDF node identifier inside the document's own @graph. It is not
    a fetchable promise and no fragment need exist in the HTML. Only `url`,
    `item`, `contentUrl` and `target` are checked. A gate that demanded `#org`
    exist as an element id would fail 761 pointers on a healthy site.
  * A pointer to a non-HTML file (logo, og image, dataset) is checked for the
    file's existence, not for a fragment.

  python3 tools/jsonld-link-gate.py            # local tree, exit 1 on findings
  python3 tools/jsonld-link-gate.py --live     # the bytes a visitor receives
  python3 tools/jsonld-link-gate.py --selftest # 6 cases, 4 of them must refuse
"""
from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
HOST = "https://olcontrol.com"
POINTER_KEYS = {"url", "item", "contentUrl", "target"}
LDJSON_RE = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I
)
ID_RE = re.compile(r'\bid\s*=\s*["\']([^"\']+)["\']')
UA = {"User-Agent": "OL-JsonLdLinkGate/1.0 (+https://olcontrol.com/)"}


def documents(root: Path) -> dict[str, str]:
    """rel path ('/index.html', '/en/services/index.html') -> file text."""
    out = {}
    for p in root.rglob("*.html"):
        rel = "/" + str(p.relative_to(root))
        if "/.git/" in rel or "/node_modules/" in rel:
            continue
        out[rel] = p.read_text(encoding="utf-8", errors="replace")
    return out


def nodes(text: str):
    for m in LDJSON_RE.finditer(text):
        try:
            yield json.loads(m.group(1))
        except Exception:
            continue


def pointers(node, path="root"):
    """Yield (path, url) for the keys that are fetchable promises."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in POINTER_KEYS:
                if isinstance(v, str):
                    yield path + "." + k, v
                elif isinstance(v, list):
                    for i, x in enumerate(v):
                        if isinstance(x, str):
                            yield path + "." + k, x
                        elif isinstance(x, dict) and isinstance(x.get("url"), str):
                            yield path + "." + k + ".url", x["url"]
                elif isinstance(v, dict) and isinstance(v.get("url"), str):
                    yield path + "." + k, v["url"]
            yield from pointers(v, path + "." + k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from pointers(v, f"{path}[{i}]")


def file_for(url: str) -> str:
    """'https://olcontrol.com/en/partners/#rates' -> '/en/partners/index.html'."""
    path = url.split("#", 1)[0][len(HOST):] or "/"
    if path.endswith("/"):
        path += "index.html"
    return path


def check(docs: dict[str, str], assets_root: Path | None) -> tuple[list[str], int]:
    """Return (findings, pointers_checked); empty findings means it resolves.

    A tree that yields no JSON-LD is a refusal, not a pass -- an empty population
    can never prove anything. A tree whose only pointers are third-party is a
    pass: schema.org's InStock URL is not a promise we made.
    """
    ids = {rel: set(ID_RE.findall(t)) for rel, t in docs.items()}
    findings, seen = [], {}
    checked = 0
    blocks = 0
    for rel, text in sorted(docs.items()):
        for doc in nodes(text):
            blocks += 1
            for path, url in pointers(doc):
                if not url.startswith(HOST):
                    continue
                key = (rel, url)
                if key in seen:
                    seen[key][1] += 1
                    continue
                checked += 1
                seen[key] = [path, 1]
                target = file_for(url)
                frag = url.split("#", 1)[1] if "#" in url else ""
                if target.endswith(".html"):
                    if target not in ids:
                        findings.append((rel, path, url, f"no such document {target}"))
                    elif frag and frag not in ids[target]:
                        findings.append((rel, path, url, f"#{frag} is absent from {target}"))
                elif assets_root is not None:
                    if not (assets_root / target.lstrip("/")).is_file():
                        findings.append((rel, path, url, f"no such file {target}"))
    if blocks == 0:
        raise SystemExit("REFUSED (err closed): no JSON-LD block was parsed from any document")
    out = []
    for rel, path, url, why in findings:
        n = seen[(rel, url)][1]
        out.append(f"{rel}: {path} -> {url} : {why}" + (f" ({n} occurrences)" if n > 1 else ""))
    return out, checked


def selftest() -> int:
    import tempfile

    ok = "/index.html", '<section id="prix"></section><html></html>'
    doc = "https://olcontrol.com/"
    cases = []

    def run(name, pages: dict[str, str], expect_fail: bool):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for rel, body in pages.items():
                p = root / rel.lstrip("/")
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(body, encoding="utf-8")
            try:
                findings, _ = check(documents(root), root)
            except SystemExit as e:
                findings = [str(e)]
            bad = bool(findings)
            cases.append((name, bad == expect_fail, findings[:2]))

    def page(urls, frag_page_id="prix", extra=""):
        offers = ",".join(f'{{"@type":"Offer","url":"{u}"}}' for u in urls)
        return (
            '<html><head><script type="application/ld+json">'
            '{"@graph":[{"@type":"Service","@id":"https://olcontrol.com/#service",'
            f'"hasOfferCatalog":{{"@type":"OfferCatalog","itemListElement":[{offers}]}}'
            f"{extra}}}]}}</script></head>"
            f'<body><section id="{frag_page_id}"></section></body></html>'
        )

    run("1 pointer to an existing anchor passes", {"/index.html": page([doc + "#prix"])}, False)
    run("2 pointer to a missing anchor is refused", {"/index.html": page([doc + "#prix2"])}, True)
    run(
        "3 pointer to a missing document is refused",
        {"/index.html": page(["https://olcontrol.com/en/#prix"])},
        True,
    )
    run(
        "4 @id with a missing anchor is NOT a finding",
        {
            "/index.html": page(
                [doc + "#prix"],
                extra=',"@id":"https://olcontrol.com/#aaaaaaaa",'
                '"provider":{"@id":"https://olcontrol.com/#org"}',
            )
        },
        False,
    )
    run(
        "5 third-party url is not our promise",
        {"/index.html": page(["https://schema.org/InStock"])},
        False,
    )
    run("6 a tree with no JSON-LD at all is refused (err closed)", {"/index.html": "<html></html>"}, True)

    passed = sum(1 for c in cases if c[1])
    for name, good, detail in cases:
        print(f"  {'ok  ' if good else 'FAIL'} {name} {detail if not good else ''}")
    print(f"selftest {passed}/{len(cases)}")
    return 0 if passed == len(cases) else 1


def fetch(url: str):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, r.read().decode("utf-8", "replace")


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return selftest()
    docs = documents(SITE)
    if "--live" in argv:
        cache, findings, checked = {}, [], 0
        for rel, text in sorted(docs.items()):
            for doc in nodes(text):
                for path, url in pointers(doc):
                    if not url.startswith(HOST):
                        continue
                    checked += 1
                    base = url.split("#", 1)[0]
                    if base not in cache:
                        try:
                            status, body = fetch(base)
                        except urllib.error.HTTPError as e:
                            status, body = e.code, ""
                        except Exception as e:
                            status, body = None, str(e)
                        cache[base] = (status, body)
                    status, body = cache[base]
                    if status != 200:
                        findings.append(f"{rel}: {path} -> {url} : HTTP {status}")
                        continue
                    if "#" in url and base.endswith(("/", ".html")):
                        frag = url.split("#", 1)[1]
                        if frag and frag not in set(ID_RE.findall(body)):
                            findings.append(f"{rel}: {path} -> {url} : #{frag} absent from live {base}")
        mode = "live"
    else:
        findings, checked = check(docs, SITE)
        mode = "local"
    print(f"mode={mode} documents={len(docs)} pointers_checked={checked} failing={len(findings)}")
    for f in findings[:40]:
        print("  FAIL " + f)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
