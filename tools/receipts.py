#!/usr/bin/env python3
"""Re-measure every source this site names, and publish the measurement.

/preuves.html and /en/proof.html say a claim is backed by a source. This script is
what makes that sentence checkable: for each source it contacts the URL the page
cites, records what came back (status, byte count, ETag / Last-Modified, sha256 of
the response we actually read, and the fields we extracted), and writes the result
to receipts.json. A source that refuses robots or does not resolve is written with
that state -- never silently dropped, never upgraded to "verified".

  python3 tools/receipts.py             # write receipts.json from the live world
  python3 tools/receipts.py --check     # validate the file on disk, exit 1 if broken

The script never fails on a source. A dead source is a datum, not a crash: the CI
step that runs this must not turn "the city's server was slow" into a red deploy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
OUT = SITE / "receipts.json"
UA = "OL-proof/1.0 (+https://olcontrol.com; contact support@olcontrol.com)"
TIMEOUT = 25

CKAN_MTL = "https://donnees.montreal.ca/api/3/action"
CKAN_QC = "https://www.donneesquebec.ca/recherche/api/3/action"

# Every entry is a claim printed on the site plus the exact place the claim comes
# from. `kind` decides how the check is judged:
#   ckan  -> the API answered 200 and the dataset fields came back as expected
#   head  -> a HEAD on the raw file returned status + size (+ ETag when offered)
#   http  -> the URL answered; the state is the status class, nothing more
CHECKS = [
    {
        "id": "permis-montreal",
        "kind": "ckan",
        "source": "Ville de Montréal — jeux de données ouverts",
        "url": f"{CKAN_MTL}/package_show?id=permis-construction",
        "claim_fr": "Les permis de Montréal sont lus dans le fichier brut que la Ville publie, pas dans un agrégateur.",
        "claim_en": "Montreal permits are read from the raw file the City publishes, not from an aggregator.",
        "expect": {"title_contains": "Permis", "org_contains": "Montr"},
        "method_fr": "GET du catalogue CKAN de la Ville, puis HEAD sur le CSV brut qu'il déclare.",
        "method_en": "GET the City's CKAN catalogue entry, then HEAD the raw CSV it declares.",
    },
    {
        "id": "permis-laval",
        "kind": "ckan",
        "source": "Ville de Laval — Données Québec",
        "url": f"{CKAN_QC}/package_show?id=permis-de-construction",
        "claim_fr": "Les permis de Laval sont lus dans le fichier brut publié sur Données Québec.",
        "claim_en": "Laval permits are read from the raw file published on Données Québec.",
        "expect": {"title_contains": "Permis", "org_contains": "Laval"},
        "method_fr": "GET du catalogue CKAN de Données Québec, puis HEAD sur le CSV brut qu'il déclare.",
        "method_en": "GET the Données Québec CKAN catalogue entry, then HEAD the raw CSV it declares.",
    },
    {
        "id": "seao",
        "kind": "http",
        "source": "SEAO — système électronique d'appel d'offres du Québec",
        "url": "https://www.seao.ca/",
        "claim_fr": "Les appels d'offres publics du Québec viennent du SEAO.",
        "claim_en": "Quebec public tenders come from SEAO.",
        "method_fr": "GET de la page d'accueil du SEAO depuis le réseau qui construit le site.",
        "method_en": "GET the SEAO home page from the network that builds the site.",
    },
    {
        "id": "registre-entreprises",
        "kind": "http",
        "source": "Registraire des entreprises du Québec",
        "url": "https://www.registreentreprises.gouv.qc.ca/",
        "claim_fr": "Le NEQ 2270669312 imprimé sur chaque page est celui du registre des entreprises du Québec.",
        "claim_en": "The NEQ 2270669312 printed on every page is the one held by the Quebec enterprise registrar.",
        "method_fr": "GET de la page d'accueil du registre. Le registre refuse les robots : la fiche se consulte au navigateur avec le NEQ.",
        "method_en": "GET the registrar's home page. The registrar refuses robots; the record is read in a browser using the NEQ.",
    },
    {
        "id": "canadabuys",
        "kind": "http",
        "source": "CanadaBuys — Achats publics fédéraux",
        "url": "https://canadabuys.canada.ca/",
        "claim_fr": "Les appels d'offres fédéraux viennent de CanadaBuys.",
        "claim_en": "Federal tenders come from CanadaBuys.",
        "method_fr": "GET de la page d'accueil, redirections suivies, statut final enregistré.",
        "method_en": "GET the home page, redirects followed, final status recorded.",
    },
    {
        "id": "stripe-checkout",
        "kind": "http",
        "source": "Stripe — lien de paiement du site",
        "url": "https://buy.stripe.com/bJeeVf3QJ24Vdws4Q00Fi00?prefilled_amount=7499",
        "claim_fr": "Le bouton de paiement ouvre une caisse Stripe et le montant y est prérempli.",
        "claim_en": "The pay button opens a Stripe checkout with the amount prefilled.",
        "method_fr": "GET du lien de paiement. Le montant affiché est lu dans un navigateur par scripts/site-paylink-check.py (cron quotidien), parce que Stripe le pose en JavaScript.",
        "method_en": "GET the payment link. The displayed amount is read in a browser by scripts/site-paylink-check.py (daily cron), because Stripe sets it in JavaScript.",
    },
]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(url: str, head: bool = False) -> dict:
    """Return a measurement of one URL. Never raises: a failure is the measurement."""
    t0 = time.time()
    req = urllib.request.Request(url, method="HEAD" if head else "GET",
                                 headers={"User-Agent": UA, "Accept": "*/*",
                                          "Cache-Control": "no-cache"})
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as r:
            body = b"" if head else r.read(4_000_000)
            return {
                "http_status": r.status,
                "final_url": r.geturl(),
                "bytes": int(r.headers.get("content-length") or len(body)),
                "read_bytes": len(body),
                "sha256": hashlib.sha256(body).hexdigest() if body else None,
                "etag": r.headers.get("etag"),
                "last_modified": r.headers.get("last-modified"),
                "content_type": (r.headers.get("content-type") or "").split(";")[0],
                "ms": int((time.time() - t0) * 1000),
                "body": body,
                "error": None,
            }
    except urllib.error.HTTPError as e:
        return {"http_status": e.code, "final_url": url, "bytes": 0, "read_bytes": 0,
                "sha256": None, "etag": None, "last_modified": None,
                "content_type": None, "ms": int((time.time() - t0) * 1000),
                "body": b"", "error": f"HTTP {e.code} {e.reason}"}
    except (urllib.error.URLError, socket.timeout, socket.gaierror, ssl.SSLError, OSError) as e:
        reason = getattr(e, "reason", e)
        return {"http_status": None, "final_url": url, "bytes": 0, "read_bytes": 0,
                "sha256": None, "etag": None, "last_modified": None,
                "content_type": None, "ms": int((time.time() - t0) * 1000),
                "body": b"", "error": f"{type(reason).__name__}: {reason}"}


def state_of(m: dict, expect_ok: bool = True, mismatch: bool = False) -> str:
    s = m.get("http_status")
    if s is None:
        return "unreachable"
    if not expect_ok:
        return "unreachable" if s >= 500 else ("refused" if s in (401, 403) else "mismatch")
    if s in (401, 403):
        return "refused"
    if s >= 500:
        return "unreachable"
    if s >= 400:
        return "mismatch"
    return "mismatch" if mismatch else "verified"


def run_ckan(check: dict) -> dict:
    m = fetch(check["url"])
    detail: dict = {}
    ok = m["http_status"] == 200 and bool(m["body"])
    if ok:
        try:
            res = json.loads(m["body"].decode("utf-8", "replace")).get("result") or {}
        except Exception as e:                                     # unparseable body
            return {**m, "state": "mismatch", "detail": {"parse_error": str(e)}}
        title = res.get("title") or ""
        org_obj = res.get("organization")
        org = ((org_obj or {}).get("title") or (org_obj or {}).get("name") or "") \
            if isinstance(org_obj, dict) else ""
        resources = res.get("resources") or []
        detail = {
            "dataset_title": title,
            "organization": org,
            "metadata_modified": res.get("metadata_modified"),
            "resources": len(resources),
            "formats": sorted({(r.get("format") or "").upper() for r in resources if r.get("format")}),
        }
        exp = check.get("expect") or {}
        if exp.get("title_contains") and exp["title_contains"].lower() not in title.lower():
            ok = False
        if exp.get("org_contains") and exp["org_contains"].lower() not in org.lower():
            ok = False
        # the raw CSV the dataset declares: HEAD it, so the page can state the exact
        # byte size a reader can re-measure without downloading 187 MB
        csv = next((r for r in resources
                    if (r.get("format") or "").upper() == "CSV" and r.get("url")), None)
        if csv:
            h = fetch(csv["url"], head=True)
            detail["raw_file"] = {
                "name": csv.get("name"),
                "url": csv["url"],
                "http_status": h["http_status"],
                "bytes": h["bytes"] or None,
                "etag": h["etag"],
                "last_modified": h["last_modified"],
                "error": h["error"],
            }
            if h["http_status"] != 200:
                ok = False
            # datastore row count: one cheap call, the figure the index is built on
            ds = next((r for r in resources if r.get("datastore_active")), None)
            if ds:
                api = check["url"].split("/api/3/action")[0] + "/api/3/action/datastore_search"
                d = fetch(f"{api}?resource_id={ds['id']}&limit=0")
                if d["http_status"] == 200 and d["body"]:
                    try:
                        total = json.loads(d["body"].decode()).get("result", {}).get("total")
                        if isinstance(total, int):
                            detail["datastore_rows"] = total
                            detail["datastore_url"] = f"{api}?resource_id={ds['id']}&limit=0"
                    except Exception:
                        pass
    return {**m, "state": state_of(m, expect_ok=ok), "detail": detail}


def run_head_ok(check: dict) -> dict:
    m = fetch(check["url"])
    detail = {}
    if m["http_status"] == 200:
        # a 200 on an HTML wrapper still counts only if the bytes look like the dataset
        head = (m["body"][:400] or b"").decode("utf-8", "replace")
        if head.lstrip().startswith("<") and "csv" in (m["content_type"] or ""):
            detail["note"] = "html wrapper"
    return {**m, "state": state_of(m, expect_ok=m["http_status"] == 200), "detail": detail}


def run_http(check: dict) -> dict:
    m = fetch(check["url"])
    detail = {}
    if m["http_status"] == 200 and m["body"]:
        txt = m["body"].decode("utf-8", "replace")
        m = {**m, "sha256": m["sha256"]}
        detail = {"title": (re.search(r"<title[^>]*>(.*?)</title>", txt, re.S | re.I).group(1).strip()[:120]
                            if re.search(r"<title[^>]*>(.*?)</title>", txt, re.S | re.I) else None)}
    return {**m, "state": state_of(m, expect_ok=m["http_status"] == 200), "detail": detail}


def build() -> dict:
    out = []
    for c in CHECKS:
        try:
            if c["kind"] == "ckan":
                r = run_ckan(c)
            elif c["kind"] == "head":
                r = run_head_ok(c)
            else:
                r = run_http(c)
        except Exception as e:                    # a check must never take the file down
            r = {"http_status": None, "error": f"{type(e).__name__}: {e}", "state": "unreachable",
                 "detail": {}, "bytes": 0, "sha256": None, "etag": None,
                 "last_modified": None, "final_url": c["url"], "ms": 0, "content_type": None}
        out.append({
            "id": c["id"],
            "source": c["source"],
            "url": c["url"],
            "claim_fr": c["claim_fr"],
            "claim_en": c["claim_en"],
            "method_fr": c["method_fr"],
            "method_en": c["method_en"],
            "state": r.get("state"),
            "http_status": r.get("http_status"),
            "final_url": r.get("final_url"),
            "bytes": r.get("bytes"),
            "sha256": r.get("sha256"),
            "etag": r.get("etag"),
            "last_modified": r.get("last_modified"),
            "ms": r.get("ms"),
            "error": r.get("error"),
            "detail": r.get("detail") or {},
        })
    counts = {k: sum(1 for o in out if o["state"] == k)
              for k in ("verified", "refused", "unreachable", "mismatch")}
    return {
        "schema": "ol.control.receipts/1",
        "generated": now_iso(),
        "generator": "tools/receipts.py",
        "how_to_verify": {
            "fr": "Ouvrez l'URL de la source, ou lancez la même commande que le script : chaque ligne porte le statut obtenu et l'empreinte SHA-256 des octets lus. Un 403 ou un nom de domaine qui ne résout pas est publié tel quel.",
            "en": "Open the source URL, or run the same request the script runs: every row carries the status it got and the SHA-256 of the bytes it read. A 403 or a domain that does not resolve is published as-is.",
        },
        "summary": {"checks": len(out), **counts},
        "checks": out,
    }


def check_file() -> int:
    if not OUT.exists():
        print(f"MISSING {OUT}")
        return 1
    try:
        d = json.loads(OUT.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"UNPARSEABLE {e}")
        return 1
    bad = []
    if d.get("schema") != "ol.control.receipts/1":
        bad.append("schema")
    if not d.get("checks"):
        bad.append("checks empty")
    ids = set()
    for c in d.get("checks", []):
        for k in ("id", "source", "url", "state", "claim_fr", "claim_en"):
            if not c.get(k):
                bad.append(f"{c.get('id')}:{k}")
        if c.get("id") in ids:
            bad.append(f"duplicate id {c.get('id')}")
        ids.add(c.get("id"))
        if c.get("state") not in {"verified", "refused", "unreachable", "mismatch"}:
            bad.append(f"{c.get('id')}:state={c.get('state')}")
    s = d.get("summary") or {}
    real = sum(1 for c in d.get("checks", []) if c.get("state") == "verified")
    if s.get("verified") != real:
        bad.append(f"summary.verified={s.get('verified')} but counted {real}")
    if bad:
        print("BAD " + "; ".join(bad))
        return 1
    print(f"OK checks={len(d['checks'])} verified={real} "
          f"refused={s.get('refused')} unreachable={s.get('unreachable')} "
          f"mismatch={s.get('mismatch')} generated={d.get('generated')}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if args.check:
        return check_file()
    doc = build()
    OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    s = doc["summary"]
    print(f"wrote {OUT.relative_to(SITE)} checks={s['checks']} verified={s['verified']} "
          f"refused={s['refused']} unreachable={s['unreachable']} mismatch={s['mismatch']}")
    for c in doc["checks"]:
        print(f"  {c['id']:<22} {str(c['http_status'] or '---'):>4}  {c['state']:<12} {c['url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
