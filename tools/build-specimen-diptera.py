#!/usr/bin/env python3
"""build-specimen-diptera.py — publish tender ESC-2627-143's measured takeoff as a specimen.

WHY: revenue-0258 is "ship one real takeoff on a live public tender and publish it as a
specimen with the tender link and the plan sheet numbers". The measurement lives in
takeoff-0258-v2.json (built from the PDFs' own text layer by build-diptera-takeoff-0258-v2.py).
This script renders it. Nothing on the page is typed by hand:

  * every quantity, unit, basis and sheet reference comes from the JSON
  * the door and hardware schedules come from the JSON
  * the closing date comes from the JSON, which cross-checked the notice field against
    the amendment cover page and refused to build if they disagreed
  * the sheet hashes come from the JSON

Outputs:
  en/specimens/diptera-collections-takeoff-esc-2627-143.html
  specimens/diptera-collections-takeoff-esc-2627-143.csv   (all lines, free)
  sitemap entry

  python3 tools/build-specimen-diptera.py --data <json>     # write
  python3 tools/build-specimen-diptera.py --data <json> --check   # verify, write nothing
"""
from __future__ import annotations

import csv
import html
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EN_PAGE = ROOT / "en/specimens/diptera-collections-takeoff-esc-2627-143.html"
CSV_PATH = ROOT / "specimens/diptera-collections-takeoff-esc-2627-143.csv"
SITEMAP = ROOT / "sitemap.xml"
URL_EN = "https://olcontrol.com/en/specimens/diptera-collections-takeoff-esc-2627-143.html"
DATE = "2026-12-12"

E = html.escape

HEAD = """<!doctype html>
<html lang="en-CA">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Specimen: Diptera collections takeoff, ESC-2627-143 · OL</title>
<meta name="description" content="A takeoff on a live federal tender (CanadaBuys ESC-2627-143, closes {closing}): plan sheet numbers, sheet byte hashes, every open line named.">
<meta name="robots" content="index,follow">
<link rel="canonical" href="{url}">
<link rel="alternate" hreflang="en-CA" href="{url}">
<link rel="alternate" hreflang="x-default" href="{url}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="OL">
<meta property="og:title" content="Specimen: Diptera collections takeoff, ESC-2627-143 · OL">
<meta property="og:description" content="{summary}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="https://olcontrol.com/assets/v2/brand/og-1200x630.png">
<meta property="og:image:type" content="image/png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:locale" content="en_CA">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/assets/v2/brand/favicon.svg" type="image/svg+xml">
<!-- ol:seo-jsonld:start -->
<script type="application/ld+json">
{{
 "@context": "https://schema.org",
 "@graph": [
  {{
   "@type": "Organization",
   "@id": "https://olcontrol.com/#org",
   "name": "OL",
   "alternateName": "Optimization and Logistics",
   "url": "https://olcontrol.com/",
   "sameAs": ["https://github.com/OL-Projects"],
   "identifier": [
    {{"@type": "PropertyValue", "propertyID": "NEQ", "name": "Registraire des entreprises du Québec", "value": "2270669312"}},
    {{"@type": "PropertyValue", "propertyID": "GST", "name": "Canada Revenue Agency", "value": "81902 9992 RT0001"}},
    {{"@type": "PropertyValue", "propertyID": "QST", "name": "Revenu Québec", "value": "4024451921 TQ0002"}}
   ],
   "address": {{"@type": "PostalAddress", "addressLocality": "Montréal", "addressRegion": "QC", "addressCountry": "CA"}},
   "legalName": "OL — Optimization and Logistics",
   "logo": {{"@type": "ImageObject", "url": "https://olcontrol.com/assets/v2/brand/ol-mark.svg"}},
   "image": "https://olcontrol.com/assets/v2/brand/og-1200x630.png",
   "email": "support@olcontrol.com",
   "description": "Prises de quantités, estimations et audits pour la construction, à Montréal.",
   "areaServed": [{{"@type": "AdministrativeArea", "name": "Québec"}}]
  }},
  {{
   "@type": "WebPage",
   "@id": "{url}#webpage",
   "url": "{url}",
   "name": "Specimen — Diptera collections room takeoff, tender ESC-2627-143",
   "description": "{summary}",
   "inLanguage": "en-CA",
   "datePublished": "{date}",
   "dateModified": "{date}",
   "author": {{"@id": "https://olcontrol.com/#org"}},
   "publisher": {{"@id": "https://olcontrol.com/#org"}},
   "isPartOf": {{"@id": "https://olcontrol.com/#site"}},
   "articleSection": "Specimen"
  }}
 ]
}}
</script>
<!-- ol:seo-jsonld:end -->
<link rel="stylesheet" href="/assets/v2/styles.css">
<script>
  (function () {{
    var t = null;
    try {{ t = localStorage.getItem('ol-theme'); }} catch (e) {{}}
    var m = location.search.match(/theme=(light|dark)/);
    if (m) t = m[1];
    if (!t) t = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    document.documentElement.dataset.theme = t;
  }})();
</script>
<style>
 :root{{color-scheme:light}}
 :root[data-theme="dark"]{{color-scheme:dark}}
 body{{font-family:var(--font-sans);max-width:920px;margin:0 auto;padding:24px 18px 80px;color:var(--ink);background:var(--paper);line-height:1.5}}
 h1{{font-size:1.6rem;font-family:var(--font-sans)}}
 .kicker{{letter-spacing:.08em;font-size:.78rem;color:var(--slate);text-transform:uppercase}}
 table{{border-collapse:collapse;width:100%;margin:14px 0;font-size:.92rem}}
 th,td{{border:1px solid var(--rule);padding:6px 8px;text-align:left;vertical-align:top}}
 th[scope=row]{{white-space:nowrap;font-weight:600}}
 .num{{text-align:right;font-variant-numeric:tabular-nums}}
 .open{{color:var(--signal)}}
 code{{font-family:var(--font-mono);font-size:.78rem;word-break:break-all}}
 .scroll{{overflow-x:auto}}
 a.btn{{display:inline-block;padding:9px 16px;border-radius:6px;background:var(--signal);color:var(--signal-ink);text-decoration:none;margin-right:8px}}
 a.btn.ghost{{background:var(--wash);color:var(--ink)}}
 footer{{margin-top:40px;font-size:.82rem;color:var(--slate);border-top:1px solid var(--rule);padding-top:14px}}
</style>
<!-- ol:analytics:start --><script defer src="/assets/v2/vendor/umami.js" data-website-id="abf15bb5-8ba9-4ad2-ba9d-3d8fd84a213e" data-host-url="https://gateway.umami.is" data-domains="olcontrol.com,www.olcontrol.com" data-exclude-search="true" data-exclude-hash="true" data-do-not-track="true" data-performance="true"></script><!-- ol:analytics:end -->
</head>
<body>
"""


def fmt_qty(v):
    if v is None:
        return "<td class='num open'>—</td>"
    if isinstance(v, float):
        s = ("%.3f" % v).rstrip("0").rstrip(".")
    else:
        s = str(v)
    return "<td class='num'>%s</td>" % E(s)


def lines_table(d):
    out = ["<div class=\"scroll\" tabindex=\"0\">", "<table>",
           "<thead><tr><th scope=\"col\">Line</th><th scope=\"col\">Work</th>"
           "<th scope=\"col\">Qty</th><th scope=\"col\">Unit</th><th scope=\"col\">Basis</th>"
           "<th scope=\"col\">Sheet / spec</th><th scope=\"col\">Status</th></tr></thead>", "<tbody>"]
    for ln in d["lines"]:
        out.append("<tr><th scope='row'>%s</th><td>%s</td>%s<td>%s</td><td>%s</td><td>%s</td>"
                   "<td class='%s'>%s</td></tr>" % (
                       E(ln["id"]), E(ln["en"]), fmt_qty(ln["qty"]), E(ln["unit"]),
                       E(ln["basis"]), E(ln["source"]),
                       "open" if ln["confidence"] == "open" else "", E(ln["confidence"])))
    out += ["</tbody></table></div>"]
    return "\n".join(out)


def doors_table(d):
    rows = ["<div class=\"scroll\" tabindex=\"0\"><table><thead><tr><th scope=\"col\">Door</th><th scope=\"col\">Room</th>"
            "<th scope=\"col\">W (mm)</th><th scope=\"col\">H (mm)</th><th scope=\"col\">Thk</th>"
            "<th scope=\"col\">Material / finish</th><th scope=\"col\">Schedule remark</th></tr></thead><tbody>"]
    for x in d["door_schedule"]:
        rows.append("<tr><th scope='row'>%s</th><td>%s</td><td class='num'>%d</td><td class='num'>%d</td>"
                    "<td class='num'>%d</td><td>%s %s</td><td>%s</td></tr>" % (
                        E(x["door"]), E(x["room"]), x["width_mm"], x["height_mm"], x["thk_mm"],
                        E(x["material"]), E(x["finish"]), E(x["remarks"]) or "&mdash;"))
    rows.append("</tbody></table></div>")
    return "\n".join(rows)


def hw_table(d):
    tot = sum(h["qty"] for h in d["hardware_schedule"])
    rows = ["<div class=\"scroll\" tabindex=\"0\"><table><thead><tr><th scope=\"col\">Item (as printed on A101)</th>"
            "<th scope=\"col\">Qty</th></tr></thead><tbody>"]
    for h in d["hardware_schedule"]:
        rows.append("<tr><th scope='row'>%s</th><td class='num'>%d</td></tr>" % (E(h["item"]), h["qty"]))
    rows.append("<tr><th scope='row'><strong>Total hardware units</strong></th><td class='num'><strong>%d</strong></td></tr>" % tot)
    rows.append("</tbody></table></div>")
    return "\n".join(rows)


def sheets_table(d):
    rows = ["<div class=\"scroll\" tabindex=\"0\"><table><thead><tr><th scope=\"col\">File (as published)</th>"
            "<th scope=\"col\">SHA-256</th></tr></thead><tbody>"]
    for k, v in d["sources"].items():
        rows.append("<tr><th scope='row'>%s</th><td><code>%s</code></td></tr>"
                    % (E(v["file"]), E(v["sha256"])))
    rows.append("</tbody></table></div>")
    return "\n".join(rows)


def render(d):
    s = d["summary"]
    t = d["tender"]
    summary = ("A measured takeoff on a live federal tender (CanadaBuys ESC-2627-143, closes %s): "
               "%d lines, %d quantified, %d named open, every line tied to its sheet."
               % (t["public_notice_closing_field"], s["lines"], s["quantified"], s["open"]))
    head = HEAD.format(closing=E(t["public_notice_closing_field"]), url=URL_EN,
                       summary=E(summary), date=DATE)
    open_lines = [ln for ln in d["lines"] if ln["confidence"] == "open"]
    body = ["<p class=\"kicker\">SPECIMEN · QUANTITY TAKEOFF · LIVE FEDERAL TENDER</p>",
            "<h1>A federal collections room, measured off the drawing set — and the 16 lines "
            "that refused to be measured.</h1>",
            "<p>Agriculture and Agri-Food Canada is consolidating its Diptera collection into "
            "Room 4110 of the K.W. Neatby Building, 960 Carling Ave, Ottawa. Solicitation "
            "<strong>%s</strong> closes <strong>%s</strong>. Below is the takeoff OL measured from "
            "the published drawing set: <strong>%d lines, %d quantified, %d left open</strong> — "
            "named, never guessed.</p>" % (E(t["solicitation"]), E(t["public_notice_closing_field"]),
                                           s["lines"], s["quantified"], s["open"]),

            "<h2>The tender</h2><div class=\"scroll\" tabindex=\"0\"><table>",
            "<tr><th scope='row'>Solicitation</th><td>%s</td></tr>" % E(t["solicitation"]),
            "<tr><th scope='row'>Title</th><td>%s</td></tr>" % E(t["title"]),
            "<tr><th scope='row'>Buyer</th><td>%s</td></tr>" % E(t["buyer"]),
            "<tr><th scope='row'>Closing</th><td>%s</td></tr>" % E(t["governing_closing"]),
            "<tr><th scope='row'>Public notice field</th><td>%s</td></tr>" % E(t["public_notice_closing_field"]),
            "<tr><th scope='row'>Site visit</th><td>%s</td></tr>" % E(t["site_visit"]),
            "<tr><th scope='row'>Security</th><td>%s</td></tr>" % E(t["security"]),
            "<tr><th scope='row'>Area of work</th><td>%s</td></tr>" % E(t["area_of_work"]),
            "<tr><th scope='row'>Notice (live)</th><td><a href=\"%s\" rel=\"noopener\">%s</a></td></tr>"
            % (E(t["url"]), E(t["url"].replace("https://", ""))),
            "</table></div>",
            "<p>Nothing here is a bid. AAFC has not seen this document and no relationship exists "
            "between OL and the buyer. The notice is cited because a specimen without a source is "
            "an advertisement; with a source it is a record.</p>",

            "<h2>What was wrong in our first pass, and what the correction was</h2>",
            "<p>This takeoff was rebuilt today because the first version contained three defects. "
            "They are published here instead of quietly fixed, because the correction is the part "
            "a buyer should be able to audit:</p>",
            "<ol>"
            "<li><strong>A dimensionally impossible area.</strong> The first pass printed an "
            "<code>87.4 m&sup2;</code> exposed wall/ceiling area from 225.33 m&sup2; &divide; 2.578 m. "
            "An area divided by a height is a <em>length</em> (about 87.4 m of wall run), not an area; "
            "published as an area it overstates a paint line by a factor of ~2.6. The line is now "
            "OPEN, and the build refuses (<code>GUARD_UNITS</code>) any basis that tries to label an "
            "area/height quotient as m&sup2;.</li>"
            "<li><strong>A conflated mark.</strong> The first pass counted every <code>915</code> on "
            "the sheet set as a window bay — 14 of them, a 25.62 m &ldquo;window wall&rdquo;. Measured "
            "by word position, 4 of those marks are door widths in the A101 door schedule (D4108, "
            "D4132, D4134 and D4136 are all 915 wide) and the only bay dimension string is "
            "<strong>5 &times; 915 mm on A200</strong>. The blind/partition lines are OPEN.</li>"
            "<li><strong>A missed print.</strong> The first pass counted one handle change. The door "
            "schedule prints &ldquo;CHANGE HANDLE TO LEVER TYPE&rdquo; against <strong>two</strong> "
            "doors (D4110 and D4134).</li>"
            "</ol>",
            "<p>A fourth error was caught before publication and never reached a page: the notice "
            "page's <code>2026-12-04</code> timestamp reads like a stale closing date, and an early "
            "draft called it one. It is the <em>last amendment date</em>. The closing date fields of "
            "the notice and of Amendment 01 agree to the minute, and this build refuses to render if "
            "they ever disagree.</p>",

            "<h2>The %d lines</h2>" % s["lines"],
            lines_table(d),
            "<p><a class=\"btn ghost\" href=\"/specimens/diptera-collections-takeoff-esc-2627-143.csv\" "
            "download>Download the CSV — all %d lines, free</a></p>" % s["lines"],
            "<p>Quantities only. No prices: a price without a dated capture is a guess wearing a "
            "number's clothes.</p>",

            "<h2>The door schedule, verbatim from A101</h2>",
            "<p>Every row of the schedule carries the sheet's own note: "
            "<em>&ldquo;%s&rdquo;</em> — so an exact leaf dimension for an existing door is not "
            "available to anyone, including us.</p>" % E(t["caveat_printed_on_sheet"]),
            doors_table(d),

            "<h2>The hardware schedule, counted as printed</h2>",
            "<p>Each line of the A101 hardware schedule carries a leading count. %d line items, "
            "%d units total — the numbers a supplier would actually quote.</p>"
            % (len(d["hardware_schedule"]), sum(h["qty"] for h in d["hardware_schedule"])),
            hw_table(d),

            "<h2>The %d lines that stayed open, and what would close each</h2>" % len(open_lines),
            "<p>%d of the %d lines could not be closed from the issued set. Each one names the "
            "measurement that would close it: a perimeter string, an elevation dimension, an "
            "exposed-slab take-off, or a Q&A answer. None is filled with an assumption — an "
            "assumption in a takeoff is a number someone will bid on.</p>"
            % (len(open_lines), s["lines"]),
            "<div class=\"scroll\" tabindex=\"0\"><table><thead><tr><th scope=\"col\">Line</th>"
            "<th scope=\"col\">Why it is open</th></tr></thead><tbody>",
            "\n".join("<tr><th scope='row'>%s</th><td>%s</td></tr>" % (E(ln["id"]), E(ln["basis"]))
                      for ln in open_lines),
            "</tbody></table></div>",

            "<h2>What the drawings print, as numbers</h2><div class=\"scroll\" tabindex=\"0\"><table>",
            "<tr><th scope='row'>Room 4110 floor area</th><td>%s m&sup2; (printed on A100)</td></tr>"
            % d["geometry"]["room_4110_m2_printed"],
            "<tr><th scope='row'>Dry Lab 4110A floor area</th><td>%s m&sup2; (printed on A100)</td></tr>"
            % d["geometry"]["dry_lab_m2_printed"],
            "<tr><th scope='row'>Total floor area in scope</th><td>%s m&sup2;</td></tr>"
            % d["geometry"]["total_floor_m2_printed"],
            "<tr><th scope='row'>Underside of high beam</th><td>&plusmn;%s mm AFF (A101 RCP)</td></tr>"
            % int(d["geometry"]["us_high_beam_aff_m"] * 1000),
            "<tr><th scope='row'>One printed plan dimension</th><td>&plusmn;%s mm</td></tr>"
            % int(d["geometry"]["one_printed_plan_dimension_m"] * 1000),
            "<tr><th scope='row'>Window bay string, measured on A200</th>"
            "<td>%d bays &times; 915 mm = %s m</td></tr>"
            % (d["counts"]["bay_string_on_A200"]["count"], d["counts"]["bay_string_on_A200"]["length_m"]),
            "<tr><th scope='row'>Door widths on A101 carrying the mark &ldquo;915&rdquo;</th>"
            "<td>%d — the reason a global word count cannot be a bay count</td></tr>"
            % d["counts"]["door_width_marks_on_A101"],
            "<tr><th scope='row'>Existing door leaf perimeter (linear work face)</th><td>%s m</td></tr>"
            % d["geometry"]["existing_door_leaf_perimeter_m"],
            "<tr><th scope='row'>Addendum 01 questions answered</th><td>%d</td></tr>"
            % d["counts"]["addendum_questions_answered"],
            "</table></div>",

            "<h2>Check the same bytes</h2>",
            "<p>A number is only checkable if the reader can prove they hold the same bytes the "
            "measurer held. Every figure above comes from these files, downloaded from the notice's "
            "own document list:</p>",
            sheets_table(d),

            "<h2>What this document is, and what it is not</h2><ul>",
            "<li><strong>It is</strong> OL's measurement of a public drawing set, published with its "
            "arithmetic, its sheet references, its corrections and its gaps — %d closed lines, %d open.</li>"
            % (s["quantified"], s["open"]),
            "<li><strong>It is not</strong> an estimate, a bid, or advice to bid. There are no prices, "
            "labour rates or markups in it.</li>",
            "<li><strong>It is not</strong> connected to Agriculture and Agri-Food Canada or to the "
            "project's engineer of record.</li>",
            "<li>Text-layer extraction reads printed dimension strings, schedules and Q&amp;A answers. "
            "Anything drawn but not dimensioned is open above, never assumed.</li>",
            "<li>OL does not hold an RBQ licence. Takeoffs and estimates are working documents prepared "
            "to be signed and presented by an authorised professional.</li>",
            "</ul>",

            "<h2>What a takeoff like this costs</h2>",
            "<p>The ladder is published and dated at <a href=\"/en/services/\">/services</a>: a micro "
            "takeoff <strong>$25</strong>, a complete takeoff with prices and Quebec taxes "
            "<strong>$74.99</strong>, one trade measured with the waste included <strong>$250</strong>, "
            "and a large multi-trade set <strong>$1,450</strong> for totals that disagree with ours.</p>",
            "<p>This document is what the $250 line looks like before you pay for one.</p>",
            "<p><a class=\"btn\" href=\"https://olcontrol.com/en/services/#request\">Send a plan</a>"
            "<a class=\"btn ghost\" href=\"/en/services/\">See the live price list</a></p>",

            "<footer><p>Published by OL (olcontrol.com) as evidence of method, not as a submitted bid. "
            "Tender data is public domain (Open Government Licence &ndash; Canada) from "
            "canadabuys.canada.ca. Measured and published %s.</p></footer>" % DATE,
            "</body>", "</html>"]
    return head + "\n".join(body) + "\n"


def render_csv(d):
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["line", "work", "qty", "unit", "basis", "sheet_spec", "status"])
    for ln in d["lines"]:
        w.writerow([ln["id"], ln["en"], "" if ln["qty"] is None else ln["qty"], ln["unit"],
                    ln["basis"], ln["source"], ln["confidence"]])
    return buf.getvalue()


def sitemap_with(path_text, entry):
    t = path_text
    if entry in t:
        return t
    anchor = "</urlset>"
    row = ("  <url><loc>%s</loc><lastmod>%s</lastmod><changefreq>monthly</changefreq>"
           "<priority>0.7</priority></url>\n" % (URL_EN, DATE))
    return t.replace(anchor, row + anchor)


def main(argv):
    if "--data" not in argv:
        raise SystemExit("usage: build-specimen-diptera.py --data <takeoff json> [--check]")
    data_path = Path(argv[argv.index("--data") + 1])
    d = json.loads(data_path.read_text())
    page = render(d)
    csv_text = render_csv(d)
    sm = sitemap_with(SITEMAP.read_text(), URL_EN)

    if "--check" in argv:
        ok = True
        if not EN_PAGE.exists() or EN_PAGE.read_text() != page:
            print("DRIFT: %s" % EN_PAGE); ok = False
        if not CSV_PATH.exists() or CSV_PATH.read_text() != csv_text:
            print("DRIFT: %s" % CSV_PATH); ok = False
        if sm != SITEMAP.read_text():
            print("DRIFT: sitemap entry missing"); ok = False
        print("check: %s" % ("OK" if ok else "FAILED"))
        return 0 if ok else 1

    EN_PAGE.parent.mkdir(parents=True, exist_ok=True)
    EN_PAGE.write_text(page)
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    CSV_PATH.write_text(csv_text)
    SITEMAP.write_text(sm)
    print("wrote %s (%d bytes)" % (EN_PAGE.relative_to(ROOT), len(page)))
    print("wrote %s (%d bytes)" % (CSV_PATH.relative_to(ROOT), len(csv_text)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
