"""Données Dukascopy 1 h (bid + ask) -> bougies 1h / 4h / 1d au prix milieu, avec demi-spread réel.
Cache parquet pour que les lancements suivants prennent < 1 s par marché."""
from pathlib import Path
import glob

import numpy as np
import pandas as pd

import os

# Dossier des données : variable d'environnement ALGO_DONNEES, sinon l'emplacement d'origine.
RACINE = Path(os.environ.get("ALGO_DONNEES", Path.home() / "projets" / "algo-donnees"))
CACHE = Path(__file__).resolve().parent.parent / ".cache"

MARCHES = {  # nom affiché -> préfixe de fichier Dukascopy (dossier dukascopy/h1)
    "EURUSD": "eurusd", "USDJPY": "usdjpy", "AUDUSD": "audusd",
    "Or": "xauusd", "Argent": "xagusd", "Brent": "brentcmdusd",
    "S&P500": "usa500idxusd", "Nasdaq100": "usatechidxusd", "DAX": "deuidxeur", "Nikkei": "jpnidxjpy",
}
SCELLES = {  # jamais utilisés sauf « examen final » (dossier scelle)
    "GBPUSD": "gbpusd", "USDCAD": "usdcad", "USDCHF": "usdchf", "NZDUSD": "nzdusd",
    "ASX200": "ausidxaud", "CAC40": "fraidxeur", "FTSE100": "gbridxgbp",
}
UNITES = ("5m", "1h", "4h", "1d")
M5 = {"Or": "xauusd"}  # marchés disponibles en bougies 5 min (dossier dukascopy/m5)
DECALAGE_JOUR = pd.Timedelta(hours=2)  # la journée forex commence à 22:00 UTC


def _fichiers(prefixe, scelle):
    if scelle:
        return RACINE / f"scelle/{prefixe}-h1-bid.csv", RACINE / f"scelle/{prefixe}-h1-ask.csv"
    b = sorted(glob.glob(str(RACINE / f"dukascopy/h1/{prefixe}-h1-bid-*.csv")))
    a = sorted(glob.glob(str(RACINE / f"dukascopy/h1/{prefixe}-h1-ask-*.csv")))
    if not b or not a:
        raise FileNotFoundError(f"Données 1 h introuvables pour {prefixe}")
    return Path(b[0]), Path(a[0])


def charger_h1(nom, scelle=False, m5=False):
    prefixe = M5[nom] if m5 else (SCELLES if scelle else MARCHES)[nom]
    CACHE.mkdir(exist_ok=True)
    cache = CACHE / f"{'S_' if scelle else ''}{prefixe}_{'m5' if m5 else 'h1'}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    if m5:
        fb = Path(sorted(glob.glob(str(RACINE / f"dukascopy/m5/{prefixe}-m5-bid-*.csv")))[0])
        fa = Path(sorted(glob.glob(str(RACINE / f"dukascopy/m5/{prefixe}-m5-ask-*.csv")))[0])
    else:
        fb, fa = _fichiers(prefixe, scelle)
    b, a = pd.read_csv(fb), pd.read_csv(fa)
    x = b.merge(a, on="timestamp", suffixes=("_b", "_a"))
    x = x[x.high_b > x.low_b]  # bougies plates = heures sans cotation, remplies par Dukascopy
    d = pd.DataFrame({"t": pd.to_datetime(x.timestamp.values, unit="ms")})
    for k in ["open", "high", "low", "close"]:
        d[k] = (x[k + "_b"].values + x[k + "_a"].values) / 2
    d["demi_spread"] = np.clip((x.close_a.values - x.close_b.values) / 2 / d.close.values, 0, 0.01)
    d = d.sort_values("t").reset_index(drop=True)
    d.to_parquet(cache)
    return d


def _agreger(h1, cle):
    g = h1.groupby(cle, sort=True)
    out = pd.DataFrame({"t": g.t.first(), "open": g.open.first(), "high": g.high.max(),
                        "low": g.low.min(), "close": g.close.last(),
                        "demi_spread": g.demi_spread.median(), "n": g.t.size()})
    return out.reset_index(drop=True)


def charger(nom, unite="1d", debut=None, fin=None, scelle=False):
    """Bougies d'un marché. Colonnes : t, open, high, low, close, demi_spread, jour.
    t = heure d'OUVERTURE de la bougie (UTC)."""
    if unite not in UNITES:
        raise ValueError(f"Unité inconnue {unite} (choix : {UNITES})")
    if unite == "5m":
        if nom not in M5 or scelle:
            raise ValueError(f"Pas de bougies 5 min pour {nom} (disponibles : {list(M5)})")
        h1 = charger_h1(nom, m5=True)
    else:
        h1 = charger_h1(nom, scelle)
    if unite in ("1h", "5m"):
        d = h1.copy()
    elif unite == "4h":
        d = _agreger(h1, (h1.t + DECALAGE_JOUR).dt.floor("4h"))
    else:
        d = _agreger(h1, (h1.t + DECALAGE_JOUR).dt.normalize())
        d = d[d.n >= 4]  # enlève les bouts de journée (fériés, ouvertures du dimanche)
    d = d.drop(columns="n", errors="ignore")
    d["jour"] = (d.t + DECALAGE_JOUR).dt.normalize()
    if debut:
        d = d[d.t >= pd.Timestamp(debut)]
    if fin:
        d = d[d.t < pd.Timestamp(fin)]
    return d.reset_index(drop=True)
