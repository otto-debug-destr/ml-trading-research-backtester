"""Étape 1 du pré-enregistrement (docs/conception.md). Lancé une fois, résultats dans resultats/."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from algo_ia.donnees import charger_panel, charger_macro
from algo_ia.variables import construire
from algo_ia.modeles import walk_forward
from algo_ia.backtest import rendements, signal_depuis_proba
from algo_ia import stats

ANNEES = list(range(2012, 2027))
SORTIE = Path(__file__).parent / "resultats"
SORTIE.mkdir(exist_ok=True)

panel = charger_panel()
macro = charger_macro()
table, codes = construire(panel, macro)
test = table.Date >= "2012-01-01"

signaux = {
    "Acheter et garder": pd.Series(np.where(test, 1.0, np.nan), index=table.index),
    "Momentum 12 mois": pd.Series(np.where(test, np.sign(table.r250_brut), np.nan), index=table.index),
}
probas = {}
for nom, typ in [("Régression logistique", "logit"), ("IA LightGBM", "lgbm")]:
    probas[nom] = walk_forward(table, ANNEES, typ)
    signaux[nom] = signal_depuis_proba(probas[nom])

res, series = {}, {}
for nom, sig in signaux.items():
    port, det = rendements(table, sig)
    port2, _ = rendements(table, sig, mult_frais=2.0)
    series[nom] = port
    r = stats.resume(port)
    r["IC95_bas"], r["IC95_haut"] = stats.bootstrap_sharpe(port)
    r["sharpe_brut"] = stats.sharpe(det["brut"])
    r["frais_an_%"] = det["frais"].mean() * 252 * 100
    r["rotation_an"] = det["rotation_an"]
    r["sharpe_frais_x2"] = stats.sharpe(port2)
    r["sharpe_par_marche"] = {m: round(stats.sharpe(det["par_marche"][m]), 2)
                              for m in det["par_marche"].columns}
    res[nom] = r

df = pd.DataFrame(series).dropna()
sr_jour = [df[c].mean() / df[c].std() for c in df.columns]
ia = "IA LightGBM"
res[ia]["deflated_sharpe"] = stats.deflated_sharpe(df[ia], sr_jour)
meilleur_comp = max([c for c in df.columns if c != ia], key=lambda c: stats.sharpe(df[c]))
res[ia]["meilleur_comparateur"] = meilleur_comp
res[ia]["P(IA > meilleur comparateur)"] = stats.bootstrap_difference(df[ia], df[meilleur_comp])

m = table.cible.notna() & probas[ia].notna()
res[ia]["precision_direction_%"] = float(((probas[ia][m] > 0.5) == (table.cible[m] == 1)).mean() * 100)
res[ia]["part_jours_hausse_%"] = float(table.cible[m].mean() * 100)
res[ia]["sharpe_par_annee"] = {int(a): round(stats.sharpe(g), 2)
                               for a, g in series[ia].groupby(series[ia].index.year)}

# Verdict pré-enregistré
r = res[ia]
crit = {
    "Sharpe net > 0 et IC95 bas > 0": r["sharpe"] > 0 and r["IC95_bas"] > 0,
    f"Bat le meilleur comparateur ({meilleur_comp})": r["sharpe"] > stats.sharpe(df[meilleur_comp]),
    "Deflated Sharpe > 0,95": r["deflated_sharpe"] > 0.95,
}
res["VERDICT_ETAPE_1"] = {"criteres": crit, "passe": all(crit.values())}

(SORTIE / "etape1.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=float))
pd.DataFrame(series).to_csv(SORTIE / "etape1_rendements_quotidiens.csv")
pd.DataFrame({"Date": table.Date, "marche": table.marche, "p_ia": probas[ia],
              "p_logit": probas["Régression logistique"]}).dropna().to_csv(SORTIE / "etape1_probas.csv",
                                                                          index=False)

cols = ["sharpe", "IC95_bas", "IC95_haut", "sharpe_brut", "sharpe_frais_x2", "rend_an_%", "vol_an_%",
        "dd_max_%", "frais_an_%", "rotation_an"]
print(pd.DataFrame({k: {c: v[c] for c in cols} for k, v in res.items() if k != "VERDICT_ETAPE_1"}).T.round(2))
print(json.dumps({k: res[ia][k] for k in ["deflated_sharpe", "P(IA > meilleur comparateur)",
                                          "precision_direction_%", "part_jours_hausse_%",
                                          "sharpe_par_annee", "sharpe_par_marche"]},
                 indent=1, ensure_ascii=False))
print(json.dumps(res["VERDICT_ETAPE_1"], indent=1, ensure_ascii=False))
