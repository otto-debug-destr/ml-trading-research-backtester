"""Orchestration des zones A (dev), B (confirmation), C (test), avec garde-fous du protocole v1.3.

Garde-fous :
- zone A refusée tant que les coûts ne sont pas figés ET que la porte 0 n'a pas dit « continuer » ;
- zone B refusée sans zone A passée et sans barre_zone_B.json ; une seule exécution (fichier résultat = verrou) ;
- zone C refusée sans zone B passée ; une seule exécution ;
- zone D non automatisée (validation écrite + téléchargement des marchés scellés).
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import log_loss, roc_auc_score

from . import decoupage as D
from . import modeles as M
from . import portefeuille as PF
from . import protocole as P
from . import stats as ST
from . import temoins as TE

SORTIE = Path(__file__).resolve().parents[1] / "resultats" / "ml_intraday"
MODELES = ["logistique", "foret", "extra_trees", "vote_souple"]
SEUILS = [0.50, 0.55, 0.60]
ANNEES = {"A": list(range(2009, 2017)), "B": list(range(2017, 2022)), "C": list(range(2022, 2027))}
PERIODES = {"A": ("2009-01-01", "2016-12-31"), "B": ("2017-01-01", "2021-12-31"), "C": ("2022-01-01", "2026-04-30")}
N_ESSAIS_TOTAL = 44


class GardeFou(RuntimeError):
    pass


def _json(nom):
    f = SORTIE / nom
    return json.loads(f.read_text()) if f.exists() else None


def _ecrire(nom, obj, unique=False):
    f = SORTIE / nom
    if unique and f.exists():
        raise GardeFou(f"{nom} existe déjà : cette zone ne se rejoue pas")
    SORTIE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=float))


def _cles(t):
    return (t["jour"].astype(str) + "|" + t["session"].astype(str)).to_numpy()


def _verifier_separation(t, masques):
    k = _cles(t)
    for a in ("train", "cal"):
        commun = set(k[masques[a]]) & set(k[masques["val"]])
        if commun:
            raise GardeFou(f"date-session à la fois en {a} et en validation : {sorted(commun)[:3]}")
    if "cal" in masques and set(k[masques["train"]]) & set(k[masques["cal"]]):
        raise GardeFou("date-session à la fois en entraînement et en calibration")


# ------------------------------------------------------------------ prédictions
def predire_marche_en_avant(t: pd.DataFrame, annees, n_arbres=M.N_ARBRES, colonnes_exclues=()) -> pd.DataFrame:
    t = t.drop(columns=list(colonnes_exclues))
    morceaux = []
    for a in annees:
        mk = D.marche_en_avant(t["jour"], a)
        if mk["val"].sum() == 0:
            continue
        _verifier_separation(t, mk)
        o = M.entrainer_et_predire(t[mk["train"]], t[mk["cal"]], t[mk["val"]], n_arbres)
        p = pd.DataFrame({f"p_{k}": o[k]["val"] for k in MODELES}, index=t.index[mk["val"]])
        p["desaccord"] = o["vote_souple"]["desaccord"]
        p["annee"] = a
        morceaux.append(p)
    return pd.concat(morceaux)


def predire_cpcv(t_dev: pd.DataFrame, n_arbres=M.N_ARBRES) -> dict:
    b = D.blocs_cpcv(t_dev["jour"])
    out = {}
    for c in D.combinaisons_cpcv():
        mk = D.masques_cpcv(t_dev["jour"], b, c)
        _verifier_separation(t_dev, mk)
        o = M.entrainer_et_predire(t_dev[mk["train"]], t_dev[mk["cal"]], t_dev[mk["val"]], n_arbres)
        p = pd.DataFrame({f"p_{k}": o[k]["val"] for k in MODELES}, index=t_dev.index[mk["val"]])
        p["desaccord"] = o["vote_souple"]["desaccord"]
        p["bloc"] = b[mk["val"]]
        out[c] = p
    return out


def tailles(pred: pd.DataFrame, modele: str, seuil: float) -> np.ndarray:
    des = pred["desaccord"].to_numpy() if modele == "vote_souple" else None
    return PF.decisions(pred[f"p_{modele}"].to_numpy(), seuil, des)


def journalier(t, pred, modele, seuil, debut, fin, **kw) -> pd.Series:
    tt = t.loc[pred.index]
    return PF.pnl_journalier(PF.livre(tt, tailles(pred, modele, seuil), **kw), debut, fin)


def chemins(t_dev, preds_cpcv, modele, seuil) -> list[pd.Series]:
    """5 séries journalières complètes (une par chemin CPCV)."""
    res = []
    for ch in D.chemins_cpcv():
        parts = []
        for bloc, combo in ch.items():
            p = preds_cpcv[combo]
            p = p[p["bloc"] == bloc]
            tt = t_dev.loc[p.index]
            parts.append(PF.livre(tt, tailles(p, modele, seuil) if modele else np.ones(len(p))))
        l = pd.concat(parts)
        j = pd.to_datetime(t_dev["jour"])
        res.append(PF.pnl_journalier(l, j.min(), j.max()))
    return res


# ------------------------------------------------------------------ contrôles anti-fuite (sans regarder le P&L réel)
def controle_canari(t_dev: pd.DataFrame, annee: int = 2012) -> float:
    """La cible glissée en variable doit être détectée (AUC de validation quasi parfaite)."""
    t = t_dev.copy()
    rng = np.random.default_rng(1)
    t["v_canari"] = t["cible"] + rng.normal(0, 0.05, len(t))
    mk = D.marche_en_avant(t["jour"], annee)
    o = M.entrainer_et_predire(t[mk["train"]], t[mk["cal"]], t[mk["val"]], n_arbres=30)
    return float(roc_auc_score(t.loc[mk["val"], "cible"], o["logistique"]["val"]))


def controle_cibles_melangees(t_dev: pd.DataFrame, n: int = 20, annees=(2011, 2013, 2015)) -> dict:
    """Cibles mélangées ET P&L remplacé par du bruit de moyenne nulle : le pipeline ne doit rien « trouver »."""
    rng = np.random.default_rng(2)
    sh = []
    for k in range(n):
        t = t_dev.copy()
        t["cible"] = rng.permutation(t["cible"].to_numpy())
        t["pnl_net_frac"] = rng.normal(0, 1, len(t)) * (1 - np.exp(-t["sigma"]))
        t["cout_spread_frac"] = 0.0
        t["cout_commission_frac"] = 0.0
        pr = predire_marche_en_avant(t, annees, n_arbres=30)
        sh.append(ST.sharpe(journalier(t, pr, "vote_souple", 0.50, f"{annees[0]}-01-01", f"{annees[-1]}-12-31")))
    sh = np.array(sh)
    se = sh.std(ddof=1) / np.sqrt(n)
    return {"sharpes": sh.tolist(), "moyenne": float(sh.mean()), "dans_2_se": bool(abs(sh.mean()) <= 2 * max(se, 1e-9))}


# ------------------------------------------------------------------ zone A
def zone_A(t: pd.DataFrame, n_arbres=M.N_ARBRES) -> dict:
    p = P.charger()
    if not p.get("couts", {}).get("figes", False):
        raise GardeFou("zone A refusée : coûts mesurés pas encore figés dans le protocole")
    p0 = _json("porte0.json")
    if not p0 or not p0.get("continuer"):
        raise GardeFou("zone A refusée : porte 0 absente ou négative")
    dev = t[pd.to_datetime(t["jour"]) < "2017-01-01"].copy()
    deb, fin = PERIODES["A"]
    # contrôles anti-fuite obligatoires avant la zone A (aucun P&L réel regardé)
    canari = controle_canari(dev)
    melange = controle_cibles_melangees(dev, n=20)
    _ecrire("controles_fuite.json", {"auc_canari": canari, "cibles_melangees": melange})
    if canari < 0.95 or not melange["dans_2_se"]:
        raise GardeFou(f"contrôle anti-fuite raté : canari {canari:.3f}, mélange {melange['moyenne']:.2f}")
    wf = predire_marche_en_avant(dev, ANNEES["A"], n_arbres)
    cp = predire_cpcv(dev, n_arbres)
    essais, M_wf = {}, []
    regle_wf = ST.sharpe(TE.regle_seule(dev.loc[wf.index], deb, fin))
    regle_ch = [ST.sharpe(s) for s in chemins(dev, cp, None, None)]
    for mo in MODELES:
        for s in SEUILS:
            r = journalier(dev, wf, mo, s, deb, fin)
            ch = [ST.sharpe(x) for x in chemins(dev, cp, mo, s)]
            essais[f"{mo}@{s}"] = {"sharpe_wf": ST.sharpe(r), "chemins": ch, "mediane_cpcv": float(np.median(ch)),
                                   "pire_chemin": float(min(ch))}
            M_wf.append(r.to_numpy())
    eligibles = {k: v for k, v in essais.items() if v["sharpe_wf"] > regle_wf}
    if not eligibles:
        res = {"passe": False, "raison": "aucun essai ne bat la règle seule en marche en avant", "essais": essais,
               "regle_wf": regle_wf}
        _ecrire("zone_A.json", res)
        return res
    choix = max(eligibles, key=lambda k: eligibles[k]["mediane_cpcv"])
    mo, s = choix.split("@")[0], float(choix.split("@")[1])
    noms = list(essais)
    cs = ST.cscv(np.column_stack(M_wf), S=16, choisi=noms.index(choix))
    # sous-apprentissage : perte log vs probabilité constante (taux de l'année Y-1)
    y = dev.loc[wf.index, "cible"].to_numpy()
    pc = np.array([dev.loc[D.marche_en_avant(dev["jour"], a)["cal"], "cible"].mean() for a in wf["annee"]])
    ll_mod = log_loss(y, np.clip(wf[f"p_{mo}"], 0.01, 0.99))
    ll_cst = log_loss(y, pc)
    # écart entraînement-validation : AUC de validation croisée interne purgée − AUC de validation, modèle choisi
    ecarts = []
    for a in ANNEES["A"]:
        mk = D.marche_en_avant(dev["jour"], a)
        tr = dev[mk["train"] | mk["cal"]]
        aucs = []
        for pl in D.plis_internes(tr["jour"]):
            o = M.entrainer_et_predire(tr[pl["train"]], tr[pl["train"]].iloc[-max(50, pl["train"].sum() // 10):],
                                       tr[pl["val"]], n_arbres)
            aucs.append(roc_auc_score(tr.loc[pl["val"], "cible"], o[mo]["val"]))
        va = wf[wf["annee"] == a]
        ecarts.append(np.mean(aucs) - roc_auc_score(dev.loc[va.index, "cible"], va[f"p_{mo}"]))
    ecart = float(np.mean(ecarts))
    med_regle = float(np.median(regle_ch))
    diag = {"perte_log_modele": ll_mod, "perte_log_constante": ll_cst, "sous_apprentissage_ok": ll_mod < ll_cst,
            "ecart_auc": ecart, "ecart_ok": ecart <= 0.10, "pbo_info": cs["pbo"], "proba_perte": cs["proba_perte"],
            "proba_perte_ok": cs["proba_perte"] <= 0.20, "pire_chemin_ok": essais[choix]["pire_chemin"] >= 0,
            "gain_mediane_sur_regle": essais[choix]["mediane_cpcv"] - med_regle,
            "gain_ok": essais[choix]["mediane_cpcv"] - med_regle >= 0.10}
    passe = all(v for k, v in diag.items() if k.endswith("_ok"))
    sh = np.array([v["sharpe_wf"] for v in essais.values()])
    V = float(max(sh.var(ddof=1), 0.25))
    T = len(pd.bdate_range(*PERIODES["B"]))
    barre = {"N": N_ESSAIS_TOTAL, "V": V, "T": T, "SR0_annuel": ST.sr0(V, N_ESSAIS_TOTAL),
             "sharpe_minimal_dsr95": ST.sharpe_minimal_pour_dsr(V, N_ESSAIS_TOTAL, T),
             "sharpe_minimal_t2": 2 / np.sqrt(T / 252)}
    res = {"passe": passe, "choix": choix, "essais": essais, "regle_wf": regle_wf, "regle_cpcv": regle_ch,
           "diagnostics": diag, "barre_zone_B": barre}
    _ecrire("zone_A.json", res)
    if passe:
        _ecrire("barre_zone_B.json", barre)
    return res


# ------------------------------------------------------------------ zones B et C (une seule fois)
def _zone_confirmation(t, zone, n_arbres):
    a = _json("zone_A.json")
    deb, fin = PERIODES[zone]
    mo, s = a["choix"].split("@")[0], float(a["choix"].split("@")[1])
    pr = predire_marche_en_avant(t, ANNEES[zone], n_arbres)
    tt = t.loc[pr.index]
    m = tailles(pr, mo, s)
    l = PF.livre(tt, m)
    r = PF.pnl_journalier(l, deb, fin)
    regle = TE.regle_seule(tt, deb, fin)
    return a, mo, s, pr, tt, m, l, r, regle, deb, fin


def zone_B(t, n_arbres=M.N_ARBRES) -> dict:
    a = _json("zone_A.json")
    if not a or not a.get("passe") or not _json("barre_zone_B.json"):
        raise GardeFou("zone B refusée : zone A non passée ou barre absente")
    if (SORTIE / "zone_B.json").exists():
        raise GardeFou("zone B déjà jouée")
    barre = _json("barre_zone_B.json")
    p = P.charger()
    a, mo, s, pr, tt, m, l, r, regle, deb, fin = _zone_confirmation(t, "B", n_arbres)
    hasard = TE.filtre_au_hasard(tt, m, deb, fin, 1000)
    bh = TE.achat_conservation(p["donnees"]["marches"], deb, fin)
    sh = ST.sharpe(r)
    annuel = r.groupby(r.index.year).sum()
    idx_ind = tt.index[tt["classe"] == "indices"]
    r_ind = PF.pnl_journalier(l.loc[idx_ind], deb, fin) if len(idx_ind) else pd.Series(dtype=float)
    r2 = PF.pnl_journalier(PF.livre(tt, m, cout_mult=2.0), deb, fin)
    crit = {
        "t_stat": ST.t_stat_journalier(r), "t_ok": ST.t_stat_journalier(r) >= 2,
        "gain_sur_regle": sh - ST.sharpe(regle), "gain_ok": sh - ST.sharpe(regle) >= 0.2,
        "pct_hasard_battu": float((hasard < sh).mean() * 100), "hasard_ok": bool((hasard < sh).mean() >= 0.95),
        "sharpe_achat_conservation": ST.sharpe(bh), "achat_conservation_ok": sh > ST.sharpe(bh),
        "annees_positives": int((annuel > 0).sum()), "annees_ok": int((annuel > 0).sum()) >= 4,
        "sharpe_couts_x2": ST.sharpe(r2), "couts_x2_ok": ST.sharpe(r2) > 0,
        "sharpe_indices": ST.sharpe(r_ind) if len(r_ind) else None,
        "indices_ok": bool(ST.sharpe(r_ind) >= 0) if len(r_ind) else True,
        "deflated_sharpe": ST.deflated_sharpe(r.to_numpy(), barre["V"], barre["N"]),
    }
    crit["dsr_ok"] = crit["deflated_sharpe"] >= 0.95
    res = {"passe": all(v for k, v in crit.items() if k.endswith("_ok")), "sharpe": sh, "criteres": crit,
           "choix": a["choix"], "n_trades_pris": int((m > 0).sum())}
    _ecrire("zone_B.json", res, unique=True)
    return res


def zone_C(t, n_arbres=M.N_ARBRES) -> dict:
    b = _json("zone_B.json")
    if not b or not b.get("passe"):
        raise GardeFou("zone C refusée : zone B non passée")
    if (SORTIE / "zone_C.json").exists():
        raise GardeFou("zone C déjà jouée")
    a, mo, s, pr, tt, m, l, r, regle, deb, fin = _zone_confirmation(t, "C", n_arbres)
    sh = ST.sharpe(r)
    res = {"sharpe": sh, "passe": bool(sh > 0 and sh >= 0.5 * b["sharpe"]), "choix": a["choix"]}
    _ecrire("zone_C.json", res, unique=True)
    return res


def zone_D(*_):
    raise GardeFou("zone D : validation écrite + téléchargement des marchés scellés requis (non automatisé)")
