#!/usr/bin/env python3
"""L25 attack: measure French-availability on Quebec business websites.

Sample source: OpenStreetMap (ODbL) POIs with a `website` tag in five Quebec
urban areas, reduced to one row per registrable host.  No domain is guessed:
every URL below is a URL a business published about itself on the map.

Signal, per site (home page only, one request, no crawling):
  lang        <html lang="...">
  hreflang    any <link rel=alternate hreflang="fr...">
  fr-link     an anchor whose href or text points at a French version
  text        French vs English stopword mass in the visible text

Verdicts:
  FR        French is the site's own language
  BILINGUAL English-first but a French version is offered
  EN_ONLY   English-first with no French version detectable
  UNKNOWN   no usable text / unreachable

This is a HOME-PAGE SIGNAL, not a legal ruling.  See the published page.
"""
import json
import re
import ssl
import sys
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

FR_W = {"le", "la", "les", "des", "du", "et", "pour", "avec", "nous", "vous",
        "votre", "vos", "nos", "sur", "une", "est", "notre", "services", "nous",
        "chez", "tous", "plus", "sans", "être", "fait", "au", "aux", "par"}
EN_W = {"the", "and", "for", "with", "your", "our", "of", "to", "is", "we",
        "you", "in", "on", "at", "we're", "contact", "about", "all", "more",
        "from", "by", "us", "services", "shop", "home"}

SKIP_HOST = re.compile(r"(facebook|instagram|linkedin|twitter|x\.com|youtube|tiktok|"
                       r"google|tripadvisor|yelp|wikipedia|shopify\.com|canada\.ca|"
                       r"gouv\.qc\.ca|ubereats|doordash|skipthedishes|amazon|etsy)")


def http_get(url, timeout=12, cap=400_000):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "fr-CA,fr;q=0.9,en;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        raw = r.read(cap)
        ctype = r.headers.get("Content-Type", "")
        final = r.geturl()
        code = r.status
    if "html" not in ctype.lower() and "xml" not in ctype.lower():
        raise ValueError("not-html:" + ctype[:40])
    enc = "utf-8"
    m = re.search(r"charset=([\w-]+)", ctype, re.I)
    if m:
        enc = m.group(1)
    return code, final, raw.decode(enc, errors="replace")


def visible_text(html):
    h = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html)
    h = re.sub(r"(?s)<[^>]+>", " ", h)
    h = re.sub(r"&[a-z]+;|&#\d+;", " ", h)
    return re.sub(r"\s+", " ", h)


def scan(url):
    row = {"url": url, "host": urlparse(url).netloc.lower(), "status": None,
           "final": None, "lang_attr": None, "hreflang_fr": False,
           "fr_link": False, "fr_words": 0, "en_words": 0, "verdict": "UNKNOWN",
           "error": None}
    try:
        code, final, html = http_get(url)
        row.update(status=code, final=final)
    except Exception as e:  # noqa: BLE001 - network failure is data here
        row["error"] = type(e).__name__ + ":" + str(e)[:80]
        return row

    low = html.lower()
    m = re.search(r"<html[^>]*\slang\s*=\s*[\"']([a-z]{2}(?:-[a-z0-9]{2,8})?)[\"']", low)
    row["lang_attr"] = m.group(1) if m else None

    row["hreflang_fr"] = bool(re.search(
        r"hreflang\s*=\s*[\"']fr", low))
    # a French version link: href path or query, or anchor text
    row["fr_link"] = bool(
        re.search(r"href\s*=\s*[\"'][^\"']{0,80}(?:/fr(?:/|[\"'?#])|/francais|/français|lang=fr|language=fr)", low)
        or re.search(r">\s*(?:fran[çc]ais|fr)\s*<", low)
    )

    txt = visible_text(html).lower()
    words = re.findall(r"[a-zà-ÿ']+", txt)
    fr = sum(1 for w in words if w in FR_W)
    en = sum(1 for w in words if w in EN_W)
    row["fr_words"], row["en_words"] = fr, en

    lang = (row["lang_attr"] or "")[:2]
    total = fr + en
    if total < 12:
        row["verdict"] = "UNKNOWN"
    elif lang == "fr" or (fr >= 8 and fr > en * 1.5):
        row["verdict"] = "FR"
    elif fr >= 20 and fr >= en * 0.4:
        row["verdict"] = "MIXED"
    elif row["hreflang_fr"] or row["fr_link"]:
        row["verdict"] = "BILINGUAL"
    else:
        # last check before calling it English-only: does a French path answer?
        row["verdict"] = "EN_ONLY"
        for path in ("/fr", "/fr/", "/francais"):
            try:
                _c, _f, h2 = http_get(row["final"].rstrip("/") + path, timeout=8, cap=150_000)
                t2 = visible_text(h2).lower()
                w2 = re.findall(r"[a-zà-ÿ']+", t2)
                fr2 = sum(1 for w in w2 if w in FR_W)
                en2 = sum(1 for w in w2 if w in EN_W)
                if fr2 >= 10 and fr2 >= en2:
                    row["verdict"] = "FR_UNLINKED"
                    row["fr_path"] = path
                    break
            except Exception:  # noqa: BLE001
                continue
    return row


def main(urls, out_json, workers=14):
    rows = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, r in enumerate(ex.map(scan, urls), 1):
            rows.append(r)
            if i % 50 == 0:
                print(f"  {i}/{len(urls)}", flush=True)
    agg = {}
    for r in rows:
        agg[r["verdict"]] = agg.get(r["verdict"], 0) + 1
    payload = {"scanned_at_utc": __import__("datetime").datetime.utcnow()
               .replace(microsecond=0).isoformat() + "Z",
               "n": len(rows), "verdicts": agg, "rows": rows}
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    print(json.dumps(agg, indent=1))
    return payload


if __name__ == "__main__":
    src, out = sys.argv[1], sys.argv[2]
    urls = json.load(open(src))
    main(urls, out)
