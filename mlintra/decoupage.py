"""Découpages du protocole v1.3 : marche en avant (train ≤ Y-2, calibration Y-1, validation Y), CPCV (6 blocs,
15 combinaisons, 5 chemins, purge 1 j, embargo 30 jours ouvrés, calibration = 20 % les plus récents de l'entraînement
avec 30 jours ouvrés d'embargo devant), validation croisée interne purgée (5 plis par mois).

Toutes les fonctions travaillent sur une Series de dates (date de session, `jour`) et renvoient des masques booléens.
Un trade dure moins d'une journée : la purge de 1 jour suffit à empêcher qu'une cible chevauche une coupure.
"""
from itertools import combinations

import numpy as np
import pandas as pd

PURGE = pd.Timedelta(days=1)
EMBARGO = pd.offsets.BDay(30)


def _j(jours) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(jours))


def marche_en_avant(jours, annee: int) -> dict:
    """Masques train / calibration / validation pour l'année de validation `annee`."""
    j = _j(jours)
    a = j.year
    val = a == annee
    cal = a == annee - 1
    train = a <= annee - 2
    # purge : sessions du dernier jour avant chaque coupure retirées
    debut_cal = pd.Timestamp(f"{annee - 1}-01-01")
    debut_val = pd.Timestamp(f"{annee}-01-01")
    train &= ~(j >= debut_cal - PURGE)
    cal &= ~(j >= debut_val - PURGE)
    return {"train": np.asarray(train), "cal": np.asarray(cal), "val": np.asarray(val)}


def blocs_cpcv(jours, n_blocs: int = 6) -> np.ndarray:
    """Numéro de bloc (0..n-1) par trade : blocs contigus de même nombre de JOURS distincts."""
    j = _j(jours)
    u = np.sort(j.unique())
    bornes = np.array_split(u, n_blocs)
    b = np.empty(len(j), dtype=int)
    for k, bloc in enumerate(bornes):
        b[(j >= bloc[0]) & (j <= bloc[-1])] = k
    return b


def combinaisons_cpcv(n_blocs: int = 6, n_test: int = 2):
    return list(combinations(range(n_blocs), n_test))


def masques_cpcv(jours, blocs: np.ndarray, test: tuple) -> dict:
    """Masques train / calibration / test d'une combinaison, avec purge, embargo et calibration contiguë."""
    j = _j(jours)
    est_test = np.isin(blocs, test)
    train = ~est_test
    for b in test:
        d0, d1 = j[blocs == b].min(), j[blocs == b].max()
        train &= ~((j >= d0 - PURGE) & (j < d0))            # purge avant le bloc test
        train &= ~((j > d1) & (j <= d1 + EMBARGO))           # embargo après le bloc test
    # calibration : 20 % les plus récents (chronologiquement) des sessions d'entraînement
    jt = np.sort(j[train].unique())
    seuil = jt[int(np.floor(0.8 * len(jt)))]
    cal = train & (j >= seuil)
    train = train & (j < seuil - EMBARGO)                     # un seul embargo devant le bloc de calibration
    return {"train": np.asarray(train), "cal": np.asarray(cal), "val": np.asarray(est_test)}


def chemins_cpcv(n_blocs: int = 6, n_test: int = 2) -> list[dict]:
    """5 chemins : pour chaque bloc, le p-ième passage du bloc en test fournit le chemin p."""
    combos = combinaisons_cpcv(n_blocs, n_test)
    n_chemins = len(combos) * n_test // n_blocs
    chemins = [{} for _ in range(n_chemins)]
    compteur = {b: 0 for b in range(n_blocs)}
    for c in combos:
        for b in c:
            chemins[compteur[b]][b] = c
            compteur[b] += 1
    return chemins


def plis_internes(jours, n_plis: int = 5) -> list[dict]:
    """Validation croisée interne purgée : plis par blocs de MOIS, purge 1 j avant, embargo 30 j ouvrés après."""
    j = _j(jours)
    mois = j.to_period("M")
    u = np.sort(mois.unique())
    groupes = np.array_split(u, n_plis)
    out = []
    for g in groupes:
        test = np.isin(mois, g)
        d0, d1 = j[test].min(), j[test].max()
        train = ~test & ~((j >= d0 - PURGE) & (j < d0)) & ~((j > d1) & (j <= d1 + EMBARGO))
        out.append({"train": np.asarray(train), "val": np.asarray(test)})
    return out
