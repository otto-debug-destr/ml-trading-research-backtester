"""Test des 2 candidats intraday de la recherche académique (protocole figé le 24/11/2026,
notes de recherche). Aucune heure optimisée : celles des papiers.

1. EURUSD sessions (Breedon & Ranaldo 2013) : vendre à 02:00 New York, racheter et passer acheteur à 08:00 NY,
   fermer à 16:00 NY (ouvertures des bougies 1 h ; vente au bid, achat à l'ask). Témoins négatifs USDJPY, AUDUSD.
   Témoin principal : mêmes jambes (vente 6 h + achat 8 h) à heures tirées au hasard chaque jour (1 000 tirages).
2. Gotobi USDJPY (Bessho et al. 2023) : jours 5/10/15/20/25/30 (dernier jour du mois si plus court ; week-end →
   vendredi précédent ; fériés japonais NON gérés), du mardi au vendredi ; achat à l'ouverture de la bougie
   18:00 GMT la veille, vente à l'ouverture de la bougie 00:00 GMT. Filtre « golden cross » exclu. Swap non compté.

Coûts : vrai bid/ask Dukascopy + commission 0,30 bp par côté (protocole ML). Données < 01/05/2026 seulement.
"""
import json
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy import stats as sst

from . import protocole as P
from . import stats as ST
from .donnees import charger_marche

SORTIE = Path(__file__).resolve().parents[1] / "resultats" / "candidats_academiques"
NY = ZoneInfo("America/New_York")
COMM = 0.30e-4            # par côté, fraction du notionnel
GRAINE = 20261126
N_ESSAIS = 27


def _matrices(d: pd.DataFrame):
    """Ouvertures bid / ask / milieu en matrice jour UTC × heure UTC (NaN si bougie absente ou inactive)."""
    x = d[d["active"]][["bo", "ao", "mo"]].copy()
    x["jour"] = x.index.normalize().tz_localize(None)
    x["h"] = x.index.hour
    jours = pd.bdate_range(x["jour"].min(), x["jour"].max())
    out = {}
    for c in ("bo", "ao", "mo"):
        m = x.pivot_table(index="jour", columns="h", values=c, aggfunc="first").reindex(index=jours, columns=range(24))
        out[c] = m.to_numpy()
    return jours, out


def _heure_utc(jours, hh):
    """Heure UTC de hh:00 New York pour chaque jour."""
    return np.array([pd.Timestamp.combine(j.date(), time(hh)).tz_localize(NY).tz_convert("UTC").hour for j in jours])


def _jambes(M, h_vente, h_achat, h_fin):
    """Rendement journalier : vente de h_vente à h_achat, puis achat de h_achat à h_fin (heures UTC par jour)."""
    i = np.arange(M["bo"].shape[0])
    v_in, v_out = M["bo"][i, h_vente], M["ao"][i, h_achat]
    a_in, a_out = M["ao"][i, h_achat], M["bo"][i, h_fin]
    r_v = (v_in - v_out) / M["mo"][i, h_vente] - 2 * COMM
    r_a = (a_out - a_in) / M["mo"][i, h_achat] - 2 * COMM
    return r_v, r_a


def _periode(jours, r, debut, fin):
    m = (jours >= pd.Timestamp(debut)) & (jours <= pd.Timestamp(fin))
    return pd.Series(np.nan_to_num(r[m]), index=jours[m])


def _resume(s: pd.Series):
    return {"sharpe": round(ST.sharpe(s), 3), "t": round(ST.t_stat_journalier(s), 2),
            "moyenne_bps_jour": round(float(s.mean() * 1e4), 3), "jours": int(len(s))}


PERIODES_1 = {"2005-2007": ("2005-01-01", "2007-12-31"), "2008-2014": ("2008-01-01", "2014-12-31"),
              "2015-2026/04 (verdict)": ("2015-01-01", "2026-04-30"), "2008-2026/04": ("2008-01-01", "2026-04-30")}


def candidat_sessions(n_tirages=1000):
    p = P.charger(verifier=False)["donnees"]["marches"]
    res = {}
    for nom in ("EURUSD", "USDJPY", "AUDUSD"):
        jours, M = _matrices(charger_marche(p[nom]["fichier"]))
        h2, h8, h16 = _heure_utc(jours, 2), _heure_utc(jours, 8), _heure_utc(jours, 16)
        r_v, r_a = _jambes(M, h2, h8, h16)
        r = np.where(np.isfinite(r_v) & np.isfinite(r_a), r_v + r_a, np.nan)
        bloc = {k: _resume(_periode(jours, r, *v)) for k, v in PERIODES_1.items()}
        bloc["jambe_vente_matin_2015_2026"] = _resume(_periode(jours, r_v, *PERIODES_1["2015-2026/04 (verdict)"]))
        bloc["jambe_achat_apres_midi_2015_2026"] = _resume(_periode(jours, r_a, *PERIODES_1["2015-2026/04 (verdict)"]))
        if nom == "EURUSD":
            d0, d1 = PERIODES_1["2015-2026/04 (verdict)"]
            s = _periode(jours, r, d0, d1)
            # témoin : vente 6 h et achat 8 h à heures UTC tirées au hasard chaque jour
            rng = np.random.default_rng(GRAINE)
            m = (jours >= pd.Timestamp(d0)) & (jours <= pd.Timestamp(d1))
            n = int(m.sum())
            idx = np.where(m)[0]
            sh = np.empty(n_tirages)
            for k in range(n_tirages):
                hv = rng.integers(0, 24 - 6, n)
                ha = rng.integers(0, 24 - 8, n)
                v = (M["bo"][idx, hv] - M["ao"][idx, hv + 6]) / M["mo"][idx, hv] - 2 * COMM
                a = (M["bo"][idx, ha + 8] - M["ao"][idx, ha]) / M["mo"][idx, ha] - 2 * COMM
                sh[k] = ST.sharpe(pd.Series(np.nan_to_num(v) + np.nan_to_num(a)))
            bloc["temoin_heures_hasard"] = {"pct_battus": round(float((ST.sharpe(s) > sh).mean() * 100), 1),
                                            "sharpe_median_hasard": round(float(np.median(sh)), 3)}
            c = pd.Series(M["mo"][:, 0], index=jours).dropna()
            bh = np.log(c).diff().reindex(s.index).fillna(0)
            bloc["achat_conservation_EURUSD"] = _resume(bh)
            bloc["deflated_sharpe_N27"] = round(ST.deflated_sharpe(s.to_numpy(), 0.25, N_ESSAIS), 3)
            st = s.to_numpy()
            bloc["criteres"] = {
                "sharpe_net_2015_2026_pos": bloc["2015-2026/04 (verdict)"]["sharpe"] > 0,
                "t_2008_2026_ge_2": bloc["2008-2026/04"]["t"] >= 2,
                "bat_95pct_hasard": bloc["temoin_heures_hasard"]["pct_battus"] >= 95,
                "bat_achat_conservation": bloc["2015-2026/04 (verdict)"]["sharpe"] > bloc["achat_conservation_EURUSD"]["sharpe"],
            }
            bloc["passe"] = all(bloc["criteres"].values())
        res[nom] = bloc
    res["temoins_negatifs_perdent"] = all(res[k]["2015-2026/04 (verdict)"]["sharpe"] <= 0 for k in ("USDJPY", "AUDUSD"))
    return res


def jours_gotobi(debut, fin):
    out = []
    for mois in pd.period_range(debut, fin, freq="M"):
        dern = mois.days_in_month
        for j in (5, 10, 15, 20, 25, 30):
            d = pd.Timestamp(mois.year, mois.month, min(j, dern))
            while d.weekday() >= 5:
                d -= pd.Timedelta(days=1)
            out.append(d)
    return pd.DatetimeIndex(sorted(set(out)))


def candidat_gotobi():
    p = P.charger(verifier=False)["donnees"]["marches"]
    jours, M = _matrices(charger_marche(p["USDJPY"]["fichier"]))
    pos = {j: k for k, j in enumerate(jours)}
    lignes = []
    for k, j in enumerate(jours):
        if j.weekday() == 0 or k == 0:          # lundi : l'entrée tomberait le dimanche
            continue
        veille = jours[k - 1]
        if (j - veille).days != 1:
            continue
        e, x = M["ao"][k - 1, 18], M["bo"][k, 0]
        if not (np.isfinite(e) and np.isfinite(x)):
            continue
        lignes.append({"jour": j, "r": (x - e) / M["mo"][k - 1, 18] - 2 * COMM})
    t = pd.DataFrame(lignes).set_index("jour")
    g = jours_gotobi(t.index.min(), t.index.max())
    t["gotobi"] = t.index.isin(g)
    res = {}
    for nom, (d0, d1) in {"2005-2017": ("2005-01-01", "2017-12-31"), "2018-2020 (papier)": ("2018-01-01", "2020-12-31"),
                          "2021-2026/04 (nouveau)": ("2021-01-01", "2026-04-30"),
                          "2005-2026/04": ("2005-01-01", "2026-04-30")}.items():
        tt = t[(t.index >= d0) & (t.index <= d1)]
        go, ng = tt[tt.gotobi]["r"], tt[~tt.gotobi]["r"]
        jb = pd.bdate_range(d0, min(pd.Timestamp(d1), t.index.max()))
        s = go.reindex(jb, fill_value=0.0)
        res[nom] = {"trades_gotobi": int(len(go)), "moyenne_bps_gotobi": round(float(go.mean() * 1e4), 3),
                    "t_gotobi": round(float(go.mean() / go.std(ddof=1) * np.sqrt(len(go))), 2),
                    "gagnants_gotobi": round(float((go > 0).mean()), 3),
                    "moyenne_bps_autres_jours": round(float(ng.mean() * 1e4), 3),
                    "t_ecart_gotobi_vs_autres": round(float(sst.ttest_ind(go, ng, equal_var=False).statistic), 2),
                    "sharpe_journalier": round(ST.sharpe(s), 3)}
    tout = res["2005-2026/04"]
    res["deflated_sharpe_N27"] = round(ST.deflated_sharpe(
        t[t.gotobi]["r"].reindex(pd.bdate_range("2005-01-01", t.index.max()), fill_value=0.0).to_numpy(), 0.25, N_ESSAIS), 3)
    res["criteres"] = {"sharpe_pos_et_t_ge_2_2005_2026": tout["sharpe_journalier"] > 0 and tout["t_gotobi"] >= 2,
                       "net_pos_2021_2026": res["2021-2026/04 (nouveau)"]["moyenne_bps_gotobi"] > 0,
                       "gotobi_bat_autres_jours": tout["t_ecart_gotobi_vs_autres"] >= 2}
    res["passe"] = all(res["criteres"].values())
    return res


def main():
    SORTIE.mkdir(parents=True, exist_ok=True)
    r = {"EURUSD_sessions": candidat_sessions(), "Gotobi_USDJPY": candidat_gotobi()}
    (SORTIE / "resultats.json").write_text(json.dumps(r, indent=2, ensure_ascii=False, default=str))
    print(json.dumps(r, indent=1, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
