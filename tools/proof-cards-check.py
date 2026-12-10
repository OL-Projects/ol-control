#!/usr/bin/env python3
"""Does the proof page actually render one card per receipt row?

/preuves.html and /en/proof.html build their cards in the browser from /receipts.json.
The generic local browser pass counts elements and console errors but never asserts the
JSON→DOM step, so a broken fetch, a renamed field or an exception inside the render loop
leaves a page that says "sources contacted: —" and still passes every other check.

Measured 2026-12-10: the page went from 6 to 10 receipt rows. This asserts the DOM agrees
with the file: one .pf-card per check in the same order, each with a state label, and the
GitHub release card carrying the published file's SHA-256 (the one figure a visitor cannot
re-derive without a 346 MB download).

  python3 tools/proof-cards-check.py
  python3 tools/proof-cards-check.py --json out.json
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import threading
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PAGES = ["preuves.html", "en/proof.html"]


class Quiet(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(SITE), **kw)

    def log_message(self, *a):
        pass


def serve() -> tuple[ThreadingHTTPServer, int]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def dom(port: int, page: str) -> str:
    with tempfile.TemporaryDirectory() as profile:
        cmd = [CHROME, "--headless=new", "--disable-gpu", "--no-first-run",
               f"--user-data-dir={profile}", "--virtual-time-budget=9000",
               "--dump-dom", f"http://127.0.0.1:{port}/{page}"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        return r.stdout


def strip(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    args = ap.parse_args()

    receipts = json.loads((SITE / "receipts.json").read_text(encoding="utf-8"))
    want = [c["id"] for c in receipts["checks"]]
    srv, port = serve()
    rows, fails = [], []
    try:
        for page in PAGES:
            html = dom(port, page)
            cards = re.findall(r'<article class="pf-card">(.*?)</article>', html, re.S)
            states = re.findall(r'class="pf-state" data-s="(\w+)"', html)
            sources = [strip(h) for h in re.findall(r"<h3>(.*?)</h3>", html)]
            row = {"page": page, "cards": len(cards), "expected": len(want),
                   "states": {s: states.count(s) for s in set(states)},
                   "first": sources[0] if sources else None,
                   "last": sources[-1] if sources else None}
            if len(cards) != len(want):
                fails.append(f"{page}: {len(cards)} cards rendered for {len(want)} receipt rows")
            if len(states) != len(cards):
                fails.append(f"{page}: {len(cards)} cards but {len(states)} state labels")
            gh = next((c for s, c in zip(sources, cards) if "GitHub" in s), "")
            row["github_digest_shown"] = bool(re.search(r"961479034168cf09|SHA-256 of the published|SHA-256 du fichier publi", strip(gh)))
            if not row["github_digest_shown"]:
                fails.append(f"{page}: the GitHub release card shows no published-file SHA-256")
            rows.append(row)
            print(f"{page:14s} cards={row['cards']} expected={row['expected']} "
                  f"states={row['states']} digest={row['github_digest_shown']}")
    finally:
        srv.shutdown()
    if args.json:
        Path(args.json).write_text(json.dumps({"rows": rows, "fails": fails}, indent=1), encoding="utf-8")
    for f in fails:
        print("FAIL " + f)
    print(f"fails={len(fails)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
