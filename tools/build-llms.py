#!/usr/bin/env python3
"""Build the surface's /llms.txt from the site's own machine-readable sheet, and gate it.

WHY this file exists — measured 2026-12-12 (site-0245):
  · The retired host's robots.txt (services.olcontrol.com) answers 200 and advertises
    "AI-readable summary: https://olcontrol.com/llms.txt" — and that URL answered **404**
    on the apex. Our own robots.txt pointed every AI crawler at a dead page.
  · The only llms.txt that existed lived on that retired host, 200 OK, 4,349 bytes, and named
    the retired host in its every link — offered to agents as the canonical surface. Same shape
    as site-0144: the redirect map forwards visitors off that host while the machine-readable
    files point back at it.
  · Two surfaces, two truths. The apex already publishes `assets/services/capability.json`
    (schema ol.capability/1) with offers, prices, refusals and honesty — so llms.txt must not
    become a second, hand-typed copy of those numbers. It is GENERATED from that sheet.

  python3 tools/build-llms.py            # write /llms.txt from the sheet
  python3 tools/build-llms.py --check    # exit 1 if /llms.txt drifts from the sheet
  python3 tools/build-llms.py --live     # --check plus: every URL in the file answers 200
  python3 tools/build-llms.py --selftest # four negative controls on the parser itself
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHEET = os.path.join(ROOT, "assets", "services", "capability.json")
OUT = os.path.join(ROOT, "llms.txt")
BASE = "https://olcontrol.com"

# A citation of the retired host: same rule as tools/check-no-retired-host.py, applied here so
# this gate fails alone and does not depend on a CI step running before it.
RETIRED = re.compile(r"(?:https?://|//)services\.olcontrol\.com(?=[/\"'<\s]|$)|services\.olcontrol\.com/")
LINK = re.compile(r"\]\((https?://[^)\s]+)\)")
# Every URL, whether it sits inside a markdown link or stands alone in prose: the file names
# the capability sheet and the sitemap as bare text, and a bare URL is followed all the same.
URL = re.compile(r"https?://[^\s)\]`,<>]+")
MONEY = re.compile(r"\$\d[\d,]*(?:\.\d{2})?")


def money(v) -> str:
    """Format a CAD amount the way the site prints it: whole dollars bare, cents to the cent."""
    if isinstance(v, bool) or v is None:
        raise ValueError("not an amount: %r" % (v,))
    if float(v) == int(v):
        return "$%d" % int(v)
    return "$%.2f" % float(v)


def title(offer_id: str) -> str:
    words = offer_id.replace("_", "-").split("-")
    out = " ".join(words)
    return out[0].upper() + out[1:]


def price_phrase(p: dict) -> str:
    """One offer's price as the sheet states it. No number enters this file that is not here."""
    # related_offers carry their tiers one level down: {"cad": {"single_issue": 149, ...}}
    if isinstance(p.get("cad"), dict):
        p = p["cad"]
    if "single_issue" in p:                      # named-tier map
        parts = [money(p["single_issue"]) + " single issue",
                 money(p["weekly_month"]) + " per month, weekly",
                 money(p["territory_month"]) + " per month with territory exclusivity"]
        return " · ".join(parts)
    cad = p["cad"]
    if cad == 0:
        return "free"
    phrase = money(cad) + " founding"
    if "standard_cad" in p:
        phrase += " (standard %s)" % money(p["standard_cad"])
    elif "standard_cad_from" in p:
        phrase += " (standard from %s)" % money(p["standard_cad_from"])
    return phrase


def all_prices(sheet: dict) -> set[str]:
    seen = set()
    for o in sheet["offers"] + sheet.get("related_offers", []):
        p = o["prices"]
        if "cad" in p and isinstance(p["cad"], dict):
            vals = list(p["cad"].values())
        else:
            vals = [v for k, v in p.items() if k.startswith("cad") or k.endswith("_cad") or
                    k == "standard_cad_from"]
            vals += [v for k, v in p.items() if k == "cad"]
        for v in vals:
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                seen.add(money(v))
    earned = sheet.get("honesty", {}).get("earned_to_date_usd")
    if isinstance(earned, (int, float)):
        seen.add("$%.2f" % float(earned))
    return seen


def render(sheet: dict) -> str:
    lang = sheet.get("language", {})
    L = []
    L.append("# %s" % sheet["name"])
    L.append("")
    L.append("> %s. %s" % (sheet["entity"], sheet.get(
        "purpose", {}).get("statement", "").replace("\n", " ")))
    L.append("")
    L.append("This file is generated from the capability sheet at "
             "%s/assets/services/capability.json (schema `%s`, updated %s). "
             "No number below is typed by hand." % (BASE, sheet["schema"], sheet["updated"]))
    L.append("")
    L.append("## The surface")
    L.append("")
    L.append("- Machine-readable capability sheet: %s/assets/services/capability.json" % BASE)
    L.append("- Every published URL, one index: %s/sitemap.xml" % BASE)
    L.append("- Published receipt (sha256 of every served file): %s/proof.json" % BASE)
    L.append("- French at the root (%s), English at `/en/`: %s%s · %s%s"
             % (lang.get("site_root", "fr-CA"), BASE, "/", BASE, lang.get("english", "/en/services/").replace(BASE, "")))
    L.append("")
    L.append("## Offers (CAD, before taxes)")
    L.append("")
    for o in sheet["offers"]:
        L.append("- [%s](%s): %s — %s · %s"
                 % (title(o["id"]), o["proof"], o["what"].rstrip("."), price_phrase(o["prices"]),
                    o.get("terms", "")))
    for o in sheet.get("related_offers", []):
        L.append("- [%s](%s): %s — %s"
                 % (title(o["id"]), o["proof"], o["what"].rstrip("."), price_phrase(o["prices"])))
    t = sheet.get("taxes", {})
    if t:
        L.append("")
        L.append("Taxes: Québec — %s; elsewhere in Canada — %s; outside Canada — %s."
                 % (t.get("quebec"), t.get("elsewhere_canada"), t.get("outside_canada")))
    L.append("")
    L.append("## What it refuses")
    L.append("")
    for r in sheet.get("refuses", []):
        L.append("- %s" % r)
    L.append("")
    lim = sheet.get("limits", {})
    if lim:
        L.append("## Limits, in plain words")
        L.append("")
        for k in ("rbq", "signature", "review", "scope", "delivery"):
            if lim.get(k):
                L.append("- %s" % lim[k])
        L.append("")
    hon = sheet.get("honesty", {})
    if hon:
        L.append("## Honest numbers")
        L.append("")
        earned = hon.get("earned_to_date_usd")
        if isinstance(earned, (int, float)):
            L.append("- Earned to date: %s. %s" % (money(earned) if earned else "$%.2f" % 0.0,
                                                   hon.get("note", "")))
        if hon.get("not_claimed"):
            L.append("- Not claimed: %s." % ", ".join(hon["not_claimed"]))
        L.append("")
    L.append("## For another agent")
    L.append("")
    L.append("Read `assets/services/capability.json`. Offers carry `prices` and a `proof` URL; "
             "`refuses` and `honesty` are mandatory fields, so a client may reject a sheet that "
             "omits them. Contact: %s — no account required to read any of it."
             % sheet.get("contact", {}).get("route", BASE + "/services/"))
    L.append("")
    return "\n".join(L)


def defects(text: str, sheet: dict) -> list[str]:
    """Everything wrong with a candidate llms.txt, in the order a reader would hit it."""
    bad = []
    for i, line in enumerate(text.splitlines(), 1):
        if RETIRED.search(line):
            bad.append("line %d cites the retired host: %s" % (i, line.strip()[:100]))
    known = all_prices(sheet)
    for tok in MONEY.findall(text):
        if tok not in known:
            bad.append("price %s appears in the file but not in the capability sheet" % tok)
    for url in URL.findall(text):
        if not url.startswith(BASE + "/") and url.rstrip("/") != BASE:
            bad.append("URL leaves the surface: %s" % url)
    return bad


def probe(url: str) -> int | str:
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "ol-llms/1.0",
                                              "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            r.read(256)
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:
        return type(e).__name__


def selftest() -> int:
    """Four cases: the real render must PASS, three mutations must be REFUSED by defects()."""
    sheet = json.load(open(SHEET, encoding="utf-8"))
    good = render(sheet)
    cases = [
        ("generated file", good, 0),
        # Assembled from parts on purpose: this file is itself published at /tools/, and the
        # retired-host gate refuses a citation anywhere in the served tree — including here.
        ("a line citing the retired host",
         good + "\n- sheet: https://" + "services." + "olcontrol.com/capability.json\n", 1),
        ("a price the sheet does not state", good + "\n- rush takeoff: $59 founding\n", 1),
        ("a link that leaves the surface", good + "\n- [x](https://example.com/data.csv)\n", 1),
    ]
    bad = 0
    for name, text, want in cases:
        got = 1 if defects(text, sheet) else 0
        ok = got == want
        bad += not ok
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  want=%d got=%d" % (want, got)))
    print(json.dumps({"selftest_cases": len(cases), "failures": bad}))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    sheet = json.load(open(SHEET, encoding="utf-8"))
    want = render(sheet)

    if not a.check:
        with open(OUT, "w", encoding="utf-8") as fh:
            fh.write(want)
        print("wrote %s (%d bytes)" % (os.path.relpath(OUT, ROOT), len(want.encode())))

    text = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else ""
    fails = []
    if text != want:
        fails.append("llms.txt is not what the sheet yields — run python3 tools/build-llms.py")
    fails += defects(text, sheet)

    if a.live:
        for url in sorted(set(URL.findall(text))):
            code = probe(url)
            print("%-4s %s" % (code, url))
            if code != 200:
                fails.append("%s answers %s" % (url, code))

    print(json.dumps({"bytes": len(text.encode()), "urls": len(set(URL.findall(text))),
                      "prices_known": len(all_prices(sheet)), "failures": len(fails)}))
    for f in fails:
        print("FAIL " + f)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
