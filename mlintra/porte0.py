"""Porte 0 (protocole v1.3) : la règle seule montre-t-elle quelque chose en dev, avant tout ML ?

Refuse de tourner tant que les coûts mesurés ne sont pas figés dans le protocole (clé `couts.figes` = true).
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import protocole as P
from . import stats as ST
from .contexte import annonces

SORTIE = Path(__file__).resolve().parents[1] / "resultats" / "ml_intraday"
FIN_DEV = "2017-01-01"


class CoutsNonFiges(RuntimeError):
    pass


def sous_ensembles(t: pd.DataFrame) -> dict:
    jours_annonce = set(annonces()["jour"])
    ann = t["jour"].isin(jours_annonce)
    s = {}
    for v in ("Asie", "Europe", "US"):
        s[f"session={v}"] = t["session"] == v
    for v in ("change", "metaux", "energie", "indices"):
        s[f"classe={v}"] = t["classe"] == v
    s["annonce=oui"], s["annonce=non"] = ann, ~ann
    haut = t["v_vix_rang"] >= 2 / 3
    s["vix=tiers_haut"], s["vix=reste"] = haut, ~haut
    hausse = t["v_usd_z5j"] > 0
    s["dollar5j=hausse"], s["dollar5j=baisse"] = hausse, ~hausse
    s["sens=achat"], s["sens=vente"] = t["sens"] > 0, t["sens"] < 0
    return s


def evaluer(t: pd.DataFrame) -> dict:
    dev = t[pd.to_datetime(t["jour"]) < FIN_DEV]
    g = dev["jour"].astype(str).to_numpy()
    lignes = []
    ss = sous_ensembles(dev)
    seuil_p = 0.05 / len(ss)
    for nom, masque in ss.items():
        x = dev.loc[masque, "pnl_net_frac"].to_numpy() * 1e4
        mu, tt = ST.t_regroupe(x, g[masque.to_numpy()])
        lignes.append({"sous_ensemble": nom, "n": int(masque.sum()), "moyenne_nette_bps": mu, "t_regroupe": tt,
                       "p": ST.p_bilateral(tt), "passe": bool(mu > 0 and ST.p_bilateral(tt) < seuil_p)})
    cout_moyen = (dev["cout_spread_frac"] + dev["cout_commission_frac"]).mean()
    x = (dev["pnl_brut_frac"] - cout_moyen).to_numpy() * 1e4
    mu, tt = ST.t_regroupe(x, g)
    clause_brute = bool(mu > 0 and tt >= 2)
    tab = pd.DataFrame(lignes)
    return {"sous_ensembles": tab, "seuil_p": seuil_p, "clause_brute": {"brut_moins_cout_bps": mu, "t": tt,
            "passe": clause_brute}, "continuer": bool(tab["passe"].any() or clause_brute), "n_dev": len(dev)}


def lancer():
    p = P.charger()
    if not p.get("couts", {}).get("figes", False):
        raise CoutsNonFiges("porte 0 refusée : commissions et spreads broker mesurés pas encore figés dans le protocole")
    t = pd.read_parquet(SORTIE / "trades_base.parquet")
    r = evaluer(t)
    SORTIE.mkdir(parents=True, exist_ok=True)
    r["sous_ensembles"].to_csv(SORTIE / "porte0_sous_ensembles.csv", index=False)
    (SORTIE / "porte0.json").write_text(json.dumps({k: v for k, v in r.items() if k != "sous_ensembles"}, indent=2,
                                                   ensure_ascii=False, default=float))
    return r
