"""Phase 6 : mélange à poids égaux des 4 règles de tendance (protocole docs/melange_phase6_protocole.md)."""
import hashlib
import json
from pathlib import Path

import pandas as pd

from . import futures_phase5 as F5
from . import protocole as P
from . import stats as ST
from . import strategies_phase3 as S3

RACINE = Path(__file__).resolve().parents[1]
DOC = RACINE / "docs" / "melange_phase6_protocole.md"
SORTIE = RACINE / "resultats" / "melange_phase6"


def main():
    if hashlib.sha256(DOC.read_bytes()).hexdigest() != (RACINE / "docs" / "melange_phase6_protocole.sha256").read_text().split()[0]:
        raise P.ProtocoleModifie("protocole phase 6 modifié")
    SORTIE.mkdir(parents=True, exist_ok=True)
    C = F5.candidats()

    def melange(periode, mult=1.0):
        return pd.concat([S3.evaluer(x, m, periode, mult) for x, m in C.values()], axis=1).fillna(0).mean(axis=1)
    dev = melange("dev")
    corr = pd.concat([S3.evaluer(x, m, "dev") for x, m in C.values()], axis=1, keys=list(C)).corr().round(2)
    res = {"dev": {"sharpe": ST.sharpe(dev), "t": ST.t_stat_journalier(dev)}, "correlations_dev": corr.to_dict()}
    print(json.dumps(res, indent=1, default=float), flush=True)
    if res["dev"]["sharpe"] >= 0.40:
        rb, rb2 = melange("B"), melange("B", 2.0)
        b = {"sharpe": ST.sharpe(rb), "sharpe_couts_x2": ST.sharpe(rb2), "t": ST.t_stat_journalier(rb),
             "deflated_sharpe": ST.deflated_sharpe(rb.to_numpy(), 0.25, 97)}
        b["passe"] = bool(b["sharpe"] > 0.30 and b["sharpe_couts_x2"] > 0)
        res["zone_B"] = b
        if b["passe"]:
            rc = melange("C")
            res["zone_C"] = {"sharpe": ST.sharpe(rc), "t": ST.t_stat_journalier(rc), "passe": bool(ST.sharpe(rc) > 0)}
    else:
        res["verdict"] = "mélange < 0,40 en dev : fin de la phase 6"
    (SORTIE / "phase6.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=float))
    print(json.dumps({k: v for k, v in res.items() if k not in ("dev", "correlations_dev")}, indent=1, default=float))


if __name__ == "__main__":
    main()
