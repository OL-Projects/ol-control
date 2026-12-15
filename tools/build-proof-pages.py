#!/usr/bin/env python3
"""Compose /preuves.html (FR) and /en/proof.html (EN) out of the live shell.

The proof pages must look and behave exactly like the rest of the site -- same
header, same footer, same theme script, same stylesheet -- so they are built by
lifting the shell from status.html rather than by hand-copying it. Only the head
metadata and the <main> body are the proof page's own.

  python3 tools/build-proof-pages.py           # write both pages
  python3 tools/build-proof-pages.py --check   # exit 1 if either page would change

The numbers on the page are never written here. The body fetches /receipts.json
and renders what that file says, so a refused source or a dead host is shown as
refused or dead, and an empty file is shown as an error rather than as "verified".
"""
from __future__ import annotations

import html as htmlmod
import json
import re
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
RECEIPTS = SITE / "receipts.json"

PAGES = [
    {
        "template": SITE / "status.html",
        "out": SITE / "preuves.html",
        "lang": "fr-CA",
        "title": "OL — Preuves : chaque source citée, vérifiée au déploiement",
        "desc": ("Chaque source citée est contactée au déploiement : statut HTTP, octets, empreinte "
                 "SHA-256 et horodatage publiés dans /receipts.json — refus et pannes compris."),
        "canonical": "https://olcontrol.com/preuves.html",
        "alt_fr": "https://olcontrol.com/preuves.html",
        "alt_en": "https://olcontrol.com/en/proof.html",
        "og_title": "OL — Preuves : chaque source citée, vérifiée au déploiement",
        "og_card": "proof-fr.png",
        "og_locale": "fr_CA",
        "og_locale_alt": "en_CA",
    },
    {
        "template": SITE / "en" / "status.html",
        "out": SITE / "en" / "proof.html",
        "lang": "en-CA",
        "title": "OL — Proof: every source we cite, checked at deploy",
        "desc": ("Every source we cite is contacted at deploy: HTTP status, bytes, SHA-256 "
                 "fingerprint and timestamp in /receipts.json — refusals and failures included."),
        "canonical": "https://olcontrol.com/en/proof.html",
        "alt_fr": "https://olcontrol.com/preuves.html",
        "alt_en": "https://olcontrol.com/en/proof.html",
        "og_title": "OL — Proof: every source we cite, checked at deploy",
        "og_card": "proof-en.png",
        "og_locale": "en_CA",
        "og_locale_alt": "fr_CA",
    },
]

FR_BODY = r"""
  <section class="div-hero">
    <div class="wrap">
      <p class="kicker">OL · Preuve</p>
      <h1 class="display">Chaque source citée,<br><em>vérifiée au déploiement.</em></h1>
      <p class="div-lede">Ce site nomme ses sources : permis de la Ville de Montréal et de Laval, SEAO, CanadaBuys, registre des entreprises, caisse Stripe. Cette page les contacte à chaque mise en ligne et publie ce qu'elles ont répondu — le statut, le nombre d'octets, l'empreinte SHA-256 et l'heure. Un refus et une panne sont affichés comme tels. Rien de ce qui suit n'est tapé à la main.</p>
    </div>
  </section>

  <section class="section">
    <div class="wrap">
      <div class="section-head"><div class="index">01</div><h2 class="section-title">Le relevé, en une ligne.</h2></div>
      <p class="lede" id="pf-lede">Lecture de <code>/receipts.json</code>…</p>
      <div class="pf-grid" id="pf-summary" hidden>
        <div class="pf-cell"><b id="pf-checks">—</b><span>sources contactées</span></div>
        <div class="pf-cell"><b id="pf-verified">—</b><span>vérifiées</span></div>
        <div class="pf-cell"><b id="pf-refused">—</b><span>refusent les robots</span></div>
        <div class="pf-cell"><b id="pf-unreachable">—</b><span>injoignables</span></div>
      </div>
      <p class="pf-note" id="pf-stamp" hidden></p>
      <p class="pf-note">Le relevé est refait à chaque déploiement par <a href="https://github.com/OL-Projects/ol-control/blob/main/tools/receipts.py">tools/receipts.py</a>, dans le même flux que la vérification des empreintes du site. Le fichier publié est <a href="/receipts.json">/receipts.json</a> ; il n'est jamais édité à la main.</p>
    </div>
  </section>

  <div class="wrap"><div class="measure-rule"></div></div>

  <section class="section">
    <div class="wrap">
      <div class="section-head"><div class="index">02</div><h2 class="section-title">Les sources, une par une.</h2></div>
      <p class="lede">Chaque carte est une affirmation du site et l'adresse exacte où elle s'origine. La ligne du bas donne l'état mesuré, le code HTTP obtenu et l'empreinte des octets lus — de quoi refaire la mesure sans nous croire.</p>
      <div class="pf-cards" id="pf-cards" aria-live="polite">
        <p class="pf-note">Chargement du relevé…</p>
      </div>
    </div>
  </section>

  <div class="wrap"><div class="measure-rule"></div></div>

  <section class="section">
    <div class="wrap">
      <div class="section-head"><div class="index">03</div><h2 class="section-title">Comment le vérifier vous-même.</h2></div>
      <p class="lede">Trois commandes, aucune ne passe par nous comme intermédiaire. Elles font exactement ce que fait le relevé ci-dessus.</p>
      <div class="pf-code">
        <p class="pf-code-h">1 · Lire le relevé publié</p>
        <pre tabindex="0"><code>curl -s https://olcontrol.com/receipts.json | python3 -m json.tool | head -40</code></pre>
        <p class="pf-code-h">2 · Interroger la source directement</p>
        <pre tabindex="0"><code>curl -s "https://donnees.montreal.ca/api/3/action/package_show?id=permis-construction" | head -c 400</code></pre>
        <p class="pf-code-h">3 · Recalculer l'empreinte du fichier brut, sans le télécharger</p>
        <pre tabindex="0"><code>curl -sI "https://www.donneesquebec.ca/recherche/dataset/c7808c42-e401-49f0-8049-df3c809d5982/resource/d4731ee2-b1e5-4a31-bc56-4e13115e74ef/download/permis-de-construction.csv" | grep -i "content-length\|etag"</code></pre>
      </div>
      <p class="pf-note">Le site lui-même se vérifie de la même façon : chaque fichier servi a une empreinte publiée dans <a href="/proof.json">/proof.json</a>, recalculée dans votre navigateur sur <a href="/status.html">/status.html</a>.</p>
    </div>
  </section>

  <div class="wrap"><div class="measure-rule"></div></div>

  <section class="section">
    <div class="wrap">
      <div class="section-head"><div class="index">04</div><h2 class="section-title">Ce qui n'est pas encore prouvé.</h2></div>
      <p class="lede">Une page de preuves qui ne nomme que ses succès est une page de marketing. Voici ce qui manque, en date du relevé.</p>
      <ul class="pf-gaps">
        <li><b>Aucune étude de cas.</b> Aucun mandat payé n'a encore été encaissé : il n'y a ni facture ni reçu à publier. Une étude de cas sans reçu serait une histoire, pas une preuve — cette page n'en publie pas et n'en publiera pas avant le premier paiement.</li>
        <li><b>Ce que le relevé n'a pas obtenu.</b> <span id="pf-gap-survey">—</span> Un refus, ou un nom qui ne résout pas, est publié tel quel : il n'est jamais présenté comme une preuve.</li>
        <li><b>Les prix affichés sont des prix de travail.</b> Ils sont fixes et écrits, mais une estimation reste un document à faire signer par un professionnel ; le montant débité par Stripe, lui, est vérifié séparément chaque jour par un contrôle dédié.</li>
      </ul>
    </div>
  </section>

  <section class="section cta">
    <div class="wrap cta-inner">
      <div>
        <p class="kicker">Suite</p>
        <h2 class="display">Un plan entre.<br><em>Un prix vérifié sort.</em></h2>
      </div>
      <div class="cta-actions">
        <a class="btn signal" href="/services/">Envoyer un plan <span aria-hidden="true">→</span></a>
        <a class="btn ghost" href="/status.html">Voir le reçu du site</a>
      </div>
    </div>
  </section>
"""

EN_BODY = r"""
  <section class="div-hero">
    <div class="wrap">
      <p class="kicker">OL · Proof</p>
      <h1 class="display">Every source we cite,<br><em>checked at deploy.</em></h1>
      <p class="div-lede">This site names its sources: City of Montreal and Laval permits, SEAO, CanadaBuys, the Quebec enterprise registrar, the Stripe checkout. This page contacts them at every deploy and publishes what they answered — status, byte count, SHA-256 fingerprint and time. A refusal and a failure are shown as such. Nothing below is typed by hand.</p>
    </div>
  </section>

  <section class="section">
    <div class="wrap">
      <div class="section-head"><div class="index">01</div><h2 class="section-title">The survey, in one line.</h2></div>
      <p class="lede" id="pf-lede">Reading <code>/receipts.json</code>…</p>
      <div class="pf-grid" id="pf-summary" hidden>
        <div class="pf-cell"><b id="pf-checks">—</b><span>sources contacted</span></div>
        <div class="pf-cell"><b id="pf-verified">—</b><span>verified</span></div>
        <div class="pf-cell"><b id="pf-refused">—</b><span>refuse robots</span></div>
        <div class="pf-cell"><b id="pf-unreachable">—</b><span>unreachable</span></div>
      </div>
      <p class="pf-note" id="pf-stamp" hidden></p>
      <p class="pf-note">The survey is redone on every deploy by <a href="https://github.com/OL-Projects/ol-control/blob/main/tools/receipts.py">tools/receipts.py</a>, in the same run that checks the site's file fingerprints. The published file is <a href="/receipts.json">/receipts.json</a>; it is never edited by hand.</p>
    </div>
  </section>

  <div class="wrap"><div class="measure-rule"></div></div>

  <section class="section">
    <div class="wrap">
      <div class="section-head"><div class="index">02</div><h2 class="section-title">The sources, one by one.</h2></div>
      <p class="lede">Each card is a claim the site makes and the exact address it comes from. The bottom line carries the measured state, the HTTP code that came back and the fingerprint of the bytes read — enough to re-measure without trusting us.</p>
      <div class="pf-cards" id="pf-cards" aria-live="polite">
        <p class="pf-note">Loading the survey…</p>
      </div>
    </div>
  </section>

  <div class="wrap"><div class="measure-rule"></div></div>

  <section class="section">
    <div class="wrap">
      <div class="section-head"><div class="index">03</div><h2 class="section-title">How to check it yourself.</h2></div>
      <p class="lede">Three commands; none of them routes through us. They do exactly what the survey above does.</p>
      <div class="pf-code">
        <p class="pf-code-h">1 · Read the published survey</p>
        <pre tabindex="0"><code>curl -s https://olcontrol.com/receipts.json | python3 -m json.tool | head -40</code></pre>
        <p class="pf-code-h">2 · Ask the source directly</p>
        <pre tabindex="0"><code>curl -s "https://donnees.montreal.ca/api/3/action/package_show?id=permis-construction" | head -c 400</code></pre>
        <p class="pf-code-h">3 · Re-measure the raw file without downloading it</p>
        <pre tabindex="0"><code>curl -sI "https://www.donneesquebec.ca/recherche/dataset/c7808c42-e401-49f0-8049-df3c809d5982/resource/d4731ee2-b1e5-4a31-bc56-4e13115e74ef/download/permis-de-construction.csv" | grep -i "content-length\|etag"</code></pre>
      </div>
      <p class="pf-note">The site checks itself the same way: every served file has a fingerprint published in <a href="/proof.json">/proof.json</a>, recomputed in your browser on <a href="/en/status.html">/en/status.html</a>.</p>
    </div>
  </section>

  <div class="wrap"><div class="measure-rule"></div></div>

  <section class="section">
    <div class="wrap">
      <div class="section-head"><div class="index">04</div><h2 class="section-title">What is not proved yet.</h2></div>
      <p class="lede">A proof page that names only its successes is a marketing page. Here is what is missing, as of the survey.</p>
      <ul class="pf-gaps">
        <li><b>No case study.</b> No paid mandate has been collected yet: there is no invoice and no receipt to publish. A case study without a receipt is a story, not proof — this page publishes none and will publish none before the first payment.</li>
        <li><b>What the survey did not obtain.</b> <span id="pf-gap-survey">—</span> A refusal, or a name that does not resolve, is published as-is: it is never dressed up as proof.</li>
        <li><b>The printed prices are working prices.</b> They are fixed and written, but an estimate remains a document for a professional to sign; the amount Stripe charges is checked separately every day by a dedicated control.</li>
      </ul>
    </div>
  </section>

  <section class="section cta">
    <div class="wrap cta-inner">
      <div>
        <p class="kicker">Next</p>
        <h2 class="display">A plan goes in.<br><em>A checked price comes out.</em></h2>
      </div>
      <div class="cta-actions">
        <a class="btn signal" href="/en/services/">Send a plan <span aria-hidden="true">→</span></a>
        <a class="btn ghost" href="/en/status.html">See the site's receipt</a>
      </div>
    </div>
  </section>
"""

CSS = """
  .pf-grid { display: grid; grid-template-columns: repeat(4, 1fr); border-top: 1px solid var(--rule); margin-top: 28px; }
  .pf-cell { padding: 22px 20px 0 0; border-right: 1px solid var(--rule); }
  .pf-cell:last-child { border-right: 0; }
  .pf-cell + .pf-cell { padding-left: 20px; }
  .pf-cell b { display: block; font-family: var(--font-mono); font-size: clamp(24px, 2.6vw, 34px); font-weight: 500; letter-spacing: -0.02em; font-variant-numeric: tabular-nums; }
  .pf-cell span { display: block; margin-top: 8px; font-family: var(--font-mono); font-size: 10px; letter-spacing: .1em; text-transform: uppercase; color: var(--slate); }
  .pf-note { margin-top: 12px; font-size: 13px; line-height: 1.6; color: var(--slate); }
  .pf-cards { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-top: 28px; }
  .pf-card { border: 1px solid var(--rule); border-radius: var(--radius); background: var(--paper-2); padding: 20px 20px 16px; display: flex; flex-direction: column; gap: 10px; }
  .pf-card-h { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
  .pf-card-h h3 { font-size: 15px; font-weight: 600; margin: 0; }
  .pf-claim { font-size: 14px; line-height: 1.55; margin: 0; }
  .pf-meta { font: 400 11px/1.6 var(--font-mono); color: var(--slate); word-break: break-all; margin: 0; }
  .pf-meta a { color: inherit; text-decoration: underline; text-underline-offset: 2px; }
  .pf-state { font: 500 10px/1 var(--font-mono); letter-spacing: .08em; text-transform: uppercase; padding: 5px 8px; border: 1px solid currentColor; border-radius: 2px; white-space: nowrap; }
  .pf-state[data-s="verified"] { color: var(--ok); }
  .pf-state[data-s="refused"] { color: var(--signal); }
  .pf-state[data-s="unreachable"] { color: var(--slate); }
  .pf-state[data-s="mismatch"] { color: var(--signal); }
  .pf-facts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px 14px; margin: 4px 0 0; padding: 12px 0 0; border-top: 1px solid var(--rule); font: 400 11px/1.5 var(--font-mono); color: var(--slate); }
  .pf-facts div { min-width: 0; overflow-wrap: anywhere; }
  .pf-facts b { color: var(--ink); font-weight: 500; }
  .pf-code { margin-top: 24px; border: 1px solid var(--rule); border-radius: var(--radius); background: var(--paper-2); padding: 6px 20px 16px; }
  .pf-code-h { font: 500 11px/1 var(--font-mono); letter-spacing: .08em; text-transform: uppercase; color: var(--slate); margin: 16px 0 8px; }
  .pf-code pre { margin: 0; overflow-x: auto; padding: 12px 14px; background: var(--wash); border-radius: 2px; }
  .pf-code code { font: 400 12px/1.7 var(--font-mono); color: var(--ink); }
  .pf-gaps { margin: 22px 0 0; padding: 0 0 0 20px; display: grid; gap: 14px; max-width: 68ch; }
  .pf-gaps li { font-size: 14px; line-height: 1.6; }
  .pf-gaps b { display: block; margin-bottom: 3px; }
  @media (max-width: 860px) { .pf-cards { grid-template-columns: 1fr; } }
  @media (max-width: 760px) {
    .pf-grid { grid-template-columns: repeat(2, 1fr); }
    .pf-cell { border-right: 0; padding: 16px 0; border-bottom: 1px solid var(--rule); }
    .pf-cell + .pf-cell { padding-left: 0; }
  }
  .pf-stale { display: block; margin-top: 6px; font-size: 12px; color: var(--slate); }
"""

# --- static receipts -------------------------------------------------------
# Measured 2026-12-11: the two proof pages carried ZERO receipt rows in their
# served bytes -- every card was created by fetch('/receipts.json'). A crawler,
# an answer engine and a reader with JavaScript off all got "Chargement du
# relevé…". The proof page is the site's trust asset, so its content is now
# written into the HTML at build time from the same measured file, and the
# browser upgrade still refreshes it in place. Nothing is typed by hand: every
# number below comes out of receipts.json, and the build refuses if that file
# is missing, unreadable or inconsistent with its own rows.
T = {
    "fr": {
        "verified": "vérifié", "refused": "refusé (robots)", "unreachable": "injoignable",
        "mismatch": "écart", "http": "HTTP", "bytes": "octets", "sha": "SHA-256 du relevé",
        "rows": "lignes au fichier", "org": "organisme", "modified": "mis à jour",
        "etag": "ETag du fichier brut", "rawbytes": "fichier brut", "open": "Ouvrir la source ↗",
        "stamp": "Relevé généré le %s UTC",
        "stale": "Ces cartes sont écrites au déploiement ; votre navigateur les rafraîchit depuis /receipts.json.",
        "lede": "%s des %s sources ont répondu comme prévu au dernier déploiement ; %s non, et elles sont listées comme telles.",
        "cards": "sources contactées", "sumv": "vérifiées", "sumr": "refusent les robots",
        "sumu": "injoignables",
        "neq": "NEQ trouvé au fichier", "neq_form": "forme juridique", "neq_immat": "immatriculé le",
        "neq_maj": "index des noms au",
    },
    "en": {
        "verified": "verified", "refused": "refused (robots)", "unreachable": "unreachable",
        "mismatch": "mismatch", "http": "HTTP", "bytes": "bytes", "sha": "SHA-256 of the survey",
        "rows": "datastore rows", "org": "agency", "modified": "updated",
        "etag": "raw file ETag", "rawbytes": "raw file", "open": "Open the source ↗",
        "stamp": "Survey generated %s UTC",
        "stale": "These cards are written at deploy; your browser refreshes them from /receipts.json.",
        "lede": "%s of %s sources answered as expected on the last deploy; %s did not, and are listed as such.",
        "cards": "sources contacted", "sumv": "verified", "sumr": "refuse robots",
        "sumu": "unreachable",
        "neq": "NEQ found in the file", "neq_form": "juridical form", "neq_immat": "registered",
        "neq_maj": "name index as of",
    },
}


def num(n: int, lang: str) -> str:
    s = f"{int(n):,}"
    return s.replace(",", "\u202f") if lang == "fr" else s


def load_receipts() -> dict:
    if not RECEIPTS.exists():
        raise SystemExit(f"{RECEIPTS.name} missing: the proof page cannot claim a survey that was never run")
    try:
        doc = json.loads(RECEIPTS.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{RECEIPTS.name} is not valid JSON ({exc}): refusing to publish a broken survey")
    summary, checks = doc.get("summary") or {}, doc.get("checks") or []
    if not doc.get("generated") or not checks:
        raise SystemExit(f"{RECEIPTS.name} has no generated stamp or no checks: refusing to publish")
    # the file's own summary must agree with the rows it carries, or one of the
    # two is lying and neither may be printed
    for key in ("checks", "verified", "refused", "unreachable"):
        if key in summary and key != "checks" and summary[key] != sum(
                1 for c in checks if c.get("state") == key):
            raise SystemExit(f"{RECEIPTS.name}: summary.{key}={summary[key]} disagrees with its rows")
    if "checks" in summary and summary["checks"] != len(checks):
        raise SystemExit(f"{RECEIPTS.name}: summary.checks={summary['checks']} but {len(checks)} rows")
    return doc


def fact(label: str, value: str) -> str:
    return f'<div><span>{htmlmod.escape(label)} </span><b>{htmlmod.escape(value)}</b></div>'


CHECKOUT_REF = "proof_page"


def card_url(c: dict) -> str:
    """The link a card prints: the measured URL, plus an attribution reference.

    checkout-truth.py and paylink-consistency.py are both fatal in CI and both
    refuse a buy.stripe.com link with no client_reference_id -- a charge that cannot
    be attributed to a surface, a tier or a job. Measured 2026-12-12: the two proof
    pages carried `...&client_reference_id=prise_complete` because it had been put
    there by hand on the built HTML, and the first regeneration this tick dropped it
    and killed the deploy at "Printed prices must equal the amounts their links
    charge". A link wired in the output of a generator is reverted by the next
    regeneration; the generator has to own it. `proof_page` is deliberately its own
    reference, not the tier's: a click that starts on the evidence page is a
    different fact from a click on a price button, and both are worth counting.
    """
    url = str(c.get("url") or "")
    if "buy.stripe.com" in url and "client_reference_id=" not in url:
        url += ("&" if "?" in url else "?") + "client_reference_id=" + CHECKOUT_REF
    return url


def static_card(c: dict, lang: str) -> str:
    t = T[lang]
    url = htmlmod.escape(card_url(c), quote=True)
    claim = c.get("claim_en") if lang == "en" else c.get("claim_fr")
    method = (c.get("method_en") if lang == "en" else c.get("method_fr")) or ""
    state = c.get("state") or "unreachable"
    facts = [fact(t["http"], "—" if c.get("http_status") is None else str(c["http_status"]))]
    if c.get("bytes"):
        facts.append(fact(t["bytes"], num(c["bytes"], lang)))
    if c.get("sha256"):
        facts.append(fact(t["sha"], c["sha256"][:16] + "…"))
    d = c.get("detail") or {}
    if d.get("datastore_rows"):
        facts.append(fact(t["rows"], num(d["datastore_rows"], lang)))
    if d.get("organization"):
        facts.append(fact(t["org"], d["organization"]))
    if d.get("metadata_modified"):
        facts.append(fact(t["modified"], str(d["metadata_modified"])[:19].replace("T", " ")))
    raw = d.get("raw_file") or {}
    if raw.get("bytes"):
        facts.append(fact(t["rawbytes"], num(raw["bytes"], lang) + " " + t["bytes"]))
    if raw.get("etag"):
        facts.append(fact(t["etag"], str(raw["etag"]).replace('"', "")[:16] + "…"))
    if c.get("error"):
        facts.append(f'<div style="grid-column:1/-1"><span>{htmlmod.escape(t["http"])} </span>'
                     f'<b>{htmlmod.escape(str(c["error"]))}</b></div>')
    # the registrar's open file: the facts the row found for the printed NEQ
    row = d.get("row") or {}
    if row.get("NEQ"):
        if row.get("COD_FORME_JURI"):
            facts.append(fact(t["neq_form"], row["COD_FORME_JURI"]))
        if row.get("DAT_IMMAT"):
            facts.append(fact(t["neq_immat"], str(row["DAT_IMMAT"])[:10]))
        if row.get("DAT_MAJ_INDEX_NOM"):
            facts.append(fact(t["neq_maj"], str(row["DAT_MAJ_INDEX_NOM"])[:10]))
        facts.append(fact(t["neq"], str(row["NEQ"])))
    return (
        '<article class="pf-card">'
        '<div class="pf-card-h">'
        f'<h3>{htmlmod.escape(c.get("source") or c.get("id") or "")}</h3>'
        f'<span class="pf-state" data-s="{htmlmod.escape(state, quote=True)}">{htmlmod.escape(t.get(state, state))}</span>'
        "</div>"
        f'<p class="pf-claim">{htmlmod.escape(claim or "")}</p>'
        f'<p class="pf-meta"><a href="{url}" target="_blank" rel="noopener nofollow">{url}</a></p>'
        f'<div class="pf-facts">{"".join(facts)}</div>'
        f'<p class="pf-meta">{htmlmod.escape(method)}</p>'
        f'<p class="pf-meta"><a href="{url}" target="_blank" rel="noopener nofollow">{htmlmod.escape(t["open"])}</a></p>'
        "</article>"
    )


def gap_survey(doc: dict, lang: str) -> str:
    """The survey's own list of what it did NOT obtain, rendered from the file.

    Measured 2026-12-12: this section was typed prose. It said "SEAO does not answer
    from the build network / the domain does not resolve" while the row above it had
    been re-pointed at a working source and read `verified` -- the page contradicted
    itself, and neither proof.py nor the page gate could see it, because one artifact
    was measured and the other was hand-written. A sentence about the survey is part
    of the survey: generate it, or it is a claim nobody re-measures.
    """
    t = T[lang]
    bad = [c for c in doc["checks"] if (c.get("state") or "unreachable") != "verified"]
    if not bad:
        return (f"Les {num(len(doc['checks']), lang)} sources ont toutes répondu comme prévu."
                if lang == "fr" else
                f"All {num(len(doc['checks']), lang)} sources answered as expected.")
    parts = []
    for c in bad:
        state = c.get("state") or "unreachable"
        label = htmlmod.escape(str(c.get("source") or c.get("id") or ""))
        bits = [t.get(state, state)]
        if c.get("http_status") is not None:
            bits.append(f"HTTP {c['http_status']}")
        if c.get("error") and state == "unreachable":
            bits.append(htmlmod.escape(str(c["error"])))
        parts.append(f"<b>{label}</b> ({' · '.join(bits)})")
    return " ; ".join(parts) + "."


def static_receipts(lang: str) -> dict:
    """The build-time HTML for both pages, rendered from the measured file."""
    doc = load_receipts()
    s, checks = doc["summary"], doc["checks"]
    when = str(doc["generated"]).replace("T", " ")[:16]
    t = T[lang]
    nums = [
        num(s.get("checks", len(checks)), lang),
        num(s.get("verified", 0), lang),
        num(s.get("refused", 0), lang),
        num(s.get("unreachable", 0), lang),
    ]
    lede = t["lede"] % (nums[1], nums[0], num(s.get("refused", 0) + s.get("unreachable", 0), lang))
    if s.get("mismatch"):
        lede += " — " + num(s["mismatch"], lang) + " " + t["mismatch"] + "."
    return {
        "nums": nums,
        "lede": lede,
        "gaps": gap_survey(doc, lang),
        "stamp": t["stamp"] % when + ". " + t["stale"],
        "cards": "".join(static_card(c, lang) for c in checks),
    }


def inject_static(body: str, lang: str) -> str:
    """Replace the JS-only placeholders in one page body with rendered HTML."""
    r = static_receipts(lang)
    body = body.replace('<div class="pf-grid" id="pf-summary" hidden>', '<div class="pf-grid" id="pf-summary">')
    for i, aid in enumerate(("pf-checks", "pf-verified", "pf-refused", "pf-unreachable")):
        body = body.replace(f'<b id="{aid}">—</b>', f'<b id="{aid}">{r["nums"][i]}</b>', 1)
    body = body.replace('<p class="pf-note" id="pf-stamp" hidden></p>',
                        f'<p class="pf-note" id="pf-stamp">{htmlmod.escape(r["stamp"])}</p>', 1)
    body = re.sub(r'(<p class="lede" id="pf-lede">).*?(</p>)',
                  lambda m: m.group(1) + htmlmod.escape(r["lede"]) + m.group(2), body, count=1, flags=re.S)
    if '<span id="pf-gap-survey">—</span>' not in body:
        raise SystemExit("gap-survey placeholder not found: the gaps list would stay hand-written "
                         "while the cards are measured")
    body = body.replace('<span id="pf-gap-survey">—</span>',
                        f'<span id="pf-gap-survey">{r["gaps"]}</span>', 1)
    placeholder = re.search(r'\n\s*<p class="pf-note">(?:Chargement du relevé…|Loading the survey…)</p>\n', body)
    if not placeholder:
        raise SystemExit("cards placeholder not found: the body template changed and the static "
                         "receipts would be silently dropped")
    body = body.replace(placeholder.group(0), "\n" + r["cards"] + "\n", 1)
    return body


JS = r"""
(function () {
  var d = document;
  var LANG = d.documentElement.lang.indexOf('en') === 0 ? 'en' : 'fr';
  var T = {
    fr: {
      reading: 'Lecture de /receipts.json…',
      failed: 'Le relevé n\u2019a pas pu être lu : ',
      stale: 'Relevé généré le ',
      at: ' à ',
      verified: 'vérifié', refused: 'refusé (robots)', unreachable: 'injoignable', mismatch: 'écart',
      http: 'HTTP', bytes: 'octets', sha: 'SHA-256 du relevé', rows: 'lignes au fichier', dataset: 'jeu de données',
      org: 'organisme', modified: 'mis à jour', etag: 'ETag du fichier brut', rawbytes: 'fichier brut', method: 'méthode',
      open: 'Ouvrir la source ↗', none: 'aucun', neq: 'NEQ trouvé au fichier', neq_form: 'forme juridique', neq_immat: 'immatriculé le', neq_maj: 'index des noms au',
      offline: 'Le rafraîchissement en direct a échoué ; les chiffres ci-dessous sont ceux écrits au déploiement — '
    },
    en: {
      reading: 'Reading /receipts.json…',
      failed: 'The survey could not be read: ',
      stale: 'Survey generated ',
      at: ' at ',
      verified: 'verified', refused: 'refused (robots)', unreachable: 'unreachable', mismatch: 'mismatch',
      http: 'HTTP', bytes: 'bytes', sha: 'SHA-256 of the survey', rows: 'datastore rows', dataset: 'dataset',
      org: 'agency', modified: 'updated', etag: 'raw file ETag', rawbytes: 'raw file', method: 'method',
      open: 'Open the source ↗', none: 'none', neq: 'NEQ found in the file', neq_form: 'juridical form', neq_immat: 'registered', neq_maj: 'name index as of',
      offline: 'The live refresh failed; the figures below are the ones written at deploy — '
    }
  }[LANG];
  var el = function (id) { return d.getElementById(id); };
  var num = function (n) { return (n === null || n === undefined) ? '—' : Number(n).toLocaleString(LANG === 'en' ? 'en-CA' : 'fr-CA'); };

  function line(label, value) {
    var div = d.createElement('div');
    var b = d.createElement('span');
    b.textContent = label + ' ';
    var v = d.createElement('b');
    v.textContent = value;
    div.appendChild(b); div.appendChild(v);
    return div;
  }

  function card(c) {
    var art = d.createElement('article');
    art.className = 'pf-card';

    var h = d.createElement('div'); h.className = 'pf-card-h';
    var h3 = d.createElement('h3'); h3.textContent = c.source;
    var st = d.createElement('span');
    st.className = 'pf-state'; st.setAttribute('data-s', c.state);
    st.textContent = T[c.state] || c.state;
    h.appendChild(h3); h.appendChild(st);

    var claim = d.createElement('p'); claim.className = 'pf-claim';
    claim.textContent = LANG === 'en' ? c.claim_en : c.claim_fr;

    var meta = d.createElement('p'); meta.className = 'pf-meta';
    var a = d.createElement('a');
    var u = c.url || '';
    if (u.indexOf('buy.stripe.com') !== -1 && u.indexOf('client_reference_id=') === -1) {
      u += (u.indexOf('?') === -1 ? '?' : '&') + 'client_reference_id=proof_page';
    }
    a.href = u; a.target = '_blank'; a.rel = 'noopener nofollow';
    a.textContent = u;
    meta.appendChild(a);

    var facts = d.createElement('div'); facts.className = 'pf-facts';
    facts.appendChild(line(T.http, c.http_status === null ? '—' : String(c.http_status)));
    if (c.bytes) facts.appendChild(line(T.bytes, num(c.bytes)));
    if (c.sha256) facts.appendChild(line(T.sha, c.sha256.slice(0, 16) + '…'));
    if (c.detail && c.detail.datastore_rows) facts.appendChild(line(T.rows, num(c.detail.datastore_rows)));
    if (c.detail && c.detail.organization) facts.appendChild(line(T.org, c.detail.organization));
    if (c.detail && c.detail.metadata_modified) facts.appendChild(line(T.modified, String(c.detail.metadata_modified).slice(0, 19).replace('T', ' ')));
    if (c.detail && c.detail.raw_file && c.detail.raw_file.bytes) facts.appendChild(line(T.rawbytes, num(c.detail.raw_file.bytes) + ' ' + T.bytes));
    if (c.detail && c.detail.raw_file && c.detail.raw_file.etag) facts.appendChild(line(T.etag, c.detail.raw_file.etag.replace(/"/g, '').slice(0, 16) + '…'));
    var rrow = (c.detail && c.detail.row) || {};
    if (rrow.NEQ) {
      if (rrow.COD_FORME_JURI) facts.appendChild(line(T.neq_form, rrow.COD_FORME_JURI));
      if (rrow.DAT_IMMAT) facts.appendChild(line(T.neq_immat, String(rrow.DAT_IMMAT).slice(0, 10)));
      if (rrow.DAT_MAJ_INDEX_NOM) facts.appendChild(line(T.neq_maj, String(rrow.DAT_MAJ_INDEX_NOM).slice(0, 10)));
      facts.appendChild(line(T.neq, String(rrow.NEQ)));
    }
    if (c.error) { var e = line(T.http, c.error); e.style.gridColumn = '1 / -1'; facts.appendChild(e); }

    var m = d.createElement('p'); m.className = 'pf-meta';
    m.textContent = (LANG === 'en' ? c.method_en : c.method_fr) || '';

    var open = d.createElement('p'); open.className = 'pf-meta';
    var oa = d.createElement('a'); oa.href = c.url; oa.target = '_blank'; oa.rel = 'noopener nofollow';
    oa.textContent = T.open;
    open.appendChild(oa);

    art.appendChild(h); art.appendChild(claim); art.appendChild(meta); art.appendChild(facts); art.appendChild(m); art.appendChild(open);
    return art;
  }

  function fail(msg) {
    // measured 2026-12-11: the cards are now written into the HTML at build time
    // from the same file. A failed refresh therefore degrades to the deploy-time
    // survey and says so -- it must never erase the page's only reason to exist.
    var lede = el('pf-lede');
    if (lede) lede.textContent = T.offline + msg + '.';
  }

  fetch('/receipts.json', { cache: 'no-store' }).then(function (r) {
    if (!r.ok) throw new Error('/receipts.json a répondu ' + r.status);
    return r.json();
  }).then(function (doc) {
    var s = doc.summary || {};
    var checks = doc.checks || [];
    el('pf-checks').textContent = num(s.checks);
    el('pf-verified').textContent = num(s.verified);
    el('pf-refused').textContent = num(s.refused);
    el('pf-unreachable').textContent = num(s.unreachable);
    var stamp = el('pf-stamp');
    var when = new Date(doc.generated);
    stamp.textContent = T.stale + (isNaN(when) ? doc.generated : when.toISOString().slice(0, 16).replace('T', ' ')) + ' UTC';
    stamp.hidden = false;
    var lede = el('pf-lede');
    lede.textContent = (LANG === 'en'
      ? s.verified + ' of ' + s.checks + ' sources answered as expected on the last deploy; ' + (s.refused + s.unreachable) + ' did not, and are listed as such.'
      : s.verified + ' des ' + s.checks + ' sources ont répondu comme prévu au dernier déploiement ; ' + (s.refused + s.unreachable) + ' non, et elles sont listées comme telles.');
    el('pf-summary').hidden = false;
    var box = el('pf-cards');
    box.textContent = '';
    checks.forEach(function (c) { box.appendChild(card(c)); });
    // the "what the survey did not obtain" sentence is part of the survey: rebuild it
    // from the same rows the cards were drawn from, or the page argues with itself.
    var gaps = el('pf-gap-survey');
    if (gaps) {
      gaps.textContent = '';
      var bad = checks.filter(function (c) { return (c.state || 'unreachable') !== 'verified'; });
      if (!bad.length) {
        gaps.textContent = (LANG === 'en'
          ? 'All ' + num(checks.length) + ' sources answered as expected.'
          : 'Les ' + num(checks.length) + ' sources ont toutes répondu comme prévu.');
      }
      bad.forEach(function (c, i) {
        if (i) gaps.appendChild(d.createTextNode(' ; '));
        var b = d.createElement('b'); b.textContent = c.source || c.id; gaps.appendChild(b);
        var bits = [T[c.state] || c.state];
        if (c.http_status !== null && c.http_status !== undefined) bits.push('HTTP ' + c.http_status);
        if (c.error && c.state === 'unreachable') bits.push(c.error);
        gaps.appendChild(d.createTextNode(' (' + bits.join(' · ') + ')'));
      });
      if (bad.length) gaps.appendChild(d.createTextNode('.'));
    }
    // a mismatch is a defect on our side: it must never look like a green page
    if (s.mismatch) { lede.textContent += ' — ' + s.mismatch + ' ' + T.mismatch + '.'; }
  }).catch(function (e) { fail(e.message || String(e)); });

  // Theme toggle: this page is composed from status.html's shell and carries its own
  // script. Measured 2026-12-14 (site-0357): the toggle was only wired inside the
  // status widget script that build() failed to drop, so on these two pages the
  // button did nothing. The wiring belongs to this page's script.
  var btns = d.querySelectorAll('.theme-toggle');
  function paint() {
    var dark = d.documentElement.dataset.theme === 'dark';
    btns.forEach(function (b) {
      b.setAttribute('aria-pressed', dark ? 'true' : 'false');
      b.setAttribute('aria-label', dark ? b.dataset.labelLight : b.dataset.labelDark);
    });
  }
  btns.forEach(function (b) {
    b.addEventListener('click', function () {
      var next = d.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      d.documentElement.dataset.theme = next;
      try { localStorage.setItem('ol-theme', next); } catch (e) {}
      paint();
    });
  });
  paint();
})();
"""


def rewrite_head(page: dict, html: str) -> str:
    """Replace only the head facts that are this page's own."""
    def sub(pattern: str, repl: str, text: str) -> str:
        out, n = re.subn(pattern, repl, text, count=1, flags=re.S | re.I)
        if n != 1:
            raise SystemExit(f"head rewrite missed: {pattern!r} in {page['out'].name}")
        return out

    html = sub(r"<title>.*?</title>", f"<title>{page['title']}</title>", html)
    html = sub(r'<meta name="description" content=".*?">',
               f'<meta name="description" content="{page["desc"]}">', html)
    html = sub(r'<link rel="canonical" href="[^"]*">',
               f'<link rel="canonical" href="{page["canonical"]}">', html)
    html = sub(r'<link rel="alternate" hreflang="fr-CA" href="[^"]*">',
               f'<link rel="alternate" hreflang="fr-CA" href="{page["alt_fr"]}">', html)
    html = sub(r'<link rel="alternate" hreflang="en-CA" href="[^"]*">',
               f'<link rel="alternate" hreflang="en-CA" href="{page["alt_en"]}">', html)
    html = sub(r'<link rel="alternate" hreflang="x-default" href="[^"]*">',
               f'<link rel="alternate" hreflang="x-default" href="{page["alt_fr"]}">', html)
    html = sub(r'<meta property="og:title" content="[^"]*">',
               f'<meta property="og:title" content="{page["og_title"]}">', html)
    html = sub(r'<meta property="og:description" content="[^"]*">',
               f'<meta property="og:description" content="{page["desc"]}">', html)
    html = sub(r'<meta property="og:url" content="[^"]*">',
               f'<meta property="og:url" content="{page["canonical"]}">', html)
    og_block = (
        f'<meta property="og:image" content="https://olcontrol.com/assets/v2/brand/og/{page["og_card"]}">\n'
        f'<meta property="og:image:type" content="image/png">\n'
        f'<meta property="og:image:width" content="1200">\n'
        f'<meta property="og:image:height" content="630">\n'
        f'<meta property="og:image:alt" content="{page["og_title"]}">\n'
        f'<meta property="og:locale" content="{page["og_locale"]}">\n'
        f'<meta property="og:locale:alternate" content="{page["og_locale_alt"]}">\n'
        f'<meta property="og:site_name" content="OL">'
    )
    # measured 2026-12-11: this block used to replace only the single og:image line
    # and leave the template's other og lines alone. That was true when status.html
    # had an incomplete og block; once the shell was completed by another pass, every
    # rebuild of these two pages shipped SIX duplicated tags (og:image:type, width,
    # height, alt, locale, site_name) and tools/og-audit.py -- fatal in CI -- refused
    # the deploy with OG010 x12. So the block now owns its keys: all of them are
    # removed first, the block is written once, and the count is asserted.
    owned = ["og:image", "og:image:type", "og:image:width", "og:image:height",
             "og:image:alt", "og:locale", "og:locale:alternate", "og:site_name"]
    mark = "\x00OLOGBLOCK\x00"
    html = sub(r'<meta property="og:image" content="[^"]*">', mark, html)
    for key in owned[1:]:
        html = re.sub(rf'<meta property="{key}"[^>]*>[ \t]*\n?', "", html, flags=re.I)
    html = html.replace(mark, og_block)
    for key in owned:
        n = len(re.findall(rf'<meta property="{key}"', html))
        if n != 1:
            raise SystemExit(f"og block not singular: {key} appears {n}x in {page['out'].name}")
    # measured 2026-12-12: site-0253 wired twitter:image on every served page with a
    # separate pass over the built HTML, so the next regeneration of these two pages
    # silently reverted them to the template's generic card and og-audit.py -- fatal
    # in CI -- refused the deploy with OG011 x2. A card wired in the output of a
    # generator is not wired; the generator must own it.
    tw = f'<meta name="twitter:image" content="https://olcontrol.com/assets/v2/brand/og/{page["og_card"]}">'
    if '<meta name="twitter:image"' in html:
        html = sub(r'<meta name="twitter:image" content="[^"]*">', tw, html)
    else:
        html = sub(r'(<meta name="twitter:card" content="[^"]*">)', r'\1' + "\n" + tw, html)

    if page["lang"] == "fr-CA":
        html = sub(r'<meta name="twitter:title"[^>]*>', '', html) if '<meta name="twitter:title"' in html else html
    return html


def wire_language_switch(doc: str) -> str:
    """Point the shell's FR/EN switch at the counterpart proof page.

    Measured 2026-12-12 on the live host: the header switch on both proof pages
    pointed at /status.html and /en/status.html, because build() copies the header
    verbatim out of status.html and nothing rewrote it. A visitor clicking FR on the
    English proof page landed on Status -- the one page in the shell whose job is the
    opposite of this one's. tools/proof-page-gate.py refuses it; this is the fix.
    """
    fr_path, en_path = "/preuves.html", "/en/proof.html"

    def block(m: "re.Match[str]") -> str:
        out = re.sub(r'href="[^"]*"(\s+hreflang="fr")', f'href="{fr_path}"\\1', m.group(0))
        out = re.sub(r'href="[^"]*"(\s+hreflang="en")', f'href="{en_path}"\\1', out)
        return out

    doc, n = re.subn(r'<div class="lang"[^>]*>.*?</div>', block, doc, flags=re.S)
    if n != 2:
        raise SystemExit(f"language switch not found twice (header + mobile menu): {n} blocks")
    for m in re.findall(r'<div class="lang"[^>]*>.*?</div>', doc, re.S):
        if "status.html" in m:
            raise SystemExit(f"language switch still routes through status.html: {m[:120]}")
    return doc


def build(page: dict) -> str:
    src = page["template"].read_text(encoding="utf-8")
    head_end = src.index("</head>")
    body_start = src.index("<main id=\"main\">")
    footer_start = src.index("<footer>")

    head = rewrite_head(page, src[:head_end])
    # drop the status page's own scoped <style>: this page carries its own below,
    # and copying another page's rules is how two shells drift apart
    head = re.sub(r"<style>.*?</style>\s*", "", head, count=1, flags=re.S)
    # and the inherited JSON-LD block: it still names /status.html as the WebPage.
    # tools/wire-jsonld.py regenerates the graph from this page's own head, so the
    # page must arrive without one or it will be skipped as "already marked".
    head = re.sub(r"<!-- ol:seo-jsonld:start -->.*?<!-- ol:seo-jsonld:end -->\s*", "", head, flags=re.S)
    # the proof pages carry their own scoped styles and no page-local script before </head>
    head = head.rstrip() + "\n<style>" + CSS + "</style>\n"
    body = inject_static(FR_BODY, "fr") if page["lang"] == "fr-CA" else inject_static(EN_BODY, "en")
    tail = src[footer_start:]
    # the copied shell still points aria-current at status.html: on this page the
    # current page is the proof page, so drop it and let the footer wiring set it
    tail = tail.replace(' aria-current="page"', '')
    # drop the receipt-widget script status.html carries: this page has its own.
    # Measured 2026-12-14 (site-0357): the previous pattern ended in `</script>\s*$`,
    # anchored at the very end of the tail -- but the tail ends with `</body></html>`,
    # so it could never match. Both proof pages therefore shipped a verbatim copy of
    # the status page's widget script, whose 10 element ids do not exist on these
    # pages: it threw "Uncaught TypeError: ... null (reading 'addEventListener')" at
    # load, and that throw aborted the theme-toggle wiring that followed it, so the
    # theme button on /preuves.html and /en/proof.html did nothing. The tail is now
    # cut at the script's own opening line, and the build refuses if it is not found
    # or if the result still carries a second </body>.
    widget = re.search(r"<script>\n\(function \(\) \{\n  var d = document;", tail)
    if not widget:
        raise SystemExit("status widget script not found in the template tail of %s" % page["out"].name)
    tail = tail[:widget.start()]
    js = "<script>" + JS + "</script>\n"
    doc = head + "</head>\n<body>\n" + src[src.index("<body>") + len("<body>"):body_start].strip("\n") \
        + "\n" + "<main id=\"main\">" + body + "\n</main>\n" + tail.rstrip() + "\n" + js + "</body>\n</html>\n"
    # the footer was lifted from status.html; this page's own footer link is the
    # current one, so mark it -- otherwise the shell says another page is current
    proof = "/preuves.html" if page["lang"] == "fr-CA" else "/en/proof.html"
    label = "Preuve" if page["lang"] == "fr-CA" else "Proof"
    doc = doc.replace(f'<a href="{proof}">{label}</a>',
                      f'<a href="{proof}" aria-current="page">{label}</a>')
    # the language switch is inherited from status.html; on this page it must reach
    # the counterpart proof page, not Status (measured defect, 2026-12-12)
    doc = wire_language_switch(doc)
    # structured data: reuse the site's own generator so the graph is built from
    # this page's head, exactly as every other page's is -- no second source of truth
    doc = add_jsonld(doc)
    # one document has one body. Measured 2026-12-14: the un-dropped widget script
    # left the template's own </body></html> inside the tail, and the build appended
    # a second pair -- both proof pages served two closes of <html>.
    if doc.count("</body>") != 1 or doc.count("</html>") != 1:
        raise SystemExit("built %s carries %d </body> and %d </html>"
                         % (page["out"].name, doc.count("</body>"), doc.count("</html>")))
    return doc


def add_jsonld(doc: str) -> str:
    """Insert the site's standard JSON-LD graph for whatever head the page has."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("wire_jsonld", SITE / "tools" / "wire-jsonld.py")
    if spec is None or spec.loader is None:
        raise SystemExit("tools/wire-jsonld.py not found: structured data cannot be built")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)                     # type: ignore[union-attr]
    if "application/ld+json" in doc:
        return doc
    facts = mod.head_facts(doc)
    missing = [k for k in ("title", "description", "lang", "canonical") if not facts[k]]
    if missing:
        raise SystemExit(f"cannot build JSON-LD, missing {missing}")
    org, site = mod.org_and_site_nodes()
    block = mod.render(mod.build_graph(facts, org, site))
    return doc.replace("</head>", block + "\n</head>", 1)


def main() -> int:
    check = "--check" in sys.argv
    bad = 0
    for p in PAGES:
        new = build(p)
        old = p["out"].read_text(encoding="utf-8") if p["out"].exists() else None
        if new == old:
            print(f"unchanged {p['out'].relative_to(SITE)}")
            continue
        if check:
            print(f"WOULD CHANGE {p['out'].relative_to(SITE)}")
            bad += 1
            continue
        p["out"].write_text(new, encoding="utf-8")
        print(f"wrote {p['out'].relative_to(SITE)} ({len(new)} bytes)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
