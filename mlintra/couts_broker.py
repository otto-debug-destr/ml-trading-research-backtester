"""Rapport spread broker / spread Dukascopy par marché (protocole couts.spread_broker_par_classe).

Broker : relevé en lecture seule du compte démo (resultats/ml_intraday/couts/spreads_broker.csv), spread en bps du
prix milieu, médiane par heure UTC. Dukascopy : spread en bps, médiane par heure UTC sur les 4 derniers mois
autorisés (01/2026 → 04/2026 ; rien après le 01/05/2026). Le rapport retenu est le 75e centile des rapports horaires
(plus prudent que la médiane car le relevé ne couvre qu'environ une journée), puis max(1 ; rapport).
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import protocole as P
from .donnees import charger_marche

RACINE = Path(__file__).resolve().parents[1]
RELEVE = RACINE / "resultats" / "ml_intraday" / "couts" / "spreads_broker.csv"
SORTIE = RACINE / "resultats" / "ml_intraday" / "couts" / "rapports_spread.json"
NOMS = {}


def rapports():
    p = P.charger()
    b = pd.read_csv(RELEVE)
    b["marche"] = b["marche"].replace(NOMS)
    b["t"] = pd.to_datetime(b["t_releve_utc"], utc=True)
    b["bps"] = b["spread"] / ((b["bid"] + b["ask"]) / 2) * 1e4
    b["h"] = b["t"].dt.hour
    out = {}
    for marche, cfg in p["donnees"]["marches"].items():
        bb = b[b["marche"] == marche]
        if bb.empty:
            out[marche] = {"statut": "non relevé"}
            continue
        hb = bb.groupby("h")["bps"].median()
        d = charger_marche(cfg["fichier"])
        d = d[d.index >= pd.Timestamp("2026-01-01", tz=d.index.tz)]
        d = d[d["active"]]
        mid = (d["bo"] + d["ao"]) / 2
        dk = ((d["ao"] - d["bo"]) / mid * 1e4)
        hd = dk.groupby(d.index.tz_convert("UTC").hour).median()
        commun = hb.index.intersection(hd.index)
        r = (hb[commun] / hd[commun]).replace([np.inf, -np.inf], np.nan).dropna()
        out[marche] = {
            "heures_comparees": int(len(r)),
            "spread_broker_bps_median": round(float(bb["bps"].median()), 3),
            "spread_dukascopy_bps_median": round(float(dk.median()), 3),
            "rapport_median": round(float(r.median()), 3),
            "rapport_q75": round(float(r.quantile(0.75)), 3),
            "multiplicateur_retenu": round(max(1.0, float(r.quantile(0.75))), 3),
        }
    SORTIE.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    return out


if __name__ == "__main__":
    for k, v in rapports().items():
        print(f"{k:10s} {v}")
