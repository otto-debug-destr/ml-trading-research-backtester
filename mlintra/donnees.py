"""Bougies 1 h Dukascopy bid + ask d'un marché, en UTC, coupées au 30/04/2026 (mai-oct. 2026 jamais utilisé)."""
from pathlib import Path

import numpy as np
import pandas as pd

DOSSIER = Path.home() / "projets" / "algo-donnees" / "dukascopy" / "h1"
FIN_UTILISABLE = pd.Timestamp("2026-05-01", tz="UTC")       # exclue


def _fichier(prefixe: str, cote: str) -> Path:
    f = sorted(DOSSIER.glob(f"{prefixe}-{cote}-*.csv"))
    if len(f) != 1:
        raise FileNotFoundError(f"{prefixe}-{cote} : {len(f)} fichiers trouvés")
    return f[0]


def _lire(f: Path) -> pd.DataFrame:
    d = pd.read_csv(f)
    d["t"] = pd.to_datetime(d["timestamp"], unit="ms", utc=True)
    d = d[d["t"] < FIN_UTILISABLE]                          # coupe immédiate, avant tout calcul
    d = d.drop(columns=["timestamp"]).set_index("t").sort_index()
    d.index = d.index.as_unit("ns")
    return d


def charger_marche(prefixe: str, debut: str | None = None) -> pd.DataFrame:
    """Colonnes : bo bh bl bc (bid), ao ah al ac (ask), mo mh ml mc (milieu), spread (ask-bid à l'ouverture)."""
    b = _lire(_fichier(prefixe, "bid"))
    a = _lire(_fichier(prefixe, "ask"))
    b.columns = ["bo", "bh", "bl", "bc"] + [f"b_{c}" for c in b.columns[4:]]
    a.columns = ["ao", "ah", "al", "ac"] + [f"a_{c}" for c in a.columns[4:]]
    d = b[["bo", "bh", "bl", "bc"]].join(a[["ao", "ah", "al", "ac"]], how="inner")
    if debut is not None:
        d = d[d.index >= pd.Timestamp(debut, tz="UTC")]
    d = d[d.index.minute == 0]
    for x in "ohlc":
        d[f"m{x}"] = (d[f"b{x}"] + d[f"a{x}"]) / 2
    d["spread"] = d["ao"] - d["bo"]
    # bougie « active » : le prix a bougé ; les bougies plates (week-end, fermeture) restent mais ne comptent pas
    d["active"] = d["bh"] > d["bl"]
    if d.index.max() >= FIN_UTILISABLE:
        raise AssertionError("données après le 30/04/2026 chargées")
    if (d["spread"] < 0).any():
        d.loc[d["spread"] < 0, "spread"] = np.nan
    return d
