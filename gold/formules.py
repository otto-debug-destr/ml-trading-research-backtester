"""reference_formules.py — formules de RÉFÉRENCE pour les stratégies or intraday.

Ce fichier est la définition qui fait foi pour les calculs sensibles (horaires avec
heure d'été, zone de bruit, tendance journalière, taille).
Ne pas réécrire ces formules ailleurs.

Convention des données (bt/donnees.py) : une ligne = une bougie M5, colonne `t` = heure d'OUVERTURE
de la bougie, en UTC naïf. La bougie t couvre [t, t+5 min). Le moteur décide à la CLÔTURE de la bougie i
et exécute à l'OUVERTURE de la bougie i+1.

Toutes les fonctions n'utilisent que des données passées par rapport à la décision.
"""
from __future__ import annotations

from datetime import time

import numpy as np
import pandas as pd

NY = "America/New_York"
LDN = "Europe/London"


# --------------------------------------------------------------------------- #
#  Horaires (heure d'été gérée par zoneinfo, jamais d'offset UTC codé en dur)
# --------------------------------------------------------------------------- #
def heure_locale(t_utc: pd.Series, tz: str) -> pd.Series:
    """Heure locale (tz-aware) de l'OUVERTURE de chaque bougie."""
    return pd.to_datetime(t_utc).dt.tz_localize("UTC").dt.tz_convert(tz)


def fin_bougie_locale(t_utc: pd.Series, tz: str) -> pd.Series:
    """Heure locale de la CLÔTURE de chaque bougie (= moment de la décision)."""
    return heure_locale(t_utc, tz) + pd.Timedelta(minutes=5)


def est_a(t_utc: pd.Series, tz: str, hhmm: str) -> np.ndarray:
    """True sur la bougie dont la CLÔTURE tombe exactement à hhmm (heure locale tz).
    Décider sur cette bougie = l'ordre s'exécute à l'ouverture de la suivante, c'est-à-dire à hhmm."""
    h, m = map(int, hhmm.split(":"))
    f = fin_bougie_locale(t_utc, tz)
    return ((f.dt.hour == h) & (f.dt.minute == m)).to_numpy()


def jour_trading(t_utc: pd.Series) -> pd.Series:
    """Jour de trading = la journée qui commence au rollover de 17:00 heure de New York.
    Une bougie dont l'ouverture est à 17:00 ET ou après appartient au jour suivant."""
    loc = heure_locale(t_utc, NY)
    j = loc.dt.tz_localize(None).dt.normalize()
    return (j + pd.to_timedelta((loc.dt.hour >= 17).astype(int), unit="D")).reset_index(drop=True)


# --------------------------------------------------------------------------- #
#  Clôtures journalières, tendance, volatilité (jours COMPLÉTÉS uniquement)
# --------------------------------------------------------------------------- #
def clotures_journalieres(d: pd.DataFrame) -> pd.Series:
    """Clôture de chaque jour de trading (dernière bougie avant le rollover de 17:00 ET)."""
    j = jour_trading(d.t)
    return pd.Series(d.close.to_numpy()).groupby(j.to_numpy()).last()


def tendance_journaliere(cl: pd.Series) -> pd.Series:
    """Signal de tendance VALABLE PENDANT le jour j, calculé sur les clôtures jusqu'à j-1 inclus.
    signe( signe(r21) + signe(r63) + signe(r252) ), r_n = rendement sur n jours de trading.
    Valeurs : +1, -1, ou 0 si pas assez d'historique."""
    s = sum(np.sign(cl / cl.shift(n) - 1) for n in (21, 63, 252))
    return np.sign(s).shift(1).fillna(0)


def vol_journaliere(cl: pd.Series, n: int = 20) -> pd.Series:
    """Écart-type des log-rendements journaliers sur n jours, VALABLE PENDANT le jour j (jusqu'à j-1)."""
    return np.log(cl).diff().rolling(n).std().shift(1)


def taille_vol_cible(vol_j: float, cible: float = 0.01, plafond: float = 3.0) -> float:
    """Taille en fraction du capital (1.0 = notionnel égal au capital) pour viser `cible` de vol journalière."""
    if not np.isfinite(vol_j) or vol_j <= 0:
        return 0.0
    return float(min(plafond, cible / vol_j))


# --------------------------------------------------------------------------- #
#  Zone de bruit (Zarattini, Aziz & Barbon 2024), adaptée à l'or
# --------------------------------------------------------------------------- #
def zone_de_bruit(d: pd.DataFrame, ouverture_ldn: str = "08:00", lookback: int = 14,
                  V: float = 1.0) -> pd.DataFrame:
    """Pour chaque bougie après l'ouverture de référence (heure de Londres) du jour de trading :
      ref_j   = prix d'OUVERTURE de la bougie qui commence à `ouverture_ldn` (heure de Londres)
      mvt     = |close / ref_j - 1| de la bougie
      tau     = minutes écoulées entre l'ouverture de référence et la CLÔTURE de la bougie
      sigma   = moyenne de mvt au même tau sur les `lookback` jours de trading PRÉCÉDENTS (jour courant exclu)
      haut    = ref_j * (1 + V * sigma) ; bas = ref_j * (1 - V * sigma)
    Retourne un DataFrame aligné sur d (index identique) : ref, tau, sigma, haut, bas (NaN avant ouverture)."""
    j = jour_trading(d.t).to_numpy()
    loc = heure_locale(d.t, LDN)
    h, m = map(int, ouverture_ldn.split(":"))
    est_ouv = ((loc.dt.hour == h) & (loc.dt.minute == m)).to_numpy()

    out = pd.DataFrame(index=d.index, columns=["ref", "tau", "sigma", "haut", "bas"], dtype=float)
    ref_par_jour = pd.Series(d.open.to_numpy()[est_ouv], index=j[est_ouv])
    ref_par_jour = ref_par_jour[~ref_par_jour.index.duplicated(keep="first")]
    t_ouv = pd.Series(pd.to_datetime(d.t).to_numpy()[est_ouv], index=j[est_ouv])
    t_ouv = t_ouv[~t_ouv.index.duplicated(keep="first")]

    ref = pd.Series(j).map(ref_par_jour).to_numpy()
    t0 = pd.Series(j).map(t_ouv)
    tau = ((pd.to_datetime(d.t) + pd.Timedelta(minutes=5)) - t0.to_numpy()).dt.total_seconds() / 60
    apres = (tau.to_numpy() > 0) & np.isfinite(ref)

    mvt = np.where(apres, np.abs(d.close.to_numpy() / ref - 1), np.nan)
    tab = pd.DataFrame({"j": j, "tau": tau.to_numpy(), "mvt": mvt})[apres]
    piv = tab.pivot_table(index="j", columns="tau", values="mvt", aggfunc="last")
    sig = piv.rolling(lookback, min_periods=lookback).mean().shift(1)      # jours PRÉCÉDENTS seulement
    sig_long = sig.stack().rename("sigma").reset_index()
    tab = tab.reset_index().merge(sig_long, on=["j", "tau"], how="left").set_index("index")

    out.loc[tab.index, "ref"] = ref[tab.index]
    out.loc[tab.index, "tau"] = tab.tau
    out.loc[tab.index, "sigma"] = tab.sigma
    out["haut"] = out.ref * (1 + V * out.sigma)
    out["bas"] = out.ref * (1 - V * out.sigma)
    return out


def prix_moyen_session(d: pd.DataFrame, ouverture_ldn: str = "08:00") -> np.ndarray:
    """Proxy du VWAP (Dukascopy n'a pas de volume réel) : moyenne cumulée du prix typique
    (h+l+c)/3 sur les bougies du jour de trading qui OUVRENT à partir de l'ouverture de référence
    de Londres. NaN avant l'ouverture (et les jours sans ouverture trouvée)."""
    z = zone_de_bruit(d, ouverture_ldn=ouverture_ldn, lookback=1)   # on ne réutilise que ref/tau
    actif = (z.tau.to_numpy(dtype=float) > 0)
    j = jour_trading(d.t).to_numpy()
    p = ((d.high + d.low + d.close) / 3).to_numpy()
    s = pd.DataFrame({"j": j, "p": np.where(actif, p, np.nan)})
    m = s.groupby("j").p.transform(lambda x: x.expanding().mean()).to_numpy()
    return np.where(actif, m, np.nan)


# --------------------------------------------------------------------------- #
#  Auto-tests (python reference_formules.py)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # 1. Heure d'été : 13:30 New York = 18:30 UTC en hiver, 17:30 UTC en été
    t = pd.Series(pd.to_datetime(["2025-01-15 18:25", "2025-07-15 17:25", "2025-07-15 18:25"]))
    assert est_a(t, NY, "13:30").tolist() == [True, True, False], "DST New York"
    # 2. Ouverture de Londres 08:00 = 08:00 UTC en hiver, 07:00 UTC en été
    t = pd.Series(pd.to_datetime(["2025-01-15 07:55", "2025-07-15 06:55"]))
    assert est_a(t, LDN, "08:00").tolist() == [True, True], "DST Londres"
    # 3. Rollover : 16:55 ET appartient au jour J, 17:00 ET au jour J+1
    t = pd.Series(pd.to_datetime(["2025-01-15 21:55", "2025-01-15 22:00"]))   # 16:55 et 17:00 ET (hiver)
    jt = jour_trading(t)
    assert (jt.iloc[1] - jt.iloc[0]) == pd.Timedelta(days=1), "rollover"
    # 4. Tendance : décalée d'un jour (aucun regard vers le futur)
    cl = pd.Series(np.arange(1, 400, dtype=float))
    tr = tendance_journaliere(cl)
    assert tr.iloc[252] == 0 and tr.iloc[253] == 1, "tendance décalée"
    print("auto-tests OK")
