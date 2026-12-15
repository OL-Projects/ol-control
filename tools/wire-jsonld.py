#!/usr/bin/env python3
"""Give every indexable page the same Organization + WebSite + WebPage +
BreadcrumbList graph the division pages already carry, and a Service node with
its Offer where the page sells one product at a price it prints itself.

Measured 2026-12-10: 50 URLs are listed in sitemap.xml; 30 of them (60%) carried
no structured data at all -- no Organization, no WebPage, no BreadcrumbList.
Those 30 are the long-tail pages (dental intake, PDF accessibility, market
prices, tender watch, the free takeoff). A crawler was being told to index pages
that described nothing about themselves.

Nothing here is invented:
  * the Organization and WebSite nodes are copied verbatim out of index.html, so
    there is one source of truth and this file cannot drift from it;
  * name/description/inLanguage/canonical/og:image come out of the page's own
    head;
  * a Service's price is written only where the page prints that price, and the
    audit (tools/structured-data-audit.py) re-checks the number against the
    visible text after deploy.

  python3 tools/wire-jsonld.py            # write
  python3 tools/wire-jsonld.py --check    # exit 1 if any page would change
  python3 tools/wire-jsonld.py --selftest # prove the <br> rule and the headline check
"""
from __future__ import annotations

import html as htmlmod
import json
import re
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
ORG_ID = "https://olcontrol.com/#org"
SITE_ID = "https://olcontrol.com/#site"

START = "<!-- ol:seo-jsonld:start -->"
END = "<!-- ol:seo-jsonld:end -->"

# canonical URL -> (price in CAD, serviceType FR, serviceType EN)
# A price appears here only if the page states it in visible text.
SERVICE_PRICES = {
    "https://olcontrol.com/services/dentaire.html": (250, "Trousse d'admission bilingue", None),
    "https://olcontrol.com/en/services/dental.html": (250, None, "Bilingual new-patient intake kit"),
    "https://olcontrol.com/services/ops-audit.html": (290, "Audit technique", None),
    "https://olcontrol.com/en/services/ops-audit.html": (290, None, "Technical audit"),
    # "Première prise de quantités gratuite" / "Free first takeoff"
    "https://olcontrol.com/services/estimate.html": (0, "Prise de quantités", None),
    "https://olcontrol.com/en/services/estimate.html": (0, None, "Quantity takeoff"),
}

# Service name per page, taken from the page's own H1 subject. Keys are
# canonical URLs; the value is the label the page itself sells under.
SERVICE_NAME = {
    "https://olcontrol.com/services/dentaire.html": "Trousse d'admission bilingue",
    "https://olcontrol.com/en/services/dental.html": "Bilingual new-patient intake kit",
    "https://olcontrol.com/services/ops-audit.html": "Audit technique",
    "https://olcontrol.com/en/services/ops-audit.html": "Technical audit",
    "https://olcontrol.com/services/estimate.html": "Prise de quantités",
    "https://olcontrol.com/en/services/estimate.html": "Quantity takeoff",
}

CRUMB_LABEL = {"fr": "Services", "en": "Services"}

BLOCK_RE = re.compile(
    r"<!-- ol:seo-jsonld:start -->\s*<script[^>]*application/ld\+json[^>]*>.*?</script>\s*"
    r"<!-- ol:seo-jsonld:end -->",
    re.S | re.I,
)


def attrs(text: str, pattern: str) -> str | None:
    m = re.search(pattern, text, re.S | re.I)
    return htmlmod.unescape(m.group(1)).strip() if m else None


def head_facts(text: str) -> dict:
    return {
        "title": attrs(text, r"<title>(.*?)</title>"),
        "description": attrs(text, r'<meta\s+name="description"\s+content="(.*?)"'),
        "lang": attrs(text, r'<html[^>]*\blang="([^"]+)"'),
        "canonical": attrs(text, r'<link[^>]*rel="canonical"[^>]*href="([^"]+)"'),
        "og_image": attrs(text, r'<meta[^>]*property="og:image"[^>]*content="([^"]+)"'),
        "h1": attrs(text, r"<h1[^>]*>(.*?)</h1>"),
    }


def strip_tags(s: str | None) -> str | None:
    """The text a tag carries, with a break tag read as a break.

    Measured 2026-12-14: removing every tag with no replacement glued the two
    halves of an H1 that uses `<br>` for its line break -- live JSON-LD read
    `"Chaque source citée,vérifiée au déploiement."` and `"Every source we
    cite,checked at deploy."` on /preuves.html and /en/proof.html. HTML renders
    `<br>` as a line break, so the text it separates is two words; a stripper
    that deletes it manufactures a misspelling that no page prints. A break
    tag becomes a space; every other tag is still removed outright (`<em>`
    inside the same H1 must NOT insert one: "être <em>mesuré</em>" is one
    word, not two).
    """
    if not s:
        return None
    spaced = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", spaced)).strip()


def org_and_site_nodes() -> tuple[dict, dict]:
    """Read the single source of truth: index.html's Organization + WebSite."""
    text = (SITE / "index.html").read_text(encoding="utf-8")
    body = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
    assert body, "index.html has no JSON-LD block"
    graph = json.loads(body.group(1))["@graph"]
    org = next(n for n in graph if n.get("@id") == ORG_ID)
    site = next(n for n in graph if n.get("@id") == SITE_ID)
    return org, site


def build_graph(facts: dict, org: dict, site: dict) -> dict:
    canon = facts["canonical"]
    lang = (facts["lang"] or "fr-CA").lower()
    is_en = lang.startswith("en")
    name = strip_tags(facts["title"]) or canon
    desc = facts["description"]
    h1 = strip_tags(facts["h1"])

    page_id = f"{canon}#webpage"
    nodes: list[dict] = [org, site]

    service = None
    if canon in SERVICE_PRICES:
        price, type_fr, type_en = SERVICE_PRICES[canon]
        label = SERVICE_NAME[canon]
        service = {
            "@type": "Service",
            "@id": f"{canon}#service",
            "name": label,
            "description": desc,
            "serviceType": type_en if is_en else type_fr,
            "provider": {"@id": ORG_ID},
            "areaServed": org.get("areaServed"),
            "offers": {
                "@type": "Offer",
                "price": float(price),
                "priceCurrency": "CAD",
                "availability": "https://schema.org/InStock",
                "url": canon,
            },
        }
        nodes.append(service)

    page = {
        "@type": "WebPage",
        "@id": page_id,
        "url": canon,
        "name": name,
        "description": desc,
        "inLanguage": facts["lang"],
        "isPartOf": {"@id": SITE_ID},
        "about": {"@id": ORG_ID},
        "publisher": {"@id": ORG_ID},
    }
    if facts["og_image"]:
        page["primaryImageOfPage"] = {"@type": "ImageObject", "url": facts["og_image"]}
    if service:
        page["mainEntity"] = {"@id": service["@id"]}
    if h1:
        page["headline"] = h1
    nodes.append(page)

    # Breadcrumb: only for pages that really sit under /services/.
    m = re.match(r"https://olcontrol\.com(/(?:en/)?services/[^#]+)$", canon)
    if m:
        prefix = "/en" if is_en else ""
        nodes.append({
            "@type": "BreadcrumbList",
            "@id": f"{canon}#breadcrumb",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "OL",
                 "item": f"https://olcontrol.com{prefix}/"},
                {"@type": "ListItem", "position": 2, "name": CRUMB_LABEL["en" if is_en else "fr"],
                 "item": f"https://olcontrol.com{prefix}/services/"},
                {"@type": "ListItem", "position": 3, "name": h1 or name, "item": canon},
            ],
        })

    return {"@context": "https://schema.org", "@graph": nodes}


def render(graph: dict) -> str:
    return (START + '\n<script type="application/ld+json">\n'
            + json.dumps(graph, indent=1, ensure_ascii=False)
            + "\n</script>\n" + END)


def graph_ids(text: str) -> tuple[set, int]:
    """Every @id carried by the page's ld+json blocks, PARSED. Returns (ids, unparsable).

    Measured 2026-12-11 (site-0218): the guard was `if "application/ld+json" in text` --
    a substring. /en/specimens/ev-charger-takeoff-1000273230.html carries one block, a bare
    Article node with no Organization and no WebPage, and this tool counted it as wired for
    two days (`already-marked: 64, to-wire: 0`) while tools/structured-data-audit.py failed
    it. Same defect as the legacy-map stub that passed a `target in body` test: a marker is
    not the thing it marks.
    """
    ids: set = set()
    unparsable = 0
    for m in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', text, re.S):
        try:
            doc = json.loads(m.group(1))
        except Exception:
            unparsable += 1
            continue
        nodes = doc.get("@graph", [doc]) if isinstance(doc, dict) else doc
        for n in (nodes if isinstance(nodes, list) else [nodes]):
            if isinstance(n, dict) and n.get("@id"):
                ids.add(n["@id"])
    return ids, unparsable


RAW_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def repair_block(text: str, facts: dict, org: dict, site: dict) -> str:
    """Merge the standard identity nodes into the block a page already carries.

    The page's own nodes (Article, Service, ...) are kept verbatim; only what the audit
    requires and the page lacks is added. Nothing already on the page is deleted.

    Handles both shapes: a block already wrapped in the ol:seo-jsonld markers (its markers
    are rewritten with the merged graph) and a bare <script> with no markers at all --
    which is what /en/specimens/ev-charger-takeoff-1000273230.html shipped, invisible to
    every marker-based tool on the site.
    """
    m = BLOCK_RE.search(text)
    if m:
        whole = m.group(0)
        inner = RAW_RE.search(whole)
    else:
        inner = RAW_RE.search(text)
        whole = inner.group(0) if inner else None
    if not inner:
        raise ValueError("no ld+json block to repair")
    doc = json.loads(inner.group(1))
    existing = doc.get("@graph") if (isinstance(doc, dict) and "@graph" in doc) else [doc]
    if not isinstance(existing, list):
        existing = [existing]
    std = build_graph(facts, org, site)["@graph"]
    std_ids = {n.get("@id") for n in std}
    keep = [n for n in existing
            if isinstance(n, dict) and n.get("@id") not in std_ids
            and not (n.get("@type") == "Organization" and "@id" not in n)]
    merged = {"@context": "https://schema.org", "@graph": std + keep}
    new_block = render(merged)
    if whole and whole is not inner.group(0):
        return text.replace(whole, new_block, 1)          # marker block -> marker block
    base = text.replace(inner.group(0), "", 1)             # bare script -> marker block
    return base.replace("</head>", new_block + "\n</head>", 1)


def targets() -> list[Path]:
    """Every page linked from sitemap.xml, when it is a real file without markup."""
    sm = (SITE / "sitemap.xml").read_text(encoding="utf-8")
    urls = re.findall(r"<loc>([^<]+)</loc>", sm)
    out = []
    for u in urls:
        path = u.replace("https://olcontrol.com", "").lstrip("/")
        if path == "" or path.endswith("/"):
            path += "index.html"
        f = SITE / path
        if f.is_file() and f.suffix == ".html":
            out.append(f)
    return sorted(set(out))


def selftest() -> int:
    """Fixtures for the <br> rule (measured 2026-12-14 on the live proof pages).

    A break tag separates two words and becomes one space; every other tag is
    removed and must NOT insert one. Both directions are required: a gate that
    only proves `<br>` -> space would pass a stripper that also spaced `<em>`.
    """
    cases: list[tuple[str | None, str | None]] = [
        ("Chaque source citée,<br><em>vérifiée au déploiement.</em>",
         "Chaque source citée, vérifiée au déploiement."),
        ("Every source we cite,<br>checked at deploy.",
         "Every source we cite, checked at deploy."),
        ("être <em>mesuré</em>", "être mesuré"),
        ("a<br>b", "a b"),
        ("a<br/>b", "a b"),
        ("a<br />b", "a b"),
        ("a<BR>b", "a b"),
        ("  a   b  ", "a b"),
        ("", None),
        (None, None),
    ]
    failed = 0
    for src, want in cases:
        got = strip_tags(src)
        ok = got == want
        failed += 0 if ok else 1
        print(("ok   " if ok else "FAIL ") + f"{src!r} -> {got!r}"
              + ("" if ok else f" (want {want!r})"))
    print(f"selftest: {len(cases) - failed} passed, {failed} failed")
    return 1 if failed else 0


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    check = "--check" in sys.argv
    org, site = org_and_site_nodes()
    org_before = json.dumps(org, sort_keys=True)

    wired = already = repaired = 0
    changed: list[str] = []
    skipped: list[str] = []

    for f in targets():
        rel = f.relative_to(SITE).as_posix()
        text = f.read_text(encoding="utf-8")
        if "application/ld+json" in text:
            ids, unparsable = graph_ids(text)
            wired_ok = (ORG_ID in ids
                        and any(str(i).endswith("#webpage") for i in ids)
                        and not unparsable)
            if wired_ok:
                already += 1
                continue
            # A block that exists but does not name the organization or the page is not
            # wired; it is a page whose structured data describes nothing about itself.
            facts = head_facts(text)
            missing = [k for k in ("title", "description", "lang", "canonical") if not facts[k]]
            if missing or unparsable:
                skipped.append(f"{rel}: block unrepairable ({'unparsable' if unparsable else missing})")
                continue
            new_text = repair_block(text, facts, org, site)
            repaired += 1
            changed.append(rel)
            if not check:
                f.write_text(new_text, encoding="utf-8")
                disk = f.read_text(encoding="utf-8")
                d_ids, d_bad = graph_ids(disk)
                assert ORG_ID in d_ids and not d_bad, f"{rel}: read-back lost the org node"
                assert json.loads(re.search(
                    r'<script type="application/ld\+json">(.*?)</script>', disk, re.S).group(1)
                ), f"{rel}: read-back is not JSON"
            continue
        facts = head_facts(text)
        missing = [k for k in ("title", "description", "lang", "canonical") if not facts[k]]
        if missing:
            skipped.append(f"{rel}: missing {missing} in <head>")
            continue
        if "</head>" not in text:
            skipped.append(f"{rel}: no </head>")
            continue

        block = render(build_graph(facts, org, site))
        new_text = text.replace("</head>", block + "\n</head>", 1)
        wired += 1
        changed.append(rel)
        if check:
            continue
        f.write_text(new_text, encoding="utf-8")
        # read-back: the bytes on disk must parse and must carry the org node
        disk = f.read_text(encoding="utf-8")
        m = re.search(r'application/ld\+json">(.*?)</script>', disk, re.S)
        assert m, f"{rel}: read-back found no JSON-LD block"
        graph = json.loads(m.group(1))["@graph"]
        ids = [n.get("@id") for n in graph]
        assert ORG_ID in ids and f"{facts['canonical']}#webpage" in ids, \
            f"{rel}: read-back lost the org or page node ({ids})"

    # index.html must not have been mutated by building the block
    assert json.dumps(org, sort_keys=True) == org_before, "Organization node was mutated"

    print(f"sitemap pages: {len(targets())}  already-marked: {already}  "
          f"to-wire: {wired}  repaired: {repaired}  skipped: {len(skipped)}")
    for rel in changed:
        print(("  DRIFT  " if check else "  edited ") + rel)
    for s in skipped:
        print("  skip   " + s)
    return 1 if check and (wired or repaired) else 0


if __name__ == "__main__":
    raise SystemExit(main())
