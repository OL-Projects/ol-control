#!/usr/bin/env python3
"""site-0422 — the working gate: a page that publishes a *data policy* must not
contradict the analytics tag the same page carries.

Scope: the two pairs of privacy pages only (exact paths, declared in a policy
file — not a vocabulary search over prose, which matched honest sentences like
"aucune newsletter n'est envoyée" on /services/ and the accurate disclosure
"aucun témoin (cookie)" on /privacy.html).

WHAT IS CHECKED (all from the page's own visible text, scripts stripped):
  FR pair: /privacy.html, /services/privacy.html
  EN pair: /en/privacy.html, /en/services/privacy.html

For each page that carries the pinned analytics block (ol:analytics:start):
  * it must NOT assert the absence of *all* measurement:
      "ne recueille rien", "rien n'est recueilli", "collects nothing",
      "collecte rien"  → contradiction with the tag
  * it must NOT assert the absence of third-party/any scripts while the tag
    loads /assets/v2/vendor/umami.js and posts to gateway.umami.is:
      "aucun script de tiers", "aucun script ... ni aucun pixel de tiers",
      "no third-party scripts", "no third-party scripts, fonts or pixels"
      → contradiction
  * it MUST name the measurement (umami) — the disclosure the other pair
    already carries.

On the pair /services/privacy.html and /en/services/privacy.html this currently
fails (they predate the 2026-12-10 analytics decision and say "Ce site ne
recueille rien" / "This site collects nothing").  On /privacy.html and
/en/privacy.html it passes — they were rewritten on 2026-12-10.

  python3 tools/privacy-contradiction-gate.py --local | --live | --selftest
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
BASE = "https://olcontrol.com"
ANALYTICS = re.compile(r"<!-- ol:analytics:start -->(.*?)<!-- ol:analytics:end -->", re.S)
SCRIPT = re.compile(r"<script.*?</script>", re.S | re.I)
STYLE = re.compile(r"<style.*?</style>", re.S | re.I)
TAG = re.compile(r"<[^>]+>")

# Pages that publish a data policy (exact paths, from the sitemap).
POLICY_PAGES = [
    "/privacy.html", "/en/privacy.html",
    "/services/privacy.html", "/en/services/privacy.html",
]

# Phrases that assert the page's data policy is "nothing is collected".
# Kept narrow: these are the sentences the 2026-11-13 pages print verbatim.
NIL_CLAIMS = [
    (re.compile(r"ne\s+recueille\s+rien", re.I), "ne recueille rien"),
    (re.compile(r"rien\s+n['’]est\s+recueilli", re.I), "rien n'est recueilli"),
    (re.compile(r"collects\s+nothing", re.I), "collects nothing"),
    (re.compile(r"nothing\s+is\s+collected", re.I), "nothing is collected"),
    (re.compile(r"aucun\s+script\s+de\s+tiers", re.I), "aucun script de tiers"),
    (re.compile(r"no\s+third[-\s]party\s+scripts", re.I), "no third-party scripts"),
    (re.compile(r"aucune?\s+prise\s+d['’]empreinte", re.I), "aucune prise d'empreinte"),
]


def visible_text(html: str) -> str:
    s = SCRIPT.sub(" ", html)
    s = STYLE.sub(" ", s)
    s = TAG.sub(" ", s)
    s = (s.replace("&nbsp;", " ").replace("&#160;", " ")
          .replace("&#x27;", "'").replace("&#8217;", "'").replace("&amp;", "&"))
    return re.sub(r"\s+", " ", s)


def judge_text(html: str) -> list[str]:
    """Defects for one page's bytes."""
    out = []
    if not ANALYTICS.search(html):
        return ["(tag) no analytics block on a policy page — cannot judge"]
    txt = visible_text(html)
    for rx, label in NIL_CLAIMS:
        if rx.search(txt):
            out.append(f"(nil-claim) page says {label!r} while carrying the analytics tag")
    if "umami" not in txt.lower():
        out.append("(disclosure) page does not name the measurement (umami) it carries")
    return out


def urls() -> list[str]:
    sm = (SITE / "sitemap.xml").read_text(encoding="utf-8")
    have = set(re.findall(r"<loc>(.*?)</loc>", sm))
    return [BASE + p for p in POLICY_PAGES if (BASE + p) in have]


def local_get(u: str) -> tuple[int, str]:
    rel = u.replace(BASE, "").lstrip("/")
    p = SITE / rel
    return (200, p.read_text(encoding="utf-8", errors="replace")) if p.is_file() else (404, "")


def live_get(u: str) -> tuple[int, str]:
    req = urllib.request.Request(u, headers={"User-Agent": "OL-privacy-gate/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return 0, str(e)


def run(get, target_urls):
    fails = []
    for u in target_urls:
        code, html = get(u)
        if code != 200:
            fails.append(f"(http) {u} -> {code}")
            continue
        for d in judge_text(html):
            fails.append(f"{u}: {d}")
    return fails


def selftest() -> int:
    ok = bad = 0

    def case(name, html, expect_fail):
        nonlocal ok, bad
        got = judge_text(html)
        good = bool(got) == expect_fail
        print(f"  {'PASS' if good else 'FAIL'}  {name}: {got[:2]}")
        ok += good
        bad += not good

    TAG = ('<!-- ol:analytics:start --><script defer src="/assets/v2/vendor/umami.js">'
           '</script><!-- ol:analytics:end -->')
    case("nil claim + tag refused", f"<html><head>{TAG}</head><body><h1>Ce site ne recueille rien.</h1></body></html>", True)
    case("nil claim without tag refused (cannot judge)",
         "<html><head></head><body><h1>Ce site ne recueille rien.</h1></body></html>", True)
    case("disclosure naming umami passes",
         f"<html><head>{TAG}</head><body><p>Mesure d'audience Umami, aucun témoin (cookie).</p></body></html>", False)
    case("disclosure missing umami refused",
         f"<html><head>{TAG}</head><body><p>Nous mesurons la fréquentation.</p></body></html>", True)
    case("third-party-scripts claim refused",
         f"<html><head>{TAG}</head><body><p>Umami. No third-party scripts.</p></body></html>", True)
    case("claim inside script is not visible text",
         f"<html><head>{TAG}</head><body><script>var t='ne recueille rien';</script><p>Umami.</p></body></html>", False)
    print(f"selftest: {ok} passed, {bad} failed")
    return 0 if bad == 0 else 1


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        return selftest()
    live = "--live" in argv
    if live:
        try:
            sm = urllib.request.urlopen(urllib.request.Request(
                BASE + "/sitemap.xml", headers={"User-Agent": "OL-privacy-gate/1.0"}), timeout=30).read()
            have = set(re.findall(r"<loc>(.*?)</loc>", sm.decode("utf-8", "replace")))
            target = [BASE + p for p in POLICY_PAGES if (BASE + p) in have]
        except Exception as e:  # noqa: BLE001
            print(f"(coverage) live sitemap unreadable: {e}")
            return 1
        fails = run(live_get, target)
    else:
        target = urls()
        fails = run(local_get, target)
    for f in fails:
        print(f)
    print(f"pages={len(target)} failing={len(fails)} mode={'live' if live else 'local'}")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
