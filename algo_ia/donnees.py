"""Chargement des données : panel journalier, macro décalée, marchés scellés."""
from pathlib import Path

import numpy as np
import pandas as pd

RACINE = Path.home() / "projets" / "algo-donnees"
MACRO = ["VIXCLS", "DGS10", "T10Y2Y", "BAA10Y", "DTWEXBGS"]


def charger_panel(chemin=RACINE / "panel/journalier.parquet"):
    """Panel long : Date, marche, open, high, low, close, spread_bps (spread complet, en bps)."""
    d = pd.read_parquet(chemin)
    d = d.rename(columns={"Marché": "marche", "Open": "open", "High": "high", "Low": "low",
                          "Close": "close", "Spread_bps": "spread_bps"})
    d["Date"] = pd.to_datetime(d["Date"])
    d = d[(d.high >= d.low) & (d.close > 0) & (d.open > 0)]
    # Spread manquant (DAX Yahoo avant 2013, quelques trous) -> médiane du marché.
    med = d.groupby("marche").spread_bps.transform("median")
    d["spread_bps"] = d.spread_bps.fillna(med)
    return d[["Date", "marche", "open", "high", "low", "close", "spread_bps"]] \
        .sort_values(["marche", "Date"]).reset_index(drop=True)


def charger_macro(racine=RACINE / "macro"):
    """Macro FRED journalière, indexée par la date où elle est CONNUE (= observation + 1 jour ouvré)."""
    series = []
    for nom in MACRO:
        s = pd.read_csv(racine / f"{nom}.csv", na_values=["", "."])
        s["observation_date"] = pd.to_datetime(s["observation_date"])
        s = s.dropna().set_index("observation_date")[nom]
        s.index = s.index + pd.offsets.BDay(1)  # publiée le lendemain
        series.append(s)
    m = pd.concat(series, axis=1).sort_index()
    return m.ffill()


def h1_vers_journalier(bid_csv, ask_csv, nom):
    """Bougies 1 h Dukascopy (bid/ask) -> journalier, jour UTC, week-end retiré.
    Même format que le panel."""
    b = pd.read_csv(bid_csv)
    a = pd.read_csv(ask_csv)
    x = b.merge(a, on="timestamp", suffixes=("_b", "_a"))
    x["t"] = pd.to_datetime(x["timestamp"], unit="ms")
    # Bougies plates = marché fermé (Dukascopy remplit les heures sans cotation).
    x = x[(x.high_b > x.low_b)]
    mid = pd.DataFrame({"t": x.t})
    for k in ["open", "high", "low", "close"]:
        mid[k] = (x[k + "_b"].values + x[k + "_a"].values) / 2
    mid["spread_bps"] = (x.close_a.values - x.close_b.values) / mid.close.values * 1e4
    mid["Date"] = mid.t.dt.normalize()
    g = mid.groupby("Date")
    j = pd.DataFrame({"open": g.open.first(), "high": g.high.max(), "low": g.low.min(),
                      "close": g.close.last(), "spread_bps": g.spread_bps.median()}).reset_index()
    j = j[j.Date.dt.day_of_week < 5]
    j["marche"] = nom
    j["spread_bps"] = j.spread_bps.clip(lower=0)
    return j[["Date", "marche", "open", "high", "low", "close", "spread_bps"]]


SCELLES = {
    "GBP/USD": "gbpusd", "USD/CAD": "usdcad", "USD/CHF": "usdchf", "NZD/USD": "nzdusd",
    "ASX 200": "ausidxaud", "CAC 40": "fraidxeur", "FTSE 100": "gbridxgbp",
}


def charger_scelles(racine=RACINE / "scelle"):
    parts = [h1_vers_journalier(racine / f"{f}-h1-bid.csv", racine / f"{f}-h1-ask.csv", nom)
             for nom, f in SCELLES.items()]
    return pd.concat(parts).sort_values(["marche", "Date"]).reset_index(drop=True)
