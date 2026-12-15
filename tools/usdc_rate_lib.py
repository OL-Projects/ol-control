#!/usr/bin/env python3
"""usdc_rate_lib.py — single implementation of the USDC-table arithmetic + rate parsing used by
BOTH tools/usdc-rate-refresh.py (the repair) and tools/pay-page-truth.py (the offline gate) and
tools/usdc-rate-freshness-gate.py (the live-vs-published sensor).

Ratchet rule: never two implementations of the same arithmetic — they drift. Before this file
existed, pay-page-truth.py hardcoded the rate observed on 2026-12-05 (`Decimal("1.4229")`,
`re.search(r"1[,.]4229", html)`) as if it were a constant of nature. That is the exact root
cause of revenue-0439: a correct, dated measurement was baked into a "gate" as eternal truth,
so every honest future refresh of the rate would make the gate fail forever (or train whoever
hit the failure to re-hardcode yet another snapshot, repeating the defect). The fix is this
module: the CAD/tax math is fixed policy; the FX RATE is always read from whatever the page
currently prints, never assumed.
"""
from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP

TPS, TVQ = Decimal("0.05"), Decimal("0.09975")

# the three mandates the USDC table carries, in page order, with their tax-inclusive CAD price
MANDATES = [
    ("Micro-prise de quantités", "Micro takeoff", Decimal("25.00")),
    ("Prise de quantités complète (lancement)", "Full takeoff (founding price)", Decimal("74.99")),
    ("Audit technique", "Technical audit", Decimal("290.00")),
]


def tax_split(total: Decimal):
    sub = (total / (Decimal(1) + TPS + TVQ)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    tps = (sub * TPS).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    tvq = total - sub - tps                      # residual cent to TVQ, exactly as invoice-document.py
    return sub, tps, tvq


def usdc_for(total: Decimal, rate: Decimal) -> int:
    import math
    return math.ceil(total / rate)


def published_rate(html: str) -> tuple[Decimal | None, str | None]:
    """Read the rate + observation date printed in the page's own fine print.

    The page uses the literal HTML entity '&nbsp;' (not a real whitespace char) between the
    number and 'CAD' in the French copy, so the separator in both regexes is '(?:\\s|&nbsp;)+',
    never a bare \\s. Returns (None, None) when the sentence cannot be found at all -- callers
    must treat that as a hard failure, never as "assume the old rate".
    """
    sep = r"(?:\s|&nbsp;)+"
    m_fr = re.search(r"Conversion" + sep + r"[àa]" + sep + r"(\d[\d.,]+)" + sep +
                      r"CAD par USD.*?taux du" + sep + r"([\d-]+)", html, re.S)
    if m_fr:
        return Decimal(m_fr.group(1).replace(",", ".")), m_fr.group(2)
    m_en = re.search(r"Converted at" + sep + r"(\d[\d.,]+)" + sep +
                      r"CAD per USD.*?the live rate on" + sep + r"([\d-]+)", html, re.S)
    if m_en:
        return Decimal(m_en.group(1)), m_en.group(2)
    return None, None
