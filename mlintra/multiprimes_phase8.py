"""Phase 8 : portefeuille multi-primes (protocole docs/multiprimes_phase8_protocole.md, figé avant résultat).
Usage : python -m mlintra.multiprimes_phase8
"""
import hashlib
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from . import futures_larges_phase7 as F7
from . import ml_momentum2 as M2
from . import protocole as P
from . import stats as ST
from .contexte import DECALAGES

RACINE = Path(__file__).resolve().parents[1]
FR = Path.home() / "projets" / "algo-donnees" / "facteurs_french"
DOC = RACINE / "docs" / "multiprimes_phase8_protocole.md"
SORTIE = RACINE / "resultats" / "multiprimes_phase8"
FRAIS_AN = {"UMD": 0.03, "HML": 0.01, "RMW": 0.01, "CMA": 0.01, "MKT": 0.001}
PERIODES = {"dev": ("2002-01", "2016-12"), "B": ("2017-01", "2021-12"), "C": ("2022-01", "2026-04")}


def _french(nom):
    z = zipfile.ZipFile(FR / f"{nom}.zip")
    txt = z.read(z.namelist()[0]).decode("latin-1")
    lignes, entete = [], None
    for l in txt.splitlines():
        c = [x.strip() for x in l.split(",")]
        if entete is None and len(c) > 1 and c[0] == "" and any(x for x in c[1:]):
            entete = c[1:]
            continue
        if entete and len(c[0]) == 6 and c[0].isdigit():
            lignes.append([c[0]] + c[1:])
        elif entete and lignes and (len(c[0]) != 6):
            break                                                   # fin de la section mensuelle
    d = pd.DataFrame(lignes, columns=["mois"] + entete).set_index("mois").astype(float) / 100
    d.index = pd.PeriodIndex(d.index, freq="M")
    return d[d.index <= pd.Period("2026-04", "M")]


def facteurs():
    f5 = _french("F-F_Research_Data_5_Factors_2x3_CSV")
    mom = _french("F-F_Momentum_Factor_CSV")
    out = pd.DataFrame({"MKT": f5["Mkt-RF"], "HML": f5["HML"], "RMW": f5["RMW"], "CMA": f5["CMA"],
                        "UMD": mom.iloc[:, 0]}).dropna()
    for k, fr in FRAIS_AN.items():
        out[k] = out[k] - fr / 12
    return out


def f0_mensuel():
    """P&L mensuel de F0 (en fraction du capital), net de coûts et corrigé du portage des futures."""
    t = F7.trades()

    def serie(nom, dec):
        s = M2._taux_quotidien(nom, dec)["v"]
        s.index = s.index.tz_localize(None).normalize()
        return s[~s.index.duplicated(keep="last")].sort_index()
    R = {"USD": serie("DFF", DECALAGES["DFF"]), "EUR": serie("ECBDFR", DECALAGES["ECBDFR"]),
         "JPY": serie("IRSTCI01JPM156N", "mensuel"), "AUD": serie("IRSTCI01AUM156N", "mensuel")}
    j = pd.DatetimeIndex(pd.to_datetime(t["jour"]))

    def tx(k):
        s = R[k]
        i = np.searchsorted(s.index.values, j.values, side="right") - 1
        return np.where(i >= 0, s.to_numpy()[np.clip(i, 0, None)], 0.0)
    u, e, jp, au = tx("USD"), tx("EUR"), tx("JPY"), tx("AUD")
    port = np.select([t["classe"].isin(["metaux", "indices"]).to_numpy(), (t["marche"] == "6E").to_numpy(),
                      (t["marche"] == "6J").to_numpy(), (t["marche"] == "6A").to_numpy()], [-u, e - u, jp - u, au - u], 0.0)
    t["port"] = port * (pd.to_datetime(t["t_sortie"]) - pd.to_datetime(t["t_entree"])).dt.days.to_numpy() / 365
    x = F7.regles(t)["F0"]
    x["pnl_net_frac"] = x["pnl_net_frac"] + x["sens"] * x["port"]
    r = F7.pnl(x, "dev").add(F7.pnl(x, "B"), fill_value=0).add(F7.pnl(x, "C"), fill_value=0)
    r = r[~r.index.duplicated()]
    m = r.groupby(r.index.to_period("M")).sum()
    return m[(m.index >= pd.Period("2002-01", "M")) & (m.index <= pd.Period("2026-04", "M"))]


def portefeuille(comp: pd.DataFrame) -> pd.Series:
    vol = comp.rolling(36, min_periods=24).std().shift(1)          # volatilité des 36 mois PASSÉS
    w = (1 / vol)
    w = w.div(w.sum(axis=1), axis=0)
    return (w * comp).sum(axis=1, min_count=comp.shape[1]).dropna()


def sharpe_m(r):
    return float(r.mean() / r.std(ddof=1) * np.sqrt(12)) if len(r) > 2 and r.std() > 0 else float("nan")


def dsr_mensuel(r, N, V=0.25):
    """Deflated Sharpe en unités mensuelles (même formule que stats.deflated_sharpe, √12 au lieu de √252)."""
    from scipy.stats import kurtosis, norm, skew
    r = np.asarray(r, float)
    sr, s0 = r.mean() / r.std(ddof=1), ST.sr0(V, N) / np.sqrt(12)
    den = np.sqrt(max(1 - skew(r) * sr + (kurtosis(r, fisher=False) - 1) / 4 * sr ** 2, 1e-12))
    return float(norm.cdf((sr - s0) * np.sqrt(len(r) - 1) / den))


def coupe(r, per):
    a, b = PERIODES[per]
    return r[(r.index >= pd.Period(a, "M")) & (r.index <= pd.Period(b, "M"))]


def main():
    if hashlib.sha256(DOC.read_bytes()).hexdigest() != (RACINE / "docs" / "multiprimes_phase8_protocole.sha256").read_text().split()[0]:
        raise P.ProtocoleModifie("protocole phase 8 modifié")
    SORTIE.mkdir(parents=True, exist_ok=True)
    fa = facteurs()
    f0 = f0_mensuel().rename("F0")
    base = pd.concat([f0, fa], axis=1)
    # les facteurs ont un historique avant 2002 : utilisé seulement pour estimer les volatilités passées
    base = base[base.index >= pd.Period("1999-01", "M")]
    comps = {"P1": ["F0", "UMD", "HML", "RMW", "CMA"], "P2": ["F0", "UMD", "HML", "RMW", "CMA", "MKT"]}
    pf = {k: portefeuille(base[v]) for k, v in comps.items()}
    res = {"dev": {}, "correlations_dev": coupe(base.dropna(), "dev").corr().round(2).to_dict()}
    for k in ["F0", "UMD", "HML", "RMW", "CMA", "MKT"]:
        res["dev"][k] = sharpe_m(coupe(base[k].dropna(), "dev"))
    for k, r in pf.items():
        res["dev"][k] = sharpe_m(coupe(r, "dev"))
    print(json.dumps({"dev": {k: round(v, 3) for k, v in res["dev"].items()}}, indent=1), flush=True)
    f0dev = res["dev"]["F0"]
    ok = {k: res["dev"][k] for k in pf if res["dev"][k] >= 0.80 and res["dev"][k] >= f0dev + 0.20}
    if not ok:
        res["verdict"] = "aucun portefeuille ne remplit les critères de dev : fin de la phase 8"
    else:
        k = max(ok, key=ok.get)
        rb = coupe(pf[k], "B")
        f0b = sharpe_m(coupe(base["F0"].dropna(), "B"))
        b = {"candidat": k, "sharpe": sharpe_m(rb), "sharpe_F0": f0b,
             "deflated_sharpe": dsr_mensuel(rb.to_numpy(), 101),
             "par_facteur": {c: round(sharpe_m(coupe(base[c].dropna(), "B")), 2) for c in comps[k]}}
        b["passe"] = bool(b["sharpe"] >= 0.50 and b["sharpe"] >= f0b)
        res["zone_B"] = b
        if b["passe"]:
            rc = coupe(pf[k], "C")
            res["zone_C"] = {"sharpe": sharpe_m(rc), "sharpe_F0": sharpe_m(coupe(base["F0"].dropna(), "C")),
                             "par_facteur": {c: round(sharpe_m(coupe(base[c].dropna(), "C")), 2) for c in comps[k]},
                             "rendement_cumule_%": float(rc.sum() * 100)}
            res["zone_C"]["passe"] = bool(res["zone_C"]["sharpe"] > 0)
        res["verdict"] = "voir zones"
    (SORTIE / "phase8.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=float))
    print(json.dumps({k: v for k, v in res.items() if k not in ("dev",)}, indent=1, ensure_ascii=False, default=float))


if __name__ == "__main__":
    main()
