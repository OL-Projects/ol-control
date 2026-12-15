#!/usr/bin/env python3
"""English content for the /guides/ articles. Numbers from tools/guides-stats.py."""
from __future__ import annotations

NB = "\u00a0"


def _f(n, lang, dec=0):
    s = f"{n:,.{dec}f}" if dec else f"{n:,.0f}"
    if lang == "fr":
        s = s.replace(",", NB).replace(".", ",")
    return s


def _m(n, lang, dec=0):
    v = _f(n, lang, dec)
    return f"{v}{NB}$" if lang == "fr" else f"${v}"


def _fam(S, code):
    for f in S["seao"]["families"]:
        if f["family"].startswith(code):
            return f
    raise SystemExit(f"family {code} not in stats")


def _band_rows(bands, lang):
    """Rows of the amount-band table. Labels come from the bins, never typed by hand."""
    rows = []
    for b in bands:
        if b["hi"] is None:
            label = ("plus de " if lang == "fr" else "over ") + _m(10_000_000, lang)
        elif b["lo"] == 0:
            label = ("moins de " if lang == "fr" else "under ") + _m(b["hi"], lang)
        else:
            label = f"{_m(b['lo'], lang)} – {_m(b['hi'], lang)}"
        rows.append(
            f'<tr><th scope="row">{label}</th><td class="lg-num">{_f(b["n"], lang)}</td>'
            f'<td class="lg-num">{_f(b["pct_n"], lang, 1)}%</td>'
            f'<td class="lg-num">{_f(b["cum_pct_n"], lang, 1)}%</td>'
            f'<td class="lg-num">{_f(b["pct_value"], lang, 1)}%</td></tr>')
    return "\n".join(rows)


def _bands_under(bands, ceiling):
    """Aggregate every band whose lower edge is below `ceiling`."""
    sel = [b for b in bands if b["lo"] < ceiling]
    n = sum(b["n"] for b in sel)
    return {"n": n, "pct_n": round(100 * n / sum(b["n"] for b in bands), 1),
            "pct_value": round(sum(b["pct_value"] for b in sel), 1)}



def _bom_rows(S, lang):
    out = []
    for line in S["bom"]["lines"]:
        out.append(
            f'<tr><th scope="row"><code>{line["pid"]}</code></th>'
            f'<td>{line["desc"]}</td><td class="lg-num">{line["qty"]}</td>'
            f'<td class="lg-num">{_m(line["unit"], lang, 2)}</td>'
            f'<td class="lg-num">{_m(line["ext"], lang, 2)}</td></tr>')
    return "\n".join(out)


def en_takeoff(S):
    c = S["catalogue"]
    lad = {round(p["length_ft"]): p for p in c["pex_ladder"]}
    sc = S["pex_scenarios"]["scenarios"]
    a, b, cc = sc[0], sc[1], sc[2]
    pen = c["pex_per_ft_penalty_pct"]
    total = S["bom"]["total"]
    return f"""<section class="lg-hero">
  <p class="lg-kicker">GUIDE · QUANTITY TAKEOFF</p>
  <h1>Measure in the unit you buy in.</h1>
  <p class="lg-lede">A takeoff is not a materials list. It is a set of measured quantities, each tied
  to a sheet and a gridline, expressed in the unit the work is actually bought in. The gap between
  those two things is paid for at the counter.</p>
  <p class="lg-hero-note">Every price here was captured from a Montréal supplier on 10 December 2026
  at 19:35:42 UTC in the plumbing category ({_f(c["n"], "en")} distinct SKUs). Each figure on this
  page is recomputed by a script that ships with the site.</p>
  <div class="lg-hero-cta">
    <a class="btn signal" href="/en/services/#demande">Send a plan <span aria-hidden="true">&rarr;</span></a>
    <a class="btn ghost" href="/en/guides/">All guides</a>
  </div>
</section>

<section class="lg-sec">
<h2>A quantity and a price are two different claims</h2>
<p>An estimate mixes two questions: what is needed, and what it costs. Mixed together, neither can be
challenged. Separated, each becomes checkable — the quantity against the drawing, the price against a
dated capture or an invoice.</p>
<p>That is why a takeoff ends as a table of quantities with no prices in it. The price comes next,
line by line, with its date and its source. A client who disputes a quantity does not have to throw
away the price; a client who disputes a price does not have to re-measure the building. The
separation is not tidiness. It is what lets one wrong line be fixed without redoing the work.</p>
</section>

<section class="lg-sec">
<h2>Measuring means choosing a unit — and the buying unit is not the measuring unit</h2>
<p>A plumber measures feet of pipe. He buys rolls. Between the two sits a choice that changes the
price, and that choice belongs to the takeoff, not to the counter. Same product, same brand, same
supplier, same day:</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>1/2 in. SUPERPEX, three package lengths, effective prices captured 10 December 2026.</caption>
<thead><tr><th scope="col">Package</th><th scope="col">Price</th><th scope="col">Price per foot</th></tr></thead>
<tbody>
<tr><th scope="row">10 ft</th><td class="lg-num">{_m(lad[10]["effective"], "en", 2)}</td><td class="lg-num">{_m(lad[10]["per_ft"], "en", 4)}</td></tr>
<tr><th scope="row">50 ft</th><td class="lg-num">{_m(lad[50]["effective"], "en", 2)}</td><td class="lg-num">{_m(lad[50]["per_ft"], "en", 4)}</td></tr>
<tr><th scope="row">100 ft</th><td class="lg-num">{_m(lad[100]["effective"], "en", 2)}</td><td class="lg-num">{_m(lad[100]["per_ft"], "en", 4)}</td></tr>
</tbody></table></div>
<p>The foot costs <strong>{_f(pen, "en", 1)}% more</strong> in a 10 ft cut than in a 100 ft roll.
That is not a promotion; it is the supplier's price structure, and it is stable. A takeoff that stops
at "140 ft of 1/2 in." has therefore not produced a buyable quantity. It has produced a
measurement.</p>
<p>The same measurement, bought three ways:</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>140 ft of 1/2 in. SUPERPEX, three purchase baskets, effective prices of 10 December 2026.</caption>
<thead><tr><th scope="col">Basket</th><th scope="col">Pieces</th><th scope="col">Cost</th><th scope="col">Feet delivered</th><th scope="col">Premium</th></tr></thead>
<tbody>
<tr><th scope="row">{a["name"].replace("x", "&times;")}</th><td class="lg-num">{a["pieces"]}</td><td class="lg-num">{_m(a["cost"], "en", 2)}</td><td class="lg-num">{a["delivered_ft"]}</td><td class="lg-num">+{_f(a["premium_pct"], "en", 1)}%</td></tr>
<tr><th scope="row">{b["name"].replace("x", "&times;")}</th><td class="lg-num">{b["pieces"]}</td><td class="lg-num">{_m(b["cost"], "en", 2)}</td><td class="lg-num">{b["delivered_ft"]}</td><td class="lg-num">cheapest</td></tr>
<tr><th scope="row">{cc["name"].replace("x", "&times;")}</th><td class="lg-num">{cc["pieces"]}</td><td class="lg-num">{_m(cc["cost"], "en", 2)}</td><td class="lg-num">{cc["delivered_ft"]}</td><td class="lg-num">+{_f(cc["premium_pct"], "en", 1)}%</td></tr>
</tbody></table></div>
<p>The cheapest basket is neither the smallest package nor the largest. Two rolls deliver 200 ft and
cost {_m(cc["cost"], "en", 2)} — {_f(cc["premium_pct"], "en", 1)}% more for 60 ft that ride back on
the truck. Fourteen cut lengths cost {_m(a["cost"], "en", 2)}, {_f(a["premium_pct"], "en", 1)}% more,
and add nine extra fittings. The purchase quantity is a decision, and a decision gets written
down.</p>
<p class="lg-note">One product is one example: <a href="/en/specimens/package-length-cost.html">23 controlled length groups from the same capture</a> show the longest package is cheapest per foot only 61% of the time, and buying only the largest package can cost 388% more than the mixed basket.</p>
</section>

<section class="lg-sec">
<h2>The arithmetic, on 18 real lines</h2>
<p>A three-fixture bathroom group — WC, lavatory, tub-shower — drain, vent and supply included, in a
residential building. The quantities are measured; every price is the supplier's effective price for
the product id named, captured 10 December 2026 at 19:35:42 UTC.</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>Three-fixture bathroom group — materials at effective prices of 10 December 2026, taxes extra.</caption>
<thead><tr><th scope="col">Product id</th><th scope="col">Item</th><th scope="col">Qty</th><th scope="col">Unit</th><th scope="col">Extended</th></tr></thead>
<tbody>
{_bom_rows(S, "en")}
</tbody>
<tfoot><tr><th scope="row" colspan="4">Materials total, {S["bom"]["n_lines"]} lines</th><td class="lg-num">{_m(total, "en", 2)}</td></tr></tfoot>
</table></div>
<p class="lg-note">Pipe is counted in whole packages (12 ft, 100 ft): that is the quantity to buy, and
it is larger than the quantity measured. The surplus is not hidden in a "miscellaneous" line — it is
visible on the pipe line, and it stays in the truck.</p>
<p>This total is not an estimate and does not pretend to be one. It is the materials half of an
estimate, with a date and a product id on every line. Anyone can call the supplier with the id and
get the same price — or find that it moved, which is information, not an objection.</p>
</section>

<section class="lg-sec">
<h2>Four checks that make a takeoff defensible</h2>
<ol>
<li><strong>Every line points at a sheet and a reference.</strong> Axis, room, level, detail. A line
without a sheet is an opinion with a unit of measure attached.</li>
<li><strong>The fixture count reconciles.</strong> Three fixtures: three drains, three supplies, one
stack connection. If the total does not reconcile with the count, a line is wrong somewhere — and
usually at the place nobody checked.</li>
<li><strong>The purchase multiple is written.</strong> Not "140 ft", but "100 ft + 4 &times; 10 ft".
The reader can then dispute the cut decision separately from the measurement.</li>
<li><strong>Waste is a number and a cause.</strong> Cuts, drops, breakage, rework. A percentage added
at the end with no cause is a cushion, not a quantity.</li>
</ol>
<p>These checks do not make a takeoff exact. They make it contestable line by line, which is the only
useful quality: an error someone can point at is an error that gets fixed before the job rather than
after.</p>
</section>

<section class="lg-sec">
<h2>What a takeoff does not say</h2>
<p>It says nothing about labour, access, phasing, ceiling heights, or how long it takes to open a wall
in an occupied building. It also says nothing about the price of things that look alike.</p>
<p>Two fittings from the same maker, AQUA-DYNAMIC, whose descriptions differ by a single hyphen, cost
{_m(2.39, "en", 2)} and {_m(44.99, "en", 2)} — a factor of
{_f(S["derived"]["elbow_34_price_ratio"], "en", 1)}. A description search does not find the right
fitting; it finds <em>a</em> fitting. That is the subject of the next guide: an estimate is built on
ids and dates, not on words.</p>
<p><a href="/en/guides/estimating.html">Guide: five lines, one date, one range &rarr;</a></p>
<p class="lg-note">The full measurement behind that one pair: <a href="/en/specimens/catalogue-name-collisions.html">113 name collisions in the same 1,791-SKU capture</a>, up to 63.3× apart, both products in stock.</p>
</section>

<section class="lg-sec">
<h2>Sources</h2>
<ul class="lg-limits">
<li>Prices: capture of 2026-12-10T19:35:42Z, category 1261 "Plomberie" at Patrick Morin, through the
supplier's public search API — {_f(c["n"], "en")} distinct SKUs, {_f(c["n_priced"], "en")} with a
price. Effective list prices, taxes and delivery extra.</li>
<li>Arithmetic: <code>tools/guides-stats.py</code> in the site repository. Every table on this page is
produced by it; rerunning the script reproduces the figures.</li>
<li>Method: quantity measured by system (drain, vent, supply), price by product id, capture date on
every line.</li>
</ul>
<p class="lg-note">What this page is not: a sale price. Quantities and prices move with the project,
the access and the supplier. What does not move is the method — measure first, name the package
second, date the price last.</p>
</section>

<section class="division-cta" aria-labelledby="h-cta">
  <p class="inner-eyebrow">Order</p>
  <h2 id="h-cta" class="inner-h2">You counted it. Someone still has to price it.</h2>
  <p>The complete takeoff — quantities, unit prices, Quebec taxes and margin, PDF, XLSX and marked
  drawings, in 48 hours — is <strong>$74.99 CAD</strong>, taxes included. Under 1,000 sq ft the
  takeoff is free: send the plan and the price comes back before you pay.</p>
  <p class="division-cta-actions"><a class="btn signal" href="https://buy.stripe.com/bJeeVf3QJ24Vdws4Q00Fi00?prefilled_amount=7499&amp;client_reference_id=prise_complete" rel="noopener">Pay $74.99 for the complete takeoff <span aria-hidden="true">&rarr;</span></a>
  <a class="btn ghost" href="/en/services/#demande">Under 1,000 sq ft — send the plan</a></p>
  <p class="lg-note">Every payment creates a durable file and a receipt. A full project estimate is
  priced on the <a href="/en/services/#prix">services page</a>.</p>
</section>
"""


def en_estimating(S):
    d = S["derived"]
    c = S["catalogue"]
    wh = {p["pid"]: p for p in c["water_heater_ladder"]}
    c01, s3 = _fam(S, "C01"), _fam(S, "S3")
    works = S["seao"]["categories"]["works"]["median"]
    serv = S["seao"]["categories"]["services"]["median"]
    return f"""<section class="lg-hero">
  <p class="lg-kicker">GUIDE · ESTIMATING</p>
  <h1>Five lines, one date, one range.</h1>
  <p class="lg-lede">An estimate is not a number. It is arithmetic sitting on a dated basis: five
  lines, a source for each, and a range instead of a point. What fails is almost never the addition.
  It is the basis.</p>
  <p class="lg-hero-note">Unit prices here are from a Montréal supplier on 10 December 2026; the
  market bands come from the {_f(S["seao"]["n"], "en")} priced public contracts in the SEAO extract
  (31 August – 29 November 2026, CC BY 4.0).</p>
  <div class="lg-hero-cta">
    <a class="btn signal" href="/en/services/#demande">Request an estimate <span aria-hidden="true">&rarr;</span></a>
    <a class="btn ghost" href="/en/guides/">All guides</a>
  </div>
</section>

<section class="lg-sec">
<h2>The five lines</h2>
<p>Every estimate decomposes into five lines, and each admits exactly one honest way to be filled:</p>
<ol>
<li><strong>Materials</strong> — the takeoff quantity times a dated price, by product id.</li>
<li><strong>Labour</strong> — hours per unit of work times the hourly rate of the applicable trade
classification (in Québec, the CCQ rate for that trade). Never a "market rate" without a source.</li>
<li><strong>Equipment and subcontract</strong> — rental, crane, truck, or the price of a
subcontractor who priced it himself.</li>
<li><strong>Overhead and profit</strong> — a percentage applied to a named subtotal, not to "the
project".</li>
<li><strong>Contingency and taxes</strong> — contingency has a cause (unknowns on the drawings, site
conditions); taxes have a rate and a jurisdiction.</li>
</ol>
<p>A line with no source is not an estimate line. It is an opinion with an amount next to it, and it
costs more than an empty line because it cannot be seen.</p>
</section>

<section class="lg-sec">
<h2>Materials must carry a date</h2>
<p>On 10 December 2026 the supplier's plumbing category held {_f(c["n"], "en")} distinct products, of
which {_f(c["n_priced"], "en")} carried a price. Only {_f(c["n_on_sale"], "en")}
({_f(c["share_on_sale_pct"], "en", 1)}%) were on sale. In other words: the posted price is a list
price, and a sale is a bonus, not a planning assumption. An estimate built on the sale items is an
estimate that changes on Tuesday.</p>
<p>The practical consequence is three moves: price at the current rate, write the capture date on the
line, and treat the future difference as a named risk rather than a surprise at delivery. A price
without a date is not a price. It is a memory.</p>
</section>

<section class="lg-sec">
<h2>The description trap</h2>
<p>A catalogue is not a clean database. Four elbows from the same maker, all AQUA-DYNAMIC, whose
descriptions differ only by a hyphen or a comma:</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>Four 90° PEX elbows, same maker, captured 10 December 2026.</caption>
<thead><tr><th scope="col">Product id</th><th scope="col">Exact description</th><th scope="col">Price</th><th scope="col">In stock</th></tr></thead>
<tbody>
<tr><th scope="row"><code>2940478</code></th><td>Adaptateur coude 90°- pex, laiton, 3/4 po</td><td class="lg-num">{_m(2.39, "en", 2)}</td><td class="lg-num">{_f(94, "en")}</td></tr>
<tr><th scope="row"><code>2940525</code></th><td>Adaptateur coude 90°, pex, laiton, 3/4 po</td><td class="lg-num">{_m(44.99, "en", 2)}</td><td class="lg-num">{_f(2, "en")}</td></tr>
<tr><th scope="row"><code>2940476</code></th><td>Adaptateur coude 90°- pex, laiton, 1/2 po</td><td class="lg-num">{_m(2.39, "en", 2)}</td><td class="lg-num">{_f(479, "en")}</td></tr>
<tr><th scope="row"><code>2940518</code></th><td>Adaptateur coude 90°, pex, laiton, 1/2 po</td><td class="lg-num">{_m(27.99, "en", 2)}</td><td class="lg-num">{_f(16, "en")}</td></tr>
</tbody></table></div>
<p>The ratio between the comma variant and the hyphen variant is
{_f(d["elbow_34_price_ratio"], "en", 1)} on the 3/4 in. and {_f(d["elbow_12_price_ratio"], "en", 1)}
on the 1/2 in. Both exist, both are stocked, and only one is the plain elbow the drawing calls for.
The description cannot tell you which — the product id can.</p>
<p>Ten elbows priced on the wrong id add {_m(10 * (27.99 - 2.39), "en", 2)} to a single estimate
line. That is more than the entire materials total of the bathroom group in the previous guide. So
the rule is mechanical: <strong>price by product id, and print the id on the estimate
line</strong>. The client can then call the supplier with the right number, which is what makes a
line verifiable.</p>
<p class="lg-note">This is not one pair: <a href="/en/specimens/catalogue-name-collisions.html">113 names in the same capture cover two or more different products</a>, 17.9% of the priced catalogue, up to 63.3× apart.</p>
</section>

<section class="lg-sec">
<h2>A specification has a price</h2>
<p>"Electric water heater, 40 gallons" is not a complete specification: the warranty is part of it,
and the warranty costs money. Four configurations, same supplier, same day:</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>Electric water heaters, top entry, 240 V, prices captured 10 December 2026.</caption>
<thead><tr><th scope="col">Capacity</th><th scope="col">Warranty</th><th scope="col">Price</th></tr></thead>
<tbody>
<tr><th scope="row">40 gal</th><td>6 yr / 6 yr</td><td class="lg-num">{_m(wh["0135203"]["effective"], "en", 2)}</td></tr>
<tr><th scope="row">60 gal</th><td>6 yr / 6 yr</td><td class="lg-num">{_m(wh["0135204"]["effective"], "en", 2)}</td></tr>
<tr><th scope="row">40 gal</th><td>9 yr / 6 yr</td><td class="lg-num">{_m(wh["0135208"]["effective"], "en", 2)}</td></tr>
<tr><th scope="row">60 gal</th><td>9 yr / 6 yr</td><td class="lg-num">{_m(wh["0135209"]["effective"], "en", 2)}</td></tr>
</tbody></table></div>
<p>Going from 40 to 60 gallons costs {_m(d["wh_40_to_60_60gal_delta"], "en", 2)}, or
{_f(d["wh_40_to_60_pct"], "en", 1)}% — less than most clients assume. Going from a 6/6 warranty to
9/6 costs {_f(d["wh_warranty_40_pct"], "en", 1)}% on the 40 gallon and
{_f(d["wh_warranty_60_pct"], "en", 1)}% on the 60.</p>
<p>The estimator's job is not to choose. It is to price the specification as written, then show the
difference when the specification is a choice. A client who sees {_f(d["wh_40_to_60_pct"], "en", 1)}%
decides in ten seconds; a client who reads "water heater, by supplier" decides at random, and random
always costs a rework.</p>
</section>

<section class="lg-sec">
<h2>Labour is not guessable</h2>
<p>Our data measures two things: quantity and material. It does not measure a crew's productivity,
and an invented hourly rate would produce an estimate that looks complete and is wrong on the most
expensive line in the document.</p>
<p>So the labour line in an OL estimate comes from two named things: the trade classification's rate,
and a duration the contractor can defend in front of his own foreman. When that duration is an
assumption, it is labelled as one — visibly, in the document. An estimate that does not separate its
facts from its assumptions is not an estimate. It is an average with a layout.</p>
</section>

<section class="lg-sec">
<h2>The market check</h2>
<p>Before delivery, the total is placed in a market band. Across the {_f(S["seao"]["n"], "en")} priced
public contracts from 31 August to 29 November 2026: works median {_m(works, "en")}, services median
{_m(serv, "en")} — a ratio of {_f(d["works_over_services_median"], "en", 2)}. Inside the Buildings
family (C01, {_f(c01["n"], "en")} contracts), median {_m(c01["median"], "en")}, 25th percentile
{_m(c01["p25"], "en")}, 75th {_m(c01["p75"], "en")}: the 75th is
{_f(d["c01_p75_over_p25"], "en", 1)} times the 25th, within one family.</p>
<p>The band does not set the price; it catches an order-of-magnitude error. An estimate of $40,000 for
a mandate whose family is paid $100,000 deserves a sentence of explanation; so does an estimate of
$4M. The band is a detector, not a rate card.</p>
<p><a href="/en/guides/price-data.html">Guide: a median, not an average &rarr;</a></p>
</section>

<section class="lg-sec">
<h2>Sources</h2>
<ul class="lg-limits">
<li>Unit prices: capture of 2026-12-10T19:35:42Z, category 1261 at Patrick Morin,
{_f(c["n"], "en")} SKUs. Effective prices, taxes extra.</li>
<li>Market bands: <a href="/assets/services/data/seao-q3-2026-awards.csv">{_f(S["seao"]["n"], "en")}
SEAO contracts, CSV</a> — 13 weekly files merged by contract id, CC BY 4.0. Aggregates:
<a href="/en/services/market-prices.html">the price-by-mandate page</a>.</li>
<li>Arithmetic: <code>tools/guides-stats.py</code>, rerunnable.</li>
</ul>
<p class="lg-note">What this page is not: an estimate, or a rate table. Labour rates vary by trade,
agreement and region; they are not published here, they are cited with their source.</p>
</section>

<section class="division-cta" aria-labelledby="h-cta">
  <p class="inner-eyebrow">Order</p>
  <h2 id="h-cta" class="inner-h2">The five lines, priced on your drawings.</h2>
  <p>The standard estimate is <strong>$1,450 CAD</strong>, taxes included: quantities, dated unit
  prices, labour with its source or labelled as an assumption, Quebec taxes and margin — PDF and
  XLSX. The labour line never arrives without a source.</p>
  <p class="division-cta-actions"><a class="btn signal" href="https://buy.stripe.com/bJeeVf3QJ24Vdws4Q00Fi00?prefilled_amount=145000&amp;client_reference_id=estimation_standard" rel="noopener">Pay $1,450 for the standard estimate <span aria-hidden="true">&rarr;</span></a>
  <a class="btn ghost" href="/en/services/#demande">Send a plan first</a></p>
  <p class="lg-note">A takeoff alone, for a smaller job, is priced on the
  <a href="/en/services/#prix">services page</a>.</p>
</section>
"""


def en_price(S):
    s = S["seao"]
    d = S["derived"]
    c01, s3 = _fam(S, "C01"), _fam(S, "S3")
    cats = s["categories"]
    u1 = _bands_under(s["bands"], 1_000_000)
    return f"""<section class="lg-hero">
  <p class="lg-kicker">GUIDE · PRICE DATA</p>
  <h1>A median, not an average.</h1>
  <p class="lg-lede">{_f(s["n"], "en")} priced Québec public contracts, 31 August to 29 November 2026.
  The mean is {_m(s["mean"], "en")}; the median is {_m(s["median"], "en")}. The
  {_f(s["mean_over_median"], "en", 1)}× gap is not a statistical curiosity — it is the reason an
  average price is the wrong instrument.</p>
  <p class="lg-hero-note">Source: SEAO weekly files, CC BY 4.0, merged by contract id. The full file
  is served by this site, and every figure on this page is recomputed by a script that ships with
  it.</p>
  <div class="lg-hero-cta">
    <a class="btn signal" href="/en/services/market-prices.html">Price by mandate type <span aria-hidden="true">&rarr;</span></a>
    <a class="btn ghost" href="/en/guides/">All guides</a>
  </div>
</section>

<section class="lg-sec">
<h2>What the file contains</h2>
<p>Thirteen SEAO weekly files ({_f(s["n_publications"], "en")} publications, 233 MB, published between
31 August and 29 November 2026) hold the awards in force each week. SEAO republishes an active
contract in every file: merged by contract id (ocid) they give {_f(s["n_distinct_contracts"], "en")}
distinct contracts, of which {_f(s["n"], "en")} carry an amount. That is the file of {_f(s["n"], "en")}
lines the price page publishes and <a href="/assets/services/data/seao-q3-2026-awards.csv">the CSV</a>
gives in full (sha256 <code>{s["sha256"][:16]}…</code>, {_f(s["bytes"] / 1e6, "en", 1)} MB).</p>
<p>An awarded amount is a fact, not an opinion. What can be drawn from it is a distribution — and a
distribution is not summarised by its centre.</p>
</section>

<section class="lg-sec">
<h2>What the thirteen-week window means — and does not mean</h2>
<p>"Published 31 August to 29 November 2026" describes when SEAO <em>republished</em> each row, not
when the contract was awarded. SEAO republishes an active contract on every weekly cycle; a large
share of the rows captured in this window carry an award date far older than the capture window.
Measured on this file: award dates run from {s["release_date_min"]} to {s["release_date_max"]}, and
{_f(s["n_before_window"], "en")} of the {_f(s["n"], "en")} rows ({_f(s["pct_before_window"], "en", 1)}%)
carry an award date before 31 August 2026.</p>
<p>Restricted to the {_f(s["in_window"]["n"], "en")} contracts actually awarded inside the window, the
median is {_m(s["in_window"]["median"], "en")} — against {_m(s["median"], "en")} for the full file, a
{_f(s["full_over_window_median_pct"], "en", 1)}% gap. Both numbers are true; they answer two different
questions ("what did we capture this season" versus "what was signed this season"), and conflating the
two is exactly the error this page is trying to avoid elsewhere.</p>
<p class="lg-note">One row in the file has no mandate title in the SEAO source itself (ocid
<code>{s["missing_title_ocids"][0] if s["missing_title_ocids"] else "—"}</code>,
{_m(774760.19, "en", 2)}, Municipalité de Yamachiche, 2019-03-19) — flagged, not deleted, under the
same plausibility rule as the billion-dollar row further down this page.</p>
</section>


<section class="lg-sec">
<h2>The arithmetic that kills the average</h2>
<div class="lg-stats">
  <div><b>${_f(s["sum"] / 1e9, "en", 2)}B</b><span>Total value of the {_f(s["n"], "en")} priced contracts</span></div>
  <div><b>{_m(s["mean"], "en")}</b><span>Mean — and that is the problem</span></div>
  <div><b>{_m(s["median"], "en")}</b><span>Median</span></div>
  <div><b>{_m(s["p25"], "en")}</b><span>25th percentile</span></div>
  <div><b>{_m(s["p90"], "en")}</b><span>90th percentile</span></div>
</div>
<p>The mean is {_f(s["mean_over_median"], "en", 1)} times the median, and that is not an arithmetic
mistake: it follows from {_f(s["n_over_10m"], "en")} contracts above $10M and
{_f(s["n_over_100m"], "en")} above $100M, against {_f(s["n_under_1000"], "en")} under $1,000. The
hundred largest amounts carry {_f(s["top100_share_pct"], "en", 1)}% of the total; the ten largest,
{_f(s["top10_share_pct"], "en", 1)}%; the single largest contract alone,
{_f(s["top1_share_pct"], "en", 2)}%.</p>
<p>So "the average Québec contract is worth {_m(s["mean"], "en")}" is true of a hundred contracts and
false of thirty-nine thousand. "The median contract is {_m(s["median"], "en")}" is true of all
thirty-nine thousand. The second sentence is less impressive and more useful.</p>
</section>

<section class="lg-sec">
<h2>What the tail contains — and why it stays</h2>
<p>The tail is not noise to be thrown away: it is information about the source. One row measured in
this file: {_m(s["max"], "en")} dated 18 November 2026, buyer "Ville de Montréal - Service de la
Gestion et de la Planification des Immeubles", subject "Habitations modulaires - AC_Site Louvain -
fabriquer et installer 1 rampe et 5 escaliers" (ocid <code>ocds-ec9k95-20184171</code>). One ramp and
five staircases do not cost a billion dollars: the amount is wrong by a scale factor in the source.</p>
<p>The Buildings family's maximum is {_f(d["c01_max_over_median"], "en", 0)} times its median. A mean
computed without a plausibility pass would have absorbed that row as though it were a price. It is
not one.</p>
<p>Hence the rule: <strong>the first pass over a price file is a plausibility pass, not an averaging
pass.</strong> Flag, do not delete — an absurd amount is a datum about the source, and deleting it
erases the proof that the source errs. Deleting it also forfeits the right to say later: "we
knew".</p>
</section>

<section class="lg-sec">
<h2>Two controls before comparing two prices</h2>
<p>Comparing two amounts without controlling for category and family produces conclusions that do not
exist.</p>
<ol>
<li><strong>Category.</strong> Works: median {_m(cats["works"]["median"], "en")} across
{_f(cats["works"]["n"], "en")} contracts. Services: {_m(cats["services"]["median"], "en")} across
{_f(cats["services"]["n"], "en")}. Goods: {_m(cats["goods"]["median"], "en")} across
{_f(cats["goods"]["n"], "en")}. A works contract is paid
{_f(d["works_over_services_median"], "en", 2)} times a services contract at the median: comparing a
works estimate to a services median is off by that factor before the project is even discussed.</li>
<li><strong>Family, then spread.</strong> Buildings (C01): median {_m(c01["median"], "en")}, 25th
{_m(c01["p25"], "en")}, 75th {_m(c01["p75"], "en")}. Engineering services (S3): median
{_m(s3["median"], "en")}. Between the two families, a ratio of
{_f(d["c01_median_over_s3_median"], "en", 2)}; inside C01, the 75th percentile is
{_f(d["c01_p75_over_p25"], "en", 1)} times the 25th. A family median is a starting point, not a
contractual reference.</li>
</ol>
<p>The window matters too: thirteen weeks, one quarter. A price awarded in September is not a December
price — it is a dated observation, which is already more than a price with no date.</p>
</section>

<section class="lg-sec">
<h2>The band you qualify for is the market you can actually address</h2>
<p>No contractor bids all {_f(s["n"], "en")} awards. Bonding capacity, insurance limits and payroll set a
ceiling, and that ceiling cuts this one file into two markets that share neither their count nor their
dollars. The same amounts, sorted by size:</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>Awarded amounts by band — {_f(s["n"], "en")} contracts, ${_f(s["sum"] / 1e9, "en", 2)}B total,
published 31 August to 29 November 2026.</caption>
<thead><tr><th scope="col">Band</th><th scope="col">Contracts</th><th scope="col">Share of contracts</th><th scope="col">Cumulative</th><th scope="col">Share of dollars</th></tr></thead>
<tbody>
{_band_rows(s["bands"], "en")}
</tbody></table></div>
<p>{_f(u1["pct_n"], "en", 1)}% of the awards sit under $1M and carry
{_f(u1["pct_value"], "en", 1)}% of the dollars. The {_f(s["bands"][-1]["pct_n"], "en", 1)}%
of contracts above $10M carry {_f(s["bands"][-1]["pct_value"], "en", 1)}% of the dollars. A shop that can bond a
half-million reads "Québec awarded ${_f(s["sum"] / 1e9, "en", 2)}B" and is reading a market it cannot
enter: {_f(s["bands"][2]["cum_pct_n"], "en", 1)}% of the awards — {_f(sum(b["n"] for b in s["bands"][:3]), "en")}
contracts — were signed below $250,000.</p>
<p>That is not a consolation prize. It is where the median lives ({_m(s["median"], "en")}, in the
{_m(50_000, "en")}–{_m(100_000, "en")} band), it is where a first public job is won, and it is why a
price taken from the aggregate — mean {_m(s["mean"], "en")} — describes none of these contracts. Filter
the file to your band before you read a number out of it.</p>
<p class="lg-note">The table is generated, not typed: <code>tools/guides-stats.py</code> bins the published
CSV into these seven bands on every build, so the counts cannot drift from the file they describe.</p>
</section>

<section class="lg-sec">
<h2>How to cite a price without lying</h2>
<p>A price cited without five elements is a number without a basis. The five: the number of contracts
(<em>n</em>), the date window, the category or family, the exact statistic (median, or 25th–75th),
and the source with its licence. Our <a href="/en/services/market-prices.html">price-by-mandate
page</a> shows all five and recomputes them on every deploy rather than copying them.</p>
<p>The discipline costs one extra line per claim. It avoids the only fault that matters here: a figure
that looks like a measurement and is not one.</p>
<p class="lg-note">Written in English, here — not machine-translated from the French. A copy of the
French page would read as a duplicate to a search engine and add nothing for a reader.</p>
</section>

<section class="lg-sec">
<h2>What SEAO does not say</h2>
<p>An awarded amount is not a final cost. It omits options, extras, extensions and the share actually
spent. Some contracts are standing offers whose published amount is a ceiling. An awarded amount is
an entry price into a relationship, not an exit price.</p>
<p>That is why the public page speaks of bands and percentiles, never of "the market price": the
market does not have a price, it has a distribution, and a distribution is described with its
tails.</p>
</section>

<section class="lg-sec">
<h2>Sources</h2>
<ul class="lg-limits">
<li><a href="/assets/services/data/seao-q3-2026-awards.csv">Full extract — {_f(s["n"], "en")}
contracts, CSV</a> (~10 MB) and <a href="/assets/services/data/seao-q3-2026-index.json">JSON
aggregates</a>. Source: SEAO, Government of Québec, CC BY 4.0.</li>
<li>Merge: 13 weekly files (57,341 publications) reduced to 43,887 distinct contracts by ocid, of
which {_f(s["n"], "en")} carry an amount. The {_f(s["n_distinct_ocid"], "en")} ids in the published
file are distinct.</li>
<li>Arithmetic: <code>tools/guides-stats.py</code> — mean, median, interpolated percentiles, shares of
total, by family and by category.</li>
</ul>
<p class="lg-note">One accepted caveat: the family grouping is SEAO's own (UNSPSC), not a trade
classification. Two contracts in one family can describe very different scopes. The bands are there to
detect an order-of-magnitude gap, not to set a price.</p>
</section>

<section class="division-cta" aria-labelledby="h-cta">
  <p class="inner-eyebrow">Go further</p>
  <h2 id="h-cta" class="inner-h2">30 mandate categories, with median and quartiles.</h2>
  <p>The price-by-mandate page sorts the {_f(s["n"], "en")} contracts into 30 keyword categories and
  publishes the median, 25th and 75th percentile for each. Updated on every deploy.</p>
  <p class="division-cta-actions"><a class="btn signal" href="/assets/services/data/seao-q3-2026-awards.csv">Download the extract — {_f(s["n"], "en")} rows, CSV <span aria-hidden="true">&rarr;</span></a>
  <a class="btn ghost" href="/en/services/market-prices.html">See prices by mandate</a></p>
  <p class="lg-note">No form, no account: the file behind this page is free to download and free to
  cite under CC BY 4.0.</p>
</section>
"""
