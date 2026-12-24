"""Vérification ALFRED des décalages de disponibilité (protocole v1.3, contexte_economique.test_independant).

Pour 50 dates d'observation par série : on télécharge la version (vintage) de la série telle qu'elle existait au jour
où NOUS la supposons disponible (t + décalage en jours ouvrés). Si la valeur de t n'y figure pas encore, notre
décalage est trop court → à allonger avant la zone A.
"""
import io
import json
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from .contexte import DECALAGES

SORTIE = Path(__file__).resolve().parents[1] / "resultats" / "ml_intraday" / "verif_alfred.json"
URL = "https://alfred.stlouisfed.org/graph/alfredgraph.csv?id={s}&vintage_date={v}&cosd={d0}&coed={d1}"


def _vintage(serie, vintage, d0, d1):
    u = URL.format(s=serie, v=vintage, d0=d0, d1=d1)
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "research-client"}), timeout=30) as r:
        txt = r.read().decode()
    d = pd.read_csv(io.StringIO(txt))
    d.columns = ["date", "v"]
    d["v"] = pd.to_numeric(d["v"], errors="coerce")
    return d.dropna()


def verifier(n=50, graine=7):
    rng = np.random.default_rng(graine)
    res = {}
    for serie, lag in DECALAGES.items():
        dates = pd.bdate_range("2010-01-04", "2026-03-31")
        echant = sorted(rng.choice(dates, n, replace=False))
        ok = tard = sans = 0
        exemples = []
        for t in echant:
            t = pd.Timestamp(t)
            dispo = t + pd.offsets.BDay(lag)
            try:
                d = _vintage(serie, dispo.date(), (t - pd.Timedelta(days=10)).date(), t.date())
            except Exception:
                sans += 1
                continue
            if d.empty:
                sans += 1
            elif str(t.date()) in set(d["date"]):
                ok += 1
            else:
                # la série n'a peut-être pas de valeur ce jour-là (férié) : on vérifie avec une version récente
                recent = _vintage(serie, "2026-11-01", (t - pd.Timedelta(days=10)).date(), t.date())
                if str(t.date()) in set(recent["date"]):
                    tard += 1
                    exemples.append(str(t.date()))
                else:
                    sans += 1
            time.sleep(0.3)
        res[serie] = {"decalage_jours_ouvres": lag, "disponible_a_temps": ok, "trop_tard": tard,
                      "non_verifiable": sans, "exemples_trop_tard": exemples[:5]}
        print(serie, res[serie])
    SORTIE.write_text(json.dumps(res, indent=2))
    return res


if __name__ == "__main__":
    verifier()
