#!/usr/bin/env python3
"""Add a Service node (with its Offer) to pages that already carry the
Organization/WebSite/WebPage graph but sell one product at a price they print.

Measured 2026-12-10: 52 sitemap URLs carry 60 JSON-LD blocks and 0 parse
errors, but only 6 pages carry a Service node. Two of the products the site
actually sells -- the leads pack at 250 $ CA and the tender watch at 49 $/mois
-- printed their price on the page and carried no Service at all, so Google had
nothing to attach a rich result to.

Nothing here is invented. A page enters PRODUCTS only when its own visible text
states the price; `--verify` re-reads that text and refuses if the number is
gone. The Organization node is reused by @id, never copied, so there is one
source of truth.

  python3 tools/add-service-node.py --check    # exit 1 if any page would change
  python3 tools/add-service-node.py            # write
  python3 tools/add-service-node.py --verify   # re-measure printed prices, no write
"""
from __future__ import annotations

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

# canonical URL -> the product that page sells, at the price the page prints.
PRODUCTS: dict[str, dict] = {
    "https://olcontrol.com/leads/": {
        "name": "Pack Crème — liste de projets qualifiés",
        "serviceType": "Liste de projets qualifiés",
        "price": 250.0,
        "unit": None,
        "offer_name": "Pack Crème 250 $ CA",
    },
    "https://olcontrol.com/en/leads/": {
        "name": "Cream pack — qualified project list",
        "serviceType": "Qualified project list",
        "price": 250.0,
        "unit": None,
        "offer_name": "Cream pack CA$250",
    },
    "https://olcontrol.com/services/tender-watch.html": {
        "name": "Veille des appels d'offres",
        "serviceType": "Veille des appels d'offres",
        "price": 49.0,
        "unit": "MON",
        "offer_name": "Abonnement mensuel",
    },
    "https://olcontrol.com/en/services/tender-watch.html": {
        "name": "Tender watch",
        "serviceType": "Tender watch",
        "price": 49.0,
        "unit": "MON",
        "offer_name": "Monthly subscription",
    },
    # Measured 2026-12-10: both pages print three tier prices and carried no
    # Service. Prices are read from the page's own "Three ways to buy it" /
    # "Trois façons de l'acheter" block.
    "https://olcontrol.com/services/intel.html": {
        "name": "Veille de projets — Montréal et Laval",
        "serviceType": "Veille de projets de construction",
        "variants": [
            {"offer_name": "Numéro unique — trimestre courant", "price": 149.0, "unit": None},
            {"offer_name": "Abonnement hebdomadaire", "price": 99.0, "unit": "MON"},
            {"offer_name": "Territoire — une ville ou un arrondissement", "price": 299.0, "unit": "MON"},
        ],
    },
    "https://olcontrol.com/en/services/intel.html": {
        "name": "Project watch — Montreal and Laval",
        "serviceType": "Construction project watch",
        "variants": [
            {"offer_name": "Single issue — current quarter", "price": 149.0, "unit": None},
            {"offer_name": "Weekly subscription", "price": 99.0, "unit": "MON"},
            {"offer_name": "Territory — one city or borough", "price": 299.0, "unit": "MON"},
        ],
    },
    "https://olcontrol.com/services/loi96-site-web.html": {
        "name": "Contrôle de langue d'un site web (Loi 96)",
        "serviceType": "Contrôle de conformité linguistique de site web",
        "price": 299.0,
        "unit": None,
        "offer_name": "Contrôle complet, livré en PDF",
    },
    "https://olcontrol.com/en/services/loi96-website.html": {
        "name": "Website language check (Bill 96)",
        "serviceType": "Website language compliance check",
        "price": 299.0,
        "unit": None,
        "offer_name": "Full check, delivered as a PDF",
    },
}


def variants_of(spec: dict) -> list[dict]:
    """A product is either one priced offer or a tiered list of them."""
    return spec.get("variants") or [
        {"offer_name": spec["offer_name"], "price": spec["price"], "unit": spec.get("unit")}
    ]


def visible_text(html: str) -> str:
    s = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("&nbsp;", " ").replace("\u00a0", " ").replace("\u202f", " ")
    return re.sub(r"\s+", " ", s)


def price_is_printed(html: str, price: float) -> bool:
    """Number-first ('250 $ CA') or currency-first ('$49'), honouring the French
    space-grouped thousands separator ('1 450 $') the same way the audit does."""
    t = visible_text(html)
    whole = str(int(price)) if price == int(price) else f"{price:.2f}"
    variants = {whole}
    if price == int(price) and int(price) >= 1000:
        variants.add(f"{int(price):,}".replace(",", " "))
    alts = "|".join(re.escape(v).replace(r"\ ", r"[ \u00a0\u202f]?") for v in variants)
    pat = re.compile(r"(?:CA)?\$\s*(?:" + alts + r")(?![\d,])|(?:" + alts + r")\s*(?:CA)?\$", re.I)
    return bool(pat.search(t))


def canonical_of(html: str) -> str | None:
    m = re.search(r'<link[^>]*rel="canonical"[^>]*href="([^"]+)"', html, re.S | re.I)
    return m.group(1).strip() if m else None


def area_served(graph: list[dict]) -> list[dict] | None:
    org = next((n for n in graph if n.get("@id") == ORG_ID), None)
    return org.get("areaServed") if org else None


def offer_node(canon: str, v: dict, svc_id: str, idx: int, many: bool) -> dict:
    offer: dict = {
        "@type": "Offer",
        "name": v["offer_name"],
        "price": v["price"],
        "priceCurrency": "CAD",
        "availability": "https://schema.org/InStock",
        "url": canon,
    }
    if many:
        offer["@id"] = f"{canon}#offer-{idx}"
        offer["itemOffered"] = {"@id": svc_id}
    if v.get("unit"):
        offer["priceSpecification"] = {
            "@type": "UnitPriceSpecification",
            "price": v["price"],
            "priceCurrency": "CAD",
            "unitCode": v["unit"],
            "billingIncrement": 1,
        }
    return offer


def service_node(canon: str, spec: dict, area: list[dict] | None) -> dict:
    svc_id = f"{canon}#service"
    vs = variants_of(spec)
    many = len(vs) > 1
    offers = ([offer_node(canon, v, svc_id, i + 1, True) for i, v in enumerate(vs)]
              if many else offer_node(canon, vs[0], svc_id, 1, False))
    node: dict = {
        "@type": "Service",
        "@id": svc_id,
        "name": spec["name"],
        "serviceType": spec["serviceType"],
        "provider": {"@id": ORG_ID},
        "offers": offers,
    }
    if area:
        node["areaServed"] = area
    return node


def main(argv: list[str]) -> int:
    check = "--check" in argv
    verify_only = "--verify" in argv
    changed: list[str] = []
    drift: list[str] = []
    failed: list[str] = []

    for canon, spec in PRODUCTS.items():
        rel = canon.replace("https://olcontrol.com", "").lstrip("/")
        if rel == "" or rel.endswith("/"):
            rel += "index.html"
        f = SITE / rel
        if not f.is_file():
            failed.append(f"{rel}: file missing")
            continue
        html = f.read_text(encoding="utf-8")

        real_canon = canonical_of(html)
        if real_canon != canon:
            failed.append(f"{rel}: canonical is {real_canon}, PRODUCTS says {canon}")
            continue

        if not all(price_is_printed(html, v["price"]) for v in variants_of(spec)):
            missing = [v["price"] for v in variants_of(spec) if not price_is_printed(html, v["price"])]
            failed.append(f"{rel}: price(s) {missing} NOT printed on the page — refusing")
            continue

        m = BLOCK_RE.search(html)
        if not m:
            failed.append(f"{rel}: no ol:seo-jsonld block to extend")
            continue
        if verify_only:
            prices = [v["price"] for v in variants_of(spec)]
            print(f"  ok     {rel}  price(s) {prices} printed, block present")
            continue

        graph = json.loads(m.group(2))["@graph"]
        before = json.dumps(graph, sort_keys=True)
        svc_id = f"{canon}#service"

        graph = [n for n in graph if not (isinstance(n, dict) and n.get("@id") == svc_id)]
        node = service_node(canon, spec, area_served(graph))
        graph.append(node)

        # the WebPage node must point at the service it is about
        for n in graph:
            if isinstance(n, dict) and n.get("@type") in ("WebPage", "CollectionPage") \
                    and n.get("url") == canon:
                n["mainEntity"] = {"@id": svc_id}

        if json.dumps(graph, sort_keys=True) == before:
            print(f"  same   {rel}")
            continue
        drift.append(rel)
        if check:
            print(f"  DRIFT  {rel}")
            continue

        new_block = (m.group(1) + "\n" + json.dumps(
            {"@context": "https://schema.org", "@graph": graph},
            indent=1, ensure_ascii=False) + "\n" + m.group(3))
        new_html = html[:m.start()] + new_block + html[m.end():]
        f.write_text(new_html, encoding="utf-8")
        changed.append(rel)

        # read-back: the bytes on disk must parse and carry the service
        disk = f.read_text(encoding="utf-8")
        mm = BLOCK_RE.search(disk)
        assert mm, f"{rel}: read-back lost the block"
        g2 = json.loads(mm.group(2))["@graph"]
        ids = {n.get("@id") for n in g2 if isinstance(n, dict)}
        assert svc_id in ids, f"{rel}: read-back lost {svc_id}"
        assert ORG_ID in ids, f"{rel}: read-back lost the org node"
        print(f"  wrote  {rel}  ({len(g2)} nodes, service {svc_id})")

    print(f"products={len(PRODUCTS)} changed={len(changed)} drift={len(drift)} failed={len(failed)}")
    for x in failed:
        print("  FAIL " + x)
    if failed:
        return 2
    return 1 if (check and drift) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
