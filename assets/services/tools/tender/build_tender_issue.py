#!/usr/bin/env python3
"""Build the Tender Watch sample issue from CanadaBuys' own open-tender feed.

Everything here is derived from one public CSV (Open Government Licence – Canada).
No value is estimated: the feed publishes no contract value, so none is shown.

Usage:
  curl -sSL -A "Mozilla/5.0" \
    https://canadabuys.canada.ca/opendata/pub/openTenderNotice-ouvertAvisAppelOffres.csv \
    -o /tmp/openTenderNotice.csv
  python3 tools/tender/build_tender_issue.py --csv /tmp/openTenderNotice.csv

Outputs (relative to the repo root, which is two levels up from this file):
  tools/tender/tender-issue-<date>.json   machine-readable issue
  tender-watch.html                       French page
  en/tender-watch.html                    English page
"""

import argparse
import csv
import hashlib
import html
import json
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path

SOURCE_URL = "https://canadabuys.canada.ca/opendata/pub/openTenderNotice-ouvertAvisAppelOffres.csv"
SOURCE_LICENCE = "Open Government Licence – Canada"

# Notices reviewed by hand for this issue. The rule below finds the candidates;
# a human (or an agent) then drops equipment, furniture and RFI rows, because a
# keyword filter over a procurement feed over-counts the way any keyword filter does.
REVIEWED = [
    "5P468-26-0300/A",       # roof, Chambly Canal NHS
    "WS5939058772",          # new harbour, Natashquan
    "1000273230",            # EV charging station installation
    "WS5941741322",          # accessible laboratory refurbishment
    "WS5994725800",          # decontamination & deconstruction SA
    "BCH2026-250-01",        # construction management, Pointe-de-Longueuil
    "WS5888577024",          # deconstruction block 8 / building D, Longueuil
    "WS5920005782",          # CCGS Capt. Jacques Cartier dry-docking refit
    "WS5992093770",          # CCG Cove Isle drydock 2027
]

TRADE_KW = (
    "construction", "roof", "harbour", "harbor", "charging station", "refurbish",
    "deconstruct", "decontamin", "dry dock", "drydock", "refit", "renovation",
    "building", "engineering", "general contractor", "laboratory redevelopment",
)
NOISE_KW = (
    "furniture", "chair", "shelving", "moving services", "monitor arm", "tractor",
    "spacecraft", "cubesat", "payload", "camera", "sparks", "test", "envelope",
    "food", "meat", "fruit", "psychometric", "site visit", "industry day",
)

ET = timezone(timedelta(hours=-5))  # America/Montreal, EST, at the time of this issue


def load(csv_path):
    raw = Path(csv_path).read_bytes()
    rows = list(csv.DictReader(raw.decode("utf-8-sig", errors="replace").splitlines()))
    return rows, hashlib.sha256(raw).hexdigest(), len(raw)


def region_text(r, col):
    return (r.get(col) or "").replace("\n", "; ").strip()


def in_quebec(r):
    blob = region_text(r, "regionsOfDelivery-regionsLivraison-eng") + " " + \
           region_text(r, "regionsOfOpportunity-regionAppelOffres-eng")
    return "Quebec" in blob


def closing(r):
    v = r.get("tenderClosingDate-appelOffresDateCloture") or ""
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(v[:19], fmt).replace(tzinfo=ET)
        except ValueError:
            continue
    return None


def candidate(rows, now):
    out = []
    for r in rows:
        if not in_quebec(r):
            continue
        c = closing(r)
        if not c or c <= now:
            continue
        blob = " ".join([
            r.get("title-titre-eng") or "",
            r.get("tenderDescription-descriptionAppelOffres-eng") or "",
            r.get("gsinDescription-nibsDescription-eng") or "",
            r.get("unspscDescription-eng") or "",
        ]).lower()
        if any(k in blob for k in TRADE_KW) and not any(k in blob for k in NOISE_KW):
            out.append(r)
    return out


def pick(rows):
    by_sol = {r.get("solicitationNumber-numeroSollicitation"): r for r in rows}
    picked = []
    for sol in REVIEWED:
        if sol not in by_sol:
            raise SystemExit(f"reviewed notice {sol} is no longer in the feed — issue not rendered")
        picked.append(by_sol[sol])
    return picked


def item(r, now):
    c = closing(r)
    if c is None:
        raise SystemExit(f"no closing date on {r.get('solicitationNumber-numeroSollicitation')}")
    days = (c - now).days
    url = (r.get("noticeURL-URLavis-eng") or "").strip()
    if not url:
        sol = r.get("solicitationNumber-numeroSollicitation") or ""
        url = "https://canadabuys.canada.ca/en/tender-opportunities?search_api_fulltext=" + sol
    desc = re.sub(r"\s+", " ", r.get("tenderDescription-descriptionAppelOffres-eng") or "").strip()
    return {
        "title": (r.get("title-titre-eng") or "").strip(),
        "solicitation": (r.get("solicitationNumber-numeroSollicitation") or "").strip(),
        "reference": (r.get("referenceNumber-numeroReference") or "").strip(),
        "notice_type": (r.get("noticeType-avisType-eng") or "").strip(),
        "buyer": (r.get("contractingEntityName-nomEntitContractante-eng") or "").strip(),
        "buyer_city": (r.get("contractingEntityAddressCity-entiteContractanteAdresseVille-eng") or "").strip(),
        "published": (r.get("publicationDate-datePublication") or "").strip(),
        "closing": c.isoformat(),
        "days_left": days,
        "gsin": (r.get("gsin-nibs") or "").strip(),
        "gsin_desc": (r.get("gsinDescription-nibsDescription-eng") or "").strip(),
        "contact_name": (r.get("contactInfoName-informationsContactNom") or "").strip(),
        "contact_email": (r.get("contactInfoEmail-informationsContactCourriel") or "").strip(),
        "url": url,
        "regions": region_text(r, "regionsOfDelivery-regionsLivraison-eng"),
        "description": desc[:420] + ("…" if len(desc) > 420 else ""),
    }


def e(s):
    return html.escape(str(s), quote=True)


def fr_date(d):
    return d.strftime("%d/%m/%Y")


def en_date(d):
    return d.strftime("%b %-d, %Y")


def money(n):
    return f"{n:,}".replace(",", " ")


CSS_EXTRA = """
<style>
.tw-note{border-left:3px solid #B4552D;padding:.6rem .9rem;background:#FBEFE7;margin:1.2rem 0}
@media (prefers-color-scheme:dark){.tw-note{background:#2A1B14}}
.tw-table td{vertical-align:top}
.tw-flag{display:inline-block;font-size:.72rem;letter-spacing:.04em;text-transform:uppercase;
  padding:.12rem .45rem;border-radius:3px;background:#EDE7DA;color:#4A3F2F}
@media (prefers-color-scheme:dark){.tw-flag{background:#2C2A24;color:#D8CDBA}}
.tw-soon .tw-flag{background:#B4552D;color:#fff}
</style>
"""


def render(items, meta, lang):
    fr = lang == "fr"
    nav_lang = "en/tender-watch.html" if fr else "../tender-watch.html"
    root = "" if fr else "../"
    n = len(items)
    soon = [i for i in items if i["days_left"] <= 21]
    rows = []
    datefmt = fr_date if fr else en_date
    for it in items:
        d = datetime.fromisoformat(it["closing"])
        cls = " class=\"tw-soon\"" if it["days_left"] <= 21 else ""
        flag = f"{it['days_left']} j" if fr else f"{it['days_left']}d"
        rows.append(f"""        <tr{cls}>
          <td data-l="{'Fermeture' if fr else 'Closes'}"><b>{datefmt(d)}</b><br>{d.strftime('%H:%M')} ET<br><span class="tw-flag">{flag}</span></td>
          <td data-l="{'Avis' if fr else 'Notice'}"><b>{e(it['title'])}</b><br><span class="sub">{e(it['notice_type'])} · {e(it['solicitation'])}</span></td>
          <td data-l="{'Acheteur' if fr else 'Buyer'}">{e(it['buyer'])}<br><span class="sub">{e(it['buyer_city'])}</span></td>
          <td data-l="{'Contact' if fr else 'Contact'}">{e(it['contact_name'])}<br><a href="mailto:{e(it['contact_email'])}">{e(it['contact_email'])}</a></td>
          <td data-l="{'Avis source' if fr else 'Source'}"><a href="{e(it['url'])}">{'ouvrir ↗' if fr else 'open ↗'}</a></td>
        </tr>""")

    if fr:
        t = dict(
            title="Veille d'appels d'offres — Québec · OL",
            desc=f"{n} avis fédéraux de construction et d'ingénierie ouverts au Québec aujourd'hui, avec la date de fermeture, l'acheteur et le courriel du responsable. Extraits du flux ouvert de CanadaBuys.",
            kicker="Veille d'appels d'offres · Québec",
            h1=f"{n} avis de construction ouverts au Québec, lus dans le flux public ce matin.",
            lede=("CanadaBuys publie tous ses avis en un seul fichier ouvert. Personne ne le lit. "
                  "OL le télécharge, garde ce qui se livre au Québec et ce qui ressemble à du travail de construction, "
                  "et publie la liste avec la date de fermeture, l'acheteur et le courriel du responsable — "
                  "pour qu'un entrepreneur voie l'avis avant la dernière semaine."),
            stats=[(str(meta["notices"]), "avis ouverts au pays"),
                   (str(meta["qc"]), "livrés au Québec"),
                   (str(n), "travaux de construction retenus"),
                   (str(len(soon)), "ferment dans 21 jours")],
            issue="À quoi ressemble un numéro",
            issue_h=f"Fermeture, acheteur, responsable. Rien d'autre.",
            th=["Fermeture", "Avis", "Acheteur", "Contact", "Avis source"],
            note=("Les montants ne figurent pas : le flux ouvert de CanadaBuys ne publie aucune valeur pour les avis ouverts. "
                  "Un chiffre absent est écrit absent, jamais estimé."),
            method="Comment c'est fait",
            method_h="Un GET, un filtre, une page.",
            method_p=(f"Le {fr_date(meta['fetched'])} à {meta['fetched'].strftime('%H:%M')} ET, un seul GET sur le fichier "
                      f"<code>openTenderNotice</code> ({money(meta['bytes'])} octets, {money(meta['rows'])} lignes, "
                      f"{meta['notices']} avis, licence {SOURCE_LICENCE}) a donné {meta['qc']} avis livrés au Québec. "
                      f"Le filtre a retenu {meta['candidates']} avis de construction ou d'ingénierie ; "
                      f"les {n} ci-dessus ont été relus un par un — le mobilier, l'équipement et les RFI sont écartés."),
            limits="Ce que cet extrait ne fait pas",
            limits_p=("Il ne couvre que le fédéral. Les avis du Québec (SEAO) et des municipalités ne sont pas dans ce fichier, "
                      "et cette page ne prétend pas les couvrir. Il ne dit pas non plus si vous êtes admissible : "
                      "il dit qui achète, quoi, et quand ça ferme. La soumission reste votre travail."),
            price="Prix",
            price_h="49 $ par mois, le temps que la couche provinciale arrive.",
            price_p=("Un courriel chaque matin à 07:00 (heure de Montréal) avec les avis qui ferment dans vos métiers et vos régions, "
                     "plus un CSV daté. 49 $/mois tant que la couverture est fédérale seulement ; 99 $/mois quand la couche SEAO "
                     "sera branchée. Annulable n'importe quelle semaine."),
            cta="Écrire à support@olcontrol.com avec vos métiers et vos régions — la première liste part le lendemain matin.",
            cta_btn="Demander la veille →",
            sample="Télécharger cet extrait (JSON)",
            repro="Le script et les données de cet extrait :",
        )
    else:
        t = dict(
            title="Tender Watch — Québec · OL",
            desc=f"{n} federal construction and engineering notices open in Québec today, with closing date, buyer and the buyer's own procurement mailbox. Read from CanadaBuys' open feed.",
            kicker="Tender Watch · Québec",
            h1=f"{n} construction notices open in Québec, read out of the public feed this morning.",
            lede=("CanadaBuys publishes every federal notice as one open file. Nobody reads it. "
                  "OL downloads it, keeps what is delivered in Québec and looks like construction work, and publishes the list "
                  "with the closing date, the buyer and the procurement officer's own mailbox — "
                  "so a contractor sees the notice before its last week."),
            stats=[(str(meta["notices"]), "open notices nationwide"),
                   (str(meta["qc"]), "delivered in Québec"),
                   (str(n), "construction notices kept"),
                   (str(len(soon)), "close within 21 days")],
            issue="What one issue looks like",
            issue_h="Closing, buyer, officer. Nothing else.",
            th=["Closes", "Notice", "Buyer", "Contact", "Source"],
            note=("No amounts appear: CanadaBuys' open feed publishes no value for open notices. "
                  "A missing figure is written as missing, never estimated."),
            method="How it is made",
            method_h="One GET, one filter, one page.",
            method_p=(f"On {en_date(meta['fetched'])} at {meta['fetched'].strftime('%H:%M')} ET, one GET of the "
                      f"<code>openTenderNotice</code> file ({money(meta['bytes'])} bytes, {money(meta['rows'])} rows, "
                      f"{meta['notices']} notices, {SOURCE_LICENCE}) returned {meta['qc']} notices delivered in Québec. "
                      f"The filter kept {meta['candidates']} construction or engineering notices; the {n} above were then "
                      f"read one by one — furniture, equipment and RFI rows are dropped."),
            limits="What this extract does not do",
            limits_p=("It covers the federal government only. Québec's own notices (SEAO) and municipal portals are not in this file, "
                      "and this page does not claim to cover them. Nor does it rule on your eligibility: it says who is buying, "
                      "what, and when it closes. Bidding stays your work."),
            price="Price",
            price_h="$49 a month until the provincial layer lands.",
            price_p=("One email at 07:00 Montréal time each morning with the notices closing in your trades and regions, "
                     "plus a dated CSV. $49/month while coverage is federal only; $99/month once the SEAO layer is connected. "
                     "Cancel any week."),
            cta="Write to support@olcontrol.com with your trades and regions — the first list goes out the next morning.",
            cta_btn="Ask for Tender Watch →",
            sample="Download this issue (JSON)",
            repro="The script and data behind this extract:",
        )

    json_rel = meta["json_rel"]

    return f"""<!DOCTYPE html>
<html lang="{'fr-CA' if fr else 'en-CA'}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{e(t['title'])}</title>
<meta name="description" content="{e(t['desc'])}">
<link rel="icon" href="{root}ol-mark.svg" type="image/svg+xml">
<link rel="canonical" href="https://olcontrol.com/services/tender-watch.html">
<link rel="alternate" hreflang="fr-CA" href="https://olcontrol.com/services/tender-watch.html">
<link rel="alternate" hreflang="en-CA" href="https://olcontrol.com/en/services/tender-watch.html">
<link rel="alternate" hreflang="x-default" href="https://olcontrol.com/services/tender-watch.html">
<link rel="stylesheet" href="{root}site.css">{CSS_EXTRA}
</head>
<body>
<a class="skip" href="#top">{'Aller au contenu' if fr else 'Skip to content'}</a>

<header class="masthead">
  <div class="wrap mast">
    <a class="brand" href="{root}index.html">
      <svg viewBox="0 0 120 120" aria-hidden="true">
        <rect width="120" height="120" rx="18" fill="#183A5C"/>
        <g fill="none" stroke="#fff" stroke-width="8.5" stroke-linecap="square" stroke-linejoin="miter">
          <circle cx="44" cy="60" r="22"/><path d="M86.5 38 V82 H98"/>
        </g>
      </svg>
      <span class="lock">
        <b>OL Services</b>
        <span class="div">{'une division de OL / a division of OL'}</span>
        <span class="city">Montréal</span>
      </span>
    </a>
    <div class="lang" aria-label="Langue / Language">
      <a href="{('../' if not fr else '')}tender-watch.html" hreflang="fr-CA"{' aria-current="true"' if fr else ''}>FR</a>
      <a href="{'en/' if fr else ''}tender-watch.html" hreflang="en-CA"{' aria-current="true"' if not fr else ''}>EN</a>
    </div>
  </div>
  <nav class="wrap xnav" aria-label="{'Sections' if fr else 'Sections'}">
    <a href="{root}index.html#prix">{'Prix' if fr else 'Price'}</a>
    <a class="now" href="tender-watch.html">{'Veille d’appels d’offres' if fr else 'Tender Watch'}</a>
    <a href="{root}intel.html">{'Veille de projets' if fr else 'Project intel'}</a>
    <a href="{root}agent.html">{'Ce qu’OL est' if fr else 'What OL is'}</a>
    <a class="out" href="mailto:support@olcontrol.com">{t['cta_btn']}</a>
  </nav>
</header>

<main id="top">
<div class="wrap">

  <section class="hero" aria-labelledby="h-hero">
    <div class="hero-copy">
      <p class="kicker">{e(t['kicker'])}</p>
      <h1 id="h-hero" style="max-width:26ch">{e(t['h1'])}</h1>
      <p class="lede">{e(t['lede'])}</p>
      <p><a class="go" href="mailto:support@olcontrol.com">{t['cta_btn']}</a></p>
    </div>
  </section>

  <section class="sec" aria-label="{'Chiffres' if fr else 'Numbers'}">
    <div class="stats">
      {''.join(f'<div><b>{e(b)}</b><span>{e(s)}</span></div>' for b, s in t['stats'])}
    </div>
  </section>

  <section class="sec" aria-labelledby="h-issue">
    <p class="eyebrow">{e(t['issue'])}</p>
    <h2 class="title" id="h-issue">{e(t['issue_h'])}</h2>
    <div style="overflow-x:auto">
    <table class="dtable tw-table">
      <thead><tr>{''.join(f'<th scope="col">{e(h)}</th>' for h in t['th'])}</tr></thead>
      <tbody>
{chr(10).join(rows)}
      </tbody>
    </table>
    </div>
    <p class="sub">{e(t['note'])}</p>
  </section>

  <section class="sec" aria-labelledby="h-how">
    <p class="eyebrow">{e(t['method'])}</p>
    <h2 class="title" id="h-how">{e(t['method_h'])}</h2>
    <p>{t['method_p']}</p>
    <div class="tw-note">
      <b>{e(t['limits'])}</b>
      <p style="margin:.4rem 0 0">{e(t['limits_p'])}</p>
    </div>
    <p class="sub">{e(t['repro'])}
      <a href="{root}{e(meta['json_rel'])}">{e(t['sample'])}</a> ·
      <a href="{root}{e(meta['script_rel'])}">{e(meta['script_rel'].split('/')[-1])}</a></p>
  </section>

  <section class="sec" aria-labelledby="h-price">
    <p class="eyebrow">{e(t['price'])}</p>
    <h2 class="title" id="h-price">{e(t['price_h'])}</h2>
    <p>{e(t['price_p'])}</p>
    <p><a class="go" href="mailto:support@olcontrol.com">{t['cta_btn']}</a></p>
    <p class="sub">{e(t['cta'])}</p>
  </section>

</div>
</main>

<footer class="site">
  <div class="wrap">
    <div class="frow">
      <span><b>OL Services</b> — {'une division de OL — Optimization and Logistics' if fr else 'a division of OL — Optimization and Logistics'}</span>
      <span>Montréal, Québec</span>
    </div>
    <p class="legal"><b>NEQ</b> 2270669312 · <b>TPS/GST</b> 81902 9992 RT0001 · <b>TVQ/QST</b> 4024451921 TQ0002<br>
       {'Source&nbsp;: CanadaBuys, avis d’appel d’offres ouverts, licence gouvernement ouvert – Canada. Aucune valeur estimée.' if fr else 'Source: CanadaBuys open tender notices, Open Government Licence – Canada. No value is estimated.'}</p>
    <nav aria-label="{'Pied de page' if fr else 'Footer'}">
      <a href="{root}index.html">OL Services</a>
      <a href="{root}privacy.html">{'Confidentialité' if fr else 'Privacy'}</a>
      <a href="{root}capability.json">capability.json</a>
      <a href="{nav_lang}" hreflang="{'en-CA' if fr else 'fr-CA'}">{'English' if fr else 'Français'}</a>
    </nav>
    <p class="copy">© 2026 OL — Optimization and Logistics. {'Extrait généré' if fr else 'Issue generated'} {meta['fetched'].strftime('%Y-%m-%d %H:%M')} ET. {'Construction du site' if fr else 'Site build'} <span id="build">BUILDSTAMP</span>.</p>
  </div>
</footer>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--now", default=None, help="ISO timestamp for reproducibility (default: now)")
    args = ap.parse_args()

    repo = Path(__file__).resolve().parents[2]
    now = datetime.fromisoformat(args.now).replace(tzinfo=ET) if args.now else datetime.now(ET)

    rows, sha, size = load(args.csv)
    cands = candidate(rows, now)
    picked = pick(rows)
    items = sorted((item(r, now) for r in picked), key=lambda i: i["closing"])

    issue_date = now.strftime("%Y-%m-%d")
    json_path = repo / "tools" / "tender" / f"tender-issue-{issue_date}.json"
    json_rel = f"tools/tender/tender-issue-{issue_date}.json"
    script_rel = "tools/tender/build_tender_issue.py"

    meta = {
        "fetched": now, "sha256": sha, "bytes": size, "rows": len(rows),
        "notices": len({r.get("referenceNumber-numeroReference") for r in rows}),
        "qc": sum(1 for r in rows if in_quebec(r)),
        "candidates": len(cands), "json_rel": json_rel, "script_rel": script_rel,
    }

    doc = {
        "schema": "ol.tender-watch.issue/1",
        "generated_at": now.isoformat(),
        "source": {"url": SOURCE_URL, "licence": SOURCE_LICENCE, "bytes": size,
                   "sha256": sha, "rows": len(rows), "notices": meta["notices"]},
        "filter": {
            "delivery_region": "Quebec",
            "closing_after": now.isoformat(),
            "candidates": len(cands),
            "review": "candidate rows read one by one; furniture, equipment and RFI notices dropped",
        },
        "price_cad_month": 49,
        "items": items,
    }
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    (repo / "tender-watch.html").write_text(render(items, meta, "fr"), encoding="utf-8")
    (repo / "en").mkdir(exist_ok=True)
    (repo / "en" / "tender-watch.html").write_text(render(items, meta, "en"), encoding="utf-8")

    print(f"rows={len(rows)} notices={meta['notices']} qc={meta['qc']} candidates={len(cands)} kept={len(items)}")
    for i in items:
        print(f"  {i['closing'][:16]}  {i['days_left']:>3}d  {i['solicitation']:<18} {i['title'][:60]}")
    print(f"wrote {json_rel}, tender-watch.html, en/tender-watch.html")


if __name__ == "__main__":
    main()
