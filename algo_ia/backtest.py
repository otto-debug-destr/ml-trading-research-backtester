"""Signal -> positions -> rendements nets de frais, portefeuille à risque égal."""
import numpy as np
import pandas as pd

VOL_CIBLE_JOUR = 0.006   # 0,6 % de volatilité quotidienne visée par marché
LEVIER_MAX = 3.0


def signal_depuis_proba(p):
    return np.clip((p - 0.5) / 0.05, -1, 1)


def rendements(table, signal, mult_frais=1.0):
    """table : sortie de construire() ; signal : Series alignée (NaN = pas de position).
    Retourne un DataFrame large (Date x marché) des rendements nets, et un dict de détails."""
    t = table[["Date", "marche", "rend_pos", "spread_exec", "vol_jour"]].copy()
    t["signal"] = signal
    t = t[t.signal.notna() & t.rend_pos.notna() & t.vol_jour.notna() & (t.vol_jour > 0)]
    t["poids"] = (t.signal * VOL_CIBLE_JOUR / t.vol_jour).clip(-LEVIER_MAX, LEVIER_MAX)
    t = t.sort_values(["marche", "Date"])
    t["chgt"] = t.groupby("marche").poids.diff().abs().fillna(t.poids.abs())
    t["frais"] = t.chgt * (t.spread_exec / 2 / 1e4) * mult_frais
    t["brut"] = t.poids * t.rend_pos
    t["net"] = t.brut - t.frais
    large = t.pivot(index="Date", columns="marche", values="net")
    port = large.mean(axis=1)  # moyenne des marchés présents ce jour-là
    det = {
        "brut": t.pivot(index="Date", columns="marche", values="brut").mean(axis=1),
        "frais": t.pivot(index="Date", columns="marche", values="frais").mean(axis=1),
        "rotation_an": t.groupby("Date").chgt.mean().mean() * 252,
        "par_marche": large,
    }
    return port, det
