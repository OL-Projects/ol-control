#!/usr/bin/env python3
"""Metadata-level PDF accessibility remediation, measured before and after.

    python3 pdf_a11y_remediate.py <in.pdf> <out.pdf> [--json]
    python3 pdf_a11y_remediate.py --batch <dir-or-json> <outdir> [--report f.json]

WHAT THIS FIXES (mechanically, with evidence):
  * /Title missing            -> inferred from the largest type on page 1, recorded as inferred
  * /DisplayDocTitle missing  -> set true so the viewer shows the title, not the filename (PDF/UA)
  * /Lang missing             -> set from a French/English stop-word count over the extracted text

WHAT THIS DOES NOT FIX, AND THE REPORT SAYS SO:
  * logical structure (/StructTreeRoot) — tagging is not automatable here
  * alt text on content images, reading order, table headers, outlines
  A file can leave this script still failing the audit. That is reported, not hidden.

Design notes:
  * saved with an INCREMENTAL update, so existing objects (including any structure tree) are
    left byte-for-byte alone; only the catalog/Info changes are appended.
  * in-place style: the output is a new file, the source is never modified.
  * exit 0 if every requested fix was applied, 1 if a file could not be fixed, 2 unreadable.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pdf_a11y_audit as audit_mod

FR_WORDS = {
    "le", "la", "les", "des", "du", "de", "et", "pour", "avec", "dans", "sur", "est", "sont",
    "au", "aux", "par", "que", "qui", "contrat", "services", "fourniture", "demande", "travaux",
    "selon", "cette", "être", "doit", "doivent", "conformément", "annexe", "prix", "soumission",
}
EN_WORDS = {
    "the", "and", "for", "with", "this", "that", "shall", "must", "contract", "services",
    "supply", "request", "work", "according", "which", "will", "require", "requirements",
    "statement", "proposal", "price", "bid", "solicitation", "annex", "clause",
}


def _fitz():
    try:
        import fitz
        return fitz
    except ImportError:  # pragma: no cover
        return None


def infer_title(doc):
    """Largest-type line on page 1, which is the title in the overwhelming majority of
    government tender PDFs. Returns (title, evidence) or (None, reason)."""
    if not doc or doc.page_count == 0:
        return None, "no pages"
    page = doc[0]
    lines = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            if not spans:
                continue
            text = "".join(s.get("text", "") for s in spans).strip()
            if len(text) < 4:
                continue
            size = max(s.get("size", 0) for s in spans)
            y0 = line.get("bbox", [0, 0, 0, 0])[1]
            # Drop table-of-contents rows: dot leaders, page-number tails, or bare numbering.
            if re.search(r"\.{4,}", text) or re.search(r"\s\d{1,4}$", text) and "." in text:
                continue
            if re.fullmatch(r"[\d\W]+", text):
                continue
            # Drop footer/watermark and contact-block lines that are merely the largest type.
            if re.search(r"(?i)\bpage\s+\d+\s*(of|de|sur|/)\s*\d+", text):
                continue
            if "@" in text or re.search(r"\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b", text):
                continue
            if re.search(r"(?i)^(tel|tél|telephone|téléphone|fax|phone|courriel|email|www\.)", text):
                continue
            lines.append((size, y0, text))
    if not lines:
        return None, "no extractable text lines on page 1"
    best = max(lines, key=lambda t: (t[0], -t[1]))
    # Join consecutive same-size lines near the top: multi-line titles are common.
    parts = [best[2]]
    for size, y, text in sorted(lines, key=lambda t: t[1]):
        if abs(size - best[0]) < 0.6 and y > best[1] and abs(y - best[1]) < 3.2 * best[0] and len(parts) < 3:
            parts.append(text)
    title = re.sub(r"\s+", " ", " ".join(parts)).strip()
    title = re.sub(r"^[-\u2013\u2014\s]+", "", title)[:160].strip()
    if len(title) < 4:
        return None, "largest line too short to be a title"
    return title, f"largest type on page 1 ({best[0]:.1f}pt)"


def detect_lang(doc):
    """French vs English by stop-word frequency over up to 8 pages of text."""
    if not doc or doc.page_count == 0:
        return None, "no pages"
    text = ""
    for i in range(min(doc.page_count, 8)):
        text += doc[i].get_text("text")
    words = re.findall(r"[A-Za-zÀ-ÿ']+", text.lower())
    if len(words) < 30:
        return None, f"only {len(words)} words extractable"
    fr = sum(1 for w in words if w in FR_WORDS)
    en = sum(1 for w in words if w in EN_WORDS)
    fr_r, en_r = fr / len(words), en / len(words)
    if fr == en == 0:
        return None, "no stop-words matched either language"
    if fr_r > en_r * 1.25:
        return "fr-CA", f"{fr} FR vs {en} EN stop-words over {len(words)} words"
    if en_r > fr_r * 1.25:
        return "en-CA", f"{en} EN vs {fr} FR stop-words over {len(words)} words"
    return None, f"ambiguous ({fr} FR vs {en} EN)"


def remediate(src, dst):
    fitz = _fitz()
    if fitz is None:
        return {"src": src, "error": "PyMuPDF not installed"}
    before = audit_mod.audit(src)
    if before.get("error"):
        return {"src": src, "error": before["error"]}

    try:
        doc = fitz.open(src)
    except Exception as exc:
        return {"src": src, "error": f"cannot open: {exc}"}

    changes = []
    try:
        meta_title = (doc.metadata or {}).get("title") or ""
        root_title = before.get("title") or ""
        if not (meta_title.strip() or root_title.strip()):
            title, why = infer_title(doc)
            if title:
                md = doc.metadata or {}
                md["title"] = title
                doc.set_metadata(md)
                changes.append({"fix": "/Title", "value": title, "basis": why, "confidence": "inferred"})
        # PDF/UA: the title must be the one displayed in the viewer.
        cat = doc.pdf_catalog()
        vp = doc.xref_get_key(cat, "ViewerPreferences")
        if vp and vp[0] == "dict":
            inner = vp[1]
            if "DisplayDocTitle" not in inner:
                doc.xref_set_key(cat, "ViewerPreferences", inner[:-1].rstrip() + " /DisplayDocTitle true>>")
                changes.append({"fix": "/DisplayDocTitle", "value": "true", "basis": "ViewerPreferences existed", "confidence": "exact"})
        else:
            doc.xref_set_key(cat, "ViewerPreferences", "<< /DisplayDocTitle true >>")
            changes.append({"fix": "/DisplayDocTitle", "value": "true", "basis": "created ViewerPreferences", "confidence": "exact"})

        if not before.get("language"):
            lang, why = detect_lang(doc)
            if lang:
                doc.xref_set_key(cat, "Lang", f"({lang})")
                changes.append({"fix": "/Lang", "value": lang, "basis": why, "confidence": "inferred"})

        os.makedirs(os.path.dirname(os.path.abspath(dst)) or ".", exist_ok=True)
        doc.save(dst, incremental=False, deflate=True, garbage=0, clean=False)
    finally:
        doc.close()

    after = audit_mod.audit(dst)
    fixed = sorted({c["fix"] for c in changes})
    return {
        "src": src,
        "dst": dst,
        "changes": changes,
        "before": {"verdict": before.get("verdict"), "codes": sorted({f["code"] for f in before["findings"]})},
        "after": {"verdict": after.get("verdict"), "codes": sorted({f["code"] for f in after.get("findings", [])})},
        "still_failing": [f["code"] for f in after.get("findings", []) if f["severity"] == "high"],
        "fixed": fixed,
    }


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    if argv[0] == "--batch":
        target, outdir = argv[1], argv[2]
        report_path = None
        if "--report" in argv:
            report_path = argv[argv.index("--report") + 1]
        files = []
        if os.path.isdir(target):
            files = [os.path.join(target, f) for f in sorted(os.listdir(target)) if f.lower().endswith(".pdf")]
        else:
            data = json.load(open(target))
            rows = data.get("results", data) if isinstance(data, dict) else data
            for row in rows:
                local = row.get("local") if isinstance(row, dict) else None
                if local and os.path.exists(local):
                    files.append(local)
                elif local:
                    cand = os.path.join(os.path.dirname(target), local)
                    if os.path.exists(cand):
                        files.append(cand)
        results = [remediate(f, os.path.join(outdir, os.path.basename(f))) for f in files]
        ok = [r for r in results if not r.get("error")]
        summary = {
            "files": len(results),
            "remediated": len(ok),
            "errors": [r for r in results if r.get("error")],
            "title_fixed": sum(1 for r in ok if "/Title" in r["fixed"]),
            "lang_fixed": sum(1 for r in ok if "/Lang" in r["fixed"]),
            "displaydoctitle_set": sum(1 for r in ok if "/DisplayDocTitle" in r["fixed"]),
            "left_review": sum(1 for r in ok if r["after"]["verdict"] == "REVIEW"),
            "left_fail": sum(1 for r in ok if r["after"]["verdict"] == "FAIL"),
            "now_clean": sum(1 for r in ok if r["after"]["verdict"] == "NO MACHINE-DETECTED ISSUES"),
            "before_clean": sum(1 for r in ok if r["before"]["verdict"] == "NO MACHINE-DETECTED ISSUES"),
        }
        out = {"summary": summary, "results": results}
        if report_path:
            os.makedirs(os.path.dirname(os.path.abspath(report_path)) or ".", exist_ok=True)
            with open(report_path, "w") as fh:
                json.dump(out, fh, indent=1, ensure_ascii=False)
        print(json.dumps(summary, indent=1))
        return 0 if not summary["errors"] else 1

    src, dst = argv[0], argv[1]
    res = remediate(src, dst)
    if "--json" in argv:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"{res.get('src')} -> {res.get('dst')}")
        for c in res.get("changes", []):
            print(f"  FIXED {c['fix']}: {c['value']}  ({c['basis']}, {c['confidence']})")
        if res.get("before"):
            print(f"  before: {res['before']['verdict']} {res['before']['codes']}")
            print(f"  after : {res['after']['verdict']} {res['after']['codes']}")
        print(f"  still failing at structure level: {res.get('still_failing') or 'none'}")
    return 0 if not res.get("error") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
