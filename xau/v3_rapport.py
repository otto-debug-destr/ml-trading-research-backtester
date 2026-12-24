"""Rapport v3 : seuils de l'étape 1 + les 5 contrôles de algo_v3_entries.py.
Usage : .venv/bin/python -m xau.v3_rapport --fichier ... --debut ... --fin ... --sortie ... --titre ..."""
import argparse
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
from xau import etape1


def main():
    p = argparse.ArgumentParser()
    for k in ["fichier", "debut", "fin", "sortie", "titre"]:
        p.add_argument("--" + k)
    p.add_argument("--note", default="")
    a = p.parse_args()
    tr = etape1.main(Path(a.fichier), a.debut, a.fin, Path(a.sortie), a.titre, a.note)
    R = etape1.DERNIER
    lignes = ["", "## Contrôles v3 (fin du fichier algo_v3_entries.py)"]
    strat = R["resultats"]["Or"].strategie
    if hasattr(strat, "stats"):
        for s, (poses,) in strat.stats.items():
            exe = int((tr.setup == s).sum())
            taux = exe / poses * 100 if poses else float("nan")
            ok = "✅" if 40 <= taux <= 70 else ("❌ trop profond" if taux < 30 else ("❌ trop proche" if taux > 85 else "⚠️"))
            lignes.append(f"1. Taux d'exécution {s} : {exe}/{poses} = {taux:.0f} % (cible 40-70 %) {ok}")
    risque = (tr.prix_entree - tr.stop_initial).abs()
    mfe = np.where(tr.sens == 1, tr.plus_haut - tr.prix_entree, tr.prix_entree - tr.plus_bas) / risque
    sl = (tr.motif == "stop") & ((tr.stop_final - tr.stop_initial).abs() < 1e-9)
    med = float(np.median(mfe[sl])) if sl.any() else float("nan")
    lignes.append(f"2. MFE médian des SL : {med:.2f} R sur {int(sl.sum())} SL (cible > 0,5 R ; < 0,35 R = problème de zones) "
                  f"{'✅' if med > 0.5 else '❌'}")
    gagn = (tr.pnl > 0).mean() * 100
    lignes.append(f"3. Taux de réussite {gagn:.0f} % (cible > 45 %), RR prévu moyen {tr.rr_prevu.mean():.2f}, "
                  f"espérance {tr.R.mean():+.3f} R {'✅' if gagn > 45 and tr.R.mean() > 0 else '❌'}")
    if "fade" in set(tr.setup):
        f = tr[tr.setup == "fade"]
        lignes.append(f"4. Fade : {len(f)} trades, {f.R.mean():+.3f} R "
                      f"{'→ à supprimer (< 0 après 50 trades)' if len(f) >= 50 and f.R.mean() < 0 else ''}")
        pb = tr[tr.setup == "pullback"]
        lignes.append(f"   Pullback seul : {len(pb)} trades, {pb.R.mean():+.3f} R, PF "
                      f"{pb.pnl[pb.pnl > 0].sum() / -pb.pnl[pb.pnl <= 0].sum():.2f}")
    fin_reelle = str(tr.sortie.max())[:10]
    lignes.append(f"Dernier trade : {fin_reelle} (si bien avant la fin de période : coupe-circuit -10 % déclenché).")
    Path(a.sortie).write_text(Path(a.sortie).read_text() + "\n" + "\n".join(lignes), encoding="utf-8")
    print("\n".join(lignes))


if __name__ == "__main__":
    main()
