"""ML momentum mensuel (protocole docs/ml_momentum_protocole.md, figé le 28/11/2026 avant tout résultat).

Règle primaire : momentum 12 mois (Moskowitz-Ooi-Pedersen), 10 marchés, entrée/sortie aux clôtures de fin de mois,
1 trade = 1 marché × 1 mois. Le ML (pipeline intraday v1.5 inchangé) décide de prendre ou non chaque trade.
Usage : python -m mlintra.ml_momentum
"""
import hashlib
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import porte0 as P0
from . import protocole as P
from . import zones as Z
from .contexte import (cpi_publie, dollar_horaire, joindre_asof, macro_quotidienne, or_session_precedente,
                       variables_dollar)
from .donnees import charger_marche
from .table import commission_par_cote

RACINE = Path(__file__).resolve().parents[1]
SORTIE = RACINE / "resultats" / "ml_momentum"
DOC = RACINE / "docs" / "ml_momentum_protocole.md"
PORTAGE_AN = 0.03
N_ESSAIS = 70


def _verifier_protocole():
    attendu = (RACINE / "docs" / "ml_momentum_protocole.sha256").read_text().split()[0]
    if hashlib.sha256(DOC.read_bytes()).hexdigest() != attendu:
        raise P.ProtocoleModifie("protocole momentum modifié après gel")


def _jours(d: pd.DataFrame, marche: str, p: dict) -> pd.DataFrame:
    """Dernière bougie active de chaque jour UTC : clôtures bid/ask/milieu, spread, heure de clôture."""
    k = float(p["couts"]["multiplicateur_spread"].get(marche, 1.0))
    d = d[d["active"]].copy()
    if k != 1.0:
        d["bc"] = d["mc"] - k * (d["mc"] - d["bc"])
        d["ac"] = d["mc"] + k * (d["ac"] - d["mc"])
    d["jour"] = d.index.tz_convert("UTC").normalize()
    j = d.groupby("jour").tail(1).copy()
    j["t_cloture"] = j.index + pd.Timedelta(hours=1)
    j["t_bougie"] = j.index
    j["spread_c"] = j["ac"] - j["bc"]
    j.index = j["jour"].dt.tz_localize(None)
    return j[["bc", "ac", "mc", "spread_c", "t_cloture", "t_bougie"]]


def construire_marche(marche: str, cfg: dict, p: dict) -> pd.DataFrame:
    j = _jours(charger_marche(cfg["fichier"]), marche, p)
    lr = np.log(j["mc"]).diff()
    sig_j = np.sqrt((lr ** 2).ewm(halflife=42, min_periods=120).mean())          # inclut le jour d'entrée (connu)
    fm = j.groupby(j.index.to_period("M")).tail(1)                                # dernier jour de bourse du mois
    pos = {t: k for k, t in enumerate(j.index)}
    mc = j["mc"].to_numpy()
    lignes = []
    for a in range(12, len(fm) - 1):
        e, x = fm.index[a], fm.index[a + 1]
        if (x.to_period("M") - e.to_period("M")).n != 1:
            continue
        r12 = np.log(fm["mc"].iloc[a] / fm["mc"].iloc[a - 12])
        sigma = float(sig_j.loc[e] * np.sqrt(21)) if np.isfinite(sig_j.loc[e]) else np.nan
        if not np.isfinite(sigma) or r12 == 0:
            continue
        sens = 1 if r12 > 0 else -1
        pe = fm["ac"].iloc[a] if sens > 0 else fm["bc"].iloc[a]
        ps = fm["bc"].iloc[a + 1] if sens > 0 else fm["ac"].iloc[a + 1]
        jours_tenus = (fm["t_cloture"].iloc[a + 1] - fm["t_cloture"].iloc[a]).days
        comm = 2 * commission_par_cote(marche, cfg["classe"], pe, p) / pe
        portage = PORTAGE_AN * jours_tenus / 365
        demi = 0.5 * (fm["spread_c"].iloc[a] + fm["spread_c"].iloc[a + 1]) / pe
        net = (ps - pe) * sens / pe - comm - portage
        i = pos[e]
        hist = mc[: i + 1]
        mois = fm["mc"].iloc[a - 12: a + 1].to_numpy()

        def r(n_jours):
            return np.log(hist[-1] / hist[-1 - n_jours]) if len(hist) > n_jours else np.nan
        haut, bas = hist[-252:].max(), hist[-252:].min()
        sp = (j["spread_c"].iloc[max(0, i - 19): i + 1] / j["mc"].iloc[max(0, i - 19): i + 1]).median() * 1e4
        vol_1m = lr.iloc[max(1, i - 20): i + 1].std() * np.sqrt(21)
        lignes.append({
            "marche": marche, "classe": cfg["classe"], "jour": e.date(), "session": "mois", "ete_us": 0,
            "t_signal": fm["t_bougie"].iloc[a], "t_entree": fm["t_cloture"].iloc[a],
            "t_sortie": fm["t_cloture"].iloc[a + 1], "sens": sens, "prix_entree": pe, "prix_sortie": ps,
            "sigma": sigma, "ambigu": 0, "pnl_net_frac": net, "pnl_brut_frac": net + demi + comm + portage,
            "cout_spread_frac": demi, "cout_commission_frac": comm + portage, "cible": int(net > 0),
            "v_r_1m": r(21) / sigma, "v_r_3m": r(63) / (sigma * np.sqrt(3)), "v_r_6m": r(126) / (sigma * np.sqrt(6)),
            "v_r_12m": r12 / (sigma * np.sqrt(12)),
            "v_r_12m_moins_1": np.log(mois[-2] / mois[0]) / (sigma * np.sqrt(11)),
            "v_ratio_vol": vol_1m / sigma, "v_dist_haut_12m": np.log(hist[-1] / haut) / sigma,
            "v_dist_bas_12m": np.log(hist[-1] / bas) / sigma,
            "v_coherence": float((np.diff(np.log(mois)) > 0).mean()) * sens, "v_spread_bps_20j": sp,
            "v_mois": e.month,
        })
    return pd.DataFrame(lignes)


def _contexte(t: pd.DataFrame) -> pd.DataFrame:
    for c in ("t_entree", "t_sortie", "t_signal"):
        t[c] = pd.to_datetime(t[c]).dt.as_unit("ns")
    for tab in macro_quotidienne() + [cpi_publie(), or_session_precedente()]:
        t = t.join(joindre_asof(t, tab))
    usd = dollar_horaire()
    for version, masque in (("complet", ~t["marche"].isin(["EURUSD", "USDJPY"])),
                            ("sans_EURUSD", t["marche"] == "EURUSD"), ("sans_USDJPY", t["marche"] == "USDJPY")):
        v = variables_dollar(usd[version])
        v.index = v.index.as_unit("ns")
        sous = t.loc[masque, ["t_signal"]].reset_index().sort_values("t_signal")
        m = pd.merge_asof(sous, v.reset_index().rename(columns={"t": "_t_usd"}).sort_values("_t_usd"),
                          left_on="t_signal", right_on="_t_usd", direction="backward").set_index("index")
        for c in m.columns.drop("t_signal"):
            t.loc[m.index, c] = m[c]
    t["dispo_usd"] = pd.to_datetime(t.pop("_t_usd")) + pd.Timedelta(hours=1)
    t["dispo_max"] = t[[c for c in t.columns if c.startswith("dispo_")]].max(axis=1)
    if not (t["dispo_max"] <= t["t_entree"]).all():
        raise AssertionError("donnée économique postérieure à l'entrée")
    return t


def construire() -> pd.DataFrame:
    _verifier_protocole()
    p = P.charger()
    t = pd.concat([construire_marche(m, c, p) for m, c in p["donnees"]["marches"].items()], ignore_index=True)
    t = t.sort_values(["t_entree", "marche"]).reset_index(drop=True)
    return _contexte(t)


def sous_ensembles(t):
    s = {f"classe={v}": t["classe"] == v for v in ("change", "metaux", "energie", "indices")}
    s["sens=achat"], s["sens=vente"] = t["sens"] > 0, t["sens"] < 0
    haut, hausse = t["v_vix_rang"] >= 2 / 3, t["v_usd_z5j"] > 0
    s["vix=tiers_haut"], s["vix=reste"] = haut, ~haut
    s["dollar5j=hausse"], s["dollar5j=baisse"] = hausse, ~hausse
    an = pd.to_datetime(t["jour"]).dt.year
    s["periode=2006-2010"], s["periode=2011-2016"] = an <= 2010, an >= 2011
    return s


def _brancher():
    SORTIE.mkdir(parents=True, exist_ok=True)
    Z.SORTIE = SORTIE
    P0.SORTIE = SORTIE
    P0.sous_ensembles = sous_ensembles
    Z.N_ESSAIS_TOTAL = N_ESSAIS


def _ecrire(nom, obj):
    (SORTIE / nom).write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=float))


def main():
    _brancher()
    t = construire()
    t.to_parquet(SORTIE / "trades.parquet", index=False)
    dev = t[pd.to_datetime(t["jour"]) < "2017-01-01"]
    v = [c for c in t.columns if c.startswith("v_")]
    print(f"table : {len(t)} trades, dev {len(dev)}, {len(v)} variables, manquant dev max "
          f"{dev[v].isna().mean().max():.3f}", flush=True)
    print(dev.groupby("marche").size().to_dict(), flush=True)
    r0 = P0.evaluer(t)
    r0["sous_ensembles"].to_csv(SORTIE / "porte0_sous_ensembles.csv", index=False)
    o = {k: v for k, v in r0.items() if k != "sous_ensembles"}
    print(r0["sous_ensembles"].round(4).to_string(), "\nclause brute", o["clause_brute"],
          "CONTINUER", o["continuer"], flush=True)
    if not o["continuer"]:
        o["continuer_selon_protocole"] = False
        o["continuer"] = True
        o["force_hors_protocole"] = "porte 0 échouée ; zone A lancée en diagnostic (protocole momentum §4)"
    _ecrire("porte0.json", o)
    t0 = time.time()
    a = Z.zone_A(t)
    print(f"ZONE A {time.time() - t0:.0f}s", json.dumps({k: a.get(k) for k in (
        "passe", "choix", "regle_wf", "regle_cpcv", "diagnostics", "raison", "barre_zone_B")},
        ensure_ascii=False, default=float, indent=1), flush=True)
    print("essais", json.dumps({k: [round(x, 3) for x in (e["sharpe_wf"], e["mediane_cpcv"], e["pire_chemin"])]
                                for k, e in a["essais"].items()}), flush=True)
    if not a.get("passe"):
        return
    b = Z.zone_B(t)
    print("ZONE B", json.dumps(b, ensure_ascii=False, default=float, indent=1), flush=True)
    if b.get("passe"):
        c = Z.zone_C(t)
        print("ZONE C", json.dumps(c, ensure_ascii=False, default=float, indent=1), flush=True)


if __name__ == "__main__":
    main()
