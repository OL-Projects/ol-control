#!/usr/bin/env python3
"""Enrich the site's Organization JSON-LD with the legal identity the site
already prints in every page footer.

Why: Google's Organization structured-data guide says the administrative
details are used "behind the scenes to disambiguate your organization", and
recommends name, alternateName, address, sameAs, logo, description. The site
published NEQ / GST / QST numbers and "Montréal" in its footers but none of it
was machine-readable, so a crawler could not tie olcontrol.com to a registered
Quebec entity.

Every value written here is copied from a string already visible on the site
(footer legal line, /contact.html identifier list). Nothing is invented:
no telephone, no street address, no social profile that does not resolve.

Also repairs Service.serviceType, which repeated "Prise de quantités" on the
estimate and audit offers -- markup that contradicted the visible page.

Idempotent: a second run changes no bytes.

  python3 tools/enrich-org-jsonld.py            # write
  python3 tools/enrich-org-jsonld.py --check    # exit 1 if anything would change
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent

ORG_ID = "https://olcontrol.com/#org"

# Sourced verbatim from the footer legal line printed on every page:
#   "© 2026 OL — Optimization and Logistics · NEQ 2270669312 ·
#    TPS 81902 9992 RT0001 · TVQ 4024451921 TQ0002"
# and from the identifier list on /contact.html.
ORG_EXTRA = {
    "legalName": "OL — Optimization and Logistics",
    "address": {
        "@type": "PostalAddress",
        "addressLocality": "Montréal",
        "addressRegion": "QC",
        "addressCountry": "CA",
    },
    "identifier": [
        {
            "@type": "PropertyValue",
            "propertyID": "NEQ",
            "name": "Registraire des entreprises du Québec",
            "value": "2270669312",
        },
        {
            "@type": "PropertyValue",
            "propertyID": "GST",
            "name": "Canada Revenue Agency",
            "value": "81902 9992 RT0001",
        },
        {
            "@type": "PropertyValue",
            "propertyID": "QST",
            "name": "Revenu Québec",
            "value": "4024451921 TQ0002",
        },
    ],
    # Verified 200 on 2026-12-10; see evidence identifier-verify.json.
    "sameAs": ["https://github.com/OL-Projects"],
    # Present on the homepage node; absent from the guide pages until
    # 2026-12-10, so the same @id carried two different shapes. Copied
    # verbatim from the homepage graph, not invented.
    "contactPoint": {
        "@type": "ContactPoint",
        "contactType": "customer support",
        "email": "support@olcontrol.com",
        "availableLanguage": ["fr", "en"],
    },
    "areaServed": [
        {"@type": "AdministrativeArea", "name": "Québec"},
        {"@type": "Country", "name": "Canada"},
    ],
    "knowsLanguage": ["fr-CA", "en-CA"],
    # One @id is one entity, so these two are held to the canonical values the
    # home page already published. Measured 2026-12-12: the same #org node
    # shipped in THREE shapes across the sitemap -- 12 specimen pages carried no
    # description and no image at all, and the 9 EN pages carried an English
    # description against the 44 French ones, so a crawler had three candidate
    # descriptions for one registered corporation. Copied verbatim from the
    # live home page; nothing invented.
    "description": "Prises de quantités, estimations et audits pour la construction, à Montréal.",
    "image": "https://olcontrol.com/assets/v2/brand/og-1200x630.png",
}

# Insert after this key so the graph keeps a stable, readable order.
ANCHOR = "url"

# Visible page label -> the serviceType that label actually describes.
SERVICE_TYPES = {
    # French
    "Micro-prise": "Prise de quantités",
    "Prise complète": "Prise de quantités",
    "Estimation standard": "Estimation de coûts de construction",
    "Audit technique": "Audit technique d'estimation",
    # English
    "Micro takeoff": "Quantity takeoff",
    "Complete takeoff": "Quantity takeoff",
    "Standard estimate": "Construction cost estimating",
    "Technical audit": "Estimate audit",
}

BLOCK_RE = re.compile(
    r'(?P<open><!-- ol:seo-jsonld:start -->\s*<script[^>]*type=["\']application/ld\+json["\'][^>]*>)'
    r'(?P<body>.*?)'
    r'(?P<close></script>\s*<!-- ol:seo-jsonld:end -->)',
    re.S | re.I,
)


def insert_after(node: dict, key: str, value, anchor: str = ANCHOR) -> dict:
    """Return a new dict with key/value placed after `anchor` if present."""
    if key in node:
        return node
    out = {}
    placed = False
    for k, v in node.items():
        out[k] = v
        if k == anchor and not placed:
            out[key] = value
            placed = True
    if not placed:
        out[key] = value
    return out


def enrich(graph: list) -> tuple[list, list[str]]:
    """Mutate node dicts in place; return the list of changes made."""
    changes = []

    def visit(node):
        if isinstance(node, list):
            for v in node:
                visit(v)
            return
        if not isinstance(node, dict):
            return
        if node.get("@type") == "Organization" and node.get("@id") == ORG_ID:
            # Adding a missing key is only half the job. A key that is PRESENT
            # with a different value is worse than absent: the same @id then
            # describes two different things on two pages. Normalise to the
            # canonical value and report the old one, so the diff is visible.
            for key, value in ORG_EXTRA.items():
                if key not in node:
                    new = insert_after(node, key, value)
                    node.clear()
                    node.update(new)
                    changes.append(f"Organization.{key} added")
                elif node[key] != value:
                    changes.append(
                        f"Organization.{key} {node[key]!r} -> canonical {value!r}")
                    node[key] = value
        if node.get("@type") == "Service":
            name = node.get("name")
            want = SERVICE_TYPES.get(name)
            if want and node.get("serviceType") != want:
                changes.append(
                    f"Service[{name}].serviceType {node.get('serviceType')!r} -> {want!r}"
                )
                node["serviceType"] = want
        for v in node.values():
            visit(v)

    visit(graph)
    return graph, changes


def process(text: str) -> tuple[str, list[str]]:
    m = BLOCK_RE.search(text)
    if not m:
        return text, []
    data = json.loads(m.group("body"))
    graph = data.get("@graph") if isinstance(data, dict) and "@graph" in data else None
    if graph is None:
        return text, ["no @graph"]
    _, changes = enrich(graph)
    if not changes:
        return text, []
    new_body = "\n" + json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    return text[: m.start("body")] + new_body + text[m.end("body"):], changes


def targets() -> list[Path]:
    out = []
    for p in sorted(SITE.rglob("*.html")):
        if ".git" in p.parts or ".github" in p.parts:
            continue
        if "ol:seo-jsonld:start" in p.read_text(encoding="utf-8"):
            out.append(p)
    return out


def main() -> int:
    # argparse, not `"--check" in sys.argv`: measured 2026-12-11T02:06Z, an
    # operator ran `enrich-org-jsonld.py --help` to read the usage and the script
    # WROTE both specimen pages, because any argv without "--check" is the write
    # path. Unknown arguments are now a usage error (exit 2), never a write.
    import argparse
    ap = argparse.ArgumentParser(
        description="Enrich the site's Organization JSON-LD with the legal identity it already prints.")
    ap.add_argument("--check", action="store_true",
                    help="exit 1 if anything would change; write nothing")
    check = ap.parse_args().check
    touched = 0
    all_changes = []
    for p in targets():
        rel = p.relative_to(SITE).as_posix()
        text = p.read_text(encoding="utf-8")
        new_text, changes = process(text)
        if not changes:
            print(f"  ok      {rel}")
            continue
        touched += 1
        all_changes.extend(f"{rel}: {c}" for c in changes)
        if check:
            print(f"  DRIFT   {rel}")
            for c in changes:
                print(f"            {c}")
            continue
        p.write_text(new_text, encoding="utf-8")
        print(f"  edited  {rel}  ({len(changes)} change(s))")
        # read-back: prove the change landed in the file, not just in memory
        again = p.read_text(encoding="utf-8")
        m = BLOCK_RE.search(again)
        reparsed = json.loads(m.group("body"))
        org = [n for n in reparsed["@graph"]
               if n.get("@type") == "Organization" and n.get("@id") == ORG_ID][0]
        missing = [k for k in ORG_EXTRA if k not in org]
        assert not missing, f"{rel}: read-back lost {missing}"
        # read-back of the VALUE, not just the key: a present-but-wrong value is
        # the defect this pass exists to remove.
        wrong = [k for k in ORG_EXTRA if org.get(k) != ORG_EXTRA[k]]
        assert not wrong, f"{rel}: read-back value drift on {wrong}"

    print(f"\n{touched} file(s) {'would change' if check else 'changed'}")
    for c in all_changes:
        print("  " + c)
    return 1 if check and touched else 0


if __name__ == "__main__":
    raise SystemExit(main())
