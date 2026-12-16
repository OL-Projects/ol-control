#!/usr/bin/env python3
"""Render the per-division OG / social cards (1200x630) for olcontrol.com.

One card per division per language: services, leads, data, partners x FR/EN.
The card is drawn by Chrome from the site's own fonts and colour tokens, so a
card cannot drift from the site it advertises.

  python3 tools/og-cards.py            # render into assets/v2/brand/og/
  python3 tools/og-cards.py --verify   # re-check the PNGs already on disk

Every card is proved before it counts:
  * the page itself reports (document.fonts + getBoundingClientRect) that the
    fonts loaded and that every text block sits inside the safe area;
  * the PNG is re-opened and must be exactly 1200x630, carry ink, keep the
    outer 24 px frame pure background (no clipped text), and differ from its
    sibling in the other language.

Chrome is always launched with its own --user-data-dir (doctrine
HEADLESS-RENDER-OWNS-ITS-PROFILE-2026-12-07: sharing the live profile fails at
random on the second render).
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
BRAND = SITE / "assets/v2/brand"
OUT = BRAND / "og"
FONTS = SITE / "assets/v2/fonts"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

W, H = 1200, 630
SAFE = {"x0": 72, "y0": 48, "x1": W - 72, "y1": H - 48}
BG = "#f4f1e9"

PAPER, INK, SLATE, RULE, SIGNAL, RULE_STRONG = "#f4f1e9", "#10161a", "#586470", "#d8d1c1", "#b34422", "#8a8578"
SIGNAL_RGB = (179, 68, 34)
BG_RGB = (244, 241, 233)

CARDS = [
    dict(slug="services-fr", division="services", url="olcontrol.com/services",
         eyebrow="OL / SERVICES", lang="fr-CA", locale="fr_CA",
         title=["Des plans.", "Des chiffres."],
         foot="Prise de quantités · Estimation · Audit — prix fixe, 24 à 48 h"),
    dict(slug="services-en", division="services", url="olcontrol.com/en/services",
         eyebrow="OL / SERVICES", lang="en-CA", locale="en_CA",
         title=["Drawings in.", "Numbers out."],
         foot="Takeoff · Estimate · Audit — fixed price, 24 to 48 h"),
    dict(slug="leads-fr", division="leads", url="olcontrol.com/leads",
         eyebrow="OL / LEADS", lang="fr-CA", locale="fr_CA",
         title=["Les projets avant", "qu'ils ne cherchent", "un estimateur."],
         foot="Permis Montréal et Laval · fiches projet · enrichissement vérifié"),
    dict(slug="leads-en", division="leads", url="olcontrol.com/en/leads",
         eyebrow="OL / LEADS", lang="en-CA", locale="en_CA",
         title=["The projects before", "they look for", "an estimator."],
         foot="Montreal and Laval permits · project sheets · verified enrichment"),
    dict(slug="data-fr", division="data", url="olcontrol.com/data",
         eyebrow="OL / DATA", lang="fr-CA", locale="fr_CA",
         title=["Le prix, la quantité,", "le lieu. La même ligne."],
         foot="Index des prix · bibliothèque de quantités · fournisseurs · géographie"),
    dict(slug="data-en", division="data", url="olcontrol.com/en/data",
         eyebrow="OL / DATA", lang="en-CA", locale="en_CA",
         title=["The price, the quantity,", "the place. One line."],
         foot="Price index · quantity library · suppliers · geography"),
    dict(slug="partners-fr", division="partners", url="olcontrol.com/partners",
         eyebrow="OL / PARTENAIRES", lang="fr-CA", locale="fr_CA",
         title=["Revendez la prise de", "quantités. Gardez", "la marge."],
         foot="25 % sous le prix public · entrepreneurs, architectes, développeurs"),
    dict(slug="partners-en", division="partners", url="olcontrol.com/en/partners",
         eyebrow="OL / PARTNERS", lang="en-CA", locale="en_CA",
         title=["Resell quantity", "takeoffs. Keep", "the margin."],
         foot="25% below public price · contractors, architects, developers"),
    dict(slug="proof-fr", division="proof", url="olcontrol.com/preuves",
         eyebrow="OL / PREUVE", lang="fr-CA", locale="fr_CA",
         title=["Chaque source,", "mesurée."],
         foot="Statut · octets · SHA-256 · à chaque déploiement"),
    dict(slug="proof-en", division="proof", url="olcontrol.com/en/proof",
         eyebrow="OL / PROOF", lang="en-CA", locale="en_CA",
         title=["Every source,", "measured."],
         foot="Status · bytes · SHA-256 · on every deploy"),
    dict(slug="guides-fr", division="guides", url="olcontrol.com/guides",
         eyebrow="OL / GUIDES", lang="fr-CA", locale="fr_CA",
         title=["Trois guides.", "Chiffres datés."],
         foot="Mesurer · estimer · lire les prix adjugés — source et date par ligne"),
    dict(slug="guides-en", division="guides", url="olcontrol.com/en/guides",
         eyebrow="OL / GUIDES", lang="en-CA", locale="en_CA",
         title=["Three guides.", "Dated numbers."],
         foot="Measure · estimate · read award prices — a source and a date per line"),
    dict(slug="guides-takeoff-fr", division="guides-takeoff", url="olcontrol.com/guides/prise-de-quantites",
         eyebrow="OL / GUIDE", lang="fr-CA", locale="fr_CA",
         title=["Mesurer dans", "l'unité où", "l'on achète."],
         foot="Prise de quantités · 18 lignes chiffrées · prix du 10 décembre 2026"),
    dict(slug="guides-takeoff-en", division="guides-takeoff", url="olcontrol.com/en/guides/takeoff",
         eyebrow="OL / GUIDE", lang="en-CA", locale="en_CA",
         title=["Measure in the", "unit you", "buy in."],
         foot="Quantity takeoff · 18 priced lines · prices of 10 December 2026"),
    dict(slug="guides-estimating-fr", division="guides-estimating", url="olcontrol.com/guides/estimation",
         eyebrow="OL / GUIDE", lang="fr-CA", locale="fr_CA",
         title=["Cinq lignes.", "Une date.", "Une fourchette."],
         foot="Estimation · matériaux datés · contrôle par les prix adjugés"),
    dict(slug="guides-estimating-en", division="guides-estimating", url="olcontrol.com/en/guides/estimating",
         eyebrow="OL / GUIDE", lang="en-CA", locale="en_CA",
         title=["Five lines.", "One date.", "One range."],
         foot="Estimating · dated materials · checked against award prices"),
    dict(slug="guides-price-fr", division="guides-price", url="olcontrol.com/guides/donnees-de-prix",
         eyebrow="OL / GUIDE", lang="fr-CA", locale="fr_CA",
         title=["Une médiane,", "pas une", "moyenne."],
         foot="39 453 contrats SEAO · médiane 63 500 $ · CC BY 4.0"),
    dict(slug="guides-price-en", division="guides-price", url="olcontrol.com/en/guides/price-data",
         eyebrow="OL / GUIDE", lang="en-CA", locale="en_CA",
         title=["A median,", "not an", "average."],
         foot="39,453 SEAO contracts · median $63,500 · CC BY 4.0"),
    dict(slug="spec-collisions-en", division="specimen", url="olcontrol.com/en/specimens/catalogue-name-collisions.html",
         eyebrow="OL / SPECIMEN", lang="en-CA", locale="en_CA",
         title=["Two products,", "one name."],
         foot="113 collisions · 1,791 SKUs · up to 63.3× apart"),
    dict(slug="spec-package-en", division="specimen", url="olcontrol.com/en/specimens/package-length-cost.html",
         eyebrow="OL / SPECIMEN", lang="en-CA", locale="en_CA",
         title=["The longest", "package isn't", "always cheapest."],
         foot="23 controlled groups · dated capture · basket arithmetic"),
    dict(slug="spec-ev-charger-en", division="specimen", url="olcontrol.com/en/specimens/ev-charger-takeoff-1000273230.html",
         eyebrow="OL / SPECIMEN", lang="en-CA", locale="en_CA",
         title=["A live tender,", "measured", "line by line."],
         foot="CanadaBuys 1000273230 · 24 lines · 7 quantified · 17 open"),
    dict(slug="spec-diptera-en", division="specimen", url="olcontrol.com/en/specimens/diptera-collections-takeoff-esc-2627-143.html",
         eyebrow="OL / SPECIMEN", lang="en-CA", locale="en_CA",
         title=["16 lines that", "refused to be", "measured."],
         foot="Tender ESC-2627-143 (AAFC) · 30 lines · 14 quantified · 16 open"),
    # site-0446: three specimens (Chambly roof, Prince Albert washroom floor,
    # Halifax carpet) each have a FR+EN page but no dedicated card -- og-audit's
    # ARTICLES map fell back to the shared guides-takeoff-fr/en card, so all
    # three advertised the takeoff GUIDE, not their own tender, in every social
    # unfurl. Each gets its own card, same family as the other specimen cards.
    dict(slug="spec-chambly-fr", division="specimen", url="olcontrol.com/specimens/prise-de-quantites-chambly-toiture.html",
         eyebrow="OL / SPÉCIMEN", lang="fr-CA", locale="fr_CA",
         title=["Une toiture.", "19 lignes.", "Zéro devinée."],
         foot="Parcs Canada 5P468-26-0300/A · 19 lignes · 14 chiffrées · 5 ouvertes"),
    dict(slug="spec-chambly-en", division="specimen", url="olcontrol.com/en/specimens/chambly-roof-takeoff.html",
         eyebrow="OL / SPECIMEN", lang="en-CA", locale="en_CA",
         title=["A roof takeoff.", "19 lines.", "None guessed."],
         foot="Parks Canada 5P468-26-0300/A · 19 lines · 14 quantified · 5 open"),
    dict(slug="spec-prince-albert-fr", division="specimen", url="olcontrol.com/specimens/prise-de-quantites-prince-albert-planchers.html",
         eyebrow="OL / SPÉCIMEN", lang="fr-CA", locale="fr_CA",
         title=["Zéro plan.", "21 lignes.", "Rien deviné."],
         foot="Parcs Canada 5P468-26-0291/A · 21 lignes · 14 fermées · 7 ouvertes"),
    dict(slug="spec-prince-albert-en", division="specimen", url="olcontrol.com/en/specimens/prince-albert-washroom-floor-takeoff.html",
         eyebrow="OL / SPECIMEN", lang="en-CA", locale="en_CA",
         title=["No drawings.", "21 lines.", "Nothing guessed."],
         foot="Parks Canada 5P468-26-0291/A · 21 lines · 14 closed · 7 open"),
    dict(slug="spec-halifax-fr", division="specimen", url="olcontrol.com/specimens/prise-de-quantites-halifax-tapis.html",
         eyebrow="OL / SPÉCIMEN", lang="fr-CA", locale="fr_CA",
         title=["Un total imprimé.", "16 lignes.", "Décomposées quand même."],
         foot="MDN W0100-19174579 · 16 lignes · 10 fermées · 6 ouvertes"),
    dict(slug="spec-halifax-en", division="specimen", url="olcontrol.com/en/specimens/halifax-carpet-takeoff-w0100-19174579.html",
         eyebrow="OL / SPECIMEN", lang="en-CA", locale="en_CA",
         title=["One printed total.", "16 lines.", "Broken out anyway."],
         foot="DND W0100-19174579 · 16 lines · 10 closed · 6 open"),
    # site-0475: the Jasper Cultural Use Area specimen (revenue-0433) shipped after
    # site-0446 and carried the same defect og-audit exists to catch: no entry in
    # this file or in og-audit.py's ARTICLES map, so the page fell through to the
    # shared guides-takeoff-fr/en card and advertised the GUIDE, not this tender --
    # measured live: both pages' og:image named guides-takeoff-{fr,en}.png.
    dict(slug="spec-jasper-fr", division="specimen", url="olcontrol.com/specimens/prise-de-quantites-jasper-0433.html",
         eyebrow="OL / SPÉCIMEN", lang="fr-CA", locale="fr_CA",
         title=["Trois abris.", "36 lignes.", "27 fermées."],
         foot="Parcs Canada 5P468-26-0343/A · 36 lignes · 27 fermées · 9 ouvertes"),
    dict(slug="spec-jasper-en", division="specimen", url="olcontrol.com/en/specimens/jasper-cultural-use-area-takeoff-5p468-26-0343.html",
         eyebrow="OL / SPECIMEN", lang="en-CA", locale="en_CA",
         title=["Three shelters.", "36 lines.", "27 closed."],
         foot="Parks Canada 5P468-26-0343/A · 36 lines · 27 closed · 9 open"),
    # revenue-0504: the DFO Blocking Wharf Repairs specimen (30008647, Eastern Passage NS).
    # Same defect class site-0475 fixed: a new specimen with no card entry of its own
    # falls through to the shared guides-takeoff card and advertises the guide.
    dict(slug="spec-eastern-passage-fr", division="specimen", url="olcontrol.com/specimens/prise-de-quantites-eastern-passage-0504.html",
         eyebrow="OL / SPÉCIMEN", lang="fr-CA", locale="fr_CA",
         title=["35 lignes.", "12 fermées.", "23 déclarées ouvertes."],
         foot="MPO 30008647 · 35 lignes · 12 fermées · 23 ouvertes"),
    dict(slug="spec-eastern-passage-en", division="specimen", url="olcontrol.com/en/specimens/eastern-passage-blocking-wharf-takeoff-30008647.html",
         eyebrow="OL / SPECIMEN", lang="en-CA", locale="en_CA",
         title=["35 lines.", "12 closed.", "23 declared open."],
         foot="DFO 30008647 · 35 lines · 12 closed · 23 open"),
]

MARK = (
    '<svg width="46" height="46" viewBox="0 0 120 120" aria-hidden="true">'
    '<rect width="120" height="120" rx="24" fill="#10161A"/>'
    '<circle cx="50" cy="60" r="28" fill="none" stroke="#F4F1E9" stroke-width="15"/>'
    '<rect x="75" y="75" width="15" height="15" fill="#B34422"/></svg>'
)

CSS = f"""
@font-face {{ font-family:"Instrument Sans"; src:url(data:font/woff2;base64,{base64.b64encode((FONTS/'instrument-sans-latin.woff2').read_bytes()).decode()}) format("woff2"); font-weight:100 900; font-style:normal; font-display:block; }}
@font-face {{ font-family:"Plex Mono"; src:url(data:font/woff2;base64,{base64.b64encode((FONTS/'plex-mono-400.woff2').read_bytes()).decode()}) format("woff2"); font-weight:400; font-style:normal; font-display:block; }}
@font-face {{ font-family:"Plex Mono"; src:url(data:font/woff2;base64,{base64.b64encode((FONTS/'plex-mono-500.woff2').read_bytes()).decode()}) format("woff2"); font-weight:500; font-style:normal; font-display:block; }}
* {{ box-sizing:border-box; margin:0; padding:0; }}
html,body {{ width:{W}px; height:{H}px; overflow:hidden; }}
body {{ background:{BG}; color:{INK}; font-family:"Instrument Sans",sans-serif;
        -webkit-font-smoothing:antialiased; text-rendering:geometricPrecision; }}
.card {{ position:relative; width:{W}px; height:{H}px; padding:56px 72px 48px; display:flex; flex-direction:column; }}
.head {{ display:flex; align-items:center; gap:16px; }}
.eyebrow {{ font-family:"Plex Mono",monospace; font-weight:500; font-size:14px; letter-spacing:.16em;
            text-transform:uppercase; color:{SLATE}; }}
.head .url {{ margin-left:auto; font-family:"Plex Mono",monospace; font-size:14px; letter-spacing:.04em; color:{RULE_STRONG}; }}
.titles {{ margin-top:auto; margin-bottom:auto; padding:26px 0; }}
.tl {{ font-weight:600; font-size:92px; line-height:1.03; letter-spacing:-.028em; color:{INK};
       white-space:nowrap; }}
.tl.dim {{ color:{INK}; }}
.foot {{ border-top:1px solid {RULE}; padding-top:18px; display:flex; align-items:baseline; gap:12px; }}
.sq {{ width:9px; height:9px; background:{SIGNAL}; flex:none; transform:translateY(-2px); }}
.foot span {{ font-family:"Plex Mono",monospace; font-size:18px; letter-spacing:.005em; color:{SLATE}; }}
.rule-signal {{ position:absolute; left:0; top:0; width:100%; height:6px; background:{SIGNAL}; }}
#ogreport {{ position:absolute; left:-9999px; top:0; font-family:monospace; }}
"""

JS = r"""
(function () {
  var MIN = 46;
  function fit() {
    var boxes = [].slice.call(document.querySelectorAll('.tl'));
    var maxW = %(maxw)d;
    boxes.forEach(function (el) {
      var size = 92;
      el.style.fontSize = size + 'px';
      while (el.scrollWidth > maxW && size > MIN) {
        size -= 2;
        el.style.fontSize = size + 'px';
      }
    });
    var blocks = boxes.map(function (el) {
      var r = el.getBoundingClientRect();
      var t = el.firstChild.getBoundingClientRect();
      return {id: el.dataset.line,
              bx0: r.left, by0: r.top, bx1: r.right, by1: r.bottom,
              x0: t.left, y0: t.top, x1: t.right, y1: t.bottom,
              fs: parseFloat(getComputedStyle(el).fontSize),
              overflow: el.scrollWidth > maxW || t.right > maxW + 72 + 0.5};
    });
    var foot = document.querySelector('.foot span');
    var fr = foot.getBoundingClientRect();
    blocks.push({id: 'foot', x0: fr.left, y0: fr.top, x1: fr.right, y1: fr.bottom,
                 fs: parseFloat(getComputedStyle(foot).fontSize),
                 overflow: foot.scrollWidth > foot.clientWidth});
    var loaded = [];
    document.fonts.forEach(function (f) { loaded.push([f.family, f.weight, f.status]); });
    var report = {
      fontsReady: document.fonts.status,
      sansLoaded: document.fonts.check('600 92px "Instrument Sans"'),
      monoLoaded: document.fonts.check('500 14px "Plex Mono"'),
      fontFaces: loaded,
      blocks: blocks,
      bodyScroll: [document.body.scrollWidth, document.body.scrollHeight],
      sw: [document.documentElement.scrollWidth, document.documentElement.scrollHeight]
    };
    var pre = document.createElement('pre');
    pre.id = 'ogreport';
    pre.textContent = 'OGCARD-REPORT ' + JSON.stringify(report) + ' END-REPORT';
    document.body.appendChild(pre);
    document.title = 'OGCARD-OK';
  }
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(fit).catch(fit);
  } else { setTimeout(fit, 300); }
})();
""" % {"maxw": W - 2 * 72}


def html_for(c: dict) -> str:
    lines = "\n".join(
        f'<div class="tl" data-line="L{i}"><span class="tt">{t}</span></div>'
        for i, t in enumerate(c["title"])
    )
    return f"""<!doctype html>
<html lang="{c['lang']}"><head><meta charset="utf-8"><title>OG</title>
<style>{CSS}</style></head>
<body>
<div class="card" data-card="{c['slug']}">
  <div class="rule-signal"></div>
  <div class="head">{MARK}<div class="eyebrow">{c['eyebrow']}</div><div class="url">{c['url']}</div></div>
  <div class="titles">{lines}</div>
  <div class="foot"><div class="sq"></div><span>{c['foot']}</span></div>
</div>
<script>{JS}</script>
</body></html>"""


def chrome(*args: str) -> subprocess.CompletedProcess:
    udir = tempfile.mkdtemp(prefix="ol-og-chrome-")
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
           "--force-device-scale-factor=1", "--no-first-run", "--no-default-browser-check",
           "--disable-extensions", "--disable-background-networking",
           f"--user-data-dir={udir}", *args]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120)


def render(c: dict, tmp: Path) -> tuple[dict, bytes]:
    page = tmp / f"{c['slug']}.html"
    page.write_text(html_for(c), encoding="utf-8")
    url = page.as_uri()

    dump = chrome("--virtual-time-budget=4000", "--dump-dom", url)
    # The marker also appears inside the <script> source; only the serialised
    # <pre id="ogreport"> is the renderer's own report, so match that element.
    m = re.search(r'<pre id="ogreport">OGCARD-REPORT (.*?) END-REPORT</pre>', dump.stdout, re.S)
    if not m:
        raise SystemExit(f"{c['slug']}: page produced no report (chrome rc={dump.returncode})\n"
                         f"{(dump.stderr or '')[-800:]}")
    report = json.loads(m.group(1))

    png = tmp / f"{c['slug']}.png"
    shot = chrome(f"--window-size={W},{H}", "--virtual-time-budget=4000",
                  f"--screenshot={png}", url)
    if shot.returncode != 0 or not png.exists():
        raise SystemExit(f"{c['slug']}: screenshot failed rc={shot.returncode} {(shot.stderr or '')[-400:]}")
    return report, png.read_bytes()


def check_page(c: dict, report: dict) -> list[str]:
    bad = []
    if report["fontsReady"] != "loaded":
        bad.append(f"fontsReady={report['fontsReady']}")
    if not report["sansLoaded"]:
        bad.append("Instrument Sans not available to the renderer")
    if not report["monoLoaded"]:
        bad.append("Plex Mono not available to the renderer")
    for b in report["blocks"]:
        if b["x0"] < SAFE["x0"] - 0.5 or b["x1"] > SAFE["x1"] + 0.5:
            bad.append(f"{b['id']} horizontal out of safe area: {b['x0']:.1f}..{b['x1']:.1f}")
        if b["y0"] < SAFE["y0"] - 0.5 or b["y1"] > SAFE["y1"] + 0.5:
            bad.append(f"{b['id']} vertical out of safe area: {b['y0']:.1f}..{b['y1']:.1f}")
        if b["overflow"]:
            bad.append(f"{b['id']} still overflows at min size ({b['fs']:.0f}px)")
    if report["sw"] != [W, H]:
        bad.append(f"document scroll box {report['sw']} != {[W, H]}")
    for b in report["blocks"]:
        if b["id"] != "foot" and b["fs"] < 60:
            bad.append(f"{b['id']} shrank to {b['fs']:.0f}px — copy too long for the card")
    return bad


def check_png(name: str, data: bytes) -> list[str]:
    from io import BytesIO
    from PIL import Image, ImageChops

    bad = []
    im = Image.open(BytesIO(data)).convert("RGB")
    if im.size != (W, H):
        bad.append(f"{name}: size {im.size} != {(W, H)}")
        return bad
    # the design's one full-bleed element is the 6px signal rule at the very top;
    # it must be exactly signal, and it is the only ink allowed in the outer frame.
    px = im.load()
    for y in range(6):
        for x in (0, W // 2, W - 1):
            if px[x, y] != SIGNAL_RGB:
                bad.append(f"{name}: top rule is not signal at ({x},{y})")
                break
    bg = Image.new("RGB", im.size, (244, 241, 233))
    diff = ImageChops.difference(im, bg)
    inked = sum(1 for px in diff.getdata() if px != (0, 0, 0))
    ratio = inked / float(W * H)
    if not (0.005 <= ratio <= 0.35):
        bad.append(f"{name}: ink ratio {ratio:.4f} outside 0.005..0.35 (blank or solid card)")
    # Below the top rule, the outer 24px frame must be pure background -> proves
    # nothing was clipped at an edge and no stray band was painted.
    edge = 0
    for x in range(W):
        for y in list(range(6, 24)) + list(range(H - 24, H)):
            if px[x, y] != (244, 241, 233):
                edge += 1
    for y in range(24, H - 24):
        for x in list(range(0, 24)) + list(range(W - 24, W)):
            if px[x, y] != (244, 241, 233):
                edge += 1
    if edge:
        bad.append(f"{name}: {edge} non-background pixels in the 24px outer frame (clipping)")
    return bad


def open_png(data: bytes):
    from io import BytesIO
    from PIL import Image
    return Image.open(BytesIO(data)).convert("RGB")


def main(argv: list[str]) -> int:
    verify_only = "--verify" in argv
    # --only slug[,slug] re-renders a subset. Re-rendering a card that is already
    # live changes its bytes and therefore every page's receipt for no visual
    # reason; the filter exists so adding one division cannot churn the rest.
    only: set[str] = set()
    if "--only" in argv:
        only = {s.strip() for s in argv[argv.index("--only") + 1].split(",") if s.strip()}
    cards = [c for c in CARDS if not only or c["slug"] in only]
    if only:
        unknown = only - {c["slug"] for c in CARDS}
        if unknown:
            print(f"FAIL: unknown card slug(s): {sorted(unknown)}", file=sys.stderr)
            return 1
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="ol-og-cards-"))
    fails: list[str] = []
    results: list[dict] = []
    rendered: dict[str, object] = {}

    if not verify_only:
        for c in cards:
            # A headless screenshot can capture a half-painted frame (measured:
            # one card came out with a stray 6px signal band at y=602 that a
            # fresh render does not reproduce). So: render, check the PNG, retry
            # a bounded number of times, then require two consecutive renders to
            # be byte-identical -- an unstable card is not a card.
            prev: bytes | None = None
            good: tuple[bytes, dict] | None = None
            attempt = 0
            while attempt < 6:
                attempt += 1
                report, data = render(c, tmp)
                problems = check_page(c, report) + check_png(c["slug"], data)
                if problems:
                    prev = None
                    print(f"  retry {c['slug']} #{attempt}: {problems[0]}")
                    continue
                if prev == data:
                    good = (data, report)
                    break
                prev = data
            if good is None:
                fails.append(f"{c['slug']}: no byte-stable passing render in {attempt} attempts")
                continue
            data, report = good
            (OUT / f"{c['slug']}.png").write_bytes(data)
            rendered[c["slug"]] = data
            results.append({"slug": c["slug"], "report": report,
                            "bytes": len(data)})
            print(f"rendered {c['slug']:14s} {len(data):7d} B  "
                  f"title={report['blocks'][0]['fs']:.0f}px  "
                  f"lines={[round(b['fs']) for b in report['blocks'] if b['id'] != 'foot']}")
    else:
        for c in cards:
            p = OUT / f"{c['slug']}.png"
            if not p.exists():
                fails.append(f"{c['slug']}: missing {p}")
                continue
            rendered[c["slug"]] = p.read_bytes()

    # PNG-level checks, both modes
    for c in cards:
        if c["slug"] in rendered:
            fails += check_png(c["slug"], rendered[c["slug"]])

    # every card must be distinct from the other language of the same division
    from PIL import ImageChops
    for division in dict.fromkeys(c["division"] for c in cards):
        if division + "-fr" in rendered and division + "-en" in rendered:
            a = open_png(rendered[division + "-fr"])
            b = open_png(rendered[division + "-en"])
            diff = ImageChops.difference(a, b)
            changed = sum(1 for px in diff.getdata() if px != (0, 0, 0))
            if changed < 5000:
                fails.append(f"{division}: FR and EN cards differ in only {changed} px")
            else:
                print(f"distinct  {division:9s} FR vs EN: {changed} px differ")

    summary = {"cards": [r["slug"] for r in results], "fails": fails,
               "out": str(OUT)}
    (tmp / "og-cards-report.json").write_text(json.dumps({"summary": summary, "runs": results}, indent=1))
    print(json.dumps(summary))
    if fails:
        print("FAIL:\n  " + "\n  ".join(fails), file=sys.stderr)
        return 1
    print(f"OK — {len(rendered)} cards, all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
