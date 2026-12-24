"""Lanceur des runs or intraday (protocole or-intraday-1.1). N'utilise PAS bt/lanceur.py.

    python -m gold.lancer --etape A                         # dev : 8 variantes x [stratégie + 500 tirages + grille]
    python -m gold.lancer --etape B --variantes NA,EOD      # hors échantillon, variantes qui ont passé A
    python -m gold.lancer --etape C --variantes NA --accord-explicite   # examen final : JAMAIS sans accord écrit
    python -m gold.lancer --estimer                         # chronomètre sur 3 mois de dev, rien n'est inscrit
    python -m gold.lancer --rapport                         # régénère RAPPORT_OR.md depuis les CSV

Chaque run est inscrit au registre (resultats/registre.csv, anciennes lignes intactes, pd.concat) avec les colonnes
en plus : periode, sha256_protocole, variante, statut (+ reglage pour la grille). Une ligne par run stratégie
(mode=strategie), une par lot de tirages (mode=aleatoire), une par réglage de grille (mode=sensibilite, ne compte
pas dans n_essais), une pour le calcul « info coûts broker » (mode=info_couts_broker). Même les runs ratés
(statut=erreur). Sorties : CSV dans resultats/or_intraday/, rapport RAPPORT_OR.md à la racine du dépôt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from . import aleatoire as AL
from . import base as B
from . import metriques as M
from . import protocole as P

RACINE = Path(__file__).resolve().parent.parent
REGISTRE = RACINE / "resultats/registre.csv"
DOSSIER = RACINE / "resultats/or_intraday"
RAPPORT = RACINE / "RAPPORT_OR.md"
COLONNES_BASE = ["date", "nom", "fichier", "empreinte", "unite", "marches", "sharpe", "sr_jour", "examen_final",
                 "mode"]
COLONNES_OR = ["periode", "sha256_protocole", "variante", "statut", "reglage"]
ETAPES = {"A": "dev", "B": "hors_echantillon", "C": "examen_final"}


# =========================================================================== #
#  Registre
# =========================================================================== #
def _chemin_registre(registre=None) -> Path:
    p = Path(registre) if registre is not None else Path(os.environ.get("OR_REGISTRE", REGISTRE))
    if os.environ.get("PYTEST_CURRENT_TEST") and p.resolve() == REGISTRE.resolve():
        raise RuntimeError("Tests : interdiction d'écrire dans resultats/registre.csv (utiliser un registre temporaire).")
    return p


def lire_registre(registre=None) -> pd.DataFrame:
    p = Path(registre) if registre is not None else Path(os.environ.get("OR_REGISTRE", REGISTRE))
    if p.exists():
        return pd.read_csv(p, keep_default_na=False, na_values=[""])   # « NA » = variante, pas un vide
    return pd.DataFrame(columns=COLONNES_BASE + COLONNES_OR)


def inscrire(lignes, registre=None) -> None:
    """Ajoute des lignes au registre (pd.concat : les anciennes lignes restent intactes)."""
    if not lignes:
        return
    p = _chemin_registre(registre)
    reg = lire_registre(p)
    nouv = pd.DataFrame(lignes)
    for c in COLONNES_BASE + COLONNES_OR:
        if c not in nouv:
            nouv[c] = np.nan
    p.parent.mkdir(parents=True, exist_ok=True)
    pd.concat([reg, nouv], ignore_index=True).to_csv(p, index=False)


def essais_anterieurs(reg: pd.DataFrame) -> pd.DataFrame:
    """Les 17 essais or intraday antérieurs au protocole (v1/v2/v3, versions broker, test inverse) : lignes XAUUSD
    5 min du registre datées d'avant le gel (2026-11-18), hors témoins LLM (mode=aleatoire)."""
    x = reg[reg.nom.astype(str).str.startswith("XAUUSD") & (reg.unite.astype(str) == "5m")
            & (reg["mode"].fillna("").astype(str) != "aleatoire") & (reg.date.astype(str) < P.P["date_gel"])]
    return x


def _empreinte(variante: str) -> tuple[str, str]:
    mod = B.VARIANTES[variante][0]
    f = RACINE / (mod.replace(".", "/") + ".py")
    h = hashlib.sha1()
    for g in (f, RACINE / "gold/base.py", RACINE / "gold/couts.py", RACINE / "gold/aleatoire.py"):
        h.update(g.read_bytes())
    return f.name, h.hexdigest()[:10]


def _ligne(variante, periode, mode, statut, sharpe=np.nan, srj=np.nan, nom=None, reglage=""):
    fichier, emp = _empreinte(variante)
    return {"date": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "nom": nom or f"Or intraday 1.1 - {variante}", "fichier": fichier, "empreinte": emp, "unite": "5m",
            "marches": "Or", "sharpe": None if not np.isfinite(sharpe) else round(float(sharpe), 3),
            "sr_jour": srj, "examen_final": periode == "examen_final", "mode": mode, "periode": periode,
            "sha256_protocole": P.sha256(), "variante": variante, "statut": statut, "reglage": reglage}


# =========================================================================== #
#  Grille de sensibilité (dev uniquement, stabilité seulement)
# =========================================================================== #
def _cle(p: dict) -> str:
    return ",".join(f"{k}={v}" for k, v in sorted(p.items()))


def grille(variante: str) -> list[dict]:
    """Réglages de la grille (dont le réglage de référence). Variantes dérivées : grille de la stratégie de base ;
    SE_AB(-T) : grille SE_A (SE_B au réglage de référence) puis grille SE_B (SE_A au réglage de référence)."""
    G = P.GRILLE
    base = variante.replace("-T", "")
    if base == "NA":
        return [{"V": float(v), "lookback_jours": int(lb)} for v in G["NA"]["V"] for lb in G["NA"]["lookback_jours"]]
    if base == "EOD":
        return [{"fenetre_minutes": int(f)} for f in G["EOD"]["fenetre_minutes"]]
    ga = [{"decalage_A": int(x)} for x in G["SE_A"]["decalage_minutes_entree_et_sortie"]]
    gb = [{"entree_B": e, "sortie_B": s} for e in G["SE_B"]["entree_ny"] for s in G["SE_B"]["sortie_ny"]]
    if base == "SE_A":
        return ga
    if base == "SE_B":
        return gb
    if base == "SE_AB":
        ref_b = {"entree_B": P.S["SE_B"]["entree"]["heure"], "sortie_B": P.S["SE_B"]["sortie"]["heure"]}
        out, vus = [], set()
        for p in [{**x, **ref_b} for x in ga] + [{"decalage_A": 0, **x} for x in gb]:
            if _cle(p) not in vus:
                vus.add(_cle(p))
                out.append(p)
        return out
    raise ValueError(variante)


# =========================================================================== #
#  Fichiers
# =========================================================================== #
def fichiers(dossier: Path, variante: str, periode: str) -> dict:
    b = Path(dossier) / f"{variante}_{periode}"
    return {"trades": Path(f"{b}_trades.csv"), "trades_broker": Path(f"{b}_trades_broker_info.csv"),
            "pnl": Path(f"{b}_pnl_jour.csv"), "aleatoire": Path(f"{b}_aleatoire.csv"),
            "grille": Path(f"{b}_grille.csv"), "controle": Path(f"{b}_controle.json")}


# =========================================================================== #
#  Travail d'une variante (un processus)
# =========================================================================== #
def travail(variante: str, periode: str, dossier, avec_grille: bool = True, n_tirages: int | None = None,
            fenetre=None, accord_explicite: bool = False, n_coupures: int = 12) -> dict:
    """Stratégie + contrôle anti-futur + info coûts broker + témoin + (grille). Retourne les lignes du registre."""
    n_tirages = P.N_TIRAGES if n_tirages is None else int(n_tirages)
    deb, fin = (fenetre or (None, None))
    f = fichiers(dossier, variante, periode)
    Path(dossier).mkdir(parents=True, exist_ok=True)
    # Purge des sorties d'un run précédent (même variante, même période) : un morceau qui plante ne doit jamais
    # laisser le rapport relire l'ancien fichier (tirages, trades broker, P&L, grille d'une autre version / fenêtre).
    for g in f.values():
        g.unlink(missing_ok=True)
    lignes, ctrl, temps = [], {"variante": variante, "periode": periode, "fenetre": None, "erreurs": []}, {}
    kw = {}
    try:
        d, deb, fin = B.charger_periode(periode, deb, fin, accord_explicite=accord_explicite)
        ctrl["fenetre"] = [str(deb.date()), str(fin.date())]
        kw = {"periode_debut": deb, "periode_fin": fin}
    except Exception as e:  # noqa: BLE001
        ctrl["erreurs"].append(f"chargement : {type(e).__name__}: {e}")
        lignes.append(_ligne(variante, periode, "strategie", "erreur"))
        json.dump(ctrl, open(f["controle"], "w"), ensure_ascii=False, indent=1)
        return {"variante": variante, "lignes": lignes, "temps": temps, "ok": False}

    # 1) stratégie (verdict sans frais)
    t0 = time.time()
    try:
        r = B.simuler_or(B.classe_variante(variante, periode, "sans_frais", **kw), d)
        tr = B.trades_df(r)
        pj = B.pnl_journalier(r)
        tr.to_csv(f["trades"], index=False)
        temps["strategie_s"] = time.time() - t0
        statut = "ok"
    except Exception as e:  # noqa: BLE001
        ctrl["erreurs"].append(f"stratégie : {type(e).__name__}: {e}\n{traceback.format_exc()}")
        lignes.append(_ligne(variante, periode, "strategie", "erreur"))
        json.dump(ctrl, open(f["controle"], "w"), ensure_ascii=False, indent=1)
        return {"variante": variante, "lignes": lignes, "temps": temps, "ok": False}

    # 2) anti-futur (verifier_futur du moteur)
    t0 = time.time()
    try:
        ok, msg = B.verifier_futur_or(B.classe_variante(variante, periode, "sans_frais", **kw), d,
                                      n_coupures=n_coupures)
    except Exception as e:  # noqa: BLE001
        ok, msg = False, f"{type(e).__name__}: {e}"
    ctrl["verifier_futur"] = {"ok": bool(ok), "message": msg}
    temps["verifier_futur_s"] = time.time() - t0
    if not ok:
        statut = "invalide"
    lignes.append(_ligne(variante, periode, "strategie", statut, M.sharpe(pj.to_numpy()), M.sr_jour(pj.to_numpy())))

    # 3) information : coûts broker de la v3
    t0 = time.time()
    try:
        rb = B.simuler_or(B.classe_variante(variante, periode, "broker", **kw), d)
        pb = B.pnl_journalier(rb)
        B.trades_df(rb).to_csv(f["trades_broker"], index=False)
        lignes.append(_ligne(variante, periode, "info_couts_broker", "ok", M.sharpe(pb.to_numpy()),
                             M.sr_jour(pb.to_numpy())))
    except Exception as e:  # noqa: BLE001
        ctrl["erreurs"].append(f"info coûts broker : {type(e).__name__}: {e}")
        f["trades_broker"].unlink(missing_ok=True)
        lignes.append(_ligne(variante, periode, "info_couts_broker", "erreur"))
        pb = pd.Series(np.nan, index=pj.index)
    temps["broker_s"] = time.time() - t0
    pd.DataFrame({"jour_trading": pj.index, "pnl": pj.to_numpy(),
                  "pnl_broker_info": pb.reindex(pj.index).to_numpy()}).to_csv(f["pnl"], index=False)

    # 4) témoin aléatoire (pré-calcul long/short puis tirages)
    t0 = time.time()
    try:
        pre = AL.precalculer(variante, d, r, periode, "sans_frais", **kw)
        s = AL.sharpes_tirages(pre, range(n_tirages))
        pd.DataFrame({"k": np.arange(n_tirages), "graine": P.GRAINE + np.arange(n_tirages), "sharpe": s}).to_csv(
            f["aleatoire"], index=False)
        lignes.append(_ligne(variante, periode, "aleatoire", "ok", float(np.median(s)),
                             reglage=f"{n_tirages} tirages, sharpe = médiane"))
    except Exception as e:  # noqa: BLE001
        ctrl["erreurs"].append(f"témoin : {type(e).__name__}: {e}\n{traceback.format_exc()}")
        f["aleatoire"].unlink(missing_ok=True)
        lignes.append(_ligne(variante, periode, "aleatoire", "erreur", reglage=f"{n_tirages} tirages"))
    temps["temoin_s"] = time.time() - t0

    # 5) grille de sensibilité (dev uniquement)
    if avec_grille and periode == "dev":
        t0 = time.time()
        rows = []
        for p in grille(variante):
            try:
                rg = B.simuler_or(B.classe_variante(variante, periode, "sans_frais", params=p, **kw), d)
                pg = B.pnl_journalier(rg)
                sh = M.sharpe(pg.to_numpy())
                rows.append({"reglage": _cle(p), "params": json.dumps(p), "sharpe": sh, "n_trades": len(rg.trades),
                             "statut": "ok"})
                lignes.append(_ligne(variante, periode, "sensibilite", "ok", sh, M.sr_jour(pg.to_numpy()),
                                     reglage=_cle(p)))
            except Exception as e:  # noqa: BLE001
                rows.append({"reglage": _cle(p), "params": json.dumps(p), "sharpe": np.nan, "n_trades": 0,
                             "statut": f"erreur {type(e).__name__}: {e}"})
                lignes.append(_ligne(variante, periode, "sensibilite", "erreur", reglage=_cle(p)))
        pd.DataFrame(rows).to_csv(f["grille"], index=False)
        temps["grille_s"] = time.time() - t0

    ctrl["temps"] = temps
    ctrl["n_tirages"] = n_tirages
    json.dump(ctrl, open(f["controle"], "w"), ensure_ascii=False, indent=1)
    return {"variante": variante, "lignes": lignes, "temps": temps, "ok": True}


def _travail_kw(kw):
    return travail(**kw)


# =========================================================================== #
#  Étapes
# =========================================================================== #
def variantes_admises_B(dossier) -> list[str]:
    p = Path(dossier) / "verdict_dev.json"
    if not p.exists():
        return []
    return [v for v, x in json.loads(p.read_text()).items() if x.get("passe")]


def variantes_admises_C(dossier) -> list[str]:
    p = Path(dossier) / "verdict_hors_echantillon.json"
    if not p.exists():
        return []
    return [v for v, x in json.loads(p.read_text()).items() if x.get("passe")]


def executer(etape: str, variantes=None, dossier=DOSSIER, registre=None, rapport=RAPPORT, processus=None,
             n_tirages=None, fenetre=None, accord_explicite=False, journal=print) -> list[dict]:
    if etape not in ETAPES:
        raise ValueError(f"Étape inconnue {etape} (choix : {list(ETAPES)})")
    periode = ETAPES[etape]
    if periode == "examen_final" and not accord_explicite:
        raise PermissionError("Étape C (examen final) refusée sans l'option explicite --accord-explicite. "
                              "Elle ne se passe qu'une fois, 2 stratégies maximum, après validation écrite.")
    P.verifier_empreinte()
    _chemin_registre(registre)  # refuse le vrai registre pendant les tests
    if etape == "C" and not variantes:
        raise PermissionError("Étape C : nommer explicitement les variantes (--variantes, 2 maximum).")
    variantes = list(variantes or (P.VARIANTES if etape == "A" else variantes_admises_B(dossier)))
    inconnues = [v for v in variantes if v not in P.VARIANTES]
    if inconnues:
        raise ValueError(f"Variantes inconnues : {inconnues}")
    if etape in ("B", "C"):
        admises = variantes_admises_B(dossier) if etape == "B" else variantes_admises_C(dossier)
        refus = [v for v in variantes if v not in admises]
        if refus:
            raise PermissionError(f"Variantes qui n'ont pas passé l'étape précédente : {refus}. L'étape B ne concerne "
                                  "que les variantes qui passent tous les critères dev, l'étape C celles qui passent B.")
        if not variantes:
            journal("Aucune variante n'a passé l'étape A : rien à lancer.")
            return []
    if etape == "C":
        if len(variantes) > 2:
            raise PermissionError("Examen final : 2 stratégies maximum.")
        # UN SEUL passage (protocole, periodes.examen_final.regle) : refusé dès qu'une ligne examen_final existe
        # au registre, quelle que soit la variante, le mode ou le statut, ou que des fichiers d'examen existent.
        reg = lire_registre(registre)
        deja = reg[reg.periode.astype(str) == "examen_final"] if "periode" in reg else reg.iloc[:0]
        if "examen_final" in reg:   # lignes or intraday marquées examen_final (les autres projets ne comptent pas)
            deja = pd.concat([deja, reg[(reg.examen_final.astype(str).str.lower() == "true")
                                        & reg.nom.astype(str).str.startswith("Or intraday")]])
        fichiers_exam = sorted(Path(dossier).glob("*_examen_final_*")) if Path(dossier).exists() else []
        if len(deja) or fichiers_exam:
            vus = sorted(set(deja.variante.dropna().astype(str))) if "variante" in deja else []
            raise PermissionError(f"Examen final déjà passé (variantes au registre : {vus}, "
                                  f"{len(fichiers_exam)} fichier(s) d'examen) : UN SEUL passage, il ne se repasse pas.")

    jobs = [{"variante": v, "periode": periode, "dossier": str(dossier), "avec_grille": etape == "A",
             "n_tirages": n_tirages, "fenetre": fenetre, "accord_explicite": accord_explicite} for v in variantes]
    processus = processus or min(len(jobs), max(1, (os.cpu_count() or 2) - 1))
    sorties = []
    t0 = time.time()
    if processus <= 1:
        it = map(_travail_kw, jobs)
        pool = None
    else:
        pool = mp.get_context("spawn").Pool(processus)
        it = pool.imap_unordered(_travail_kw, jobs)
    try:
        for res in it:
            inscrire(res["lignes"], registre)   # au fil de l'eau : même si un autre processus plante ensuite
            sorties.append(res)
            journal(f"  {res['variante']:8s} {'ok' if res['ok'] else 'ERREUR'}  "
                    f"({sum(res['temps'].values()):.0f} s)")
    finally:
        if pool is not None:
            pool.close()
            pool.join()
    journal(f"Étape {etape} : {time.time() - t0:.0f} s au total.")
    from . import rapport as R
    R.generer(dossier=dossier, registre=registre, sortie=rapport)
    journal(f"Rapport : {rapport}")
    return sorties


# =========================================================================== #
#  Estimation du temps (3 mois de dev, rien n'est inscrit, aucun résultat affiché)
# =========================================================================== #
def estimer(journal=print, fenetre=("2019-12-01", "2020-12-01")) -> dict:
    """Chronomètre chaque morceau du travail d'une variante sur une fenêtre de dev (défaut : 12 mois), puis
    extrapole au dev complet (proportionnel au nombre de bougies). Aucun résultat n'est affiché ni inscrit."""
    d3, deb, fin = B.charger_periode("dev", *fenetre)
    dfull_n = len(B.charger_periode("dev")[0])
    ratio = dfull_n / len(d3)
    kw = {"periode_debut": deb, "periode_fin": fin}
    out = {}
    for v in P.VARIANTES:
        x = {}
        B._COMMUNS.clear()
        t0 = time.time()
        r = B.simuler_or(B.classe_variante(v, "dev", **kw), d3)
        x["strategie_s"] = time.time() - t0          # préparation commune comprise
        t0 = time.time()
        B.simuler_or(B.classe_variante(v, "dev", "broker", **kw), d3)
        x["broker_s"] = time.time() - t0
        t0 = time.time()
        B.verifier_futur_or(B.classe_variante(v, "dev", **kw), d3)
        x["verifier_futur_s"] = time.time() - t0
        t0 = time.time()
        pre = AL.precalculer(v, d3, r, "dev", **kw)
        x["precalcul_s"] = time.time() - t0
        t0 = time.time()
        AL.sharpes_tirages(pre, range(20))
        x["tirages_500_s"] = (time.time() - t0) / 20 * P.N_TIRAGES
        p0 = grille(v)[0]
        t0 = time.time()
        B.simuler_or(B.classe_variante(v, "dev", params=p0, **kw), d3)
        x["grille_s"] = (time.time() - t0) * len(grille(v))
        x["estime_dev_s"] = sum(x.values()) * ratio
        out[v] = x
    tot = sum(x["estime_dev_s"] for x in out.values())
    nproc = min(len(out), max(1, (os.cpu_count() or 2) - 1))
    plus_long = max(x["estime_dev_s"] for x in out.values())
    par = max(plus_long, tot / nproc)
    journal(f"Fenêtre chronométrée {deb.date()} -> {fin.date()} : {len(d3)} bougies (chauffe comprise) ; "
            f"dev + chauffe = {dfull_n} bougies (x{ratio:.1f}).")
    for v, x in out.items():
        journal(f"  {v:8s} run stratégie {x['strategie_s']:.2f} s ; anti-futur {x['verifier_futur_s']:.1f} s ; "
                f"témoin {x['precalcul_s'] + x['tirages_500_s']:.1f} s ; grille {x['grille_s']:.1f} s "
                f"-> dev complet estimé {x['estime_dev_s'] / 60:.1f} min")
    journal(f"Étape A estimée : {tot / 60:.1f} min sur 1 cœur ; environ {par / 60:.1f} min avec {nproc} processus "
            "(1 variante par processus).")
    return {"variantes": out, "total_1_coeur_s": tot, "parallele_s": par, "processus": nproc, "ratio": ratio}


# =========================================================================== #
#  Ligne de commande
# =========================================================================== #
def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m gold.lancer", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--etape", choices=list(ETAPES))
    ap.add_argument("--variantes", default=None, help="liste séparée par des virgules")
    ap.add_argument("--accord-explicite", action="store_true",
                    help="obligatoire pour l'étape C (examen final), après validation écrite")
    ap.add_argument("--processus", type=int, default=None)
    ap.add_argument("--estimer", action="store_true")
    ap.add_argument("--rapport", action="store_true")
    a = ap.parse_args(argv)
    if a.etape == "C" and not a.accord_explicite:
        raise SystemExit("Refusé : l'étape C (examen final) exige --accord-explicite (validation écrite). "
                         "Elle ne se passe qu'une fois.")
    if a.estimer:
        estimer()
        return
    if a.rapport:
        from . import rapport as R
        R.generer()
        print(f"Rapport : {RAPPORT}")
        return
    if not a.etape:
        ap.error("--etape, --estimer ou --rapport")
    vs = [x.strip() for x in a.variantes.split(",")] if a.variantes else None
    executer(a.etape, vs, processus=a.processus, accord_explicite=a.accord_explicite)


if __name__ == "__main__":
    main(sys.argv[1:])
