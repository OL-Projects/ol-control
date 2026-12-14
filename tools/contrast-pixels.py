#!/usr/bin/env python3
"""contrast-pixels.py — resolve the colour-contrast nodes axe leaves UNDETERMINED.

Why this exists (measured 2026-12-14 on /services/ and /en/services/):
`tools/a11y-audit.py` asks axe for `resultTypes: ['violations']` only, and the
division pages came back **0 violations** on all 8 routes in both themes. That
"0" was not a pass: axe returned **29 `color-contrast` nodes per services page
as INCOMPLETE** — every heading, lede, button and form label — because the hero
sits on a `linear-gradient` grid overlay (`.hero::before`) and the form on a
`backdrop-filter: blur(10px)` translucent panel (`.topbar`). axe refuses to
guess a background it cannot flatten. Those 29 nodes were dropped on the floor,
so an unmeasured surface was reported as a measured pass. Same law as site-0299
(a pointer no gate sees) and site-0293 (a cited URL nobody fetched): *the
criterion is on the destination, not on the shape of the check.*

Method — pixels, not opinions
  * serve the repo on 127.0.0.1, headless Chrome with its OWN --user-data-dir
  * axe (pinned file, sha256 recorded) with resultTypes violations+incomplete
  * for every `color-contrast` incomplete node:
      A = screenshot of the node's rect
      B = the same rect with that node's text forced transparent (the real
          background: gradient, image, blur, translucent panel — everything)
      glyph mask = pixels where A != B; per glyph pixel take the background
      from B and the text colour from computed style, composited through the
      element's opacity chain; ratio per WCAG 1.4.3 (relative luminance)
      verdict = the MINIMUM ratio over the pixels actually behind glyphs
  * threshold 3.0 for large text (>=24px, or >=18.66px at weight >=700), else 4.5
  * a node that cannot be resolved is a REFUSAL, never a pass: not rendered,
    no glyph pixels, gradient text fill, or a frame

Usage
  tools/contrast-pixels.py                    # the 8 division routes, both themes
  tools/contrast-pixels.py --routes /leads/ --themes dark --out out.json
  tools/contrast-pixels.py --live             # the bytes a visitor actually gets
  tools/contrast-pixels.py --selftest         # fixture: pass/fail/borderline

Exit 0 all resolved and passing / 1 any failure or unresolved / 2 harness error.
"""
import argparse
import base64
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SIBLING = os.path.join(HERE, "a11y-audit.py")


def load_harness():
    """Import the CDP/Chrome/http harness from a11y-audit.py.

    Deliberately NOT re-implemented: two copies of a browser driver drift, and
    the lane already paid for that lesson (site-deploy-flush / two hosts).
    """
    spec = importlib.util.spec_from_file_location("a11y_harness", SIBLING)
    if spec is None or spec.loader is None:
        raise SystemExit(f"harness: cannot load {SIBLING}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


H = load_harness()

AXE_RUN_JS = """
(async () => {
  const res = await axe.run(document, {
    runOnly: { type: 'tag', values: %s },
    resultTypes: ['violations', 'incomplete'],
    elementRef: false
  });
  const pack = arr => arr.map(v => ({id: v.id, impact: v.impact,
      nodes: v.nodes.map(n => ({target: n.target,
                                html: (n.html || '').slice(0, 200),
                                failure: (n.failureSummary || '').replace(/\\s+/g, ' ').slice(0, 260)}))}));
  return JSON.stringify({violations: pack(res.violations), incomplete: pack(res.incomplete)});
})()
""" % json.dumps(H.WCAG_TAGS)

# Geometry + colour of one node. The opacity chain matters: text rendered inside
# an element with opacity .6 is composited with the backdrop and a computed
# `color` read alone would over-state contrast.
NODE_PROBE_JS = r"""
(() => {
  const sel = %s;
  const el = document.querySelector(sel);
  if (!el) return JSON.stringify({error: 'selector-no-match'});
  el.scrollIntoView({block: 'center', inline: 'nearest'});
  const r = el.getBoundingClientRect();
  const cs = getComputedStyle(el);
  let op = 1, node = el;
  while (node && node.nodeType === 1) {
    const o = parseFloat(getComputedStyle(node).opacity);
    if (!isNaN(o)) op *= o;
    node = node.parentElement;
  }
  const fill = cs.webkitTextFillColor || cs.color;
  return JSON.stringify({
    rect: {x: r.x + window.scrollX, y: r.y + window.scrollY, w: r.width, h: r.height},
    color: cs.color, fill: fill,
    fontSize: parseFloat(cs.fontSize), fontWeight: parseInt(cs.fontWeight, 10) || 400,
    opacity: op, visibility: cs.visibility, display: cs.display,
    clip: cs.backgroundClip || cs.webkitBackgroundClip || ''
  });
})()
"""

HIDE_ON = """
(() => {
  let s = document.getElementById('__cp_hide');
  if (!s) { s = document.createElement('style'); s.id = '__cp_hide'; document.head.appendChild(s); }
  s.textContent = '[data-cp-hide]{color:transparent !important;' +
                  '-webkit-text-fill-color:transparent !important;' +
                  'text-shadow:none !important;' +
                  'caret-color:transparent !important}' +
                  '[data-cp-hide] *{color:transparent !important;' +
                  '-webkit-text-fill-color:transparent !important;text-shadow:none !important}' +
                  '[data-cp-hide]::placeholder{color:transparent !important}';
  const el = document.querySelector(%s);
  if (!el) return 'no-match';
  el.setAttribute('data-cp-hide', '1');
  return 'ok';
})()
"""

HIDE_OFF = """
(() => {
  const el = document.querySelector(%s);
  if (el) el.removeAttribute('data-cp-hide');
  const s = document.getElementById('__cp_hide');
  if (s) s.remove();
  return 'ok';
})()
"""

# Pixel comparison, in the page: the browser already decodes PNG for us, so no
# decoder dependency is added to a repo that has no node_modules.
COMPARE_JS = r"""
(async () => {
  const A = __A__, B = __B__, fg = __FG__, alpha = __ALPHA__, need = __NEED__;
  const load = src => new Promise((res, rej) => {
    const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = 'data:image/png;base64,' + src;
  });
  const [ia, ib] = await Promise.all([load(A), load(B)]);
  const c = document.createElement('canvas');
  c.width = ia.width; c.height = ia.height;
  const g = c.getContext('2d', {willReadFrequently: true});
  g.drawImage(ia, 0, 0); const da = g.getImageData(0, 0, c.width, c.height).data;
  const c2 = document.createElement('canvas'); c2.width = ib.width; c2.height = ib.height;
  const g2 = c2.getContext('2d', {willReadFrequently: true});
  g2.drawImage(ib, 0, 0); const db = g2.getImageData(0, 0, c2.width, c2.height).data;
  if (da.length !== db.length) return JSON.stringify({error: 'size-mismatch'});
  const lin = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const lum = (r, gg, b) => 0.2126 * lin(r) + 0.7152 * lin(gg) + 0.0722 * lin(b);
  const ratio = (l1, l2) => { const hi = Math.max(l1, l2), lo = Math.min(l1, l2); return (hi + 0.05) / (lo + 0.05); };
  let glyph = 0, below = 0, minr = 99, at = null;
  const hist = {};
  for (let i = 0; i < da.length; i += 4) {
    const d = Math.abs(da[i] - db[i]) + Math.abs(da[i+1] - db[i+1]) + Math.abs(da[i+2] - db[i+2]);
    if (d <= 12) continue;                      // not painted by this text
    glyph++;
    const br = db[i], bg = db[i+1], bb = db[i+2];
    // text colour composited over the real background pixel
    const er = fg[0] * alpha + br * (1 - alpha);
    const eg = fg[1] * alpha + bg * (1 - alpha);
    const eb = fg[2] * alpha + bb * (1 - alpha);
    const rr = ratio(lum(er, eg, eb), lum(br, bg, bb));
    if (rr < minr) { minr = rr; at = {rgb: [br, bg, bb], px: (i / 4) % c.width, py: Math.floor((i / 4) / c.width)}; }
    const k = Math.round(rr * 10) / 10; hist[k] = (hist[k] || 0) + 1;
  }
  const keys = Object.keys(hist).map(Number).sort((a, b) => a - b);
  for (const k of keys) if (k < need) below += hist[k];
  return JSON.stringify({glyph_pixels: glyph, min_ratio: minr === 99 ? null : Math.round(minr * 100) / 100,
                         worst_bg: at, below_need: below, width: c.width, height: c.height});
})()
"""


def parse_color(s):
    m = re.match(r"rgba?\(([^)]+)\)", s or "")
    if not m:
        return None, 1.0
    parts = [p.strip() for p in m.group(1).replace("/", " ").split(",")]
    nums = []
    for p in parts:
        if p.endswith("%"):
            nums.append(float(p[:-1]) * 2.55)
        else:
            try:
                nums.append(float(p))
            except ValueError:
                return None, 1.0
    if len(nums) < 3:
        return None, 1.0
    a = nums[3] if len(nums) > 3 else 1.0
    return nums[:3], max(0.0, min(1.0, a))


def needed(font_size, weight):
    if font_size >= 24.0 or (weight >= 700 and font_size >= 18.66):
        return 3.0
    return 4.5


def settle_reveal(cdp, sess, tries=12):
    """`.reveal` elements animate opacity in; measure the settled state, not frame 1."""
    st = None
    for _ in range(tries):
        time.sleep(0.12)
        st = cdp.send("Runtime.evaluate", {
            "expression": "(() => { const e=document.querySelectorAll('.reveal');"
                          "let m=1; for (const x of e){const o=parseFloat(getComputedStyle(x).opacity);"
                          "if(!isNaN(o)&&o<m)m=o;} return String(m); })()",
            "returnByValue": True}, session=sess)["result"]["value"]
        try:
            if float(st) >= 0.999:
                return float(st)
        except (TypeError, ValueError):
            return None
    return float(st) if st else None


def shoot(cdp, sess, rect):
    if rect["w"] < 1 or rect["h"] < 1:
        return None
    res = cdp.send("Page.captureScreenshot", {
        "format": "png",
        "clip": {"x": rect["x"], "y": rect["y"], "width": rect["w"], "height": rect["h"], "scale": 1},
        "captureBeyondViewport": True,
    }, session=sess)
    return res.get("data")


def resolve_node(cdp, sess, node, sel_js):
    probe_raw = cdp.send("Runtime.evaluate", {"expression": NODE_PROBE_JS % json.dumps(sel_js),
                                              "returnByValue": True}, session=sess)["result"]["value"]
    probe = json.loads(probe_raw)
    row = {"target": node["target"], "html": node["html"], "failure": node.get("failure", "")}
    if probe.get("error"):
        row.update(verdict="unresolved", reason=probe["error"])
        return row
    if probe["display"] == "none" or probe["visibility"] != "visible":
        row.update(verdict="unresolved", reason=f"not-rendered ({probe['display']}/{probe['visibility']})")
        return row
    # gradient / clipped text fill: a single computed colour is not the text
    fg, fga = parse_color(probe["fill"])
    if fg is None or fga == 0:
        row.update(verdict="unresolved", reason=f"text-fill-not-solid ({probe['fill']})")
        return row
    alpha = fga * float(probe.get("opacity") or 1)
    need = needed(probe["fontSize"], probe["fontWeight"])
    row.update(fontSize=probe["fontSize"], fontWeight=probe["fontWeight"],
               measured_color=probe["fill"], opacity=round(alpha, 3), need=need)
    a = shoot(cdp, sess, probe["rect"])
    if not a:
        row.update(verdict="unresolved", reason="no-box (0 width/height)")
        return row
    cdp.send("Runtime.evaluate", {"expression": HIDE_ON % json.dumps(sel_js), "returnByValue": True}, session=sess)
    time.sleep(0.12)
    b = shoot(cdp, sess, probe["rect"])
    cdp.send("Runtime.evaluate", {"expression": HIDE_OFF % json.dumps(sel_js), "returnByValue": True}, session=sess)
    if not b:
        row.update(verdict="unresolved", reason="no-background-capture")
        return row
    cmp_js = (COMPARE_JS
              .replace("__A__", json.dumps(a))
              .replace("__B__", json.dumps(b))
              .replace("__FG__", json.dumps(fg))
              .replace("__ALPHA__", json.dumps(alpha))
              .replace("__NEED__", json.dumps(need)))
    cmp_raw = cdp.send("Runtime.evaluate", {
        "expression": cmp_js,
        "awaitPromise": True, "returnByValue": True}, session=sess)["result"]["value"]
    cmp = json.loads(cmp_raw)
    if "error" in cmp:
        row.update(verdict="unresolved", reason=cmp["error"])
        return row
    row.update(glyph_pixels=cmp["glyph_pixels"], min_ratio=cmp["min_ratio"],
               worst_bg=cmp.get("worst_bg"), below_need=cmp["below_need"])
    if cmp["glyph_pixels"] < 20:
        row.update(verdict="unresolved", reason=f"no-glyph-pixels ({cmp['glyph_pixels']})")
    elif cmp["min_ratio"] is None:
        row.update(verdict="unresolved", reason="no-ratio")
    elif cmp["min_ratio"] + 0.005 < need:
        row.update(verdict="fail")
    else:
        row.update(verdict="pass")
    return row


A11Y_LABEL_JS = """
(() => {
  // WAI-ARIA 1.2/1.3 "Prohibited" naming column, §Accessible Name and
  // Description Computation, applies ONLY to these implicit/explicit roles:
  // caption, code, deletion, emphasis, generic, insertion, mark,
  // none/presentation, paragraph, strong, subscript, suggestion,
  // superscript, term, time, tooltip. `ul`/`ol` carry the implicit role
  // `list`, which DOES support naming -- they must NOT be on this list.
  // (Measured 2026-12-14, site-0322: the previous list included UL/OL and
  // flagged `<ul class="a11-catalogue-list" aria-label="Le service">` as a
  // defect on a healthy page -- the checker's own false positive, caught
  // only because the fix for the real defects left this one still firing.)
  const out = [];
  const NAME_PROHIBITED_TAGS = ['DIV','SPAN','P','B','I','EM','STRONG'];
  for (const el of document.querySelectorAll('[aria-label],[aria-labelledby]')) {
    const role = (el.getAttribute('role') || '').trim();
    const generic = !role && NAME_PROHIBITED_TAGS.includes(el.tagName);
    if (generic) out.push({tag: el.tagName.toLowerCase(), cls: el.className,
                           label: el.getAttribute('aria-label') || '(labelledby)'});
  }
  return JSON.stringify(out);
})()
"""


def audit_page(cdp, sess, route, axe_src, theme, extra_probes=None):
    cdp.send("Runtime.evaluate", {
        "expression": f"document.documentElement.setAttribute('data-theme','{theme}');'ok'",
        "returnByValue": True}, session=sess)
    time.sleep(0.2)
    settle_reveal(cdp, sess)
    cdp.send("Runtime.evaluate", {"expression": axe_src, "returnByValue": True}, session=sess)
    raw = cdp.send("Runtime.evaluate", {"expression": AXE_RUN_JS, "awaitPromise": True,
                                        "returnByValue": True}, session=sess)["result"]["value"]
    res = json.loads(raw)
    labels_raw = cdp.send("Runtime.evaluate", {"expression": A11Y_LABEL_JS,
                                               "returnByValue": True}, session=sess)["result"]["value"]
    rows = []
    for v in res["incomplete"]:
        if v["id"] != "color-contrast":
            continue
        for n in v["nodes"]:
            tgt = n["target"]
            if any("IFRAME" in str(t).upper() or "frame" in str(t) for t in tgt):
                rows.append({"target": tgt, "verdict": "unresolved", "reason": "frame"})
                continue
            sel_js = " > ".join(tgt) if isinstance(tgt, list) else str(tgt)
            try:
                rows.append(resolve_node(cdp, sess, n, sel_js))
            except Exception as exc:
                rows.append({"target": tgt, "verdict": "unresolved", "reason": f"harness: {exc}"})
    probes = []
    for sel in (extra_probes or []):
        try:
            probes.append(resolve_node(cdp, sess, {"target": [sel], "html": "(refusal probe)"}, sel))
        except Exception as exc:
            probes.append({"target": [sel], "verdict": "unresolved", "reason": f"harness: {exc}"})
    return {
        "route": route, "theme": theme,
        "axe_incomplete_noncontrast": {v["id"]: len(v["nodes"]) for v in res["incomplete"] if v["id"] != "color-contrast"},
        "violations": {v["id"]: len(v["nodes"]) for v in res["violations"]},
        "nodes": rows,
        "refusal_probes": probes,
        "labels_without_role": json.loads(labels_raw),
    }


def run(routes, themes, base_override=None, repo=None, extra_probes=None):
    repo = repo or os.path.dirname(HERE)
    port = H.free_port()
    srv = None
    if base_override:
        base = base_override.rstrip("/")
    else:
        srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                               cwd=repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}"
    prof = tempfile.mkdtemp(prefix="contrast-chrome-")
    cport = H.free_port()
    chrome = subprocess.Popen([H.find_chrome(), "--headless=new", f"--remote-debugging-port={cport}",
                               f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check",
                               "--disable-gpu", "--disable-extensions", "--hide-scrollbars",
                               "--window-size=1440,900", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pages = []
    try:
        ver = json.loads(H.wait_http(f"http://127.0.0.1:{cport}/json/version", what="chrome"))
        cdp = H.CDP(ver["webSocketDebuggerUrl"])
        axe_path = H.find_axe()
        axe_src = open(axe_path, encoding="utf-8").read()
        import hashlib
        axe_sha = hashlib.sha256(axe_src.encode()).hexdigest()
        for route in routes:
            for theme in themes:
                tid = cdp.send("Target.createTarget", {"url": "about:blank"})["targetId"]
                sess = cdp.send("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
                try:
                    cdp.send("Page.enable", {}, session=sess)
                    cdp.send("Runtime.enable", {}, session=sess)
                    cdp.send("Emulation.setDeviceMetricsOverride",
                             {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False},
                             session=sess)
                    cdp.send("Page.navigate", {"url": base + route}, session=sess)
                    t0 = time.time()
                    while time.time() - t0 < (40 if base_override else 25):
                        evs = cdp.drain(0.2)
                        if any(e.get("method") == "Page.loadEventFired" for e in evs):
                            break
                    time.sleep(0.5)
                    pages.append(audit_page(cdp, sess, route, axe_src, theme, extra_probes))
                finally:
                    try:
                        cdp.send("Target.closeTarget", {"targetId": tid})
                    except Exception:
                        pass
        cdp.close()
        meta = {"axe": axe_path, "axe_sha256": axe_sha, "base": base, "viewport": "1440x900",
                "wcag_tags": H.WCAG_TAGS}
    finally:
        chrome.terminate()
        if srv:
            srv.terminate()
        shutil.rmtree(prof, ignore_errors=True)
    return {"generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "meta": meta, "pages": pages}


def summarise(doc):
    fails, unresolved, passes, labelled = [], [], 0, []
    for p in doc["pages"]:
        for n in p["nodes"]:
            v = n["verdict"]
            if v == "pass":
                passes += 1
            elif v == "fail":
                fails.append({**n, "route": p["route"], "theme": p["theme"]})
            else:
                unresolved.append({**n, "route": p["route"], "theme": p["theme"]})
        if p["labels_without_role"]:
            labelled.append({"route": p["route"], "theme": p["theme"], "nodes": p["labels_without_role"]})
    return passes, fails, unresolved, labelled


def report(doc, verbose=True):
    passes, fails, unresolved, labelled = summarise(doc)
    print(f"generated {doc['generated']}  base {doc['meta']['base']}  axe sha {doc['meta']['axe_sha256'][:12]}")
    for p in doc["pages"]:
        row = [f"{p['route']:<15} {p['theme']:<5} resolved_pass={sum(1 for n in p['nodes'] if n['verdict']=='pass'):2d}"
               f" fail={sum(1 for n in p['nodes'] if n['verdict']=='fail'):2d}"
               f" unresolved={sum(1 for n in p['nodes'] if n['verdict']=='unresolved'):2d}"
               f" | violations={p['violations'] or '{}'}"
               f" noncontrast_incomplete={p['axe_incomplete_noncontrast'] or '{}'}"
               f" labels_without_role={len(p['labels_without_role'])}"]
        print("  " + "".join(row))
    print(f"TOTAL resolved_pass={passes} fail={len(fails)} unresolved={len(unresolved)} "
          f"labels_without_role_rows={len(labelled)}")
    for f in fails:
        print(f"  FAIL {f['route']} [{f['theme']}] {f['target']} min={f['min_ratio']} need={f['need']} "
              f"below={f['below_need']}/{f['glyph_pixels']}px bg={f['worst_bg']['rgb'] if f.get('worst_bg') else '?'}"
              f"\n       {f['html'][:130]}")
    for u in unresolved:
        print(f"  UNRESOLVED {u['route']} [{u['theme']}] {u['target']} :: {u.get('reason')}")
    for l in labelled:
        for n in l["nodes"]:
            print(f"  LABEL-NO-ROLE {l['route']} [{l['theme']}] <{n['tag']} class=\"{n['cls']}\"> "
                  f"aria-label=\"{n['label']}\"")
    return len(fails), len(unresolved), labelled


SELFTEST_PAGE = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>contrast fixture</title>
<style>
 body{margin:0;font:16px/1.4 system-ui;background:#fff}
 section{padding:24px;width:520px}
 #pass-gradient{background:linear-gradient(180deg,#0b0f12,#22303a);color:#ffffff;font-size:20px}
 #pass-borderline{background:linear-gradient(#ffffff,#ffffff);color:#767676}   /* 4.54:1 — must NOT be refused */
 #fail-gradient{background:linear-gradient(180deg,#ffffff,#f2f2f2);color:#8a8a8a} /* 3.45:1 */
 #fail-large{background:linear-gradient(180deg,#ffffff,#fafafa);color:#a5a5a5;font-size:26px} /* 2.4:1 < 3.0 */
 #hidden{display:none;color:#eeeeee;background:#ffffff}
</style></head><body>
<section><p id="pass-gradient">Contraste élevé sur dégradé sombre.</p></section>
<section><p id="pass-borderline">Cas limite 4,54 pour 1 — ne doit pas être refusé.</p></section>
<section><p id="fail-gradient">Texte gris sur dégradé clair, sous 4,5 pour 1.</p></section>
<section><p id="fail-large">Grand texte sous le seuil de 3 pour 1.</p></section>
<section><p id="hidden">Jamais rendu.</p></section>
</body></html>"""


def selftest():
    tmpd = tempfile.mkdtemp(prefix="contrast-selftest-")
    with open(os.path.join(tmpd, "fixture.html"), "w", encoding="utf-8") as fh:
        fh.write(SELFTEST_PAGE)
    # `#hidden` is display:none, so axe never reports it at all — which is why
    # the refusal path is exercised directly: a resolver that cannot paint a
    # node must REFUSE it, never pass it.
    doc = run(["/fixture.html"], ["light"], repo=tmpd, extra_probes=["#hidden"])
    passes, fails, unresolved, labelled = summarise(doc)
    by_target = {}
    for p in doc["pages"]:
        for n in p["nodes"] + p.get("refusal_probes", []):
            key = str(n["target"])
            by_target.setdefault(key, n)
    def verdict(fragment, want):
        hits = [n for k, n in by_target.items() if fragment in k]
        if not hits:
            return f"{fragment}: NOT-FOUND (axe did not leave it undetermined) -> FAIL"
        got = hits[0]["verdict"]
        return f"{fragment}: {got} (want {want}) -> {'PASS' if got == want else 'FAIL'}"
    lines = [
        verdict("pass-gradient", "pass"),
        verdict("pass-borderline", "pass"),
        verdict("fail-gradient", "fail"),
        verdict("fail-large", "fail"),
        verdict("hidden", "unresolved"),
    ]
    ok = all(l.endswith("-> PASS") for l in lines)
    print("selftest fixture:", tmpd)
    for l in lines:
        print("  " + l)
    print(f"  totals: pass={passes} fail={len(fails)} unresolved={len(unresolved)}")
    print("SELFTEST " + ("PASS" if ok else "FAIL"))
    shutil.rmtree(tmpd, ignore_errors=True)
    return 0 if ok else 3


DEFAULT_ROUTES = ["/", "/en/", "/services/", "/en/services/", "/leads/", "/en/leads/", "/data/", "/en/data/"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--routes", nargs="*", default=DEFAULT_ROUTES)
    ap.add_argument("--themes", nargs="*", default=["light", "dark"], choices=["light", "dark"])
    ap.add_argument("--out", default="")
    ap.add_argument("--live", action="store_true", help="measure https://olcontrol.com instead of the working tree")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        sys.exit(selftest())
    doc = run(args.routes, args.themes, base_override="https://olcontrol.com" if args.live else None)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=1)
    nfail, nunres, labelled = report(doc)
    bad = nfail + nunres + len(labelled)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
