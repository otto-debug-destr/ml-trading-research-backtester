"""Métriques du protocole (protocole.json["metriques"]) et Deflated Sharpe.

Conventions :
- P&L journalier = fraction du capital de départ (100 000), par jour de trading de la période évaluée,
  jours sans trade inclus (0). Les jours de chauffe ne comptent pas.
- Sharpe = moyenne / écart-type (ddof=1) du P&L journalier x sqrt(252) ; t_stat = moyenne / (écart-type / sqrt(n)).
- Drawdown : sur la courbe de capital NON composée 1 + somme cumulée du P&L (le moteur ne capitalise pas) ;
  durée = plus longue suite de jours de trading sous le dernier sommet.
- capital_final_reinvesti : 100 000 x produit(1 + P&L journalier) (information : comme si on réinvestissait).

Deflated Sharpe (Bailey & López de Prado) : `algo_ia.stats.deflated_sharpe` prend la liste des Sharpe de tous les
essais et en déduit à la fois k (= longueur) et la variance. Ici k est imposé par le protocole (25 = 17 essais
antérieurs + 8 variantes) : `deflated_sharpe_k` reprend EXACTEMENT la même formule avec k et la variance séparés
(test : identique à stats.deflated_sharpe quand k = len(liste) et v = var(liste)). La variance est celle des Sharpe
journaliers disponibles : les 17 essais antérieurs du registre + les variantes de l'étape (voir gold/lancer.py).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from algo_ia.stats import GAMMA, N
from . import protocole as P

RAC252 = np.sqrt(252)


def sharpe(x) -> float:
    x = np.asarray(x, dtype=float)
    if len(x) < 2:
        return 0.0
    s = x.std(ddof=1)
    return float(x.mean() / s * RAC252) if s > 0 else 0.0


def sr_jour(x) -> float:
    x = np.asarray(x, dtype=float)
    s = x.std(ddof=1) if len(x) > 1 else 0.0
    return float(x.mean() / s) if s > 0 else 0.0


def t_stat(x) -> float:
    x = np.asarray(x, dtype=float)
    s = x.std(ddof=1) if len(x) > 1 else 0.0
    return float(x.mean() / (s / np.sqrt(len(x)))) if s > 0 else 0.0


def deflated_sharpe_k(r, k: int, variance_sr: float) -> float:
    """Même formule que algo_ia.stats.deflated_sharpe, avec k (nombre d'essais) et la variance des Sharpe
    journaliers des essais passés séparément."""
    x = pd.Series(r).dropna()
    T = len(x)
    sr = x.mean() / x.std()
    sr0 = np.sqrt(variance_sr) * ((1 - GAMMA) * N.inv_cdf(1 - 1 / k) + GAMMA * N.inv_cdf(1 - 1 / (k * np.e))) \
        if k > 1 else 0.0
    skew = float(x.skew())
    kurt = float(x.kurt()) + 3
    denom = np.sqrt(1 - skew * sr + (kurt - 1) / 4 * sr ** 2)
    return float(N.cdf((sr - sr0) * np.sqrt(T - 1) / denom))


def drawdown(pnl: pd.Series):
    """Max drawdown (sur la courbe 1 + somme des P&L) et sa plus longue durée en jours. Le capital de départ (1)
    est le premier sommet : une perte dès le premier jour compte."""
    eq = 1 + pnl.cumsum()
    pic = np.maximum(eq.cummax(), 1.0)
    dd = float((eq / pic - 1).min()) if len(eq) else 0.0
    sous = (eq < pic).to_numpy()
    duree, cur = 0, 0
    for v in sous:
        cur = cur + 1 if v else 0
        duree = max(duree, cur)
    return dd, int(duree)


def mois_periode(debut, fin) -> float:
    return (pd.Timestamp(fin) - pd.Timestamp(debut)).days / 30.4375


def calculer(pnl: pd.Series, trades: pd.DataFrame, debut, fin, pnl_brut: pd.Series | None = None,
             pnl_broker: pd.Series | None = None, sharpes_aleatoires=None, dsr: float | None = None) -> dict:
    """Toutes les métriques de protocole.json["metriques"]["a_reporter"] (+ quelques aides au rapport)."""
    pnl = pnl.astype(float)
    x = pnl.to_numpy()
    n = len(trades)
    pt = trades.pnl.astype(float) if n else pd.Series(dtype=float)
    gains, pertes = pt[pt > 0].sum(), -pt[pt < 0].sum()
    dd, duree = drawdown(pnl)
    mens = pnl.groupby(pnl.index.to_period("M")).sum() if len(pnl) else pd.Series(dtype=float)
    sh = sharpe(x)
    out = {
        "n_trades": int(n),
        "trades_par_mois": n / mois_periode(debut, fin),
        "esperance_par_trade_en_bps_du_notionnel": float((pt / trades.taille.astype(float)).mean() * 1e4) if n else np.nan,
        "taux_gagnants": float((pt > 0).mean()) if n else np.nan,
        "profit_factor": float(gains / pertes) if pertes > 0 else (np.inf if gains > 0 else np.nan),
        "rendement_annuel": float(x.mean() * 252) if len(x) else 0.0,
        "volatilite_annuelle": float(x.std(ddof=1) * RAC252) if len(x) > 1 else 0.0,
        "sharpe": sh,
        "t_stat": t_stat(x),
        "max_drawdown": dd,
        "duree_max_drawdown_jours": duree,
        "pire_mois": float(mens.min()) if len(mens) else 0.0,
        "skewness_journaliere": float(pnl.skew()) if len(pnl) > 2 else np.nan,
        "sharpe_brut_sans_couts": sharpe(pnl_brut.to_numpy()) if pnl_brut is not None else sh,
        "p_aleatoire": np.nan,
        "sharpe_par_annee": {int(a): sharpe(g.to_numpy()) for a, g in pnl.groupby(pnl.index.year)},
        "deflated_sharpe": dsr if dsr is not None else np.nan,
        "sharpe_avec_couts_broker_info": sharpe(pnl_broker.to_numpy()) if pnl_broker is not None else np.nan,
        "capital_final_reinvesti": float(P.CAPITAL * np.prod(1 + x)),
        # aides
        "sr_jour": sr_jour(x),
        "n_jours": int(len(x)),
        "pnl_par_annee": {int(a): float(g.sum()) for a, g in pnl.groupby(pnl.index.year)},
    }
    if sharpes_aleatoires is not None and len(sharpes_aleatoires):
        s = np.asarray(sharpes_aleatoires, dtype=float)
        out["p_aleatoire"] = float((1 + np.sum(s >= sh)) / (len(s) + 1))
        out["aleatoire_p5"], out["aleatoire_p50"], out["aleatoire_p95"] = (float(v) for v in
                                                                           np.percentile(s, [5, 50, 95]))
    if pnl_broker is not None:
        out["rendement_annuel_broker_info"] = float(pnl_broker.mean() * 252)
    return out


# --------------------------------------------------------------------------- #
#  Critères
# --------------------------------------------------------------------------- #
def criteres_dev(m: dict, sharpes_grille) -> dict:
    c = P.CRITERES["passage_dev_vers_hors_echantillon"]
    g = list(sharpes_grille)
    return {
        "sharpe_net_min": m["sharpe"] >= c["sharpe_net_min"],
        "t_stat_min": m["t_stat"] >= c["t_stat_min"],
        "p_aleatoire_max": bool(np.isfinite(m["p_aleatoire"]) and m["p_aleatoire"] <= c["p_aleatoire_max"]),
        "n_trades_min": m["n_trades"] >= c["n_trades_min"],
        "sensibilite": bool(len(g) > 0 and all(s > 0 for s in g)),
    }


def criteres_hors(m: dict, sharpe_dev: float, pnl: pd.Series, dsr_dev_plus_hors: float) -> dict:
    c = P.CRITERES["validation_hors_echantillon"]
    p25 = pnl[pnl.index.year == 2025].sum()
    p26 = pnl[(pnl.index >= "2026-01-01") & (pnl.index < "2026-05-01")].sum()
    return {
        "sharpe_net_min": m["sharpe"] >= c["sharpe_net_min"],
        "meme_signe_que_dev": bool(np.sign(m["sharpe"]) == np.sign(sharpe_dev) and m["sharpe"] != 0),
        "p_aleatoire_max": bool(np.isfinite(m["p_aleatoire"]) and m["p_aleatoire"] <= c["p_aleatoire_max"]),
        "pnl_2025_positif": bool(p25 > 0),
        "pnl_2026_jan_avr_positif": bool(p26 > 0),
        "deflated_sharpe_min_sur_dev_plus_hors_ech": bool(dsr_dev_plus_hors >= c["deflated_sharpe_min_sur_dev_plus_hors_ech"]),
    }


def criteres_examen(m: dict) -> dict:
    c = P.CRITERES["examen_final"]
    return {"sharpe_net_min": m["sharpe"] >= c["sharpe_net_min"],
            "p_aleatoire_max": bool(np.isfinite(m["p_aleatoire"]) and m["p_aleatoire"] <= c["p_aleatoire_max"])}
