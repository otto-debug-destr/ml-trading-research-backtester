"""Rapport HTML autonome (graphiques SVG intégrés, aucun accès Internet nécessaire)."""
import html
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "resultats/rapports"

CSS = """
:root{--fond:#f7f7f5;--carte:#fff;--texte:#1d1d1f;--doux:#6b6b70;--ligne:#e3e3e0;
--strat:#2457d6;--ref:#9a9aa0;--vert:#1a7f4b;--rouge:#c0362c;--jaune:#9a6b00}
@media (prefers-color-scheme:dark){:root{--fond:#141416;--carte:#1d1d20;--texte:#ededf0;--doux:#9a9aa3;
--ligne:#2e2e33;--strat:#7aa2ff;--ref:#6d6d75;--vert:#4cc38a;--rouge:#ff7b72;--jaune:#e3b341}}
*{box-sizing:border-box}body{margin:0;background:var(--fond);color:var(--texte);
font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 10px}
.sous{color:var(--doux);font-size:13px}
.verdict{padding:14px 16px;border-radius:10px;margin:18px 0;background:var(--carte);
border-left:5px solid var(--doux);font-weight:600}
.v-prometteur{border-color:var(--vert)}.v-perdant,.v-invalide{border-color:var(--rouge)}
.v-non_prouve,.v-insuffisant{border-color:var(--jaune)}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
.kpi{background:var(--carte);border:1px solid var(--ligne);border-radius:10px;padding:10px 12px}
.kpi b{display:block;font-size:20px;font-variant-numeric:tabular-nums}.kpi>span{color:var(--doux);font-size:12px}
.carte{background:var(--carte);border:1px solid var(--ligne);border-radius:10px;padding:12px;overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:13px;font-variant-numeric:tabular-nums}
th,td{padding:5px 8px;border-bottom:1px solid var(--ligne);text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}th{color:var(--doux);font-weight:500}
.pos{color:var(--vert)}.neg{color:var(--rouge)}
.leg{font-size:12px;color:var(--doux)}.leg i{display:inline-block;width:14px;height:3px;margin:0 4px 3px 10px;vertical-align:middle}
svg text{fill:var(--doux);font-size:11px}
"""


def _courbe(series, couleurs, hauteur=260, pct=True):
    """series : dict nom -> pd.Series (index date). Retourne un SVG."""
    L, H, g, d, h_, b = 1000, hauteur, 56, 10, 10, 24
    toutes = pd.concat(series.values())
    t0, t1 = toutes.index.min(), toutes.index.max()
    vmin, vmax = float(toutes.min()), float(toutes.max())
    if vmax == vmin:
        vmax = vmin + 1
    X = lambda t: g + (t - t0) / (t1 - t0) * (L - g - d)
    Y = lambda v: h_ + (vmax - v) / (vmax - vmin) * (H - h_ - b)
    out = [f'<svg viewBox="0 0 {L} {H}" width="100%" role="img">']
    for k in range(5):
        v = vmin + (vmax - vmin) * k / 4
        y = Y(v)
        lab = f"{v * 100:+.0f} %" if pct else f"{v:.2f}"
        out.append(f'<line x1="{g}" x2="{L - d}" y1="{y:.1f}" y2="{y:.1f}" stroke="var(--ligne)"/>'
                   f'<text x="{g - 6}" y="{y + 4:.1f}" text-anchor="end">{lab}</text>')
    for an in range(t0.year + 1, t1.year + 1, max(1, (t1.year - t0.year) // 8)):
        x = X(pd.Timestamp(f"{an}-01-01"))
        out.append(f'<text x="{x:.1f}" y="{H - 6}" text-anchor="middle">{an}</text>')
    if vmin < 0 < vmax:
        out.append(f'<line x1="{g}" x2="{L - d}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="var(--doux)" stroke-dasharray="3 3"/>')
    for nom, s in series.items():
        s = s.iloc[:: max(1, len(s) // 1500)]
        pts = " ".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in s.items())
        out.append(f'<polyline fill="none" stroke="{couleurs[nom]}" stroke-width="1.6" points="{pts}"/>')
    out.append("</svg>")
    return "".join(out)


def _f(v, fmt="{:.2f}", signe=False):
    if v is None or (isinstance(v, float) and (np.isnan(v))):
        return "–"
    if isinstance(v, float) and np.isinf(v):
        return "∞"
    s = (("{:+" + fmt[2:]) if signe else fmt).format(v)
    cls = "pos" if signe and v > 0 else ("neg" if signe and v < 0 else "")
    return f'<span class="{cls}">{s}</span>' if cls else s


def _table(df, colonnes):
    """colonnes : liste (colonne, titre, format, signe)."""
    t = ["<table><tr><th></th>" + "".join(f"<th>{html.escape(ti)}</th>" for _, ti, _, _ in colonnes) + "</tr>"]
    for idx, row in df.iterrows():
        t.append(f"<tr><td>{html.escape(str(idx))}</td>" +
                 "".join(f"<td>{_f(row[c], fm, sg)}</td>" for c, _, fm, sg in colonnes) + "</tr>")
    return "".join(t) + "</table>"


def ecrire(R):
    r = R["res"]
    cle, texte = R["verdict"]
    eq = R["port"].cumsum()
    dd = eq - eq.cummax()
    # Pour comparer à risque égal : les deux séries ramenées à 10 %/an de volatilité.
    a_risque_egal = lambda s: (s * (0.10 / (s.std() * np.sqrt(252))) if s.std() > 0 else s).cumsum()
    eq_v, eq_bh_v = a_risque_egal(R["port"]), a_risque_egal(R["bh"])
    doc = (R["classe"].__doc__ or "").strip()
    kpis = [
        ("Sharpe net", _f(r["sharpe"], signe=True)),
        ("IC 95 % du Sharpe", f"{r['IC95_bas']:+.2f} à {r['IC95_haut']:+.2f}"),
        ("Rendement / an", _f(r["rend_an_%"], "{:.1f} %", True)),
        ("Perte max", _f(r["dd_max_%"], "{:.1f} %")),
        ("Trades", f"{r['trades']:,}".replace(",", " ")),
        ("Trades gagnants", _f(r["gagnants_%"], "{:.0f} %")),
        ("Profit factor", _f(r["profit_factor"])),
        ("Frais / an", _f(r["frais_an_%"], "{:.2f} %")),
        ("Sharpe avant frais", _f(r["sharpe_brut"], signe=True)),
        ("Acheter-et-garder", _f(r["sharpe_acheter_garder"], signe=True)),
        ("Deflated Sharpe", f"{r['deflated_sharpe']:.2f} ({r['essais']} essai{'s' if r['essais'] > 1 else ''})"),
        ("Temps en position", _f(r["expo_moy_%"], "{:.0f} %")),
    ]
    tr = R["trades"]
    dern = ""
    if len(tr):
        x = tr.sort_values("sortie").tail(40).iloc[::-1].copy()
        x["sens"] = x.sens.map({1: "achat", -1: "vente"})
        x["pnl_%"] = x.pnl * 100
        x.index = [f"{m} · {pd.Timestamp(e):%Y-%m-%d %H:%M}" for m, e in zip(x.marche, x.entree)]
        x["sortie_txt"] = [f"{pd.Timestamp(s):%Y-%m-%d %H:%M}" for s in x.sortie]
        dern = "<table><tr><th>Marché · entrée</th><th>Sortie</th><th>Sens</th><th>Prix entrée</th>" \
               "<th>Prix sortie</th><th>Taille</th><th>Résultat</th><th>Motif</th></tr>" + "".join(
            f"<tr><td>{html.escape(i)}</td><td>{row.sortie_txt}</td><td>{row.sens}</td>"
            f"<td>{row.prix_entree:.5g}</td><td>{row.prix_sortie:.5g}</td><td>{row.taille:.2f}</td>"
            f"<td>{_f(row['pnl_%'], '{:.2f} %', True)}</td><td>{html.escape(row.motif)}</td></tr>"
            for i, row in x.iterrows()) + "</table>"
    triche = "".join(f"<p class='neg'>⚠️ {html.escape(t)}</p>" for t in R["triche"]) or \
        "<p>✓ Contrôle anti-triche passé : aucun ordre ne change quand on retire les données futures.</p>"
    titre = html.escape(R["nom"]) + (" — EXAMEN FINAL (marchés scellés)" if R["examen_final"] else "")
    corps = f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(R['nom'])}</title>
<style>{CSS}</style></head><body><main>
<h1>{titre}</h1>
<div class="sous">{html.escape(doc)}</div>
<div class="sous">Bougies {R['classe'].unite} · {R['debut']} → {R['fin']} · {len(R['marches'])} marchés ·
fichier {html.escape(Path(R['fichier']).name)} (version {R['empreinte']}) · lancé le {datetime.now():%d/%m/%Y %H:%M}</div>
<div class="verdict v-{cle}">{html.escape(texte)}</div>
<div class="kpis">{''.join(f'<div class="kpi"><b>{v}</b><span>{k}</span></div>' for k, v in kpis)}</div>
<h2>Comparaison à risque égal</h2>
<div class="carte"><div class="sous">Les deux courbes sont ramenées à 10 %/an de volatilité : on compare
la qualité, pas la taille des positions.</div><div class="leg"><i style="background:var(--strat)"></i>Stratégie après frais
<i style="background:var(--ref)"></i>Acheter-et-garder</div>
{_courbe({'s': eq_v, 'b': eq_bh_v}, {'s': 'var(--strat)', 'b': 'var(--ref)'})}</div>
<h2>Gains cumulés réels de la stratégie (en % du capital, marchés à poids égaux)</h2>
<div class="carte">{_courbe({'s': eq}, {'s': 'var(--strat)'}, 200)}</div>
<h2>Perte depuis le dernier sommet</h2>
<div class="carte">{_courbe({'d': dd}, {'d': 'var(--rouge)'}, 160)}</div>
<h2>Par marché</h2><div class="carte">{_table(R['marches'], [
        ('sharpe', 'Sharpe', '{:.2f}', True), ('rend_an_%', 'Rend./an', '{:.1f} %', True),
        ('dd_max_%', 'Perte max', '{:.1f} %', False), ('trades', 'Trades', '{:.0f}', False),
        ('gagnants_%', 'Gagnants', '{:.0f} %', False), ('profit_factor', 'Profit f.', '{:.2f}', False),
        ('acheter_garder', 'Sharpe acheter-garder', '{:.2f}', True)])}</div>
<h2>Par année</h2><div class="carte">{_table(R['annees'], [
        ('sharpe', 'Sharpe', '{:.2f}', True), ('rend_%', 'Rendement', '{:.1f} %', True),
        ('acheter_garder_%', 'Acheter-garder', '{:.1f} %', True)])}</div>
<h2>Contrôle anti-triche</h2><div class="carte">{triche}</div>
<h2>40 derniers trades</h2><div class="carte">{dern or '<p>Aucun trade.</p>'}</div>
<h2>Comment lire</h2><div class="carte sous">
<p><b>Sharpe</b> : gain moyen divisé par l'irrégularité des gains, sur un an. 0 = rien, 0,5 = correct,
1 = très bon, au-dessus de 2 sur des années = suspect. <b>IC 95 %</b> : la fourchette où se trouve
probablement le vrai Sharpe ; si elle contient 0, le résultat peut être de la chance.
<b>Deflated Sharpe</b> : probabilité que l'avantage soit réel, en tenant compte du nombre de versions testées
de cette idée. Au-dessus de 0,95 = convaincant.</p>
<p>Exécution : décision à la clôture, ordre exécuté à la bougie suivante ; stop prioritaire si stop et objectif
sont touchés dans la même bougie ; demi-spread réel payé à chaque entrée et sortie. Non inclus : frais de
financement de nuit (swap), glissement en cas de forte volatilité.</p></div>
</main></body></html>"""
    DOSSIER.mkdir(parents=True, exist_ok=True)
    nomf = "".join(ch if ch.isalnum() else "_" for ch in R["nom"].lower())[:40]
    chemin = DOSSIER / f"{nomf}{'_EXAMEN' if R['examen_final'] else ''}_{datetime.now():%Y%m%d_%H%M%S}.html"
    chemin.write_text(corps, encoding="utf-8")
    return chemin
