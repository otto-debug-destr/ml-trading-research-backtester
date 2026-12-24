"""Export du journal des trades de l'étape 1 (mêmes règles, même période). Ne compte pas comme un nouvel essai :
la logique de trading est inchangée, seules des colonnes sont ajoutées.
Usage : .venv/bin/python -m xau.journal"""
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

from bt import donnees
from bt.lanceur import charger_strategie
from bt.moteur import simuler

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / "resultats/xau_journal_etape1.csv"


def formater(t):
    """Trades bruts du moteur -> journal lisible (MFE/MAE, raisons de sortie détaillées)."""
    t = t.sort_values("entree").reset_index(drop=True)
    s = t.sens
    e = t.prix_entree
    risque_usd = (e - t.stop_initial).abs()
    mfe = np.where(s == 1, t.plus_haut - e, e - t.plus_bas)
    mae = np.where(s == 1, e - t.plus_bas, t.plus_haut - e)
    ent, sor = pd.to_datetime(t.entree), pd.to_datetime(t.sortie)
    # Sorties par stop : SL d'origine, break-even (stop remonté vers l'entrée) ou trailing (après la partielle)
    deplace = (t.stop_final - t.stop_initial).abs() > 1e-9
    raison = t.motif.replace({"objectif": "TP"}).copy()
    est_stop = t.motif == "stop"
    raison[est_stop & ~deplace] = "SL"
    raison[est_stop & deplace & ~t.partielle] = "BE"
    raison[est_stop & deplace & t.partielle] = "trailing"
    raison = raison.replace({"fin des données": "fin des données"})
    j = pd.DataFrame({
        "date": ent.dt.strftime("%Y-%m-%d"),
        "heure_entree_utc": ent.dt.strftime("%H:%M"),
        "heure_sortie_utc": sor.dt.strftime("%Y-%m-%d %H:%M"),
        "duree_min": ((sor - ent).dt.total_seconds() / 60).round().astype(int),
        "setup": t.setup,
        "sens": s.map({1: "achat", -1: "vente"}),
        "session": t.session,
        "entree": e.round(3),
        "sl_initial": t.stop_initial.round(3),
        "tp": t.objectif_initial.round(3),
        "sortie": t.prix_sortie.round(3),
        "raison_sortie": raison,
        "sl_final": t.stop_final.round(3),
        "partielle_50pct": t.partielle,
        "risque_usd": risque_usd.round(3),
        "rr_prevu": t.rr_prevu.round(2),
        "pnl_R": (t.pnl / t.risque).round(3),
        "pnl_pct_capital": (t.pnl * 100).round(4),
        "mouvement_usd": (s * (t.prix_sortie - e)).round(3),
        "mfe_usd": np.round(mfe, 3),
        "mae_usd": np.round(mae, 3),
        "mfe_R": np.round(mfe / risque_usd, 3),
        "mae_R": np.round(mae / risque_usd, 3),
        "atr_m15": t.A.round(3),
        "atr_relatif": t.atr_rel.round(3),
        "regime": np.where(t.atr_rel > 1.8, "choc", "normal"),
        "risque_pct": (t.risque * 100).round(3),
        "demi_taille": t.demi_taille,
        "structure_h1": t.structure_h1.map({1: "haussière", -1: "baissière", 0: "range"}),
        "biais_vwap": t.biais_vwap.map({1: "au-dessus", -1: "en dessous"}),
        "spread_signal_usd": t.spread_signal.round(3),
    })
    return j


def main():
    S, _ = charger_strategie(RACINE / "strategies/xau_intraday_regles.py")
    d = donnees.charger("Or", "5m", S.debut, S.fin)
    t = pd.DataFrame(simuler(S, d, "Or").trades).sort_values("entree").reset_index(drop=True)
    j = formater(t)
    # Contrôle : mêmes trades que l'étape 1
    ref = pd.read_csv(RACINE / "resultats/xau_etape1.trades.csv").sort_values("entree").reset_index(drop=True)
    assert len(ref) == len(t), "nombre de trades différent de l'étape 1"
    assert np.allclose(ref.pnl.values, t.pnl.values), "P&L différent de l'étape 1"
    j.to_csv(SORTIE, index=False)
    print(f"{len(j)} trades, identiques à l'étape 1 -> {SORTIE}")
    print(j.head(3).T.to_string())


if __name__ == "__main__":
    main()
