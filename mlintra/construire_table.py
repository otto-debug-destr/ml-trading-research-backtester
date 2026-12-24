"""Construit la table des cassures des 10 marchés → resultats/ml_intraday/trades_base.parquet.

N'affiche AUCUN résultat de P&L (la porte 0 vient après le gel des coûts) : seulement les nombres de trades
et la part de trades ambigus en dev (critère du protocole : > 10 % → ré-étiquetage M1).
"""
from pathlib import Path

import pandas as pd

from . import protocole as P
from .contexte import ajouter_contexte, annonces, bougies_annonce
from .table import construire_marche

SORTIE = Path(__file__).resolve().parents[1] / "resultats" / "ml_intraday"


def main():
    p = P.charger()
    SORTIE.mkdir(parents=True, exist_ok=True)
    tables = []
    b_ann = bougies_annonce(annonces())
    for marche, cfg in p["donnees"]["marches"].items():
        t = construire_marche(marche, cfg, p, bougies_annonce=b_ann)
        # protocole : trades à partir du 02/01/2006 ET 1 an (≈ 252 jours ouvrés) après la 1re donnée du marché
        debut = max(pd.Timestamp("2006-01-02"), pd.Timestamp(cfg["debut"]) + pd.Timedelta(days=365))
        t = t[pd.to_datetime(t["jour"]) >= debut].reset_index(drop=True)
        tables.append(t)
        dev = t[pd.to_datetime(t["jour"]) < "2017-01-01"]
        print(f"{marche:10s} trades {len(t):6d}  dev {len(dev):6d}  ambigus dev {dev['ambigu'].mean():6.1%}  "
              f"de {t['jour'].min()} à {t['jour'].max()}")
    tout = ajouter_contexte(pd.concat(tables, ignore_index=True))
    if not (tout["dispo_max"] <= tout["t_entree"]).all():
        raise AssertionError("une donnée économique est postérieure à l'entrée")
    tout.to_parquet(SORTIE / "trades_base.parquet", index=False)
    v = [c for c in tout.columns if c.startswith("v_")]
    manq = tout.loc[pd.to_datetime(tout["jour"]) < "2017-01-01", v].isna().mean().sort_values(ascending=False)
    print(f"{len(v)} variables ; part manquante en dev (5 plus hautes) :")
    print(manq.head(5).round(3).to_string())
    dev = tout[pd.to_datetime(tout["jour"]) < "2017-01-01"]
    print(f"TOTAL trades {len(tout)} ; dev {len(dev)} ; ambigus dev {dev['ambigu'].mean():.1%} "
          f"(seuil protocole 10 %)")


if __name__ == "__main__":
    main()
