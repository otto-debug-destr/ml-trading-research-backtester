"""Décision, taille et P&L journalier (protocole v1.3, section decision_et_taille)."""
import heapq

import numpy as np
import pandas as pd
from scipy.stats import norm

CAPITAL = 100_000.0
RISQUE = 0.0025
LEVIER_MAX = 5.0
DESACCORD_MAX = 0.15


def multiplicateur(p: np.ndarray) -> np.ndarray:
    """m = 2Φ(z) − 1, z = (p − 0,5)/√(p(1 − p)), p borné à [0,01 ; 0,99] ; m ≤ 0 → 0."""
    p = np.clip(np.asarray(p, float), 0.01, 0.99)
    z = (p - 0.5) / np.sqrt(p * (1 - p))
    return np.maximum(2 * norm.cdf(z) - 1, 0.0)


def decisions(p: np.ndarray, seuil: float, desaccord: np.ndarray | None = None) -> np.ndarray:
    """Multiplicateur de taille de chaque trade (0 = pas de trade)."""
    m = np.where(np.asarray(p) > seuil, multiplicateur(p), 0.0)
    if desaccord is not None:
        m = np.where(np.asarray(desaccord) > DESACCORD_MAX, 0.0, m)
    return m


def livre(t: pd.DataFrame, m: np.ndarray, plafond: bool = True, cout_mult: float = 1.0) -> pd.DataFrame:
    """Applique tailles et plafond de levier (à l'ENTRÉE seulement). Renvoie par trade : notionnel, P&L en
    fraction du capital, P&L en R. `cout_mult` multiplie spread + commission (test des coûts × 2)."""
    o = np.argsort(t["t_entree"].to_numpy(), kind="stable")
    te = pd.DatetimeIndex(t["t_entree"]).asi8[o]
    ts = pd.DatetimeIndex(t["t_sortie"]).asi8[o]
    sig = t["sigma"].to_numpy()[o]
    mm = np.asarray(m, float)[o]
    pnl_net = t["pnl_net_frac"].to_numpy()[o]
    cout = (t["cout_spread_frac"].to_numpy() + t["cout_commission_frac"].to_numpy())[o]
    pnl = pnl_net - (cout_mult - 1.0) * cout
    dist_stop = 1.0 - np.exp(-sig)
    notion = np.zeros(len(o))
    ouverts, total = [], 0.0
    for k in range(len(o)):
        if mm[k] <= 0:
            continue
        while ouverts and ouverts[0][0] <= te[k]:
            _, n = heapq.heappop(ouverts)
            total -= n
        voulu = RISQUE * CAPITAL * mm[k] / dist_stop[k]
        if plafond:
            voulu = min(voulu, max(LEVIER_MAX * CAPITAL - total, 0.0))
        if voulu > 0:
            notion[k] = voulu
            total += voulu
            heapq.heappush(ouverts, (ts[k], voulu))
    out = pd.DataFrame(index=t.index[o])
    out["notionnel"] = notion
    out["pnl_capital"] = notion * pnl / CAPITAL
    risque = RISQUE * CAPITAL * mm
    out["pnl_R"] = np.where(mm > 0, pnl / dist_stop, 0.0)
    out["t_sortie"] = t["t_sortie"].to_numpy()[o]
    out["pris"] = notion > 0
    return out.loc[t.index]


def pnl_journalier(l: pd.DataFrame, debut, fin, col: str = "pnl_capital") -> pd.Series:
    """P&L par jour UTC de sortie, tous les jours ouvrés de la période (0 les jours sans trade)."""
    jours = pd.bdate_range(debut, fin)
    j = pd.DatetimeIndex(l["t_sortie"]).tz_convert("UTC").tz_localize(None).normalize()
    s = l[col].groupby(j).sum()
    return s.reindex(jours, fill_value=0.0)
