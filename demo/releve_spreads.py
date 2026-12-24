"""Relevé des spreads broker (LECTURE SEULE) pour le protocole ML intraday v1.3.

Toutes les 5 minutes, pendant 14 jours calendaires (≥ 10 jours ouvrés), lit le dernier tick
(bid/ask) des 10 symboles et l'ajoute à ~/algo-demo/resultats/spreads_broker.csv.
N'envoie AUCUN ordre : seules les méthodes symbol_select / symbol_info_tick du pont sont appelées.
Un tick identique au relevé précédent (marché fermé, aucun nouveau prix) est ignoré.
"""
import csv
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from pont import Pont

SYMBOLES = {"EURUSD": "EURUSD+", "USDJPY": "USDJPY+", "AUDUSD": "AUDUSD+", "Or": "XAUUSD+",
            "Argent": "XAGUSD", "Brent": "UKOUSD", "SP500": "SP500", "Nasdaq100": "NAS100",
            "DAX": "GER40", "Nikkei": "JPN225ft"}
SORTIE = Path(os.path.expanduser("~/algo-demo/resultats/spreads_broker.csv"))
PAS_S = 300
DUREE_S = 14 * 24 * 3600


def main():
    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    nouveau = not SORTIE.exists()
    debut = time.time()
    p = Pont(log=lambda *a: None)
    for s in ("CHINA50", "HK50"):          # ajoutés par erreur lors de la recherche du Nikkei
        try:
            p.appel("symbol_select", s, False)
        except Exception:
            pass
    for s in SYMBOLES.values():
        p.appel("symbol_select", s, True)
    with SORTIE.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if nouveau:
            w.writerow(["t_releve_utc", "marche", "symbole", "t_tick_serveur_msc", "bid", "ask", "spread"])
        dernier = {}
        while time.time() - debut < DUREE_S:
            maintenant = time.time()
            for marche, s in SYMBOLES.items():
                try:
                    t = p.appel("symbol_info_tick", s)
                except Exception:
                    try:
                        p = Pont(log=lambda *a: None)
                    except Exception:
                        pass
                    continue
                if not t or not t.get("bid") or not t.get("ask"):
                    continue
                if dernier.get(s) == t["time_msc"]:          # pas de nouveau tick depuis 5 min : marché fermé
                    continue
                dernier[s] = t["time_msc"]
                w.writerow([datetime.fromtimestamp(maintenant, timezone.utc).isoformat(timespec="seconds"),
                            marche, s, t["time_msc"], t["bid"], t["ask"], round(t["ask"] - t["bid"], 6)])
            f.flush()
            time.sleep(max(1, PAS_S - (time.time() - maintenant)))


if __name__ == "__main__":
    main()
