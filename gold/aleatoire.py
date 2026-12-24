"""Témoin aléatoire : mêmes instants d'ENTRÉE et mêmes tailles que la stratégie, seul le SENS est tiré (±1, 1/2).

Règles (validées, protocole 1.1) :
- le trade n du témoin est décidé sur la même bougie que le trade n de la stratégie (donc exécuté au même instant),
  avec la même taille (`taille=` = taille réellement prise par la stratégie) ;
- sens tiré par `np.random.default_rng([graine_de_base + k, n])` (tirage k, trade n) : chaque trade a son propre
  flux aléatoire, aucune suite décalée d'un tirage à l'autre ;
- sortie : la règle de la stratégie pour le sens TIRÉ (NA : stop suiveur long ou short ; SE / EOD : horaire),
  le stop catastrophe du sens tiré, et au plus tard l'instant de l'entrée originale suivante ;
- 500 tirages ; résultat identique quel que soit le nombre de cœurs (chaque tirage ne dépend que de k).

Deux façons de calculer, prouvées identiques par un test (tests/test_or_strategies.py) :
1. `simuler_direct` : le moteur rejoue le témoin (les trades pairs puis les impairs dans deux simulations, pour que
   la fermeture du trade n et l'ouverture du trade n+1 ne se disputent pas la même bougie) ;
2. `precalculer` + `sharpes_tirages` : pour chaque entrée, le moteur calcule une fois le résultat LONG et le résultat
   SHORT (4 simulations : 2 sens x 2 parités), puis chaque tirage additionne le résultat du sens tiré. Exact car les
   trades du témoin ne se chevauchent jamais (le trade n est fermé au plus tard quand le trade n+1 s'ouvre) et
   chaque trade a une taille fixe : son P&L ne dépend que de son sens.
P&L journalier du témoin = somme des P&L des trades par jour de trading (un trade ne change jamais de jour).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import base as B
from . import metriques as M
from . import protocole as P


def tirer_sens(graine: int, n: int) -> int:
    """Sens (+1 / -1) du trade n pour le tirage de graine `graine` (= graine_de_base + k)."""
    return 1 if np.random.default_rng([int(graine), int(n)]).integers(0, 2) == 1 else -1


def matrice_sens(n_trades: int, ks, graine_de_base: int = P.GRAINE) -> np.ndarray:
    """Sens tirés, forme (len(ks), n_trades). Ligne k = tirage k."""
    out = np.empty((len(ks), n_trades), dtype=np.int8)
    for a, k in enumerate(ks):
        for n in range(n_trades):
            out[a, n] = tirer_sens(graine_de_base + k, n)
    return out


# --------------------------------------------------------------------------- #
#  Instants de la stratégie
# --------------------------------------------------------------------------- #
def instants(r) -> dict:
    """Décisions d'entrée de la stratégie (bougie qui précède l'exécution), tailles et étiquettes."""
    k = r.strategie.k
    if not r.trades:
        return {"t_dec": np.array([], dtype="datetime64[ns]"), "tailles": np.array([]), "infos": []}
    tr = sorted(r.trades, key=lambda x: x["entree"])
    e = np.searchsorted(k.t, np.array([x["entree"] for x in tr], dtype="datetime64[ns]"))
    if (e < 1).any():
        raise ValueError("témoin : trade exécuté sur la première bougie")
    infos = [{c: x[c] for c in ("jambe",) if c in x} or None for x in tr]
    return {"t_dec": k.t[e - 1], "tailles": np.array([x["taille"] for x in tr], dtype=float), "infos": infos}


def _config(ins, parite, graine=None, sens_force=None):
    return {"t_dec": ins["t_dec"], "tailles": ins["tailles"], "infos": ins["infos"], "parite": parite,
            "graine": graine, "sens_force": sens_force}


def _trades_par_numero(r, n_trades):
    """{numero: trade} des trades du témoin (ignore les trades hors numéros, qui n'existent pas)."""
    out = {}
    for x in r.trades:
        out[int(x["numero"])] = x
    return out


def _jour_idx(r_ref, jours: pd.DatetimeIndex, trades: dict, n_trades: int):
    """Indice (dans `jours`) du jour de trading de chaque trade ; -1 si hors période."""
    k = r_ref.strategie.k
    idx = np.full(n_trades, -1, dtype=np.int64)
    for n, x in trades.items():
        e = np.searchsorted(k.t, np.datetime64(pd.Timestamp(x["entree"]), "ns"))
        j = jours.get_indexer([pd.Timestamp(k.jt[e])])[0]
        idx[n] = j
    return idx


def pnl_jour_depuis_trades(pnl_trade: np.ndarray, jour_idx: np.ndarray, n_jours: int) -> np.ndarray:
    """P&L journalier = somme (dans l'ordre des numéros) des P&L des trades de chaque jour."""
    ok = jour_idx >= 0
    return np.bincount(jour_idx[ok], weights=pnl_trade[ok], minlength=n_jours)


# --------------------------------------------------------------------------- #
#  1) Simulation directe d'un tirage
# --------------------------------------------------------------------------- #
def simuler_direct(variante, d, r_strategie, k: int, periode="dev", couts="sans_frais", params=None,
                   periode_debut=None, periode_fin=None):
    """Rejoue le tirage k avec le moteur. Retourne (trades triés par numéro, P&L journalier (Series)).
    Le P&L journalier vient ici des P&L BOUGIE PAR BOUGIE du moteur (somme des deux simulations par parité),
    pas des P&L des trades : c'est un calcul indépendant de celui du pré-calcul."""
    ins = instants(r_strategie)
    n = len(ins["tailles"])
    jours = B.pnl_journalier(r_strategie).index
    trades = {}
    pj = pd.Series(0.0, index=jours)
    for parite in (0, 1):
        cl = B.classe_variante(variante, periode, couts, params,
                               temoin=_config(ins, parite, graine=P.GRAINE + k),
                               periode_debut=periode_debut, periode_fin=periode_fin)
        rr = B.simuler_or(cl, d)
        trades.update(_trades_par_numero(rr, n))
        pj = pj.add(B.pnl_journalier(rr).reindex(jours).fillna(0.0), fill_value=0.0)
    return [trades[i] for i in sorted(trades)], pj


# --------------------------------------------------------------------------- #
#  2) Pré-calcul long / short puis tirages
# --------------------------------------------------------------------------- #
def precalculer(variante, d, r_strategie, periode="dev", couts="sans_frais", params=None,
                periode_debut=None, periode_fin=None) -> dict:
    """Résultat de chaque entrée en LONG et en SHORT (4 simulations du moteur)."""
    ins = instants(r_strategie)
    n = len(ins["tailles"])
    jours = B.pnl_journalier(r_strategie).index
    res = {}
    for sens in (1, -1):
        trades = {}
        ref = r_strategie
        for parite in (0, 1):
            cl = B.classe_variante(variante, periode, couts, params,
                                   temoin=_config(ins, parite, sens_force=sens),
                                   periode_debut=periode_debut, periode_fin=periode_fin)
            rr = B.simuler_or(cl, d)
            trades.update(_trades_par_numero(rr, n))
            ref = rr
        res[sens] = {"pnl": np.array([trades[i]["pnl"] if i in trades else 0.0 for i in range(n)]),
                     "jour": _jour_idx(ref, jours, trades, n),
                     "trades": trades}
    # Le jour d'un trade ne dépend pas du sens (même instant d'entrée) ; s'il est rejeté dans un sens, -1.
    jl, js = res[1]["jour"], res[-1]["jour"]
    jour = np.where(jl >= 0, jl, js)
    return {"n": n, "jours": jours, "pnl_long": res[1]["pnl"], "pnl_short": res[-1]["pnl"], "jour": jour,
            "trades_long": res[1]["trades"], "trades_short": res[-1]["trades"]}


def pnl_tirage(pre: dict, sens: np.ndarray) -> np.ndarray:
    pnl_t = np.where(sens == 1, pre["pnl_long"], pre["pnl_short"])
    return pnl_jour_depuis_trades(pnl_t, pre["jour"], len(pre["jours"]))


def sharpes_tirages(pre: dict, ks=None, graine_de_base: int = P.GRAINE) -> np.ndarray:
    """Sharpe (annualisé) de chaque tirage k (défaut : 0..499)."""
    ks = range(P.N_TIRAGES) if ks is None else ks
    S = matrice_sens(pre["n"], ks, graine_de_base)
    return np.array([M.sharpe(pnl_tirage(pre, S[a])) for a in range(len(S))])


def p_valeur(sharpe_strategie: float, sharpes: np.ndarray) -> float:
    """(1 + nb de tirages avec Sharpe >= Sharpe de la stratégie) / (n_tirages + 1)."""
    s = np.asarray(sharpes, dtype=float)
    return float((1 + np.sum(s >= sharpe_strategie)) / (len(s) + 1))
