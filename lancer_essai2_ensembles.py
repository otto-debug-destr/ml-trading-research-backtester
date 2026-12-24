"""Essai 2 (docs/conception.md, section « Essai 2 ») : ensemble classifiers.
Même protocole que l'étape 1. Lancé une fois, résultats dans resultats/essai2_*."""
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

panel = charger_panel()
macro = charger_macro()
table, codes = construire(panel, macro)
test = table.Date >= "2012-01-01"

signaux = {
    "Acheter et garder": pd.Series(np.where(test, 1.0, np.nan), index=table.index),
    "Momentum 12 mois": pd.Series(np.where(test, np.sign(table.r250_brut), np.nan), index=table.index),
}
probas = {}
for nom, typ in [("Régression logistique", "logit"), ("IA LightGBM", "lgbm"),
                 ("Forêt aléatoire", "foret"), ("Extra Trees", "extra")]:
    probas[nom] = walk_forward(table, ANNEES, typ)
    print("fini :", nom, flush=True)
probas["Vote souple"] = (probas["Régression logistique"] + probas["IA LightGBM"]
                         + probas["Forêt aléatoire"]) / 3
for nom, p in probas.items():
    signaux[nom] = signal_depuis_proba(p)

# Contrôle : logit et LightGBM doivent reproduire l'étape 1.
anc = pd.read_csv(SORTIE / "etape1_probas.csv", parse_dates=["Date"])
chk = table[["Date", "marche"]].assign(p_ia=probas["IA LightGBM"],
                                       p_logit=probas["Régression logistique"]).dropna()
chk = chk.merge(anc, on=["Date", "marche"], suffixes=("", "_e1"))
ecart_repro = {"lgbm": float((chk.p_ia - chk.p_ia_e1).abs().max()),
               "logit": float((chk.p_logit - chk.p_logit_e1).abs().max()), "lignes": len(chk)}
print("reproduction étape 1 (écart max des probas) :", ecart_repro, flush=True)
assert ecart_repro["lgbm"] < 1e-6 and ecart_repro["logit"] < 1e-6 and ecart_repro["lignes"] == len(anc), \
    "Les données ont changé depuis l'étape 1 : arrêt avant tout résultat."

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
sr_jour = [df[c].mean() / df[c].std() for c in df.columns]   # 7 essais
assert len(sr_jour) == 7, sr_jour
comparateurs = ["Acheter et garder", "Momentum 12 mois", "Régression logistique"]
meilleur_comp = max(comparateurs, key=lambda c: stats.sharpe(df[c]))
m_cible = table.cible.notna()

verdicts = {}
for ia in ["Forêt aléatoire", "Extra Trees", "Vote souple"]:
    r = res[ia]
    r["deflated_sharpe"] = stats.deflated_sharpe(df[ia], sr_jour)
    r["meilleur_comparateur"] = meilleur_comp
    r["P(modèle > meilleur comparateur)"] = stats.bootstrap_difference(df[ia], df[meilleur_comp])
    mm = m_cible & probas[ia].notna()
    r["precision_direction_%"] = float(((probas[ia][mm] > 0.5) == (table.cible[mm] == 1)).mean() * 100)
    r["part_jours_hausse_%"] = float(table.cible[mm].mean() * 100)
    r["sharpe_par_annee"] = {int(a): round(stats.sharpe(g), 2)
                             for a, g in series[ia].groupby(series[ia].index.year)}
    crit = {
        "Sharpe net > 0 et IC95 bas > 0": bool(r["sharpe"] > 0 and r["IC95_bas"] > 0),
        f"Bat le meilleur comparateur ({meilleur_comp})": bool(r["sharpe"] > stats.sharpe(df[meilleur_comp])),
        "Deflated Sharpe > 0,95 (7 essais)": bool(r["deflated_sharpe"] > 0.95),
    }
    verdicts[ia] = {"criteres": crit, "passe": all(crit.values())}
res["VERDICTS_ESSAI_2"] = verdicts
res["reproduction_etape1"] = ecart_repro

(SORTIE / "essai2_ensembles.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=float))
pd.DataFrame(series).to_csv(SORTIE / "essai2_rendements_quotidiens.csv")
pd.DataFrame({"Date": table.Date, "marche": table.marche,
              **{f"p_{k}": v for k, v in probas.items()}}).dropna().to_csv(
    SORTIE / "essai2_probas.csv", index=False)

cols = ["sharpe", "IC95_bas", "IC95_haut", "sharpe_brut", "sharpe_frais_x2", "rend_an_%", "dd_max_%",
        "frais_an_%", "rotation_an"]
print(pd.DataFrame({k: {c: v[c] for c in cols} for k, v in res.items() if k in series}).T.round(2))
for ia in verdicts:
    print(ia, json.dumps({k: res[ia][k] for k in ["deflated_sharpe", "P(modèle > meilleur comparateur)",
                                                  "precision_direction_%", "part_jours_hausse_%"]},
                         ensure_ascii=False))
print(json.dumps(verdicts, indent=1, ensure_ascii=False))
