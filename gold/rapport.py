"""Génère RAPPORT_OR.md (§ 5 du cahier des charges) et les fichiers de verdict lus par gold/lancer.py.

Tous les chiffres sont RECALCULÉS depuis les CSV de trades (resultats/or_intraday/) :
P&L journalier = somme des P&L des trades par jour de trading, jours sans trade inclus (0), sur la liste des jours de
trading de la période (fichier *_pnl_jour.csv, écrit par le moteur). L'écart avec le P&L bougie par bougie du moteur
est contrôlé et affiché (il doit être ~1e-15).

Fichiers écrits à côté des CSV :
  verdict_dev.json, verdict_hors_echantillon.json, verdict_examen_final.json : {variante: {"passe", "criteres"}}
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from . import metriques as M
from . import protocole as P

PERIODES_ETAPE = (("A", "dev"), ("B", "hors_echantillon"), ("C", "examen_final"))
OK, KO = "✅", "❌"

CHOIX = [
    "Verdict SANS frais (protocole 1.1) : demi-spread, glissement et commission à 0. Les coûts broker de la v3 "
    "(gold/couts.py, même calcul que strategies/xau_intraday_regles.py) ne servent qu'à la colonne « info ».",
    "Taille : 2 % du capital perdu si le stop catastrophe est touché (risque=0.02 + stop= du moteur). Le levier du "
    "moteur est porté à 500 (bt.moteur.LEVIER_MAX) pendant chaque simulation, sans modifier bt/moteur.py.",
    "« HH:MM » = décision sur la bougie M5 qui CLÔTURE à HH:MM, exécution à l'ouverture de la suivante (donc à HH:MM). "
    "Sorties horaires : première bougie qui clôture à l'heure dite ou après, dans le même jour de trading.",
    "Jour de trading = de 17:00 à 17:00 heure de New York. Aucune nouvelle entrée les jours fériés fédéraux US "
    "(holidays.US, jours « observed » inclus), le lendemain de Thanksgiving et le 24 décembre.",
    "Garde rollover : erreur (AssertionError) si une position est ouverte sur la bougie qui clôture à 17:00 ET, ou si "
    "un trade entre et sort dans deux jours de trading différents.",
    "NA : entrée seulement si clôture > max(haut, prix moyen de session) (vente : < min(bas, prix moyen)), pour ne "
    "pas entrer puis ressortir aussitôt par le stop suiveur. Zone inconnue (sigma NaN, moins de 14 jours d'historique) "
    "= pas d'entrée ; le stop suiveur utilise ce qui est défini. Retournement en un seul ordre (le moteur ferme puis "
    "ouvre sur la même bougie). Pour NA-T, un retournement contre la tendance devient une simple fermeture.",
    "NA, sigma (validé le 20/11/2026) : la formule de référence est appliquée aux seules bougies des jours NON "
    "fériés, puis réalignée (zone NaN les jours fériés, où aucune entrée n'est permise). sigma = moyenne au même "
    "instant sur les 14 jours de trading non fériés précédents. Sans cela, un jour férié à clôture anticipée (pas de "
    "13:30 / 15:00 ET) rendait sigma NaN pendant 14 jours (~40 % des jours du dev touchés l'après-midi). Limite "
    "restante : tau est compté depuis 08:00 Londres ; les semaines où New York et Londres ne changent pas d'heure le "
    "même jour n'ont pas le tau de 16:30 ET, d'où sigma NaN à 16:30 ET pendant les 14 jours suivants (154 jours du "
    "dev, stop suiveur seulement, réduit au prix moyen) ; une bougie manquante le 2022-10-18 rend aussi sigma NaN à "
    "11:30 / 12:30 ET pendant 14 jours (14 bougies de vérification sur 34 396).",
    "Prix moyen de session = moyenne cumulée du prix typique (h+l+c)/3 depuis 08:00 Londres (Dukascopy n'a pas de "
    "volume réel ; formule de référence gold/formules.py).",
    "EOD : settlement COMEX de l'or = 13:30 ET (vérifié sur cmegroup.com : Gold 13:29:00-13:30:00 ET). Prix du "
    "settlement = clôture de la bougie M5 qui clôture à 13:30 ET ; « veille » = dernier jour de trading NON FÉRIÉ "
    "précédent qui a une bougie de 13:30 ET (décision du 20/11/2026, calendrier COMEX).",
    "NA : sigma = moyenne sur les 14 jours de trading NON fériés précédents (décision du 20/11/2026). "
    "Limite connue et acceptée : les semaines où New York et Londres ne changent pas d'heure le même jour, sigma "
    "est vide à 16:30 ET ; le stop suiveur se réduit alors au prix moyen de session.",
    "SE_AB : les deux jambes dans la même simulation (elles ne se chevauchent jamais), chacune avec sa propre taille. "
    "SE_AB-T : chaque jambe seulement si son sens = tendance D1.",
    "Témoin aléatoire : mêmes instants d'ENTRÉE et mêmes tailles que la stratégie ; sens tiré par "
    "np.random.default_rng([20261118 + k, numéro du trade]) ; sortie = règle de la stratégie pour le sens tiré "
    "(NA : stop suiveur long ou short), stop catastrophe du sens tiré, et au plus tard à l'instant de l'entrée "
    "originale suivante. Calcul : chaque entrée est simulée une fois en long et une fois en short (4 passages du "
    "moteur), puis chaque tirage additionne le résultat du sens tiré. Équivalence exacte avec la simulation directe "
    "prouvée par un test (écart < 1e-12 sur le P&L journalier, trades identiques).",
    "Deflated Sharpe : n_essais = 17 + 8 = 25 imposé par le protocole. La variance des Sharpe des essais = variance "
    "des Sharpe journaliers des 17 essais antérieurs du registre + des 8 variantes en dev. Même formule que "
    "algo_ia.stats.deflated_sharpe, avec k et la variance séparés (gold/metriques.deflated_sharpe_k).",
    "Étape B : Deflated Sharpe calculé sur le P&L journalier dev + hors échantillon mis bout à bout.",
    "Métriques : P&L journalier en fraction du capital de départ (100 000), jours sans trade = 0, jours de chauffe "
    "exclus. Max drawdown sur la courbe non composée 1 + somme cumulée du P&L, le capital de départ étant le premier "
    "sommet. Durée de drawdown en jours de trading. "
    "Capital final réinvesti = 100 000 x produit(1 + P&L journalier), pour information.",
    "Grille de sensibilité : les variantes -T utilisent la grille de leur stratégie de base (avec le filtre). "
    "SE_AB(-T) : grille SE_A (SE_B au réglage de référence) puis grille SE_B (SE_A au réglage de référence), "
    "8 combinaisons. Le réglage de référence fait partie de la grille.",
    "Registre : gold/lancer.py ajoute ses lignes à resultats/registre.csv (anciennes lignes intactes) avec les "
    "colonnes periode, sha256_protocole, variante, statut, reglage. Modes : strategie, aleatoire (1 ligne par lot de "
    "tirages, Sharpe = médiane), sensibilite et info_couts_broker (ne comptent pas dans n_essais).",
]

ERREURS = [
    "Deux interruptions (coupures réseau) pendant l'écriture du code : tous les fichiers gold/ et strategies/or_*.py "
    "ont été relus contre le protocole 1.1 et les décisions du 18/11 avant les tests.",
    "Témoin : la simulation directe calculait d'abord son P&L journalier à partir des trades, comme le pré-calcul. "
    "Corrigé : elle utilise le P&L bougie par bougie du moteur, pour que le test d'équivalence compare deux calculs "
    "indépendants.",
    "Révision du 20/11/2026 (avant tout run A/B), défauts corrigés avec un test chacun : (1) NA, sigma NaN 14 jours "
    "après chaque jour férié (voir choix NA, sigma) ; (2) l'examen final pouvait être relancé avec d'autres "
    "variantes : désormais refusé dès qu'une ligne examen_final existe au registre ou qu'un fichier d'examen existe ; "
    "(3) max drawdown : une perte le premier jour n'était pas comptée (le capital de départ n'était pas un sommet) ; "
    "(4) un témoin (ou un calcul broker, ou une stratégie) qui plante à la relance laissait le rapport relire "
    "l'ancien fichier : les sorties d'une variante sont maintenant effacées au début de chaque run, et le rapport "
    "ignore des tirages marqués en erreur ou de mauvaise longueur ; (5) OR_PERIODE=examen_final est refusé à "
    "l'import de gold.base (./backtest ne peut plus demander les bougies de l'examen).",
    "Registre : pandas lisait la variante « NA » comme une case vide (valeur manquante). Corrigé dans gold/lancer.py "
    "et bt/lanceur.py (lecture avec keep_default_na=False, seules les cases vides sont manquantes), sinon un run "
    "./backtest ultérieur aurait effacé ce nom en réécrivant le registre. Les anciennes lignes se relisent à "
    "l'identique.",
]


# =========================================================================== #
#  Lecture et recalcul
# =========================================================================== #
def _lire_trades(p: Path) -> pd.DataFrame | None:
    if not p.exists():
        return None
    tr = pd.read_csv(p, keep_default_na=False, na_values=[""])
    for c in ("entree", "sortie", "jour_trading"):
        if c in tr:
            tr[c] = pd.to_datetime(tr[c])
    return tr


def pnl_depuis_trades(tr: pd.DataFrame, jours: pd.DatetimeIndex) -> pd.Series:
    """P&L journalier = somme des P&L des trades par jour de trading, 0 les jours sans trade."""
    if tr is None or len(tr) == 0:
        return pd.Series(0.0, index=jours)
    s = tr.groupby("jour_trading").pnl.sum()
    hors = s.index.difference(jours)
    if len(hors):
        raise AssertionError(f"Trades hors des jours de la période : {list(hors[:3])}")
    return s.reindex(jours).fillna(0.0).astype(float)


def charger(dossier, variante: str, periode: str) -> dict | None:
    from .lancer import fichiers
    f = fichiers(dossier, variante, periode)
    if not f["controle"].exists():
        return None
    ctrl = json.loads(f["controle"].read_text())
    out = {"variante": variante, "periode": periode, "controle": ctrl, "ok": False}
    if not f["pnl"].exists() or not f["trades"].exists():
        return out
    pj = pd.read_csv(f["pnl"], parse_dates=["jour_trading"]).set_index("jour_trading")
    jours = pd.DatetimeIndex(pj.index)
    tr = _lire_trades(f["trades"])
    erreurs = " ".join(ctrl.get("erreurs", []))
    # Un morceau qui a planté ne doit jamais être remplacé par un vieux fichier : on l'ignore (=> NaN / critère raté).
    trb = None if "info coûts broker" in erreurs else _lire_trades(f["trades_broker"])
    alea = None
    if f["aleatoire"].exists() and "témoin" not in erreurs:
        alea = pd.read_csv(f["aleatoire"]).sharpe.to_numpy()
        if len(alea) != int(ctrl.get("n_tirages", -1)) or not np.isfinite(alea).all():
            alea = None
    pnl = pnl_depuis_trades(tr, jours)
    out.update({
        "ok": True, "jours": jours, "trades": tr, "pnl": pnl,
        "ecart_moteur": float(np.max(np.abs(pnl.to_numpy() - pj.pnl.to_numpy()))) if len(pnl) else 0.0,
        "pnl_broker": pnl_depuis_trades(trb, jours) if trb is not None else None,
        "aleatoire": alea,
        "grille": pd.read_csv(f["grille"]) if f["grille"].exists() else None,
        "debut": pd.Timestamp(ctrl["fenetre"][0]), "fin": pd.Timestamp(ctrl["fenetre"][1]),
        "anti_futur": bool(ctrl.get("verifier_futur", {}).get("ok", False)),
    })
    return out


def variance_essais(registre, srs_dev: dict) -> tuple[float, int]:
    """Variance (ddof=1) des Sharpe journaliers : 17 essais antérieurs du registre + variantes dev disponibles."""
    from .lancer import essais_anterieurs, lire_registre
    ant = essais_anterieurs(lire_registre(registre)).sr_jour.astype(float).dropna().tolist()
    l = ant + [float(v) for v in srs_dev.values() if np.isfinite(v)]
    return (float(np.var(l, ddof=1)) if len(l) > 1 else 0.0), len(ant)


def calculer_tout(dossier, registre=None) -> dict:
    """{periode: {variante: {"x": données, "m": métriques, "c": critères, "passe": bool}}}."""
    res = {per: {} for _, per in PERIODES_ETAPE}
    for _, per in PERIODES_ETAPE:
        for v in P.VARIANTES:
            x = charger(dossier, v, per)
            if x is not None:
                res[per][v] = {"x": x}
    srs_dev = {v: M.sr_jour(r["x"]["pnl"].to_numpy()) for v, r in res["dev"].items() if r["x"]["ok"]}
    var_sr, n_ant = variance_essais(registre, srs_dev)
    meta = {"variance_sr": var_sr, "n_essais": P.N_ESSAIS, "n_anterieurs_registre": n_ant}

    for per in ("dev", "hors_echantillon", "examen_final"):
        for v, r in res[per].items():
            x = r["x"]
            if not x["ok"]:
                r.update({"m": None, "c": {"run_ok": False}, "passe": False})
                continue
            pnl = x["pnl"]
            if per == "hors_echantillon" and v in res["dev"] and res["dev"][v]["x"]["ok"]:
                serie_dsr = pd.concat([res["dev"][v]["x"]["pnl"], pnl])
            else:
                serie_dsr = pnl
            dsr = M.deflated_sharpe_k(serie_dsr, P.N_ESSAIS, var_sr) if len(serie_dsr) > 2 and pnl.std() > 0 \
                else np.nan
            m = M.calculer(pnl, x["trades"], x["debut"], x["fin"], pnl_brut=pnl, pnl_broker=x["pnl_broker"],
                           sharpes_aleatoires=x["aleatoire"], dsr=dsr)
            if per == "dev":
                g = x["grille"]
                sg = g.sharpe.to_numpy(dtype=float) if g is not None else []
                c = M.criteres_dev(m, sg)
                if g is not None and (g.statut != "ok").any():
                    c["sensibilite"] = False
            elif per == "hors_echantillon":
                sd = res["dev"].get(v, {}).get("m")
                c = M.criteres_hors(m, sd["sharpe"] if sd else np.nan, pnl, dsr)
            else:
                c = M.criteres_examen(m)
            c["anti_futur"] = x["anti_futur"]
            r.update({"m": m, "c": c, "passe": bool(all(c.values()))})
    res["_meta"] = meta
    return res


# =========================================================================== #
#  Mise en forme
# =========================================================================== #
def _f(x, fmt="{:.2f}"):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—" if x is None or np.isnan(x) else ("∞" if x > 0 else "-∞")
    return fmt.format(x)


def _pct(x, d=1):
    return _f(x * 100 if x is not None and np.isfinite(x) else x, "{:.%df} %%" % d)


def _ok(b):
    return OK if b else KO


COLS_METRIQUES = [
    ("n_trades", "trades", "{:d}"), ("trades_par_mois", "trades/mois", "{:.1f}"),
    ("esperance_par_trade_en_bps_du_notionnel", "espérance/trade (bps)", "{:.2f}"),
    ("taux_gagnants", "gagnants", "pct"), ("profit_factor", "profit factor", "{:.2f}"),
    ("rendement_annuel", "rendement/an", "pct"), ("volatilite_annuelle", "vol/an", "pct"),
    ("sharpe", "Sharpe", "{:.2f}"), ("t_stat", "t-stat", "{:.2f}"), ("max_drawdown", "max DD", "pct"),
    ("duree_max_drawdown_jours", "durée DD (j)", "{:d}"), ("pire_mois", "pire mois", "pct"),
    ("skewness_journaliere", "skew/jour", "{:.2f}"), ("sharpe_brut_sans_couts", "Sharpe sans coûts", "{:.2f}"),
    ("p_aleatoire", "p aléatoire", "{:.3f}"), ("deflated_sharpe", "Deflated Sharpe", "{:.3f}"),
    ("sharpe_avec_couts_broker_info", "Sharpe coûts broker (info)", "{:.2f}"),
    ("capital_final_reinvesti", "capital final réinvesti", "{:,.0f}"),
]


def _val(m, cle, fmt):
    v = m.get(cle)
    if fmt == "pct":
        return _pct(v)
    if fmt == "{:d}":
        return str(int(v))
    return _f(v, fmt)


def _tableau(lignes: list[list[str]], entetes: list[str]) -> str:
    out = ["| " + " | ".join(entetes) + " |", "|" + "|".join(["---"] * len(entetes)) + "|"]
    out += ["| " + " | ".join(str(c) for c in l) + " |" for l in lignes]
    return "\n".join(out)


def _section_etape(titre, res_per, noms_criteres) -> str:
    if not res_per:
        return f"## {titre}\n\nPas encore lancée.\n"
    s = [f"## {titre}\n"]
    ent = ["variante"] + [c[1] for c in COLS_METRIQUES]
    lignes = []
    for v, r in res_per.items():
        m = r["m"]
        if m is None:
            lignes.append([v] + ["run en erreur"] + [""] * (len(ent) - 2))
        else:
            lignes.append([v] + [_val(m, c, fmt) for c, _, fmt in COLS_METRIQUES])
    s.append("Métriques (P&L en fraction du capital de 100 000 ; verdict sans frais) :\n")
    s.append(_tableau(lignes, ent))
    ent2 = ["variante"] + noms_criteres + ["anti_futur", "PASSE"]
    l2 = []
    for v, r in res_per.items():
        c = r["c"]
        l2.append([v] + [_ok(c.get(k, False)) for k in noms_criteres + ["anti_futur"]] + [_ok(r["passe"])])
    s.append("\nCritères :\n")
    s.append(_tableau(l2, ent2))
    erreurs = [(v, r["x"]["controle"].get("erreurs")) for v, r in res_per.items() if r["x"]["controle"].get("erreurs")]
    for v, e in erreurs:
        s.append(f"\n**{v} : erreurs pendant le run** : " + " / ".join(x.splitlines()[0] for x in e))
    ecarts = {v: r["x"].get("ecart_moteur") for v, r in res_per.items() if r["x"]["ok"]}
    if ecarts:
        s.append(f"\nContrôle : écart max entre le P&L recalculé depuis les CSV de trades et le P&L du moteur = "
                 f"{max(ecarts.values()):.1e}.")
    return "\n".join(s) + "\n"


def _verdict_lignes(res) -> list[str]:
    dev, hors, ex = res["dev"], res["hors_echantillon"], res["examen_final"]
    L = []
    if not dev:
        return ["Étape A (dev) pas encore lancée."] + [""] * 4
    pa = [v for v, r in dev.items() if r["passe"]]
    x0 = next(iter(dev.values()))["x"]
    fen = (f"{x0['debut'].date()} → {x0['fin'].date()}" if x0.get("ok") else "dev")
    L.append(f"1. Étape A (dev, {fen}, fin exclue) : {len(dev)} variante(s) testée(s), "
             f"{len(pa)} passe(nt) tous les critères" + (f" : {', '.join(pa)}." if pa else "."))
    rate = [v for v, r in dev.items() if not r["passe"]]
    L.append("2. Ne passent pas l'étape A : " + (", ".join(rate) if rate else "aucune") + ".")
    if not pa:
        L.append("3. Aucune variante ne passe l'étape A : le travail s'arrête là (pas d'étape B).")
    elif not hors:
        L.append("3. Étape B (hors échantillon 2025-01 → 2026-04) : pas encore lancée. Commande ci-dessous.")
    else:
        pb = [v for v, r in hors.items() if r["passe"]]
        L.append(f"3. Étape B (hors échantillon) : {len(hors)} lancée(s), passe(nt) : "
                 + (", ".join(pb) if pb else "aucune") + ".")
    reco = recommandation(res)
    L.append("4. Examen final (mai → oct. 2026) : NON lancé. Recommandation : "
             + (", ".join(reco) if reco else "aucune variante") + ".")
    if ex:
        L.append("5. Examen final passé pour : " + ", ".join(f"{v} ({_ok(r['passe'])})" for v, r in ex.items()) + ".")
    else:
        L.append("5. Le verdict est sans frais ; la colonne « coûts broker (info) » montre ce que coûteraient les "
                 "frais réels.")
    return L


def recommandation(res) -> list[str]:
    """Au plus 2 variantes qui passent l'étape B ; si plus de 2, les 2 meilleurs Deflated Sharpe (dev + hors)."""
    pb = [(v, r["m"]["deflated_sharpe"]) for v, r in res["hors_echantillon"].items() if r["passe"]]
    pb.sort(key=lambda x: -x[1])
    return [v for v, _ in pb[:2]]


def generer(dossier=None, registre=None, sortie=None) -> str:
    from .lancer import DOSSIER, RAPPORT, grille, _cle
    dossier = Path(dossier or DOSSIER)
    sortie = Path(sortie or RAPPORT)
    res = calculer_tout(dossier, registre)
    meta = res["_meta"]

    # verdicts lus par gold/lancer.py
    dossier.mkdir(parents=True, exist_ok=True)
    for per in ("dev", "hors_echantillon", "examen_final"):
        if res[per]:
            v = {k: {"passe": r["passe"], "criteres": {c: bool(b) for c, b in r["c"].items()}}
                 for k, r in res[per].items()}
            (dossier / f"verdict_{per}.json").write_text(json.dumps(v, ensure_ascii=False, indent=1))

    S = [f"# Rapport or intraday — protocole {P.VERSION}\n",
         f"Généré le {datetime.now():%Y-%m-%d %H:%M}. sha256 de gold/protocole.json : `{P.sha256()}`. "
         f"Données : XAUUSD M5 Dukascopy (prix milieu). Capital 100 000, risque 2 % au stop catastrophe, levier max "
         f"1:500. Verdict sans frais.\n",
         "## Verdict en 5 lignes\n", "\n".join(_verdict_lignes(res)) + "\n"]

    S.append(_section_etape("Étape A — dev (2019-06-01 → 2025-01-01)", res["dev"],
                            [k for k in P.CRITERES["passage_dev_vers_hors_echantillon"] if not k.startswith("_")]))
    S.append(_section_etape("Étape B — hors échantillon (2025-01-01 → 2026-05-01)", res["hors_echantillon"],
                            [k for k in P.CRITERES["validation_hors_echantillon"]]))
    if res["examen_final"]:
        S.append(_section_etape("Étape C — examen final", res["examen_final"], list(P.CRITERES["examen_final"])))

    S.append("Mots techniques : Sharpe = rendement moyen / variabilité, ramené à l'année ; t-stat = force statistique "
             "du rendement moyen (> 2 : peu probable par hasard) ; p aléatoire = part des tirages au hasard qui font "
             "au moins aussi bien ; Deflated Sharpe = probabilité que le Sharpe soit réel compte tenu des "
             f"{meta['n_essais']} essais (variance des Sharpe des essais : {meta['variance_sr']:.2e}, dont "
             f"{meta['n_anterieurs_registre']} essais antérieurs lus dans le registre) ; drawdown = plus forte baisse "
             "depuis un sommet.\n")

    # Sharpe par année
    S.append("## Sharpe par année\n")
    for per, titre in (("dev", "dev"), ("hors_echantillon", "hors échantillon")):
        rp = {v: r for v, r in res[per].items() if r["m"]}
        if not rp:
            continue
        annees = sorted({a for r in rp.values() for a in r["m"]["sharpe_par_annee"]})
        lignes = [[v] + [_f(r["m"]["sharpe_par_annee"].get(a)) for a in annees] for v, r in rp.items()]
        S.append(f"{titre} :\n\n" + _tableau(lignes, ["variante"] + [str(a) for a in annees]) + "\n")
        lignes = [[v] + [_pct(r["m"]["pnl_par_annee"].get(a)) for a in annees] for v, r in rp.items()]
        S.append(f"P&L par année ({titre}, % du capital) :\n\n"
                 + _tableau(lignes, ["variante"] + [str(a) for a in annees]) + "\n")

    # Témoin
    S.append("## Témoin aléatoire\n\nMêmes instants d'entrée et mêmes tailles, sens tiré au hasard "
             f"(protocole : {P.N_TIRAGES} tirages ; nombre réel dans la dernière colonne). Percentiles du Sharpe "
             "des tirages :\n")
    for per in ("dev", "hors_echantillon"):
        rp = {v: r for v, r in res[per].items() if r["m"] and "aleatoire_p50" in r["m"]}
        if rp:
            lignes = [[v, _f(r["m"]["sharpe"]), _f(r["m"]["aleatoire_p5"]), _f(r["m"]["aleatoire_p50"]),
                       _f(r["m"]["aleatoire_p95"]), _f(r["m"]["p_aleatoire"], "{:.3f}"),
                       len(r["x"]["aleatoire"])] for v, r in rp.items()]
            S.append(f"{per} :\n\n" + _tableau(lignes, ["variante", "Sharpe stratégie", "p5", "p50", "p95",
                                                         "p aléatoire", "tirages"]) + "\n")
    S.append(LECTURE_TEMOIN)

    # Grille
    S.append("## Grille de sensibilité (dev, stabilité seulement)\n\nElle ne sert PAS à choisir un réglage : les "
             "paramètres de référence restent ceux du protocole. Critère : toutes les combinaisons ont un Sharpe > 0.\n")
    for v, r in res["dev"].items():
        g = r["x"].get("grille") if r["x"]["ok"] else None
        if g is None:
            continue
        ref = {_cle(p) for p in grille(v) if _est_reference(v, p)}
        lignes = [[x.reglage + (" (référence)" if x.reglage in ref else ""), _f(x.sharpe), int(x.n_trades),
                   x.statut] for x in g.itertuples()]
        S.append(f"**{v}** : " + _ok(r["c"].get("sensibilite", False)) + "\n\n"
                 + _tableau(lignes, ["réglage", "Sharpe", "trades", "statut"]) + "\n")

    # Brut contre net
    S.append("## Sans frais contre coûts broker (information)\n\nLe verdict est sans frais. Avec le modèle de coûts "
             "du broker (v3 : demi-spread Dukascopy x 0,556, glissement 0,2 $ ou 1,0 $ en période agitée, commission "
             "0,035 $/once par côté) :\n")
    for per in ("dev", "hors_echantillon"):
        rp = {v: r for v, r in res[per].items() if r["m"] and r["x"]["pnl_broker"] is not None}
        if not rp:
            continue
        lignes = []
        for v, r in rp.items():
            m = r["m"]
            a, b = m["rendement_annuel"], m.get("rendement_annuel_broker_info", np.nan)
            part = (a - b) / a if a > 0 else np.nan
            lignes.append([v, _pct(a), _pct(b), _f(m["sharpe"]), _f(m["sharpe_avec_couts_broker_info"]),
                           _pct(part, 0) if np.isfinite(part) else "gain nul ou négatif sans frais"])
        S.append(f"{per} :\n\n" + _tableau(lignes, ["variante", "rendement/an sans frais", "rendement/an broker",
                                                     "Sharpe sans frais", "Sharpe broker",
                                                     "part du gain mangée"]) + "\n")

    S.append("## Choix d'implémentation\n\n" + "\n".join(f"- {c}" for c in CHOIX) + "\n")
    S.append("## Erreurs commises et corrigées\n\n" + "\n".join(f"- {c}" for c in ERREURS) + "\n")

    pa = [v for v, r in res["dev"].items() if r["passe"]]
    reco = recommandation(res)
    S.append("## Commandes\n\n```bash\ncd ~/projets/algo-ia\n"
             "# Étape A (dev) : 8 variantes x [stratégie + 500 tirages + grille]\n"
             ".venv/bin/python -m gold.lancer --etape A\n"
             "# Une seule variante (relance) :\n"
             ".venv/bin/python -m gold.lancer --etape A --variantes NA\n"
             "# Étape B (hors échantillon), seulement les variantes qui ont passé A :\n"
             f".venv/bin/python -m gold.lancer --etape B --variantes {','.join(pa) if pa else '<aucune>'}\n"
             "# Rapport seul (recalculé depuis les CSV) :\n.venv/bin/python -m gold.lancer --rapport\n"
             "# Examen final : NE PAS LANCER sans la validation écrite (une seule fois, 2 variantes max) :\n"
             f".venv/bin/python -m gold.lancer --etape C --variantes {','.join(reco) if reco else '<variantes>'} "
             "--accord-explicite\n```\n")
    txt = "\n".join(S)
    sortie.write_text(txt, encoding="utf-8")
    return txt


def _est_reference(variante: str, p: dict) -> bool:
    base = variante.replace("-T", "")
    if base == "NA":
        return p["V"] == float(P.S["NA"]["V"]) and p["lookback_jours"] == int(P.S["NA"]["lookback_jours"])
    if base == "EOD":
        return int(p["fenetre_minutes"]) == 30
    ref_b = (P.S["SE_B"]["entree"]["heure"], P.S["SE_B"]["sortie"]["heure"])
    ok_a = int(p.get("decalage_A", 0)) == 0
    ok_b = (p.get("entree_B", ref_b[0]), p.get("sortie_B", ref_b[1])) == ref_b
    return ok_a and ok_b


# Paragraphe ajouté le 20/11/2026 (vérifications dans
# resultats/or_intraday/verif_temoin_SE_B/ : recalcul sans moteur, test sur marche aléatoire, décomposition NA).
LECTURE_TEMOIN = """### Comment lire le témoin : il n'est pas centré sur 0

Pour chaque entrée, le pré-calcul joue le trade en LONG (L) et en SHORT (S) ; un tirage prend L ou S à pile ou face.
Son P&L moyen vaut donc (L + S) / 2, et pas 0. L + S = 0 seulement si les deux sens sortent au même instant et au même
prix. Dès que la sortie dépend du sens (stop catastrophe, stop suiveur), la symétrie est cassée.

- **SE_B (dev)** : tout long +96,8 % du capital (Sharpe 0,58), tout short −8,4 % (Sharpe −0,05), L + S = +88,4 %.
  Les 671 trades sans stop somment à 0 exactement ; tout l'écart vient des trades où un stop est touché d'un côté
  et pas de l'autre. Médiane des tirages : Sharpe 0,29 = l'effet de (L + S) / 2 = +44 % ; en forçant S = −L, elle
  tombe à −0,01. Ce n'est pas un bug : un recalcul sans le moteur retrouve les chiffres à 1 % près, et sur une
  marche aléatoire synthétique (200 graines) L + S et la médiane restent autour de 0. Le +88 % n'est pas un effet
  de marché démontré : t = 1,8, 71 % du total vient de 10 jours, et il tombe à t = 0,7 avec un stop à 4 ATR.
- **NA (dev)** : tout long +26,6 % (Sharpe 0,19), tout short +77,7 % (Sharpe 0,58), L + S = +104,3 % (t = 1,6).
  Dans le sens du signal, un trade dure 139 min en moyenne (médiane 60) ; à contresens, 30 min (médiane 30), car le
  stop suiveur du sens opposé se déclenche presque toujours au premier contrôle. Les 1 141 trades où les deux sens
  sortent au même instant par la règle somment à 0 ; les +100 % viennent des 1 904 trades où le sens du signal
  reste ouvert plus longtemps. Médiane des tirages : 0,38, égale au Sharpe de NA (0,375) ; en forçant S = −L, elle
  tombe à 0,02.

**Conséquence pour la p-valeur** : elle mesure si le choix du SENS fait mieux qu'un sens tiré au hasard avec les
mêmes entrées, tailles et règles de sortie, pas si la stratégie fait mieux que 0. Pour NA, p = 0,50 : suivre la
cassure ne fait pas mieux que pile ou face ; le Sharpe de 0,38 vient de la forme de la sortie (couper vite ce qui va
contre, laisser courir le reste), que n'importe quel sens obtient aussi.
"""
