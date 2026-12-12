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
  6. no page carries an unlabelled second copy of the site's own entity: an
     Organization or WebSite node with no @id cannot be merged with
     https://olcontrol.com/#org, so every check above is blind to it;
  7. validator.schema.org -- Google's own schema tool -- reports zero errors.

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
                "contactPoint", "areaServed", "knowsLanguage", "legalName",
                "description", "image")

# A price can be printed number-first ("250 $ CA", the French convention) or
# currency-first ("CA$250", "$290", the English one). Both are checked.
def printed_price_re(price: float) -> re.Pattern:
    alts = [re.escape(s) for s in price_strings(price)]
    num = "(?:" + "|".join(alts) + ")"
    return re.compile(r"(?:CA)?\$\s*" + num + r"(?![\d,])|" + num + r"\s*(?:CA)?\$", re.I)


# Page types that are WebPage subtypes and therefore satisfy the WebPage check.
PAGE_TYPES = {"WebPage", "ContactPage", "AboutPage", "CollectionPage",
              "ItemPage", "ProfilePage", "FAQPage", "CheckoutPage", "QAPage"}

# Absence is not compliance. Measured 2026-12-11 07:1x on the live bytes: the two
# home pages print three price cards each and carried zero Service nodes, and the
# two /services/ indexes printed a 14-entry catalogue and carried zero ItemList --
# and this audit printed `failing=0`. It only checked the markup that happened to
# be there, so the one thing a crawler needs (a priced product on the page that
# sells it) could disappear entirely without a single row going red. Same defect
# class as the perf gate that skipped 6 of 20 INP rows and still said PASS
# (78f30d6). These two sets make the absence a failure.
REQUIRE_PRICED_CATALOG = {
    "/": "prints three price cards (h3 + .price)",
    "/en/": "prints three price cards (h3 + .price)",
}
REQUIRE_ITEM_LIST = {
    "/services/": "prints the 14-entry division catalogue",
    "/en/services/": "prints the 14-entry division catalogue",
}
MIN_CATALOG_OFFERS = 2
MIN_ITEM_LIST_ENTRIES = 2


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


# An unlabelled copy of an entity the page already declares is invisible to every
# check above, by construction: `collect_ids` counts only nodes that carry an @id
# (a node without one is neither a definition nor a reference), `refs` collects
# only one-key {"@id"} objects, and the Organization requirement reads top-level
# @graph entries only. Measured 2026-12-12 (site-0270) on
# /en/specimens/ev-charger-takeoff-1000273230.html: alongside the canonical
# #org node the page shipped THREE more copies of the same entity --
# Article.author, Article.publisher and a WebSite at Article.isPartOf -- each a
# bare {name, url} with no @id, so a consumer cannot merge them with
# https://olcontrol.com/#org, while the gate printed failing=0. The set-level
# entity-consistency check could not see them either: it compares the nodes it
# can find BY @id. One @id is one entity; a copy with no @id is a second entity.
SELF_ENTITY_TYPES = ("Organization", "WebSite")


def entity_copies(graphs: list, org_name: str) -> list[tuple[str, str]]:
    """Own-entity Organization/WebSite nodes that carry no @id.

    A node is "the site's own entity" when it names the organization or points at
    the site root. Third-party Organizations (a supplier in a dataset, a public
    body) are left alone: they are not copies of #org and a gate that flagged
    them would be a gate somebody switches off.
    """
    roots = {BASE, BASE + "/"}
    out: list[tuple[str, str]] = []

    def walk(x, path: str) -> None:
        if isinstance(x, dict):
            t = x.get("@type")
            tl = [t] if isinstance(t, str) else (t if isinstance(t, list) else [])
            if any(tt in SELF_ENTITY_TYPES for tt in tl) and "@id" not in x:
                if x.get("name") == org_name or x.get("url") in roots:
                    out.append((path, "/".join(str(v) for v in tl)))
            for k, v in x.items():
                walk(v, f"{path}.{k}")
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")

    for i, g in enumerate(graphs):
        walk(g, f"block{i}")
    return out


def visible_text(html: str) -> str:
    s = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = (s.replace("&nbsp;", " ").replace("&#160;", " ")
          .replace("\u00a0", " ").replace("\u202f", " "))
    return re.sub(r"\s+", " ", s)


def price_strings(price: float) -> list[str]:
    """Every way the site prints the same number. Measured 2026-12-11: the audit
    flagged /en/ (price 1450, printed "$1,450") and /partners/ (price 1087.5,
    printed "1 087,50 $") as "not printed" when both were printed — the checker
    only knew "1450"/"1 450" and "1087,50". A checker that cannot read the
    page's own convention is a false positive, and false positives get gates
    switched off."""
    out = set()
    if price == int(price):
        whole = str(int(price))
        out.add(whole)
        grouped = f"{int(price):,}"
        out.add(grouped)
        out.add(grouped.replace(",", " "))
        out.add(grouped.replace(",", "."))
    else:
        plain = f"{price:.2f}"
        grouped = f"{price:,.2f}"              # 1,087.50
        out.add(plain)                          # 1087.50
        out.add(plain.replace(".", ","))        # 1087,50
        out.add(grouped)                        # 1,087.50
        out.add(grouped.replace(".", ","))      # 1,087,50
        out.add(grouped.replace(",", " "))      # 1 087.50
        out.add(grouped.replace(",", " ").replace(".", ","))  # 1 087,50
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
    row["org_node"] = org
    if not org:
        bad(f"no Organization node with @id {ORG_ID}")
    else:
        for k in ORG_REQUIRED:
            if not org.get(k):
                bad(f"Organization lacks {k}")
        idents = {i.get("propertyID") for i in org.get("identifier") or [] if isinstance(i, dict)}
        row["org_identifiers"] = sorted(x for x in idents if x)

    # one @id is one entity -- a copy with no @id is a second entity. This runs on
    # every page, whether or not the canonical #org node is present, because the
    # defect is the *copy*, not the absence.
    copies = entity_copies(graphs, (org or {}).get("name") or "OL")
    row["entity_copies"] = len(copies)
    if copies:
        shown = ", ".join(f"{p} ({t}, no @id)" for p, t in copies[:4])
        bad(f"{len(copies)} unlabelled cop{'y' if len(copies) == 1 else 'ies'} of the "
            f"site's own entity: {shown} — restate as {{\"@id\": \"{ORG_ID}\"}}")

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
        # `prov`, not `p`: `p` is this page's sitemap path, and reusing it here
        # turned the coverage requirement below into `TypeError: unhashable dict`
        # (measured 2026-12-11 07:2x) -- a checker that crashes is a failure.
        prov = s.get("provider")
        if not (isinstance(prov, dict) and prov.get("@id") == ORG_ID):
            bad(f"Service {s.get('@id')} has no provider @id {ORG_ID}")
    row["services"] = len(services)

    # structured-data prices must be printed on the page. Measured 2026-12-11:
    # the first pass only looked at `offers` keys and therefore never saw the
    # offers nested under hasOfferCatalog on the home pages. Collect every Offer
    # node anywhere in the graph, whatever shape it arrived in.
    text = visible_text(html)
    prices = []
    all_offers: list = []

    def find_offers(x) -> None:
        if isinstance(x, dict):
            if x.get("@type") == "Offer":
                all_offers.append(x)
            else:
                for v in x.values():
                    find_offers(v)
        elif isinstance(x, list):
            for v in x:
                find_offers(v)

    for g in graphs:
        find_offers(g)
    for o in all_offers:
        if "price" not in o:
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

    # An OfferCatalog is a claim to sell a set of things at those prices; one
    # offer is not a catalogue, and an offer without a name or currency is a
    # number with no product attached.
    for n in nodes:
        if not isinstance(n, dict) or not isinstance(n.get("hasOfferCatalog"), dict):
            continue
        cat = n["hasOfferCatalog"]
        items = cat.get("itemListElement") or []
        if len(items) < 2:
            bad(f"OfferCatalog {cat.get('@id') or n.get('@id')} has {len(items)} offers")
        for o in items:
            if not isinstance(o, dict):
                bad("OfferCatalog contains a non-object offer")
                continue
            if not o.get("name"):
                bad("OfferCatalog offer has no name")
            if o.get("priceCurrency") != "CAD":
                bad(f"OfferCatalog offer {o.get('name')!r} currency {o.get('priceCurrency')!r}")
    row["offer_catalog_offers"] = sum(
        len((n.get("hasOfferCatalog") or {}).get("itemListElement") or [])
        for n in nodes if isinstance(n, dict))

    # An ItemList of the site's own pages must list pages this page really links
    # to: a list of URLs the visitor cannot reach from here is markup that
    # describes a different page.
    body_hrefs = set(re.findall(r'href="([^"]+)"', html))
    for n in nodes:
        if not isinstance(n, dict) or n.get("@type") != "ItemList":
            continue
        urls = []
        for it in n.get("itemListElement") or []:
            item = it.get("item") if isinstance(it, dict) else None
            u = item.get("@id") if isinstance(item, dict) else item
            if isinstance(u, str):
                urls.append(u)
        unlinked = [u for u in urls
                    if u.startswith(BASE)
                    and u.replace(BASE, "") not in body_hrefs
                    and u not in body_hrefs
                    and u.rstrip("/").replace(BASE, "").lstrip("/") + "/" not in body_hrefs]
        if unlinked:
            bad(f"ItemList {n.get('@id')} lists {len(unlinked)} URL(s) this page does not link: {unlinked[:3]}")
        if urls and n.get("numberOfItems") not in (None, len(urls)):
            bad(f"ItemList numberOfItems {n.get('numberOfItems')} != {len(urls)} entries")
    row["item_list_entries"] = sum(
        len(n.get("itemListElement") or []) for n in nodes
        if isinstance(n, dict) and n.get("@type") == "ItemList")

    # The coverage requirements. These pages sell something the markup did not
    # describe on the live site; a page that prints prices and carries no priced
    # OfferCatalog is invisible to a crawler as a product, and a catalogue index
    # with no ItemList gives Google no list to index.
    if p in REQUIRE_PRICED_CATALOG:
        catalogs = [n for n in nodes if isinstance(n, dict)
                    and isinstance(n.get("hasOfferCatalog"), dict)]
        priced = sum(len((n["hasOfferCatalog"].get("itemListElement") or []))
                     for n in catalogs)
        row["required_catalog"] = True
        if priced < MIN_CATALOG_OFFERS:
            bad(f"{REQUIRE_PRICED_CATALOG[p]} but the page carries {len(catalogs)} "
                f"OfferCatalog(s) with {priced} named offer(s) (need >= {MIN_CATALOG_OFFERS})")
    if p in REQUIRE_ITEM_LIST:
        ilists = [n for n in nodes if isinstance(n, dict) and n.get("@type") == "ItemList"]
        entries = sum(len(n.get("itemListElement") or []) for n in ilists)
        row["required_item_list"] = True
        if entries < MIN_ITEM_LIST_ENTRIES:
            bad(f"{REQUIRE_ITEM_LIST[p]} but the page carries {len(ilists)} "
                f"ItemList(s) with {entries} entrie(s) (need >= {MIN_ITEM_LIST_ENTRIES})")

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


def selftest() -> int:
    """Negative controls for entity_copies: the check must fire on a copy and stay
    silent on a reference, on a correct definition, and on a third-party org.
    A check that cannot be shown to fail is not a check (measured 2026-12-12:
    the previous generation of this audit printed failing=0 on a page carrying
    three extra Organization nodes)."""
    ok_ref = {"@graph": [
        {"@type": "Organization", "@id": ORG_ID, "name": "OL", "url": BASE + "/"},
        {"@type": "Article", "@id": "#a", "author": {"@id": ORG_ID},
         "publisher": {"@id": ORG_ID}, "isPartOf": {"@id": BASE + "/#site"}},
    ]}
    copy_author = {"@graph": [
        {"@type": "Organization", "@id": ORG_ID, "name": "OL", "url": BASE + "/"},
        {"@type": "Article", "@id": "#a",
         "author": {"@type": "Organization", "name": "OL", "url": BASE + "/"}},
    ]}
    copy_site = {"@graph": [
        {"@type": "Organization", "@id": ORG_ID, "name": "OL", "url": BASE + "/"},
        {"@type": "Article", "@id": "#a",
         "isPartOf": {"@type": "WebSite", "name": "OL", "url": BASE + "/"}},
    ]}
    third_party = {"@graph": [
        {"@type": "Organization", "@id": ORG_ID, "name": "OL", "url": BASE + "/"},
        {"@type": "Dataset", "@id": "#d",
         "provider": {"@type": "Organization", "name": "Hydro-Québec",
                      "url": "https://www.hydroquebec.com/"}},
    ]}
    cases = [
        ("reference to #org is not a copy", ok_ref, 0),
        ("inline Organization in Article.author is a copy", copy_author, 1),
        ("inline WebSite in Article.isPartOf is a copy", copy_site, 1),
        ("a third-party Organization is not a copy of #org", third_party, 0),
    ]
    fails = 0
    for name, g, want in cases:
        got = entity_copies([g], "OL")
        good = len(got) == want
        fails += 0 if good else 1
        print(f"  {'PASS' if good else 'FAIL'}  {name}: expected {want}, got {len(got)}"
              + ("" if good else f" {got}"))
    print(f"selftest: {len(cases) - fails}/{len(cases)} PASS")
    return 1 if fails else 0


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return selftest()
    live = "--live" in argv
    use_validator = "--no-validator" not in argv
    require_validator = "--require-validator" in argv
    out_path = None
    if "--out" in argv:
        out_path = Path(argv[argv.index("--out") + 1])

    getter = fetch_live if live else (lambda p: (200, path_to_file(p).read_text(encoding="utf-8")))
    paths = sitemap_paths()
    rows = [check_page(p, getter, use_validator, require_validator) for p in paths]

    # A required route that vanished from the sitemap must fail loudly, not quietly
    # stop being checked: renaming /services/ is a legitimate change, but it cannot
    # be the way the requirement disappears.
    required = list(REQUIRE_PRICED_CATALOG) + list(REQUIRE_ITEM_LIST)
    missing = [p for p in required if p not in paths]
    if missing:
        rows.append({"path": "(coverage)", "fails": [
            f"required route(s) absent from sitemap.xml, so nothing checked them: {missing}"]})

    failing = [r for r in rows if r["fails"]]

    # One @id is one entity. Measured 2026-12-12: the #org node shipped in three
    # shapes across the 65 sitemap URLs (12 pages without description/image, 9 EN
    # pages with an English description against 44 French), and every per-page
    # check above passed, because each page was only ever compared with itself.
    # A per-page check cannot see a contradiction BETWEEN pages, so this one runs
    # over the set: every page's #org node must be byte-identical once sorted.
    variants = {}
    for r in rows:
        node = r.get("org_node")
        if not isinstance(node, dict):
            continue
        key = json.dumps(node, sort_keys=True, ensure_ascii=False)
        variants.setdefault(key, []).append(r["path"])
    if len(variants) > 1:
        # `checked`, not len(rows): rows also carries a synthetic (coverage) row,
        # and a gate that misstates its own population is a gate people distrust.
        checked = sum(len(v) for v in variants.values())
        ranked = sorted(variants.items(), key=lambda kv: -len(kv[1]))
        canon = json.loads(ranked[0][0])
        detail = []
        for key, paths in ranked:
            node = json.loads(key)
            diff = sorted(f for f in set(canon) | set(node) if canon.get(f) != node.get(f))
            detail.append(f"{len(paths)} page(s) eg {paths[0]}: differing {diff}")
        failing.append({"path": "(entity-consistency)", "fails": [
            f"Organization {ORG_ID} appears in {len(variants)} different shapes across "
            f"{checked} pages that carry it; one @id must name one entity"] + detail})

    unavailable = [r for r in rows if r.get("validator") == "unavailable"]
    total_blocks = sum(r.get("blocks") or 0 for r in rows)
    with_service = sum(1 for r in rows if r.get("service_prices"))
    total_services = sum(r.get("services") or 0 for r in rows)
    total_catalog_offers = sum(r.get("offer_catalog_offers") or 0 for r in rows)
    total_item_list = sum(r.get("item_list_entries") or 0 for r in rows)
    print(f"mode={'live' if live else 'local'} urls={len(rows)} blocks={total_blocks} "
          f"service_pages={with_service} service_nodes={total_services} "
          f"catalog_offers={total_catalog_offers} item_list_entries={total_item_list} "
          f"failing={len(failing)} "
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
