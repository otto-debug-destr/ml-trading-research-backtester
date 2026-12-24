"""Phase 4 : effets de calendrier et d'annonce (protocole docs/calendrier_phase4_protocole.md, figé avant résultat).
Usage : python -m mlintra.calendrier_phase4
"""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import ml_momentum2 as M2
from . import protocole as P
from . import stats as ST
from .contexte import DECALAGES, annonces

RACINE = Path(__file__).resolve().parents[1]
DONNEES = Path.home() / "projets" / "algo-donnees"
SORTIE = RACINE / "resultats" / "calendrier_phase4"
DOC = RACINE / "docs" / "calendrier_phase4_protocole.md"
N_ESSAIS = 92
INDICES = {"SP500": ("^GSPC", "USD", 1.008), "Nasdaq100": ("^NDX", "USD", 0.458),
           "DAX": ("^GDAXI", "EUR", 1.081 * 1.094), "Nikkei": ("^N225", "JPY", 1.278 * 2.453)}
PERIODES = {"dev": ("2005-01-01", "2016-12-31"), "B": ("2017-01-01", "2021-12-31"), "C": ("2022-01-01", "2026-04-30")}


def _verifier():
    attendu = (RACINE / "docs" / "calendrier_phase4_protocole.sha256").read_text().split()[0]
    if hashlib.sha256(DOC.read_bytes()).hexdigest() != attendu:
        raise P.ProtocoleModifie("protocole phase 4 modifié après gel")


def cloture(tick):
    d = pd.read_csv(DONNEES / f"{tick}_2004-01-01_2026-11-01.csv", usecols=["Date", "Close"])
    d["Date"] = pd.to_datetime(d["Date"])
    d = d[d["Date"] < "2026-05-01"].dropna()
    return d.set_index("Date")["Close"].astype(float)


def taux(devise, index):
    nom, dec = {"USD": ("DFF", DECALAGES["DFF"]), "EUR": ("ECBDFR", DECALAGES["ECBDFR"]),
                "JPY": ("IRSTCI01JPM156N", "mensuel")}[devise]
    s = M2._taux_quotidien(nom, dec)["v"]
    s.index = s.index.tz_localize(None).normalize()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    # valeur connue strictement avant la clôture du jour : disponible au plus tard le jour même à 00:00
    return s.reindex(s.index.union(index)).ffill().reindex(index)


def rendements(nom, jours_tenus) -> pd.Series:
    """P&L journalier marqué au marché : jours_tenus = dates t où l'on détient de la clôture t-1 à la clôture t."""
    tick, dev, spr_bps = INDICES[nom]
    c = cloture(tick)
    marge = M2.swaps_annuels()[nom]["marge"]
    r = taux(dev, c.index).fillna(0)
    pos = pd.Series(c.index.isin(jours_tenus), index=c.index).astype(float)
    nuits = pd.Series(c.index, index=c.index).diff().dt.days.fillna(1)
    ret = pos * (c.pct_change().fillna(0) - nuits * (r + marge) / 365)
    entree = (pos.shift(-1).fillna(0) > pos).astype(float)          # achat à la clôture de la veille
    sortie = (pos.shift(1).fillna(0) > pos).astype(float)           # vente à la clôture du dernier jour tenu
    sortie = sortie.shift(-1).fillna(0)                               # le jour de la sortie est le dernier jour tenu
    cout = (entree + sortie) * 0.5 * spr_bps / 1e4
    return ret - cout


def jours_tom(c: pd.Series) -> pd.DatetimeIndex:
    j = pd.Series(c.index, index=c.index)
    m = j.dt.to_period("M")
    rang_fin = j.groupby(m).rank(ascending=False)     # 1 = dernier jour du mois
    rang_deb = j.groupby(m).rank(ascending=True)      # 1 = premier jour
    return c.index[(rang_fin == 1) | (rang_deb <= 3)]


def strategies():
    a = annonces()
    fomc = pd.DatetimeIndex(pd.to_datetime(a.loc[a["type"] == "FOMC", "jour"]))
    tous = pd.DatetimeIndex(pd.to_datetime(a["jour"].unique()))
    out = {}
    e1 = [rendements(n, jours_tom(cloture(INDICES[n][0]))) for n in INDICES]
    out["E1_tournant_du_mois"] = pd.concat(e1, axis=1).mean(axis=1, skipna=True)
    out["E2_FOMC"] = rendements("SP500", fomc)
    out["E3_jours_annonce"] = rendements("SP500", tous)
    return out


def coupe(r, periode, mult=1.0):
    deb, fin = PERIODES[periode]
    r = r[(r.index >= deb) & (r.index <= fin)]
    return r.reindex(pd.bdate_range(deb, min(pd.Timestamp(fin), r.index.max())), fill_value=0.0)


def main():
    _verifier()
    SORTIE.mkdir(parents=True, exist_ok=True)
    S = strategies()
    res = {"dev": {}}
    for k, r in S.items():
        x = coupe(r, "dev")
        res["dev"][k] = {"sharpe": ST.sharpe(x), "t": ST.t_stat_journalier(x), "rend_an_%": float(x.mean() * 252 * 100),
                         "jours_investis": int((x != 0).sum())}
    print(json.dumps(res["dev"], indent=1, default=float), flush=True)
    ok = {k: v for k, v in res["dev"].items() if v["sharpe"] >= 0.40 and v["t"] >= 2}
    if not ok:
        res["verdict"] = "aucun effet ≥ 0,40 et t ≥ 2 en dev : fin de la phase 4"
    else:
        k = max(ok, key=lambda z: ok[z]["sharpe"])
        # coûts × 2 : on recalcule en doublant spread et marge via une copie des paramètres
        sauve = dict(INDICES)
        rb = coupe(S[k], "B")
        for n, (tk, dv, sp) in sauve.items():
            INDICES[n] = (tk, dv, 2 * sp)
        vrai = M2.swaps_annuels
        M2.swaps_annuels = lambda: {m: {**v, "marge": 2 * v["marge"]} for m, v in vrai().items()}
        rb2 = coupe(strategies()[k], "B")
        M2.swaps_annuels = vrai
        INDICES.update(sauve)
        b = {"candidat": k, "sharpe": ST.sharpe(rb), "sharpe_couts_x2": ST.sharpe(rb2), "t": ST.t_stat_journalier(rb),
             "deflated_sharpe": ST.deflated_sharpe(rb.to_numpy(), 0.25, N_ESSAIS)}
        b["passe"] = bool(b["sharpe"] > 0.30 and b["sharpe_couts_x2"] > 0)
        res["zone_B"] = b
        if b["passe"]:
            rc = coupe(S[k], "C")
            res["zone_C"] = {"sharpe": ST.sharpe(rc), "t": ST.t_stat_journalier(rc), "passe": bool(ST.sharpe(rc) > 0)}
        res["verdict"] = "voir zones"
    (SORTIE / "phase4.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=float))
    print(json.dumps({k: v for k, v in res.items() if k != "dev"}, indent=1, ensure_ascii=False, default=float))


if __name__ == "__main__":
    main()
