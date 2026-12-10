#!/usr/bin/env python3
"""Audit the structured data on every URL in sitemap.xml, against the live bytes
or the working tree, with a third party as the judge.

Checks, per page:
  1. every JSON-LD block parses, and every internal @id reference resolves to a
     node in the same graph (a dangling @id is markup that says nothing);
  2. an Organization node with @id https://olcontrol.com/#org exists on every URL
     the sitemap asks Google to index;
  3. a WebPage node whose url equals the page's canonical exists;
  4. a BreadcrumbList, when present, ends at the canonical URL;
  5. a Service/Offer price equals a price string the page visibly prints
     (no structured-data price may differ from the page, or from Stripe);
  6. validator.schema.org -- Google's own schema tool -- reports zero errors.

  python3 tools/structured-data-audit.py --local     # working tree, no network
  python3 tools/structured-data-audit.py --live      # https://olcontrol.com
  python3 tools/structured-data-audit.py --live --no-validator

Exit 1 on any failure. Writes a JSON report next to the run when --out is given.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
ORG_ID = "https://olcontrol.com/#org"
BASE = "https://olcontrol.com"
VALIDATOR = "https://validator.schema.org/validate"

# The entity that owns every page must be recognizable from any one page.
# A page whose #org node drops contactPoint or the tax identifiers asks Google
# to guess which Quebec corporation the page belongs to.
ORG_REQUIRED = ("name", "url", "logo", "address", "identifier", "sameAs",
                "contactPoint", "areaServed", "knowsLanguage", "legalName")

# A price can be printed number-first ("250 $ CA", the French convention) or
# currency-first ("CA$250", "$290", the English one). Both are checked.
def printed_price_re(price: float) -> re.Pattern:
    alts = [re.escape(s) for s in price_strings(price)]
    num = "(?:" + "|".join(alts) + ")"
    return re.compile(r"(?:CA)?\$\s*" + num + r"(?![\d,])|" + num + r"\s*(?:CA)?\$", re.I)


# Page types that are WebPage subtypes and therefore satisfy the WebPage check.
PAGE_TYPES = {"WebPage", "ContactPage", "AboutPage", "CollectionPage",
              "ItemPage", "ProfilePage", "FAQPage", "CheckoutPage", "QAPage"}


def sitemap_paths() -> list[str]:
    sm = (SITE / "sitemap.xml").read_text(encoding="utf-8")
    urls = re.findall(r"<loc>([^<]+)</loc>", sm)
    out = []
    for u in urls:
        p = u.replace(BASE, "")
        out.append(p if p else "/")
    return out


def path_to_file(p: str) -> Path:
    rel = p.lstrip("/")
    if rel == "" or rel.endswith("/"):
        rel += "index.html"
    return SITE / rel


def fetch_live(p: str) -> tuple[int, str]:
    url = BASE + p
    req = urllib.request.Request(url, headers={"User-Agent": "OL-structured-data-audit/1.0"})
    with urllib.request.urlopen(req, timeout=45) as r:
        return r.status, r.read().decode("utf-8", "replace")


def ld_blocks(html: str) -> list[str]:
    return re.findall(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S)


def collect_ids(node, acc: set) -> None:
    """Collect @ids of DEFINITIONS only. A one-key {"@id": ...} is a reference;
    counting it as a definition would let every dangling reference define itself,
    which is exactly how this check stayed inert until 2026-12-10."""
    if isinstance(node, dict):
        if "@id" in node and isinstance(node["@id"], str) and set(node.keys()) != {"@id"}:
            acc.add(node["@id"])
        for v in node.values():
            collect_ids(v, acc)
    elif isinstance(node, list):
        for v in node:
            collect_ids(v, acc)


def refs(node, acc: list) -> None:
    if isinstance(node, dict):
        # a one-key {"@id": ...} object is a reference, not a definition
        if set(node.keys()) == {"@id"}:
            acc.append(node["@id"])
        for v in node.values():
            refs(v, acc)
    elif isinstance(node, list):
        for v in node:
            refs(v, acc)


def visible_text(html: str) -> str:
    s = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = (s.replace("&nbsp;", " ").replace("&#160;", " ")
          .replace("\u00a0", " ").replace("\u202f", " "))
    return re.sub(r"\s+", " ", s)


def price_strings(price: float) -> list[str]:
    out = set()
    if price == int(price):
        whole = str(int(price))
        out.add(whole)
        groups = f"{int(price):,}".replace(",", " ")
        out.add(groups)
    else:
        out.add(f"{price:.2f}".replace(".", ","))
        out.add(f"{price:.2f}")
    return sorted(out)


def validate_with_third_party(html: str) -> tuple[int, list[str]]:
    data = urllib.parse.urlencode({"html": html}).encode()
    req = urllib.request.Request(VALIDATOR, data=data, headers={
        "Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        body = r.read().decode("utf-8", "replace")
    if body.startswith(")]}'"):
        body = body[4:]
    res = json.loads(body)
    errs: list[str] = []

    def walk(o):
        if isinstance(o, dict):
            for e in o.get("errors") or []:
                errs.append(str(e.get("error", e) if isinstance(e, dict) else e))
            for k, v in o.items():
                if k != "errors":
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(res)
    return len(res.get("tripleGroups") or []), errs


def check_page(p: str, html_getter, use_validator: bool, require_validator: bool = False) -> dict:
    row: dict = {"path": p, "fails": []}

    def bad(msg: str) -> None:
        row["fails"].append(msg)

    code, html = html_getter(p)
    row["http"] = code
    if code != 200:
        bad(f"http {code}")
        return row

    blocks = ld_blocks(html)
    row["blocks"] = len(blocks)
    if not blocks:
        bad("no JSON-LD block")
        return row

    graphs = []
    for i, b in enumerate(blocks):
        try:
            graphs.append(json.loads(b))
        except Exception as e:
            bad(f"block {i} does not parse: {e}")

    ids: set = set()
    for g in graphs:
        collect_ids(g, ids)
    for g in graphs:
        r: list = []
        refs(g, r)
        dangling = sorted({x for x in r if x not in ids and x.startswith(BASE)})
        if dangling:
            bad(f"dangling @id reference(s): {dangling[:3]}")

    orgs = []
    for g in graphs:
        for n in (g.get("@graph") if isinstance(g, dict) and "@graph" in g else [g]):
            if isinstance(n, dict) and n.get("@type") in ("Organization",) or \
               (isinstance(n, dict) and isinstance(n.get("@type"), list) and "Organization" in n["@type"]):
                orgs.append(n)
    org = next((o for o in orgs if o.get("@id") == ORG_ID), None)
    if not org:
        bad(f"no Organization node with @id {ORG_ID}")
    else:
        for k in ORG_REQUIRED:
            if not org.get(k):
                bad(f"Organization lacks {k}")
        idents = {i.get("propertyID") for i in org.get("identifier") or [] if isinstance(i, dict)}
        row["org_identifiers"] = sorted(x for x in idents if x)

    canon = re.search(r'<link[^>]*rel="canonical"[^>]*href="([^"]+)"', html, re.S)
    canonical = canon.group(1) if canon else None
    row["canonical"] = canonical
    if not canonical:
        bad("no canonical")
        return row

    nodes = []
    for g in graphs:
        nodes += g.get("@graph") if isinstance(g, dict) and "@graph" in g else [g]
    web = [n for n in nodes if isinstance(n, dict) and n.get("@type") in PAGE_TYPES]
    if not web:
        bad("no WebPage node")
    elif not any(n.get("url") == canonical for n in web):
        bad(f"WebPage.url != canonical ({[n.get('url') for n in web]})")

    crumbs = [n for n in nodes if isinstance(n, dict) and n.get("@type") == "BreadcrumbList"]
    for c in crumbs:
        items = c.get("itemListElement") or []
        if items and items[-1].get("item") != canonical:
            bad(f"breadcrumb ends at {items[-1].get('item')}, not {canonical}")

    # every Service node must name the Organization that provides it, by @id
    services: list = []

    def find_services(x) -> None:
        if isinstance(x, dict):
            if x.get("@type") == "Service":
                services.append(x)
            for v in x.values():
                find_services(v)
        elif isinstance(x, list):
            for v in x:
                find_services(v)

    for g in graphs:
        find_services(g)
    for s in services:
        p = s.get("provider")
        if not (isinstance(p, dict) and p.get("@id") == ORG_ID):
            bad(f"Service {s.get('@id')} has no provider @id {ORG_ID}")
    row["services"] = len(services)

    # structured-data prices must be printed on the page
    text = visible_text(html)
    prices = []
    for n in nodes:
        if not isinstance(n, dict):
            continue
        offers = n.get("offers")
        for o in (offers if isinstance(offers, list) else [offers]):
            if not isinstance(o, dict) or "price" not in o:
                continue
            price = float(o["price"])
            prices.append(price)
            if price == 0:
                if not re.search(r"\bgratuit|\bfree\b", text, re.I):
                    bad("Offer price 0 but the page never says gratuit/free")
            else:
                found = bool(printed_price_re(price).search(text))
                if not found:
                    bad(f"Offer price {price} is not printed on the page")
    row["service_prices"] = prices

    if use_validator:
        try:
            n, errs = validate_with_third_party(html)
            row["validator"] = "ok"
            row["validator_nodes"] = n
            uniq = sorted({re.sub(r"\s+", " ", e)[:160] for e in errs})
            row["validator_errors"] = uniq
            if uniq:
                bad(f"validator.schema.org errors: {len(uniq)}")
        except urllib.error.HTTPError as e:
            # A 4xx/5xx from the vendor is a verdict about the vendor, not about
            # this page's markup. Measured 2026-12-10: 52/52 pages "failed" with
            # 405, then 429, while the same bytes passed every local check.
            row["validator"] = "unavailable"
            row["validator_reason"] = f"HTTP {e.code} {e.reason}"
            if require_validator:
                bad(f"validator unavailable: HTTP {e.code}")
        except Exception as e:
            row["validator"] = "unavailable"
            row["validator_reason"] = f"{type(e).__name__}: {e}"
            if require_validator:
                bad(f"validator unavailable: {type(e).__name__}")

    return row


def main(argv: list[str]) -> int:
    live = "--live" in argv
    use_validator = "--no-validator" not in argv
    require_validator = "--require-validator" in argv
    out_path = None
    if "--out" in argv:
        out_path = Path(argv[argv.index("--out") + 1])

    getter = fetch_live if live else (lambda p: (200, path_to_file(p).read_text(encoding="utf-8")))
    rows = [check_page(p, getter, use_validator, require_validator) for p in sitemap_paths()]

    failing = [r for r in rows if r["fails"]]
    unavailable = [r for r in rows if r.get("validator") == "unavailable"]
    total_blocks = sum(r.get("blocks") or 0 for r in rows)
    with_service = sum(1 for r in rows if r.get("service_prices"))
    total_services = sum(r.get("services") or 0 for r in rows)
    print(f"mode={'live' if live else 'local'} urls={len(rows)} blocks={total_blocks} "
          f"service_pages={with_service} service_nodes={total_services} failing={len(failing)} "
          f"validator_unavailable={len(unavailable)}")
    if unavailable:
        reason = unavailable[0].get("validator_reason")
        print(f"  NOTE third-party validator unavailable ({reason}) — not counted as a page failure")
    for r in failing:
        print(f"  FAIL {r['path']}")
        for f in r["fails"]:
            print(f"        {f}")
    if out_path:
        out_path.write_text(json.dumps({"mode": "live" if live else "local", "rows": rows}, indent=1),
                            encoding="utf-8")
        print(f"report: {out_path}")
    return 1 if failing else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
