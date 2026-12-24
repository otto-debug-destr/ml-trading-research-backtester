"""Statistiques : Sharpe, intervalle bootstrap par blocs, Deflated Sharpe (Bailey & López de Prado)."""
from statistics import NormalDist

import numpy as np
import pandas as pd

N = NormalDist()
GAMMA = 0.5772156649


def sharpe(r):
    r = pd.Series(r).dropna()
    return float(r.mean() / r.std() * np.sqrt(252)) if r.std() > 0 else 0.0


def resume(r):
    r = pd.Series(r).dropna()
    eq = (1 + r).cumprod()
    dd = (eq / eq.cummax() - 1).min()
    return {"sharpe": sharpe(r), "rend_an_%": r.mean() * 252 * 100,
            "vol_an_%": r.std() * np.sqrt(252) * 100, "dd_max_%": dd * 100, "jours": len(r)}


def bootstrap_sharpe(r, bloc=20, n=2000, graine=0):
    """Intervalle à 95 % du Sharpe annualisé, bootstrap par blocs mobiles."""
    x = pd.Series(r).dropna().values
    T = len(x)
    rng = np.random.default_rng(graine)
    nb = int(np.ceil(T / bloc))
    res = np.empty(n)
    for i in range(n):
        debuts = rng.integers(0, T - bloc + 1, nb)
        ech = np.concatenate([x[d:d + bloc] for d in debuts])[:T]
        res[i] = ech.mean() / ech.std() * np.sqrt(252)
    return float(np.percentile(res, 2.5)), float(np.percentile(res, 97.5))


def bootstrap_difference(r1, r2, bloc=20, n=2000, graine=0):
    """P(Sharpe(r1) > Sharpe(r2)) par bootstrap par blocs apparié."""
    d = pd.concat([pd.Series(r1), pd.Series(r2)], axis=1).dropna().values
    T = len(d)
    rng = np.random.default_rng(graine)
    nb = int(np.ceil(T / bloc))
    gagne = 0
    for _ in range(n):
        debuts = rng.integers(0, T - bloc + 1, nb)
        e = np.concatenate([d[s:s + bloc] for s in debuts])[:T]
        s1 = e[:, 0].mean() / e[:, 0].std()
        s2 = e[:, 1].mean() / e[:, 1].std()
        gagne += s1 > s2
    return gagne / n


def deflated_sharpe(r, sharpes_essais_jour):
    """r : rendements quotidiens de la stratégie retenue.
    sharpes_essais_jour : Sharpe NON annualisés de tous les essais (y compris celui-ci)."""
    x = pd.Series(r).dropna()
    T = len(x)
    sr = x.mean() / x.std()
    k = len(sharpes_essais_jour)
    v = np.var(sharpes_essais_jour, ddof=1) if k > 1 else 0.0
    sr0 = np.sqrt(v) * ((1 - GAMMA) * N.inv_cdf(1 - 1 / k) + GAMMA * N.inv_cdf(1 - 1 / (k * np.e))) \
        if k > 1 else 0.0
    skew = float(x.skew())
    kurt = float(x.kurt()) + 3  # kurtosis non centrée
    denom = np.sqrt(1 - skew * sr + (kurt - 1) / 4 * sr ** 2)
    return float(N.cdf((sr - sr0) * np.sqrt(T - 1) / denom))
