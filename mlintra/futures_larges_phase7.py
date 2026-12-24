"""Phase 7 : momentum sur 14 futures (protocole docs/futures_larges_phase7_protocole.md, figé avant résultat)."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import portefeuille as PF
from . import protocole as P
from . import stats as ST

RACINE = Path(__file__).resolve().parents[1]
D = Path.home() / "projets" / "algo-donnees" / "futures_yahoo"
DOC = RACINE / "docs" / "futures_larges_phase7_protocole.md"
SORTIE = RACINE / "resultats" / "futures_larges_phase7"
CLASSES = {"ZT": "obligations", "ZF": "obligations", "ZN": "obligations", "ZB": "obligations", "ES": "indices",
           "NQ": "indices", "YM": "indices", "6E": "change", "6J": "change", "6A": "change", "GC": "metaux",
           "SI": "metaux", "HG": "metaux", "PL": "metaux"}
COUT = 2e-4
PERIODES = {"dev": ("2002-01-01", "2016-12-31"), "B": ("2017-01-01", "2021-12-31"), "C": ("2022-01-01", "2026-04-30")}


def trades(cout=COUT) -> pd.DataFrame:
    lignes = []
    for m, cl in CLASSES.items():
        c = pd.read_csv(D / f"{m}.csv", parse_dates=["Date"]).set_index("Date")["Close"].astype(float)
        c = c[c > 0]
        lr = np.log(c).diff()
        sig = np.sqrt((lr ** 2).ewm(halflife=42, min_periods=120).mean()) * np.sqrt(21)
        fm = c.groupby(c.index.to_period("M")).tail(1)
        for a in range(12, len(fm) - 1):
            e, x = fm.index[a], fm.index[a + 1]
            if (x.to_period("M") - e.to_period("M")).n != 1 or not np.isfinite(sig.loc[e]):
                continue
            r12 = np.log(fm.iloc[a] / fm.iloc[a - 12])
            r121 = np.log(fm.iloc[a - 1] / fm.iloc[a - 12])
            mv = fm.iloc[a + 1] / fm.iloc[a] - 1
            te = pd.Timestamp(e).tz_localize("UTC") + pd.Timedelta(hours=21)
            ts = pd.Timestamp(x).tz_localize("UTC") + pd.Timedelta(hours=21)
            lignes.append({"marche": m, "classe": cl, "jour": e.date(), "session": "mois", "t_entree": te, "t_sortie": ts,
                           "sigma": float(sig.loc[e]), "r12": r12, "z121": r121 / (sig.loc[e] * np.sqrt(11)), "mvt": mv})
    t = pd.DataFrame(lignes)
    t["cout_spread_frac"] = 0.0
    t["cout_commission_frac"] = cout
    return t


def regle(t, sens, garder):
    x = t[garder].copy()
    x["sens"] = sens[garder]
    x["pnl_net_frac"] = x["sens"] * x["mvt"] - x["cout_commission_frac"]
    return x.reset_index(drop=True)


def regles(t):
    s0 = np.sign(t["r12"]).to_numpy()
    f0 = regle(t, s0, s0 != 0)
    s1, g1 = np.zeros(len(t)), np.zeros(len(t), bool)
    for _, idx in t.groupby(pd.to_datetime(t["jour"]).dt.to_period("M")).groups.items():
        g = t.loc[idx, "z121"].dropna().sort_values()
        k = len(g) // 3
        if k:
            s1[g.index[:k]], g1[g.index[:k]] = -1, True
            s1[g.index[-k:]], g1[g.index[-k:]] = 1, True
    return {"F0": f0, "F1": regle(t, s1, g1)}


def pnl(x, periode, mult=1.0):
    deb, fin = PERIODES[periode]
    j = pd.to_datetime(x["jour"])
    xx = x[(j >= pd.Timestamp(deb) - pd.Timedelta(days=31)) & (j <= pd.Timestamp(fin))].reset_index(drop=True)
    return PF.pnl_journalier(PF.livre(xx, np.ones(len(xx)), cout_mult=mult), deb, fin)


def main():
    if hashlib.sha256(DOC.read_bytes()).hexdigest() != (RACINE / "docs" / "futures_larges_phase7_protocole.sha256").read_text().split()[0]:
        raise P.ProtocoleModifie("protocole phase 7 modifié")
    SORTIE.mkdir(parents=True, exist_ok=True)
    R = regles(trades())
    res = {"dev": {}}
    for k, x in R.items():
        r = pnl(x, "dev")
        par_classe = {c: round(ST.sharpe(pnl(x[x["classe"] == c].reset_index(drop=True), "dev")), 2) for c in set(CLASSES.values())}
        res["dev"][k] = {"sharpe": ST.sharpe(r), "t": ST.t_stat_journalier(r), "trades": int((pd.to_datetime(x["jour"]) < "2017-01-01").sum()),
                         "sharpe_par_classe": par_classe}
    print(json.dumps(res["dev"], indent=1, default=float), flush=True)
    ok = {k: v for k, v in res["dev"].items() if v["sharpe"] >= 0.40 and v["t"] >= 2}
    if not ok:
        res["verdict"] = "aucune règle ≥ 0,40 et t ≥ 2 en dev : fin de la phase 7"
    else:
        k = max(ok, key=lambda z: ok[z]["sharpe"])
        rb, rb2 = pnl(R[k], "B"), pnl(R[k], "B", 2.0)
        b = {"candidat": k, "sharpe": ST.sharpe(rb), "sharpe_couts_x2": ST.sharpe(rb2), "t": ST.t_stat_journalier(rb),
             "deflated_sharpe": ST.deflated_sharpe(rb.to_numpy(), 0.25, 99)}
        b["passe"] = bool(b["sharpe"] > 0.30 and b["sharpe_couts_x2"] > 0)
        res["zone_B"] = b
        if b["passe"]:
            rc = pnl(R[k], "C")
            res["zone_C"] = {"sharpe": ST.sharpe(rc), "t": ST.t_stat_journalier(rc), "passe": bool(ST.sharpe(rc) > 0)}
    (SORTIE / "phase7.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=float))
    print(json.dumps({k: v for k, v in res.items() if k != "dev"}, indent=1, ensure_ascii=False, default=float))


if __name__ == "__main__":
    main()
