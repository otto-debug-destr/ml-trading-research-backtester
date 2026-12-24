"""Amendement « ML EURUSD sessions » (26/11/2026).

Règle primaire remplacée : au lieu de la cassure 1re heure, l'effet de session de Breedon & Ranaldo sur EURUSD
(jambe « matin » : vente 02:00 → 08:00 New York ; jambe « après-midi » : achat 08:00 → 16:00 New York ;
ouvertures de bougies 1 h, vente au bid, achat à l'ask, commission 0,30 bp par côté). Chaque jambe = 1 trade.
Le ML (méta-étiquetage, même pipeline, mêmes modèles, seuils, zones, critères) décide de prendre ou non chaque jambe.

Différences assumées avec le protocole v1.5, écrites AVANT de voir les résultats ML :
- sortie au temps (règle du papier), pas de triple barrière ; cible = P&L net de la jambe > 0 ;
- sigma = EWMA (demi-vie 20, min 40) des rendements passés de la même jambe, sert seulement à la taille ;
- porte 0 : 8 sous-ensembles (jambe ×2, annonce ×2, VIX ×2, dollar 5 j ×2), Bonferroni 0,05/8, + clause brut-coût ;
- achat-conservation = EURUSD seul ; N d'essais du Deflated Sharpe = 44 + 2 (candidats) + 12 = 58 ;
- RÉSERVE : la règle seule a déjà été regardée sur 2015-2026 (test des candidats) → les zones B et C ne sont plus
  hors échantillon pour la RÈGLE, seulement pour le FILTRE ML. Le vrai hors échantillon reste la démo.
"""
import json
import sys
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import porte0 as P0
from . import protocole as P
from . import zones as Z
from .contexte import (annonces, cpi_publie, dollar_horaire, joindre_asof, macro_quotidienne, or_session_precedente,
                       variables_annonces, variables_dollar)
from .donnees import charger_marche
from .table import _fin_de_mois, _indicateurs_horaires

RACINE = Path(__file__).resolve().parents[1]
SORTIE = RACINE / "resultats" / "ml_eurusd_sessions"
NY = ZoneInfo("America/New_York")
COMM = 0.30e-4
JAMBES = {"matin": (2, 8, -1), "apres_midi": (8, 16, 1)}


def _utc(jour, hh):
    return pd.Timestamp.combine(jour.date(), time(hh)).tz_localize(NY).tz_convert("UTC").as_unit("ns")


def construire() -> pd.DataFrame:
    p = P.charger()
    d = charger_marche(p["donnees"]["marches"]["EURUSD"]["fichier"])
    d.index = d.index.as_unit("ns")
    d["spread"] = d["spread"].ffill()
    ind = _indicateurs_horaires(d)
    pos = {t: k for k, t in enumerate(d.index)}
    act, bo, ao, mo, spr = (d[c].to_numpy() for c in ("active", "bo", "ao", "mo", "spread"))
    lignes = []
    for jour in pd.bdate_range(d.index[0].normalize().tz_localize(None), d.index[-1].normalize().tz_localize(None)):
        for nom, (h0, h1, sens) in JAMBES.items():
            t0, t1 = _utc(jour, h0), _utc(jour, h1)
            e, x = pos.get(t0), pos.get(t1)
            if e is None or x is None or e == 0 or not (act[e] and act[x]):
                continue
            pe = ao[e] if sens > 0 else bo[e]
            ps = bo[x] if sens > 0 else ao[x]
            pnl_px = (ps - pe) * sens
            demi = 0.5 * (spr[e] + spr[x])
            net = pnl_px / pe - 2 * COMM
            lignes.append({"marche": "EURUSD", "classe": "change", "jour": jour.date(), "session": nom,
                           "ete_us": int(bool(_utc(jour, 12).tz_convert(NY).dst())), "t_signal": d.index[e - 1],
                           "t_entree": t0, "t_sortie": t1, "sens": sens, "prix_entree": pe, "prix_sortie": ps,
                           "r_milieu": np.log(mo[x] / mo[e]) * sens, "pnl_brut_frac": (pnl_px + demi) / pe,
                           "cout_spread_frac": demi / pe, "cout_commission_frac": 2 * COMM, "pnl_net_frac": net,
                           "cible": int(net > 0), "ambigu": 0, "_i": e - 1})
    t = pd.DataFrame(lignes).sort_values("t_entree").reset_index(drop=True)
    # sigma : EWMA des rendements passés de la même jambe (la jambe courante exclue)
    t["sigma"] = np.nan
    for nom in JAMBES:
        m = t["session"] == nom
        s2 = (t.loc[m, "r_milieu"] ** 2).ewm(halflife=20, min_periods=40).mean().shift(1)
        t.loc[m, "sigma"] = np.sqrt(s2)
    # jambe précédente (quelle qu'elle soit), terminée au plus tard à l'entrée
    t["_r_prec"] = t["r_milieu"].shift(1)
    t.loc[t["t_sortie"].shift(1) > t["t_entree"], "_r_prec"] = np.nan
    t = t[t["sigma"].notna()].reset_index(drop=True)
    i = t.pop("_i").to_numpy()
    sg = t["sigma"].to_numpy()
    g = {c: ind[c].to_numpy()[i] for c in ind.columns}
    t["v_r_1h"], t["v_r_4h"], t["v_r_1j"], t["v_r_5j"] = (g[c] / sg for c in ("r_1h", "r_4h", "r_1j", "r_5j"))
    t["v_vol_24h"], t["v_vol_5j"] = g["vol_24h"] / sg, g["vol_5j"] / sg
    t["v_ratio_vol"] = np.where(g["vol_5j"] > 0, g["vol_24h"] / g["vol_5j"], np.nan)
    t["v_spread_bps_24h"] = g["spread_bps_24h"]
    t["v_dist_haut_20j"] = np.log(g["mc"] / g["haut_20j"]) / sg
    t["v_dist_bas_20j"] = np.log(g["mc"] / g["bas_20j"]) / sg
    t["v_r_jambe_prec"] = t.pop("_r_prec") / sg
    t["v_jour_semaine"] = pd.to_datetime(t["jour"]).dt.weekday
    t["v_fin_de_mois"] = _fin_de_mois(t["jour"]).to_numpy()
    return _contexte(t)


def _contexte(t: pd.DataFrame) -> pd.DataFrame:
    t["t_entree"] = pd.to_datetime(t["t_entree"]).dt.as_unit("ns")
    t["t_sortie"] = pd.to_datetime(t["t_sortie"]).dt.as_unit("ns")
    t["t_signal"] = pd.to_datetime(t["t_signal"]).dt.as_unit("ns")
    t = t.join(variables_annonces(t, annonces(), t["t_entree"], t["t_sortie"]))
    for tab in macro_quotidienne() + [cpi_publie(), or_session_precedente()]:
        t = t.join(joindre_asof(t, tab))
    v = variables_dollar(dollar_horaire()["sans_EURUSD"])
    v.index = v.index.as_unit("ns")
    m = pd.merge_asof(t[["t_signal"]].reset_index().sort_values("t_signal"),
                      v.reset_index().rename(columns={"t": "_t_usd"}).sort_values("_t_usd"),
                      left_on="t_signal", right_on="_t_usd", direction="backward").set_index("index")
    for c in m.columns.drop("t_signal"):
        t[c] = m[c]
    t["dispo_usd"] = t.pop("_t_usd") + pd.Timedelta(hours=1)
    t["dispo_max"] = t[[c for c in t.columns if c.startswith("dispo_")]].max(axis=1)
    if not (t["dispo_max"] <= t["t_entree"]).all():
        raise AssertionError("donnée économique postérieure à l'entrée")
    return t


def sous_ensembles(t):
    ann = t["jour"].isin(set(annonces()["jour"]))
    haut, hausse = t["v_vix_rang"] >= 2 / 3, t["v_usd_z5j"] > 0
    return {"jambe=matin": t["session"] == "matin", "jambe=apres_midi": t["session"] == "apres_midi",
            "annonce=oui": ann, "annonce=non": ~ann, "vix=tiers_haut": haut, "vix=reste": ~haut,
            "dollar5j=hausse": hausse, "dollar5j=baisse": ~hausse}


def _brancher():
    """Redirige le pipeline vers ce dossier, avec EURUSD seul pour l'achat-conservation."""
    SORTIE.mkdir(parents=True, exist_ok=True)
    Z.SORTIE = SORTIE
    P0.SORTIE = SORTIE
    P0.sous_ensembles = sous_ensembles
    Z.N_ESSAIS_TOTAL = 58
    vrai = P.charger

    def charger_eurusd(verifier=True):
        p = vrai(verifier)
        p["donnees"]["marches"] = {"EURUSD": p["donnees"]["marches"]["EURUSD"]}
        return p
    P.charger = charger_eurusd


def _ecrire(nom, obj):
    (SORTIE / nom).write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=float))


def main(etape="tout"):
    _brancher()
    f = SORTIE / "trades.parquet"
    if etape in ("tout", "table") or not f.exists():
        t = construire()
        t.to_parquet(f, index=False)
        dev = t[pd.to_datetime(t["jour"]) < "2017-01-01"]
        print(f"table : {len(t)} jambes, dev {len(dev)}, variables {sum(c.startswith('v_') for c in t.columns)}, "
              f"manquant dev max {dev[[c for c in t.columns if c.startswith('v_')]].isna().mean().max():.3f}")
    t = pd.read_parquet(f)
    r0 = P0.evaluer(t)
    r0["sous_ensembles"].to_csv(SORTIE / "porte0_sous_ensembles.csv", index=False)
    _ecrire("porte0.json", {k: v for k, v in r0.items() if k != "sous_ensembles"})
    print(r0["sous_ensembles"].round(4).to_string())
    print("clause brute", r0["clause_brute"], "CONTINUER", r0["continuer"])
    if not r0["continuer"]:
        print("PORTE 0 ÉCHOUÉE : arrêt avant le ML (règle du protocole)")
        return
    a = Z.zone_A(t)
    print("ZONE A", json.dumps({k: a.get(k) for k in ("passe", "choix", "regle_wf", "diagnostics", "raison")},
                               ensure_ascii=False, default=float, indent=1))
    if not a.get("passe"):
        return
    b = Z.zone_B(t)
    print("ZONE B", json.dumps(b, ensure_ascii=False, default=float, indent=1))
    if not b.get("passe"):
        return
    c = Z.zone_C(t)
    print("ZONE C", json.dumps(c, ensure_ascii=False, default=float, indent=1))


if __name__ == "__main__":
    main(*(sys.argv[1:] or ["tout"]))
