"""Usage : ./backtest strategies/ma_strategie.py [--marches EURUSD,Or] [--debut 2015-01-01] [--fin ...]
                 [--examen-final] [--pas-ouvrir]"""
import argparse
import subprocess
import sys
import warnings

warnings.filterwarnings("ignore")

from .lanceur import lancer
from . import rapport


def main():
    p = argparse.ArgumentParser(prog="backtest", description="Teste une stratégie de trading.")
    p.add_argument("fichier")
    p.add_argument("--marches", help="liste séparée par des virgules (défaut : ceux de la stratégie)")
    p.add_argument("--debut")
    p.add_argument("--fin")
    p.add_argument("--examen-final", action="store_true",
                   help="UNE SEULE FOIS par idée : test sur les marchés scellés jamais vus")
    p.add_argument("--forcer", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--pas-ouvrir", action="store_true")
    a = p.parse_args()
    marches = a.marches.split(",") if a.marches else None
    try:
        R = lancer(a.fichier, marches, a.debut, a.fin, a.examen_final, a.forcer)
    except (RuntimeError, ValueError, FileNotFoundError, KeyError) as e:
        print(f"Erreur : {e}")
        sys.exit(1)
    chemin = rapport.ecrire(R)
    r = R["res"]
    print()
    print(R["verdict"][1])
    print(f"Sharpe net {r['sharpe']:+.2f} (IC95 {r['IC95_bas']:+.2f} à {r['IC95_haut']:+.2f}) · "
          f"avant frais {r['sharpe_brut']:+.2f} · acheter-garder {r['sharpe_acheter_garder']:+.2f}")
    print(f"{r['rend_an_%']:+.1f} %/an · perte max {r['dd_max_%']:.1f} % · {r['trades']} trades · "
          f"{r['gagnants_%']:.0f} % gagnants · Deflated Sharpe {r['deflated_sharpe']:.2f} ({r['essais']} essai(s))")
    print(f"Rapport : {chemin}")
    if not a.pas_ouvrir:
        subprocess.run(["open", str(chemin)])


if __name__ == "__main__":
    main()
