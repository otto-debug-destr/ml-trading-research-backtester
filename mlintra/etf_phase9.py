"""Phase 9 : F0 achat-ou-cash sans levier (protocole docs/etf_phase9_protocole.md)."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import futures_larges_phase7 as F7
from . import multiprimes_phase8 as M8
from . import protocole as P

RACINE = Path(__file__).resolve().parents[1]
DOC = RACINE / "docs" / "etf_phase9_protocole.md"
SORTIE = RACINE / "resultats" / "etf_phase9"


def mensuel():
    t = F7.trades()
    t = t[t["r12"] > 0].copy()
    t["w_brut"] = 1.0 / t["sigma"]
    # poids inverses à la volatilité parmi les marchés éligibles du mois (même échelle de risque que F0), puis ≤ 100 %
    mois = pd.to_datetime(t["jour"]).dt.to_period("M")
    n_marches = 14
    t["w"] = t["w_brut"] / t.groupby(mois)["w_brut"].transform(lambda s: s.sum()) * (t.groupby(mois)["w_brut"].transform("count") / n_marches)
    t["r"] = t["w"] * (t["mvt"] - F7.COUT - 0.002 / 12)
    t["mois_sortie"] = pd.to_datetime(t["t_sortie"]).dt.tz_localize(None).dt.to_period("M")
    r = t.groupby("mois_sortie")["r"].sum()
    expo = t.groupby("mois_sortie")["w"].sum()
    idx = pd.period_range("2002-02", "2026-04", freq="M")
    return r.reindex(idx, fill_value=0.0), expo.reindex(idx, fill_value=0.0)


def stats(r):
    eq = (1 + r).cumprod()
    return {"sharpe": round(M8.sharpe_m(r), 3), "rend_an_%": round(float((eq.iloc[-1] ** (12 / len(r)) - 1) * 100), 2),
            "vol_an_%": round(float(r.std() * np.sqrt(12) * 100), 2),
            "pire_baisse_%": round(float((eq / eq.cummax() - 1).min() * 100), 1)}


def main():
    if hashlib.sha256(DOC.read_bytes()).hexdigest() != (RACINE / "docs" / "etf_phase9_protocole.sha256").read_text().split()[0]:
        raise P.ProtocoleModifie("protocole phase 9 modifié")
    SORTIE.mkdir(parents=True, exist_ok=True)
    r, expo = mensuel()
    res = {"dev": stats(M8.coupe(r, "dev")), "exposition_moyenne_%": round(float(expo.mean() * 100), 1)}
    print(json.dumps(res, indent=1), flush=True)
    if res["dev"]["sharpe"] >= 0.40:
        res["B"] = stats(M8.coupe(r, "B"))
        if res["B"]["sharpe"] > 0.30:
            res["C"] = stats(M8.coupe(r, "C"))
    res["passe"] = bool("C" in res and res["C"]["sharpe"] > 0)
    tout = r[r.index >= pd.Period("2002-02", "M")]
    res["2002_2026"] = stats(tout)
    res["gain_annuel_3500_eur"] = round(3500 * res["2002_2026"]["rend_an_%"] / 100)
    res["par_annee_%"] = {str(k): round(v * 100, 1) for k, v in r.groupby(r.index.year).sum().items()}
    (SORTIE / "phase9.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))
    print(json.dumps({k: v for k, v in res.items() if k != "dev"}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
