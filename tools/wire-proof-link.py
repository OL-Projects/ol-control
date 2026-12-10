#!/usr/bin/env python3
"""Put "Preuve" / "Proof" in the footer of every page that carries the shell.

A page nothing links to is a page a crawler and a reader both have to guess at.
The proof page is the one URL on this site whose whole value is being findable
from any page a buyer lands on, so it goes in the footer column that already
holds Statut/Status -- beside the other evidence link, not invented in the nav.

  python3 tools/wire-proof-link.py            # write
  python3 tools/wire-proof-link.py --check    # exit 1 if any page would change

Idempotent: a page that already links the proof page in its footer is left alone,
and a second run changes nothing.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".github", "tools", "assets", "data"}

PAIRS = {
    "fr": {"status": "/status.html", "status_label": "Statut",
           "proof": "/preuves.html", "label": "Preuve"},
    "en": {"status": "/en/status.html", "status_label": "Status",
           "proof": "/en/proof.html", "label": "Proof"},
}
PROOF_PAGES = {"/preuves.html", "/en/proof.html"}


def pages() -> list[Path]:
    out = []
    for p in sorted(SITE.rglob("*.html")):
        rel = p.relative_to(SITE)
        if rel.parts[0] in SKIP_DIRS:
            continue
        out.append(p)
    return out


def lang_of(text: str) -> str:
    m = re.search(r'<html[^>]*\blang="(en|fr)', text, re.I)
    return (m.group(1).lower() if m else "fr")


def url_of(path: Path) -> str:
    rel = path.relative_to(SITE).as_posix()
    if rel == "index.html":
        return "/"
    if rel.endswith("/index.html"):
        return "/" + rel[: -len("index.html")]
    return "/" + rel


def wire(text: str, lang: str, own: str) -> str | None:
    """Return the new text, or None when nothing should change."""
    spec = PAIRS[lang]
    if "<footer>" not in text:
        return None
    fstart = text.index("<footer>")
    fend = text.index("</footer>", fstart)
    footer = text[fstart:fend]
    if spec["proof"] in footer:
        return None

    anchor = re.search(r'<a href="' + re.escape(spec["status"]) +
                       r'"[^>]*>' + re.escape(spec["status_label"]) + r'</a>', footer)
    if anchor:
        m = re.search(r'\n(\s*)' + re.escape(anchor.group(0)), footer)
        indent = m.group(1) if m else "        "
        insert_at = fstart + anchor.end()
    else:
        # no status link in this footer: go after Contact, the last item of the
        # same column on the pages that ship a shorter footer
        contact = re.search(r'<a href="(?:/contact\.html|/en/contact\.html)"[^>]*>[^<]*</a>', footer)
        if not contact:
            return None
        indent = "        "
        insert_at = fstart + contact.end()

    cur = ' aria-current="page"' if own in PROOF_PAGES and own == spec["proof"] else ""
    new_link = f'\n{indent}<a href="{spec["proof"]}"{cur}>{spec["label"]}</a>'
    out = text[:insert_at] + new_link + text[insert_at:]

    # on the proof page itself the copied footer must not claim /status.html is current
    if own in PROOF_PAGES:
        out = out.replace(f'<a href="{spec["status"]}" aria-current="page">', f'<a href="{spec["status"]}">')
    return out


def main() -> int:
    check = "--check" in sys.argv
    changed, skipped = [], []
    for p in pages():
        text = p.read_text(encoding="utf-8")
        own = url_of(p)
        new = wire(text, lang_of(text), own)
        if new is None:
            skipped.append(own)
            continue
        if check:
            changed.append(own)
            continue
        p.write_text(new, encoding="utf-8")
        # read-back: the link must be in the bytes on disk
        back = p.read_text(encoding="utf-8")
        assert PAIRS[lang_of(back)]["proof"] in back[back.index("<footer>"):], f"{own}: link lost on write"
        changed.append(own)

    print(f"pages={len(pages())} {'would-change' if check else 'changed'}={len(changed)} unchanged={len(skipped)}")
    for c in changed:
        print(f"  {'WOULD ' if check else ''}wired {c}")
    return 1 if (check and changed) else 0


if __name__ == "__main__":
    sys.exit(main())
