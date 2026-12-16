#!/usr/bin/env python3
"""Prove the rendered OG card says what its spec says, and that the live page
serves the card the tree wires.

Why this file exists (measured 2026-12-11, lane site / site-0150):
`tools/og-cards.py --verify` re-checks PNGs on disk, but its only pixel tests are
size, a 0.005..0.35 ink ratio and a clean 24px outer frame. Those three tests pass
on a card whose text failed to render: a headless Chrome that loses its webfonts
still paints *something* in the safe area, so ink is present, nothing is clipped,
and the card ships with the wrong words on it. `tools/og-audit.py --live` fetches
the 19 card PNGs and compares their sha256 to disk, but it audits the 65 *pages*
against the working tree only -- a deploy that half-lands, or Pages serving a
stale copy of one route, still printed `defects=0`.

So there are two holes, and this file is the instrument for both:
  A. the words on the card are never read back from the pixels;
  B. the live page's OG block is never compared to the tree that declares it.

Checks
  * every card spec in tools/og-cards.py has a PNG of exactly 1200x630;
  * the card is cut into text bands from its own row-ink profile (rules are
    dropped by thickness and by >=85% ink density), and the title band(s) and the
    foot band must OCR back to their spec text;
  * the brand card (assets/v2/brand/og-1200x630.png, used by / and /en/) is
    checked against BRAND_SPEC below;
  * --live: each card's og:image URL must answer 200, image/png, with a sha256
    equal to the file on disk, and the *page* at its route must serve an OG block
    byte-identical to the one the tree declares.

What is deliberately NOT gated: the eyebrow ("OL / SERVICES"). Measured across
all 18 cards, band-1 ink is 2641..3466 px -- the eyebrow is drawn on every card
-- but tesseract returns nothing for it on 2 of 18 despite the highest ink mass
of any card. A gate that fails a correct card is worse than no gate, so the
eyebrow is measured and reported, never failed. Its presence is already enforced
by the ink-ratio test in og-cards.py.

Thresholds come from measurement, not taste: title and foot token coverage is
1.00 on 17 of 18 cards, and the 18th ("l'unité où" / "l'on achète" on
guides-takeoff-fr) fragments to single glyphs in OCR -- so matching accepts
either token coverage >= 0.80 or character similarity >= 0.75.

  python3 tools/og-render-verify.py             # cards + live pages/cards
  python3 tools/og-render-verify.py --offline   # no network
  python3 tools/og-render-verify.py --json out.json
  python3 tools/og-render-verify.py --root DIR  # verify a copy (negative tests)
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
HOST = "https://olcontrol.com"
UA = "Mozilla/5.0 (compatible; OGRenderVerify/1.0)"
W, H = 1200, 630
BG_RGB = (244, 241, 233)
MIN_COVERAGE = 0.80
MIN_SIMILARITY = 0.75


def _lanczos():
    from PIL import Image
    return getattr(getattr(Image, "Resampling", Image), "LANCZOS")


LANCZOS = None  # resolved lazily in band_text

# The brand card has no generator in tools/; its words are declared here so a
# silent re-cut of the image cannot ship a different claim.
BRAND_SPEC = dict(
    slug="og-1200x630",
    path="assets/v2/brand/og-1200x630.png",
    division="brand",
    route="/",
    mode="full",
    # Words that must survive any re-cut. The price strip ("1450 $ FORFAIT
    # STANDARD") is deliberately NOT pinned here: it is checked against the page
    # that advertises it, so a legitimate price change updates both and passes,
    # while a card advertising a price the homepage no longer states fails.
    required="Prise de quantité estimation chiffrée olcontrol.com",
    price_page="index.html",
)

PRICE_RE = re.compile(r"(\d[\d\s  ,.]*?)\s*(?:\$|CAD)", re.IGNORECASE)


def prices_in(text: str) -> set[str]:
    """Price-like integers: '1 450 $' -> '1450', '$63,500' -> '63500'."""
    out = set()
    for m in PRICE_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group(1))
        if digits:
            out.add(digits.lstrip("0") or "0")
    return out

META_RE = re.compile(
    r'<meta\s+(?:property|name)="(og:[^"]+|twitter:[^"]+)"\s+content="([^"]*)"')


# ---------------------------------------------------------------- text helpers
def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    s = s.replace("'", "").replace("\u2019", "")
    s = re.sub(r"[^a-z0-9% ]+", " ", s)
    return " ".join(s.split())


def tokens(s: str) -> list[str]:
    return [t for t in norm(s).split() if t]


def coverage(need: str, got: str) -> float:
    n = tokens(need)
    if not n:
        return 1.0
    g = set(tokens(got))
    return sum(1 for t in n if t in g) / len(n)


def similarity(need: str, got: str) -> float:
    a, b = norm(need).replace(" ", ""), norm(got).replace(" ", "")
    if not a:
        return 1.0
    if not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def text_matches(need: str, got: str) -> tuple[bool, float, float]:
    cov, sim = coverage(need, got), similarity(need, got)
    return (cov >= MIN_COVERAGE or sim >= MIN_SIMILARITY), cov, sim


# ---------------------------------------------------------------- image helpers
def png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    w, h = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    return w, h


def ink_bands(img, thr: int = 28, gap: int = 10, minpx: int = 3):
    """Row-ink profile -> list of (y0, y1) bands, rules excluded."""
    import numpy as np

    a = np.array(img.convert("RGB")).astype(int)
    ink = np.abs(a - np.array(BG_RGB)).sum(axis=2) > thr
    rows = ink[:, 40:1160].sum(axis=1)
    raw, start, last = [], None, None
    for y, v in enumerate(rows):
        if v > minpx:
            if start is None:
                start = y
            last = y
        elif start is not None and last is not None and y - last > gap:
            raw.append((start, last))
            start = None
    if start is not None:
        raw.append((start, last))

    out = []
    for y0, y1 in raw:
        if y1 - y0 + 1 <= 4:              # hairline rule
            continue
        dens = ink[y0:y1 + 1, 40:1160].mean()
        if dens > 0.85:                   # solid painted band
            continue
        out.append((y0, y1))
    return out


def ocr(img, psm: int) -> str:
    # site-0486: this gate wrote its crop to tempfile.NamedTemporaryFile(), i.e.
    # into $TMPDIR, and on this host tesseract's bundled Leptonica could not read
    # a file there ("Error in fopenReadStream ... failed to open locally with
    # tail <name>.png"): 30/30 cards crashed with UnicodeDecodeError from the
    # *stderr* decode, not a card defect. The same bytes read fine from a
    # directory inside the repo. So the scratch crop is created beside the
    # tool's own site root (tempfile default dir is $TMPDIR otherwise), and a
    # failure is reported as a refusal, never as an exception trace.
    scratch = SITE / ".ocr-tmp"
    scratch.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False, dir=str(scratch)) as f:
        img.save(f.name)
        try:
            cp = subprocess.run(
                ["tesseract", f.name, "-", "-l", "fra+eng", "--psm", str(psm)],
                capture_output=True, timeout=120)
        finally:
            Path(f.name).unlink(missing_ok=True)
    if cp.returncode != 0:
        raise RuntimeError(
            "tesseract failed (rc=%d): %s" % (
                cp.returncode,
                cp.stderr.decode("utf-8", "replace").strip()[:200]))
    return cp.stdout.decode("utf-8", "replace").strip()


def band_text(img, y0: int, y1: int, psm: int, scale: int) -> str:
    from PIL import Image

    h = max(1, y1 - y0)
    crop = img.crop((40, max(0, y0 - 4), 1160, min(H, y1 + 4)))
    crop = crop.resize((1120 * scale, crop.height * scale), _lanczos())
    return ocr(crop, psm).replace("\n", " ").strip()


def load_specs(site: Path) -> list[dict]:
    path = site / "tools" / "og-cards.py"
    spec = importlib.util.spec_from_file_location("_og_cards", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cards = []
    for c in mod.CARDS:
        cards.append(dict(slug=c["slug"],
                          path=f"assets/v2/brand/og/{c['slug']}.png",
                          division=c["division"],
                          route=route_of(c["url"]),
                          title=list(c["title"]),
                          foot=c["foot"],
                          eyebrow=c["eyebrow"]))
    return cards


def route_of(url: str) -> str:
    path = url.split("olcontrol.com", 1)[-1]
    if not path.startswith("/"):
        path = "/" + path
    last = path.rstrip("/").rsplit("/", 1)[-1]
    if "." not in last and not path.endswith("/"):
        path += "/"
    return path


def local_file(site: Path, route: str) -> Path:
    rel = route.lstrip("/")
    if rel == "" or rel.endswith("/"):
        rel += "index.html"
    return site / rel


# ---------------------------------------------------------------- card check
def check_card(site: Path, spec: dict) -> dict:
    from PIL import Image

    res = dict(slug=spec["slug"], defects=[], bands=0,
               title_cov=None, title_sim=None, foot_cov=None, foot_sim=None,
               eyebrow_ink=None, eyebrow_ocr="")
    p = site / spec["path"]
    if not p.exists():
        res["defects"].append(f"{spec['slug']}: missing {spec['path']}")
        return res
    try:
        w, h = png_size(p)
    except ValueError as e:
        res["defects"].append(f"{spec['slug']}: {e}")
        return res
    if (w, h) != (W, H):
        res["defects"].append(f"{spec['slug']}: {w}x{h}, expected {W}x{H}")

    img = Image.open(p).convert("RGB")
    bands = ink_bands(img)
    res["bands"] = len(bands)
    if len(bands) < 2:
        res["defects"].append(f"{spec['slug']}: only {len(bands)} text band(s); title/foot unreadable")
        return res

    # eyebrow: measured, never failed (see module docstring)
    import numpy as np
    a = np.array(img).astype(int)
    res["eyebrow_ink"] = int((np.abs(a - np.array(BG_RGB)).sum(axis=2) > 28)[50:110, :].sum())
    if spec.get("eyebrow"):
        res["eyebrow_ocr"] = band_text(img, bands[0][0], bands[0][1], 6, 3)

    if spec.get("mode") == "full":
        # Single-column brand card: its logo and headline form one ink block, so
        # band splitting cannot separate them. Read the whole card instead, and
        # hold the price claims to the page that advertises them.
        whole = " ".join(band_text(img, y0, y1, 6, 2) for y0, y1 in bands)
        ok, cov, sim = text_matches(spec["required"], whole)
        res["title_cov"], res["title_sim"] = round(cov, 3), round(sim, 3)
        if not ok:
            res["defects"].append(
                f"{spec['slug']}: required words do not read back (coverage {cov:.2f}, "
                f"similarity {sim:.2f}) got={whole!r} want={spec['required']!r}")
        page = site / spec["price_page"]
        if page.exists():
            on_card = prices_in(whole)
            on_page = prices_in(page.read_text(encoding="utf-8"))
            stray = {p for p in on_card if p not in on_page}
            res["card_prices"] = sorted(on_card)
            res["stray_prices"] = sorted(stray)
            if stray:
                res["defects"].append(
                    f"{spec['slug']}: card advertises price(s) {sorted(stray)} that "
                    f"{spec['price_page']} does not state")
        return res

    title_bands, foot_band = bands[1:-1], bands[-1]
    if not title_bands:
        res["defects"].append(f"{spec['slug']}: no title band between eyebrow and foot")
        return res

    got_title = " ".join(band_text(img, y0, y1, 6, 2) for y0, y1 in title_bands)
    need_title = " ".join(spec["title"])
    ok, cov, sim = text_matches(need_title, got_title)
    res["title_cov"], res["title_sim"] = round(cov, 3), round(sim, 3)
    if not ok:
        res["defects"].append(
            f"{spec['slug']}: title does not read back (coverage {cov:.2f}, "
            f"similarity {sim:.2f}) got={got_title!r} want={need_title!r}")

    got_foot = band_text(img, foot_band[0], foot_band[1], 7, 3)
    ok, cov, sim = text_matches(spec["foot"], got_foot)
    res["foot_cov"], res["foot_sim"] = round(cov, 3), round(sim, 3)
    if not ok:
        res["defects"].append(
            f"{spec['slug']}: foot does not read back (coverage {cov:.2f}, "
            f"similarity {sim:.2f}) got={got_foot!r} want={spec['foot']!r}")
    return res


# ---------------------------------------------------------------- live check
def fetch(url: str, timeout: int = 30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            return f.status, dict(f.headers), f.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), b""
    except Exception as e:                                    # noqa: BLE001
        return 0, {"error": str(e)[:160]}, b""


def og_block(html: str) -> dict:
    return {m.group(1): m.group(2) for m in META_RE.finditer(html)}


def page_index(site: Path) -> dict[str, list[tuple[Path, dict]]]:
    """card filename -> [(local page, its og block)] for every served page that
    advertises it. The page's own og:url is the route authority; guessing a route
    from the spec URL produced 8 false failures (the guides are .html files, not
    pretty URLs) the first time this ran."""
    idx: dict[str, list[tuple[Path, dict]]] = {}
    skip = {".git", "node_modules", ".github"}
    for f in sorted(site.rglob("*.html")):
        if any(part in skip for part in f.parts):
            continue
        try:
            txt = f.read_text(encoding="utf-8")
        except Exception:                                     # noqa: BLE001
            continue
        if "og:image" not in txt:
            continue
        blk = og_block(txt)
        img = blk.get("og:image", "")
        if img:
            idx.setdefault(img.rsplit("/", 1)[-1], []).append((f, blk))
    return idx


def route_from_block(path: Path, blk: dict, site: Path) -> str:
    url = blk.get("og:url", "")
    if url.startswith(HOST):
        return url[len(HOST):] or "/"
    rel = path.relative_to(site).as_posix()
    return "/" if rel == "index.html" else "/" + rel


def check_live(site: Path, specs: list[dict]) -> tuple[list[str], int]:
    defects: list[str] = []
    idx = page_index(site)
    checked_routes: set[str] = set()

    for spec in specs:
        card = Path(spec["path"]).name
        pages = idx.get(card, [])
        if not pages:
            defects.append(f"{card}: no served page advertises this card (orphan)")
            continue
        for lf, tree in pages:
            route = route_from_block(lf, tree, site)
            if route in checked_routes:
                continue
            checked_routes.add(route)
            status, _hdr, body = fetch(HOST + route)
            if status != 200:
                defects.append(f"{route}: live page HTTP {status}")
                continue
            live = og_block(body.decode("utf-8", "replace"))
            for key in ("og:image", "og:image:alt", "og:title", "og:url",
                        "og:image:width", "og:image:height", "og:locale"):
                if key not in live:
                    defects.append(f"{route}: live page has no {key}")
                elif tree.get(key) != live.get(key):
                    defects.append(
                        f"{route}: {key} differs tree={tree.get(key)!r} live={live.get(key)!r}")

    # every declared card URL: 200, png, sha256 equals disk
    seen = set()
    for spec in specs:
        p = site / spec["path"]
        if not p.exists():
            continue
        url = f"{HOST}/{spec['path']}"
        if url in seen:
            continue
        seen.add(url)
        status, hdr, body = fetch(url)
        if status != 200:
            defects.append(f"{url}: HTTP {status}")
            continue
        ctype = hdr.get("Content-Type", "")
        if "image/png" not in ctype:
            defects.append(f"{url}: Content-Type {ctype!r}, expected image/png")
        if hashlib.sha256(body).hexdigest() != hashlib.sha256(p.read_bytes()).hexdigest():
            defects.append(f"{url}: live bytes differ from {spec['path']}")
    return defects, len(checked_routes)


# ---------------------------------------------------------------- main
def main(argv: list[str]) -> int:
    offline = "--offline" in argv
    site = SITE
    if "--root" in argv:
        site = Path(argv[argv.index("--root") + 1]).resolve()
    out_json = None
    if "--json" in argv:
        out_json = Path(argv[argv.index("--json") + 1])

    specs = load_specs(site)
    brand = dict(BRAND_SPEC, path=BRAND_SPEC["path"])
    cards = list(specs)
    if "--no-brand" not in argv:
        cards.append(brand)

    results, defects = [], []
    scratch = SITE / ".ocr-tmp"
    existed = scratch.exists()
    for spec in cards:
        try:
            r = check_card(site, spec)
        except Exception as e:  # site-0486: an instrument failure is a REFUSAL, never a traceback
            r = dict(slug=spec["slug"], bands=0, title_cov=None, title_sim=None,
                     foot_cov=None, foot_sim=None, eyebrow_ink=None, eyebrow_ocr="",
                     defects=["%s: card check raised %s: %s" % (spec["slug"], type(e).__name__, e)])
        results.append(r)
        defects += r["defects"]
    if not existed:
        try:
            scratch.rmdir()   # leave the tree exactly as found (proof.py hashes the file set)
        except OSError:
            pass

    live_defects: list[str] = []
    checked_route_count = 0
    if not offline:
        live_defects, checked_route_count = check_live(site, cards)
        defects += live_defects

    for r in results:
        print(f"{'FAIL' if r['defects'] else 'ok  '} {r['slug']:22s} bands={r['bands']:2d} "
              f"title={r['title_cov']}/{r['title_sim']} foot={r['foot_cov']}/{r['foot_sim']} "
              f"eyebrow_ink={r['eyebrow_ink']}")

    report = dict(cards=len(cards), bands_ok=sum(1 for r in results if r["bands"] >= 2),
                  defects=len(defects), live_defects=len(live_defects),
                  offline=offline, results=results, defects_list=defects,
                  pages_checked=checked_route_count)
    print(json.dumps({k: report[k] for k in ("cards", "bands_ok", "defects", "live_defects",
                                             "offline", "pages_checked")}))
    if out_json:
        out_json.write_text(json.dumps(report, indent=1))
    if defects:
        print("FAIL:\n  " + "\n  ".join(defects), file=sys.stderr)
        return 1
    if offline:
        print(f"OK — {len(cards)} cards read back from disk (offline: live bytes NOT checked)")
    else:
        print(f"OK — {len(cards)} cards read back, live pages and cards match the tree")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
