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
#
# `kind` decides what may be claimed:
#   "priced"  (default) — the page prints a number; the Offer carries it.
#   "free"              — the page prints gratuit/free; the Offer is 0 and the
#                         generator REFUSES if that word is gone.
#   "quoted"            — the page states the price is fixed/quoted but prints
#                         no number ("prix fixe par lot, chiffré au nombre de
#                         fichiers"). A Service node with NO offers key is the
#                         only honest shape: a price here would be invented.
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
    # ---------------------------------------------------------------------
    # Measured 2026-12-10: the three accessibility offers carry a full graph
    # (Organization/WebSite/WebPage/Breadcrumb) and NO Service node, so Google
    # had nothing tying "PDF accessibility screening" to OL on the pages that
    # sell it. Two of them are free and say so; the batch remediation quotes a
    # fixed price without printing a number, so it gets no Offer at all.
    "https://olcontrol.com/services/fix-pdf.html": {
        "kind": "free",
        "name": "Réparation du titre et de la langue d'un PDF",
        "serviceType": "Réparation des métadonnées PDF",
        "price": 0.0,
        "unit": None,
        "offer_name": "Un document, réparé dans le navigateur",
        "description": "Écrit le titre, la langue et l'affichage du titre dans un PDF sans que le fichier quitte l'ordinateur.",
    },
    "https://olcontrol.com/en/services/fix-pdf.html": {
        "kind": "free",
        "name": "PDF title and language repair",
        "serviceType": "PDF metadata repair",
        "price": 0.0,
        "unit": None,
        "offer_name": "One document, repaired in the browser",
        "description": "Writes the title, the language and the display-title flag into a PDF without the file leaving your computer.",
    },
    "https://olcontrol.com/services/a11y-screen.html": {
        "kind": "free",
        "name": "Contrôle d'accessibilité d'un PDF d'appel d'offres",
        "serviceType": "Contrôle d'accessibilité PDF",
        "price": 0.0,
        "unit": None,
        "offer_name": "Contrôle d'un document, en une réponse",
        "description": "Contrôle machine d'accessibilité d'un PDF d'appel d'offres : les défauts constatés, écrits, en une réponse. La correction est un travail distinct, à prix fixe.",
    },
    "https://olcontrol.com/en/services/a11y-screen.html": {
        "kind": "free",
        "name": "Tender PDF accessibility screening",
        "serviceType": "PDF accessibility screening",
        "price": 0.0,
        "unit": None,
        "offer_name": "One document, one reply",
        "description": "A machine accessibility screen of one tender PDF: the findings, in writing, in one reply. Remediation is a separate, fixed-price job.",
    },
    "https://olcontrol.com/services/a11y-remediate.html": {
        "kind": "quoted",
        "name": "Réparation des métadonnées PDF en lot",
        "serviceType": "Remédiation d'accessibilité PDF en lot",
        "description": "Réparation en lot du titre, de la langue et de l'affichage du titre d'un ensemble de PDF, au prix fixe chiffré selon le nombre de fichiers et de pages.",
    },
    "https://olcontrol.com/en/services/a11y-remediate.html": {
        "kind": "quoted",
        "name": "Bulk PDF metadata remediation",
        "serviceType": "Bulk PDF accessibility remediation",
        "description": "Batch repair of a set of PDFs' titles, languages and display-title flags, at a fixed price quoted on file and page count.",
    },
}


def variants_of(spec: dict) -> list[dict]:
    """A product is either one priced offer or a tiered list of them."""
    if spec.get("kind") == "quoted":
        return []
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
    space-grouped thousands separator ('1 450 $') the same way the audit does.
    A price of 0 is proved by the words gratuit/free, exactly as the audit reads it."""
    t = visible_text(html)
    if price == 0:
        return bool(re.search(r"\bgratuit|\bfree\b", t, re.I))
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
    node: dict = {
        "@type": "Service",
        "@id": svc_id,
        "name": spec["name"],
    }
    if spec.get("description"):
        node["description"] = spec["description"]
    node["serviceType"] = spec["serviceType"]
    node["provider"] = {"@id": ORG_ID}
    if vs:
        node["offers"] = ([offer_node(canon, v, svc_id, i + 1, True) for i, v in enumerate(vs)]
                          if many else offer_node(canon, vs[0], svc_id, 1, False))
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

        text = visible_text(html)
        kind = spec.get("kind", "priced")
        if kind == "free" and not re.search(r"\bgratuit|\bfree\b", text, re.I):
            failed.append(f"{rel}: kind=free but the page never says gratuit/free — refusing")
            continue
        if kind == "quoted" and not re.search(r"prix fixe|fixed price", text, re.I):
            failed.append(f"{rel}: kind=quoted but the page never says prix fixe/fixed price — refusing")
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
            what = f"price(s) {prices} printed" if prices else "no price printed (quoted only)"
            print(f"  ok     {rel}  {what}, block present")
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
