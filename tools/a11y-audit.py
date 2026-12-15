#!/usr/bin/env python3
"""a11y-audit.py — run axe-core (an independent ruleset, not our own opinion)
against locally served pages, plus two measurements axe cannot make for us:
keyboard focus visibility (real Tab traversal) and a focus-order dump.

Method
  * serve the repo on 127.0.0.1 with python -m http.server
  * launch headless Chrome with ITS OWN --user-data-dir (never the live profile)
  * drive it over the DevTools Protocol (websocket-client)
  * inject axe-core from a pinned file and run
        runOnly tags = wcag2a wcag2aa wcag21a wcag21aa wcag22aa
  * press Tab from document.body and read computed style changes per stop
  * write one JSONL row per route + a summary JSON

Usage
  tools/a11y-audit.py --routes /services/ /en/services/ --out out.jsonl
  tools/a11y-audit.py --selftest        # proves the runner can fail a page on purpose

Exit 1 when any route has a violation of impact serious/critical, or
any focused element shows no focus indicator. Exit 2 on harness error.
"""
import argparse
import hashlib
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
    import websocket  # websocket-client
except Exception as exc:  # pragma: no cover
    print(f"harness: websocket-client missing: {exc}", file=sys.stderr)
    sys.exit(2)

AXE_SHA256 = "fb83a4378d978ecb7d2dae48a3a3778a84c971ac692f3afd45d714fba89c0f0d"
AXE_CANDIDATES = [
    os.environ.get("AXE_PATH") or "",
    # vendored into the repo so CI (no local Mac, no state/tools) can run this
    # gate; verified identical (same sha256) across cdnjs, unpkg and the local
    # copy on 2026-12-14, so vendoring introduces no new supply-chain trust.
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "tools", "vendor", "axe-4.11.4.min.js"),
    "/Users/spiro/OL-Virgin/state/tools/axe-4.11.4.min.js",
    "/Users/spiro/Documents/OL Website:/node_modules/axe-core/axe.min.js",
]
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    # the deploy runner is Linux; without these the gate can only ever run here
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/snap/bin/chromium",
]
WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
SERIOUS = {"serious", "critical"}


def find_axe():
    for p in AXE_CANDIDATES:
        if not p or not os.path.isfile(p):
            continue
        got = hashlib.sha256(open(p, "rb").read()).hexdigest()
        if got != AXE_SHA256:
            # refuse a mismatch rather than silently auditing with an
            # unverified ruleset -- the next candidate may be the pinned one.
            print(f"harness: {p} sha256={got} != pinned {AXE_SHA256}, skipping",
                  file=sys.stderr)
            continue
        return p
    raise SystemExit("harness: no axe-core file matched the pinned sha256 (set AXE_PATH)")


def find_chrome():
    for p in CHROME_CANDIDATES:
        if os.path.isfile(p):
            return p
    raise SystemExit("harness: no Chrome binary found")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_http(url, timeout=25.0, what="server"):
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
    """Minimal DevTools Protocol client (flattened sessions)."""

    def __init__(self, ws_url, timeout=45):
        self.ws = websocket.create_connection(ws_url, timeout=timeout,
                                              suppress_origin=True, max_size=64 * 1024 * 1024)
        self.next_id = 1
        self.events = []

    def send(self, method, params=None, session=None, _tries=0):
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
        self.events.extend(got)
        return got

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


AXE_RUN_JS = """
(async () => {
  const res = await axe.run(document, {
    runOnly: { type: 'tag', values: %s },
    resultTypes: ['violations'],
    elementRef: false
  });
  return JSON.stringify({
    url: location.href,
    title: document.title,
    lang: document.documentElement.lang || '',
    violations: res.violations.map(v => ({
      id: v.id,
      impact: v.impact,
      help: v.help,
      tags: v.tags,
      nodes: v.nodes.map(n => ({
        target: n.target,
        html: (n.html || '').slice(0, 260),
        failure: (n.failureSummary || '').split('\\n').slice(0, 3).join(' | ')
      }))
    }))
  });
})()
""" % json.dumps(WCAG_TAGS)

# Keyboard focus visibility: real Tab presses, computed-style diff per stop.
# Baselines are captured for every focusable element BEFORE any Tab, because a
# baseline read at focus time is no baseline at all (measured 2026-12-11: an
# earlier version read el.__a11yBase which was never set, so changed_props was
# always empty and only the outline was ever judged).
FOCUS_PROBE_JS = r"""
(() => {
  const props = ['outlineStyle','outlineWidth','outlineColor','boxShadow',
                 'borderTopColor','borderTopWidth','backgroundColor','color',
                 'textDecorationLine','textUnderlineOffset'];
  const sels = ['a[href]','button','input','select','textarea','summary',
                '[tabindex]:not([tabindex="-1"])','[contenteditable="true"]'];
  const sig = el => { const cs = getComputedStyle(el); const o = {};
    for (const p of props) o[p] = cs[p]; return o; };
  const map = new Map();
  for (const el of document.querySelectorAll(sels.join(','))) { try { map.set(el, sig(el)); } catch(e){} }
  window.__a11yFocus = { map, props, stops: [] };
  return JSON.stringify({baselines: map.size});
})()
"""

FOCUS_STEP_JS = r"""
(() => {
  const el = document.activeElement;
  const F = window.__a11yFocus;
  if (!el || el === document.body || el === document.documentElement) {
    return JSON.stringify({end: true, stops: F.stops.length});
  }
  const cs = getComputedStyle(el);
  const base = F.map.get(el) || null;
  const after = {}; for (const p of F.props) after[p] = cs[p];
  const changed = base ? F.props.filter(p => base[p] !== after[p]) : ['(unknown)'];
  const hasOutline = cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0;
  const shadow = cs.boxShadow && cs.boxShadow !== 'none';
  const borderDelta = base ? (parseFloat(after.borderTopWidth) - parseFloat(base.borderTopWidth)) : 0;
  // WCAG 2.4.11: the indicator's area must be at least a 2px thick perimeter.
  // A 1px border tint alone does not meet that area, so it is classified weak.
  let verdict = 'none';
  if (hasOutline || shadow || borderDelta >= 2) verdict = 'strong';
  else if (changed.length) verdict = 'weak';
  const rec = {
    tag: el.tagName.toLowerCase(), id: el.id || '',
    text: (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().slice(0, 60),
    changed: changed, outline: hasOutline ? cs.outlineWidth + ' ' + cs.outlineColor : '',
    shadow: shadow ? cs.boxShadow.slice(0, 60) : '', verdict: verdict
  };
  F.stops.push(rec);
  return JSON.stringify({end: false, rec: rec, i: F.stops.length});
})()
"""


def audit_route(cdp, base, route, axe_src, tab_limit=90, theme="light",
                viewport=(1440, 900)):
    target = cdp.send("Target.createTarget", {"url": "about:blank"})["targetId"]
    sess = cdp.send("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
    try:
        cdp.send("Page.enable", {}, session=sess)
        cdp.send("Runtime.enable", {}, session=sess)
        # CDP emulation sets the real CSS viewport (a --window-size flag cannot go
        # below 500 px on this Mac); mobile=True applies the media queries a
        # 390 px device would get, which is what WCAG 2.2 target-size is judged at.
        w, h = viewport
        cdp.send("Emulation.setDeviceMetricsOverride",
                 {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": w <= 500},
                 session=sess)
        cdp.send("Page.navigate", {"url": base + route}, session=sess)
        # wait for load
        t0 = time.time()
        while time.time() - t0 < 30:
            evs = cdp.drain(0.2)
            if any(e.get("method") == "Page.loadEventFired" for e in evs):
                break
        time.sleep(0.35)

        status = cdp.send("Runtime.evaluate", {
            "expression": "JSON.stringify({code:0,url:location.href,title:document.title,"
                          "ready:document.readyState,body:(document.body?document.body.innerText.length:0)})",
            "returnByValue": True}, session=sess)["result"]["value"]
        page_info = json.loads(status)

        # axe (theme forced before running: light and dark are both first-class)
        if theme in ("light", "dark"):
            cdp.send("Runtime.evaluate", {
                "expression": f"document.documentElement.setAttribute('data-theme','{theme}');'ok'",
                "returnByValue": True}, session=sess)
            time.sleep(0.15)
        cdp.send("Runtime.evaluate", {"expression": axe_src, "returnByValue": True}, session=sess)
        axe_raw = cdp.send("Runtime.evaluate", {
            "expression": AXE_RUN_JS, "awaitPromise": True, "returnByValue": True},
            session=sess)["result"]["value"]
        axe_res = json.loads(axe_raw)
        theme_measured = cdp.send("Runtime.evaluate", {
            "expression": "JSON.stringify({attr:document.documentElement.getAttribute('data-theme')||'',"
                          "bg:getComputedStyle(document.body).backgroundColor,"
                          "ink:getComputedStyle(document.body).color})",
            "returnByValue": True}, session=sess)["result"]["value"]

        # focus probe: real Tab traversal against pre-captured baselines
        base_info = cdp.send("Runtime.evaluate", {
            "expression": "document.body.focus();"
                          "if(document.activeElement&&document.activeElement.blur)"
                          "document.activeElement.blur();"
                          + FOCUS_PROBE_JS, "returnByValue": True}, session=sess)["result"]["value"]
        focus_bad, focus_weak = [], []
        visited = 0
        # An incomplete traversal is not a clean one: if the cap is hit the route
        # was only partly measured (measured 2026-12-14: /services/ needs 71 Tab
        # stops and /en/services/ 73, so a 70-stop run printed 0 failures on the
        # two pages that hold the only form fields — the focus check never
        # reached them).
        truncated = True
        for i in range(tab_limit):
            cdp.send("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "Tab", "code": "Tab",
                                                "windowsVirtualKeyCode": 9, "nativeVirtualKeyCode": 9,
                                                "modifiers": 0}, session=sess)
            cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Tab", "code": "Tab",
                                                "windowsVirtualKeyCode": 9, "nativeVirtualKeyCode": 9,
                                                "modifiers": 0}, session=sess)
            time.sleep(0.18)  # let CSS transitions finish before reading computed style
            res = cdp.send("Runtime.evaluate", {"expression": FOCUS_STEP_JS,
                                                "returnByValue": True}, session=sess)["result"]["value"]
            row = json.loads(res)
            if row.get("end"):
                truncated = False
                break
            visited += 1
            rec = row["rec"]
            if rec["verdict"] == "none":
                focus_bad.append(rec)
            elif rec["verdict"] == "weak":
                focus_weak.append(rec)
        return {
            "route": route,
            "theme": theme,
            "viewport": "%dx%d" % (w, h),
            "theme_measured": json.loads(theme_measured),
            "http_note": "served from local http.server",
            "title": axe_res.get("title", ""),
            "lang": axe_res.get("lang", ""),
            "body_text_chars": page_info.get("body", 0),
            "violations": axe_res.get("violations", []),
            "violation_count": len(axe_res.get("violations", [])),
            "node_count": sum(len(v["nodes"]) for v in axe_res.get("violations", [])),
            "serious": [v["id"] for v in axe_res.get("violations", []) if v.get("impact") in SERIOUS],
            "tab_stops": visited,
            "baselines": base_info,
            "truncated": truncated,
            "no_focus_indicator": focus_bad,
            "weak_focus_indicator": focus_weak,
        }
    finally:
        try:
            cdp.send("Target.closeTarget", {"targetId": target})
        except Exception:
            pass


def sitemap_routes(repo: str) -> list[str]:
    """Every URL the sitemap asks a crawler to index, plus /404.html.

    Measured 2026-12-15 (site-0432): the deploy gate named 10 routes by hand
    while the sitemap carried 72 -- the other 62 were never audited, and 28 of
    them failed WCAG 2.1.1 at 390 px (scrollable-region-focusable). A route
    list typed into the workflow is a second inventory of the surface that
    nobody updates; the sitemap is the published one.
    """
    import re
    sm = os.path.join(repo, "sitemap.xml")
    txt = open(sm, encoding="utf-8").read()
    routes = re.findall(r"<loc>https://olcontrol\.com([^<]*)</loc>", txt)
    if not routes:
        raise SystemExit("--sitemap: sitemap.xml named no https://olcontrol.com URL")
    if os.path.isfile(os.path.join(repo, "404.html")) and "/404.html" not in routes:
        routes.append("/404.html")
    return routes


def run_audit(repo, routes, themes, viewports, tab_limit, axe_path):
    """Start one http.server + one headless Chrome and audit every route."""
    port = free_port()
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                           cwd=repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           env={**os.environ, "PYTHONUNBUFFERED": "1"})
    prof = tempfile.mkdtemp(prefix="a11y-chrome-")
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
        axe_src = open(axe_path, "r", encoding="utf-8").read()
        base = f"http://127.0.0.1:{port}"
        for theme in themes:
            for vp in viewports:
                for route in routes:
                    rows.append(audit_route(cdp, base, route, axe_src, tab_limit,
                                            theme, vp))
        cdp.close()
    finally:
        chrome.terminate()
        srv.terminate()
        shutil.rmtree(prof, ignore_errors=True)
    return rows


def summarize(rows, axe_path, axe_sha, themes, viewports, tab_limit):
    serious_total = sum(1 for r in rows if r["serious"])
    nodes_total = sum(r["node_count"] for r in rows)
    focus_bad = sum(len(r["no_focus_indicator"]) for r in rows)
    focus_weak = sum(len(r["weak_focus_indicator"]) for r in rows)
    truncated_total = sum(1 for r in rows if r.get("truncated"))
    return {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "axe": axe_path,
        "axe_sha256": axe_sha,
        "wcag_tags": WCAG_TAGS,
        "viewports": ["%dx%d" % v for v in viewports],
        "tab_limit": tab_limit,
        "themes": themes,
        "routes": len(rows),
        "violation_types_total": sum(r["violation_count"] for r in rows),
        "violation_nodes_total": nodes_total,
        "routes_with_serious_or_critical": serious_total,
        "elements_without_focus_indicator": focus_bad,
        "elements_with_weak_focus_indicator": focus_weak,
        "routes_truncated": truncated_total,
        "per_route": [{"route": r["route"], "theme": r["theme"], "viewport": r["viewport"],
                       "violations": r["violation_count"],
                       "nodes": r["node_count"], "serious": r["serious"],
                       "tab_stops": r["tab_stops"],
                       "truncated": r.get("truncated", False),
                       "no_focus_indicator": len(r["no_focus_indicator"]),
                       "weak_focus_indicator": len(r["weak_focus_indicator"])} for r in rows],
        "ids": sorted({v["id"] for r in rows for v in r["violations"]}),
    }


def run_parallel(repo, routes, themes, viewports, tab_limit, jobs, tmpdir):
    """Split routes over N worker processes, each owning its own Chrome.

    One route at 1440 x 2 themes takes ~9 s in CI; 73 routes x 2 themes x 2
    viewports sequentially is ~45 minutes. The workers only sleep between key
    presses, so N processes cost far less than N times one.
    """
    chunks = [routes[i::jobs] for i in range(jobs)]
    procs = []
    for i, chunk in enumerate(chunks):
        if not chunk:
            continue
        out = os.path.join(tmpdir, f"rows-{i}.jsonl")
        cmd = [sys.executable, os.path.abspath(__file__), "--repo", repo,
               "--routes", *chunk, "--theme", *themes,
               "--viewports", *["%dx%d" % v for v in viewports],
               "--tab-limit", str(tab_limit), "--out", out,
               "--summary", os.path.join(tmpdir, f"sum-{i}.json"), "--jobs", "1"]
        procs.append((subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.PIPE), out))
    rows = []
    for p, out in procs:
        err = p.communicate()[1]
        if p.returncode not in (0, 1):
            print(err.decode("utf-8", "replace")[-2000:], file=sys.stderr)
            raise SystemExit(f"harness: worker exited {p.returncode}")
        if os.path.exists(out):
            with open(out, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        rows.append(json.loads(line))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--routes", nargs="*", default=["/"])
    ap.add_argument("--sitemap", action="store_true",
                    help="audit every URL in sitemap.xml (and /404.html if present) instead of --routes")
    ap.add_argument("--jobs", type=int, default=1,
                    help="parallel worker processes (each its own http.server + Chrome)")
    ap.add_argument("--out", default="")
    ap.add_argument("--summary", default="")
    ap.add_argument("--tab-limit", type=int, default=200)
    ap.add_argument("--viewports", nargs="*", default=["1440x900"],
                    help="CSS viewports to emulate via CDP, WxH (390x844 and 1440x900)")
    ap.add_argument("--theme", nargs="*", default=["light", "dark"],
                    choices=["light", "dark"],
                    help="themes to force via data-theme before each run")
    ap.add_argument("--selftest", action="store_true",
                    help="audit a page broken on purpose; the runner must report it")
    args = ap.parse_args()

    if args.selftest:
        tmpd = tempfile.mkdtemp(prefix="a11y-selftest-")
        with open(os.path.join(tmpd, "broken.html"), "w") as fh:
            fh.write("""<!doctype html><html><head><title>broken</title></head><body>
<h3>skipped heading</h3>
<img src="x.png">
<a href="/x" style="color:#b9b3a6;background:#f0ece2">low contrast link</a>
<form><input type="text" placeholder="name"><button style="outline:none">go</button></form>
<div role="button">not a real button</div>
</body></html>""")
        args.repo = tmpd
        args.routes = ["/broken.html"]
        # 3 focusable elements on that page (link, input, outline:none button):
        # a cap of 3 stops one short of the end, which is exactly the condition
        # that must be reported as truncated instead of read as a clean pass.
        args.tab_limit = 3

    repo = os.path.abspath(args.repo)
    viewports = []
    for v in args.viewports:
        try:
            w, h = v.lower().split("x")
            viewports.append((int(w), int(h)))
        except Exception:
            ap.error(f"--viewports entry not WxH: {v!r}")
    routes = sitemap_routes(repo) if args.sitemap else list(args.routes)
    axe_path = find_axe()
    axe_sha = hashlib.sha256(open(axe_path, "rb").read()).hexdigest()
    if args.jobs > 1 and len(routes) > 1 and not args.selftest:
        tmpdir = tempfile.mkdtemp(prefix="a11y-jobs-")
        try:
            rows = run_parallel(repo, routes, args.theme, viewports,
                                args.tab_limit, args.jobs, tmpdir)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    else:
        rows = run_audit(repo, routes, args.theme, viewports, args.tab_limit, axe_path)

    summary = summarize(rows, axe_path, axe_sha, args.theme, viewports, args.tab_limit)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    if args.summary:
        with open(args.summary, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2)
    print(json.dumps(summary, indent=2))
    serious_total = summary["routes_with_serious_or_critical"]
    focus_bad = summary["elements_without_focus_indicator"]
    focus_weak = summary["elements_with_weak_focus_indicator"]
    truncated_total = summary["routes_truncated"]
    if args.selftest:
        # the runner must NAME the defects; passing silently is the failure
        got = set(summary["ids"])
        want = {"color-contrast", "html-has-lang", "image-alt"}
        missing = want - got
        # A cap that stops the traversal must be reported, not read as clean:
        # the selftest cap is 3 stops, so the traversal ends at the cap.
        trunc_seen = truncated_total > 0
        ok = not missing and focus_bad > 0 and trunc_seen
        print(f"selftest: detected={sorted(got)} missing={sorted(missing)} "
              f"focus_failures={focus_bad} truncated_flagged={trunc_seen} "
              f"-> {'PASS' if ok else 'FAIL'}")
        sys.exit(0 if ok else 3)
    bad = (serious_total > 0 or focus_bad > 0 or focus_weak > 0
           or truncated_total > 0)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
