#!/usr/bin/env python3
"""a11y-focus-pixels.py — prove a focus ring is PAINTED, not merely declared.

A CSS rule that sets `outline` is a claim. This is the check: screenshot the
field unfocused and focused at the same clip, then count pixels that match the
focus colour inside the ring band around the field. Declared-but-clipped
(grep-proof by `overflow: hidden` ancestors) shows up as focused == unfocused.

Reuses the CDP client from tools/a11y-audit.py so there is one browser harness.

Usage: tools/a11y-focus-pixels.py --route /services/ --selector "#nom" --theme light
"""
import argparse
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("a11yaudit", os.path.join(HERE, "a11y-audit.py"))
a11y = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a11y)

BAND = 6  # px around the field in which the ring must appear


def near(px, target, tol=26):
    return all(abs(px[i] - target[i]) <= tol for i in range(3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.path.dirname(HERE))
    ap.add_argument("--route", default="/services/")
    ap.add_argument("--selector", default="#nom")
    ap.add_argument("--theme", default="light", choices=["light", "dark"])
    ap.add_argument("--focus-color", default="")
    ap.add_argument("--outdir", default="")
    args = ap.parse_args()

    repo = os.path.abspath(args.repo)
    port = a11y.free_port()
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                           cwd=repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    prof = tempfile.mkdtemp(prefix="a11y-shot-")
    cdp_port = a11y.free_port()
    chrome = subprocess.Popen([
        a11y.find_chrome(), "--headless=new", f"--remote-debugging-port={cdp_port}",
        f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check",
        "--disable-gpu", "--hide-scrollbars", "--window-size=1440,900", "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    result = {"route": args.route, "selector": args.selector, "theme": args.theme}
    try:
        ver = json.loads(a11y.wait_http(f"http://127.0.0.1:{cdp_port}/json/version", what="chrome"))
        cdp = a11y.CDP(ver["webSocketDebuggerUrl"])
        tid = cdp.send("Target.createTarget", {"url": "about:blank"})["targetId"]
        sess = cdp.send("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
        cdp.send("Page.enable", {}, session=sess)
        cdp.send("Runtime.enable", {}, session=sess)
        cdp.send("Emulation.setDeviceMetricsOverride",
                 {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False}, session=sess)
        cdp.send("Page.navigate", {"url": f"http://127.0.0.1:{port}{args.route}"}, session=sess)
        t0 = time.time()
        while time.time() - t0 < 25:
            if any(e.get("method") == "Page.loadEventFired" for e in cdp.drain(0.2)):
                break
        time.sleep(0.8)
        cdp.send("Runtime.evaluate", {
            "expression": f"document.documentElement.setAttribute('data-theme','{args.theme}');'ok'",
            "returnByValue": True}, session=sess)
        time.sleep(0.2)

        geo_raw = cdp.send("Runtime.evaluate", {
            "expression": "(() => { const el=document.querySelector(%s); if(!el) return 'null';"
                          "el.scrollIntoView({block:'center'}); const r=el.getBoundingClientRect();"
                          "const cs=getComputedStyle(el);"
                          "return JSON.stringify({x:r.x,y:r.y,w:r.width,h:r.height,"
                          "focus: cs.getPropertyValue('--focus').trim(),"
                          "outline: cs.outlineStyle+' '+cs.outlineWidth}); })()"
                          % json.dumps(args.selector), "returnByValue": True}, session=sess)["result"]["value"]
        if geo_raw == "null":
            raise SystemExit(f"selector not found: {args.selector}")
        geo = json.loads(geo_raw)
        time.sleep(0.2)

        clip = {"x": max(0, geo["x"] - BAND - 2), "y": max(0, geo["y"] - BAND - 2),
                "width": geo["w"] + 2 * (BAND + 2), "height": geo["h"] + 2 * (BAND + 2), "scale": 1}

        def shot(tag):
            data = cdp.send("Page.captureScreenshot", {"format": "png", "clip": clip}, session=sess)["data"]
            raw = __import__("base64").b64decode(data)
            if args.outdir:
                os.makedirs(args.outdir, exist_ok=True)
                with open(os.path.join(args.outdir, f"focus-{tag}-{args.theme}.png"), "wb") as fh:
                    fh.write(raw)
            return Image.open(io.BytesIO(raw)).convert("RGB")

        before = shot("before")
        cdp.send("Runtime.evaluate", {"expression": "document.querySelector(%s).focus();'ok'"
                                      % json.dumps(args.selector), "returnByValue": True}, session=sess)
        time.sleep(0.4)
        after = shot("after")
        active = cdp.send("Runtime.evaluate", {
            "expression": "JSON.stringify({active:(document.activeElement&&document.activeElement.id)||'',"
                          "visible:document.activeElement?document.activeElement.matches(':focus-visible'):false,"
                          "outline:getComputedStyle(document.querySelector(%s)).outlineStyle+' '"
                          "+getComputedStyle(document.querySelector(%s)).outlineWidth})"
                          % (json.dumps(args.selector), json.dumps(args.selector)),
            "returnByValue": True}, session=sess)["result"]["value"]
        result["dom"] = json.loads(active)
        cdp.close()

        # focus colour: --focus from the DOM (hex) or an explicit override
        fc = args.focus_color or geo.get("focus") or "#c4512e"
        fc = fc.lstrip("#")
        target = tuple(int(fc[i:i + 2], 16) for i in (0, 2, 4))
        result["focus_color"] = "#" + fc

        b = list(before.getdata())
        a = list(after.getdata())
        result["pixels_changed"] = sum(1 for i in range(len(a)) if a[i] != b[i])
        result["ring_pixels_before"] = sum(1 for px in b if near(px, target))
        result["ring_pixels_after"] = sum(1 for px in a if near(px, target))
        result["clip"] = clip
        result["verdict"] = "PASS" if result["ring_pixels_after"] > 40 and \
            result["ring_pixels_after"] > result["ring_pixels_before"] * 2 else "FAIL"
        if not args.outdir:
            os.makedirs("/tmp/a11y-focus", exist_ok=True)
            for tag, img in (("before", before), ("after", after)):
                img.save(f"/tmp/a11y-focus/{tag}-{args.theme}.png")
            result["saved"] = f"/tmp/a11y-focus/*-{args.theme}.png"
    finally:
        chrome.terminate()
        srv.terminate()
        __import__("shutil").rmtree(prof, ignore_errors=True)
    print(json.dumps(result, indent=2))
    sys.exit(0 if result.get("verdict") == "PASS" else 1)


if __name__ == "__main__":
    main()
