#!/usr/bin/env python3
"""pay-page-truth.py — the payable page must agree with the money rail, to the cent.

Why this exists (measured 2026-12-11, task revenue-0189)
--------------------------------------------------------
The live checkout (buy.stripe.com/bJeeVf3QJ24Vdws4Q00Fi00) was measured this tick with a headless
Chromium that read Stripe's own session: prefilled_amount=7499 -> total_summary.total = 7499,
total_tax_exclusive = 0, total_tax_inclusive = 0. The buyer pays 74,99 $ CAD and no tax is added.
`scripts/invoice-document.py` emits 74,99 $ as the tax-INCLUSIVE total (65,22 + 3,26 + 6,51).
But the published page promised an invoice totalling 86,22 $ (74,99 + 3,75 + 7,48) and a USDC table
that added tax on top of the published price (25 $ -> 21 USDC = 29,88 $ CAD). Both were live.

This gate makes that class of contradiction impossible to reintroduce silently. It is arithmetic
against the published bytes; it does not trust a comment, and it needs no key.

Checks, per language page (services/pay.html, en/services/pay.html):
 1. the example-invoice table: the line item + TPS/GST + TVQ/QST rows sum EXACTLY to the printed total,
    and that total equals the price the card link charges for that job (74,99);
 2. the USDC table: USDC == ceil(CAD total / rate) and the "tax included / dont taxes" column equals
    the TPS+TVQ contained in that total (tax-inclusive decomposition), always;
 3. the legacy tax-ADDED numbers (3,75 / 7,48 / 86,22 and 3.75 / 7.48 / 86.22) are absent.

Usage
  python3 tools/pay-page-truth.py            # check the working tree (default: local)
  python3 tools/pay-page-truth.py --live     # fetch the deployed pages over HTTPS and check those too
Exit 0 = every check passed on every page checked; 1 = at least one defect (printed).
"""
import argparse
import math
import re
import sys
import urllib.request
from decimal import Decimal
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
PAGES = [("fr", SITE / "services/pay.html", "https://olcontrol.com/services/pay.html"),
         ("en", SITE / "en/services/pay.html", "https://olcontrol.com/en/services/pay.html")]
TPS, TVQ = Decimal("0.05"), Decimal("0.09975")


def tax_split(total: Decimal):
    sub = (total / (Decimal(1) + TPS + TVQ)).quantize(Decimal("0.01"), rounding="ROUND_HALF_UP")
    tps = (sub * TPS).quantize(Decimal("0.01"), rounding="ROUND_HALF_UP")
    tvq = (sub * TVQ).quantize(Decimal("0.01"), rounding="ROUND_HALF_UP")
    tvq = total - sub - tps                      # residual cent to TVQ, exactly as invoice-document.py
    return sub, tps, tvq


def money(tok: str, lang: str) -> Decimal:
    """'74,99 $' / '$74.99' / '1 450,00 $' -> Decimal('74.99')"""
    t = tok.replace("\u00a0", " ").replace("&nbsp;", " ")
    t = re.sub(r"[^\d,.\s]", "", t).strip()
    if lang == "fr":
        t = t.replace(" ", "").replace(",", ".")
    else:
        t = t.replace(",", "")
    return Decimal(t)


def rows_after(html: str, heading_pat: str):
    """The <tr> money rows of the first table after the given heading."""
    m = re.search(heading_pat, html, re.I)
    if not m:
        return None
    tail = html[m.end():]
    tbl = re.search(r"<tbody>(.*?)</tbody>", tail, re.S | re.I)
    if not tbl:
        return None
    rows = []
    for tr in re.findall(r"<tr>(.*?)</tr>", tbl.group(1), re.S | re.I):
        cells = [re.sub(r"<[^>]+>", "", c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        rows.append([c.strip() for c in cells])
    return rows


def check_page(lang: str, html: str, label: str, fails: list, oks: list):
    fr = lang == "fr"
    # ---- 1. example invoice -------------------------------------------------
    head = r"À quoi ressemble la facture|What the invoice looks like"
    rows = rows_after(html, head)
    if not rows or len(rows) < 4:
        fails.append(f"[{label}/{lang}] example-invoice table not found")
    else:
        vals = [money(r[-1], lang) for r in rows]
        line, tps, tvq, total = vals[0], vals[1], vals[2], vals[3]
        if line + tps + tvq != total:
            fails.append(f"[{label}/{lang}] invoice example does not add up: {line}+{tps}+{tvq}={line+tps+tvq} != {total}")
        else:
            oks.append(f"[{label}/{lang}] invoice example adds to {total}")
        if total != Decimal("74.99"):
            fails.append(f"[{label}/{lang}] invoice example total {total} != card-link amount 74.99")
        # the decomposition must be the tax-INCLUSIVE one the engine emits
        sub, etps, etvq = tax_split(total)
        if (line, tps, tvq) != (sub, etps, etvq):
            fails.append(f"[{label}/{lang}] invoice example uses a different basis than invoice-document.py: "
                         f"page {line}/{tps}/{tvq} vs engine {sub}/{etps}/{etvq}")

    # ---- 2. USDC table ------------------------------------------------------
    rate_m = re.search(r"1[,.]4229", html)
    if not rate_m:
        fails.append(f"[{label}/{lang}] conversion rate 1,4229 not found")
        return
    rate = Decimal("1.4229")
    urows = rows_after(html, r"USDC sur Solana|USDC on Solana")
    if not urows or len(urows) < 3:
        fails.append(f"[{label}/{lang}] USDC table not found")
        return
    for r in urows[:3]:
        try:
            price, tax_incl, usdc = money(r[1], lang), money(r[2], lang), money(r[3], lang)
        except Exception as e:
            fails.append(f"[{label}/{lang}] unparsable USDC row {r}: {e}")
            continue
        _, etps, etvq = tax_split(price)
        if tax_incl != etps + etvq:
            fails.append(f"[{label}/{lang}] USDC row {price}: tax column {tax_incl} != contained tax {etps+etvq}")
        want = Decimal(math.ceil(price / rate))
        if usdc != want:
            fails.append(f"[{label}/{lang}] USDC row {price}: asks {usdc} USDC, ceil(price/rate) = {want} "
                         f"(difference {usdc*rate-price:.2f} $ CAD)")
        else:
            oks.append(f"[{label}/{lang}] USDC row {price} -> {usdc} USDC ({(usdc*rate):.2f} $ CAD)")

    # ---- 3. legacy tax-ADDED numbers must be gone ---------------------------
    legacy = ["3,75", "7,48", "86,22"] if fr else ["3.75", "7.48", "86.22"]
    for tok in legacy:
        if re.search(r"(?<![\d,.])" + re.escape(tok) + r"(?![\d])", html):
            fails.append(f"[{label}/{lang}] legacy tax-added figure {tok} still published")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    a = ap.parse_args()
    fails, oks = [], []
    for lang, path, url in PAGES:
        if path.exists():
            check_page(lang, path.read_text(encoding="utf-8", errors="replace"), "local", fails, oks)
        else:
            fails.append(f"[local/{lang}] missing {path}")
        if a.live:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "OL-pay-page-truth/1"})
                check_page(lang, urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace"),
                           "live", fails, oks)
            except Exception as e:
                fails.append(f"[live/{lang}] fetch failed: {e}")
    for line in oks:
        print("ok   " + line)
    for line in fails:
        print("FAIL " + line)
    print(f"\n{len(oks)} passed, {len(fails)} failed")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
