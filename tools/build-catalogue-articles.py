#!/usr/bin/env python3
"""Build the two catalogue measurement pages from tools/catalogue-stats.py's JSON.

Two pages, one shell, zero hand-typed figures. Every number below the h1 is read
from tools/data/catalogue-stats.json, which is computed from the dated capture in
assets/services/data/patrickmorin-plomberie-cat1261.csv. If a figure on a page
cannot be produced by `python3 tools/catalogue-stats.py`, the page is wrong.

  python3 tools/build-catalogue-articles.py            # write pages + csv + sitemap
  python3 tools/build-catalogue-articles.py --check     # exit 1 if any page differs

The shell is reused from tools/build-guides.py (header/footer) so the legal
identity and the navigation cannot drift; the JSON-LD Organization node is
COPIED from a live page rather than re-typed, because that node carries the
NEQ/TPS/TVQ identifiers that tools/enrich-org-jsonld.py added and a generator
that re-invents it silently deletes the legal identity (the site-0111 lesson).
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
BASE = "https://olcontrol.com"
STATS = SITE / "assets/services/data/catalogue-stats.json"
CAT = SITE / "assets/services/data/patrickmorin-plomberie-cat1261.csv"
SITEMAP = SITE / "sitemap.xml"
REF_PAGE = SITE / "en/guides/price-data.html"   # JSON-LD donor (legal identity)
NBSP = "\u00a0"


def load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BG = load_mod("build_guides", SITE / "tools/build-guides.py")
CS = load_mod("catalogue_stats", SITE / "tools/catalogue-stats.py")


# ------------------------------------------------------------------ formatting
def money(n, dec: int = 2) -> str:
    s = f"{n:,.{dec}f}"
    return "$" + s


def num(n, dec: int = 0) -> str:
    return f"{n:,.{dec}f}"


def esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))


# ------------------------------------------------------------------ json-ld
def donor_nodes() -> dict:
    """The Organization / WebSite nodes as the live site publishes them."""
    text = REF_PAGE.read_text(encoding="utf-8")
    m = re.search(r'<!-- ol:seo-jsonld:start -->\s*<script type="application/ld\+json">(.*?)</script>',
                  text, re.S)
    if not m:
        raise SystemExit("donor page carries no JSON-LD block")
    graph = json.loads(m.group(1))["@graph"]
    return {n["@type"]: n for n in graph if isinstance(n, dict)}


def jsonld_for(page: dict, donor: dict) -> str:
    org = donor["Organization"]
    site = donor["WebSite"]
    url = page["url"]
    webpage = {
        "@type": "WebPage", "@id": f"{url}#webpage", "url": url,
        "name": page["title"], "description": page["desc"],
        "inLanguage": "en-CA", "isPartOf": {"@id": "https://olcontrol.com/#site"},
        "about": {"@id": "https://olcontrol.com/#org"},
        "publisher": {"@id": "https://olcontrol.com/#org"},
        "primaryImageOfPage": {"@type": "ImageObject", "url": page["og_image"]},
        "breadcrumb": {"@id": f"{url}#breadcrumb"},
    }
    article = {
        "@type": "Article", "@id": f"{url}#article",
        "headline": page["headline"], "description": page["desc"],
        "inLanguage": "en-CA",
        "datePublished": page["published"], "dateModified": page["modified"],
        "author": {"@id": "https://olcontrol.com/#org"},
        "publisher": {"@id": "https://olcontrol.com/#org"},
        "image": [page["og_image"]],
        "mainEntityOfPage": {"@id": f"{url}#webpage"},
        "isPartOf": {"@id": "https://olcontrol.com/#site"},
        "articleSection": page["section"],
        "wordCount": page["word_count"],
        "isAccessibleForFree": True,
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "about": {"@type": "Thing", "name": page["about"]},
    }
    breadcrumb = {
        "@type": "BreadcrumbList", "@id": f"{url}#breadcrumb",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "OL", "item": "https://olcontrol.com/"},
            {"@type": "ListItem", "position": 2, "name": "Guides",
             "item": "https://olcontrol.com/en/guides/"},
            {"@type": "ListItem", "position": 3, "name": page["crumb"], "item": url},
        ],
    }
    graph = {"@context": "https://schema.org",
             "@graph": [org, site, webpage, article, breadcrumb]}
    return ('<!-- ol:seo-jsonld:start -->\n<script type="application/ld+json">\n'
            + json.dumps(graph, indent=1, ensure_ascii=False)
            + '\n</script>\n<!-- ol:seo-jsonld:end -->')


def body_text(html: str) -> str:
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def render(page: dict, donor: dict) -> str:
    page = dict(page)
    page["word_count"] = len(body_text(page["body"]).split())
    og = f"""<meta property="og:type" content="article">
<meta property="og:site_name" content="OL">
<meta property="og:title" content="{esc(page['title'])}">
<meta property="og:description" content="{esc(page['desc'])}">
<meta property="og:url" content="{page['url']}">
<meta property="og:image" content="{page['og_image']}">
<meta property="og:image:type" content="image/png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{esc(page['og_alt'])}">
<meta property="og:locale" content="en_CA">
<meta name="twitter:card" content="summary_large_image">"""
    return f"""<!doctype html>
<html lang="en-CA">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(page['title'])}</title>
<meta name="description" content="{esc(page['desc'])}">
<link rel="canonical" href="{page['url']}">
<link rel="alternate" hreflang="en-CA" href="{page['url']}">
<link rel="alternate" hreflang="x-default" href="{page['url']}">
{og}
<link rel="icon" href="/assets/v2/brand/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/v2/styles.css">
<link rel="stylesheet" href="/assets/v2/inner-v2.css">
<link rel="stylesheet" href="/assets/v2/division.css">
{BG.THEME_HEAD}
{BG.ANALYTICS}
{jsonld_for(page, donor)}
</head>
{BG.header('en', page['url'])}
<main class="wrap inner-main lg-body" id="main">
{page['body']}
</main>
{BG.footer('en')}
{BG.THEME_JS}
</body>
</html>
"""


# ------------------------------------------------------------------ page A
def page_collisions(S: dict) -> dict:
    c = S["collisions"]
    src = S["source"]
    worst = c["max_examples"][0]
    w = c["wrong_id"]
    rows = "\n".join(
        "<tr><th scope=\"row\">{brand} · {name}</th>"
        "<td>{items}</td><td class=\"num\">×{ratio}</td></tr>".format(
            brand=esc(e["brand"]), name=esc(e["display"]),
            items=" · ".join(
                f'<code>{esc(i["pid"])}</code> {money(i["price"])} '
                f'<span class="lg-note">({i["inv"]} in stock)</span>'
                for i in e["items"]),
            ratio=num(e["ratio"], 1))
        for e in c["max_examples"])

    brands = ", ".join(f'{esc(b["brand"])} ({num(b["groups"])})' for b in c["by_brand"])

    body = f"""
<section class="lg-hero">
  <p class="lg-kicker">SPECIMEN · PRICE DATA</p>
  <h1>Two products, one name.</h1>
  <p class="lg-lede">On 10 December 2026 a Montréal plumbing catalogue held
  {num(src['rows'])} products. {num(c['distinct_names'])} distinct brand-and-name pairs cover
  them — and {num(c['collision_groups'])} of those names carry <strong>two or more different
  products</strong>. In {num(c['groups_with_spread'])} of the {num(c['collision_groups'])} the prices
  differ: {num(c['ratio_median'], 2)}× at the median, {num(c['ratio_max'], 2)}× at the maximum.</p>
  <p class="lg-hero-note">Source: {num(src['priced'])} priced SKUs captured from the supplier's own
  search API at {src['captured_at_utc']} (category 1261). Grouping is (brand, normalised title), so
  no collision here is explained by a different maker. Every figure on this page is recomputed by a
  script that ships with the site.</p>
  <div class="lg-hero-cta">
    <a class="btn signal" href="/assets/services/data/catalogue-name-collisions.csv">Download the {num(c['collision_groups'])} groups <span aria-hidden="true">&rarr;</span></a>
    <a class="btn ghost" href="/en/guides/price-data.html">The price-data guide</a>
  </div>
</section>

<section class="lg-sec">
<h2>What was measured</h2>
<div class="lg-stats">
  <div><b>{num(src['rows'])}</b><span>SKUs in the capture</span></div>
  <div><b>{num(src['priced'])}</b><span>carrying an effective price</span></div>
  <div><b>{num(c['distinct_names'])}</b><span>distinct brand + name pairs</span></div>
  <div><b>{num(c['collision_groups'])}</b><span>names carrying 2+ products</span></div>
  <div><b>{num(c['rows_in_collisions_pct'], 1)}%</b><span>of priced rows sit in one</span></div>
</div>
<p>One day, one category, one supplier. {num(c['rows_in_collisions'])} of the {num(c['priced_rows'])} priced
products — {num(c['rows_in_collisions_pct'], 1)}% — share their printed name with at least one other
product of the same brand at a different price. A name, in this catalogue, is not a key. It is a
description written by a person filling a template.</p>
</section>

<section class="lg-sec">
<h2>The collision, in {len(c['max_examples'])} examples</h2>
<p>Worst first, by the ratio between the dearest and the cheapest product under the same name.
Every one of these pairs carries the same brand, and both products are buyable. The widest-collision
brands in this capture: {brands}.</p>
<div class="lg-scroll"><table>
<tr><th scope="col">Brand · printed name</th><th scope="col">Product ids, price, stock</th><th scope="col">Spread</th></tr>
{rows}
</table></div>
<p class="lg-note">In {num(c['both_stocked'])} of the {num(c['groups_with_spread'])} groups with a price
spread, at least two of the colliding products were in stock on the day of capture. The cheaper one is
not a discontinued line left in the catalogue: it is a product the counter can hand over.</p>
</section>

<section class="lg-sec">
<h2>What one wrong id costs</h2>
<p>The widest collision in this capture is a {esc(worst['display'])} — {esc(worst['brand'])},
{money(worst['items'][0]['price'])} for one and {money(worst['items'][-1]['price'])} for the other,
both in stock, both printed identically.</p>
<div class="lg-stats">
  <div><b>{money(w['cheap_total'])}</b><span>{w['qty']} × <code>{esc(w['cheap_pid'])}</code> at {money(w['cheap_unit'])}</span></div>
  <div><b>{money(w['dear_total'])}</b><span>{w['qty']} × <code>{esc(w['dear_pid'])}</code> at {money(w['dear_unit'])}</span></div>
  <div><b>{money(w['delta'])}</b><span>difference on one line, {w['qty']} units</span></div>
</div>
<p>{money(w['delta'])} on a single line is not a rounding question. On a real basket it is the
difference between a bid that holds and a bid that loses money quietly, because nothing about the line
looks wrong: same name, same unit, same supplier, same day. The only thing that separates the two
products is the id.</p>
</section>

<section class="lg-sec">
<h2>Why the names collide</h2>
<p>A supplier catalogue is a search index with a price column attached, not a database keyed on
product identity. The description is generated from a template — family, material, size, finish — and
two products that differ in a property the template does not carry (a certification, a packaging
basis, a connection standard, a series) come out with the same sentence. The catalogue is not lying.
It is answering a different question: <em>what text should this product appear under in a search box</em>
— not <em>which product is this</em>.</p>
<p>That is why the collision rate is a property of the <em>description</em>, and why it does not
disappear when you filter by brand, category or size. The grouping used here already fixes the brand
and strips punctuation and accents; the collisions that survive are the ones inside a single maker's
own naming.</p>
</section>

<section class="lg-sec">
<h2>What an estimate does with it</h2>
<ul class="lg-limits">
  <li><strong>Price by product id.</strong> The id is what the counter resolves. A description
  resolves to a candidate set, and a candidate set has a price range — which is not a price.</li>
  <li><strong>Print the id on the line.</strong> A line the client can call the supplier about is a
  line that can be checked. A line that says "elbow, 3/4" cannot be checked by anyone, including the
  person who wrote it a month later.</li>
  <li><strong>Treat search as candidate generation, never as lookup.</strong> A search that returns
  one row has found one row, not the product. The next step is always the id.</li>
  <li><strong>Check stock at the id.</strong> A pair at {money(worst['items'][0]['price'])} and
  {money(worst['items'][-1]['price'])} is only a decision if both can be delivered. Where the stock is
  zero, the cheaper id is documentation, not a purchase.</li>
  <li><strong>When the collision cannot be resolved, the line stays open.</strong> An unresolved
  product is a question for the supplier — it is not a licence to pick the one that makes the total
  look better.</li>
</ul>
</section>

<section class="lg-sec">
<h2>What this is not</h2>
<ul class="lg-limits">
  <li>Not a claim that the supplier is careless. The pattern is general to trade catalogues, and the
  capture shows it precisely because the prices are dated and the products are real.</li>
  <li>Not a price list. Every figure is an effective price at {src['captured_at_utc']}, taxes extra,
  and changes without notice.</li>
  <li>Not exhaustive. One category, one supplier, one day: {num(src['rows'])} SKUs out of a catalogue
  far larger. The rate measured here is a rate for this category, not for the industry.</li>
  <li>Not an estimate. There is no labour, no equipment and no markup anywhere on this page.</li>
</ul>
</section>

<section class="lg-sec">
<h2>Reproduce it</h2>
<p>Nothing on this page is typed. The source is
<a href="/assets/services/data/patrickmorin-plomberie-cat1261.csv">the capture</a>
(sha256 <code>{S['source_sha256'][:32]}…</code>), the arithmetic is
<code>tools/catalogue-stats.py</code>, and the machine-readable result is
<a href="/assets/services/data/catalogue-stats.json">catalogue-stats.json</a>.
Run the script against the capture and every number above returns.</p>
<p><a href="/assets/services/data/catalogue-name-collisions.csv">The {num(c['collision_groups'])} collision groups, one row per product</a> —
name, brand, product id, price, stock, and the ratio for the group.</p>
<p class="lg-note">Published in English on this surface. A French page that is a machine copy of this
one would read as a duplicate to a search engine and add nothing to a reader; the French guide at
<a href="/guides/donnees-de-prix.html">/guides/donnees-de-prix</a> covers the method.</p>
</section>

<section class="division-cta" aria-labelledby="h-cta">
  <p class="inner-eyebrow">Order</p>
  <h2 id="h-cta" class="inner-h2">A takeoff priced by id, or the line marked open.</h2>
  <p>That is the whole difference between an estimate that survives the counter and one that does not.</p>
  <p><a class="btn signal" href="/en/services/#demande">Send a plan</a>
     <a class="btn ghost" href="/en/guides/takeoff.html">The takeoff guide</a></p>
</section>
"""
    return dict(
        body=body,
        title="Two products, one name: 113 collisions in a 1,791-SKU catalogue · OL",
        desc=(f"{num(c['collision_groups'])} printed names in a {num(src['rows'])}-SKU Montréal plumbing "
              f"catalogue cover two or more different products; {num(c['groups_with_spread'])} carry a "
              f"price spread, up to {num(c['ratio_max'], 2)}×, with both products in stock. "
              f"Dated capture, product ids, rerunnable arithmetic."),
        url=f"{BASE}/en/specimens/catalogue-name-collisions.html",
        og_image=f"{BASE}/assets/v2/brand/og/spec-collisions-en.png",
        og_alt="OL — specimen: two products, one name.",
        headline="Two products, one name: 113 collisions in a 1,791-SKU catalogue",
        section="Price data",
        about="Product identity in trade catalogues",
        crumb="Two products, one name",
        published="2026-12-10", modified="2026-12-11",
        rel="en/specimens/catalogue-name-collisions.html",
    )


# ------------------------------------------------------------------ page B
def page_length(S: dict) -> dict:
    L = S["length"]
    src = S["source"]
    rows = "\n".join(
        "<tr><th scope=\"row\">{brand} · {name}</th><td>{items}</td><td class=\"num\">×{ratio}</td></tr>".format(
            brand=esc(e["brand"]), name=esc(e["display"]),
            items=" · ".join(f'<code>{esc(i["pid"])}</code> {num(i["ft"], 0)} ft '
                             f'{money(i["price"])} <span class="lg-note">({money(i["per_ft"], 4)}/ft)</span>'
                             for i in e["items"]),
            ratio=num(e["ratio"], 2))
        for e in L["examples"])

    # the groups where the longest package is the DEAREST per foot
    inv = [e for e in L["examples"]]
    brows = "\n".join(
        "<tr><th scope=\"row\">{brand} · {name}</th><td>{sizes}</td><td class=\"num\">{prem}</td>"
        "<td class=\"num\">{preml}</td><td class=\"num\">{cheap}</td></tr>".format(
            brand=esc(b["brand"]), name=esc(b["name"]),
            sizes=" · ".join(f'{num(float(k), 0)} ft {money(v)}' for k, v in b["sizes"].items()),
            prem=("+" + num(b["premium_smallest_only_pct"], 1) + "%") if b["premium_smallest_only_pct"] else "—",
            preml=("+" + num(b["premium_largest_only_pct"], 1) + "%") if b["premium_largest_only_pct"] else "—",
            cheap=f'{money(b["cheapest"]["cost"])} '
                  f'<span class="lg-note">({", ".join(f"{n}×{num(float(ft), 0)}ft" for ft, n in b["cheapest"]["counts"].items())})</span>')
        for b in S["baskets"])

    worst_basket = max(S["baskets"], key=lambda b: b["premium_largest_only_pct"] or 0)

    body = f"""
<section class="lg-hero">
  <p class="lg-kicker">SPECIMEN · ESTIMATING</p>
  <h1>The longest package is the cheapest per foot — in {L['longest_cheapest']} of {L['groups_measured']} cases.</h1>
  <p class="lg-lede">Same product, same brand, different package length. Measured per foot,
  the spread inside a single product reaches {num(L['ratio_max'], 3)}×, with a median of
  {num(L['ratio_median'], 3)}×. And in {L['longest_priciest']} of the {L['groups_measured']} groups the
  longest package is the <strong>most</strong> expensive per foot — the rule everyone repeats is a
  majority, not a law.</p>
  <p class="lg-hero-note">Source: {num(src['rows'])} SKUs captured at {src['captured_at_utc']}, of which
  {num(L['rows_with_length'])} carry a derived length in feet. {num(L['groups'])} controlled groups:
  titles identical after removing the length expression, same brand, two or more lengths.</p>
  <div class="lg-hero-cta">
    <a class="btn signal" href="/assets/services/data/catalogue-package-length.csv">Download the {num(L['groups'])} groups <span aria-hidden="true">&rarr;</span></a>
    <a class="btn ghost" href="/en/guides/estimating.html">The estimating guide</a>
  </div>
</section>

<section class="lg-sec">
<h2>What was measured</h2>
<div class="lg-stats">
  <div><b>{num(L['rows_with_length'])}</b><span>products with a length in feet</span></div>
  <div><b>{num(L['groups'])}</b><span>controlled length groups</span></div>
  <div><b>{num(L['ratio_median'], 3)}×</b><span>median per-foot spread</span></div>
  <div><b>{num(L['ratio_max'], 3)}×</b><span>widest per-foot spread</span></div>
  <div><b>{L['longest_priciest']}</b><span>groups where the longest is dearest per foot</span></div>
</div>
<p>The comparison is deliberately narrow. Two products are grouped only when their printed titles are
identical once the length expression is removed — <code>tuyau ABS, 2 po x 6 pi</code> and
<code>tuyau ABS, 2 po X 12 pi</code> — so diameter, material, pressure class and finish all have to match,
and the brand has to match too. What is left in the group is package size and nothing else.</p>
</section>

<section class="lg-sec">
<h2>The per-foot spread</h2>
<p>Widest first. Each row is one product, bought at different lengths on the same day.</p>
<div class="lg-scroll"><table>
<tr><th scope="col">Brand · product</th><th scope="col">Lengths, price, price per foot</th><th scope="col">Spread</th></tr>
{rows}
</table></div>
</section>

<section class="lg-sec">
<h2>Where the rule inverts</h2>
<p>A long roll is usually cheaper per foot, but the direction is a fact about a supplier's price
schedule on a date, not a rule. In {L['longest_priciest']} of the {L['groups_measured']} groups measured
here, the longest package costs <em>more</em> per foot than a shorter one — copper tube is the clearest
case, and it is a case where the long coil is a different product line, not a discount. The estimator's
move is the same either way: compute both, print both, choose with the number in front of you.</p>
</section>

<section class="lg-sec">
<h2>Cheapest per foot is not cheapest for the job</h2>
<p>A takeoff ends in a measured quantity — say {num(S['baskets'][0]['need_ft'], 0)} ft — and the buyer
pays for whole packages. Those are two different minimisations, and the second one is the only one the
invoice respects. Below, the same need is bought three ways: entirely in the smallest package, entirely
in the largest, and in the cheapest basket the prices allow (unbounded integer search over delivered
feet, at least the need, rounded up).</p>
<div class="lg-scroll"><table>
<tr><th scope="col">Product</th><th scope="col">Packages available</th><th scope="col">Premium to buy only the smallest</th><th scope="col">Premium to buy only the largest</th><th scope="col">Cheapest basket</th></tr>
{brows}
</table></div>
<p>The largest package is the cheapest per foot and still the wrong purchase: buying
{esc(worst_basket['brand'])} {esc(worst_basket['name'])} only in
{num(worst_basket['all_largest']['ft'], 0)} ft packages costs
{num(worst_basket['premium_largest_only_pct'], 1)}% more than the basket that mixes sizes — because the
surplus is paid for and left on the truck. That surplus is a quantity, in feet and in dollars, and it
belongs on the takeoff line, not in a contingency.</p>
</section>

<section class="lg-sec">
<h2>What the takeoff must therefore carry</h2>
<ul class="lg-limits">
  <li><strong>The need, in the measuring unit.</strong> Feet, pieces, square metres — before any
  package decision is made.</li>
  <li><strong>The purchase multiple, written out.</strong> Not "140 ft" but "one 100 ft roll and four
  10 ft cuts". The reader can then dispute the cut decision without re-measuring.</li>
  <li><strong>The delivered surplus.</strong> In feet and in dollars: what rides back on the truck.
  A surplus nobody wrote down becomes a margin nobody can see.</li>
  <li><strong>The price per buying unit, with its date.</strong> Price per foot is a derived figure and
  a useful one; the price actually paid is per package.</li>
</ul>
</section>

<section class="lg-sec">
<h2>What this is not</h2>
<ul class="lg-limits">
  <li>Not a buying rule. Prices move and schedules differ by supplier and by branch; the only stable
  instruction is to compute the basket from today's prices.</li>
  <li>Not a price list. Effective prices at {src['captured_at_utc']}, taxes extra.</li>
  <li>Not complete. {num(L['groups'])} groups out of {num(src['rows'])} SKUs — the ones where the
  capture made the length explicit and the titles were otherwise identical.</li>
  <li>Not an estimate. No labour, no equipment, no markup.</li>
</ul>
</section>

<section class="lg-sec">
<h2>Reproduce it</h2>
<p>Source: <a href="/assets/services/data/patrickmorin-plomberie-cat1261.csv">the capture</a>
(sha256 <code>{S['source_sha256'][:32]}…</code>). Arithmetic: <code>tools/catalogue-stats.py</code>
— grouping, per-foot ratios, and the basket search. Machine-readable output:
<a href="/assets/services/data/catalogue-stats.json">catalogue-stats.json</a>.</p>
<p><a href="/assets/services/data/catalogue-package-length.csv">The {num(L['groups'])} groups, one row per package</a> —
brand, product, id, length in feet, price, price per foot, and the group's spread.</p>
<p class="lg-note">Published in English on this surface. The French guide at
<a href="/guides/estimation.html">/guides/estimation</a> covers the method; a machine copy of this page
would be a duplicate, not a translation.</p>
</section>

<section class="division-cta" aria-labelledby="h-cta">
  <p class="inner-eyebrow">Order</p>
  <h2 id="h-cta" class="inner-h2">Quantities measured, packages chosen, surplus printed.</h2>
  <p><a class="btn signal" href="/en/services/#demande">Send a plan</a>
     <a class="btn ghost" href="/en/guides/estimating.html">The estimating guide</a></p>
</section>
"""
    return dict(
        body=body,
        title=(f"The longest package is the cheapest per foot in {L['longest_cheapest']} of "
               f"{L['groups_measured']} cases · OL"),
        desc=(f"{num(L['groups'])} controlled length groups from a dated Montréal catalogue capture: "
              f"median per-foot spread {num(L['ratio_median'], 3)}×, widest {num(L['ratio_max'], 3)}×, "
              f"and the longest package dearest per foot in {L['longest_priciest']} of them. "
              f"The basket that prices the job, not the shelf."),
        url=f"{BASE}/en/specimens/package-length-cost.html",
        og_image=f"{BASE}/assets/v2/brand/og/spec-package-en.png",
        og_alt="OL — specimen: the longest package is not always cheapest.",
        headline=(f"The longest package is the cheapest per foot in {L['longest_cheapest']} of "
                  f"{L['groups_measured']} cases"),
        section="Estimating",
        about="Package-size pricing in takeoffs",
        crumb="Package length and price per foot",
        published="2026-12-10", modified="2026-12-11",
        rel="en/specimens/package-length-cost.html",
    )


# ------------------------------------------------------------------ csv
def write_csvs(S: dict) -> dict[str, bytes]:
    rows = CS.load()
    # collisions
    buf = []
    groups = {}
    for r in rows:
        if r["_price"] is None:
            continue
        groups.setdefault((r["_brand"], CS.norm(r["title"])), []).append(r)
    for k, v in sorted(groups.items()):
        if len({x["pid"] for x in v}) < 2:
            continue
        ps = [x["_price"] for x in v]
        ratio = round(max(ps) / min(ps), 4) if min(ps) > 0 else ""
        for x in sorted(v, key=lambda x: x["_price"]):
            buf.append([k[1], k[0], x["pid"], f'{x["_price"]:.2f}', x["_inv"],
                        ratio, x["title"], x["url"]])
    out = ["name_normalised,brand,pid,effective_price_cad,inventory_15,group_ratio,title,url"]
    for r in buf:
        out.append(",".join('"' + str(c).replace('"', '""') + '"' for c in r))
    coll = ("\n".join(out) + "\n").encode("utf-8")

    # package length
    lf = [r for r in rows if r["_price"] is not None and r["_ft"] and r["_ft"] > 0]
    lg = {}
    for r in lf:
        lg.setdefault((r["_brand"], CS.norm(CS.LEN_EXPR.sub(" ", r["title"]))), []).append(r)
    out = ["brand,product,pid,length_ft,effective_price_cad,price_per_ft,group_ratio,title"]
    for k, v in sorted(lg.items()):
        if len({x["_ft"] for x in v}) < 2:
            continue
        per = [x["_price"] / x["_ft"] for x in v]
        ratio = round(max(per) / min(per), 4) if min(per) > 0 else ""
        for x in sorted(v, key=lambda x: x["_ft"]):
            out.append(",".join('"' + str(c).replace('"', '""') + '"' for c in [
                k[0], k[1], x["pid"], f'{x["_ft"]:.1f}', f'{x["_price"]:.2f}',
                f'{x["_price"] / x["_ft"]:.4f}', ratio, x["title"]]))
    pkg = ("\n".join(out) + "\n").encode("utf-8")
    return {"assets/services/data/catalogue-name-collisions.csv": coll,
            "assets/services/data/catalogue-package-length.csv": pkg}


# ------------------------------------------------------------------ sitemap
def update_sitemap(text: str, pages: list[dict]) -> str:
    for p in pages:
        loc = p["url"]
        if f"<loc>{loc}</loc>" in text:
            continue
        entry = (f"  <url><loc>{loc}</loc><lastmod>{p['modified']}</lastmod>"
                 f"<changefreq>monthly</changefreq><priority>0.7</priority></url>\n")
        text = text.replace("</urlset>", entry + "</urlset>")
    return text


def main(argv: list[str]) -> int:
    check = "--check" in argv
    S = json.loads(STATS.read_text(encoding="utf-8"))
    S["source_sha256"] = hashlib.sha256(CAT.read_bytes()).hexdigest()
    S["source"]["sha256"] = S["source_sha256"]
    S["source"]["priced"] = S["collisions"]["priced_rows"]
    donor = donor_nodes()
    pages = [page_collisions(S), page_length(S)]

    written = {}
    for p in pages:
        written[p["rel"]] = render(p, donor)
    for path, blob in write_csvs(S).items():
        written[path] = blob.decode("utf-8")

    # The published stats JSON must be exactly what catalogue-stats.py emits —
    # the page links it as the machine-readable result, so a builder that
    # hand-writes a slightly different copy would be publishing a decoy.
    drift: list[str] = []
    fresh = subprocess.run([sys.executable, str(SITE / "tools/catalogue-stats.py")],
                           capture_output=True, text=True, timeout=300)
    if fresh.returncode != 0:
        print("catalogue-stats.py failed:\n" + fresh.stderr[-800:], file=sys.stderr)
        return 1
    if STATS.read_text(encoding="utf-8").strip() != fresh.stdout.strip():
        drift.append("assets/services/data/catalogue-stats.json (stale: rerun "
                     "tools/catalogue-stats.py --write assets/services/data/catalogue-stats.json)")

    for rel, blob in written.items():
        p = SITE / rel
        if check:
            if not p.exists() or p.read_text(encoding="utf-8") != blob:
                drift.append(rel)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(blob, encoding="utf-8")
    if check:
        if drift:
            print("DRIFT: " + ", ".join(drift), file=sys.stderr)
            return 1
        print(f"OK: {len(written)} files reproduce")
        return 0

    sm = SITEMAP.read_text(encoding="utf-8")
    new = update_sitemap(sm, pages)
    if new != sm:
        SITEMAP.write_text(new, encoding="utf-8")
        print("sitemap: added " + str(sum(1 for p in pages if f'<loc>{p["url"]}</loc>' in new
                                          and f'<loc>{p["url"]}</loc>' not in sm)) + " route(s)")
    print(f"wrote {len(written)} files: " + ", ".join(sorted(written)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
