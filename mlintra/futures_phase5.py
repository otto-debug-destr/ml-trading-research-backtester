"""Phase 5 : règles de tendance avec coûts « futures » (protocole docs/futures_phase5_protocole.md, figé avant résultat).
Usage : python -m mlintra.futures_phase5
"""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import ml_momentum2 as M2
from . import protocole as P
from . import stats as ST
from . import strategies_phase3 as S3

RACINE = Path(__file__).resolve().parents[1]
SORTIE = RACINE / "resultats" / "futures_phase5"
DOC = RACINE / "docs" / "futures_phase5_protocole.md"
N_ESSAIS = 96


def _verifier():
    attendu = (RACINE / "docs" / "futures_phase5_protocole.sha256").read_text().split()[0]
    if hashlib.sha256(DOC.read_bytes()).hexdigest() != attendu:
        raise P.ProtocoleModifie("protocole phase 5 modifié après gel")


def candidats():
    t = M2.base()
    t["_marge"] = 0.0                                         # futures : pas de marge de financement
    R = M2.regles(t)
    S = S3.strategies(t)
    return {"R0": (R["R0"], np.ones(len(R["R0"]))), "R2": (R["R2"], np.ones(len(R["R2"]))),
            "S1": S["S1_transversal"], "S4": S["S4_tendance_portage"]}


def main():
    _verifier()
    SORTIE.mkdir(parents=True, exist_ok=True)
    C = candidats()
    res = {"dev": {}}
    for k, (x, m) in C.items():
        r = S3.evaluer(x, m, "dev")
        res["dev"][k] = {"sharpe": ST.sharpe(r), "t": ST.t_stat_journalier(r)}
    print(json.dumps(res["dev"], indent=1, default=float), flush=True)
    k = max(res["dev"], key=lambda z: res["dev"][z]["sharpe"])
    if res["dev"][k]["sharpe"] < 0.40:
        res["verdict"] = f"aucun candidat ≥ 0,40 en dev (meilleur {k} {res['dev'][k]['sharpe']:.3f}) : fin de la phase 5"
    else:
        x, m = C[k]
        rb, rb2 = S3.evaluer(x, m, "B"), S3.evaluer(x, m, "B", 2.0)
        b = {"candidat": k, "sharpe": ST.sharpe(rb), "sharpe_couts_x2": ST.sharpe(rb2), "t": ST.t_stat_journalier(rb),
             "deflated_sharpe": ST.deflated_sharpe(rb.to_numpy(), 0.25, N_ESSAIS)}
        b["passe"] = bool(b["sharpe"] > 0.30 and b["sharpe_couts_x2"] > 0)
        res["zone_B"] = b
        if b["passe"]:
            rc = S3.evaluer(x, m, "C")
            res["zone_C"] = {"sharpe": ST.sharpe(rc), "t": ST.t_stat_journalier(rc), "passe": bool(ST.sharpe(rc) > 0)}
        res["verdict"] = "voir zones"
    (SORTIE / "phase5.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=float))
    print(json.dumps({k: v for k, v in res.items() if k != "dev"}, indent=1, ensure_ascii=False, default=float))


if __name__ == "__main__":
    main()
