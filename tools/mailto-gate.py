#!/usr/bin/env python3
"""Every address the site tells a visitor to write to must be able to receive it.

WHY this gate exists (measured 2026-12-12 22:1xZ on the live host):
  /contact.html and /en/contact.html lead with "Une adresse. Une entité qui
  répond." and publish support@olcontrol.com as the primary action -- as a
  `mailto:` link. Every gate on this repo passed, and none of them could see
  the address:
    * tools/local-browser-pass.py skips hrefs starting mailto: (by design,
      it only walks same-origin links through the local server);
    * tools/receipts.py --coverage checks HTTP hosts it finds in prose;
    * proof.py proves a file matches its own hash, which says nothing about
      whether the destination answers.
  So the single most important pointer in the business -- where the money
  writes to -- was outside every check. This is the same shape as the
  llms.txt 404 and the NXDOMAIN SEAO source: a pointer we publish is an
  acceptance criterion on its destination.

WHAT it measures, per distinct address, from DNS only (no sending):
  1. the domain has at least one MX record   -> the address can receive
  2. the domain publishes exactly one SPF    -> a second one voids both
  3. if DMARC enforces (p=quarantine|reject), a DKIM selector for the mail
     provider must resolve                 -> a reply from this address is
                                              authenticated, not quarantined

A refusal is not a pass: if DNS cannot answer after the retries, the gate
exits 1 and says `dns-unreachable`. Silence is never evidence.

  python3 tools/mailto-gate.py              # local served HTML
  python3 tools/mailto-gate.py --live       # the bytes a visitor receives
  python3 tools/mailto-gate.py --selftest   # 5 fixtures, no network

No third-party dependency: DNS over HTTPS through urllib, with two resolvers.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
LIVE_BASE = "https://olcontrol.com"
DOH = ("https://cloudflare-dns.com/dns-query", "https://dns.google/resolve")
UA = {"accept": "application/dns-json", "user-agent": "ol-mailto-gate/1"}

MAILTO = re.compile(r"mailto:([^\"'<>\s)]+)", re.I)
JSONLD_EMAIL = re.compile(r'"email"\s*:\s*"([^"@\s]+@[^"\s]+)"', re.I)
# selectors used by the mail providers this domain could plausibly sit on
DKIM_SELECTORS = ("selector1", "selector2", "google", "s1", "k1", "mail", "default")


def doh(name: str, rtype: str, attempts: int = 3) -> list[str]:
    """Answer records for name/type. Raises RuntimeError when no resolver answers."""
    last = ""
    for i in range(attempts):
        for base in DOH:
            url = base + "?" + urllib.parse.urlencode({"name": name, "type": rtype})
            try:
                req = urllib.request.Request(url, headers=UA)
                with urllib.request.urlopen(req, timeout=12) as r:
                    d = json.loads(r.read().decode())
                ans = d.get("Answer") or []
                return [a.get("data", "") for a in ans
                        if a.get("type") in (TYPE_NUM[rtype], 5)]
            except Exception as e:  # noqa: BLE001 - any failure means "no answer"
                last = f"{base.split('//')[1].split('/')[0]}: {type(e).__name__}"
        time.sleep(1 + i)
    raise RuntimeError(f"no resolver answered {name}/{rtype} ({last})")


TYPE_NUM = {"MX": 15, "TXT": 16, "CNAME": 5}


def addrs_in(text: str) -> set[str]:
    out = set()
    for m in MAILTO.finditer(text):
        a = urllib.parse.unquote(m.group(1)).split("?")[0].strip().strip(".,;")
        if "@" in a:
            out.add(a.lower())
    for m in JSONLD_EMAIL.finditer(text):
        out.add(m.group(1).lower())
    return out


def check_address(addr: str, resolve) -> tuple[bool, list[str]]:
    """DNS facts about one address. resolve(name, rt) -> list[str]."""
    notes: list[str] = []
    ok = True
    domain = addr.rsplit("@", 1)[1]
    try:
        mx = resolve(domain, "MX")
        if not mx:
            ok = False
            notes.append(f"no MX for {domain} — the address cannot receive mail")
        else:
            notes.append(f"MX {len(mx)} -> " + ", ".join(
                sorted(x.split()[-1].rstrip(".") for x in mx))[:120])

        txt = [t.replace('"', "") for t in resolve(domain, "TXT")]
        spf = [t for t in txt if t.lower().startswith("v=spf1")]
        if len(spf) == 0:
            ok = False
            notes.append(f"no SPF on {domain} — replies from this address fail SPF")
        elif len(spf) > 1:
            ok = False
            notes.append(f"{len(spf)} SPF records on {domain} — RFC 7208 voids all of them")
        else:
            notes.append(f"SPF 1 ({spf[0][:70]})")

        dmarc = [t.replace('"', "") for t in resolve(f"_dmarc.{domain}", "TXT")
                 if "V=DMARC1" in t.upper()]
        policy = ""
        if dmarc:
            m = re.search(r"\bp\s*=\s*(none|quarantine|reject)", dmarc[0], re.I)
            policy = (m.group(1).lower() if m else "")
        if policy in ("quarantine", "reject"):
            # one selector that does not exist is not an error; it is simply not this
            # provider's selector. A missing TXT for a selector must not abort the pass.
            found = []
            for s in DKIM_SELECTORS:
                try:
                    if resolve(f"{s}._domainkey.{domain}", "TXT"):
                        found.append(s)
                except RuntimeError:
                    continue
            if found:
                notes.append(f"DMARC p={policy} + DKIM {','.join(found)} — outbound authenticates")
                roots = {m.group(1) for m in re.finditer(r"([a-z0-9-]+)\.(?:com|net|org|ca)",
                                                         " ".join(spf), re.I)}
                mx_names = " ".join(mx).lower()
                if not any(r.lower() in mx_names for r in roots):
                    notes.append("WARN SPF names no root that appears in the MX — a mail sent "
                                 "by the receiving provider authenticates on DKIM alone")
            else:
                ok = False
                notes.append(f"DMARC p={policy} and no DKIM selector resolves on {domain} "
                             "— a reply from this address is quarantined at the recipient")
        else:
            notes.append(f"DMARC {policy or 'absent'} — not enforcing")
    except RuntimeError as e:
        ok = False
        notes.append(str(e))
    return ok, notes


def served_pages() -> list[Path]:
    return [p for p in sorted(SITE.rglob("*.html"))
            if ".git" not in p.parts and "node_modules" not in p.parts]


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="read the bytes a visitor gets")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--page", action="append", default=[])
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    resolve = doh
    pages = args.page
    texts: dict[str, str] = {}
    if args.live:
        for p in pages or ["/contact.html", "/en/contact.html", "/", "/en/", "/status.html"]:
            url = LIVE_BASE + p
            with urllib.request.urlopen(urllib.request.Request(url, headers={"user-agent": "ol-mailto-gate/1"}),
                                        timeout=25) as r:
                texts[url] = r.read().decode("utf-8", "replace")
    else:
        for p in served_pages():
            texts[str(p.relative_to(SITE))] = p.read_text(encoding="utf-8", errors="replace")

    where: dict[str, list[str]] = {}
    for name, text in texts.items():
        for a in addrs_in(text):
            where.setdefault(a, []).append(name)

    print(f"pages scanned: {len(texts)}  addresses: {len(where)}")
    failing = 0
    for addr in sorted(where):
        ok, notes = check_address(addr, resolve)
        print(f"{'PASS' if ok else 'FAIL'} {addr}  ({len(where[addr])} page(s): "
              f"{', '.join(sorted(where[addr])[:3])})")
        for n in notes:
            print(f"     - {n}")
        if not ok:
            failing += 1
    print(f"addresses={len(where)} failing={failing}")
    return 0 if failing == 0 else 1


def selftest() -> int:
    """Five fixtures, no network. The last two are the negative controls."""
    good = {
        ("olcontrol.com", "MX"): ["0 olcontrol-com.mail.protection.outlook.com"],
        ("olcontrol.com", "TXT"): ['"v=spf1 include:spf.protection.outlook.com -all"',
                                   '"NETORGFT1.onmicrosoft.com"'],
        ("_dmarc.olcontrol.com", "TXT"): ['"v=DMARC1; p=quarantine"'],
        ("selector1._domainkey.olcontrol.com", "TXT"): ['"v=DKIM1; k=rsa; p=AAA"'],
    }
    no_mx = dict(good)
    no_mx[("blackhole.invalid", "MX")] = []
    two_spf = dict(good)
    two_spf[("olcontrol.com", "TXT")] = ['"v=spf1 -all"', '"v=spf1 include:x -all"']
    enforcing_no_dkim = {k: v for k, v in good.items()
                         if k != ("selector1._domainkey.olcontrol.com", "TXT")}

    cases = [
        ("good address passes", "support@olcontrol.com", good, True),
        ("a domain with no MX cannot receive", "support@blackhole.invalid",
         {**good, **no_mx}, False),
        ("two SPF records void both", "support@olcontrol.com", two_spf, False),
        ("DMARC quarantine with no DKIM", "support@olcontrol.com", enforcing_no_dkim, False),
        ("a resolver that never answers is a refusal", "support@olcontrol.com", {}, False),
    ]
    bad = 0
    for name, addr, table, want in cases:
        def resolve(n, rt, _t=table):
            if (n, rt) not in _t:
                raise RuntimeError(f"no resolver answered {n}/{rt}")
            return _t[(n, rt)]
        got, notes = check_address(addr, resolve)
        verdict = "ok" if got == want else "WRONG"
        if got != want:
            bad += 1
        print(f"{verdict:5s} {name}: expected {'PASS' if want else 'FAIL'}, "
              f"got {'PASS' if got else 'FAIL'} — {notes[0][:90]}")
    print(f"selftest {len(cases) - bad}/{len(cases)}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
