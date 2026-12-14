#!/usr/bin/env python3
"""Analytics gate — the decision, enforced on bytes instead of remembered in prose.

The decision (tools/analytics-pin.json): olcontrol.com measures its audience with
Umami Cloud, the tracker served from olcontrol.com itself, no cookies, no
advertising tracker, no pixel, no fingerprint. The privacy policy promises exactly
that in two languages. Nothing checked any of it.

WHY this gate exists (measured 2026-12-11, site-0201): every one of the 65 tracked
pages carried the tag and the surface was clean — but "clean today" is a habit, not
a rule. The failure modes it now refuses are the ones that cost the most and look
like nothing:

  absence      a page ships with no measurement, and nobody learns it earns nothing;
  third party  a tag is added from someone else's domain, and the privacy page's
               "never from a third party's domain" becomes a false statement;
  ad tracker   a pixel is added for "just retargeting", and the site starts
               collecting personal data it has no consent flow for;
  drift        the vendored script is edited or re-fetched, so the bytes the page
               runs are no longer the bytes the receipt pinned;
  split        a second website-id appears, silently splitting the numbers;
  promise      the privacy page stops describing what the code actually does.

  python3 tools/analytics-audit.py --static    # the tree, no network. CI uses this.
  python3 tools/analytics-audit.py --live      # https://olcontrol.com served bytes
  python3 tools/analytics-audit.py --browser   # a real browser: cookies, storage,
                                               # every host contacted, DNT honoured
  python3 tools/analytics-audit.py --selftest  # negative controls: each defect MUST
                                               # be refused, and a clean page MUST pass.

Exit 1 on any failure. `--out FILE` writes the JSON report.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
PIN_FILE = Path(__file__).resolve().parent / "analytics-pin.json"
BASE = "https://olcontrol.com"
BLOCK = re.compile(r"<!-- ol:analytics:start -->(.*?)<!-- ol:analytics:end -->", re.S)

# Elements that make the BROWSER FETCH something. An <a href> is a citation a
# visitor may click; a <script src> is code that runs. Only the second kind can
# carry a tracker, so only the second kind is host-checked here.
RESOURCE_RE = re.compile(
    r"<(script|img|iframe|link|video|audio|source|object|embed)\b([^>]*)>", re.I)
ATTR_RE = re.compile(r"""\b(src|href|data|poster)\s*=\s*["']([^"']*)["']""", re.I)
LINK_REL_RE = re.compile(r"""\brel\s*=\s*["']([^"']*)["']""", re.I)
STYLESHEETISH = {"stylesheet", "preload", "preconnect", "dns-prefetch", "modulepreload"}


def load_pin() -> dict:
    return json.loads(PIN_FILE.read_text(encoding="utf-8"))


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def tracked_html() -> list[str]:
    out = subprocess.run(["git", "-C", str(SITE), "ls-files", "*.html"],
                         capture_output=True, text=True, check=True).stdout
    return [x for x in out.split() if x]


def host_of(url: str) -> str | None:
    m = re.match(r"(?i)^(?:https?:)?//([^/?#]+)", url)
    return m.group(1).lower() if m else None


# ---------------------------------------------------------------- vendor ----


def check_vendor(pin: dict) -> list[str]:
    """The served script must be the pinned bytes AND unmodified upstream bytes."""
    v = pin["vendor"]
    p = SITE / v["path"]
    if not p.exists():
        return [f"(vendor-hash) {v['path']} is missing"]
    raw = p.read_bytes()
    defects = []
    got = sha256_bytes(raw)
    if got != v["sha256"]:
        defects.append(f"(vendor-hash) {v['path']} sha256 {got[:12]} != pinned {v['sha256'][:12]}")
    # The banner is ours; everything after it must be the upstream release, byte for
    # byte. This is what makes "vendored from cloud.umami.is" a checkable claim
    # rather than a sentence in a comment.
    marker = raw.find(b"*/")
    if marker < 0 or not raw.lstrip().startswith(b"/*!"):
        defects.append("(vendor-body) no leading banner; cannot separate ours from upstream's")
    else:
        body = raw[marker + 2:].lstrip(b"\r\n")
        body_hash = sha256_bytes(body)
        if body_hash != v["upstream_sha256"]:
            defects.append(f"(vendor-body) stripped script sha256 {body_hash[:12]} != upstream "
                           f"{v['upstream_sha256'][:12]} — the vendored code was edited")
        if v["upstream_sha256"] not in raw.decode("utf-8", "replace"):
            defects.append("(vendor-body) banner does not declare the upstream digest it is pinned to")
    text = raw.decode("utf-8", "replace")
    if "document.cookie" in text and not re.search(r"document\.cookie\s*=", text):
        pass  # reading is still worth knowing, but the browser check is the judge
    if re.search(r"document\.cookie\s*=", text):
        defects.append("(vendor-cookie) the vendored script writes document.cookie")
    return defects


# ------------------------------------------------------------------ page ----


def check_page(name: str, text: str, pin: dict) -> list[str]:
    defects: list[str] = []
    blocks = BLOCK.findall(text)
    if len(blocks) != 1:
        return [f"(coverage) {name}: {len(blocks)} analytics block(s), expected exactly 1"]
    tag = blocks[0]
    m = re.search(r"<script\b([^>]*)>", tag, re.I)
    if not m:
        return [f"(tag) {name}: block carries no <script>"]
    attrs = {k.lower(): v for k, v in re.findall(r"""([\w:-]+)\s*=\s*["']([^"']*)["']""", m.group(1))}
    src = attrs.get("src", "")
    if src != pin["vendor"]["url_path"]:
        defects.append(f"(third-party) {name}: tracker src is {src!r}, not the first-party "
                       f"{pin['vendor']['url_path']!r}")
    for k, want in pin["tag_required_attrs"].items():
        if attrs.get(k) != want:
            defects.append(f"(tag) {name}: {k}={attrs.get(k)!r}, expected {want!r}")
    for k in pin["tag_forbidden_attrs"]:
        if k in attrs:
            defects.append(f"(tag) {name}: forbidden attribute {k} on the tracker")
    domains = [d.strip() for d in attrs.get("data-domains", "").split(",") if d.strip()]
    for want in pin["tag_required_domains"]:
        if want not in domains:
            defects.append(f"(tag) {name}: data-domains {domains} does not bind the tracker to {want}")

    low = text.lower()
    for tok in pin["forbidden_tracker_tokens"]:
        if tok.lower() in low:
            line = next((ln.strip()[:120] for ln in text.splitlines()
                         if tok.lower() in ln.lower()), "")
            defects.append(f"(ad-tracker) {name}: found {tok!r} — {line}")

    allowed = {h.lower() for h in pin["resource_hosts_allowed"]}
    for el, raw_attrs in RESOURCE_RE.findall(text):
        el = el.lower()
        rel = (LINK_REL_RE.search(raw_attrs) or [None, ""])[1].lower() if el == "link" else ""
        if el == "link" and not (set(rel.split()) & STYLESHEETISH):
            continue  # canonical/alternate/icon: metadata, not fetched code
        for attr, val in ATTR_RE.findall(raw_attrs):
            h = host_of(val)
            if h and h not in allowed:
                defects.append(f"(resource-host) {name}: <{el} {attr}={val[:80]!r}> "
                               f"fetches from {h}, not in the first-party allowlist")
    return defects


def verify_html_payload(payload: dict, pin: dict) -> tuple[list[str], int]:
    """Judge bytes captured from the served host with the SAME check_page the tree goes through.

    Why this exists: the post-deploy step in pages.yml used to decide with four substrings
    (`SITE in html`, `"ol:analytics:start" in html`, three attribute strings). Measured on live
    /en/services/ bytes (evidence/site/site-0350/old-check-blind.py): a Google Analytics tag added
    beside the pinned one, the tag re-pointed at another collector, the snippet duplicated, and the
    src swapped for cloud.umami.is/script.js ALL passed that predicate 4/4, while check_page refused
    all four and passed the healthy page. A deploy judge that is not this function is not a judge.
    """
    defects: list[str] = []
    pages = payload.get("pages") or []
    if not pages:
        defects.append("(coverage) captured payload carries no pages")
    checked = 0
    for row in pages:
        url = str(row.get("url") or "?")
        status = row.get("status")
        if status != 200:
            defects.append(f"(live) {url} -> {status}")
            continue
        checked += 1
        name = url.split("olcontrol.com/", 1)[-1] or "index.html"
        if name.endswith("/"):
            name += "index.html"
        defects += [d.replace(name, url, 1) if name in d else d
                    for d in check_page(name, row.get("html") or "", pin)]

    vend = payload.get("vendor") or {}
    if vend.get("status") != 200:
        defects.append(f"(vendor-live) tracker -> {vend.get('status')}")
    elif vend.get("sha256") != pin["vendor"]["sha256"]:
        defects.append(f"(vendor-live) served script sha256 {str(vend.get('sha256'))[:12]} != pinned "
                       f"{pin['vendor']['sha256'][:12]} — the browser runs bytes the receipt does not pin")
    return defects, checked


def run_verify_html(out: dict, path: str) -> int:
    """--verify-html: a deploy runner fetched the pages (with its own retries) and hands them here."""
    pin = load_pin()
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    defects, checked = verify_html_payload(payload, pin)
    out.update(mode="verify-html", payload=path, checked=checked, failing=len(defects), defects=defects)
    return report(out)


def check_privacy(name: str, text: str, pin: dict) -> list[str]:
    spec = pin["privacy_pages"].get(name)
    if not spec:
        return []
    defects = []
    for rx in spec.get("must_match", []):
        if not re.search(rx, text):
            defects.append(f"(privacy) {name}: disclosure missing /{rx}/")
    for rx in spec.get("must_not_match", []):
        if re.search(rx, text):
            defects.append(f"(privacy) {name}: page names a processor the site does not use /{rx}/")
    return defects


def check_id_split(pages: dict[str, str], pin: dict) -> list[str]:
    ids = set()
    for name, text in pages.items():
        for block in BLOCK.findall(text):
            m = re.search(r'data-website-id\s*=\s*["\']([^"\']+)["\']', block)
            if m:
                ids.add(m.group(1))
    want = pin["collector"]["website_id"]
    if ids - {want}:
        return [f"(id-split) surface declares {sorted(ids)}, the pin says {want}"]
    return []


# ----------------------------------------------------------------- modes ----


def run_static(out: dict) -> int:
    pin = load_pin()
    names = tracked_html()
    pages = {n: (SITE / n).read_text(encoding="utf-8", errors="replace") for n in names}
    defects = check_vendor(pin)
    for name in pin["privacy_pages"]:
        if name not in pages:
            defects.append(f"(coverage) privacy page {name} is not in the tree")
    for name, text in pages.items():
        defects += check_page(name, text, pin)
    for name in pin["privacy_pages"]:
        if name in pages:
            defects += check_privacy(name, pages[name], pin)
    defects += check_id_split(pages, pin)
    out.update(mode="static", checked=len(pages), failing=len(defects), defects=defects)
    return report(out)


def fetch(url: str) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": "ol-analytics-audit/1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def run_live(out: dict, limit: int | None) -> int:
    pin = load_pin()
    defects: list[str] = []
    sx = fetch(f"{BASE}/sitemap.xml")
    urls = re.findall(r"<loc>([^<]+)</loc>", sx[1].decode(errors="replace")) if sx[0] == 200 else []
    if not urls:
        defects.append(f"(coverage) sitemap.xml returned {sx[0]} and no URLs")
    if limit:
        urls = urls[:limit]
    checked = 0
    for url in urls:
        status, body = fetch(url)
        if status != 200:
            defects.append(f"(live) {url} -> {status}")
            continue
        checked += 1
        path = url[len(BASE):].lstrip("/") or "index.html"
        defects += [d.replace("(coverage) " + path, "(live-coverage) " + path)
                    for d in check_page(path, body.decode(errors="replace"), pin)]
    vs = fetch(f"{BASE}{pin['vendor']['url_path']}")
    if vs[0] != 200:
        defects.append(f"(live-vendor) {pin['vendor']['url_path']} -> {vs[0]}")
    else:
        got = sha256_bytes(vs[1])
        if got != pin["vendor"]["sha256"]:
            defects.append(f"(live-vendor) served script sha256 {got[:12]} != pinned "
                           f"{pin['vendor']['sha256'][:12]} — the browser runs bytes the receipt does not pin")
    out.update(mode="live", base=BASE, checked=checked, failing=len(defects), defects=defects)
    return report(out)


def run_browser(out: dict) -> int:
    """A real browser is the only witness to cookies, storage and every host contacted."""
    from playwright.sync_api import sync_playwright

    pin = load_pin()
    exp = pin["browser_expectations"]
    defects: list[str] = []
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for route in exp["routes"]:
            url = BASE + route
            ctx = browser.new_context(viewport={"width": 1440, "height": 900},
                                      user_agent=("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                                                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                                                  "Chrome/131.0.0.0 Safari/537.36"))
            page = ctx.new_page()
            hosts: dict[str, int] = {}
            sends: list[dict] = []

            def on_req(req, hosts=hosts, sends=sends):
                h = host_of(req.url) or "same-origin"
                hosts[h] = hosts.get(h, 0) + 1
                if exp["collector_path"] in req.url and req.method == "POST":
                    body = req.post_data or ""
                    try:
                        sends.append(json.loads(body))
                    except Exception:
                        sends.append({"raw": body[:200]})

            page.on("request", on_req)
            page.goto(url, wait_until="networkidle", timeout=60000)
            # MEASURED 2026-12-11, twice, with and without a UA override: the
            # performance payload leaves at ~10.4 s after load, not with the pageview.
            # A 2.5 s window read "sends=['event']" and would have called the policy's
            # "loading performance (Core Web Vitals)" a lie when it is only late. The
            # window is now 12 s and the same 12 s applies to the DNT run -- a promise
            # that "nothing is sent" is untested by a window that closes before the
            # last payload would have left.
            page.wait_for_timeout(12000)
            cookies = ctx.cookies()
            storage = page.evaluate("() => ({local: Object.keys(localStorage), "
                                    "session: Object.keys(sessionStorage), "
                                    "cookie: document.cookie})")
            row = {"route": route, "hosts": hosts,
                   "cookies": [f"{c['name']}@{c['domain']}" for c in cookies],
                   "storage": storage, "sends": [s.get("type") for s in sends]}
            results.append(row)
            allowed = {h.lower() for h in exp["allowed_request_hosts"]}
            for h in hosts:
                if h not in allowed:
                    defects.append(f"(browser-host) {route} contacted {h}")
            if len(cookies) > exp["max_cookies"]:
                defects.append(f"(browser-cookie) {route} stored {row['cookies']}")
            keys = len(storage["local"]) + len(storage["session"])
            if keys > exp["max_storage_keys"]:
                defects.append(f"(browser-storage) {route} wrote keys "
                               f"{storage['local']}{storage['session']}")
            types = [s.get("type") for s in sends]
            if "event" not in types:
                defects.append(f"(browser-send) {route} sent no pageview event: {types}")
            if pin["tag_required_attrs"].get("data-performance") == "true" and "performance" not in types:
                defects.append(f"(browser-performance) {route} sent no performance payload: {types} "
                               f"— data-performance='true' is pinned and the policy claims Core Web Vitals")
            for t in types:
                if t not in exp["allowed_send_types"]:
                    defects.append(f"(browser-send) {route} sent type {t!r} — only "
                                   f"{exp['allowed_send_types']} are declared")
            ctx.close()

            # Do Not Track is promised in the policy. Measure it, do not trust it.
            # MEASURED 2026-12-11: a DNT request header alone does NOT arm the
            # promise -- in current Chromium `navigator.doNotTrack` stays null, and
            # a header-only test therefore read "sent a payload with DNT:1", which
            # is a defect in the instrument, not in the site. The signal a tracker
            # reads is the property, so the property is what gets set, before any
            # page script runs, and its value is recorded as proof it was armed.
            dctx = browser.new_context(viewport={"width": 1440, "height": 900},
                                       extra_http_headers={"DNT": "1"})
            dctx.add_init_script("""
                Object.defineProperty(navigator, 'doNotTrack', { get: () => '1' });
                Object.defineProperty(navigator, 'globalPrivacyControl', { get: () => true });
                window.doNotTrack = '1';
            """)
            dpage = dctx.new_page()
            dsend: list[str] = []
            dpage.on("request", lambda r, d=dsend: d.append(r.url)
                     if exp["collector_path"] in r.url else None)
            dpage.goto(url, wait_until="networkidle", timeout=60000)
            dpage.wait_for_timeout(12000)
            armed = dpage.evaluate("() => navigator.doNotTrack")
            if armed != "1":
                defects.append(f"(browser-dnt-instrument) {route}: navigator.doNotTrack=="
                               f"{armed!r}; the DNT run proves nothing")
            if exp["dnt_must_suppress"] and dsend:
                defects.append(f"(browser-dnt) {route} sent {len(dsend)} payload(s) with "
                               f"navigator.doNotTrack=='1' — the policy's promise is false")
            results[-1]["dnt_requests"] = len(dsend)
            results[-1]["dnt_armed"] = armed
            dctx.close()
        browser.close()
    out.update(mode="browser", results=results, failing=len(defects), defects=defects)
    return report(out)


def run_selftest(out: dict) -> int:
    """A gate that cannot be shown refusing is not a gate. Each case MUST fail."""
    pin = load_pin()
    good_tag = ('<!-- ol:analytics:start --><script defer src="/assets/v2/vendor/umami.js" '
                + " ".join(f'{k}="{v}"' for k, v in pin["tag_required_attrs"].items())
                + ' data-domains="olcontrol.com,www.olcontrol.com"></script>'
                '<!-- ol:analytics:end -->')
    good = f"<html><head>{good_tag}</head><body>ok</body></html>"
    cases = [
        ("clean page", good, []),
        ("missing block", "<html><head></head><body>ok</body></html>", ["(coverage)"]),
        ("gtag tag", good.replace("<head>", '<head><script async src="https://www.googletagmanager.com/gtag/js?id=G-1"></script>'), ["(ad-tracker)"]),
        ("remote tracker", good.replace(pin["vendor"]["url_path"], "https://cloud.umami.is/script.js"), ["(third-party)"]),
        ("no DNT promise", good.replace(' data-do-not-track="true"', ""), ["(tag)"]),
        ("pixel img", good.replace("<body>", '<body><img src="https://connect.facebook.net/x.png">'), ["(resource-host)", "(ad-tracker)"]),
    ]
    report_rows = []
    ok = True
    for label, text, must in cases:
        defects = check_page("t.html", text, pin)
        hit = all(any(d.startswith(m) for d in defects) for m in must)
        passed = (not defects) if not must else hit
        ok &= passed
        report_rows.append({"case": label, "expected": must or "pass", "defects": defects,
                            "verdict": "PASS" if passed else "FAIL"})

    vend = (SITE / pin["vendor"]["path"]).read_bytes()
    edited = bytearray(vend)
    i = vend.rfind(b"fetch(") + 1
    edited[i] = ord("F") if edited[i] != ord("F") else ord("f")
    tmp_pin = json.loads(json.dumps(pin))
    tmp_pin["vendor"]["sha256"] = sha256_bytes(bytes(edited))
    vdef = check_vendor_with(tmp_pin, bytes(edited))
    ok &= any(d.startswith("(vendor-body)") for d in vdef)
    report_rows.append({"case": "one edited byte in the vendored script",
                        "expected": "(vendor-body)", "defects": vdef,
                        "verdict": "PASS" if any(d.startswith("(vendor-body)") for d in vdef) else "FAIL"})

    pdef = check_privacy("privacy.html", "<h2>Nous mesurons</h2><p>Rien.</p>", pin)
    ok &= bool(pdef)
    report_rows.append({"case": "privacy page drops the disclosure", "expected": "(privacy)",
                        "defects": pdef, "verdict": "PASS" if pdef else "FAIL"})

    # --verify-html: the deploy judge must refuse the four mutations the old substring check accepted.
    vend = {"status": 200, "sha256": pin["vendor"]["sha256"]}
    base = {"pages": [{"url": "https://olcontrol.com/en/services/", "status": 200, "html": good}],
            "vendor": dict(vend)}
    vh_cases = [
        ("verify-html: captured healthy page", base, None),
        ("verify-html: second tracker in the capture",
         {**base, "pages": [{**base["pages"][0],
                             "html": good.replace("<head>", '<head><script src="https://www.googletagmanager.com/gtag/js?id=G-1"></script>')}]},
         "(ad-tracker)"),
        ("verify-html: tag re-pointed at another collector",
         {**base, "pages": [{**base["pages"][0],
                             "html": good.replace("https://gateway.umami.is", "https://analytics.example.net")}]},
         "(tag)"),
        ("verify-html: served script hash differs from the pin",
         {**base, "vendor": {"status": 200, "sha256": "0" * 64}}, "(vendor-live)"),
        ("verify-html: a captured page answered 500",
         {**base, "pages": [{**base["pages"][0], "status": 500}]}, "(live)"),
    ]
    for label, payload, must in vh_cases:
        vdefects, _ = verify_html_payload(payload, pin)
        passed = (not vdefects) if must is None else any(d.startswith(must) for d in vdefects)
        ok &= passed
        report_rows.append({"case": label, "expected": must or "pass", "defects": vdefects,
                            "verdict": "PASS" if passed else "FAIL"})

    out.update(mode="selftest", cases=report_rows, failing=sum(r["verdict"] == "FAIL" for r in report_rows))
    return report(out, ok=ok)


def check_vendor_with(pin: dict, raw: bytes) -> list[str]:
    """check_vendor, but on bytes in memory (used by the negative control)."""
    v = pin["vendor"]
    defects = []
    got = sha256_bytes(raw)
    if got != v["sha256"]:
        defects.append(f"(vendor-hash) sha256 {got[:12]} != pinned {v['sha256'][:12]}")
    marker = raw.find(b"*/")
    body = raw[marker + 2:].lstrip(b"\r\n") if marker >= 0 else raw
    body_hash = sha256_bytes(body)
    if body_hash != v["upstream_sha256"]:
        defects.append(f"(vendor-body) stripped script sha256 {body_hash[:12]} != upstream "
                       f"{v['upstream_sha256'][:12]}")
    return defects


def report(out: dict, ok: bool | None = None) -> int:
    mode = out.get("mode")
    if mode == "selftest":
        for r in out["cases"]:
            print(f"{r['verdict']:4s} {r['case']}")
            for d in r["defects"]:
                print(f"       {d}")
    elif mode == "browser":
        for r in out["results"]:
            print(f"{r['route']:16s} hosts={len(r['hosts'])} cookies={len(r['cookies'])} "
                  f"storage={len(r['storage']['local']) + len(r['storage']['session'])} "
                  f"sends={r['sends']} dnt_requests={r.get('dnt_requests')}")
    for d in out.get("defects", []):
        print(d)
    failing = out.get("failing", 0)
    if ok is None:
        ok = failing == 0
    if mode == "live":
        print(f"live checked={out['checked']} failing={failing}")
    elif mode == "static":
        print(f"static checked={out['checked']} failing={failing}")
    print("OK" if ok else "REFUSED")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--static", action="store_true", help="the working tree (CI)")
    g.add_argument("--live", action="store_true", help="served bytes from olcontrol.com")
    g.add_argument("--browser", action="store_true", help="real browser: cookies/storage/hosts/DNT")
    g.add_argument("--selftest", action="store_true", help="negative controls")
    g.add_argument("--verify-html", metavar="PAYLOAD",
                   help="judge bytes a deploy runner captured from the served host (pages.yml)")
    ap.add_argument("--limit", type=int, default=None, help="live: check only the first N URLs")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    out: dict = {}
    if a.selftest:
        code = run_selftest(out)
    elif a.verify_html:
        code = run_verify_html(out, a.verify_html)
    elif a.live:
        code = run_live(out, a.limit)
    elif a.browser:
        code = run_browser(out)
    else:
        code = run_static(out)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
