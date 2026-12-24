"""Examen final F0 sur la fenêtre scellée mai-oct. 2026 (protocole docs/examen_F0_protocole.md). Joué une seule fois."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import futures_larges_phase7 as F7
from . import protocole as P
from . import stats as ST
from .contexte import DECALAGES

RACINE = Path(__file__).resolve().parents[1]
EX = Path.home() / "projets" / "algo-donnees" / "examen_F0_2026"
SORTIE = RACINE / "resultats" / "examen_F0"
DEB, FIN = "2026-05-01", "2026-10-31"


def _taux(nom, dec):
    s = pd.read_csv(EX / f"{nom}.csv")
    s.columns = ["date", "v"]
    s["v"] = pd.to_numeric(s["v"], errors="coerce") / 100
    s = s.dropna()
    s["date"] = pd.to_datetime(s["date"])
    dispo = s["date"] + pd.offsets.MonthEnd(0) + pd.offsets.MonthBegin(2) if dec == "mensuel" else s["date"] + pd.offsets.BDay(dec)
    out = pd.Series(s["v"].to_numpy(), index=pd.DatetimeIndex(dispo))
    return out[~out.index.duplicated(keep="last")].sort_index()


def main():
    for doc in ("examen_F0_protocole", "futures_larges_phase7_protocole"):
        if hashlib.sha256((RACINE / "docs" / f"{doc}.md").read_bytes()).hexdigest() != (RACINE / "docs" / f"{doc}.sha256").read_text().split()[0]:
            raise P.ProtocoleModifie(doc)
    SORTIE.mkdir(parents=True, exist_ok=True)
    if (SORTIE / "examen.json").exists():
        raise RuntimeError("examen déjà joué : interdit de le rejouer")
    F7.D = EX
    F7.PERIODES["D"] = (DEB, FIN)
    t = F7.trades()
    R = {"USD": _taux("DFF", DECALAGES["DFF"]), "EUR": _taux("ECBDFR", DECALAGES["ECBDFR"]),
         "JPY": _taux("IRSTCI01JPM156N", "mensuel"), "AUD": _taux("IRSTCI01AUM156N", "mensuel")}
    j = pd.DatetimeIndex(pd.to_datetime(t["jour"]))

    def tx(k):
        s = R[k]; i = np.searchsorted(s.index.values, j.values, side="right") - 1
        return np.where(i >= 0, s.to_numpy()[np.clip(i, 0, None)], 0.0)
    u, e, jp, au = tx("USD"), tx("EUR"), tx("JPY"), tx("AUD")
    port = np.select([t["classe"].isin(["metaux", "indices"]).to_numpy(), (t["marche"] == "6E").to_numpy(),
                      (t["marche"] == "6J").to_numpy(), (t["marche"] == "6A").to_numpy()], [-u, e - u, jp - u, au - u], 0.0)
    t["port"] = port * (pd.to_datetime(t["t_sortie"]) - pd.to_datetime(t["t_entree"])).dt.days.to_numpy() / 365
    x = F7.regles(t)["F0"]
    xc = x.copy()
    xc["pnl_net_frac"] = xc["pnl_net_frac"] + xc["sens"] * xc["port"]
    r, rc, r2 = F7.pnl(x, "D"), F7.pnl(xc, "D"), F7.pnl(x, "D", 2.0)
    fen = x[(pd.to_datetime(x["jour"]) >= "2026-04-01") & (pd.to_datetime(x["jour"]) <= "2026-09-30")]
    res = {
        "controle_dev_memes_donnees": round(ST.sharpe(F7.pnl(x, "dev")), 3),
        "pnl_net_cumule_%": float(r.sum() * 100), "pnl_corrige_portage_%": float(rc.sum() * 100),
        "pnl_couts_x2_%": float(r2.sum() * 100), "sharpe_annualise": ST.sharpe(r), "sharpe_corrige": ST.sharpe(rc),
        "pnl_par_mois_%": {str(k): round(v * 100, 2) for k, v in r.groupby(r.index.to_period("M")).sum().items()},
        "pnl_par_classe_%": {c: round(float(F7.pnl(x[x["classe"] == c].reset_index(drop=True), "D").sum() * 100), 2)
                             for c in sorted(x["classe"].unique())},
        "trades": int(len(fen)), "positions_achat_%": float((fen["sens"] > 0).mean() * 100),
    }
    res["passe"] = bool(res["pnl_net_cumule_%"] > 0 and res["pnl_corrige_portage_%"] > 0)
    (SORTIE / "examen.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=float))
    print(json.dumps(res, indent=1, ensure_ascii=False, default=float))


if __name__ == "__main__":
    main()
