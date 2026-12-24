"""Phase 3 : 4 stratégies documentées (protocole docs/strategies_phase3_protocole.md, figé avant résultat).
Usage : python -m mlintra.strategies_phase3
"""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import ml_momentum as MM
from . import ml_momentum2 as M2
from . import portefeuille as PF
from . import protocole as P
from . import stats as ST
from .donnees import charger_marche

RACINE = Path(__file__).resolve().parents[1]
SORTIE = RACINE / "resultats" / "strategies_phase3"
DOC = RACINE / "docs" / "strategies_phase3_protocole.md"
N_ESSAIS = 89
PERIODES = {"dev": ("2009-01-01", "2016-12-31"), "B": ("2017-01-01", "2021-12-31"), "C": ("2022-01-01", "2026-04-30")}


def _verifier():
    attendu = (RACINE / "docs" / "strategies_phase3_protocole.sha256").read_text().split()[0]
    if hashlib.sha256(DOC.read_bytes()).hexdigest() != attendu:
        raise P.ProtocoleModifie("protocole phase 3 modifié après gel")


def signal_ema(t: pd.DataFrame) -> np.ndarray:
    """Moyenne des signes de 3 croisements EMA sur clôtures journalières milieu, jusqu'au jour d'entrée inclus."""
    p = P.charger()
    out = np.full(len(t), np.nan)
    for m, cfg in p["donnees"]["marches"].items():
        k = (t["marche"] == m).to_numpy()
        if not k.any():
            continue
        j = MM._jours(charger_marche(cfg["fichier"]), m, p)
        c = j["mc"]
        s = sum(np.sign(c.ewm(span=a, adjust=False).mean() - c.ewm(span=b, adjust=False).mean())
                for a, b in ((8, 24), (16, 48), (32, 96))) / 3
        s.index = j["t_cloture"]
        out[k] = s.reindex(pd.DatetimeIndex(t.loc[k, "t_entree"])).to_numpy()
    return out


def strategies(t: pd.DataFrame) -> dict:
    """Renvoie {nom: (table de trades, tailles)}."""
    r0 = t["sens"].to_numpy()
    # S1 momentum transversal
    mois = pd.to_datetime(t["jour"]).dt.to_period("M")
    sens1, garde1 = np.zeros(len(t)), np.zeros(len(t), bool)
    for _, idx in t.groupby(mois).groups.items():
        g = t.loc[idx, "v_r_12m_moins_1"].dropna().sort_values()
        k = len(g) // 3
        if k == 0:
            continue
        for i in g.index[:k]:
            sens1[i], garde1[i] = -1, True
        for i in g.index[-k:]:
            sens1[i], garde1[i] = 1, True
    sens1 = np.where(garde1, sens1, r0)
    # S2 portage du change
    pa = t["_portage_achat"].fillna(0).to_numpy()
    fx = t["marche"].isin(["EURUSD", "USDJPY", "AUDUSD"]).to_numpy()
    garde2 = fx & (np.abs(pa) >= 0.0025)
    sens2 = np.where(garde2, np.sign(pa), r0)
    # S3 tendance multi-vitesses
    e = signal_ema(t)
    garde3 = np.isfinite(e) & (e != 0)
    sens3 = np.where(garde3, np.sign(np.nan_to_num(e)), r0)
    taille3 = np.abs(np.nan_to_num(e))
    # S4 tendance + portage
    z = t["v_r_12m"].to_numpy() + pa / (t["sigma"].to_numpy() * np.sqrt(12))
    garde4 = np.isfinite(z) & (z != 0)
    sens4 = np.where(garde4, np.sign(np.nan_to_num(z)), r0)
    out = {}
    for nom, s, g, tl in (("S1_transversal", sens1, garde1, None), ("S2_portage_change", sens2, garde2, None),
                          ("S3_tendance_ema", sens3, garde3, taille3), ("S4_tendance_portage", sens4, garde4, None)):
        x = M2.regle(t, s, g)
        out[nom] = (x, np.ones(len(x)) if tl is None else tl[g])
    return out


def evaluer(x, m, periode, cout_mult=1.0):
    deb, fin = PERIODES[periode]
    j = pd.to_datetime(x["jour"])
    k = ((j >= pd.Timestamp(deb) - pd.Timedelta(days=31)) & (j <= pd.Timestamp(fin))).to_numpy()
    xx = x[k].reset_index(drop=True)
    r = PF.pnl_journalier(PF.livre(xx, m[k], cout_mult=cout_mult), deb, fin)
    return r


def main():
    _verifier()
    SORTIE.mkdir(parents=True, exist_ok=True)
    t = M2.base()
    S = strategies(t)
    res = {"dev": {}}
    for nom, (x, m) in S.items():
        r = evaluer(x, m, "dev")
        dvp = x[pd.to_datetime(x["jour"]) < "2017-01-01"]
        res["dev"][nom] = {"sharpe": ST.sharpe(r), "t": ST.t_stat_journalier(r), "trades_dev": int(len(dvp)),
                           "brut_bps": float(dvp["pnl_brut_frac"].mean() * 1e4),
                           "net_bps": float(dvp["pnl_net_frac"].mean() * 1e4)}
    print(json.dumps(res["dev"], indent=1, default=float), flush=True)
    meilleur = max(res["dev"], key=lambda k: res["dev"][k]["sharpe"])
    if res["dev"][meilleur]["sharpe"] < 0.40:
        res["verdict"] = f"aucune stratégie ≥ 0,40 en dev (meilleure {meilleur} {res['dev'][meilleur]['sharpe']:.3f}) : fin de la phase 3"
    else:
        x, m = S[meilleur]
        rb, rb2 = evaluer(x, m, "B"), evaluer(x, m, "B", 2.0)
        b = {"candidat": meilleur, "sharpe": ST.sharpe(rb), "sharpe_couts_x2": ST.sharpe(rb2), "t": ST.t_stat_journalier(rb),
             "deflated_sharpe": ST.deflated_sharpe(rb.to_numpy(), 0.25, N_ESSAIS)}
        b["passe"] = bool(b["sharpe"] > 0.30 and b["sharpe_couts_x2"] > 0)
        res["zone_B"] = b
        if b["passe"]:
            rc = evaluer(x, m, "C")
            res["zone_C"] = {"sharpe": ST.sharpe(rc), "t": ST.t_stat_journalier(rc), "passe": bool(ST.sharpe(rc) > 0)}
        res["verdict"] = "voir zones"
    (SORTIE / "phase3.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=float))
    print(json.dumps({k: v for k, v in res.items() if k != "dev"}, indent=1, ensure_ascii=False, default=float))


if __name__ == "__main__":
    main()
