"""Lance une stratégie sur ses marchés, calcule les statistiques, tient le registre des essais."""
import hashlib
import importlib.util
import inspect
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from algo_ia import stats
from . import donnees
from .moteur import Strategie, simuler, verifier_futur, acheter_et_garder

RACINE = Path(__file__).resolve().parent.parent
REGISTRE = RACINE / "resultats/registre.csv"


def charger_strategie(fichier):
    fichier = Path(fichier).resolve()
    spec = importlib.util.spec_from_file_location(f"strat_{fichier.stem}", fichier)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    classes = [c for _, c in inspect.getmembers(mod, inspect.isclass)
               if issubclass(c, Strategie) and c is not Strategie and c.__module__ == mod.__name__]
    if not classes:
        raise ValueError(f"Aucune classe Strategie dans {fichier}")
    return classes[0], hashlib.sha1(fichier.read_bytes()).hexdigest()[:10]


def _stats_trades(tr):
    if len(tr) == 0:
        return {"trades": 0, "gagnants_%": np.nan, "profit_factor": np.nan,
                "gain_moy_%": np.nan, "perte_moy_%": np.nan, "duree_moy": np.nan}
    g, p = tr.pnl[tr.pnl > 0], tr.pnl[tr.pnl <= 0]
    return {"trades": len(tr), "gagnants_%": len(g) / len(tr) * 100,
            "profit_factor": g.sum() / -p.sum() if p.sum() < 0 else np.inf,
            "gain_moy_%": g.mean() * 100 if len(g) else 0.0,
            "perte_moy_%": p.mean() * 100 if len(p) else 0.0,
            "duree_moy": tr.bougies.mean()}


def _registre():
    if REGISTRE.exists():
        # keep_default_na=False : la variante or intraday « NA » ne doit pas devenir une case vide
        return pd.read_csv(REGISTRE, keep_default_na=False, na_values=[""])
    return pd.DataFrame(columns=["date", "nom", "fichier", "empreinte", "unite", "marches", "sharpe",
                                 "sr_jour", "examen_final"])


def lancer(fichier, marches=None, debut=None, fin=None, examen_final=False, forcer=False, journal=print):
    classe, empreinte = charger_strategie(fichier)
    nom = classe.nom
    reg = _registre()
    if examen_final:
        deja = reg[(reg.nom == nom) & (reg.examen_final == True)]
        if len(deja) and not forcer:
            raise RuntimeError(f"Examen final déjà passé pour « {nom} » le {deja.date.iloc[0]}. "
                               "Un examen ne se repasse pas (sinon il ne prouve plus rien).")
        liste = list(donnees.SCELLES)
    elif marches:
        liste = marches
    elif classe.marches == "tous":
        liste = list(donnees.MARCHES)
    else:
        liste = list(classe.marches)
    debut = debut or classe.debut
    fin = fin or classe.fin

    resultats, bh, triche = {}, {}, []
    for k, m in enumerate(liste):
        d = donnees.charger(m, classe.unite, debut, fin, scelle=examen_final)
        if len(d) < 300:
            journal(f"  {m} : trop peu de données, ignoré")
            continue
        r = simuler(classe, d, m)
        resultats[m] = r
        bh[m] = acheter_et_garder(d, m)
        if k < 2:  # contrôle anti-triche sur les 2 premiers marchés
            ok, msg = verifier_futur(classe, d)
            if not ok:
                triche.append(f"{m} : {msg}")
        journal(f"  {m:10s} {len(r.trades):5d} trades  Sharpe {stats.sharpe(_jour(r)):+.2f}")

    if not resultats:
        raise RuntimeError("Aucun marché exploitable.")

    par_marche = pd.DataFrame({m: _jour(r) for m, r in resultats.items()}).sort_index()
    brut_marche = pd.DataFrame({m: _jour(r, brut=True) for m, r in resultats.items()}).sort_index()
    port = par_marche.mean(axis=1)
    port_brut = brut_marche.mean(axis=1)
    bh_port = pd.DataFrame(bh).sort_index().mean(axis=1).reindex(port.index).fillna(0)
    trades = pd.DataFrame([x for r in resultats.values() for x in r.trades])

    res = stats.resume(port)
    res["IC95_bas"], res["IC95_haut"] = stats.bootstrap_sharpe(port)
    res["sharpe_brut"] = stats.sharpe(port_brut)
    res["frais_an_%"] = (port_brut - port).mean() * 252 * 100
    res["sharpe_acheter_garder"] = stats.sharpe(bh_port)
    res["P(bat acheter-garder)"] = stats.bootstrap_difference(port, bh_port)
    res["expo_moy_%"] = np.mean([np.mean(r.expo != 0) for r in resultats.values()]) * 100
    res.update(_stats_trades(trades))

    # Nombre d'essais de cette idée = versions différentes du fichier déjà testées (hors examen).
    essais = reg[(reg.nom == nom) & (reg.examen_final != True) & (reg.empreinte != empreinte)]
    sr_jour = float(port.mean() / port.std()) if port.std() > 0 else 0.0
    srs = list(essais.sr_jour.astype(float)) + [sr_jour]
    res["essais"] = len(srs)
    res["deflated_sharpe"] = stats.deflated_sharpe(port, srs)

    lignes = {}
    for m, r in resultats.items():
        tr = pd.DataFrame(r.trades)
        s = stats.resume(par_marche[m])
        s.update(_stats_trades(tr))
        s["acheter_garder"] = stats.sharpe(bh[m])
        lignes[m] = s
    tab_marches = pd.DataFrame(lignes).T
    par_annee = pd.DataFrame({
        "sharpe": port.groupby(port.index.year).apply(stats.sharpe),
        "rend_%": port.groupby(port.index.year).sum() * 100,
        "acheter_garder_%": bh_port.groupby(bh_port.index.year).sum() * 100,
    })

    verdict = juger(res, triche)

    ligne = {"date": datetime.now().strftime("%Y-%m-%d %H:%M"), "nom": nom, "fichier": Path(fichier).name,
             "empreinte": empreinte, "unite": classe.unite, "marches": ",".join(resultats),
             "sharpe": round(res["sharpe"], 3), "sr_jour": sr_jour, "examen_final": examen_final,
             "mode": getattr(classe, "mode", "")}
    REGISTRE.parent.mkdir(exist_ok=True)
    pd.concat([reg, pd.DataFrame([ligne])]).to_csv(REGISTRE, index=False)

    return {"classe": classe, "nom": nom, "empreinte": empreinte, "fichier": str(fichier),
            "debut": debut, "fin": fin, "examen_final": examen_final, "res": res, "verdict": verdict,
            "triche": triche, "port": port, "port_brut": port_brut, "bh": bh_port,
            "marches": tab_marches, "annees": par_annee, "trades": trades, "resultats": resultats}


def _jour(r, brut=False):
    v = r.pnl + r.frais if brut else r.pnl
    return pd.Series(v, index=pd.Index(r.jour)).groupby(level=0).sum()


def juger(res, triche):
    if triche:
        return ("invalide", "❌ Invalide : la stratégie utilise des informations du futur. "
                "Les chiffres ne veulent rien dire tant que ce n'est pas corrigé.")
    if res["trades"] < 30:
        return ("insuffisant", f"⚠️ Seulement {res['trades']} trades : trop peu pour conclure quoi que ce soit.")
    if res["sharpe"] <= 0:
        msg = "❌ Perd de l'argent après frais."
        if res["sharpe_brut"] > 0:
            msg += f" Avant frais elle gagnait (Sharpe {res['sharpe_brut']:.2f}) : les frais mangent tout."
        return ("perdant", msg)
    manques = []
    if res["IC95_bas"] <= 0:
        manques.append("l'intervalle de confiance contient 0 (peut être de la chance)")
    if res["deflated_sharpe"] <= 0.95:
        manques.append(f"Deflated Sharpe {res['deflated_sharpe']:.2f} < 0,95 "
                       f"(compte tenu de {res['essais']} essai(s))")
    if res["sharpe"] <= res["sharpe_acheter_garder"]:
        manques.append(f"ne bat pas acheter-et-garder ({res['sharpe_acheter_garder']:.2f})")
    if manques:
        return ("non_prouve", "🟡 Gagne après frais, mais rien n'est prouvé : " + " ; ".join(manques) + ".")
    return ("prometteur", "✅ Prometteuse : gagne après frais, résiste au nombre d'essais et bat "
            "acheter-et-garder. Étape suivante : l'examen final sur les marchés scellés.")
