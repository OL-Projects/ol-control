#!/usr/bin/env python3
"""focus-obscured-gate.py — WCAG 2.4.11 Focus Not Obscured (Minimum), measured
on real Tab and Shift+Tab traversals of the division pages.

Why this tool exists (measured 2026-12-16, site-0527): tools/a11y-audit.py runs
axe-core 4.11.4 (which has no rule for 2.4.11 — it needs a screen, not a node
rule) plus a focus-indicator check (outline/box-shadow). Neither asks whether
the focused element is PAINTED where the user can see it. On the division pages
the sticky `.topbar` is 73 px tall (>620 px) / 63 px (<=620 px); the browser
scrolls a formerly-below-the-fold focus target so its top aligns to y=0 — under
the bar. Measured before any fix: 126 obscured landings over 14 shell routes x
2 viewports (390x844, 1440x900) x 2 themes (light, dark), all when Shift+Tabbing
back up the page, plus a few Tab-forward ones. The fix is `scroll-padding-top`
on <html> (assets/v2/styles.css), which the browser applies to its
scroll-into-view for the focused element.

Method
  * serve the repo on 127.0.0.1 (python -m http.server), one headless Chrome
    with its own --user-data-dir (never the live profile), CDP emulation for
    the viewport (Chrome on this Mac floors --window-size at 500 px).
  * per (route, viewport, theme): force the theme with the same data-theme
    attribute the site uses; press Tab from document.body to the end of the
    document (forward pass, judged too), then press Shift+Tab all the way back
    (backward pass, where the browser aligns a focus target to the top edge).
  * for every focused element, take its VISIBLE client rects — the line
    fragments of an inline link, not the union bounding box. The union centre
    of a wrapped inline <a> falls in the gap between its line boxes where
    elementsFromPoint() never returns it; measured 2026-12-16 as a false
    "occluded" on /services/ at 390. A stop is `occluded` only when EVERY
    visible fragment's centre is painted over by a foreign element.
  * `offscreen` (no visible fragment) is not obscured — recorded, not failed.

Usage
  tools/focus-obscured-gate.py                     # the 14 division routes
  tools/focus-obscured-gate.py --routes /services/ /en/services/
  tools/focus-obscured-gate.py --json-out out.json
  tools/focus-obscured-gate.py --selftest          # planted bad/good/multi

Exit 0 = no obscured landing. Exit 1 = at least one (listed). Exit 2 = harness.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

try:
    import websocket  # websocket-client, same dependency a11y-audit.py needs
except Exception as exc:  # pragma: no cover
    print(f"harness: websocket-client missing: {exc}", file=sys.stderr)
    sys.exit(2)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium", "/usr/bin/chromium-browser", "/snap/bin/chromium",
]

# The division pages: the shell routes the sticky topbar + scroll-padding rule
# is about. (Not the whole sitemap: sub-pages share the same shell and the same
# html rule, and a full-sitemap traversal is ~5x the stops for the same rule.)
DIVISION_ROUTES = [
    "/", "/en/",
    "/services/", "/en/services/",
    "/leads/", "/en/leads/",
    "/data/", "/en/data/",
    "/partners/", "/en/partners/",
    "/contact.html", "/en/contact.html",
    "/status.html", "/en/status.html",
]
VIEWPORTS = [(390, 844), (1440, 900)]
THEMES = ("light", "dark")
TAB_CAP = 400


def find_chrome() -> str:
    for p in CHROME_CANDIDATES:
        if os.path.isfile(p):
            return p
    raise SystemExit("harness: no Chrome binary found")


def free_port() -> int:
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
        self.events = []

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
            self.events.append(data)

    def drain(self, seconds=0.2):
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
        self.events.extend(got)
        return got

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


# One stop: visible client rects, then hit-test the centre of every fragment.
STEP_JS = r"""
(() => {
  const el = document.activeElement;
  if (!el || el === document.body || el === document.documentElement) return JSON.stringify({end:true});
  const vw = window.innerWidth, vh = window.innerHeight;
  let rects = Array.from(el.getClientRects()).filter(c => c.width >= 1 && c.height >= 1);
  if (!rects.length) rects = [el.getBoundingClientRect()];
  const name = (n) => n.tagName.toLowerCase() +
    (typeof n.className === 'string' && n.className ? '.' + n.className.split(/\s+/).slice(0,2).join('.') : '');
  const visible = [];
  for (const c of rects) {
    const l = Math.max(c.left, 0), r = Math.min(c.right, vw);
    const t = Math.max(c.top, 0), b = Math.min(c.bottom, vh);
    if (r - l >= 2 && b - t >= 2) visible.push({l, t, r, b, area: (r-l)*(b-t)});
  }
  const tb = document.querySelector('.topbar');
  const barBottom = tb ? Math.round(tb.getBoundingClientRect().bottom) : 0;
  const rec = {tag: el.tagName.toLowerCase(),
    text: (el.innerText || el.getAttribute('aria-label') || el.value || '').trim().replace(/\s+/g,' ').slice(0,44),
    top: Math.round(el.getBoundingClientRect().top),
    bottom: Math.round(el.getBoundingClientRect().bottom),
    barBottom, inTopbar: tb ? tb.contains(el) : false,
    scrollY: Math.round(scrollY), fragments: visible.length};
  if (!visible.length) return JSON.stringify(Object.assign(rec, {verdict: 'offscreen'}));
  visible.sort((a, b) => b.area - a.area);
  const coverOf = (v) => {
    const cx = (v.l + v.r) / 2, cy = (v.t + v.b) / 2;
    const stack = document.elementsFromPoint(cx, cy);
    const i = stack.indexOf(el);
    if (i < 0) return 'not-in-stack';
    for (let k = 0; k < i; k++) {
      const n = stack[k];
      if (n === el || el.contains(n)) continue;
      return name(n);
    }
    return null;
  };
  const covers = visible.map(coverOf);
  if (covers.every(c => c !== null)) {
    return JSON.stringify(Object.assign(rec, {verdict: 'occluded', occluder: covers[0]}));
  }
  return JSON.stringify(Object.assign(rec, {verdict: 'ok'}));
})()
"""


def press(cdp, sess, backward=False):
    mods = 8 if backward else 0
    for t in ("rawKeyDown", "keyUp"):
        cdp.send("Input.dispatchKeyEvent", {"type": t, "key": "Tab", "code": "Tab",
                                            "windowsVirtualKeyCode": 9, "nativeVirtualKeyCode": 9,
                                            "modifiers": mods}, session=sess)


def step(cdp, sess):
    v = cdp.send("Runtime.evaluate", {"expression": STEP_JS, "returnByValue": True},
                 session=sess)["result"]["value"]
    return json.loads(v)


def check_combo(cdp, base, route, w, h, theme):
    """One route x viewport x theme. Returns dict with stops and obscured landings."""
    target = cdp.send("Target.createTarget", {"url": "about:blank"})["targetId"]
    sess = cdp.send("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
    res = {"route": route, "viewport": f"{w}x{h}", "theme": theme,
           "stops": 0, "offscreen": 0, "occluded": []}
    try:
        cdp.send("Page.enable", {}, session=sess)
        cdp.send("Runtime.enable", {}, session=sess)
        cdp.send("Emulation.setDeviceMetricsOverride",
                 {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": w <= 500},
                 session=sess)
        cdp.send("Page.navigate", {"url": base + route}, session=sess)
        t0 = time.time()
        while time.time() - t0 < 45:
            if any(e.get("method") == "Page.loadEventFired" for e in cdp.drain(0.2)):
                break
        time.sleep(0.3)
        if theme in ("light", "dark"):
            cdp.send("Runtime.evaluate",
                     {"expression": f"document.documentElement.setAttribute('data-theme','{theme}');'ok'",
                      "returnByValue": True}, session=sess)
            time.sleep(0.1)

        # forward pass: judge each landing
        for _ in range(TAB_CAP):
            press(cdp, sess, backward=False)
            r = step(cdp, sess)
            if r.get("end"):
                break
            res["stops"] += 1
            if r["verdict"] == "occluded":
                r["dir"] = "fwd"; res["occluded"].append(r)
            elif r["verdict"] == "offscreen":
                res["offscreen"] += 1
        # backward pass: Shift+Tab from the end of the document
        for _ in range(TAB_CAP):
            press(cdp, sess, backward=True)
            r = step(cdp, sess)
            if r.get("end"):
                break
            res["stops"] += 1
            if r["verdict"] == "occluded":
                r["dir"] = "bwd"; res["occluded"].append(r)
            elif r["verdict"] == "offscreen":
                res["offscreen"] += 1
    finally:
        try:
            cdp.send("Target.closeTarget", {"targetId": target})
        except Exception:
            pass
    return res


def run(base, routes, viewports, themes):
    port = None
    srv = None
    if not base:
        port = free_port()
        srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                               cwd=REPO, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}"
    prof = tempfile.mkdtemp(prefix="fob-chrome-")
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
            for (w, h) in viewports:
                for route in routes:
                    rows.append(check_combo(cdp, base, route, w, h, theme))
        cdp.close()
    finally:
        chrome.terminate()
        if srv:
            srv.terminate()
        shutil.rmtree(prof, ignore_errors=True)
    return rows


def selftest() -> int:
    """Three fixtures: a covered focus target MUST fail; the same page with
    scroll-padding-top MUST clear; a wrapped inline link (whose union-box centre
    falls between its line fragments) MUST NOT be reported."""
    tmpd = tempfile.mkdtemp(prefix="fob-selftest-")
    bar = ("<style>body{margin:0;font:16px/1.4 sans-serif}"
           ".bar{position:sticky;top:0;height:64px;background:#111;color:#fff;z-index:50}"
           ".bar a{color:#fff;display:inline-block;padding:18px}"
           "main a{display:block;padding:14px;border-bottom:1px solid #ddd}")
    links = "".join(f'<a href="#{i}">link {i}</a>' for i in range(1, 61))
    with open(os.path.join(tmpd, "bad.html"), "w") as fh:
        fh.write("<!doctype html><html><head><meta name='viewport' content='width=device-width, initial-scale=1'>"
                 + bar + "</style></head><body><header class='bar'><a href='/'>brand</a></header>"
                 "<main>" + links + "<div style='height:200px'></div></main></body></html>")
    with open(os.path.join(tmpd, "good.html"), "w") as fh:
        fh.write("<!doctype html><html><head><meta name='viewport' content='width=device-width, initial-scale=1'>"
                 + bar + "html{scroll-padding-top:64px}</style></head>"
                 "<body><header class='bar'><a href='/'>brand</a></header>"
                 "<main>" + links + "<div style='height:200px'></div></main></body></html>")
    with open(os.path.join(tmpd, "multi.html"), "w") as fh:
        # a wrapped inline link in the middle of the page: union bbox centre is
        # in the gap between the two line boxes (the false positive fixed here)
        fh.write("<!doctype html><html><head><meta name='viewport' content='width=device-width, initial-scale=1'>"
                 "<style>body{margin:0;font:16px/1.4 sans-serif}main{padding:16px}"
                 ".narrow{width:130px}.narrow a{padding:0}</style></head><body><main>"
                 + "".join(f'<a href="#{i}" style="display:block;padding:12px">plain {i}</a>' for i in range(1, 40))
                 + '<div class="narrow"><a href="#m">payer 290 dollars en carte lien long qui se replie</a></div>'
                 + "".join(f'<a href="#{i}" style="display:block;padding:12px">after {i}</a>' for i in range(1, 40))
                 + "</main></body></html>")
    global REPO
    real_repo = REPO
    REPO = tmpd
    try:
        rows = run("", ["/bad.html", "/good.html", "/multi.html"], [(390, 844)], ("light",))
    finally:
        REPO = real_repo
    by = {r["route"]: r for r in rows}
    bad_hits = len(by["/bad.html"]["occluded"])
    good_hits = len(by["/good.html"]["occluded"])
    multi_hits = len(by["/multi.html"]["occluded"])
    ok = bad_hits > 0 and good_hits == 0 and multi_hits == 0
    print(f"selftest: bad.html occluded={bad_hits} (must be >0) "
          f"good.html occluded={good_hits} (must be 0) "
          f"multi.html occluded={multi_hits} (must be 0) -> {'PASS' if ok else 'FAIL'}")
    for r in by["/bad.html"]["occluded"][:3]:
        print("   bad:", r["dir"], r["tag"], repr(r["text"][:30]), "top", r["top"], "bar", r["barBottom"],
              "occ", r.get("occluder"))
    shutil.rmtree(tmpd, ignore_errors=True)
    return 0 if ok else 3


def main():
    global REPO
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=REPO, help="site root to serve (default: this repo)")
    ap.add_argument("--routes", nargs="*", default=None)
    ap.add_argument("--viewports", nargs="*", default=None, help="WxH list")
    ap.add_argument("--theme", nargs="*", default=list(THEMES), choices=["light", "dark"])
    ap.add_argument("--json-out", default="")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        sys.exit(selftest())

    REPO = os.path.abspath(args.repo)
    routes = args.routes if args.routes else DIVISION_ROUTES
    viewports = VIEWPORTS
    if args.viewports:
        viewports = [tuple(int(x) for x in v.lower().split("x")) for v in args.viewports]

    rows = run("", routes, viewports, args.theme)
    total_occ = sum(len(r["occluded"]) for r in rows)
    total_stops = sum(r["stops"] for r in rows)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=1)
    print(f"focus-obscured-gate: routes={len(routes)} viewports={len(viewports)} "
          f"themes={len(args.theme)} checks={len(rows)} stops={total_stops} obscured={total_occ}")
    for r in rows:
        if r["occluded"]:
            print(f"  FAIL {r['route']} [{r['theme']} {r['viewport']}] occluded={len(r['occluded'])}")
            for o in r["occluded"][:6]:
                print(f"      {o['dir']} {o['tag']} {o['text'][:34]!r} top={o['top']} bottom={o['bottom']} "
                      f"bar={o.get('barBottom')} inTopbar={o.get('inTopbar')} occluder={o.get('occluder')}")
    sys.exit(1 if total_occ else 0)


if __name__ == "__main__":
    main()
