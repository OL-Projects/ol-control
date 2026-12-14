#!/usr/bin/env python3
"""Local browser pass for the pages this lane edits.

Serves the repo through a small in-process server that injects one probe script
into each HTML response (same origin, so the report can be read back), then runs
Chrome headless -- with its own --user-data-dir -- at 1440 and 390 in both light
and dark. For every combination it asserts:

  fonts      Instrument Sans + Plex Mono actually loaded (document.fonts.check)
  layout     no horizontal overflow (scrollWidth <= innerWidth + 1)
  theme      the body background is the light or the dark token, as asked
  og         og:image / width / height / alt / locale present and on the card file
  links      every same-origin href/src resolves 200 through the server
  console    zero window.onerror / unhandledrejection

  python3 tools/local-browser-pass.py                 # the eight division pages
  python3 tools/local-browser-pass.py --page leads/index.html
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

PAGES = ["services/index.html", "en/services/index.html",
         "leads/index.html", "en/leads/index.html",
         "data/index.html", "en/data/index.html",
         "partners/index.html", "en/partners/index.html"]

VIEWPORTS = [(1440, 900), (390, 844)]
THEMES = [("light", (244, 241, 233)), ("dark", (12, 17, 21))]

# Chrome refuses to make a headless window narrower than 500 CSS px (measured:
# --window-size=390,844 gives window.innerWidth 500), so a "390" run against the
# window is really a 500 run and would let every mobile defect through. Under
# 500 the page is loaded in a same-origin iframe of exactly that width instead.
MIN_WINDOW_WIDTH = 500

WRAPPER = """<!doctype html><html><head><meta charset="utf-8"><title>pass</title></head>
<body style="margin:0;background:#ffffff">
<iframe id="f" src="%(target)s" width="%(w)d" height="%(h)d"
        style="width:%(w)dpx;height:%(h)dpx;border:0"></iframe>
<script>
(function () {
  function emit(rep) {
    var old = document.getElementById('probe');
    if (old) { old.remove(); }
    var p = document.createElement('pre');
    p.id = 'probe';
    p.textContent = 'PROBE-REPORT ' + JSON.stringify(rep) + ' END-PROBE';
    document.body.appendChild(p);
  }
  window.addEventListener('message', function (e) {
    if (e.data && e.data.probe) { emit(e.data.probe); }
  });
  setTimeout(function () {
    if (!document.getElementById('probe')) { emit({error: 'no probe message from the frame'}); }
  }, 4500);
})();
</script></body></html>"""

# Measured 2026-12-14 (site-0357): the probe below is appended at the end of <body>,
# so its listeners attach AFTER the page's own scripts have already run -- an
# exception thrown during parse (preuves.html: "Uncaught TypeError: Cannot read
# properties of null (reading 'addEventListener')", line 365) was never pushed into
# rep.errors and this pass reported `runs=4 fails=0` on a page that throws on load.
# The collector is therefore injected at the top of <head>, before any page script
# can run, and the probe reads what it already holds.
EARLY = r"""
<script>
window.__olEarlyErrors = [];
window.addEventListener('error', function (e) { window.__olEarlyErrors.push(String(e.message)); });
window.addEventListener('unhandledrejection', function (e) { window.__olEarlyErrors.push('rejection:' + String(e.reason)); });
</script>"""

PROBE = r"""
<script>
(function () {
  var errs = (window.__olEarlyErrors || []).slice();
  window.addEventListener('error', function (e) { errs.push(String(e.message)); });
  window.addEventListener('unhandledrejection', function (e) { errs.push('rejection:' + String(e.reason)); });
  function meta(sel) { var m = document.querySelector(sel); return m ? m.getAttribute('content') : null; }
  function run() {
    var h1 = document.querySelector('h1');
    var body = getComputedStyle(document.body);
    var links = [].slice.call(document.querySelectorAll('a[href], img[src], link[href], script[src]'))
      .map(function (el) { return el.getAttribute('href') || el.getAttribute('src'); });
    var rep = {
      fontsReady: document.fonts.status,
      sans: document.fonts.check('600 16px "Instrument Sans"'),
      mono: document.fonts.check('400 12px "Plex Mono"'),
      innerWidth: window.innerWidth,
      scrollWidth: document.documentElement.scrollWidth,
      scrollHeight: document.documentElement.scrollHeight,
      bodyBg: body.backgroundColor,
      h1Font: h1 ? getComputedStyle(h1).fontFamily : null,
      h1Text: h1 ? h1.textContent.trim().slice(0, 80) : null,
      theme: document.documentElement.dataset.theme,
      og: {
        image: meta('meta[property="og:image"]'),
        width: meta('meta[property="og:image:width"]'),
        height: meta('meta[property="og:image:height"]'),
        alt: meta('meta[property="og:image:alt"]'),
        locale: meta('meta[property="og:locale"]'),
        site: meta('meta[property="og:site_name"]'),
        title: meta('meta[property="og:title"]'),
        url: meta('meta[property="og:url"]')
      },
      canonical: (document.querySelector('link[rel=canonical]') || {}).href || null,
      links: links.filter(Boolean),
      errors: errs,
      elements: document.getElementsByTagName('*').length
    };
    if (rep.scrollWidth > rep.innerWidth + 1) {
      rep.offenders = [].slice.call(document.querySelectorAll('body *')).map(function (el) {
        return { el: el, r: el.getBoundingClientRect() };
      }).filter(function (o) { return o.r.width > 0 && o.r.right > rep.innerWidth + 1; })
        .slice(0, 10).map(function (o) {
          var el = o.el, cls = el.className ? '.' + String(el.className).trim().split(/\s+/).join('.') : '';
          return el.tagName.toLowerCase() + cls + (el.id ? '#' + el.id : '') +
            ' w=' + Math.round(o.r.width) + ' right=' + Math.round(o.r.right) +
            ' "' + (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40) + '"';
        });
    }
    var pre = document.createElement('pre');
    pre.id = 'probe';
    pre.textContent = 'PROBE-REPORT ' + JSON.stringify(rep) + ' END-PROBE';
    document.body.appendChild(pre);
    try { parent.postMessage({probe: rep}, '*'); } catch (e) {}
  }
  if (document.fonts && document.fonts.ready) { document.fonts.ready.then(function(){ setTimeout(run, 60); }); }
  else { setTimeout(run, 400); }
})();
</script>
"""


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(SITE), **kw)

    def log_message(self, *a):  # silence
        pass

    def handle_error(self, request, client_address):  # Chrome aborts probes; not a page fault
        pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/__frame/"):
            # serve the same-origin iframe wrapper used for narrow viewports
            target = path[len("/__frame"):]
            q = self.path[len(path):]
            w = int(re.search(r"[?&]w=(\d+)", q).group(1)) if re.search(r"[?&]w=(\d+)", q) else 390
            h = int(re.search(r"[?&]h=(\d+)", q).group(1)) if re.search(r"[?&]h=(\d+)", q) else 844
            theme = re.search(r"[?&]theme=(light|dark)", q)
            theme = theme.group(1) if theme else "light"
            body = WRAPPER % {"target": f"{target}?theme={theme}", "w": w, "h": h}
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        fs = SITE / path.lstrip("/")
        if path.endswith("/") or path == "/":
            fs = SITE / (path.lstrip("/") + "index.html")
        if fs.is_file() and fs.suffix == ".html":
            body = fs.read_text(encoding="utf-8")
            body = re.sub(r"(<head[^>]*>)", lambda m: m.group(1) + EARLY, body, count=1)
            body = body.replace("</body>", PROBE + "</body>", 1)
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()


def chrome_dump(url: str, w: int, h: int) -> str:
    udir = tempfile.mkdtemp(prefix="ol-pass-chrome-")
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
           "--force-device-scale-factor=1", "--no-first-run", "--no-default-browser-check",
           "--disable-extensions", f"--user-data-dir={udir}",
           "--virtual-time-budget=5000", f"--window-size={w},{h}", "--dump-dom", url]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120).stdout


def main(argv: list[str]) -> int:
    pages = PAGES
    if "--page" in argv:
        pages = [argv[argv.index("--page") + 1]]

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    fails: list[str] = []
    rows = []
    for page in pages:
        url_path = "/" + page if not page.endswith("index.html") else "/" + page[:-len("index.html")]
        want_card = None
        for w, h in VIEWPORTS:
            for theme, bg in THEMES:
                if w < MIN_WINDOW_WIDTH:
                    url = f"{base}/__frame{url_path}?w={w}&h={h}&theme={theme}"
                    dom = chrome_dump(url, 640, h + 80)
                else:
                    url = f"{base}{url_path}?theme={theme}"
                    dom = chrome_dump(url, w, h)
                m = re.search(r"<pre id=\"probe\">PROBE-REPORT (.*?) END-PROBE</pre>", dom, re.S)
                if not m:
                    fails.append(f"{page} {w} {theme}: no probe report")
                    continue
                rep = json.loads(m.group(1))
                if rep.get("error"):
                    fails.append(f"{page} {w} {theme}: {rep['error']}")
                    continue
                want_card = want_card or rep["og"]["image"]
                tag = f"{page} {w}x{h} {theme}"

                def bad(msg):
                    fails.append(f"{tag}: {msg}")

                if rep["fontsReady"] != "loaded": bad(f"fonts {rep['fontsReady']}")
                if not rep["sans"]: bad("Instrument Sans not loaded")
                if not rep["mono"]: bad("Plex Mono not loaded")
                if rep["innerWidth"] != w:
                    bad(f"viewport is {rep['innerWidth']}px, not the requested {w}px")
                if rep["scrollWidth"] > rep["innerWidth"] + 1:
                    names = "; ".join(rep.get("offenders") or []) or "no element named"
                    bad(f"horizontal overflow {rep['scrollWidth']} > {rep['innerWidth']} — {names}")
                if rep["theme"] != theme: bad(f"theme={rep['theme']} not {theme}")
                got = rep["bodyBg"].replace("rgb(", "").replace(")", "").split(",")
                got = tuple(int(x) for x in got[:3])
                if got != bg: bad(f"body background {got} != {bg} for {theme}")
                if "Instrument Sans" not in (rep["h1Font"] or ""): bad(f"h1 font {rep['h1Font']}")
                if not rep["og"]["image"] or not rep["og"]["image"].startswith("https://olcontrol.com/assets/v2/brand/og"):
                    bad(f"og:image {rep['og']['image']} is not a card on this site")
                if rep["og"]["width"] != "1200" or rep["og"]["height"] != "630":
                    bad(f"og:image dims {rep['og']['width']}x{rep['og']['height']}")
                if not rep["og"]["alt"]: bad("og:image:alt empty")
                if not rep["og"]["locale"]: bad("og:locale missing")
                if rep["og"]["site"] != "OL": bad(f"og:site_name {rep['og']['site']}")
                if rep["errors"]: bad(f"console errors {rep['errors'][:3]}")
                # links: same-origin only, must resolve through the server
                checked = 0
                for href in sorted(set(rep["links"])):
                    if href.startswith(("http://", "https://", "mailto:", "tel:", "#", "data:", "javascript:")):
                        continue
                    target = base + href.split("#")[0]
                    try:
                        r = urllib.request.urlopen(target, timeout=15)
                        if r.status != 200:
                            bad(f"link {href} -> {r.status}")
                        checked += 1
                    except Exception as e:
                        bad(f"link {href} -> {type(e).__name__}")
                rows.append({"page": page, "viewport": f"{w}x{h}", "theme": theme,
                             "innerWidth": rep["innerWidth"], "scrollWidth": rep["scrollWidth"],
                             "bodyBg": rep["bodyBg"],
                             "links_checked": checked, "elements": rep["elements"],
                             "og_image": rep["og"]["image"],
                             "offenders": rep.get("offenders") or []})
        print(f"{page:28s} card={want_card}")
    srv.shutdown()

    out = Path(tempfile.mkdtemp()) / "local-pass.json"
    out.write_text(json.dumps({"rows": rows, "fails": fails}, indent=1))
    print(f"runs={len(rows)} fails={len(fails)}  detail={out}")
    for f in fails:
        print("FAIL", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
