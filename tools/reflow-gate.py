#!/usr/bin/env python3
"""reflow-gate.py — WCAG 1.4.10 Reflow at 320 CSS px, every sitemap URL.

Why this tool exists (measured 2026-12-15, site-0465): axe-core 4.11.4 (the
ruleset tools/a11y-audit.py runs) has **no rule at all** for 1.4.10 Reflow —
grep the vendored, pinned axe source for "reflow" or "wcag1410": zero hits.
WCAG explicitly classes it as something an automated scanner cannot judge
(it requires knowing the content is read at 320 CSS px with no two-dimension
scrolling), so every previous a11y pass ran 390/1440 and reported "clean"
while two live pages forced the whole document wider than a 320 px viewport:
`/services/pay.html` (scrollWidth 340) and `/services/a11y-screen.html`
(scrollWidth 388) — a bare <code> run (a Solana address, a cited source URL)
with no break opportunity. axe-core being silent on this is not evidence the
surface passes; it is evidence the rule was never run. This script is that
rule, independent of axe, walking the real DOM at the literal 320 px the
criterion names.

Method
  * Same serving + CDP harness as a11y-audit.py (own user-data-dir, no live
    profile).
  * Device-metrics override to EXACTLY 320x640 (not --window-size, which
    this Mac's Chrome floors at 500; CDP emulation has no such floor).
  * scrollWidth > clientWidth + 1 is the violation signal WCAG itself
    specifies for reflow; find the outermost offending elements (skip a
    child already covered by a reported ancestor) so the report names the
    cause, not every nested span.
  * Elements inside a horizontal-scroll container (the `.lg-scroll` /
    `.scroll` wrapper this repo already uses for data tables — the
    recognised "two-dimensional content" exemption in the criterion itself)
    are excluded from the offender list, matching the spec's own carve-out.

Usage
  tools/reflow-gate.py                      # every sitemap URL (+ /404.html), light+dark
  tools/reflow-gate.py --routes /a/ /b/      # a subset
  tools/reflow-gate.py --live                # https://olcontrol.com instead of local files
  tools/reflow-gate.py --selftest            # proves the runner can both catch and clear

Exit 0 = no route overflows at 320px. Exit 1 = at least one does (listed).
Exit 2 = harness error (no Chrome, no server, etc).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

try:
    import websocket  # websocket-client, same dependency a11y-audit.py already needs
except Exception as exc:  # pragma: no cover
    print(f"harness: websocket-client missing: {exc}", file=sys.stderr)
    sys.exit(2)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_BASE = "https://olcontrol.com"
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium", "/usr/bin/chromium-browser", "/snap/bin/chromium",
]
VIEWPORT_W = 320
VIEWPORT_H = 640


def find_chrome() -> str:
    for p in CHROME_CANDIDATES:
        if os.path.isfile(p):
            return p
    raise SystemExit("harness: no Chrome binary found")


def free_port() -> int:
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_http(url: str, timeout: float = 25.0, what: str = "server") -> bytes:
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                return r.read()
        except Exception as exc:
            last = exc
            time.sleep(0.15)
    raise SystemExit(f"harness: {what} never answered {url}: {last}")


class CDP:
    def __init__(self, ws_url: str, timeout: int = 45):
        self.ws = websocket.create_connection(ws_url, timeout=timeout,
                                              suppress_origin=True, max_size=64 * 1024 * 1024)
        self.next_id = 1

    def send(self, method, params=None, session=None):
        mid = self.next_id
        self.next_id += 1
        msg = {"id": mid, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self.ws.send(json.dumps(msg))
        while True:
            raw = self.ws.recv()
            if not raw:
                raise RuntimeError(f"CDP closed while waiting for {method}")
            data = json.loads(raw)
            if data.get("id") == mid:
                if "error" in data:
                    raise RuntimeError(f"CDP {method}: {data['error']}")
                return data.get("result", {})

    def drain(self, seconds=0.25):
        end = time.time() + seconds
        got = []
        self.ws.settimeout(0.15)
        try:
            while time.time() < end:
                try:
                    raw = self.ws.recv()
                except Exception:
                    continue
                if raw:
                    got.append(json.loads(raw))
        finally:
            self.ws.settimeout(45)
        return got

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


OVERFLOW_JS = r"""
(() => {
  const iw = document.documentElement.clientWidth;
  const sw = document.documentElement.scrollWidth;
  const out = [];
  if (sw > iw + 1) {
    const inScrollContainer = (el) => {
      let p = el.parentElement;
      while (p) {
        const cs = getComputedStyle(p);
        if (/(auto|scroll)/.test(cs.overflowX)) return true;
        p = p.parentElement;
      }
      return false;
    };
    const all = document.querySelectorAll('body *');
    for (const el of all) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) continue;
      const cs = getComputedStyle(el);
      if (cs.position === 'fixed') continue;  // off-canvas menus etc, not reflow
      if (r.right > iw + 1 || r.left < -1) {
        if (inScrollContainer(el)) continue;  // WCAG 1.4.10's own 2D-content exemption
        let p = el.parentElement, covered = false;
        while (p) {
          const pr = p.getBoundingClientRect();
          const pcs = getComputedStyle(p);
          if ((pr.right > iw + 1 || pr.left < -1) && pcs.position !== 'fixed'
              && !inScrollContainer(p)) { covered = true; break; }
          p = p.parentElement;
        }
        if (!covered) {
          out.push({tag: el.tagName.toLowerCase(),
                    cls: (el.className && el.className.toString() || '').slice(0, 80),
                    id: el.id || '', left: Math.round(r.left), right: Math.round(r.right),
                    w: Math.round(r.width), text: (el.innerText || '').trim().slice(0, 60)});
        }
      }
    }
    out.sort((a, b) => b.right - a.right);
  }
  return JSON.stringify({iw, sw, offenders: out.slice(0, 10), n: out.length});
})()
"""


def sitemap_routes(repo: str) -> list[str]:
    sm = os.path.join(repo, "sitemap.xml")
    txt = open(sm, encoding="utf-8").read()
    routes = re.findall(r"<loc>https://olcontrol\.com([^<]*)</loc>", txt)
    if not routes:
        raise SystemExit("--sitemap: sitemap.xml named no https://olcontrol.com URL")
    if os.path.isfile(os.path.join(repo, "404.html")) and "/404.html" not in routes:
        routes.append("/404.html")
    return routes


def check_route(cdp, sess, base, route, theme):
    cdp.send("Page.navigate", {"url": base + route}, session=sess)
    t0 = time.time()
    while time.time() - t0 < 30:
        if any(e.get("method") == "Page.loadEventFired" for e in cdp.drain(0.2)):
            break
    time.sleep(0.3)
    if theme in ("light", "dark"):
        cdp.send("Runtime.evaluate", {
            "expression": f"document.documentElement.setAttribute('data-theme','{theme}');'ok'",
            "returnByValue": True}, session=sess)
        time.sleep(0.1)
    raw = cdp.send("Runtime.evaluate", {"expression": OVERFLOW_JS, "returnByValue": True},
                   session=sess)["result"]["value"]
    return json.loads(raw)


def run(base, routes, themes):
    port = None
    srv = None
    if not base:
        port = free_port()
        srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                               cwd=REPO, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}"
    prof = tempfile.mkdtemp(prefix="reflow-chrome-")
    cdp_port = free_port()
    chrome = subprocess.Popen([
        find_chrome(), "--headless=new", f"--remote-debugging-port={cdp_port}",
        f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check",
        "--disable-gpu", "--disable-extensions", "--hide-scrollbars",
        "--window-size=1440,900", "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rows = []
    try:
        ver = json.loads(wait_http(f"http://127.0.0.1:{cdp_port}/json/version", what="chrome"))
        cdp = CDP(ver["webSocketDebuggerUrl"])
        for theme in themes:
            target = cdp.send("Target.createTarget", {"url": "about:blank"})["targetId"]
            sess = cdp.send("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
            cdp.send("Page.enable", {}, session=sess)
            cdp.send("Runtime.enable", {}, session=sess)
            cdp.send("Emulation.setDeviceMetricsOverride",
                     {"width": VIEWPORT_W, "height": VIEWPORT_H, "deviceScaleFactor": 1, "mobile": True},
                     session=sess)
            for route in routes:
                rep = check_route(cdp, sess, base, route, theme)
                rows.append({"route": route, "theme": theme, **rep})
            cdp.send("Target.closeTarget", {"targetId": target})
        cdp.close()
    finally:
        chrome.terminate()
        if srv:
            srv.terminate()
        import shutil
        shutil.rmtree(prof, ignore_errors=True)
    return rows


def selftest() -> int:
    """Prove the gate both catches a planted overflow AND clears a healthy page."""
    tmpd = tempfile.mkdtemp(prefix="reflow-selftest-")
    with open(os.path.join(tmpd, "sitemap.xml"), "w") as fh:
        fh.write('<?xml version="1.0"?><urlset>'
                 '<url><loc>https://olcontrol.com/bad.html</loc></url>'
                 '<url><loc>https://olcontrol.com/good.html</loc></url>'
                 '<url><loc>https://olcontrol.com/scroll-ok.html</loc></url>'
                 '</urlset>')
    with open(os.path.join(tmpd, "bad.html"), "w") as fh:
        # a bare long token with no break opportunity: must overflow at 320
        fh.write("<!doctype html><html><head><meta name='viewport' "
                 "content='width=device-width, initial-scale=1'></head><body><p>prefix "
                 "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
                 " suffix</p></body></html>")
    with open(os.path.join(tmpd, "good.html"), "w") as fh:
        fh.write("<!doctype html><html><head><meta name='viewport' "
                 "content='width=device-width, initial-scale=1'></head>"
                 "<body><p style='overflow-wrap:anywhere'>prefix "
                 "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
                 " suffix</p></body></html>")
    with open(os.path.join(tmpd, "scroll-ok.html"), "w") as fh:
        # same unbroken token, but inside a horizontal-scroll container -> exempt
        fh.write("<!doctype html><html><head><meta name='viewport' "
                 "content='width=device-width, initial-scale=1'></head>"
                 "<body><div class='scroll' style='overflow-x:auto;max-width:100%' "
                 "tabindex='0'><code>"
                 "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
                 "</code></div></body></html>")
    global REPO
    real_repo = REPO
    REPO = tmpd
    try:
        rows = run("", ["/bad.html", "/good.html", "/scroll-ok.html"], ["light"])
    finally:
        REPO = real_repo
    by_route = {r["route"]: r for r in rows}
    bad_overflows = by_route["/bad.html"]["sw"] > by_route["/bad.html"]["iw"] + 1
    good_clean = by_route["/good.html"]["sw"] <= by_route["/good.html"]["iw"] + 1
    scroll_clean = by_route["/scroll-ok.html"]["sw"] <= by_route["/scroll-ok.html"]["iw"] + 1
    ok = bad_overflows and good_clean and scroll_clean
    print(f"selftest: bad.html overflow={bad_overflows} (sw={by_route['/bad.html']['sw']}) "
          f"good.html clean={good_clean} (sw={by_route['/good.html']['sw']}) "
          f"scroll-ok.html clean={scroll_clean} (sw={by_route['/scroll-ok.html']['sw']}) "
          f"-> {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--routes", nargs="*", default=None)
    ap.add_argument("--live", action="store_true", help=f"probe {LIVE_BASE} instead of local files")
    ap.add_argument("--theme", nargs="*", default=["light", "dark"], choices=["light", "dark"])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json-out", default="")
    args = ap.parse_args()

    if args.selftest:
        sys.exit(selftest())

    base = LIVE_BASE if args.live else ""
    routes = args.routes if args.routes else sitemap_routes(REPO)

    rows = run(base, routes, args.theme)
    bad = [r for r in rows if r["sw"] > r["iw"] + 1]
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=1)
    print(f"reflow-gate: base={base or 'local'} routes={len(routes)} checks={len(rows)} "
          f"viewport={VIEWPORT_W}x{VIEWPORT_H} overflow={len(bad)}")
    for r in bad:
        print(f"  FAIL {r['route']} [{r['theme']}] scrollWidth={r['sw']} > {r['iw']}")
        for o in r["offenders"][:5]:
            print("        ", o)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
