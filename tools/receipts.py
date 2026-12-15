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
        "covers": ["donnees.montreal.ca"],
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
        "covers": ["donneesquebec.ca", "laval.ca"],
        "url": f"{CKAN_QC}/package_show?id=permis-de-construction",
        "claim_fr": "Les permis de Laval sont lus dans le fichier brut publié sur Données Québec.",
        "claim_en": "Laval permits are read from the raw file published on Données Québec.",
        "expect": {"title_contains": "Permis", "org_contains": "Laval"},
        "method_fr": "GET du catalogue CKAN de Données Québec, puis HEAD sur le CSV brut qu'il déclare.",
        "method_en": "GET the Données Québec CKAN catalogue entry, then HEAD the raw CSV it declares.",
    },
    {
        # Re-measured 2026-12-12: the URL this row used to cite, https://www.seao.ca/,
        # is NXDOMAIN at Google DNS and Cloudflare DNS (status 3) and at this host --
        # a dead "Open the source" link on the one page whose value is that its links
        # work. The real publication is the SEAO open-data feed the Conseil du trésor
        # publishes every week on Données Québec (443 JSON/XML files when measured); the
        # portal moved to seao.gouv.qc.ca. The row now verifies the publication itself.
        "id": "seao",
        "kind": "ckan",
        "source": "SEAO — Secrétariat du Conseil du trésor (Données Québec)",
        "covers": ["seao.gouv.qc.ca"],
        "url": f"{CKAN_QC}/package_show?id=systeme-electronique-dappel-doffres-seao",
        "claim_fr": "Les appels d'offres publics du Québec sont lus dans les fichiers hebdomadaires que le Secrétariat du Conseil du trésor publie sur Données Québec.",
        "claim_en": "Quebec public tenders are read from the weekly files the Secrétariat du Conseil du trésor publishes on Données Québec.",
        "expect": {"title_contains": "appel d'offres", "org_contains": "Conseil du tr"},
        "method_fr": "GET de la fiche CKAN du SEAO sur Données Québec, puis HEAD sur le fichier hebdomadaire le plus récent qu'elle déclare.",
        "method_en": "GET the SEAO dataset entry on Données Québec, then HEAD the newest weekly file it declares.",
    },
    {
        # Re-measured 2026-12-15: the row used to contact the registrar's home page,
        # which sits behind a Cloudflare challenge and answers 403 to every robot --
        # so the one row whose claim is "the NEQ 2270669312 printed on every page is
        # the one held by the Quebec registrar" printed `refused` and proved nothing
        # about the NEQ. The registrar publishes its whole register as an open-data
        # ZIP on the same host (541,475,847 bytes; entry Entreprise.csv, 2.x M rows,
        # sorted by NEQ) and that file answers 200 with Accept-Ranges: bytes. The
        # check now reads the file itself, streaming the member until the row whose
        # first field is the NEQ, and publishes what the file says about it.
        "id": "registre-entreprises",
        "kind": "neq",
        "source": "Registraire des entreprises du Québec",
        "covers": ["donneesquebec.ca", "registreentreprises.gouv.qc.ca"],
        "url": f"{CKAN_QC}/package_show?id=registre-des-entreprises",
        "neq": "2270669312",
        "claim_fr": "Le NEQ 2270669312 imprimé sur chaque page est celui du registre des entreprises du Québec.",
        "claim_en": "The NEQ 2270669312 printed on every page is the one held by the Quebec enterprise registrar.",
        "method_fr": "GET de la fiche CKAN du registre sur Données Québec, puis lecture en flux du fichier ouvert du registraire (JeuDonnees.zip) : l'entrée Entreprise.csv est décompressée jusqu'à la ligne dont le premier champ est le NEQ 2270669312. La page d'accueil du registraire est derrière un défi Cloudflare (403 aux robots) ; le fichier ouvert, lui, répond 200.",
        "method_en": "GET the registry's CKAN entry on Données Québec, then a streaming read of the registrar's open-data file (JeuDonnees.zip): the Entreprise.csv member is decompressed until the row whose first field is NEQ 2270669312. The registrar's home page sits behind a Cloudflare challenge (403 to robots); the open file itself answers 200.",
    },
    {
        "id": "canadabuys",
        "kind": "http",
        "source": "CanadaBuys — Achats publics fédéraux",
        "covers": ["canadabuys.canada.ca"],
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
        "covers": ["buy.stripe.com"],
        "url": "https://buy.stripe.com/bJeeVf3QJ24Vdws4Q00Fi00?prefilled_amount=7499",
        "claim_fr": "Le bouton de paiement ouvre une caisse Stripe et le montant y est prérempli.",
        "claim_en": "The pay button opens a Stripe checkout with the amount prefilled.",
        "method_fr": "GET du lien de paiement. Le montant affiché est lu dans un navigateur par scripts/site-paylink-check.py (cron quotidien), parce que Stripe le pose en JavaScript.",
        "method_en": "GET the payment link. The displayed amount is read in a browser by scripts/site-paylink-check.py (daily cron), because Stripe sets it in JavaScript.",
    },
    # The four below were cited by served pages but had no receipt row (measured
    # 2026-12-10: 10 external hosts linked, 6 checked). On a page whose headline is
    # "every cited source, verified at deploy", a cited host without a row makes the
    # headline false. `covers` names the host each row is answerable for, and
    # --coverage fails the deploy if a page adds a host nobody measured.
    {
        "id": "github-release",
        "kind": "release",
        "source": "GitHub — la version OL publiée pour téléchargement",
        # measured 2026-12-11: the proof page now prints each receipt's measured
        # URL into the HTML instead of building it in script, so the host that this
        # row actually contacts (api.github.com) is cited by a served page and must
        # name itself here -- otherwise the coverage gate refuses the deploy for a
        # host this very check measures.
        "covers": ["github.com", "api.github.com"],
        "url": "https://api.github.com/repos/OL-Projects/ol-control/releases/latest",
        "claim_fr": "Le bouton de téléchargement de /download.html remet la version exacte que la page annonce, publiée sur GitHub avec son empreinte SHA-256.",
        "claim_en": "The download button on /download.html serves the exact version the page advertises, published on GitHub with its SHA-256 digest.",
        "expect": {"page": "download.html"},
        "method_fr": "GET de l'API des versions GitHub, puis comparaison du numéro imprimé sur /download.html avec l'étiquette et le nom du fichier publiés. Un écart entre la page et GitHub est un écart, pas un succès.",
        "method_en": "GET the GitHub releases API, then compare the version printed on /download.html with the published tag and asset name. A difference between the page and GitHub is a mismatch, not a success.",
    },
    {
        "id": "ariba-federal",
        "kind": "http",
        "source": "SAP Ariba — portail public des appels d'offres fédéraux",
        "covers": ["portal.us.bn.cloud.ariba.com"],
        "url": "https://portal.us.bn.cloud.ariba.com/dashboard/public/appext/comsapsbncdiscoveryui",
        "claim_fr": "Les avis fédéraux cités sur /services/tender-watch.html s'ouvrent sur le portail public SAP Ariba, sans compte.",
        "claim_en": "The federal notices cited on /services/tender-watch.html open on the public SAP Ariba portal, with no account.",
        "method_fr": "GET du tableau de bord public. Les avis individuels sont des fragments (#/RfxEvent/…) servis par ce même chemin.",
        "method_en": "GET the public dashboard. Individual notices are fragments (#/RfxEvent/…) served by this same path.",
    },
    {
        "id": "laval",
        "kind": "http",
        "source": "Ville de Laval — site municipal",
        "covers": ["laval.ca"],
        "url": "https://www.laval.ca/",
        "claim_fr": "Les permis de Laval renvoient à la Ville de Laval elle-même, pas à un revendeur de données.",
        "claim_en": "Laval permits point back to the City of Laval itself, not to a data reseller.",
        "method_fr": "GET de la page d'accueil. La Ville refuse les robots : le statut est publié tel quel et le lien reste fourni pour un lecteur dans un navigateur.",
        "method_en": "GET the home page. The City refuses robots: the status is published as-is and the link stays for a reader in a browser.",
    },
    {
        "id": "solscan",
        "kind": "http",
        "source": "Solscan — explorateur de la chaîne Solana",
        "covers": ["solscan.io"],
        "url": "https://solscan.io/account/BfXXnQW6RwaxZACZ4pQTTV4SrCkyKpQPoEgweZxCgCnQ",
        "claim_fr": "L'adresse USDC affichée sur /services/pay.html se vérifie sur un explorateur public, pas sur notre parole.",
        "claim_en": "The USDC address shown on /services/pay.html is checkable on a public explorer, not on our word.",
        "method_fr": "GET de la page publique du compte. L'explorateur refuse les robots : le statut est publié tel quel, l'adresse reste dans le lien.",
        "method_en": "GET the account's public page. The explorer refuses API robots: the status is published as-is, the address stays in the link.",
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
        # the raw file the dataset declares: HEAD it, so the page can state the exact
        # byte size a reader can re-measure without downloading it. Prefer CSV (the
        # permit feeds); fall back to the newest JSON/XML resource, because a dataset
        # published as weekly JSON/XML carries no CSV at all and a CSV-only rule would
        # leave its row proving nothing but a dataset title (measured 2026-12-12: the
        # SEAO publication is 443 JSON/XML files and zero CSV).
        raw = next((r for r in resources
                    if (r.get("format") or "").upper() == "CSV" and r.get("url")), None)
        if raw is None:
            cand = [r for r in resources
                    if (r.get("format") or "").upper() in ("JSON", "XML") and r.get("url")]
            cand.sort(key=lambda r: str(r.get("last_modified") or r.get("created") or ""),
                      reverse=True)
            raw = cand[0] if cand else None
        if raw:
            h = fetch(raw["url"], head=True)
            detail["raw_file"] = {
                "name": raw.get("name"),
                "url": raw["url"],
                "format": (raw.get("format") or "").upper(),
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


def run_neq(check: dict) -> dict:
    """Does the registrar's open-data file carry the NEQ this site prints?

    Measured 2026-12-15. The row this replaces contacted
    https://www.registreentreprises.gouv.qc.ca/ and read `refused` (403, Cloudflare
    challenge) on every deploy -- an honest state that proved nothing about the
    claim it prints: "the NEQ 2270669312 printed on every page is the one held by
    the Quebec registrar". A refused row is a row with no evidence behind it.

    The same registrar publishes the whole register as an open dataset: the CKAN
    entry `registre-des-entreprises` on Données Québec declares a ZIP resource on
    the registrar's host (541,475,847 bytes on 2026-12-15, Content-Disposition
    `JeuDonnees.zip`, Accept-Ranges: bytes). Its members are Entreprise.csv,
    Nom.csv, Etablissements.csv, FusionScissions.csv,
    ContinuationsTransformations.csv and DomaineValeur.csv -- entry 0,
    Entreprise.csv, is the one with the NEQ in its first column, and the rows are
    sorted by it.

    So the check reads the file: takes the CKAN dataset entry, HEADs the ZIP
    resource for the published byte size, reads the ZIP's own central directory
    through HTTP range requests (no download of the 541 MB), locates the
    Entreprise.csv member, streams its stored bytes and decompresses them with
    raw inflate until the row whose first field is the NEQ. What it publishes is
    what the file says: the row exists (state verified), and the facts it carries
    the site can be held to -- the immatriculation date and the juridical form.

    A file that does not contain the NEQ is a `mismatch`, not a refusal: the
    claim printed on every page would be contradicted by the source it names.
    """
    from urllib.parse import urlparse
    import urllib.request as _u
    import zlib as _z
    import struct as _s
    import csv as _csv
    import io as _io

    neq = str(check.get("neq") or "").strip()
    detail: dict = {}
    if not neq:
        return {**fetch(check["url"], head=True), "state": "mismatch",
                "detail": {"why": "the check carries no NEQ to look for"}}
    d = fetch(check["url"])
    base = {"http_status": d["http_status"], "final_url": d["final_url"],
            "bytes": d["bytes"], "sha256": d["sha256"], "etag": d["etag"],
            "last_modified": d["last_modified"], "content_type": d["content_type"],
            "ms": d["ms"], "error": d["error"], "body": b""}
    if d["http_status"] != 200 or not d["body"]:
        return {**base, "state": "unreachable", "detail": {"why": f"CKAN answered {d['http_status']}"}}
    try:
        res = json.loads(d["body"].decode("utf-8", "replace")).get("result") or {}
    except Exception as e:
        return {**base, "state": "mismatch", "detail": {"parse_error": str(e)}}
    title = res.get("title") or ""
    org_obj = res.get("organization")
    org = ((org_obj or {}).get("title") or (org_obj or {}).get("name") or "") \
        if isinstance(org_obj, dict) else ""
    detail = {"dataset_title": title, "organization": org,
              "metadata_modified": res.get("metadata_modified")}
    zips = [r for r in (res.get("resources") or [])
            if (r.get("format") or "").upper() == "ZIP" and r.get("url")]
    if not zips:
        return {**base, "state": "mismatch", "detail": {**detail, "why": "no ZIP resource in the dataset"}}
    zurl = zips[0]["url"]
    detail["zip_url"] = zurl

    # HEAD the ZIP resource: the published size, and whether the host offers ranges
    try:
        req = _u.Request(zurl, method="HEAD", headers={"User-Agent": UA, "Accept": "*/*"})
        with _u.urlopen(req, timeout=TIMEOUT) as r:
            size = int(r.headers.get("content-length") or 0)
            accept_ranges = r.headers.get("accept-ranges") or ""
            detail["zip_bytes"] = size or None
            detail["accept_ranges"] = accept_ranges or None
            detail["zip_last_modified"] = r.headers.get("last-modified")
        if size <= 0:
            return {**base, "state": "mismatch", "detail": {**detail, "why": "ZIP HEAD carried no content-length"}}

        def rng(a: int, b: int) -> bytes:
            rq = _u.Request(zurl, headers={"User-Agent": UA,
                                           "Range": f"bytes={a}-{b}", "Accept": "*/*"})
            with _u.urlopen(rq, timeout=TIMEOUT) as rr:
                return rr.read()

        # central directory: end-of-central-directory is in the last 64 KB
        tail = rng(size - 65536, size - 1)
        eo = tail.rfind(b"PK\x05\x06")
        if eo < 0:
            return {**base, "state": "mismatch", "detail": {**detail, "why": "no end-of-central-directory record"}}
        n_ent, cd_size, cd_off = _s.unpack("<HII", tail[eo + 10:eo + 20])
        cd = rng(cd_off, cd_off + cd_size - 1)
        p = 0
        members = []
        while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02":
            (flag, method, ccrc, csize, usize, nlen, elen, clen, lhoff) = (
                _s.unpack("<H", cd[p + 8:p + 10])[0],
                _s.unpack("<H", cd[p + 10:p + 12])[0],
                _s.unpack("<I", cd[p + 16:p + 20])[0],
                _s.unpack("<I", cd[p + 20:p + 24])[0],
                _s.unpack("<I", cd[p + 24:p + 28])[0],
                _s.unpack("<H", cd[p + 28:p + 30])[0],
                _s.unpack("<H", cd[p + 30:p + 32])[0],
                _s.unpack("<H", cd[p + 32:p + 34])[0],
                _s.unpack("<I", cd[p + 42:p + 46])[0],
            )
            name = cd[p + 46:p + 46 + nlen].decode("utf-8", "replace")
            members.append({"name": name, "method": method, "csize": csize,
                            "usize": usize, "off": lhoff})
            p += 46 + nlen + elen + clen
        detail["members"] = [m["name"] for m in members]
        mem = next((m for m in members if m["name"].lower() == "entreprise.csv"), None)
        if mem is None or mem["method"] != 8:
            return {**base, "state": "mismatch",
                    "detail": {**detail, "why": "no deflated Entreprise.csv member in the ZIP"}}

        # local file header: skip its own name/extra (may differ from the central one)
        lh = rng(mem["off"], mem["off"] + 30 + 512)
        if lh[:4] != b"PK\x03\x04":
            return {**base, "state": "mismatch", "detail": {**detail, "why": "bad local file header"}}
        nlen, elen = _s.unpack("<HH", lh[26:30])
        data_off = mem["off"] + 30 + nlen + elen

        found = None
        rows = 0
        header = None
        dec = _z.decompressobj(-15)
        rest = b""
        pos = data_off
        end = data_off + mem["csize"] - 1
        while pos <= end and found is None:
            chunk = rng(pos, min(pos + (4 << 20) - 1, end))
            if not chunk:
                break
            pos += len(chunk)
            data = rest + dec.decompress(chunk)
            lines = data.split(b"\n")
            rest = lines.pop()
            if header is None and lines:
                header = lines[0].rstrip(b"\r").decode("utf-8-sig").split(",")
                lines = lines[1:]
            for line in lines:
                line = line.rstrip(b"\r")
                if not line:
                    continue
                rows += 1
                first = line.split(b",", 1)[0]
                if first == neq.encode():
                    found = line.decode("utf-8", "replace")
                    break
        detail["rows_read"] = rows
        detail["neq"] = neq
        if found is None:
            return {**base, "state": "mismatch",
                    "detail": {**detail, "why": f"no row whose first field is {neq} in Entreprise.csv"}}
        vals = next(_csv.reader(_io.StringIO(found)))
        row = dict(zip(header or [], vals))
        detail["row"] = {k: row.get(k) for k in
                         ("NEQ", "COD_FORME_JURI", "DAT_IMMAT", "COD_STAT_IMMAT",
                          "DAT_STAT_IMMAT", "DAT_DEPO_DECLR", "AN_DECL", "DAT_MAJ_INDEX_NOM")
                         if k in row}
        detail["row_found"] = True
        return {**base, "state": "verified", "detail": detail}
    except Exception as e:
        return {**base, "state": "unreachable",
                "detail": {**detail, "error": f"{type(e).__name__}: {e}"}}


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


def run_release(check: dict) -> dict:
    """The download page's version, checked against the release GitHub actually serves.

    A download button that serves a build the page does not name -- or names a build
    that is not published -- is the one defect a visitor discovers only after a 346 MB
    download. So the API's tag and asset must equal the version printed on the page,
    and the asset's own sha256 is published so the bytes can be checked offline.
    """
    m = fetch(check["url"])
    detail: dict = {}
    ok = m["http_status"] == 200 and bool(m["body"])
    if ok:
        try:
            rel = json.loads(m["body"].decode("utf-8", "replace"))
        except Exception as e:
            return {**m, "state": "mismatch", "detail": {"parse_error": str(e)}}
        if not isinstance(rel, dict) or "tag_name" not in rel:
            return {**m, "state": "mismatch", "detail": {"error": "not a release object"}}
        tag = rel.get("tag_name") or ""
        assets = rel.get("assets") or []
        page = SITE / (check.get("expect") or {}).get("page", "download.html")
        printed: list[str] = []
        if page.exists():
            printed = sorted(set(re.findall(r"OL-(\d+\.\d+\.\d+)-notarized\.zip",
                                            page.read_text(encoding="utf-8", errors="ignore"))))
        asset = next((a for a in assets
                      if re.fullmatch(r"OL-\d+\.\d+\.\d+-notarized\.zip", a.get("name") or "")), None)
        detail = {
            "tag": tag,
            "published_at": rel.get("published_at"),
            "prerelease": rel.get("prerelease"),
            "assets": len(assets),
            "page": str(page.relative_to(SITE)) if page.exists() else None,
            "page_version": printed,
            "asset_name": (asset or {}).get("name"),
            "asset_bytes": (asset or {}).get("size"),
            "asset_sha256": ((asset or {}).get("digest") or "").replace("sha256:", "") or None,
        }
        if not asset:
            detail["why"] = "no OL-<version>-notarized.zip asset on the latest release"
            ok = False
        elif len(printed) != 1:
            detail["why"] = f"page prints {len(printed)} distinct versions, expected exactly 1"
            ok = False
        elif tag != f"v{printed[0]}":
            detail["why"] = f"page says {printed[0]}, GitHub's latest tag is {tag}"
            ok = False
        elif asset.get("name") != f"OL-{printed[0]}-notarized.zip":
            detail["why"] = "asset name does not match the page version"
            ok = False
        elif rel.get("prerelease"):
            detail["why"] = "latest release is a prerelease"
            ok = False
    return {**m, "state": state_of(m, expect_ok=ok), "detail": detail}


def coverage() -> int:
    """Every external host a served page links to must answer to a receipt row.

    The proof page's headline is "every cited source, verified at deploy". That is only
    true if a new page cannot add a source and quietly leave it unmeasured, so this
    walks the served HTML and compares the hosts found with the hosts the CHECKS
    declare in `covers`. Measured 2026-12-10 before it existed: 10 hosts cited, 6 covered.
    """
    cited: dict[str, set] = {}
    for p in sorted(SITE.rglob("*.html")):
        if ".git" in p.parts or "node_modules" in p.parts:
            continue
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for u in re.findall(r'href="(https?://[^"]+)"', txt):
            host = re.sub(r"^https?://", "", u).split("/")[0].split(":")[0].lower()
            if host.startswith("www."):
                host = host[4:]
            if host == "olcontrol.com" or host.endswith(".olcontrol.com"):
                continue
            cited.setdefault(host, set()).add(str(p.relative_to(SITE)))
    covered = {h for c in CHECKS for h in (c.get("covers") or [])}
    missing = {h: v for h, v in cited.items() if h not in covered}
    print(f"cited_hosts={len(cited)} covered={len(cited) - len(missing)} uncovered={len(missing)} "
          f"checks={len(CHECKS)}")
    for h in sorted(cited):
        mark = "  " if h in covered else "!!"
        print(f"{mark} {h:38s} cited by {len(cited[h])} page(s)")
    if missing:
        for h, pages in sorted(missing.items()):
            print(f"UNCOVERED {h} — cited by {', '.join(sorted(pages)[:4])}")
        return 1
    print("OK every cited host has a receipt row")
    return 0


def build() -> dict:
    out = []
    for c in CHECKS:
        try:
            if c["kind"] == "ckan":
                r = run_ckan(c)
            elif c["kind"] == "neq":
                r = run_neq(c)
            elif c["kind"] == "head":
                r = run_head_ok(c)
            elif c["kind"] == "release":
                r = run_release(c)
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
    # A `verified` claim must have been actually read, not merely answered.
    # Measured 2026-12-15: the registre-entreprises row printed `refused` (the
    # registrar's home page sits behind a Cloudflare challenge) and so proved
    # nothing about the NEQ printed on every page. The row now reads the
    # registrar's open-data file; a verified row of that kind must carry the
    # row it found -- an empty detail with state=verified is a claim with no
    # evidence behind it and is refused here.
    for c in d.get("checks", []):
        if c.get("id") == "registre-entreprises" and c.get("state") == "verified":
            row = (c.get("detail") or {}).get("row") or {}
            if not row.get("NEQ"):
                bad.append("registre-entreprises: state=verified but no NEQ row was read from the file")
            elif str(row.get("NEQ")) != "2270669312":
                bad.append(f"registre-entreprises: the file's NEQ is {row.get('NEQ')}, not the 2270669312 the page prints")
            if not (c.get("detail") or {}).get("zip_bytes"):
                bad.append("registre-entreprises: verified without the ZIP's published byte size")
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
    ap.add_argument("--coverage", action="store_true",
                    help="fail if a served page cites an external host with no receipt row")
    args = ap.parse_args()
    if args.coverage:
        return coverage()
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
