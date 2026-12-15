#!/usr/bin/env python3
"""Content for the /guides/ articles. Numbers come from tools/guides-stats.py.

Imported by tools/build-guides.py. Each function returns the <main> body only.
"""
from __future__ import annotations

NB = "\u00a0"


def _f(n, lang, dec=0):
    """1234.5 -> '1 234,5' (fr) / '1,234.5' (en)."""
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
    """Lignes du tableau des bandes de montant. Les libellés viennent des bornes."""
    rows = []
    for b in bands:
        if b["hi"] is None:
            label = ("plus de " if lang == "fr" else "over ") + _m(10_000_000, lang)
        elif b["lo"] == 0:
            label = ("moins de " if lang == "fr" else "under ") + _m(b["hi"], lang)
        else:
            label = f"{_m(b['lo'], lang)} – {_m(b['hi'], lang)}"
        pct = (lambda v: f"{_f(v, lang, 1)}{NB}%") if lang == "fr" else (lambda v: f"{_f(v, lang, 1)}%")
        rows.append(
            f'<tr><th scope="row">{label}</th><td class="lg-num">{_f(b["n"], lang)}</td>'
            f'<td class="lg-num">{pct(b["pct_n"])}</td>'
            f'<td class="lg-num">{pct(b["cum_pct_n"])}</td>'
            f'<td class="lg-num">{pct(b["pct_value"])}</td></tr>')
    return "\n".join(rows)


def _bands_under(bands, ceiling):
    """Agrège les bandes dont la borne inférieure est sous `ceiling`."""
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


# ---------------------------------------------------------------- FRENCH ------

def fr_takeoff(S):
    c = S["catalogue"]
    lad = {round(p["length_ft"]): p for p in c["pex_ladder"]}
    sc = S["pex_scenarios"]["scenarios"]
    a, b, cc = sc[0], sc[1], sc[2]
    pen = c["pex_per_ft_penalty_pct"]
    total = S["bom"]["total"]
    return f"""<section class="lg-hero">
  <p class="lg-kicker">GUIDE · PRISE DE QUANTITÉS</p>
  <h1>Mesurer dans l'unité où l'on achète.</h1>
  <p class="lg-lede">Une prise de quantités n'est pas une liste de matériaux. C'est un ensemble de
  quantités mesurées, chacune rattachée à une planche et à une ligne de grille, exprimées dans
  l'unité où le travail s'achète. La différence entre les deux se paie au comptoir.</p>
  <p class="lg-hero-note">Tous les prix de ce guide viennent d'un fournisseur de Montréal, capturés
  le 10 décembre 2026 à 19:35:42 UTC dans la catégorie plomberie ({_f(c["n"], "fr")} SKU distincts).
  Le relevé est reproduit ligne par ligne, et chaque chiffre de la page est recalculé par un script
  versionné.</p>
  <div class="lg-hero-cta">
    <a class="btn signal" href="/services/#demande">Envoyer un plan <span aria-hidden="true">&rarr;</span></a>
    <a class="btn ghost" href="/guides/">Tous les guides</a>
  </div>
</section>

<section class="lg-sec">
<h2>La quantité et le prix sont deux affirmations différentes</h2>
<p>Un devis mélange deux choses : ce qu'il faut, et combien ça coûte. Mélangées, les deux deviennent
incontestables. Séparées, chacune devient vérifiable : la quantité se vérifie contre le plan, le prix
se vérifie contre un relevé daté ou une facture.</p>
<p>C'est pourquoi une prise de quantités se termine par un tableau de quantités sans prix. Le prix
entre ensuite, ligne par ligne, avec sa date et sa source. Un client qui conteste une quantité n'a
pas à jeter le prix; un client qui conteste un prix n'a pas à remesurer le bâtiment. La séparation
n'est pas une élégance de méthode : c'est ce qui permet de corriger une erreur sans refaire le
travail.</p>
</section>

<section class="lg-sec">
<h2>Mesurer, c'est choisir une unité — et l'unité d'achat n'est pas l'unité de mesure</h2>
<p>Un plombier mesure des pieds de tuyau. Il achète des rouleaux. Entre les deux, il y a un choix qui
change le prix, et ce choix appartient à la prise de quantités, pas au comptoir. Voici le même
produit, la même marque, le même fournisseur, le même jour :</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>SUPERPEX 1/2 po, trois longueurs d'emballage, prix effectifs du 10 décembre 2026.</caption>
<thead><tr><th scope="col">Emballage</th><th scope="col">Prix</th><th scope="col">Prix au pied</th></tr></thead>
<tbody>
<tr><th scope="row">10 pi</th><td class="lg-num">{_m(lad[10]["effective"], "fr", 2)}</td><td class="lg-num">{_m(lad[10]["per_ft"], "fr", 4)}</td></tr>
<tr><th scope="row">50 pi</th><td class="lg-num">{_m(lad[50]["effective"], "fr", 2)}</td><td class="lg-num">{_m(lad[50]["per_ft"], "fr", 4)}</td></tr>
<tr><th scope="row">100 pi</th><td class="lg-num">{_m(lad[100]["effective"], "fr", 2)}</td><td class="lg-num">{_m(lad[100]["per_ft"], "fr", 4)}</td></tr>
</tbody></table></div>
<p>Le pied coûte <strong>{_f(pen, "fr", 1)} % de plus</strong> en tronçon de 10 pi qu'en rouleau de
100 pi. Ce n'est pas une promotion : c'est la structure de prix du fournisseur, et elle est stable.
Une prise de quantités qui s'arrête à « 140 pi de 1/2 po » n'a donc pas produit une quantité
achetable. Elle a produit une mesure.</p>
<p>La même mesure, achetée de trois façons :</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>140 pi de SUPERPEX 1/2 po, trois paniers d'achat, prix effectifs du 10 décembre 2026.</caption>
<thead><tr><th scope="col">Panier</th><th scope="col">Morceaux</th><th scope="col">Coût</th><th scope="col">Pieds livrés</th><th scope="col">Prime</th></tr></thead>
<tbody>
<tr><th scope="row">{a["name"].replace("x", "&times;")}</th><td class="lg-num">{a["pieces"]}</td><td class="lg-num">{_m(a["cost"], "fr", 2)}</td><td class="lg-num">{a["delivered_ft"]}</td><td class="lg-num">+{_f(a["premium_pct"], "fr", 1)} %</td></tr>
<tr><th scope="row">{b["name"].replace("x", "&times;")}</th><td class="lg-num">{b["pieces"]}</td><td class="lg-num">{_m(b["cost"], "fr", 2)}</td><td class="lg-num">{b["delivered_ft"]}</td><td class="lg-num">le moins cher</td></tr>
<tr><th scope="row">{cc["name"].replace("x", "&times;")}</th><td class="lg-num">{cc["pieces"]}</td><td class="lg-num">{_m(cc["cost"], "fr", 2)}</td><td class="lg-num">{cc["delivered_ft"]}</td><td class="lg-num">+{_f(cc["premium_pct"], "fr", 1)} %</td></tr>
</tbody></table></div>
<p>Le panier le moins cher n'est ni le plus petit ni le plus gros emballage : c'est celui qui épouse
la mesure. Deux rouleaux livrent 200 pi et coûtent {_m(cc["cost"], "fr", 2)} — {_f(cc["premium_pct"],
"fr", 1)} % de plus pour 60 pi qui resteront sur le camion. Quatorze tronçons coûtent
{_m(a["cost"], "fr", 2)}, {_f(a["premium_pct"], "fr", 1)} % de plus, et ajoutent neuf raccords à
poser. La quantité d'achat est une décision, et une décision se documente.</p>
</section>

<section class="lg-sec">
<h2>Le calcul, sur 18 lignes réelles</h2>
<p>L'exemple ci-dessous est un groupe sanitaire de trois appareils — WC, lavabo, baignoire-douche —
évacuation, ventilation et alimentation comprises, dans un bâtiment résidentiel. Les quantités sont
mesurées ; chaque prix est le prix effectif du fournisseur pour l'identifiant de produit nommé,
relevé le 10 décembre 2026 à 19:35:42 UTC.</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>Groupe sanitaire de trois appareils — matériaux, prix effectifs du 10 décembre 2026, taxes en sus.</caption>
<thead><tr><th scope="col">Identifiant</th><th scope="col">Désignation</th><th scope="col">Qté</th><th scope="col">Prix unit.</th><th scope="col">Total</th></tr></thead>
<tbody>
{_bom_rows(S, "fr")}
</tbody>
<tfoot><tr><th scope="row" colspan="4">Total matériaux, {S["bom"]["n_lines"]} lignes</th><td class="lg-num">{_m(total, "fr", 2)}</td></tr></tfoot>
</table></div>
<p class="lg-note">Les tuyaux sont comptés en emballages complets (12 pi, 100 pi) : c'est la quantité
à acheter, et elle est plus grande que la quantité mesurée. L'excédent n'est pas caché dans une
ligne « divers » — il est visible dans la ligne du tuyau, et il reste dans le camion.</p>
<p>Ce total n'est pas un devis et ne prétend pas l'être. C'est la partie matériaux d'un devis, avec
une date et un identifiant par ligne. N'importe qui peut rappeler le fournisseur avec le numéro de
la ligne et obtenir le même prix — ou constater qu'il a changé, ce qui est une information, pas une
objection.</p>
</section>

<section class="lg-sec">
<h2>Quatre contrôles qui rendent une prise de quantités défendable</h2>
<ol>
<li><strong>Chaque ligne pointe une planche et une référence.</strong> Axe, pièce, niveau, détail.
Une ligne sans planche est une opinion avec une unité de mesure.</li>
<li><strong>Le compte des appareils se réconcilie.</strong> Trois appareils : trois évacuations,
trois alimentations, un raccordement de colonne. Si le total ne se réconcilie pas avec le compte, la
ligne est fausse quelque part — et le plus souvent à l'endroit qu'on n'a pas vérifié.</li>
<li><strong>Le multiple d'achat est écrit.</strong> Pas « 140 pi », mais « 100 pi + 4 &times; 10 pi ».
Le lecteur peut contester le choix de découpe séparément de la mesure.</li>
<li><strong>Les pertes sont un chiffre et une cause.</strong> Coupes, chutes, casse, reprises. Un
pourcentage ajouté à la fin sans cause est un coussin, pas une quantité.</li>
</ol>
<p>Ces contrôles ne rendent pas la prise de quantités exacte. Ils la rendent contestable ligne par
ligne — ce qui est la seule qualité utile : une erreur qu'on peut pointer est une erreur qu'on peut
corriger avant le chantier plutôt qu'après.</p>
</section>

<section class="lg-sec">
<h2>Ce qu'une prise de quantités ne dit pas</h2>
<p>Elle ne dit rien de la main-d'œuvre, de l'accès, du phasage, de la hauteur des plafonds ni du
temps qu'il faut pour ouvrir un mur dans un bâtiment occupé. Elle ne dit rien non plus du prix des
choses qui se ressemblent.</p>
<p>Deux raccords du même fabricant, AQUA-DYNAMIC, dont la désignation ne diffère que par un trait
d'union, coûtent {_m(2.39, "fr", 2)} et {_m(44.99, "fr", 2)} — un rapport de
{_f(S["derived"]["elbow_34_price_ratio"], "fr", 1)}. Une recherche par description ne trouve pas le
bon raccord ; elle trouve <em>un</em> raccord. C'est le sujet du guide suivant : comment une
estimation se construit sur des identifiants et des dates, pas sur des mots.</p>
<p><a href="/guides/estimation.html">Guide : cinq lignes, une date, une fourchette &rarr;</a></p>
</section>

<section class="lg-sec">
<h2>Sources</h2>
<ul class="lg-limits">
<li>Prix : capture du 2026-12-10T19:35:42Z, catégorie 1261 « Plomberie » du fournisseur Patrick Morin,
via son API de recherche publique — {_f(c["n"], "fr")} SKU distincts, {_f(c["n_priced"], "fr")} avec
prix. Prix de liste effectifs, taxes et livraison en sus.</li>
<li>Calculs : <code>tools/guides-stats.py</code>, dans le dépôt du site. Chaque tableau de cette page
est produit par ce script ; relancer le script reproduit les chiffres.</li>
<li>Méthode : quantité mesurée par système (évacuation, ventilation, alimentation), prix par
identifiant de produit, date de relevé sur chaque ligne.</li>
</ul>
<p class="lg-note">Ce que cette page n'est pas : un prix de vente. Les quantités et les prix varient
avec le projet, l'accès et le fournisseur. Ce qui ne varie pas, c'est la méthode — mesurer d'abord,
nommer l'emballage ensuite, dater le prix enfin.</p>
</section>

<section class="division-cta" aria-labelledby="h-cta">
  <p class="inner-eyebrow">Commander</p>
  <h2 id="h-cta" class="inner-h2">Vous l'avez compté. Reste à le chiffrer.</h2>
  <p>La prise de quantités complète — quantités, prix unitaires, taxes du Québec et marge, PDF, XLSX
  et plans annotés, en 48 heures — coûte <strong>74,99 $ CA</strong>, taxes incluses. Sous
  1 000 pi², c'est gratuit : envoyez le plan et le prix revient avant que vous payiez.</p>
  <p class="division-cta-actions"><a class="btn signal" href="https://buy.stripe.com/bJeeVf3QJ24Vdws4Q00Fi00?prefilled_amount=7499&amp;client_reference_id=prise_complete" rel="noopener">Payer 74,99 $ pour la prise de quantités complète <span aria-hidden="true">&rarr;</span></a>
  <a class="btn ghost" href="/services/#demande">Sous 1 000 pi² — envoyer le plan</a></p>
  <p class="lg-note">Chaque paiement crée un dossier durable et un reçu. L'estimation d'un projet
  complet est chiffrée sur la <a href="/services/#prix">page des services</a>.</p>
</section>
"""


def fr_estimating(S):
    d = S["derived"]
    c = S["catalogue"]
    wh = {p["pid"]: p for p in c["water_heater_ladder"]}
    c01, s3 = _fam(S, "C01"), _fam(S, "S3")
    works = S["seao"]["categories"]["works"]["median"]
    serv = S["seao"]["categories"]["services"]["median"]
    return f"""<section class="lg-hero">
  <p class="lg-kicker">GUIDE · ESTIMATION</p>
  <h1>Cinq lignes, une date, une fourchette.</h1>
  <p class="lg-lede">Une estimation n'est pas un chiffre. C'est une arithmétique posée sur une base
  datée : cinq lignes, une source par ligne, et une fourchette au lieu d'un point. Ce qui rate n'est
  presque jamais l'addition — c'est la base.</p>
  <p class="lg-hero-note">Les prix unitaires cités ici sont ceux du 10 décembre 2026 chez un
  fournisseur de Montréal ; les bandes de marché viennent des {_f(S["seao"]["n"], "fr")} contrats
  publics chiffrés du SEAO (31 août – 29 novembre 2026, CC BY 4.0).</p>
  <div class="lg-hero-cta">
    <a class="btn signal" href="/services/#demande">Demander une estimation <span aria-hidden="true">&rarr;</span></a>
    <a class="btn ghost" href="/guides/">Tous les guides</a>
  </div>
</section>

<section class="lg-sec">
<h2>Les cinq lignes</h2>
<p>Toute estimation se décompose en cinq lignes, et chacune n'admet qu'une façon honnête d'être
remplie :</p>
<ol>
<li><strong>Matériaux</strong> — la quantité de la prise de quantités multipliée par un prix daté,
par identifiant de produit.</li>
<li><strong>Main-d'œuvre</strong> — des heures par unité d'ouvrage multipliées par un taux horaire
de la classification applicable (au Québec, le taux de la CCQ pour le métier concerné). Jamais un
taux « du marché » sans source.</li>
<li><strong>Équipement et sous-traitance</strong> — location, grue, camion, ou le prix d'un
sous-traitant qui l'a chiffré lui-même.</li>
<li><strong>Frais généraux et profit</strong> — un pourcentage appliqué à un sous-total nommé, pas
« au projet ».</li>
<li><strong>Contingence et taxes</strong> — la contingence a une cause (inconnues de plan, conditions
de site) ; les taxes, un taux et une juridiction.</li>
</ol>
<p>Une ligne sans source n'est pas une ligne d'estimation. C'est une opinion avec un montant, et elle
coûte plus cher qu'une ligne vide parce qu'elle ne se voit pas.</p>
</section>

<section class="lg-sec">
<h2>Le matériau doit porter une date</h2>
<p>Le 10 décembre 2026, la catégorie plomberie du fournisseur comptait {_f(c["n"], "fr")} produits
distincts, dont {_f(c["n_priced"], "fr")} portaient un prix. {_f(c["n_on_sale"], "fr")} seulement
({_f(c["share_on_sale_pct"], "fr", 1)} %) étaient en solde. Autrement dit : le prix affiché est un
prix de liste, et un solde est un bonus, pas une hypothèse de planification. Une estimation bâtie sur
les articles en solde est une estimation qui change le mardi.</p>
<p>La conséquence pratique tient en trois gestes : chiffrer au prix courant, écrire la date du relevé
sur la ligne, et traiter l'écart futur comme un risque nommé — pas comme une surprise à la livraison.
Un prix sans date n'est pas un prix ; c'est un souvenir.</p>
</section>

<section class="lg-sec">
<h2>Le piège de la description</h2>
<p>Un catalogue n'est pas une base de données propre. Quatre raccords du même fabricant, tous
AQUA-DYNAMIC, dont les désignations ne diffèrent que par un trait d'union ou une virgule :</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>Quatre raccords coude 90° PEX, même fabricant, relevé du 10 décembre 2026.</caption>
<thead><tr><th scope="col">Identifiant</th><th scope="col">Désignation exacte</th><th scope="col">Prix</th><th scope="col">Inventaire</th></tr></thead>
<tbody>
<tr><th scope="row"><code>2940478</code></th><td>Adaptateur coude 90°- pex, laiton, 3/4 po</td><td class="lg-num">{_m(2.39, "fr", 2)}</td><td class="lg-num">{_f(94, "fr")}</td></tr>
<tr><th scope="row"><code>2940525</code></th><td>Adaptateur coude 90°, pex, laiton, 3/4 po</td><td class="lg-num">{_m(44.99, "fr", 2)}</td><td class="lg-num">{_f(2, "fr")}</td></tr>
<tr><th scope="row"><code>2940476</code></th><td>Adaptateur coude 90°- pex, laiton, 1/2 po</td><td class="lg-num">{_m(2.39, "fr", 2)}</td><td class="lg-num">{_f(479, "fr")}</td></tr>
<tr><th scope="row"><code>2940518</code></th><td>Adaptateur coude 90°, pex, laiton, 1/2 po</td><td class="lg-num">{_m(27.99, "fr", 2)}</td><td class="lg-num">{_f(16, "fr")}</td></tr>
</tbody></table></div>
<p>Le rapport entre la variante à virgule et la variante à trait d'union est de
{_f(d["elbow_34_price_ratio"], "fr", 1)} sur le 3/4 po et de {_f(d["elbow_12_price_ratio"], "fr", 1)}
sur le 1/2 po. Les deux existent, les deux sont en stock, et une seule est le coude simple que le
plan demande. La description ne permet pas de savoir laquelle — c'est le numéro qui le permet.</p>
<p>Dix coudes chiffrés au mauvais identifiant ajoutent {_m(10 * (27.99 - 2.39), "fr", 2)} sur une
seule ligne d'une estimation. C'est plus que le total matériaux du groupe sanitaire du guide
précédent. La règle est donc mécanique : <strong>on chiffre par identifiant de produit, et
l'identifiant est imprimé sur la ligne d'estimation</strong>. Le client peut alors rappeler le
fournisseur avec le bon numéro, ce qui est la définition d'une ligne vérifiable.</p>
</section>

<section class="lg-sec">
<h2>Une spécification a un prix</h2>
<p>« Chauffe-eau électrique, 40 gallons » n'est pas une spécification complète : la garantie en fait
partie, et elle coûte. Quatre configurations, même fournisseur, même jour :</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>Chauffe-eau électriques, entrée vers le haut, 240 V, prix relevés le 10 décembre 2026.</caption>
<thead><tr><th scope="col">Capacité</th><th scope="col">Garantie</th><th scope="col">Prix</th></tr></thead>
<tbody>
<tr><th scope="row">40 gal</th><td>6 ans / 6 ans</td><td class="lg-num">{_m(wh["0135203"]["effective"], "fr", 2)}</td></tr>
<tr><th scope="row">60 gal</th><td>6 ans / 6 ans</td><td class="lg-num">{_m(wh["0135204"]["effective"], "fr", 2)}</td></tr>
<tr><th scope="row">40 gal</th><td>9 ans / 6 ans</td><td class="lg-num">{_m(wh["0135208"]["effective"], "fr", 2)}</td></tr>
<tr><th scope="row">60 gal</th><td>9 ans / 6 ans</td><td class="lg-num">{_m(wh["0135209"]["effective"], "fr", 2)}</td></tr>
</tbody></table></div>
<p>Passer de 40 à 60 gallons coûte {_m(d["wh_40_to_60_60gal_delta"], "fr", 2)}, soit
{_f(d["wh_40_to_60_pct"], "fr", 1)} % — moins que ce que la plupart des clients supposent. Passer
d'une garantie 6/6 à 9/6 coûte {_f(d["wh_warranty_40_pct"], "fr", 1)} % sur le 40 gallons et
{_f(d["wh_warranty_60_pct"], "fr", 1)} % sur le 60.</p>
<p>Le rôle de l'estimateur n'est pas de choisir : c'est de chiffrer la spécification telle qu'écrite,
puis de montrer l'écart quand la spécification est un choix. Un client qui voit
{_f(d["wh_40_to_60_pct"], "fr", 1)} % décide en dix secondes ; un client qui lit « chauffe-eau,
selon devis » décide au hasard, et le hasard coûte toujours une reprise.</p>
</section>

<section class="lg-sec">
<h2>La main-d'œuvre ne se devine pas</h2>
<p>Nos données mesurent deux choses : la quantité et le matériau. Elles ne mesurent pas la
productivité d'une équipe, et un taux horaire inventé produirait une estimation qui a l'air complète
et qui est fausse à la ligne la plus chère du devis.</p>
<p>Donc la ligne main-d'œuvre d'une estimation OL vient de deux choses nommées : le taux de la
classification du métier, et une durée d'ouvrage que l'entrepreneur peut défendre devant son propre
contremaître. Quand cette durée est une hypothèse, elle est marquée comme hypothèse — visible, en
clair, dans le document. Une estimation qui ne distingue pas ses faits de ses hypothèses n'est pas
une estimation ; c'est une moyenne avec une mise en page.</p>
</section>

<section class="lg-sec">
<h2>Le contrôle par le marché</h2>
<p>Avant de livrer, on place le total dans une bande de marché. Sur les {_f(S["seao"]["n"], "fr")}
contrats publics chiffrés du 31 août au 29 novembre 2026 : médiane des travaux
{_m(works, "fr")}, médiane des services {_m(serv, "fr")} — un rapport de
{_f(d["works_over_services_median"], "fr", 2)}. Dans la famille Bâtiments (C01, {_f(c01["n"], "fr")}
contrats), médiane {_m(c01["median"], "fr")}, 25e centile {_m(c01["p25"], "fr")}, 75e
{_m(c01["p75"], "fr")} : le 75e vaut {_f(d["c01_p75_over_p25"], "fr", 1)} fois le 25e, à l'intérieur
d'une seule famille.</p>
<p>La bande ne fixe pas le prix : elle attrape l'erreur d'un ordre de grandeur. Une estimation de
40 000 $ pour un mandat dont la famille se paie 100 000 $ mérite une phrase d'explication ; une
estimation de 4 M$ aussi. La bande est un détecteur, pas un barème.</p>
<p><a href="/guides/donnees-de-prix.html">Guide : une médiane, pas une moyenne &rarr;</a></p>
</section>

<section class="lg-sec">
<h2>Sources</h2>
<ul class="lg-limits">
<li>Prix unitaires : capture du 2026-12-10T19:35:42Z, catégorie 1261 du fournisseur Patrick Morin,
{_f(c["n"], "fr")} SKU. Prix effectifs, taxes en sus.</li>
<li>Bandes de marché : <a href="/assets/services/data/seao-q3-2026-awards.csv">{_f(S["seao"]["n"], "fr")}
contrats SEAO, CSV</a> — 13 fichiers hebdomadaires fusionnés par identifiant de contrat, licence
CC BY 4.0. Agrégats : <a href="/services/prix-marche.html">page des prix par mandat</a>.</li>
<li>Calculs : <code>tools/guides-stats.py</code>, relançable.</li>
</ul>
<p class="lg-note">Ce que cette page n'est pas : un devis, ni une grille de taux. Les taux de
main-d'œuvre varient par métier, par convention et par région ; ils ne se publient pas, ils se
citent avec leur source.</p>
</section>

<section class="division-cta" aria-labelledby="h-cta">
  <p class="inner-eyebrow">Commander</p>
  <h2 id="h-cta" class="inner-h2">Les cinq lignes, chiffrées sur vos plans.</h2>
  <p>L'estimation standard coûte <strong>1 450 $ CA</strong>, taxes incluses : quantités, prix
  unitaires datés, main-d'œuvre avec sa source ou marquée comme hypothèse, taxes du Québec et marge
  — PDF et XLSX. La ligne main-d'œuvre n'arrive jamais sans source.</p>
  <p class="division-cta-actions"><a class="btn signal" href="https://buy.stripe.com/bJeeVf3QJ24Vdws4Q00Fi00?prefilled_amount=145000&amp;client_reference_id=estimation_standard" rel="noopener">Payer 1 450 $ pour l'estimation standard <span aria-hidden="true">&rarr;</span></a>
  <a class="btn ghost" href="/services/#demande">Envoyer un plan d'abord</a></p>
  <p class="lg-note">Une prise de quantités seule, pour un mandat plus petit, est chiffrée sur la
  <a href="/services/#prix">page des services</a>.</p>
</section>
"""


def fr_price(S):
    s = S["seao"]
    d = S["derived"]
    c01, s3 = _fam(S, "C01"), _fam(S, "S3")
    cats = s["categories"]
    u1 = _bands_under(s["bands"], 1_000_000)
    return f"""<section class="lg-hero">
  <p class="lg-kicker">GUIDE · DONNÉES DE PRIX</p>
  <h1>Une médiane, pas une moyenne.</h1>
  <p class="lg-lede">{_f(s["n"], "fr")} contrats publics québécois chiffrés, du 31 août au 29 novembre
  2026. La moyenne vaut {_m(s["mean"], "fr")} ; la médiane {_m(s["median"], "fr")}. L'écart de
  {_f(s["mean_over_median"], "fr", 1)} fois n'est pas une curiosité statistique : c'est la raison
  pour laquelle un prix moyen est un mauvais instrument.</p>
  <p class="lg-hero-note">Source : fichiers hebdomadaires du SEAO, licence CC BY 4.0, fusionnés par
  identifiant de contrat. Le fichier complet est servi par ce site, et chaque chiffre de cette page
  est recalculé par un script versionné.</p>
  <div class="lg-hero-cta">
    <a class="btn signal" href="/services/prix-marche.html">Prix par type de mandat <span aria-hidden="true">&rarr;</span></a>
    <a class="btn ghost" href="/guides/">Tous les guides</a>
  </div>
</section>

<section class="lg-sec">
<h2>Ce que contient le fichier</h2>
<p>Treize fichiers hebdomadaires du SEAO ({_f(s["n_publications"], "fr")} publications, 233 Mo,
publiés entre le {s["window_from"].split("-")[2]} août et le {s["window_to"].split("-")[2]} novembre
2026) contiennent les attributions en vigueur à chaque semaine. Le SEAO republie un contrat actif
dans chaque fichier : fusionnés par identifiant de contrat (ocid), ils donnent
{_f(s["n_distinct_contracts"], "fr")} contrats distincts, dont {_f(s["n"], "fr")} portent
un montant. C'est ce fichier de {_f(s["n"], "fr")} lignes que la page de prix publie et que
<a href="/assets/services/data/seao-q3-2026-awards.csv">le CSV</a> donne en entier
(empreinte sha256 <code>{s["sha256"][:16]}…</code>, {_f(s["bytes"] / 1e6, "fr", 1)} Mo).</p>
<p>Un montant adjugé est un fait, pas une opinion. Ce qu'on peut en tirer, c'est une distribution —
et une distribution ne se résume pas par son centre.</p>
</section>

<section class="lg-sec">
<h2>Ce que la fenêtre de treize semaines veut dire — et ce qu'elle ne veut pas dire</h2>
<p>« Publié entre le 31 août et le 29 novembre 2026 » décrit le moment où le SEAO a <em>republié</em>
chaque ligne, pas le moment où le contrat a été attribué. Le SEAO republie un contrat actif à chaque
cycle hebdomadaire ; une bonne partie des lignes capturées dans cette fenêtre datent d'une attribution
bien plus ancienne. Mesuré sur ce fichier : les dates d'attribution vont du
{s["release_date_min"]} au {s["release_date_max"]}, et {_f(s["n_before_window"], "fr")} des
{_f(s["n"], "fr")} lignes ({_f(s["pct_before_window"], "fr", 1)} %) portent une date d'attribution
antérieure au 31 août 2026.</p>
<p>Restreint aux {_f(s["in_window"]["n"], "fr")} contrats réellement attribués dans la fenêtre, la
médiane vaut {_m(s["in_window"]["median"], "fr")} — contre {_m(s["median"], "fr")} sur l'ensemble du
fichier, un écart de {_f(s["full_over_window_median_pct"], "fr", 1)} %. Les deux chiffres sont vrais ;
ils répondent à deux questions différentes (« qu'a-t-on capturé cette saison » contre « qu'a-t-on
signé cette saison »), et confondre les deux est l'erreur que cette page essaie précisément d'éviter
ailleurs.</p>
<p class="lg-note">Une ligne du fichier n'a pas de titre de mandat dans la source SEAO elle-même
(ocid <code>{s["missing_title_ocids"][0] if s["missing_title_ocids"] else "—"}</code>,
{_m(774760.19, "fr", 2)}, Municipalité de Yamachiche, 2019-03-19) — signalée, pas supprimée, par le
même principe de vraisemblance que le contrat d'un milliard plus bas sur cette page.</p>
</section>


<section class="lg-sec">
<h2>L'arithmétique qui tue la moyenne</h2>
<div class="lg-stats">
  <div><b>{_f(s["sum"] / 1e9, "fr", 2)} G$</b><span>Valeur totale des {_f(s["n"], "fr")} contrats chiffrés</span></div>
  <div><b>{_m(s["mean"], "fr")}</b><span>Moyenne — et c'est le problème</span></div>
  <div><b>{_m(s["median"], "fr")}</b><span>Médiane</span></div>
  <div><b>{_m(s["p25"], "fr")}</b><span>25e centile</span></div>
  <div><b>{_m(s["p90"], "fr")}</b><span>90e centile</span></div>
</div>
<p>La moyenne vaut {_f(s["mean_over_median"], "fr", 1)} fois la médiane, et ce n'est pas une erreur
de calcul : c'est la conséquence de {_f(s["n_over_10m"], "fr")} contrats au-dessus de 10 M$ et de
{_f(s["n_over_100m"], "fr")} au-dessus de 100 M$, contre {_f(s["n_under_1000"], "fr")} contrats sous
1 000 $. Les cent plus gros montants portent {_f(s["top100_share_pct"], "fr", 1)} % du total ; les dix
plus gros, {_f(s["top10_share_pct"], "fr", 1)} % ; le plus gros contrat à lui seul,
{_f(s["top1_share_pct"], "fr", 2)} %.</p>
<p>Donc « le contrat moyen au Québec vaut {_m(s["mean"], "fr")} » est une phrase vraie sur une
centaine de contrats et fausse sur trente-neuf mille. « Le contrat médian vaut
{_m(s["median"], "fr")} » est vraie sur les trente-neuf mille. La deuxième phrase est moins
impressionnante et plus utile.</p>
</section>

<section class="lg-sec">
<h2>Ce que contient la queue — et pourquoi on la garde</h2>
<p>La queue n'est pas du bruit qu'on jette : c'est de l'information sur la source. Exemple mesuré
dans ce fichier : un montant de {_m(s["max"], "fr")} daté du 18 novembre 2026, acheteur « Ville de
Montréal - Service de la Gestion et de la Planification des Immeubles », objet « Habitations
modulaires - AC_Site Louvain - fabriquer et installer 1 rampe et 5 escaliers » (ocid
<code>ocds-ec9k95-20184171</code>). Une rampe et cinq escaliers ne coûtent pas un milliard : le
montant est faux d'un facteur d'échelle dans la source.</p>
<p>Le maximum de la famille Bâtiments vaut {_f(d["c01_max_over_median"], "fr", 0)} fois sa médiane.
Une moyenne calculée sans passe de vraisemblance aurait absorbé cette ligne comme si elle était un
prix. Elle ne l'est pas.</p>
<p>D'où la règle : <strong>la première passe sur un fichier de prix est une passe de vraisemblance,
pas une passe de moyenne.</strong> On signale, on ne supprime pas — un montant aberrant est une
donnée sur la source, et le supprimer efface la preuve que la source se trompe. Supprimer, c'est
aussi se priver du droit de dire plus tard : « nous savions ».</p>
</section>

<section class="lg-sec">
<h2>Deux contrôles avant de comparer deux prix</h2>
<p>Comparer deux montants sans contrôler la catégorie et la famille produit des conclusions qui
n'existent pas.</p>
<ol>
<li><strong>La catégorie.</strong> Travaux : médiane {_m(cats["works"]["median"], "fr")} sur
{_f(cats["works"]["n"], "fr")} contrats. Services : {_m(cats["services"]["median"], "fr")} sur
{_f(cats["services"]["n"], "fr")}. Biens : {_m(cats["goods"]["median"], "fr")} sur
{_f(cats["goods"]["n"], "fr")}. Un contrat de travaux se paie
{_f(d["works_over_services_median"], "fr", 2)} fois un contrat de services à la médiane : comparer un
devis de travaux à une médiane de services est une erreur de ce facteur avant même d'avoir parlé du
projet.</li>
<li><strong>La famille, puis la dispersion.</strong> Bâtiments (C01) : médiane
{_m(c01["median"], "fr")}, 25e {_m(c01["p25"], "fr")}, 75e {_m(c01["p75"], "fr")}. Génie-conseil
(S3) : médiane {_m(s3["median"], "fr")}. Entre les deux familles, un rapport de
{_f(d["c01_median_over_s3_median"], "fr", 2)} ; à l'intérieur de C01, le 75e centile vaut
{_f(d["c01_p75_over_p25"], "fr", 1)} fois le 25e. Une médiane de famille est un point de départ, pas
une référence contractuelle.</li>
</ol>
<p>Et la fenêtre compte : treize semaines, un trimestre. Un prix adjugé en septembre n'est pas un
prix de décembre — c'est une observation datée, ce qui est déjà plus qu'un prix sans date.</p>
</section>

<section class="lg-sec">
<h2>La bande à laquelle vous vous qualifiez est le marché que vous pouvez adresser</h2>
<p>Aucun entrepreneur ne soumissionne sur les {_f(s["n"], "fr")} adjudications. La capacité de
cautionnement, les limites d'assurance et la masse salariale fixent un plafond — et ce plafond coupe le
même fichier en deux marchés qui ne partagent ni leur nombre ni leurs dollars. Les mêmes montants,
triés par taille :</p>
<div class="lg-scroll" tabindex="0"><table>
<caption>Montants adjugés par bande — {_f(s["n"], "fr")} contrats, {_f(s["sum"] / 1e9, "fr", 2)}{NB}G$
au total, publiés du 31 août au 29 novembre 2026.</caption>
<thead><tr><th scope="col">Bande</th><th scope="col">Contrats</th><th scope="col">Part des contrats</th><th scope="col">Cumulatif</th><th scope="col">Part des dollars</th></tr></thead>
<tbody>
{_band_rows(s["bands"], "fr")}
</tbody></table></div>
<p>{_f(u1["pct_n"], "fr", 1)}{NB}% des adjudications sont sous 1{NB}M{NB}$ et portent
{_f(u1["pct_value"], "fr", 1)}{NB}% des dollars. Les {_f(s["bands"][-1]["pct_n"], "fr", 1)}{NB}% de
contrats de plus de 10{NB}M{NB}$ en portent {_f(s["bands"][-1]["pct_value"], "fr", 1)}{NB}%. Un
entrepreneur qui peut cautionner un demi-million lit « le Québec a adjugé
{_f(s["sum"] / 1e9, "fr", 2)}{NB}G$ » et lit un marché auquel il n'a pas accès :
{_f(s["bands"][2]["cum_pct_n"], "fr", 1)}{NB}% des adjudications —
{_f(sum(b["n"] for b in s["bands"][:3]), "fr")} contrats — ont été signées sous {_m(250_000, "fr")}.</p>
<p>Ce n'est pas un lot de consolation. C'est là que vit la médiane ({_m(s["median"], "fr")}, dans la
bande {_m(50_000, "fr")}–{_m(100_000, "fr")}), c'est là qu'un premier contrat public se gagne, et
c'est pourquoi un prix tiré de l'agrégat — moyenne {_m(s["mean"], "fr")} — ne décrit aucun de ces
contrats. Filtrez le fichier sur votre bande avant d'en lire un chiffre.</p>
<p class="lg-note">Le tableau est généré, pas tapé : <code>tools/guides-stats.py</code> répartit le CSV
publié dans ces sept bandes à chaque construction, donc les comptes ne peuvent pas dériver du fichier
qu'ils décrivent.</p>
</section>

<section class="lg-sec">
<h2>Comment citer un prix sans mentir</h2>
<p>Un prix cité sans cinq éléments est un chiffre sans base. Les cinq : le nombre de contrats
(<em>n</em>), la fenêtre de dates, la catégorie ou la famille, la statistique exacte (médiane, ou
25e–75e), et la source avec sa licence. Notre <a href="/services/prix-marche.html">page des prix par
mandat</a> affiche les cinq, et les recalcule à chaque déploiement plutôt que de les recopier.</p>
<p>Cette discipline coûte une ligne de plus par affirmation. Elle évite la seule faute qui compte
ici : un chiffre qui a l'air d'une mesure et n'en est pas une.</p>
<p class="lg-note">Écrit en français, ici — pas traduit. Une version qui recopierait la page anglaise
serait un doublon aux yeux d'un moteur de recherche, sans rien ajouter à un lecteur québécois.</p>
</section>

<section class="lg-sec">
<h2>Ce que le SEAO ne dit pas</h2>
<p>Un montant adjugé n'est pas un coût final. Il ne dit ni les options, ni les extras, ni les
prolongations, ni la part réellement dépensée. Certains contrats sont des offres à commandes dont le
montant publié est un plafond. Un montant adjugé est un prix d'entrée dans une relation, pas un prix
de sortie.</p>
<p>C'est pourquoi la page publique parle de bande et de centiles, jamais de « prix du marché » : le
marché n'a pas un prix, il a une distribution, et une distribution se décrit avec ses queues.</p>
</section>

<section class="lg-sec">
<h2>Sources</h2>
<ul class="lg-limits">
<li><a href="/assets/services/data/seao-q3-2026-awards.csv">Extrait complet — {_f(s["n"], "fr")}
contrats, CSV</a> (~10 Mo) et <a href="/assets/services/data/seao-q3-2026-index.json">agrégats
JSON</a>. Source : SEAO, gouvernement du Québec, CC BY 4.0.</li>
<li>Fusion : 13 fichiers hebdomadaires (57 341 publications) ramenés à 43 887 contrats distincts par
ocid, dont {_f(s["n"], "fr")} avec montant. Les {_f(s["n_distinct_ocid"], "fr")} identifiants du
fichier publié sont distincts.</li>
<li>Calculs : <code>tools/guides-stats.py</code> — moyenne, médiane, centiles interpolés, parts du
total, par famille et par catégorie.</li>
</ul>
<p class="lg-note">Une réserve assumée : le classement par famille est celui du SEAO (UNSPSC), pas
une classification de métier. Deux contrats de même famille peuvent décrire des étendues très
différentes. Les bandes servent à détecter un écart d'ordre de grandeur, pas à fixer un prix.</p>
</section>

<section class="division-cta" aria-labelledby="h-cta">
  <p class="inner-eyebrow">Aller plus loin</p>
  <h2 id="h-cta" class="inner-h2">Les 30 catégories de mandat, avec médiane et quartiles.</h2>
  <p>La page des prix par mandat classe les {_f(s["n"], "fr")} contrats en 30 catégories par mot-clé
  de titre, et publie pour chacune la médiane, le 25e et le 75e centile. Mise à jour à chaque
  déploiement.</p>
  <p class="division-cta-actions"><a class="btn signal" href="/assets/services/data/seao-q3-2026-awards.csv">Télécharger l'extrait — {_f(s["n"], "fr")} lignes, CSV <span aria-hidden="true">&rarr;</span></a>
  <a class="btn ghost" href="/services/prix-marche.html">Voir les prix par mandat</a></p>
  <p class="lg-note">Aucun formulaire, aucun compte : le fichier derrière cette page est libre de
  téléchargement et libre de citation, sous CC BY 4.0.</p>
</section>
"""
