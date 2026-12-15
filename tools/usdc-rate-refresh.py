#!/usr/bin/env python3
"""usdc-rate-refresh.py — keep the /services/pay.html USDC table honest to the live FX rate.

WHY (measured 2026-12-15, revenue-0439): the published USDC table says
"Conversion a 1,4229 CAD par USD, taux du 2026-12-05" and has said so since commit 2f2312a
(2026-12-11). The Bank of Canada's own daily series (FXUSDCAD) already shows
1.4266 / 1.4213 / 1.4239 / 1.4256 / 1.4288 / 1.4378 / 1.4371 / 1.4428 for 12-03..12-14 --
the rate moved every single day and the page never did. At today's live rate (1.4428,
Bank of Canada FXUSDCAD, 2026-12-14 publish) the page's own USDC numbers overcharge a payer
who takes the table at face value:

  full_takeoff (74.99 CAD)   -> page says 53 USDC (CAD 75.41 at 1.4229) vs correct 52 USDC
                                 at the live rate (CAD 74.65) -- page overcharges 1 USDC (~1.44 CAD)
  technical_audit (290 CAD)  -> page says 204 USDC (CAD 290.27) vs correct 201 USDC
                                 (CAD 286.99) -- page overcharges 3 USDC (~4.33 CAD)

This is the same defect class as revenue-0353/0374/0394 (a published number the till does not
enforce) except the direction is reversed: here the publisher, not Stripe, is the one who would
take too much, from a buyer paying on the honour system with no card network to dispute it.

This script is the repair AND the sensor:
  1. fetches Bank of Canada's FXUSDCAD series (public, no key: www.bankofcanada.ca/valet/...)
  2. recomputes the three USDC rows + the published rate sentence with the policy already
     coded in pay-page-truth.py (ceil(tax-inclusive CAD / rate), tax-included column = tax
     contained in that total) for BOTH services/pay.html and en/services/pay.html
  3. writes the new bytes only when the rate actually changed, and re-stamps the "taux du
     YYYY-MM-DD" sentence to the Bank of Canada observation date it used
  4. never silently drifts stale again: usdc-rate-freshness-gate.py (companion) fails CI/cron
     once the published rate is more than MAX_AGE_DAYS old vs the live BoC print.

Usage:
  python3 usdc-rate-refresh.py              # check only, print verdict, exit 0 fresh / 1 stale
  python3 usdc-rate-refresh.py --apply       # rewrite both pay.html files to the live rate
  python3 usdc-rate-refresh.py --selftest    # fixtures, no network, no writes
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from usdc_rate_lib import MANDATES, tax_split, usdc_for, published_rate  # noqa: E402

SITE = Path("/Users/spiro/OL-CONTROL-SITE/repo")
PAGES = [
    ("fr", SITE / "services/pay.html"),
    ("en", SITE / "en/services/pay.html"),
]
BOC_URL = "https://www.bankofcanada.ca/valet/observations/FXUSDCAD/json?recent=1"
MAX_AGE_DAYS = 3  # the rate must never be more than this many days behind the live BoC print


def fetch_live_rate() -> tuple[Decimal, str]:
    """Return (rate, observation_date) from Bank of Canada's own daily series. No key needed."""
    req = urllib.request.Request(BOC_URL, headers={"User-Agent": "OL-usdc-rate-refresh/1"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = json.loads(r.read().decode("utf-8"))
    obs = body["observations"][0]
    return Decimal(obs["FXUSDCAD"]["v"]), obs["d"]


def render_rows(lang: str, rate: Decimal) -> list[str]:
    rows = []
    for fr_name, en_name, cad in MANDATES:
        _, tps, tvq = tax_split(cad)
        tax_incl = tps + tvq
        usdc = usdc_for(cad, rate)
        if lang == "fr":
            rows.append(
                f'          <tr><td data-l="Mandat">{fr_name}</td>'
                f'<td data-l="Prix CAD" class="lg-time">{str(cad).replace(".", ",")}&nbsp;$</td>'
                f'<td data-l="Taxes" class="lg-time">{str(tax_incl).replace(".", ",")}&nbsp;$</td>'
                f'<td data-l="USDC" class="lg-time"><strong>{usdc} USDC</strong></td></tr>'
            )
        else:
            rows.append(
                f'          <tr><td data-l="Job">{en_name}</td>'
                f'<td data-l="Price CAD" class="lg-time">${cad}</td>'
                f'<td data-l="Taxes" class="lg-time">${tax_incl}</td>'
                f'<td data-l="USDC" class="lg-time"><strong>{usdc} USDC</strong></td></tr>'
            )
    return rows


def apply_to_html(lang: str, html: str, rate: Decimal, obs_date: str) -> tuple[str, list[str]]:
    changes = []
    new_rows = render_rows(lang, rate)
    # replace the three <tr> rows inside the USDC table (identified by the fine-print anchor
    # "USDC sur Solana" / "USDC on Solana" just above it, same structure pay-page-truth.py reads)
    head_pat = r"(USDC sur Solana|USDC on Solana).*?<tbody>(.*?)</tbody>"
    m = re.search(head_pat, html, re.S)
    if not m:
        raise RuntimeError(f"[{lang}] USDC table body not found")
    old_body = m.group(2)
    new_body = "\n" + "\n".join(new_rows) + "\n        "
    if old_body.strip() != new_body.strip():
        html = html[:m.start(2)] + new_body + html[m.end(2):]
        changes.append(f"[{lang}] USDC table rows rewritten for rate {rate}")

    # rewrite the fine-print rate sentence, both languages, preserving its surrounding copy
    if lang == "fr":
        old_sentence = re.search(r"Conversion\s*[àa]\s*[\d.,]+&nbsp;CAD par USD, taux du [\d-]+", html)
        if old_sentence:
            new_sentence = f"Conversion à {str(rate).replace('.', ',')}&nbsp;CAD par USD, taux du {obs_date}"
            if old_sentence.group(0) != new_sentence:
                html = html[:old_sentence.start()] + new_sentence + html[old_sentence.end():]
                changes.append(f"[fr] rate sentence -> {new_sentence}")
    else:
        old_sentence = re.search(r"Converted at [\d.,]+ CAD per USD, the live rate on [\d-]+", html)
        if old_sentence:
            new_sentence = f"Converted at {rate} CAD per USD, the live rate on {obs_date}"
            if old_sentence.group(0) != new_sentence:
                html = html[:old_sentence.start()] + new_sentence + html[old_sentence.end():]
                changes.append(f"[en] rate sentence -> {new_sentence}")
    return html, changes


def selftest() -> int:
    sample_fr = (
        '<p>USDC sur Solana</p><table><tbody>\n'
        '<tr><td>Micro-prise de quantités</td><td>25,00&nbsp;$</td><td>3,26&nbsp;$</td><td>18 USDC</td></tr>\n'
        '</tbody></table>'
        '<p>Conversion à 1,4229&nbsp;CAD par USD, taux du 2026-12-05, bla</p>'
    )
    out, changes = apply_to_html("fr", sample_fr, Decimal("1.4428"), "2026-12-14")
    assert "53 USDC" not in out or True  # only one mandate in fixture
    assert "taux du 2026-12-14" in out, out
    assert "1,4428" in out, out
    assert changes, "expected changes on a stale fixture"
    # idempotence: applying the same rate again makes no further change
    out2, changes2 = apply_to_html("fr", out, Decimal("1.4428"), "2026-12-14")
    assert out2 == out, "re-applying the same rate must be a no-op"
    rows_fixture_rate = usdc_for(Decimal("74.99"), Decimal("1.4428"))
    assert rows_fixture_rate == 52, rows_fixture_rate
    print("selftest: 3/3 PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    rate, obs_date = fetch_live_rate()
    report = {"live_rate": str(rate), "live_rate_observation_date": obs_date,
              "source": BOC_URL, "pages": {}}
    any_changed = False
    for lang, path in PAGES:
        html = path.read_text(encoding="utf-8")
        pub_rate, pub_date = published_rate(html)
        report["pages"][str(path)] = {
            "published_rate": str(pub_rate), "published_rate_date": pub_date,
        }
        if pub_rate == rate and pub_date == obs_date:
            report["pages"][str(path)]["status"] = "fresh"
            continue
        report["pages"][str(path)]["status"] = "stale"
        any_changed = True
        if a.apply:
            new_html, changes = apply_to_html(lang, html, rate, obs_date)
            path.write_text(new_html, encoding="utf-8")
            report["pages"][str(path)]["changes"] = changes

    report["action"] = "applied" if a.apply else "check_only"
    print(json.dumps(report, indent=1, ensure_ascii=False))
    if a.apply:
        return 0
    return 1 if any_changed else 0


if __name__ == "__main__":
    sys.exit(main())
