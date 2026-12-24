"""Étape 1 du plan de validation (spec XAUUSD du 12/11/2026) : backtest brut des règles, sans IA,
12 premiers mois (mai 2025 -> avril 2026), paramètres par défaut. Lancé une fois.
Usage : .venv/bin/python -m xau.etape1"""
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

from bt.lanceur import lancer
from bt import rapport

FICHIER = Path(__file__).resolve().parent.parent / "strategies/xau_intraday_regles.py"
SORTIE = Path(__file__).resolve().parent.parent / "resultats/xau_etape1.md"

ARBITRAGES = """\
- VWAP : Dukascopy ne fournit pas le tick volume -> moyenne du prix typique depuis 00:00 UTC (non pondérée).
- News : seulement CPI, NFP (8 h 30 New York) et FOMC (14 h 00 New York) ; pas de calendrier Forex Factory complet.
- Setup 1 : cassure = 1re clôture M15 au-delà de la zone (la clôture précédente n'y était pas) ; retour 2 à 8 M15
  (texte de la spec ; le code dit lookback 12) ; zone touchée par une M5 depuis la cassure, rejet sur la M5 actuelle.
- Setup 2 : zones de poids >= 4 prises 2 M15 avant le signal ; extrême du sweep = plus bas (haut) entre la bougie
  de sweep et la confirmation.
- Setup 3 : entrée par ordre stop à l'extrême + 0,1 A (règle « Entrée ») ; la condition « clôture M5 avec corps
  >= 0,4 A » contredit l'ordre stop et n'est pas appliquée. Compression : au moins 2 des 3 dernières M15 font un
  plus haut plus bas (ou un plus bas plus haut).
- Tendance : setups 1 et 3 seulement si structure H1 ET VWAP vont dans le même sens ; sweep autorisé à demi-taille
  s'ils se contredisent.
- Régime de choc : sens du choc = sens de la clôture M15 par rapport à l'ouverture 3 bougies plus tôt.
- Impulsion : corps M15 > 2 x ATR de la bougie précédente ; origines gardées 2 jours de trading (6 max).
- Zone « traversée » = une M15 dont le plus bas est sous la zone et le plus haut au-dessus.
- Coupe-circuits calculés sur les trades clôturés ; arrêt définitif à -10 % depuis le plus haut.
- Coûts : spread réel bid/ask de chaque bougie + glissement 0,2 $ (1,0 $ en choc) + commission 0,035 $/once,
  payés à l'entrée ET à la sortie (y compris sorties à l'objectif : prudent).
- Lots : pas d'arrondi au 0,01 lot (capital supposé suffisant, >= 1 500 $ selon la spec)."""


def series_max_pertes(pnl):
    m = s = 0
    for v in pnl:
        s = s + 1 if v < 0 else 0
        m = max(m, s)
    return m


def main(fichier=FICHIER, debut=None, fin=None, sortie=SORTIE, titre="étape 1 (règles seules)", note=""):
    global DERNIER
    R = lancer(str(fichier), debut=debut, fin=fin)
    DERNIER = R
    chemin_html = rapport.ecrire(R)
    tr = R["trades"].copy()
    if tr.empty:
        raise SystemExit("Aucun trade sur la période : rien à évaluer.")
    tr["R"] = tr.pnl / tr.risque
    tr = tr.sort_values("sortie")
    n = len(tr)
    gagn = tr[tr.pnl > 0]
    pert = tr[tr.pnl <= 0]
    pf = gagn.pnl.sum() / -pert.pnl.sum() if len(pert) and pert.pnl.sum() < 0 else np.inf
    esp = tr.R.mean() if n else np.nan
    cum = tr.pnl.cumsum()
    dd = (cum - np.maximum(cum.cummax(), 0)).min() * 100 if n else 0.0
    suite = series_max_pertes(tr.pnl.values)
    taux = len(gagn) / n * 100 if n else np.nan
    gm = gagn.R.mean() if len(gagn) else np.nan
    pm = -pert.R.mean() if len(pert) else np.nan
    seuil_equilibre = 100 * pm / (gm + pm) if n and gm == gm and pm == pm else np.nan

    crit = [
        ("Nombre de trades", f"{n}", ">= 150", n >= 150),
        ("Espérance par trade après coûts", f"{esp:+.3f} R", "> +0,15 R", esp > 0.15),
        ("Profit factor", f"{pf:.2f}", ">= 1,3", pf >= 1.3),
        ("Drawdown maximum (0,5 % de risque)", f"{dd:.1f} %", "<= 12 %", dd >= -12),
        ("Pertes consécutives max", f"{suite}", "<= 7", suite <= 7),
    ]
    passe = all(c[3] for c in crit)

    def tableau(g):
        t = tr.groupby(g).agg(trades=("R", "size"), esperance_R=("R", "mean"), total_R=("R", "sum"),
                              gagnants=("pnl", lambda v: (v > 0).mean() * 100))
        return t.round(2).to_markdown()

    lignes = [
        f"# XAUUSD intraday — {titre} — {datetime.now():%d/%m/%Y %H:%M}",
        "",
        f"Période : {R['debut']} → {R['fin']} (3 semaines de chauffe sans trade). Mai → oct. 2026 verrouillés, non touchés.",
        note,
        f"Contrôle anti-triche : {'⚠️ ' + '; '.join(R['triche']) if R['triche'] else 'passé (aucun ordre ne change quand on retire le futur)'}.",
        "",
        f"## Verdict : {'✅ PASSE — on peut aller à l étape 2' if passe else '❌ NE PASSE PAS — on n optimise pas (règle de la spec)'}",
        "",
        "| Métrique | Résultat | Seuil | OK |",
        "|---|---|---|---|",
        *[f"| {a} | {b} | {c} | {'✅' if d else '❌'} |" for a, b, c, d in crit],
        "",
        f"Cohérence taux × ratio : {taux:.0f} % de gagnants, gain moyen {gm:+.2f} R, perte moyenne {-pm:.2f} R "
        f"→ seuil de rentabilité {seuil_equilibre:.0f} % de gagnants.",
        f"Sharpe net (journalier) : {R['res']['sharpe']:+.2f} · rendement {R['res']['rend_an_%']:+.1f} %/an · "
        f"frais {R['res']['frais_an_%']:.2f} %/an.",
        "",
        "## Par setup", tableau("setup"), "",
        "## Par session", tableau("session"), "",
        "## Par motif de sortie", tableau("motif"), "",
        "## Arbitrages faits là où la spec laisse le choix", ARBITRAGES, "",
        f"Rapport détaillé : {chemin_html}",
    ]
    sortie.write_text("\n".join(lignes), encoding="utf-8")
    tr.to_csv(sortie.with_suffix(".trades.csv"), index=False)
    print("\n".join(lignes))
    return tr


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--fichier", default=str(FICHIER))
    p.add_argument("--debut")
    p.add_argument("--fin")
    p.add_argument("--sortie", default=str(SORTIE))
    p.add_argument("--titre", default="étape 1 (règles seules)")
    p.add_argument("--note", default="")
    a = p.parse_args()
    main(Path(a.fichier), a.debut, a.fin, Path(a.sortie), a.titre, a.note)
