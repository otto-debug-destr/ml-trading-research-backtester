"""Coûts de transaction.

- Verdict (protocole 1.1) : SANS frais. demi_spread = 0, commission = 0, pas de colonne
  `glissement`.
- Information seulement : modèle de coûts broker de la v3, même logique que
  `strategies/xau_intraday_regles.py` (preparer) :
      coût par côté (fraction du prix) = demi_spread Dukascopy x 0,556
                                         + (glissement + commission 0,035 $/once) / clôture
      glissement = 1,0 $ si l'ATR relatif M15 > 1,8, sinon 0,2 $
      ATR relatif = ATR14 (Wilder) M15 / moyenne de cet ATR sur 5 jours, dernière bougie M15 CLÔTURÉE.
  Le moteur paie ce coût à l'entrée et à la sortie (le glissement est inclus dans `demi_spread`, comme la v3).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from xau.contexte import agreger, atr_rma, index_cloture
from . import protocole as P

MODES = ("sans_frais", "broker")


def atr_relatif_m15(d: pd.DataFrame) -> np.ndarray:
    """ATR relatif de la dernière bougie M15 clôturée à la clôture de chaque bougie M5 (NaN au début)."""
    tc = d.t + pd.Timedelta("5min")
    m15 = agreger(d, "15min")
    A = atr_rma(m15, 14)
    moy = pd.Series(A.values, index=m15.tf).rolling("5D").mean().values
    rel = (A / moy).to_numpy()
    j = index_cloture(m15.tf, tc)
    return np.where(j >= 0, rel[np.maximum(j, 0)], np.nan)


def cout_broker_par_cote(d: pd.DataFrame) -> np.ndarray:
    """Coût par côté, en fraction du prix, du modèle broker (d.demi_spread = demi-spread Dukascopy brut)."""
    c = P.COUTS_BROKER
    rel = atr_relatif_m15(d)
    glis = np.where(rel > c["seuil_choc_atr_relatif"], c["glissement_usd_choc"], c["glissement_usd_normal"])
    return (d.demi_spread.to_numpy(dtype=float) * c["facteur_spread_broker"]
            + (glis + c["commission_usd_par_once_par_cote"]) / d.close.to_numpy(dtype=float))


def appliquer(d: pd.DataFrame, mode: str) -> None:
    """Modifie d en place (appelé dans preparer, avant que le moteur lise `demi_spread`)."""
    if mode not in MODES:
        raise ValueError(f"Mode de coûts inconnu {mode} (choix : {MODES})")
    if "glissement" in d:
        d.drop(columns="glissement", inplace=True)
    if mode == "sans_frais":
        d["demi_spread"] = 0.0
    else:
        d["demi_spread"] = cout_broker_par_cote(d)
