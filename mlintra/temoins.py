"""Témoins du protocole : règle seule, filtre au hasard stratifié, achat-conservation du panier, toujours acheteur."""
import numpy as np
import pandas as pd

from . import portefeuille as PF
from . import stats as ST
from .donnees import charger_marche

GRAINE = 20261125


def regle_seule(t: pd.DataFrame, debut, fin) -> pd.Series:
    return PF.pnl_journalier(PF.livre(t, np.ones(len(t))), debut, fin)


def filtre_au_hasard(t: pd.DataFrame, m: np.ndarray, debut, fin, n: int = 1000) -> np.ndarray:
    """Sharpe de n tirages : dans chaque case marché × session × année, autant de trades que le modèle en prend,
    tirés au hasard parmi les cassures de la case, avec les tailles du modèle mélangées dans la case."""
    rng = np.random.default_rng(GRAINE)
    cle = (t["marche"].astype(str) + "|" + t["session"].astype(str) + "|"
           + pd.to_datetime(t["jour"]).dt.year.astype(str)).to_numpy()
    cases = pd.Series(np.arange(len(t))).groupby(cle).apply(lambda s: s.to_numpy())
    m = np.asarray(m, float)
    out = np.empty(n)
    for k in range(n):
        mm = np.zeros(len(t))
        for idx in cases:
            tailles = m[idx][m[idx] > 0]
            if len(tailles) == 0:
                continue
            choix = rng.choice(idx, size=len(tailles), replace=False)
            mm[choix] = rng.permutation(tailles)
        out[k] = ST.sharpe(PF.pnl_journalier(PF.livre(t, mm), debut, fin))
    return out


def achat_conservation(marches: dict, debut, fin) -> pd.Series:
    """Panier des marchés disponibles, risque égal (volatilité 60 j PASSÉE), clôture journalière milieu."""
    rets = {}
    for nom, cfg in marches.items():
        d = charger_marche(cfg["fichier"])
        c = d["mc"].where(d["active"]).dropna()
        j = c.groupby(c.index.tz_convert("UTC").tz_localize(None).normalize()).last()
        rets[nom] = np.log(j).diff()
    R = pd.DataFrame(rets)
    R = R[R.index >= pd.Timestamp(debut) - pd.Timedelta(days=150)]
    vol = R.rolling(60, min_periods=40).std().shift(1)
    w = (1 / vol).where(R.notna())
    w = w.div(w.sum(axis=1), axis=0)
    panier = (w * R).sum(axis=1, min_count=1).dropna()
    panier = panier[(panier.index >= pd.Timestamp(debut)) & (panier.index <= pd.Timestamp(fin))]
    return panier.reindex(pd.bdate_range(debut, fin), fill_value=0.0)


def toujours_acheteur(marches: dict, debut, fin) -> pd.Series:
    """Achat à l'ouverture (ask) de chaque session valide, sortie à la fin de session (bid), taille au risque (m = 1)."""
    from .table import commission_par_cote, table_sessions
    lignes = []
    for nom, cfg in marches.items():
        d = charger_marche(cfg["fichier"])
        cal = table_sessions(d)
        idx = d.index.asi8
        ao, bo = d["ao"].to_numpy(), d["bo"].to_numpy()
        for r in cal[cal["premiere_ok"] & cal["sigma"].notna()].itertuples():
            j = int(np.searchsorted(idx, r.fin.value, "left"))
            if j >= len(idx) or idx[j] != r.fin.value:
                continue
            e, x = ao[r.i0], bo[j]
            comm = 2 * commission_par_cote(nom, cfg["classe"], e, None)
            lignes.append({"t_entree": d.index[r.i0], "t_sortie": d.index[j], "sigma": r.sigma, "jour": r.jour,
                           "pnl_net_frac": (x - e - comm) / e, "cout_spread_frac": 0.0, "cout_commission_frac": 0.0})
    t = pd.DataFrame(lignes)
    t = t[(pd.to_datetime(t["jour"]) >= pd.Timestamp(debut)) & (pd.to_datetime(t["jour"]) <= pd.Timestamp(fin))]
    return PF.pnl_journalier(PF.livre(t.reset_index(drop=True), np.ones(len(t))), debut, fin)
