"""Statistiques du protocole : Sharpe, t regroupé par date, Deflated Sharpe, PBO / probabilité de perte (CSCV)."""
from itertools import combinations

import numpy as np
import pandas as pd
from scipy.stats import kurtosis, norm, skew

EULER = 0.5772156649


def sharpe(r: pd.Series | np.ndarray) -> float:
    r = np.asarray(r, float)
    sd = r.std(ddof=1)
    return float(r.mean() / sd * np.sqrt(252)) if sd > 0 else 0.0


def t_stat_journalier(r) -> float:
    r = np.asarray(r, float)
    sd = r.std(ddof=1)
    return float(r.mean() / (sd / np.sqrt(len(r)))) if sd > 0 else 0.0


def t_regroupe(x: np.ndarray, groupes: np.ndarray) -> tuple[float, float]:
    """Moyenne par trade et son t avec erreur-type robuste regroupée par date (trades d'un même jour liés)."""
    x = np.asarray(x, float)
    mu = x.mean()
    e = pd.Series(x - mu).groupby(np.asarray(groupes)).sum().to_numpy()
    G, n = len(e), len(x)
    se = np.sqrt((e ** 2).sum() * G / max(G - 1, 1)) / n
    return float(mu), float(mu / se) if se > 0 else 0.0


def p_bilateral(t: float) -> float:
    return float(2 * (1 - norm.cdf(abs(t))))


def sr0(V_annuel: float, N: int) -> float:
    """Sharpe maximal attendu par hasard parmi N essais (annualisé). V plancher 0,25 (protocole)."""
    V = max(V_annuel, 0.25)
    return float(np.sqrt(V) * ((1 - EULER) * norm.ppf(1 - 1 / N) + EULER * norm.ppf(1 - 1 / (N * np.e))))


def deflated_sharpe(r_journalier, V_annuel: float, N: int) -> float:
    """Probabilité que le vrai Sharpe dépasse SR0 (Bailey & López de Prado 2014), en unités journalières."""
    r = np.asarray(r_journalier, float)
    T = len(r)
    sr = r.mean() / r.std(ddof=1)
    s0 = sr0(V_annuel, N) / np.sqrt(252)
    g3, g4 = skew(r), kurtosis(r, fisher=False)
    den = np.sqrt(max(1 - g3 * sr + (g4 - 1) / 4 * sr ** 2, 1e-12))
    return float(norm.cdf((sr - s0) * np.sqrt(T - 1) / den))


def sharpe_minimal_pour_dsr(V_annuel: float, N: int, T: int, seuil: float = 0.95) -> float:
    """Barre de Sharpe annualisé pour DSR ≥ seuil, sous hypothèse normale (asymétrie 0, aplatissement 3)."""
    s0 = sr0(V_annuel, N) / np.sqrt(252)
    lo, hi = s0, s0 + 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        z = (mid - s0) * np.sqrt(T - 1) / np.sqrt(1 + 0.5 * mid ** 2)
        lo, hi = (lo, mid) if norm.cdf(z) >= seuil else (mid, hi)
    return float(hi * np.sqrt(252))


def cscv(M: np.ndarray, S: int = 16, choisi: int | None = None) -> dict:
    """CSCV (Bailey et al.) sur la matrice T × N des rendements journaliers des essais.
    PBO = part des combinaisons où le meilleur essai en échantillon finit sous la médiane hors échantillon.
    proba_perte = part des combinaisons où l'essai `choisi` (fixe) a un Sharpe hors échantillon < 0."""
    T, N = M.shape
    blocs = np.array_split(np.arange(T), S)
    logits, pertes = [], []
    for c in combinations(range(S), S // 2):
        IS = np.concatenate([blocs[i] for i in c])
        OOS = np.concatenate([blocs[i] for i in range(S) if i not in c])
        sr_is = M[IS].mean(0) / (M[IS].std(0, ddof=1) + 1e-18)
        sr_oos = M[OOS].mean(0) / (M[OOS].std(0, ddof=1) + 1e-18)
        best = int(np.argmax(sr_is))
        rang = 1 + (sr_oos < sr_oos[best]).sum()          # 1 = pire hors échantillon, N = meilleur
        w = rang / (N + 1)
        logits.append(np.log(w / (1 - w)))
        if choisi is not None:
            pertes.append(sr_oos[choisi] < 0)
    return {"pbo": float(np.mean(np.array(logits) <= 0)),
            "proba_perte": float(np.mean(pertes)) if choisi is not None else None,
            "n_combinaisons": len(logits)}
