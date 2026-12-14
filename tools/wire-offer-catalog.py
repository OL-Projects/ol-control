#!/usr/bin/env python3
"""Put the price list on the two pages a buyer and a crawler actually land on.

Measured 2026-12-11 on the working tree (scripts worth keeping):
  /            printed 25 $, 74,99 $, 1 450 $ in three price cards -> 0 Service nodes
  /services/   printed 14 service links in its own catalogue list  -> 0 ItemList
  /en/         3 price cards                                        -> 0 Service nodes
  /en/services/ 14 service links                                    -> 0 ItemList

The site's money pages carried Organization + WebPage and nothing that names
what is for sale. This generator derives every value from the page's own
visible markup and refuses to write when it cannot find the markup it parses:

  * home pages      -> Service node (provider @id = Organization) with
                       hasOfferCatalog: one Offer per visible price card.
                       Name = the card's <h3>, description = its <p class="sub">,
                       price = the number printed in <div class="price">.
  * /services/ (FE) -> ItemList of the page's own catalogue <li> entries:
                       name = link text, url = link href, description = <span>.
                       An item whose href is not a real file on disk is refused.

Nothing invented: no price, name or description comes from anywhere but the
page's visible text. Every write is read back and re-parsed.

  python3 tools/wire-offer-catalog.py --check    # exit 1 on drift, no write
  python3 tools/wire-offer-catalog.py            # write, with read-back
  python3 tools/wire-offer-catalog.py --verify   # re-derive, compare to file
"""
from __future__ import annotations

import html as htmlmod
import json
import re
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
ORG_ID = "https://olcontrol.com/#org"
START = "<!-- ol:seo-jsonld:start -->"
END = "<!-- ol:seo-jsonld:end -->"
BLOCK_RE = re.compile(
    r"(<!-- ol:seo-jsonld:start -->\s*<script[^>]*application/ld\+json[^>]*>)(.*?)(</script>\s*<!-- ol:seo-jsonld:end -->)",
    re.S | re.I,
)

# language + what the catalog is called, per page. The service name is the
# section heading the page itself prints above the price cards / catalogue.
HOME_PAGES = {
    "index.html": {
        "lang": "fr",
        "service_name": "Prises de quantités et estimations",
        "catalog_name": "Tarifs OL — prises de quantités et estimations",
        "offer_url": "https://olcontrol.com/#prix",
    },
    "en/index.html": {
        "lang": "en",
        "service_name": "Quantity takeoffs and estimates",
        "catalog_name": "OL rates — takeoffs and estimates",
        # The pricing section on this page is id="pricing"; "#prix" is the FR id.
        # Measured 2026-12-13: 3 Offers pointed at .../en/#prix, an anchor that
        # does not exist, so a click landed at the top of the page instead of the
        # rate table. tools/jsonld-link-gate.py is the check on this value now.
        "offer_url": "https://olcontrol.com/en/#pricing",
    },
}

LIST_PAGES = {
    "services/index.html": {"lang": "fr", "list_name": "Services OL"},
    "en/services/index.html": {"lang": "en", "list_name": "OL services"},
}

NUM = re.compile(r"\d[\d\s\u00a0\u202f.,]*\d|\d")
THOUSANDS = re.compile(r"\d{1,3}(?:[.,]\d{3})+")
DECIMAL = re.compile(r"\d+[.,]\d{1,2}")


def strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()


def parse_price(raw: str) -> float | None:
    """'25 $ <small>CAD</small>' -> 25.0 ; '$74.99' -> 74.99 ; '$1,450' -> 1450.0 ;
    '1 450 $' -> 1450.0 ; '74,99 $' -> 74.99. Thousand separators are a comma, a
    period or a space depending on locale; a 1-2 digit tail after one separator
    is a decimal."""
    text = strip_tags(raw).replace("\u00a0", " ").replace("\u202f", " ")
    m = NUM.search(text)
    if not m:
        return None
    s = re.sub(r"\s", "", m.group(0))
    if THOUSANDS.fullmatch(s):
        s = s.replace(",", "").replace(".", "")
    elif DECIMAL.fullmatch(s):
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def cards(text: str) -> list[dict]:
    out = []
    for m in re.finditer(r'<article class="price-card[^"]*">(.*?)</article>', text, re.S):
        block = m.group(1)
        h3 = re.search(r"<h3>(.*?)</h3>", block, re.S)
        price = re.search(r'<div class="price">(.*?)</div>', block, re.S)
        sub = re.search(r'<p class="sub">(.*?)</p>', block, re.S)
        if not (h3 and price):
            continue
        p = parse_price(price.group(1))
        if p is None:
            continue
        out.append({
            "name": strip_tags(h3.group(1)),
            "description": strip_tags(sub.group(1)) if sub else None,
            "price": p,
        })
    return out


def catalogue(text: str) -> list[dict]:
    m = re.search(r'<ul class="a11-catalogue-list"[^>]*>(.*?)</ul>', text, re.S)
    if not m:
        return []
    out = []
    for li in re.finditer(r'<li><a href="([^"]+)">(.*?)</a><span>(.*?)</span></li>', m.group(1), re.S):
        href, label, desc = li.group(1), strip_tags(li.group(2)), strip_tags(li.group(3))
        out.append({"url": "https://olcontrol.com" + href, "name": label, "description": desc})
    return out


def load_block(page: Path) -> tuple[str, dict, re.Match]:
    text = page.read_text(encoding="utf-8")
    m = BLOCK_RE.search(text)
    assert m, f"{page}: no ol:seo-jsonld block"
    return text, json.loads(m.group(2)), m


def org_node(graph: list[dict]) -> dict:
    return next(n for n in graph if n.get("@id") == ORG_ID)


def build_service(spec: dict, canonical: str, cs: list[dict], area) -> dict:
    return {
        "@type": "Service",
        "@id": f"{canonical}#service",
        "name": spec["service_name"],
        "provider": {"@id": ORG_ID},
        "areaServed": area,
        "hasOfferCatalog": {
            "@type": "OfferCatalog",
            "name": spec["catalog_name"],
            "itemListElement": [
                {
                    "@type": "Offer",
                    "name": c["name"],
                    **({"description": c["description"]} if c["description"] else {}),
                    "price": c["price"],
                    "priceCurrency": "CAD",
                    "availability": "https://schema.org/InStock",
                    "url": spec["offer_url"],
                }
                for c in cs
            ],
        },
    }


def build_list(spec: dict, canonical: str, items: list[dict]) -> dict:
    return {
        "@type": "ItemList",
        "@id": f"{canonical}#services-list",
        "name": spec["list_name"],
        "numberOfItems": len(items),
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": it["name"],
             # the item page is defined inline (type + url), not referenced by a
             # bare @id: a one-key {"@id": ...} is a reference to a node that does
             # not exist in this graph, which the audit correctly calls dangling.
             "item": {"@type": "WebPage", "@id": it["url"], "url": it["url"],
                      "name": it["name"]},
             **({"description": it["description"]} if it["description"] else {})}
            for i, it in enumerate(items)
        ],
    }


def canonical_of(text: str) -> str:
    m = re.search(r'<link[^>]*rel="canonical"[^>]*href="([^"]+)"', text, re.S)
    assert m, "no canonical"
    return m.group(1)


def desired(page_rel: str) -> dict | None:
    page = SITE / page_rel
    text, graph_doc, _ = load_block(page)
    graph = graph_doc["@graph"]
    canonical = canonical_of(text)
    area = org_node(graph).get("areaServed")

    if page_rel in HOME_PAGES:
        cs = cards(text)
        if len(cs) < 2:
            print(f"REFUSE {page_rel}: found {len(cs)} price cards, need >=2", file=sys.stderr)
            return None
        return build_service(HOME_PAGES[page_rel], canonical, cs, area)

    if page_rel in LIST_PAGES:
        items = catalogue(text)
        if len(items) < 5:
            print(f"REFUSE {page_rel}: found {len(items)} catalogue items, need >=5", file=sys.stderr)
            return None
        missing = [it["url"] for it in items
                   if not (SITE / it["url"].replace("https://olcontrol.com", "").lstrip("/")).is_file()]
        if missing:
            print(f"REFUSE {page_rel}: catalogue points at missing files {missing}", file=sys.stderr)
            return None
        return build_list(LIST_PAGES[page_rel], canonical, items)

    raise SystemExit(f"no spec for {page_rel}")


def merged(page_rel: str) -> tuple[str, str, dict]:
    """Return (old_text, new_text, node) with the node placed in @graph."""
    page = SITE / page_rel
    text, doc, m = load_block(page)
    node = desired(page_rel)
    assert node, f"{page_rel}: cannot derive node"
    graph = doc["@graph"]
    nid = node["@id"]
    changed = False
    for i, n in enumerate(graph):
        if n.get("@id") == nid:
            if json.dumps(n, sort_keys=True) != json.dumps(node, sort_keys=True):
                graph[i] = node
                changed = True
            break
    else:
        graph.append(node)
        changed = True
    # How the page node points at this node: a Service it sells, or the list of its
    # own services, is the page's mainEntity. Never overwrite a mainEntity that
    # already names something real (e.g. the OfferCatalog on /services/, which is
    # what that page actually sells).
    #
    # It used to use `hasPart` for the ItemList. hasPart's range is CreativeWork and
    # an ItemList is an Intangible, so Google's own validator refused it -- measured
    # 2026-12-12: INVALID_OBJECT {args:[hasPart, ItemList, CreativeWork]} on
    # /services/ and /en/services/, the only two pages that carried the shape.
    # mainEntity's range is Thing, which accepts both. The stale hasPart is removed
    # in the same pass, or the page would carry both pointers.
    key = "mainEntity"
    for n in graph:
        if n.get("@id", "").endswith("#webpage"):
            cur = (n.get(key) or {}).get("@id")
            if cur == nid:
                continue
            if key == "mainEntity" and cur:
                print(f"  keep    {page_rel}: WebPage.mainEntity already points at {cur}")
                continue
            if (n.get("hasPart") or {}).get("@id") == nid:
                n.pop("hasPart", None)
            n[key] = {"@id": nid}
            changed = True
    if not changed:
        return text, text, node
    block = START + '\n<script type="application/ld+json">\n' + \
        json.dumps(doc, indent=1, ensure_ascii=False) + "\n</script>\n" + END
    new_text = text[:m.start()] + block + text[m.end():]
    return text, new_text, node


def main(argv: list[str]) -> int:
    check = "--check" in argv
    verify = "--verify" in argv
    drift = 0
    for rel in list(HOME_PAGES) + list(LIST_PAGES):
        old, new, node = merged(rel)
        if old == new:
            print(f"  ok      {rel}  {node['@type']} {node['@id']}")
            continue
        drift += 1
        if check or verify:
            print(f"  DRIFT   {rel}  {node['@type']} differs from the page's own markup")
            continue
        (SITE / rel).write_text(new, encoding="utf-8")
        # read-back: the bytes on disk parse and carry the node
        _, doc, _ = load_block(SITE / rel)
        ids = [n.get("@id") for n in doc["@graph"]]
        assert node["@id"] in ids, f"{rel}: read-back lost {node['@id']}"
        if node["@type"] == "Service":
            s = next(n for n in doc["@graph"] if n.get("@id") == node["@id"])
            assert len(s["hasOfferCatalog"]["itemListElement"]) == len(node["hasOfferCatalog"]["itemListElement"])
        print(f"  wrote   {rel}  {node['@type']} offers/items="
              f"{len(node.get('hasOfferCatalog', {}).get('itemListElement', node.get('itemListElement', [])))}")
    if (check or verify) and drift:
        print(f"drift={drift}")
        return 1
    print(f"pages={len(HOME_PAGES) + len(LIST_PAGES)} drift={drift}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
