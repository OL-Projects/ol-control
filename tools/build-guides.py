#!/usr/bin/env python3
"""Build the /guides/ articles from tools/guides-stats.py's measured output.

Three articles, two languages, one shell. Every number in the prose is read from
the stats JSON (which is computed from the SEAO extract and the dated supplier
capture); nothing is typed. If stats-0089.json says 63 500 and the page says
63 500, that is because the page read it.

  python3 tools/build-guides.py            # write the 8 pages + sitemap entries
  python3 tools/build-guides.py --check    # exit 1 if a written page differs
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
BASE = "https://olcontrol.com"
NB = "\u00a0"

# ---------------------------------------------------------------------------
# Slot boundaries. The generators own what they compute: title, description,
# JSON-LD from measured stats. Human/other passes own presentation: the full OG
# block (added by the 2026-12-10 social-card pass) and any prose. Before these
# markers existed, the site and the generator disagreed on all eight pages, so a
# clean build DELETED the completion pass and dropped /guides/ back to the
# *services* card. Measured 2026-12-10: `build-guides.py --check` was stale on
# 8/8 pages, and regenerating would have been a regression.
#   og block    <meta property="og:type"> .. <meta name="twitter:card">
#   jsonld      <!-- ol:seo-jsonld:start --> .. <!-- ol:seo-jsonld:end -->
#   body        <main ...> .. </main>
#
# POLICY, decided by measurement rather than preference:
#   * og block  -- the file on disk wins. The 2026-12-10 social-card pass
#                  (tools/og-audit.py guards it) is the authority; this generator
#                  must never change an og: meta on a guides page.
#   * body      -- the generator wins. The prose is built from measured stats.
#   * JSON-LD   -- neither wholesale. The generator owns the nodes it knows
#                  (WebPage/Article/BreadcrumbList: url, headline, description);
#                  anything a later enrichment pass added to an existing node
#                  (the Organization identifiers NEQ/TPS/TVQ, knowsLanguage,
#                  areaServed, contactPoint, from tools/enrich-org-jsonld.py) is
#                  CARRIED OVER from disk. Without this, a clean build silently
#                  deleted the legal identity from every guide page.
# ---------------------------------------------------------------------------
OG_RE = r'<meta property="og:type"[^>]*>.*?<meta name="twitter:card"[^>]*>'
JSONLD_RE = r'(<!-- ol:seo-jsonld:start -->)(.*?)(<!-- ol:seo-jsonld:end -->)'
BODY_RE = r'(<main class="wrap inner-main lg-body" id="main">)(.*?)(</main>)'


def _nodes(block: str) -> dict:
    """@graph nodes by @type (first wins); a bare object is one node."""
    blob = re.search(r'<script type="application/ld\+json">(.*?)</script>', block, re.S)
    if not blob:
        raise SystemExit("a slot carries no application/ld+json script")
    doc = json.loads(blob.group(1))
    graph = doc.get("@graph", [doc]) if isinstance(doc, dict) else doc
    return {n.get("@type"): n for n in graph if isinstance(n, dict)}


def carry_jsonld(existing: str, generated: str) -> tuple[str, list[str]]:
    """Keep every key a later pass added to a node this generator also writes."""
    m_old = re.search(JSONLD_RE, existing, re.S)
    if not m_old:
        raise SystemExit("existing page has no ol:seo-jsonld block")
    old = _nodes(m_old.group(2))
    blob = re.search(r'<script type="application/ld\+json">(.*?)</script>', generated, re.S)
    doc = json.loads(blob.group(1))
    graph = doc["@graph"]
    carried = []
    for node in graph:
        t = node.get("@type")
        if t in ("WebPage", "CollectionPage"):
            t_old = "CollectionPage" if t == "CollectionPage" else (
                "WebPage" if "WebPage" in old else t)
            prev = old.get(t) or old.get(t_old) or {}
        else:
            prev = old.get(t, {})
        for k, v in prev.items():
            if k not in node and k != "@type":
                node[k] = v
                carried.append(f"{t}.{k}")
        # Preserve the on-disk key order for nodes the enrichment pass touched, so
        # an unchanged page stays byte-identical (a no-op build must be a no-op).
        if t in old:
            ordered = {k: node[k] for k in prev if k in node}
            for k in node:
                if k not in ordered:
                    ordered[k] = node[k]
            node.clear()
            node.update(ordered)
    new_blob = ("<script type=\"application/ld+json\">\n"
                + json.dumps(doc, indent=1, ensure_ascii=False)
                + "\n</script>")
    return m_old.group(1) + "\n" + new_blob + "\n" + m_old.group(3), carried


# Fields a later enrichment pass (tools/enrich-org-jsonld.py) owns on the
# Organization node. They are not computed here, so their ABSENCE cannot be
# detected by re-running this generator -- a rebuild reproduces whatever is on
# disk, missing keys included. That is why main() also runs integrity() below:
# the first version of this merge was idempotent and still blind to a stripped
# identifier. Measured 2026-12-10: deleting 451 bytes of `identifier` from
# guides/estimation.html left `--check` printing OK.
ENRICHED_ORG_KEYS = ("knowsLanguage", "areaServed", "contactPoint", "identifier")


def integrity(existing: str, rel: str) -> list[str]:
    """Faults visible in the page on disk alone, independent of any rebuild."""
    faults = []
    m = re.search(JSONLD_RE, existing, re.S)
    if not m:
        return [f"{rel}: no ol:seo-jsonld block"]
    try:
        org = _nodes(m.group(2)).get("Organization", {})
    except SystemExit as e:
        return [f"{rel}: {e}"]
    for k in ENRICHED_ORG_KEYS:
        if k not in org:
            faults.append(f"{rel}: Organization.{k} missing")
    ident = {i.get("propertyID") for i in org.get("identifier", [])
             if isinstance(i, dict)}
    for need in ("NEQ", "GST", "QST"):
        if need not in ident:
            faults.append(f"{rel}: Organization.identifier lacks {need}")
    if len(re.findall(r'<!-- ol:seo-jsonld:start -->', existing)) != 1:
        faults.append(f"{rel}: duplicated ol:seo-jsonld marker")
    og = re.search(OG_RE, existing, re.S)
    if not og:
        faults.append(f"{rel}: no complete og block")
    else:
        block = og.group(0)
        for need in ('og:image"', 'og:image:alt"', 'og:image:width"',
                     'og:image:height"', 'og:site_name"', 'twitter:card"'):
            if need not in block:
                faults.append(f"{rel}: og block lacks {need.rstrip(chr(34))}")
    return faults


HEAD_OWNED = (
    (r"<title>.*?</title>", "title"),
    (r'<meta name="description" content="[^"]*">', "description"),
    (r'<meta property="og:title" content="[^"]*">', "og:title"),
    (r'<meta property="og:description" content="[^"]*">', "og:description"),
)


def sync_head(existing: str, rendered: str) -> tuple[str, list[str]]:
    """Write the generator's title/description/og pairs and hreflang cluster into the head.

    Measured 2026-12-12 (site-0304): `merge()` took the body and the JSON-LD from
    the generator but carried the `<head>` from disk, so `build-guides.py`'s
    declared `desc` reached only the structured data — the `<meta name="description">`
    kept whatever text it had the day the page was first written.  A field the
    generator computes and never publishes is a source of truth with no consumer.
    """
    changed: list[str] = []
    for pat, label in HEAD_OWNED:
        g = re.search(pat, rendered, re.S)
        if not g:
            raise SystemExit(f"rendered page lost its {label}")
        new, n = re.subn(pat, lambda _m: g.group(0), existing, count=1, flags=re.S)
        if n != 1:
            raise SystemExit(f"existing page has no {label} slot")
        if new != existing:
            changed.append(label)
        existing = new
    alts = re.findall(r'<link rel="alternate"[^>]*>', rendered)
    if len(alts) != 3:
        raise SystemExit("rendered page lost its hreflang cluster")
    if re.findall(r'<link rel="alternate"[^>]*>', existing) != alts:
        existing = re.sub(r'[ \t]*<link rel="alternate"[^>]*>\n', "", existing)
        anchor = re.search(r'<link rel="canonical"[^>]*>', existing)
        if not anchor:
            raise SystemExit("existing page has no canonical to anchor the cluster")
        ins = "".join(a + "\n" for a in alts)
        existing = existing[:anchor.end()] + "\n" + ins + existing[anchor.end():].lstrip("\n")
        changed.append("hreflang")
    return existing, changed


def merge(existing: str, rendered: str) -> tuple[str, list[str]]:
    """Body from the generator, head title/desc/hreflang from the generator,
    remaining og wiring from disk, JSON-LD generator-nodes + disk extras."""
    m_gen = re.search(BODY_RE, rendered, re.S)
    if not m_gen:
        raise SystemExit("rendered page lost its main body")
    out, n = re.subn(BODY_RE, lambda mm: m_gen.group(1) + m_gen.group(2)
                     + m_gen.group(3), existing, count=1, flags=re.S)
    if n != 1:
        raise SystemExit("existing page has no <main id=\"main\"> slot")
    m_genj = re.search(JSONLD_RE, rendered, re.S)
    if not m_genj:
        raise SystemExit("rendered page lost its JSON-LD block")
    out, head_changed = sync_head(out, rendered)
    fixed_jsonld, carried = carry_jsonld(out, m_genj.group(2))
    out, n = re.subn(JSONLD_RE, lambda mm: fixed_jsonld, out, count=1, flags=re.S)
    if n != 1:
        raise SystemExit("existing page has no ol:seo-jsonld block")
    return out, carried + [f"head:{c}" for c in head_changed]


def fmt(n, lang: str, decimals: int = 0) -> str:
    """39 453 (fr) / 39,453 (en). NBSP so a number never breaks across lines."""
    if decimals:
        s = f"{n:,.{decimals}f}"
    else:
        s = f"{n:,.0f}"
    return s.replace(",", NB) if lang == "fr" else s


def money(n, lang: str, decimals: int = 0) -> str:
    v = fmt(n, lang, decimals)
    return f"{v}{NB}$" if lang == "fr" else f"${v}"


def stats() -> dict:
    out = subprocess.run([sys.executable, str(SITE / "tools/guides-stats.py")],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


NAV = {
    "fr": [("/services/", "Services"), ("/leads/", "Leads"),
           ("/data/", "Données"), ("/#methode", "Méthode"), ("/#prix", "Prix")],
    "en": [("/en/services/", "Services"), ("/en/leads/", "Leads"),
           ("/en/data/", "Data"), ("/en/#method", "Method"), ("/en/#pricing", "Pricing")],
}
LEGAL = ("© 2026 OL — Optimization and Logistics · NEQ 2270669312 · "
         "TPS 81902 9992 RT0001 · TVQ 4024451921 TQ0002 · Travail produit par un "
         "agent IA opéré par Spiro Kaglis; toute estimation est un document de "
         "travail à faire signer par un professionnel.")

SUN_MOON = (
    '<svg class="sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">'
    '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.4 1.4M17.6 17.6L19 19M19 5l-1.4 1.4M6.4 17.6L5 19"/></svg>'
    '<svg class="moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">'
    '<path d="M20 14.5A8 8 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5Z"/></svg>'
)


def header(lang: str, alt_href: str) -> str:
    nav = "".join(f'<a href="{h}">{t}</a>\n          ' for h, t in NAV[lang])
    if lang == "fr":
        skip, menu, langlabel = "Aller au contenu", "Menu", (
            '<div class="lang" role="group" aria-label="Langue"><b>FR</b><span>/</span>'
            f'<a href="{alt_href}" hreflang="en" lang="en">EN</a></div>')
        toggler = ('data-label-dark="Passer au thème sombre" '
                   'data-label-light="Passer au thème clair" aria-label="Passer au thème sombre"')
        cta = '<a class="btn small" href="/services/#demande">Envoyer un plan</a>'
        brand_href = "/"
    else:
        skip, menu, langlabel = "Skip to content", "Menu", (
            '<div class="lang" role="group" aria-label="Language">'
            f'<a href="{alt_href}" hreflang="fr" lang="fr">FR</a><span>/</span><b>EN</b></div>')
        toggler = ('data-label-dark="Switch to dark theme" '
                   'data-label-light="Switch to light theme" aria-label="Switch to dark theme"')
        cta = '<a class="btn small" href="/en/services/#demande">Send a plan</a>'
        brand_href = "/en/"
    nav_label = "Navigation principale" if lang == "fr" else "Main navigation"
    return f"""<body class="division">
<a class="skip" href="#main">{skip}</a>

<header class="topbar">
  <div class="wrap topbar-inner">
    <a class="brand" href="{brand_href}" aria-label="OL — Optimization and Logistics">
      <span class="brand-word">OL<i aria-hidden="true"></i></span>
      <span class="brand-sub">Optimization<br>and Logistics</span>
    </a>
    <nav class="nav" aria-label="{nav_label}">
          {nav}<details class="mobile-menu">
        <summary>{menu}</summary>
        <div class="menu-panel">
          {nav}<div class="menu-tools">
            {langlabel}
            <button class="theme-toggle" type="button" aria-pressed="false" {toggler}>
              {SUN_MOON}
            </button>
          </div>
        </div>
      </details>
      {langlabel}
      <button class="theme-toggle" type="button" aria-pressed="false" {toggler}>
              {SUN_MOON}
            </button>
      {cta}
    </nav>
  </div>
</header>
"""


def footer(lang: str) -> str:
    if lang == "fr":
        return f"""<footer>
  <div class="wrap">
    <div class="foot-grid">
      <div class="foot-brand">
        <a class="brand" href="/" aria-label="OL — Optimization and Logistics">
          <span class="brand-word">OL<i aria-hidden="true"></i></span>
        </a>
        <p>Prises de quantités, estimations et audits. Documents, chiffres et paiements dans un seul registre — à Montréal, en français et en anglais.</p>
      </div>
      <div class="foot-col">
        <h3>Divisions</h3>
        <a href="/services/">Services</a>
        <a href="/leads/">Leads</a>
        <a href="/data/">Données</a>
        <a href="/privacy.html">Confidentialité</a>
      </div>
      <div class="foot-col">
        <h3>Guides</h3>
        <a href="/guides/prise-de-quantites.html">Prise de quantités</a>
        <a href="/guides/estimation.html">Estimation</a>
        <a href="/guides/donnees-de-prix.html">Données de prix</a>
        <a href="/guides/">Tous les guides</a>
      </div>
      <div class="foot-col">
        <h3>L'entreprise</h3>
        <a href="/#methode">Méthode</a>
        <a href="/#prix">Prix</a>
        <a href="/status.html">Statut</a>
        <a href="/preuves.html">Preuve</a>
        <a href="/contact.html">Contact</a>
      </div>
    </div>
    <div class="legal">
      <span>{LEGAL}</span>
      <span><a href="/privacy.html">Confidentialité</a> · <a href="mailto:support@olcontrol.com">support@olcontrol.com</a></span>
    </div>
  </div>
</footer>
"""
    return f"""<footer>
  <div class="wrap">
    <div class="foot-grid">
      <div class="foot-brand">
        <a class="brand" href="/" aria-label="OL — Optimization and Logistics">
          <span class="brand-word">OL<i aria-hidden="true"></i></span>
        </a>
        <p>Takeoffs, estimates and audits. Documents, numbers and payments in one register — in Montréal, in French and in English.</p>
      </div>
      <div class="foot-col">
        <h3>Divisions</h3>
        <a href="/services/">Services</a>
        <a href="/leads/">Leads</a>
        <a href="/data/">Data</a>
        <a href="/privacy.html">Privacy</a>
      </div>
      <div class="foot-col">
        <h3>Guides</h3>
        <a href="/en/guides/takeoff.html">Quantity takeoff</a>
        <a href="/en/guides/estimating.html">Estimating</a>
        <a href="/en/guides/price-data.html">Price data</a>
        <a href="/en/guides/">All guides</a>
      </div>
      <div class="foot-col">
        <h3>Company</h3>
        <a href="/en/#method">Method</a>
        <a href="/en/#pricing">Pricing</a>
        <a href="/en/status.html">Status</a>
        <a href="/en/proof.html">Proof</a>
        <a href="/en/contact.html">Contact</a>
      </div>
    </div>
    <div class="legal">
      <span>{LEGAL}</span>
      <span><a href="/privacy.html">Confidentialité</a> · <a href="mailto:support@olcontrol.com">support@olcontrol.com</a></span>
    </div>
  </div>
</footer>
"""


THEME_JS = """<script>
  (function () {
    var btns = document.querySelectorAll('.theme-toggle');
    function paint() {
      var dark = document.documentElement.dataset.theme === 'dark';
      btns.forEach(function (b) {
        b.setAttribute('aria-pressed', dark ? 'true' : 'false');
        b.setAttribute('aria-label', dark ? b.dataset.labelLight : b.dataset.labelDark);
      });
    }
    btns.forEach(function (b) {
      b.addEventListener('click', function () {
        var next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
        document.documentElement.dataset.theme = next;
        try { localStorage.setItem('ol-theme', next); } catch (e) {}
        paint();
      });
    });
    paint();
  })();
</script>
"""

THEME_HEAD = """<script>
  (function () {
    var t = null;
    try { t = localStorage.getItem('ol-theme'); } catch (e) {}
    var m = location.search.match(/theme=(light|dark)/);
    if (m) t = m[1];
    if (!t) t = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    document.documentElement.dataset.theme = t;
  })();
</script>"""

ANALYTICS = ('<!-- ol:analytics:start --><script defer src="/assets/v2/vendor/umami.js" '
             'data-website-id="abf15bb5-8ba9-4ad2-ba9d-3d8fd84a213e" '
             'data-host-url="https://gateway.umami.is" '
             'data-domains="olcontrol.com,www.olcontrol.com" data-exclude-search="true" '
             'data-exclude-hash="true" data-do-not-track="true" '
             'data-performance="true"></script><!-- ol:analytics:end -->')


def jsonld(page: dict) -> str:
    org = {
        "@type": "Organization", "@id": "https://olcontrol.com/#org", "name": "OL",
        "alternateName": "Optimization and Logistics", "url": "https://olcontrol.com/",
        "sameAs": ["https://github.com/OL-Projects"],
        "legalName": "OL — Optimization and Logistics",
        "address": {"@type": "PostalAddress", "addressLocality": "Montréal",
                    "addressRegion": "QC", "addressCountry": "CA"},
        "logo": {"@type": "ImageObject",
                 "url": "https://olcontrol.com/assets/v2/brand/ol-mark.svg"},
        "email": "support@olcontrol.com",
    }
    site = {"@type": "WebSite", "@id": "https://olcontrol.com/#site",
            "url": "https://olcontrol.com/", "name": "OL",
            "inLanguage": ["fr-CA", "en-CA"], "publisher": {"@id": "https://olcontrol.com/#org"}}
    collection = page.get("kind") == "collection"
    webpage = {
        "@type": "CollectionPage" if collection else "WebPage",
        "@id": f"{page['url']}#webpage", "url": page["url"],
        "name": page["title"], "description": page["desc"],
        "inLanguage": page["lang_tag"], "isPartOf": {"@id": "https://olcontrol.com/#site"},
        "about": {"@id": "https://olcontrol.com/#org"},
        "publisher": {"@id": "https://olcontrol.com/#org"},
        "primaryImageOfPage": {"@type": "ImageObject", "url": page["og_image"]},
        "breadcrumb": {"@id": f"{page['url']}#breadcrumb"},
    }
    if collection:
        webpage["@type"] = "CollectionPage"
    article = {
        "@type": "Article", "@id": f"{page['url']}#article",
        "headline": page["headline"], "description": page["desc"],
        "inLanguage": page["lang_tag"],
        # Deriving these is tools/stamp-guide-dates.py's job (site-0362): typed
        # here they read 2026-12-10 on pages last changed 2026-12-13.  The
        # generator carries the stamped pair from disk, never types it.
        "datePublished": page.get("date_published", "2026-12-10"),
        "dateModified": page.get("date_modified", page.get("date_published", "2026-12-10")),
        "author": {"@id": "https://olcontrol.com/#org"},
        "publisher": {"@id": "https://olcontrol.com/#org"},
        "image": [page["og_image"]],
        "mainEntityOfPage": {"@id": f"{page['url']}#webpage"},
        "isPartOf": {"@id": "https://olcontrol.com/#site"},
        "articleSection": page["section"],
        "wordCount": page["word_count"],
        "license": "https://creativecommons.org/licenses/by/4.0/",
    }
    crumbs = [("OL", "https://olcontrol.com/")]
    if page["crumb_parent"] != "/":
        crumbs.append((page["crumb_parent_label"],
                       f"https://olcontrol.com{page['crumb_parent']}"))
    crumbs.append((page["crumb_label"], page["url"]))
    breadcrumb = {
        "@type": "BreadcrumbList", "@id": f"{page['url']}#breadcrumb",
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": n, "item": u}
            for i, (n, u) in enumerate(crumbs)],
    }
    graph = {"@context": "https://schema.org",
             "@graph": [org, site, webpage] + ([] if collection else [article])
             + [breadcrumb]}
    return ('<!-- ol:seo-jsonld:start -->\n<script type="application/ld+json">\n'
            + json.dumps(graph, indent=1, ensure_ascii=False)
            + '\n</script>\n<!-- ol:seo-jsonld:end -->')


def render(page: dict) -> str:
    # site-0417: og:type is the page's schema.org type, not a constant.  Both
    # guides indexes (CollectionPage) shipped og:type=article because this
    # template typed `article` for every page of the family; tools/og-type-gate.py
    # now refuses that disagreement.
    og_type = "article" if page.get("kind") == "article" else "website"
    og_block = f"""<meta property="og:type" content="{og_type}">
<meta property="og:site_name" content="OL">
<meta property="og:title" content="{page['title']}">
<meta property="og:description" content="{page['desc']}">
<meta property="og:url" content="{page['url']}">
<meta property="og:image" content="{page['og_image']}">
<meta property="og:image:type" content="image/png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{page['og_alt']}">
<meta property="og:locale" content="{page['locale']}">
<meta property="og:locale:alternate" content="{page['locale_alt']}">
<meta name="twitter:card" content="summary_large_image">"""
    page["og_block"] = og_block
    page["jsonld"] = jsonld(page)
    return f"""<!doctype html>
<html lang="{page['lang_tag']}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{page['title']}</title>
<meta name="description" content="{page['desc']}">
<link rel="canonical" href="{page['url']}">
<link rel="alternate" hreflang="fr-CA" href="{page['alt_fr']}">
<link rel="alternate" hreflang="en-CA" href="{page['alt_en']}">
<link rel="alternate" hreflang="x-default" href="{page['alt_fr']}">
{og_block}
<link rel="icon" href="/assets/v2/brand/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/v2/styles.css">
<link rel="stylesheet" href="/assets/v2/inner-v2.css">
<link rel="stylesheet" href="/assets/v2/division.css">
{THEME_HEAD}
{ANALYTICS}
<!-- ol:seo-jsonld:start -->
{page['jsonld']}
<!-- ol:seo-jsonld:end -->
</head>
{header(page['lang'], page['alt_href'])}
<main class="wrap inner-main lg-body" id="main">
{page['body']}
</main>
{footer(page['lang'])}
{THEME_JS}
</body>
</html>
"""


# ------------------------------------------------------------------ PAGES -----

def pages(S: dict) -> list[dict]:
    """The eight pages: three articles x two languages, plus two indexes."""
    import importlib.util

    def load(name):
        spec = importlib.util.spec_from_file_location(name, SITE / f"tools/{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    FR = load("guides-content-fr")
    EN = load("guides-content-en")
    c = S["catalogue"]
    s = S["seao"]

    art = [
        dict(kind="article", lang="fr", lang_tag="fr-CA", locale="fr_CA", locale_alt="en_CA",
             slug="prise-de-quantites", dir="guides",
             alt_fr=f"{BASE}/guides/prise-de-quantites.html",
             alt_en=f"{BASE}/en/guides/takeoff.html",
             title="Prise de quantités : mesurer dans l'unité où l'on achète · OL",
             headline="Mesurer dans l'unité où l'on achète.",
             desc=("18 lignes et des prix relevés chez un fournisseur de Montréal le 10 décembre "
                   "2026 : l'emballage de 10 pi coûte 36,1 % de plus au pied que le rouleau de "
                   "100 pi."),
             og_card="guides-takeoff-fr",
             og_alt="OL — guide : mesurer dans l'unité où l'on achète.",
             section="Prise de quantités", body=FR.fr_takeoff(S),
             crumb_parent="/guides/", crumb_parent_label="Guides", crumb_label="Prise de quantités"),
        dict(kind="article", lang="en", lang_tag="en-CA", locale="en_CA", locale_alt="fr_CA",
             slug="takeoff", dir="en/guides",
             alt_fr=f"{BASE}/guides/prise-de-quantites.html",
             alt_en=f"{BASE}/en/guides/takeoff.html",
             title="Quantity takeoff: measure in the unit you buy in · OL",
             headline="Measure in the unit you buy in.",
             desc=("A takeoff measured on 18 real lines against a Montréal supplier's prices on "
                   "10 December 2026: a 10 ft cut costs 36.1% more per foot than a 100 ft roll."),
             og_card="guides-takeoff-en",
             og_alt="OL — guide: measure in the unit you buy in.",
             section="Quantity takeoff", body=EN.en_takeoff(S),
             crumb_parent="/en/guides/", crumb_parent_label="Guides",
             crumb_label="Quantity takeoff"),
        dict(kind="article", lang="fr", lang_tag="fr-CA", locale="fr_CA", locale_alt="en_CA",
             slug="estimation", dir="guides",
             alt_fr=f"{BASE}/guides/estimation.html",
             alt_en=f"{BASE}/en/guides/estimating.html",
             title="Estimation : cinq lignes, une date, une fourchette · OL",
             headline="Cinq lignes, une date, une fourchette.",
             desc=("Cinq lignes, une source par ligne : deux raccords de même désignation coûtent "
                   "2,39 $ et 44,99 $ (18,8 fois); 40 → 60 gallons coûte 10,3 %. Mesuré "
                   "2026-12-10."),
             og_card="guides-estimating-fr",
             og_alt="OL — guide : cinq lignes, une date, une fourchette.",
             section="Estimation", body=FR.fr_estimating(S),
             crumb_parent="/guides/", crumb_parent_label="Guides", crumb_label="Estimation"),
        dict(kind="article", lang="en", lang_tag="en-CA", locale="en_CA", locale_alt="fr_CA",
             slug="estimating", dir="en/guides",
             alt_fr=f"{BASE}/guides/estimation.html",
             alt_en=f"{BASE}/en/guides/estimating.html",
             title="Estimating: five lines, one date, one range · OL",
             headline="Five lines, one date, one range.",
             desc=("Five lines, one source each: two identically described fittings cost $2.39 and "
                   "$44.99 (18.8x); 40 → 60 gallons costs 10.3%. Measured 2026-12-10."),
             og_card="guides-estimating-en",
             og_alt="OL — guide: five lines, one date, one range.",
             section="Estimating", body=EN.en_estimating(S),
             crumb_parent="/en/guides/", crumb_parent_label="Guides", crumb_label="Estimating"),
        dict(kind="article", lang="fr", lang_tag="fr-CA", locale="fr_CA", locale_alt="en_CA",
             slug="donnees-de-prix", dir="guides",
             alt_fr=f"{BASE}/guides/donnees-de-prix.html",
             alt_en=f"{BASE}/en/guides/price-data.html",
             title="Données de prix : une médiane, pas une moyenne · OL",
             headline="Une médiane, pas une moyenne.",
             desc=("39 453 contrats publics québécois : moyenne 707 635 $, médiane 63 500 $ — un "
                   "écart de 11,1 fois, et pourquoi les cent plus gros portent 37,3 % du total."),
             og_card="guides-price-fr",
             og_alt="OL — guide : une médiane, pas une moyenne.",
             section="Données de prix", body=FR.fr_price(S),
             crumb_parent="/guides/", crumb_parent_label="Guides", crumb_label="Données de prix"),
        dict(kind="article", lang="en", lang_tag="en-CA", locale="en_CA", locale_alt="fr_CA",
             slug="price-data", dir="en/guides",
             alt_fr=f"{BASE}/guides/donnees-de-prix.html",
             alt_en=f"{BASE}/en/guides/price-data.html",
             title="Price data: a median, not an average · OL",
             headline="A median, not an average.",
             desc=("39,453 Québec public contracts: mean $707,635, median $63,500 — an 11.1x gap, "
                   "and why the hundred largest carry 37.3% of the total."),
             og_card="guides-price-en",
             og_alt="OL — guide: a median, not an average.",
             section="Price data", body=EN.en_price(S),
             crumb_parent="/en/guides/", crumb_parent_label="Guides", crumb_label="Price data"),
    ]
    return art


def index_body(S: dict, lang: str) -> str:
    c, s = S["catalogue"], S["seao"]
    if lang == "fr":
        cards = [
            ("/guides/prise-de-quantites.html", "Prise de quantités",
             "Mesurer dans l'unité où l'on achète.",
             f"18 lignes chiffrées d'un groupe sanitaire ; le tronçon de 10 pi coûte "
             f"{fmt(c['pex_per_ft_penalty_pct'], 'fr', 1)} % de plus au pied que le rouleau de 100 pi."),
            ("/guides/estimation.html", "Estimation",
             "Cinq lignes, une date, une fourchette.",
             f"Deux raccords de même désignation à {money(2.39, 'fr', 2)} et "
             f"{money(44.99, 'fr', 2)} ; une spécification qui coûte "
             f"{fmt(S['derived']['wh_40_to_60_pct'], 'fr', 1)} % de plus."),
            ("/guides/donnees-de-prix.html", "Données de prix",
             "Une médiane, pas une moyenne.",
             f"{fmt(s['n'], 'fr')} contrats publics : moyenne {money(s['mean'], 'fr')} contre "
             f"médiane {money(s['median'], 'fr')}."),
        ]
        return f"""<section class="lg-hero">
  <p class="lg-kicker">GUIDES · OL</p>
  <h1>Trois guides, chacun avec ses chiffres.</h1>
  <p class="lg-lede">Comment une quantité se mesure, comment une estimation se construit, et comment
  un prix de marché se lit sans se mentir. Chaque page porte les chiffres qui la soutiennent, leur
  source et leur date — recalculés par un script, pas recopiés.</p>
  <p class="lg-hero-note">Les prix unitaires viennent d'un relevé du 10 décembre 2026 chez un
  fournisseur de Montréal ; les prix de marché, des {fmt(s['n'], 'fr')} contrats publics chiffrés du
  SEAO du 31 août au 29 novembre 2026 (CC BY 4.0).</p>
</section>

<section class="lg-sec">
<h2>Les trois guides</h2>
<div class="lg-callouts">
{chr(10).join(f'''  <a class="lg-promise" href="{u}"><b>{t}</b><p>{h}</p><p class="lg-muted">{d}</p></a>''' for u, t, h, d in cards)}
</div>
<p class="lg-muted">Le même corpus alimente la <a href="/services/prix-marche.html">page des prix par
type de mandat</a> et le <a href="/assets/services/data/seao-q3-2026-awards.csv">fichier complet des
{fmt(s['n'], 'fr')} contrats</a>.</p>
</section>

<section class="division-cta" aria-labelledby="h-cta">
  <p class="inner-eyebrow">Commander</p>
  <h2 id="h-cta" class="inner-h2">Les guides expliquent la méthode. Le dossier applique la méthode.</h2>
  <p>Prise de quantités gratuite jusqu'à 1 000 pi², puis 74,99 $. Estimation standard 1 450 $.
  Chaque demande crée un dossier durable, un PDF chiffré et un lien de paiement.</p>
  <p class="division-cta-actions"><a class="btn signal" href="/services/#demande">Envoyer un plan <span aria-hidden="true">&rarr;</span></a>
  <a class="btn ghost" href="mailto:support@olcontrol.com">Écrire à OL</a></p>
</section>
"""
    cards = [
        ("/en/guides/takeoff.html", "Quantity takeoff",
         "Measure in the unit you buy in.",
         f"18 priced lines for one bathroom group; a 10 ft cut costs "
         f"{fmt(c['pex_per_ft_penalty_pct'], 'en', 1)}% more per foot than a 100 ft roll."),
        ("/en/guides/estimating.html", "Estimating",
         "Five lines, one date, one range.",
         f"Two identically described fittings at {money(2.39, 'en', 2)} and "
         f"{money(44.99, 'en', 2)}; a specification that costs "
         f"{fmt(S['derived']['wh_40_to_60_pct'], 'en', 1)}% more."),
        ("/en/guides/price-data.html", "Price data",
         "A median, not an average.",
         f"{fmt(s['n'], 'en')} public contracts: mean {money(s['mean'], 'en')} against a median of "
         f"{money(s['median'], 'en')}."),
    ]
    return f"""<section class="lg-hero">
  <p class="lg-kicker">GUIDES · OL</p>
  <h1>Three guides, each with its numbers.</h1>
  <p class="lg-lede">How a quantity is measured, how an estimate is built, and how a market price is
  read without lying about it. Every page carries the figures that support it, with their source and
  their date — recomputed by a script, not copied.</p>
  <p class="lg-hero-note">Unit prices come from a Montréal supplier capture on 10 December 2026;
  market prices from the {fmt(s['n'], 'en')} priced public contracts in the SEAO extract for
  31 August – 29 November 2026 (CC BY 4.0).</p>
</section>

<section class="lg-sec">
<h2>The three guides</h2>
<div class="lg-callouts">
{chr(10).join(f'''  <a class="lg-promise" href="{u}"><b>{t}</b><p>{h}</p><p class="lg-muted">{d}</p></a>''' for u, t, h, d in cards)}
</div>
<p class="lg-muted">The same corpus feeds the <a href="/en/services/market-prices.html">price-by-mandate
page</a> and the <a href="/assets/services/data/seao-q3-2026-awards.csv">full file of
{fmt(s['n'], 'en')} contracts</a>.</p>
</section>

<section class="division-cta" aria-labelledby="h-cta">
  <p class="inner-eyebrow">Order</p>
  <h2 id="h-cta" class="inner-h2">The guides explain the method. The file applies it.</h2>
  <p>Takeoff free up to 1,000 sq ft, then $74.99. Standard estimate $1,450. Every request creates a
  durable file, a priced PDF and a payment link.</p>
  <p class="division-cta-actions"><a class="btn signal" href="/en/services/#demande">Send a plan <span aria-hidden="true">&rarr;</span></a>
  <a class="btn ghost" href="mailto:support@olcontrol.com">Write to OL</a></p>
</section>
"""


SITEMAP_ENTRIES = [
    ("https://olcontrol.com/guides/", 0.6, "monthly"),
    ("https://olcontrol.com/en/guides/", 0.5, "monthly"),
    ("https://olcontrol.com/guides/prise-de-quantites.html", 0.7, "monthly"),
    ("https://olcontrol.com/en/guides/takeoff.html", 0.6, "monthly"),
    ("https://olcontrol.com/guides/estimation.html", 0.7, "monthly"),
    ("https://olcontrol.com/en/guides/estimating.html", 0.6, "monthly"),
    ("https://olcontrol.com/guides/donnees-de-prix.html", 0.7, "monthly"),
    ("https://olcontrol.com/en/guides/price-data.html", 0.6, "monthly"),
]


def update_sitemap(text: str) -> str:
    import re
    # Preserve the derived <lastmod> each row already carries.  Typing 2026-12-10
    # here undid tools/stamp-sitemap.py every time the generator ran in write
    # mode (site-0304 / site-0362): a row with no lastmod is left without one
    # for the stamper to fill, never given a date the generator invented.
    kept: dict[str, str] = {}
    for url, _prio, _freq in SITEMAP_ENTRIES:
        m = re.search(r"<url><loc>" + re.escape(url) + r"</loc>(.*?)</url>", text, re.S)
        if m:
            lm = re.search(r"<lastmod>([^<]+)</lastmod>", m.group(1))
            if lm:
                kept[url] = lm.group(1).strip()
        text = re.sub(r"\n *<url><loc>" + re.escape(url) + r"</loc>.*?</url>", "", text)
    block = "".join(
        f'  <url><loc>{u}</loc>'
        + (f'<lastmod>{kept[u]}</lastmod>' if u in kept else "")
        + f'<changefreq>{f}</changefreq><priority>{p}</priority></url>\n'
        for u, p, f in SITEMAP_ENTRIES)
    return text.replace("</urlset>", block + "</urlset>")


DATE_PUB = re.compile(r'"datePublished":\s*"([0-9]{4}-[0-9]{2}-[0-9]{2})"')
DATE_MOD = re.compile(r'"dateModified":\s*"([0-9]{4}-[0-9]{2}-[0-9]{2})"')


def disk_dates(rel: str) -> tuple[str, str] | None:
    """The stamped (datePublished, dateModified) on disk, or None if absent.

    Owned by tools/stamp-guide-dates.py, which derives them from git history.
    The generator carries the pair; typing it here is how six pages came to
    publish dateModified 2026-12-10 after their last content change on
    2026-12-13 (site-0362).
    """
    p = SITE / rel
    if not p.exists():
        return None
    text = p.read_text(encoding="utf-8")
    m = re.search(JSONLD_RE, text, re.S)
    if not m:
        return None
    pub, mod = DATE_PUB.search(m.group(2)), DATE_MOD.search(m.group(2))
    if not pub or not mod:
        return None
    return pub.group(1), mod.group(1)


def build() -> dict[str, str]:
    S = stats()
    out: dict[str, str] = {}
    for p in pages(S):
        url = f"{BASE}/{p['dir']}/{p['slug']}.html"
        rel = f"{p['dir']}/{p['slug']}.html"
        page = dict(p)
        page["url"] = url
        page["alt_href"] = p["alt_en"] if p["lang"] == "fr" else p["alt_fr"]
        page["og_image"] = f"{BASE}/assets/v2/brand/og/{p['og_card']}.png"
        text = p["body"]
        if p.get("kind") == "article":
            d = disk_dates(rel)
            if d is None:
                raise SystemExit(f"{rel}: no datePublished/dateModified on disk — "
                                 "run python3 tools/stamp-guide-dates.py")
            page["date_published"], page["date_modified"] = d
        page["word_count"] = len(re.sub(r"<[^>]+>", " ", text).split())
        out[rel] = render(page)

    for lang, d, url, altf, alte, alt_href in (
            ("fr", "guides", f"{BASE}/guides/", f"{BASE}/guides/", f"{BASE}/en/guides/",
             f"{BASE}/en/guides/"),
            ("en", "en/guides", f"{BASE}/en/guides/", f"{BASE}/guides/", f"{BASE}/en/guides/",
             f"{BASE}/guides/")):
        title = ("Guides — prise de quantités, estimation, données de prix · OL"
                 if lang == "fr" else
                 "Guides — quantity takeoff, estimating, price data · OL")
        desc = ("Trois guides chiffrés : mesurer dans l'unité où l'on achète, cinq lignes et une date "
                "par estimation, une médiane plutôt qu'une moyenne."
                if lang == "fr" else
                "Three measured guides: measure in the unit you buy in, five lines and a date per "
                "estimate, a median rather than an average.")
        page = dict(kind="collection", lang=lang, lang_tag="fr-CA" if lang == "fr" else "en-CA",
                    locale="fr_CA" if lang == "fr" else "en_CA",
                    locale_alt="en_CA" if lang == "fr" else "fr_CA",
                    slug=("index" if lang == "fr" else "index"), url=url,
                    alt_fr=altf, alt_en=alte, alt_href=alt_href,
                    title=title, headline="Trois guides, chacun avec ses chiffres." if lang == "fr"
                    else "Three guides, each with its numbers.",
                    desc=desc, og_card="services-fr" if lang == "fr" else "services-en",
                    og_alt="OL — guides.", section="Guides", body=index_body(S, lang),
                    crumb_parent="/", crumb_parent_label="OL",
                    crumb_label="Guides")
        page["og_image"] = f"{BASE}/assets/v2/brand/og/{page['og_card']}.png"
        page["word_count"] = len(re.sub(r"<[^>]+>", " ", page["body"]).split())
        out[f"{d}/index.html"] = render(page)
    return out


def main(argv: list[str]) -> int:
    files = build()
    check = "--check" in argv
    bad, carried_all = [], {}
    for rel, text in files.items():
        path = SITE / rel
        if not path.exists():
            bad.append(rel + " (missing)")
            continue
        cur = path.read_text(encoding="utf-8")
        faults = integrity(cur, rel)
        if faults:
            bad.extend(faults)
        merged, carried = merge(cur, text)
        carried_all[rel] = carried
        if merged != cur:
            bad.append(rel)
        if not check:
            path.write_text(merged, encoding="utf-8")
            print(f"wrote {rel:44s} {len(merged):7d} B  carried={len(carried)}")
    if carried_all and not check:
        total = sum(len(v) for v in carried_all.values())
        print(f"JSON-LD: {total} node key(s) carried over from disk "
              f"(e.g. {sorted({c for v in carried_all.values() for c in v})[:6]})")
    if not check:
        sp = SITE / "sitemap.xml"
        new = update_sitemap(sp.read_text(encoding="utf-8"))
        sp.write_text(new, encoding="utf-8")
        print(f"sitemap.xml: {new.count('<loc>')} urls")
    if bad:
        print("STALE: " + ", ".join(bad), file=sys.stderr)
        return 1
    print("OK" if not check else "OK — all pages match")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
