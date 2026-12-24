"""Momentum phase 2 (protocole docs/ml_momentum_phase2_protocole.md, figé le 28/11/2026 avant tout résultat).

Coûts v2 (swaps broker mesurés + portage historique par les taux), variables COT et portage, variantes R1/R2, ML.
Usage : python -m mlintra.ml_momentum2
"""
import hashlib
import json
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from . import ml_momentum as MM
from . import porte0 as P0
from . import protocole as P
from . import stats as ST
from . import temoins as TE
from . import zones as Z
from .contexte import DECALAGES, joindre_asof
from .donnees import charger_marche
from .table import commission_par_cote

RACINE = Path(__file__).resolve().parents[1]
DONNEES = Path.home() / "projets" / "algo-donnees"
SORTIE = RACINE / "resultats" / "ml_momentum2"
DOC = RACINE / "docs" / "ml_momentum_phase2_protocole.md"
SWAPS = RACINE / "resultats" / "ml_momentum" / "swaps_broker_2026-11-28.json"
N_ESSAIS = 85
DEV_DEB, DEV_FIN = "2009-01-01", "2016-12-31"
COT = {"EURUSD": ("099741", 1), "USDJPY": ("097741", -1), "AUDUSD": ("232741", 1), "Or": ("088691", 1),
       "Argent": ("084691", 1), "Brent": ("067651", 1), "SP500": ("13874A", 1), "Nasdaq100": ("209742", 1),
       "Nikkei": ("240741", 1)}


def _verifier_protocole():
    attendu = (RACINE / "docs" / "ml_momentum_phase2_protocole.sha256").read_text().split()[0]
    if hashlib.sha256(DOC.read_bytes()).hexdigest() != attendu:
        raise P.ProtocoleModifie("protocole phase 2 modifié après gel")


# ------------------------------------------------------------------ coûts v2
def swaps_annuels() -> dict:
    """%/an du notionnel (fraction) : portage actuel symétrique et marge par côté."""
    d = json.loads(SWAPS.read_text())
    out = {}
    for m, v in d.items():
        prix = (v["bid"] + v["ask"]) / 2
        f = (lambda s: s * v["point"] * 365 / prix) if v["swap_mode"] == 1 else (lambda s: s * 365 / prix)
        lo, co = f(v["swap_long"]), f(v["swap_short"])
        out[m] = {"long": lo, "court": co, "portage_actuel": (lo - co) / 2, "marge": -(lo + co) / 2}
    return out


def _taux_quotidien(nom, decalage_j):
    f = DONNEES / ("taux" if nom in ("DFF", "ECBDFR") else "macro") / f"{nom}.csv"
    s = pd.read_csv(f)
    s.columns = ["date", "v"]
    s["v"] = pd.to_numeric(s["v"], errors="coerce") / 100
    s = s.dropna()
    s["date"] = pd.to_datetime(s["date"])
    s = s[s["date"] < "2026-05-01"]
    if decalage_j == "mensuel":                          # OCDE : utilisable 2 mois après la fin du mois
        dispo = (s["date"] + pd.offsets.MonthEnd(0) + pd.offsets.MonthBegin(2))
    else:
        dispo = s["date"] + pd.offsets.BDay(decalage_j)
    return pd.DataFrame({"v": s["v"].to_numpy()}, index=pd.DatetimeIndex(dispo).tz_localize("UTC").as_unit("ns"))


def portage_historique(t: pd.DataFrame) -> pd.Series:
    """Portage annuel (fraction) d'un ACHAT, connu à l'entrée (jointure strictement antérieure)."""
    taux = {"USD": _taux_quotidien("DFF", DECALAGES["DFF"]), "EUR": _taux_quotidien("ECBDFR", DECALAGES["ECBDFR"]),
            "JPY": _taux_quotidien("IRSTCI01JPM156N", "mensuel"), "AUD": _taux_quotidien("IRSTCI01AUM156N", "mensuel")}
    r = {}
    for k, tab in taux.items():
        j = joindre_asof(t, tab.rename(columns={"v": f"r_{k}"}))
        r[k] = j[f"r_{k}"]
    formule = {"EURUSD": r["EUR"] - r["USD"], "USDJPY": r["USD"] - r["JPY"], "AUDUSD": r["AUD"] - r["USD"],
               "Or": -r["USD"], "Argent": -r["USD"], "SP500": -r["USD"], "Nasdaq100": -r["USD"],
               "DAX": -r["EUR"], "Nikkei": -r["JPY"], "Brent": r["USD"] * 0.0}
    out = pd.Series(np.nan, index=t.index)
    for m, s in formule.items():
        k = t["marche"] == m
        out[k] = s[k]
    return out


# ------------------------------------------------------------------ COT
def cot() -> pd.DataFrame:
    lignes = []
    for f in sorted((DONNEES / "cot").glob("deacot*.zip")):
        z = zipfile.ZipFile(f)
        d = pd.read_csv(z.open(z.namelist()[0]), low_memory=False)
        d["code"] = d["CFTC Contract Market Code"].astype(str).str.strip()
        d = d[d["code"].isin([c for c, _ in COT.values()])]
        lignes.append(pd.DataFrame({
            "code": d["code"], "date": pd.to_datetime(d["As of Date in Form YYYY-MM-DD"]),
            "oi": d["Open Interest (All)"], "nc_l": d["Noncommercial Positions-Long (All)"],
            "nc_s": d["Noncommercial Positions-Short (All)"], "co_l": d["Commercial Positions-Long (All)"],
            "co_s": d["Commercial Positions-Short (All)"]}))
    c = pd.concat(lignes).drop_duplicates(["code", "date"]).sort_values(["code", "date"])
    c = c[c["date"] < "2026-05-01"]
    out = []
    for code, g in c.groupby("code"):
        g = g.set_index("date")
        for nom, (l, s) in {"nc": ("nc_l", "nc_s"), "co": ("co_l", "co_s")}.items():
            x = (g[l] - g[s]) / g["oi"]
            mu, sd = x.rolling(156, min_periods=52).mean(), x.rolling(156, min_periods=52).std()
            g[f"{nom}_z"] = (x - mu) / sd
            g[f"{nom}_d4"] = (x - x.shift(4)) / sd
        g["code"] = code
        g["dispo"] = (g.index + pd.Timedelta(days=6)).tz_localize("UTC").as_unit("ns")
        out.append(g.reset_index()[["code", "dispo", "nc_z", "nc_d4", "co_z", "co_d4"]])
    return pd.concat(out)


def ajouter_cot(t: pd.DataFrame) -> pd.DataFrame:
    c = cot()
    for col in ("v_cot_nc_z", "v_cot_nc_d4", "v_cot_co_z", "v_cot_co_d4", "dispo_cot"):
        t[col] = np.nan if col != "dispo_cot" else pd.NaT
    t["dispo_cot"] = pd.to_datetime(t["dispo_cot"], utc=True).dt.as_unit("ns")
    for m, (code, signe) in COT.items():
        k = t["marche"] == m
        if not k.any():
            continue
        tab = c[c["code"] == code].set_index("dispo")[["nc_z", "nc_d4", "co_z", "co_d4"]].sort_index()
        tab["dispo_cot"] = tab.index
        j = joindre_asof(t[k], tab)
        for a, b in (("nc_z", "v_cot_nc_z"), ("nc_d4", "v_cot_nc_d4"), ("co_z", "v_cot_co_z"), ("co_d4", "v_cot_co_d4")):
            t.loc[k, b] = j[a] * signe
        t.loc[k, "dispo_cot"] = j["dispo_cot"]
    return t


# ------------------------------------------------------------------ tables par règle
def base() -> pd.DataFrame:
    """Table R0 de la phase 1, recalculée avec les deux sens possibles et les coûts v2."""
    _verifier_protocole()
    MM._verifier_protocole()
    t = pd.read_parquet(RACINE / "resultats" / "ml_momentum" / "trades.parquet")
    jours = (pd.to_datetime(t["t_sortie"]) - pd.to_datetime(t["t_entree"])).dt.days
    sw = swaps_annuels()
    t["_marge"] = t["marche"].map({m: v["marge"] for m, v in sw.items()}) * jours / 365
    t["_portage_achat"] = portage_historique(t)
    t["_jours"] = jours
    t = ajouter_cot(t)
    # prix des deux sens à partir des clôtures bid/ask (reconstruites depuis la table : on relit les marchés)
    p = P.charger()
    pa, pv = {}, {}
    for m, cfg in p["donnees"]["marches"].items():
        j = MM._jours(charger_marche(cfg["fichier"]), m, p)
        j.index = j["t_cloture"]
        pa[m], pv[m] = j["ac"], j["bc"]
    ae = np.array([pa[m].get(e, np.nan) for m, e in zip(t["marche"], t["t_entree"])])
    be = np.array([pv[m].get(e, np.nan) for m, e in zip(t["marche"], t["t_entree"])])
    ax = np.array([pa[m].get(x, np.nan) for m, x in zip(t["marche"], t["t_sortie"])])
    bx = np.array([pv[m].get(x, np.nan) for m, x in zip(t["marche"], t["t_sortie"])])
    t["_mvt_achat"] = (bx - ae) / ae                      # spread inclus
    t["_mvt_vente"] = (be - ax) / be
    t["_comm"] = [2 * commission_par_cote(m, c, pe, p) / pe for m, c, pe in zip(t["marche"], t["classe"], ae)]
    t["_demi_spread"] = t["cout_spread_frac"]
    return t


def regle(t: pd.DataFrame, sens: np.ndarray, garder=None) -> pd.DataFrame:
    """Trades d'une règle : sens imposé (+1/−1), P&L net v2, cible ; variables × sens recalculées."""
    x = t.copy()
    s = np.asarray(sens, float)
    ancien = x["sens"].to_numpy()
    mvt = np.where(s > 0, x["_mvt_achat"], x["_mvt_vente"])
    swap = s * x["_portage_achat"].fillna(0) * x["_jours"] / 365 - x["_marge"]
    x["pnl_net_frac"] = mvt - x["_comm"] + swap
    x["cout_commission_frac"] = x["_comm"] + x["_marge"]
    x["pnl_brut_frac"] = x["pnl_net_frac"] + x["_demi_spread"] + x["cout_commission_frac"]
    x["cible"] = (x["pnl_net_frac"] > 0).astype(int)
    for c in ("v_coherence",):
        x[c] = x[c] * ancien * s
    x["v_portage"] = x["_portage_achat"] * s / (x["sigma"] * np.sqrt(12))
    for c in ("v_cot_nc_z", "v_cot_nc_d4", "v_cot_co_z", "v_cot_co_d4"):
        x[c] = x[c] * s
    x["sens"] = s.astype(int)
    if garder is not None:
        x = x[np.asarray(garder)]
    x["dispo_max"] = x[[c for c in x.columns if c.startswith("dispo_")]].max(axis=1)
    if not (x["dispo_max"] <= x["t_entree"]).all():
        raise AssertionError("donnée postérieure à l'entrée")
    return x.drop(columns=[c for c in x.columns if c.startswith("_")]).reset_index(drop=True)


def regles(t):
    r0 = t["sens"].to_numpy()
    vote = np.sign(np.sign(t["v_r_1m"]) + np.sign(t["v_r_3m"]) + np.sign(t["v_r_12m"])).to_numpy()
    vote = np.where(vote == 0, r0, vote)
    garde_r2 = (t["_portage_achat"].fillna(0) * r0 >= 0).to_numpy()
    return {"R0": regle(t, r0), "R1": regle(t, vote), "R2": regle(t, r0, garde_r2)}


def sharpe_regle(x, deb, fin):
    return ST.sharpe(TE.regle_seule(x[(pd.to_datetime(x["jour"]) >= pd.Timestamp(deb) - pd.Timedelta(days=31))
                                     & (pd.to_datetime(x["jour"]) <= pd.Timestamp(fin))].reset_index(drop=True), deb, fin))


def _brancher():
    SORTIE.mkdir(parents=True, exist_ok=True)
    Z.SORTIE = SORTIE
    P0.SORTIE = SORTIE
    Z.N_ESSAIS_TOTAL = N_ESSAIS


def _ecrire(nom, obj):
    (SORTIE / nom).write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=float))


def main():
    _brancher()
    t = base()
    R = regles(t)
    for k, x in R.items():
        x.to_parquet(SORTIE / f"trades_{k}.parquet", index=False)
    dev = {k: sharpe_regle(x, DEV_DEB, DEV_FIN) for k, x in R.items()}
    print("swaps", json.dumps({m: {a: round(b * 100, 2) for a, b in v.items()} for m, v in swaps_annuels().items()}), flush=True)
    print("Sharpe dev 2009-2016 :", {k: round(v, 3) for k, v in dev.items()},
          "| trades dev", {k: int((pd.to_datetime(x["jour"]) < "2017-01-01").sum()) for k, x in R.items()}, flush=True)
    # ML sur R0 avec COT + portage
    _ecrire("porte0.json", {"continuer": True, "note": "phase 2 : pas de porte 0 (protocole §3), ML jugé par la zone A v1.5"})
    t0 = time.time()
    a = Z.zone_A(R["R0"])
    print(f"ZONE A ML {time.time() - t0:.0f}s", json.dumps({k: a.get(k) for k in ("passe", "choix", "regle_wf", "diagnostics")},
                                                          ensure_ascii=False, default=float, indent=1), flush=True)
    print("essais", json.dumps({k: [round(v, 3) for v in (e["sharpe_wf"], e["mediane_cpcv"], e["pire_chemin"])]
                                for k, e in a["essais"].items()}), flush=True)
    cand = {k: v for k, v in dev.items() if k in ("R1", "R2") and v >= dev["R0"] + 0.10}
    if a.get("passe") and a["essais"][a["choix"]]["sharpe_wf"] >= dev["R0"] + 0.10:
        cand["ML"] = a["essais"][a["choix"]]["sharpe_wf"]
    res = {"sharpe_dev": dev, "zone_A_ml": {k: a.get(k) for k in ("passe", "choix", "regle_wf", "diagnostics")},
           "candidats": cand}
    if not cand:
        res["verdict"] = "aucun candidat ne bat R0 de 0,10 en dev : fin de la phase 2"
        _ecrire("phase2.json", res)
        print(res["verdict"], flush=True)
        return
    choix = max(cand, key=cand.get)
    res["candidat"] = choix
    b0 = sharpe_regle(R["R0"], "2017-01-01", "2021-12-31")
    if choix == "ML":
        b = Z.zone_B(R["R0"])
        sh_b = b["sharpe"]
        r2 = b["criteres"]["sharpe_couts_x2"]
        t_b = b["criteres"]["t_stat"]
        dsr = b["criteres"]["deflated_sharpe"]
    else:
        x = R[choix]
        xb = x[(pd.to_datetime(x["jour"]) >= "2016-12-01") & (pd.to_datetime(x["jour"]) <= "2021-12-31")].reset_index(drop=True)
        r = TE.regle_seule(xb, "2017-01-01", "2021-12-31")
        from . import portefeuille as PF
        r2s = PF.pnl_journalier(PF.livre(xb, np.ones(len(xb)), cout_mult=2.0), "2017-01-01", "2021-12-31")
        sh_b, r2, t_b = ST.sharpe(r), ST.sharpe(r2s), ST.t_stat_journalier(r)
        dsr = ST.deflated_sharpe(r.to_numpy(), 0.25, N_ESSAIS)
    crit = {"sharpe_pos": sh_b > 0, "bat_R0_de_0_10": sh_b >= b0 + 0.10, "couts_x2_pos": r2 > 0}
    res["zone_B"] = {"sharpe": sh_b, "sharpe_R0": b0, "sharpe_couts_x2": r2, "t": t_b, "deflated_sharpe": dsr,
                     "criteres": crit, "passe": all(crit.values())}
    print("ZONE B", json.dumps(res["zone_B"], default=float, indent=1), flush=True)
    if res["zone_B"]["passe"]:
        if choix == "ML":
            c = Z.zone_C(R["R0"])
            res["zone_C"] = c
        else:
            x = R[choix]
            xc = x[(pd.to_datetime(x["jour"]) >= "2021-12-01")].reset_index(drop=True)
            res["zone_C"] = {"sharpe": ST.sharpe(TE.regle_seule(xc, "2022-01-01", "2026-04-30")),
                             "sharpe_R0": sharpe_regle(R["R0"], "2022-01-01", "2026-04-30")}
            res["zone_C"]["passe"] = res["zone_C"]["sharpe"] > 0
        print("ZONE C", json.dumps(res["zone_C"], default=float, indent=1), flush=True)
    _ecrire("phase2.json", res)


if __name__ == "__main__":
    main()
