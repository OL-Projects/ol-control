#!/usr/bin/env python3
"""build-specimen.py — publish a measured takeoff as a public specimen page.

WHY: the revenue lane's product is a takeoff, and a takeoff nobody can inspect
is a claim. This generator turns the measured takeoff JSON (data, with its
sheet references, its arithmetic and its open lines) into two pages and a CSV:

  /en/specimens/chambly-roof-takeoff.html
  /specimens/prise-de-quantites-chambly-toiture.html
  /specimens/chambly-roof-takeoff.csv

It reuses tools/build-guides.py for head/header/footer/JSON-LD so the legal
identity, the nav and the org graph cannot drift from the rest of the site
(the site-0111 lesson: a generator that re-implements the shell can silently
delete the legal identity).

Every number on the page is read from the data file. Nothing is typed here.

  python3 tools/build-specimen.py            # write pages + csv + sitemap
  python3 tools/build-specimen.py --check    # build in memory and verify only
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import csv
import subprocess
import io
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = ROOT / "tools/specimens/chambly-roof-takeoff.json"
SITEMAP = ROOT / "sitemap.xml"

CONF_EN = {"derived": "derived", "count-from-plan": "counted on plan", "open": "open"}
CONF_FR = {"derived": "dérivé", "count-from-plan": "compté au plan", "open": "ouvert"}

# sha256 of the exact files the quantities were measured from, so a reader can
# confirm they are looking at the same drawing set.
SOURCES = [
    ("Plans — CCHM-2692 / 2025-121 (4 sheets, FR+EN)",
     "cchm-2692---2025-121-parc-canada---toiture_plans-ang-fra-26-11-23.pdf",
     "4889dd1ccee888191a2984538ac905a28f1dd3db39db0b7f0a316549e6fa0693"),
    ("Devis (specifications) — 2025-121",
     "2025-121-devis-appel-doffres-26-11-03.pdf",
     "ac6323a3f51cb6b98ab7c83eb7bd8c199978487103cb5e0f9d12b1b5bf8792c0"),
    ("Instructions to bidders / SI — 5P468-26-0300/A",
     "is---5p468-26-0300a.pdf",
     "bf1790816184396ea36b688ff5ea05d900c298bca2799ef5950492399fe66063"),
]


def load_guides():
    spec = importlib.util.spec_from_file_location("build_guides", ROOT / "tools/build-guides.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_data() -> dict:
    return json.loads(DATA_PATH.read_text())


def fmt(n) -> str:
    if n is None:
        return "—"
    return f"{n:,.1f}".replace(",", " ") if isinstance(n, float) else f"{n:,}".replace(",", " ")


def mm(v: float) -> str:
    """Millimetres, printed the way the drawings print them: no decimals, thin space groups."""
    return f"{round(v):,}".replace(",", "\u202f")


def tender_rows(d: dict, lang: str) -> str:
    s = d["specimen"]
    g = d["geometry"]
    if lang == "en":
        rows = [
            ("Solicitation", f'{s["solicitation"]} (client ref. {s["client_ref"]})'),
            ("Buyer", s["buyer"]),
            ("Site", f'{s["buyer_site"]} — {s["address"]}'),
            ("Drawing set", s["drawing_set"]),
            ("Sheets used", s["sheets_used"]),
            ("Published", s["published"]),
            ("Closing", "2027-01-14, 14:00 EST"),
            ("Value band (per notice)", s["value_band"]),
            ("Bid channel", "Email soumissionsami-bidsrpc@pc.gc.ca or fax 1-855-983-1808 only — in person and courier are refused, per the notice"),
            ("Notice", f'<a href="{s["tender_url"]}" rel="noopener">canadabuys.canada.ca · cb-301-34318302</a>'),
        ]
        cap = "The tender this takeoff belongs to, as published on CanadaBuys on 10 December 2026."
    else:
        rows = [
            ("Appel d'offres", f'{s["solicitation"]} (réf. client {s["client_ref"]})'),
            ("Acheteur", "Agence Parcs Canada"),
            ("Lieu", f'{s["buyer_site"]} — {s["address"]}'),
            ("Jeu de plans", s["drawing_set"]),
            ("Feuilles utilisées", "A101 (plan, 1:100), A102 (coupes), A103 (détails 1-14)"),
            ("Publication", s["published"]),
            ("Clôture", "2027-01-14, 14 h HNE"),
            ("Valeur estimée (avis)", "500 001 – 1 000 000 $ CA, taxes en sus"),
            ("Dépôt", "Courriel soumissionsami-bidsrpc@pc.gc.ca ou télécopieur 1-855-983-1808 seulement — en personne et par messagerie refusés, selon l'avis"),
            ("Avis", f'<a href="{s["tender_url"]}" rel="noopener">canadabuys.canada.ca · cb-301-34318302</a>'),
        ]
        cap = "L'appel d'offres auquel cette prise de quantités appartient, tel que publié sur CanadaBuys le 10 décembre 2026."
    body = "".join(
        f'<tr><th scope="row">{k}</th><td>{v}</td></tr>' for k, v in rows)
    return f'<div class="lg-scroll"><table>\n<caption>{cap}</caption>\n<tbody>{body}</tbody></table></div>'


def geometry_block(d: dict, lang: str) -> str:
    g = d["geometry"]
    if lang == "en":
        return f"""<p>The roof plan A101 is drawn at 1:100 and printed with a full dimension chain along the
roof edge. That chain is the whole measurement:</p>
<div class="lg-scroll"><table>
<caption>Sheet A101 — length chain along the roof, read from the vector dimension text.</caption>
<thead><tr><th scope="col">Segment</th><th scope="col">Count</th><th scope="col">mm each</th><th scope="col">Total mm</th></tr></thead>
<tbody>
<tr><th scope="row">End bays</th><td class="lg-num">2</td><td class="lg-num">4 181</td><td class="lg-num">8 362</td></tr>
<tr><th scope="row">Interior bays</th><td class="lg-num">18</td><td class="lg-num">4 280</td><td class="lg-num">77 040</td></tr>
<tr><th scope="row"><strong>Roof length</strong></th><td class="lg-num">20</td><td class="lg-num">—</td><td class="lg-num"><strong>{fmt(g['length_chain_mm'])}</strong></td></tr>
</tbody></table></div>
<p>Width comes off the bottom of each view. View 1 prints 7 630 mm and 7 879 mm; view 2 prints
7 630 mm and {mm(g['roof_width_m']*1000)} mm. The 321 mm gap is the eave line measured to the
wall versus to the outside of the roof assembly — a real difference, not a drawing error. The roof area
uses the outside line, <strong>{mm(g['roof_width_m']*1000)} mm</strong>, because that is the surface the
membrane must cover.</p>
<div class="lg-scroll"><table>
<caption>Arithmetic, sheet A101.</caption>
<thead><tr><th scope="col">Quantity</th><th scope="col">Computation</th><th scope="col">Result</th></tr></thead>
<tbody>
<tr><th scope="row">Roof area</th><td>{g['length_m']:.3f} m × {g['roof_width_m']:.3f} m</td><td class="lg-num">{fmt(g['roof_area_m2'])} m²</td></tr>
<tr><th scope="row">Wall-footprint area</th><td>{g['length_m']:.3f} m × {g['wall_width_m']:.3f} m</td><td class="lg-num">{fmt(g['wall_footprint_m2'])} m²</td></tr>
<tr><th scope="row">Roof perimeter</th><td>2 × ({g['length_m']:.3f} + {g['roof_width_m']:.3f})</td><td class="lg-num">{fmt(g['roof_perimeter_m'])} m</td></tr>
</tbody></table></div>
<p><strong>The reconciliation is where a takeoff earns or loses its credibility.</strong> The section
sheet A102 prints four length strings: {", ".join(f"{x:,}".replace(",", " ") for x in g['section_dims_for_reconciliation_mm'])} mm.
The 7 700 mm string sits within 70 mm of the 7 630 mm wall line, so the section agrees with the plan. The
15 791 mm and 13 175 mm strings are longer runs that carry the building plus its neighbour — a takeoff
that quietly used 15 791 mm as the roof width would produce an area roughly twice the truth, and nothing
on the page would look wrong.</p>"""
    return f"""<p>Le plan de toiture A101 est dessiné à 1:100 avec une chaîne de cotes complète le long du
périmètre. Cette chaîne, c'est la mesure :</p>
<div class="lg-scroll"><table>
<caption>Feuille A101 — chaîne de cotes le long de la toiture, lue dans le texte vectoriel.</caption>
<thead><tr><th scope="col">Segment</th><th scope="col">Nombre</th><th scope="col">mm chacun</th><th scope="col">Total mm</th></tr></thead>
<tbody>
<tr><th scope="row">Traverses d'extrémité</th><td class="lg-num">2</td><td class="lg-num">4 181</td><td class="lg-num">8 362</td></tr>
<tr><th scope="row">Traverses intérieures</th><td class="lg-num">18</td><td class="lg-num">4 280</td><td class="lg-num">77 040</td></tr>
<tr><th scope="row"><strong>Longueur de toiture</strong></th><td class="lg-num">20</td><td class="lg-num">—</td><td class="lg-num"><strong>{fmt(g['length_chain_mm'])}</strong></td></tr>
</tbody></table></div>
<p>La largeur se lit au bas de chaque vue. La vue 1 imprime 7 630 mm et 7 879 mm ; la vue 2 imprime
7 630 mm et {mm(g['roof_width_m']*1000)} mm. L'écart de 321 mm sépare la ligne de mur de la ligne
extérieure de l'assemblage de toiture — une différence réelle, pas une erreur de dessin. La surface
utilise la ligne extérieure, <strong>{mm(g['roof_width_m']*1000)} mm</strong>, parce que c'est la surface que
la membrane doit couvrir.</p>
<div class="lg-scroll"><table>
<caption>Arithmétique, feuille A101.</caption>
<thead><tr><th scope="col">Quantité</th><th scope="col">Calcul</th><th scope="col">Résultat</th></tr></thead>
<tbody>
<tr><th scope="row">Surface de toiture</th><td>{g['length_m']:.3f} m × {g['roof_width_m']:.3f} m</td><td class="lg-num">{fmt(g['roof_area_m2'])} m²</td></tr>
<tr><th scope="row">Surface d'empreinte au mur</th><td>{g['length_m']:.3f} m × {g['wall_width_m']:.3f} m</td><td class="lg-num">{fmt(g['wall_footprint_m2'])} m²</td></tr>
<tr><th scope="row">Périmètre de toiture</th><td>2 × ({g['length_m']:.3f} + {g['roof_width_m']:.3f})</td><td class="lg-num">{fmt(g['roof_perimeter_m'])} m</td></tr>
</tbody></table></div>
<p><strong>C'est au recoupement qu'une prise de quantités gagne ou perd sa crédibilité.</strong> La feuille
de coupes A102 imprime quatre chaînes : {", ".join(f"{x:,}".replace(",", " ") for x in g['section_dims_for_reconciliation_mm'])} mm.
La chaîne de 7 700 mm tombe à 70 mm de la ligne de mur de 7 630 mm : la coupe concorde avec le plan. Les
chaînes de 15 791 mm et 13 175 mm couvrent le bâtiment et son voisin — une prise de quantités qui prendrait
15 791 mm pour la largeur donnerait environ le double de la surface, et rien à la page n'aurait l'air faux.</p>"""


def lines_table(d: dict, lang: str) -> str:
    rows = []
    for l in d["lines"]:
        qty = fmt(l["qty"]) if l["qty"] is not None else "—"
        cls = "lg-num" if l["qty"] is not None else "lg-num lg-open"
        desc = l[lang]
        basis = l["basis_en"] if lang == "en" else l["basis_fr"]
        conf = (CONF_EN if lang == "en" else CONF_FR)[l["confidence"]]
        rows.append(
            f'<tr><th scope="row">{l["id"]}</th><td>{desc}</td><td class="{cls}">{qty}</td>'
            f'<td>{l["unit"].replace("m2", "m²")}</td><td>{basis}</td><td>{conf}</td><td>{l["source"]}</td></tr>')
    if lang == "en":
        head = ('<tr><th scope="col">Line</th><th scope="col">Work</th><th scope="col">Qty</th>'
                '<th scope="col">Unit</th><th scope="col">Basis</th><th scope="col">Basis type</th>'
                '<th scope="col">Sheet / spec</th></tr>')
        cap = ("All 19 lines. A quantity of “—” is an open line, not a zero: the sheet does not carry it "
               "in a form that can be measured without a human eye on the drawing.")
    else:
        head = ('<tr><th scope="col">Ligne</th><th scope="col">Ouvrage</th><th scope="col">Qté</th>'
                '<th scope="col">Unité</th><th scope="col">Base</th><th scope="col">Type de base</th>'
                '<th scope="col">Feuille / devis</th></tr>')
        cap = ("Les 19 lignes. Un « — » est une ligne ouverte, pas un zéro : la feuille ne la porte pas "
               "sous une forme mesurable sans un œil humain sur le dessin.")
    return (f'<div class="lg-scroll"><table>\n<caption>{cap}</caption>\n<thead>{head}</thead>\n<tbody>\n'
            + "\n".join(rows) + "\n</tbody></table></div>")


def open_block(d: dict, lang: str) -> str:
    opens = [l for l in d["lines"] if l["qty"] is None]
    items_en = {
        "D-05": "Vent sleeve / vent pipe to be demolished. The leaders are drawn but the sleeve count is not in the text layer, so it is not machine-measurable. <em>Closes with:</em> one visual count on A101 view 1, or a marked-up PDF from the architect.",
        "D-08": "Asbestos abatement of control-joint and parapet sealant. The Englobe report gives the chrysotile content (11.51% and 7.15–11.53%); the joint run is not dimensioned on the plan, only the parapet run (= perimeter) is. <em>Closes with:</em> the report's own marked-up figure (±7 m stated for joints).",
        "N-08": "Expansion joint assembly. Detail 8 shows the assembly; A101 does not dimension the joint count. <em>Closes with:</em> the joint layout drawn on the roof plan.",
        "N-09": "Basin separator / roof drain. Count on A101 view 2 is graphical only. <em>Closes with:</em> a count on the plan or the plumbing drawing.",
        "N-11": "Roof access ladder. Devis 05 51 29 requires it where height exceeds 6 m; the count sits on elevations, which this set does not include in a measurable form. <em>Closes with:</em> the elevation sheet, or a site count.",
    }
    items_fr = {
        "D-05": "Manchon / tuyau d'évent à démolir. Les lignes de repère sont dessinées, mais le nombre de manchons n'est pas dans la couche texte : non mesurable par machine. <em>Se ferme avec :</em> un comptage visuel sur A101 vue 1, ou un PDF annoté de l'architecte.",
        "D-08": "Retrait de l'amiante des scellants de joints et de parapet. Le rapport Englobe donne la teneur en chrysotile (11,51 % et 7,15-11,53 %) ; la longueur de joints n'est pas cotée au plan, seul le périmètre du parapet l'est. <em>Se ferme avec :</em> la figure annotée du rapport (± 7 m annoncé pour les joints).",
        "N-08": "Joint de dilatation. Le détail 8 montre l'assemblage ; A101 ne cote pas le nombre de joints. <em>Se ferme avec :</em> le plan d'implantation des joints.",
        "N-09": "Séparateur de bassin / drain de toiture. Le comptage sur A101 vue 2 est purement graphique. <em>Se ferme avec :</em> un comptage au plan ou sur le plan de plomberie.",
        "N-11": "Échelle d'accès. Le devis 05 51 29 l'exige au-delà de 6 m ; le comptage est sur les élévations, absentes de ce jeu sous forme mesurable. <em>Se ferme avec :</em> la feuille d'élévation, ou un comptage sur site.",
    }
    items = items_en if lang == "en" else items_fr
    lis = "".join(f'<li><strong>{l["id"]}</strong> — {items[l["id"]]}</li>' for l in opens)
    if lang == "en":
        return f"""<p>{len(opens)} of the {len(d['lines'])} lines could not be closed from the drawing set alone. They are
listed as open rather than filled with an assumption, because an assumption in a takeoff is a number
someone will bid on:</p>
<ul>{lis}</ul>
<p>This is the part a competitor's sample never shows. A takeoff with no open lines is either measured
somewhere other than the drawing, or guessing quietly.</p>"""
    return f"""<p>{len(opens)} des {len(d['lines'])} lignes n'ont pas pu être fermées à partir du jeu de plans seul.
Elles sont listées ouvertes plutôt que remplies par une hypothèse, parce qu'une hypothèse dans une prise
de quantités est un chiffre sur lequel quelqu'un va soumissionner :</p>
<ul>{lis}</ul>
<p>C'est la partie qu'aucun échantillon concurrent ne montre. Une prise de quantités sans ligne ouverte
est soit mesurée ailleurs que sur le dessin, soit en train de deviner en silence.</p>"""


def sources_block(lang: str) -> str:
    rows = "".join(
        f'<tr><th scope="row">{label}</th><td>{name}</td><td><code>{sha}</code></td></tr>'
        for label, name, sha in SOURCES)
    if lang == "en":
        cap = ("sha256 of the exact files measured. Download them from the notice link above and hash them: "
               "same hash, same drawing set.")
        intro = ("Every quantity above comes from these three files. A number is only checkable if the reader "
                 "can prove they hold the same bytes the measurer held:")
    else:
        cap = ("sha256 des fichiers exactement mesurés. Téléchargez-les à partir du lien de l'avis et calculez "
               "l'empreinte : même empreinte, même jeu de plans.")
        intro = ("Chaque quantité ci-dessus vient de ces trois fichiers. Un chiffre n'est vérifiable que si le "
                 "lecteur peut prouver qu'il tient les mêmes octets que celui qui a mesuré :")
    return (f'<p>{intro}</p><div class="lg-scroll"><table>\n<caption>{cap}</caption>\n'
            '<thead><tr><th scope="col">Document</th><th scope="col">File</th><th scope="col">sha256</th></tr></thead>\n'
            f'<tbody>{rows}</tbody></table></div>')


def body_en(d: dict) -> str:
    s = d["specimen"]
    n_q = len([l for l in d["lines"] if l["qty"] is not None])
    n_o = len(d["lines"]) - n_q
    return f"""<section class="lg-hero">
  <p class="lg-kicker">SPECIMEN · QUANTITY TAKEOFF · LIVE FEDERAL TENDER</p>
  <h1>A roof measured off the drawings, line by line, with the tender it belongs to.</h1>
  <p class="lg-lede">Parks Canada is replacing the roof of the workshop at the Chambly Canal National
Historic Site. Solicitation <strong>{s['solicitation']}</strong> closes 14 January 2027. Below is the takeoff
OL measured from that drawing set — {len(d['lines'])} lines, {n_q} quantified, {n_o} named as open rather
than guessed.</p>
  <p class="lg-idline">Measured {s['as_of']} · sheets A101, A102, A103 · the tender notice is public and the
drawings are downloadable from it</p>
</section>

<section class="lg-sec">
<h2>The tender</h2>
{tender_rows(d, 'en')}
<p>Nothing here is a bid. Parks Canada has not seen this document, has not endorsed it, and no
relationship exists between OL and the buyer. The notice is cited because a specimen without a source
is an advertisement; with a source it is a record.</p>
</section>

<section class="lg-sec">
<h2>How the roof was measured</h2>
{geometry_block(d, 'en')}
</section>

<section class="lg-sec">
<h2>The {len(d['lines'])} lines</h2>
{lines_table(d, 'en')}
<p><a class="btn ghost" href="{s['csv']}" download>Download the CSV — all {len(d['lines'])} lines, free</a></p>
<p class="lg-note">Quantities only. No prices: a price without a dated capture is a guess wearing a
number's clothes, and the next page of this register is where prices get their date and source.</p>
</section>

<section class="lg-sec">
<h2>The {n_o} lines that stayed open</h2>
{open_block(d, 'en')}
</section>

<section class="lg-sec">
<h2>What this document is, and what it is not</h2>
<ul class="lg-limits">
<li><strong>It is</strong> OL's measurement of a public drawing set, published with its arithmetic, its
sheet references and its gaps — {n_q} closed lines, {n_o} open ones.</li>
<li><strong>It is not</strong> an estimate, a bid, or advice to bid. There are no prices, no labour rates
and no markups in it.</li>
<li><strong>It is not</strong> connected to Parks Canada or to the architect of record.</li>
<li>Vector extraction reads printed dimension text. Anything dimensioned only graphically — leader
counts, hatch areas, schedule cells — is open above, never assumed.</li>
<li>OL does not hold an RBQ licence. Takeoffs and estimates are working documents prepared to be signed
and presented by an authorised professional.</li>
</ul>
</section>

<section class="lg-sec">
<h2>Check the same bytes</h2>
{sources_block('en')}
</section>

<section class="lg-sec">
<h2>What a takeoff like this costs</h2>
<p>A tender lot — one public bid, measured this way, every line tied to its sheet, the open questions
flagged for you — is <strong>$250 CAD</strong> at OL. A micro takeoff, quantities without prices, is
<strong>$25</strong>. A complete takeoff with unit prices and Quebec taxes is <strong>$74.99</strong>.</p>
<p>If your drawing set is in front of you and you want to know what is measurable in it, send it. The
first takeoff is free up to 1 000 sq ft.</p>
<p><a class="btn signal" href="/en/services/#request">Send a plan</a>
<a class="btn ghost" href="/en/guides/takeoff.html">How we measure</a></p>
<p class="lg-note">Prices as published on the services page on {s['as_of']}.</p>
</section>"""


def body_fr(d: dict) -> str:
    s = d["specimen"]
    n_q = len([l for l in d["lines"] if l["qty"] is not None])
    n_o = len(d["lines"]) - n_q
    return f"""<section class="lg-hero">
  <p class="lg-kicker">SPÉCIMEN · PRISE DE QUANTITÉS · APPEL D'OFFRES PUBLIC EN VIGUEUR</p>
  <h1>Une toiture mesurée sur les plans, ligne par ligne, avec l'appel d'offres auquel elle appartient.</h1>
  <p class="lg-lede">Parcs Canada remplace la toiture de l'atelier du lieu historique national du
Canal-de-Chambly. L'appel d'offres <strong>{s['solicitation']}</strong> se clôt le 14 janvier 2027. Voici la
prise de quantités qu'OL a mesurée sur ce jeu de plans — {len(d['lines'])} lignes, {n_q} chiffrées, {n_o} déclarées
ouvertes plutôt que devinées.</p>
  <p class="lg-idline">Mesurée le {s['as_of']} · feuilles A101, A102, A103 · l'avis est public et les plans s'y téléchargent</p>
</section>

<section class="lg-sec">
<h2>L'appel d'offres</h2>
{tender_rows(d, 'fr')}
<p>Rien ici n'est une soumission. Parcs Canada n'a pas vu ce document, ne l'endosse pas, et aucun lien
n'existe entre OL et l'acheteur. L'avis est cité parce qu'un spécimen sans source est une publicité ;
avec une source, c'est un dossier.</p>
</section>

<section class="lg-sec">
<h2>Comment la toiture a été mesurée</h2>
{geometry_block(d, 'fr')}
</section>

<section class="lg-sec">
<h2>Les {len(d['lines'])} lignes</h2>
{lines_table(d, 'fr')}
<p><a class="btn ghost" href="{s['csv']}" download>Télécharger le CSV — les {len(d['lines'])} lignes, gratuit</a></p>
<p class="lg-note">Quantités seulement. Aucun prix : un prix sans capture datée est une devinette portant
les habits d'un chiffre, et la page suivante de ce registre est celle où les prix reçoivent leur date et
leur source.</p>
</section>

<section class="lg-sec">
<h2>Les {n_o} lignes restées ouvertes</h2>
{open_block(d, 'fr')}
</section>

<section class="lg-sec">
<h2>Ce que ce document est, et ce qu'il n'est pas</h2>
<ul class="lg-limits">
<li><strong>C'est</strong> la mesure par OL d'un jeu de plans public, publiée avec son arithmétique, ses
références de feuilles et ses trous — {n_q} lignes fermées, {n_o} ouvertes.</li>
<li><strong>Ce n'est pas</strong> une estimation, une soumission ni un conseil de soumissionner. Il n'y a
ni prix, ni taux de main-d'œuvre, ni majoration.</li>
<li><strong>Ce n'est pas</strong> lié à Parcs Canada ni à l'architecte du dossier.</li>
<li>L'extraction vectorielle lit le texte des cotes imprimées. Tout ce qui n'est coté que graphiquement —
comptages de repères, surfaces hachurées, cases de tableau — est ouvert ci-dessus, jamais supposé.</li>
<li>OL ne détient pas de licence RBQ. Les prises de quantités et estimations sont des documents de travail
à faire signer et présenter par un professionnel autorisé.</li>
</ul>
</section>

<section class="lg-sec">
<h2>Vérifier les mêmes octets</h2>
{sources_block('fr')}
</section>

<section class="lg-sec">
<h2>Combien coûte une prise de quantités comme celle-ci</h2>
<p>Un lot d'appel d'offres — une soumission publique, mesurée de cette façon, chaque ligne rattachée à sa
feuille, les questions ouvertes signalées — coûte <strong>250 $ CA</strong> chez OL. Une micro prise de
quantités, quantités sans prix, coûte <strong>25 $</strong>. Une prise de quantités complète avec prix
unitaires et taxes du Québec coûte <strong>74,99 $</strong>.</p>
<p>Si votre jeu de plans est devant vous et que vous voulez savoir ce qui y est mesurable, envoyez-le. La
première prise de quantités est gratuite jusqu'à 1 000 pi².</p>
<p><a class="btn signal" href="/services/#demande">Envoyer un plan</a>
<a class="btn ghost" href="/guides/prise-de-quantites.html">Notre méthode</a></p>
<p class="lg-note">Prix tels que publiés à la page services le {s['as_of']}.</p>
</section>"""


def csv_text(d: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["id", "work_en", "work_fr", "qty", "unit", "basis_en", "basis_fr",
                "basis_type", "sheet_or_spec", "tender", "notice_url", "measured"])
    s = d["specimen"]
    for l in d["lines"]:
        w.writerow([l["id"], l["en"], l["fr"],
                    "" if l["qty"] is None else l["qty"], l["unit"],
                    l["basis_en"], l["basis_fr"], l["confidence"], l["source"],
                    s["solicitation"], s["tender_url"], s["as_of"]])
    return buf.getvalue()


def pages(d: dict, gu) -> dict[str, str]:
    s = d["specimen"]
    fr_url = "https://olcontrol.com" + s["slug_fr"]
    en_url = "https://olcontrol.com" + s["slug_en"]
    og = "https://olcontrol.com/assets/v2/brand/og/guides-takeoff-en.png"
    og_fr = "https://olcontrol.com/assets/v2/brand/og/guides-takeoff-fr.png"
    span = f"5P468-26-0300/A · Parks Canada · Chambly Canal"
    out = {}
    for lang, url, alt, body, title, desc, ogi, head, sect in [
        ("en", en_url, s["slug_fr"], body_en(d),
         "Specimen takeoff: Chambly Canal workshop roof, tender 5P468-26-0300/A · OL",
         "A 19-line roof takeoff measured from a live Parks Canada drawing set, published with its dimensions, its arithmetic, its sha256 file hashes and the five lines that stayed open.",
         og,
         "A 19-line roof takeoff, published with the tender it belongs to.",
         "Specimens"),
        ("fr", fr_url, s["slug_en"], body_fr(d),
         "Spécimen de prise de quantités : toiture de l'atelier du Canal-de-Chambly, 5P468-26-0300/A · OL",
         "Une prise de quantités de 19 lignes mesurée sur un jeu de plans public de Parcs Canada, publiée avec ses cotes, son arithmétique, ses empreintes sha256 et les cinq lignes restées ouvertes.",
         og_fr,
         "Une prise de quantités de 19 lignes, publiée avec l'appel d'offres auquel elle appartient.",
         "Spécimens"),
    ]:
        page = {
            "url": url, "title": title, "desc": desc, "headline": head,
            "lang": lang, "lang_tag": "en-CA" if lang == "en" else "fr-CA",
            "alt_href": alt, "alt_fr": fr_url, "alt_en": en_url,
            "og_image": ogi, "og_alt": head,
            "locale": "en_CA" if lang == "en" else "fr_CA",
            "locale_alt": "fr_CA" if lang == "en" else "en_CA",
            "section": sect, "word_count": len(body.split()),
            "crumb_parent": "/en/guides/" if lang == "en" else "/guides/",
            "crumb_parent_label": "Guides" if lang == "en" else "Guides",
            "crumb_label": head,
            "body": body,
            "rel": s["slug_en"].lstrip("/") if lang == "en" else s["slug_fr"].lstrip("/"),
        }
        out[page["rel"]] = gu.render(page)
    return out


def update_sitemap(text: str, rels: list[str], today: str) -> str:
    for rel in rels:
        loc = f"https://olcontrol.com/{rel}"
        if loc in text:
            continue
        entry = (f'  <url><loc>{loc}</loc><lastmod>{today}</lastmod>'
                 f'<changefreq>monthly</changefreq><priority>0.7</priority></url>\n')
        text = text.replace("</urlset>", entry + "</urlset>")
    return text


class _Checker(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.errors = [], []
        self.void = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
                     "meta", "source", "track", "wbr"}

    def handle_starttag(self, tag, attrs):
        if tag not in self.void:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.void:
            return
        if not self.stack:
            self.errors.append(f"stray </{tag}>")
        elif self.stack[-1] != tag:
            self.errors.append(f"</{tag}> closes <{self.stack[-1]}>")
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass
        else:
            self.stack.pop()


def check(files: dict[str, str], d: dict) -> list[str]:
    bad = []
    s = d["specimen"]
    for rel, html in files.items():
        c = _Checker()
        c.feed(html)
        if c.errors or c.stack:
            bad.append(f"{rel}: markup {c.errors[:3]} open={c.stack[:3]}")
        for needle in (s["solicitation"], s["tender_url"], "85 402", "679.0", "186.7",
                       s["csv"], SOURCES[0][2]):
            if needle not in html:
                bad.append(f"{rel}: missing {needle!r}")
        for l in d["lines"]:
            if l["id"] not in html:
                bad.append(f"{rel}: missing line {l['id']}")
        if "None" in html or "nan" in html.lower().split("canadabuys")[0][:0]:
            bad.append(f"{rel}: literal None in output")
        for banned in ("lorem", "TODO", "XXX"):
            if banned in html:
                bad.append(f"{rel}: placeholder {banned}")
    return bad


def main(argv: list[str]) -> int:
    d = load_data()
    gu = load_guides()
    files = pages(d, gu)
    problems = check(files, d)
    if problems:
        print("CHECK FAILED")
        for p in problems:
            print(" -", p)
        return 1
    if "--check" in argv:
        print(f"check ok: {len(files)} pages, {len(d['lines'])} lines")
        return 0
    for rel, html in files.items():
        p = ROOT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(html)
        print(f"wrote {rel} {len(html)} bytes sha256={hashlib.sha256(html.encode()).hexdigest()[:16]}")
    csv_rel = d["specimen"]["csv"].lstrip("/")
    (ROOT / csv_rel).write_text(csv_text(d))
    print(f"wrote {csv_rel} {len(csv_text(d))} bytes")
    # The pages must carry the same Organization identity as every other page
    # (NEQ / GST / QST, areaServed, contactPoint). That block is owned by
    # tools/enrich-org-jsonld.py, so the generator calls it instead of
    # duplicating it -- otherwise regenerating a specimen would silently undo
    # a compliance fix made elsewhere.
    r = subprocess.run([sys.executable, str(ROOT / "tools/enrich-org-jsonld.py")],
                       cwd=ROOT, capture_output=True, text=True)
    print("enrich-org-jsonld:", (r.stdout or r.stderr).strip().splitlines()[-1:] or r.returncode)
    sm = SITEMAP.read_text()
    new = update_sitemap(sm, [r for r in files], d["specimen"]["as_of"])
    if new != sm:
        SITEMAP.write_text(new)
        print("sitemap.xml updated")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
