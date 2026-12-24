"""Test du pouvoir des zones (v2, build_zones du correctif) contre des niveaux témoins tirés au hasard.

Règles fixées AVANT le lancement (12/11/2026) :
- Candidat : zone de poids >= 3 calculée à la clôture d'une M15 j, dont le bord le plus proche est à >= 0,5 ATR
  de la clôture (le prix doit VENIR vers la zone). Résistance si la zone est au-dessus, support si en dessous.
- Contact : première M5 dans les 48 suivantes (4 h) qui touche le bord proche. Un seul événement par zone et par jour.
- Issue (48 M5 après le contact, clôtures M5) : REBOND si clôture à >= 1 ATR du bord proche, du côté d'arrivée ;
  CASSURE si clôture à >= 1 ATR au-delà du bord opposé. Le premier atteint gagne ; sinon « indécis ».
- Témoin : pour chaque candidat réel, même largeur décalée de ±U(0,5 ; 2) ATR, sans chevaucher une vraie zone,
  mêmes règles. Graine fixe.
- Verdict : taux de rebond (rebonds / (rebonds + cassures)) zones - témoins >= +5 points ET IC 95 % > 0
  (bootstrap par jour, 2 000 tirages).
- Période : 2019-01-01 -> 2026-04-30 (mai-oct. 2026 verrouillés).
Usage : .venv/bin/python -m xau.test_zones"""
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

from bt import donnees
from bt.lanceur import charger_strategie

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / "resultats/xau_test_zones.md"
HORIZON, DIST_MIN, SEUIL = 48, 0.5, 1.0
DEBUT, FIN = "2018-12-10", "2026-05-01"


def issue(cl, hi_arr, lo_arr, k0, n, lo, hi, cote, A):
    """cote = +1 résistance (prix sous la zone), -1 support. Retourne (contact, issue)."""
    fin = min(n, k0 + HORIZON)
    if cote == 1:
        t = np.nonzero(hi_arr[k0:fin] >= lo)[0]
    else:
        t = np.nonzero(lo_arr[k0:fin] <= hi)[0]
    if len(t) == 0:
        return None, None
    k = k0 + int(t[0])
    c = cl[k:min(n, k + HORIZON)]
    if cote == 1:
        reb = np.nonzero(c <= lo - SEUIL * A)[0]
        cas = np.nonzero(c >= hi + SEUIL * A)[0]
    else:
        reb = np.nonzero(c >= hi + SEUIL * A)[0]
        cas = np.nonzero(c <= lo - SEUIL * A)[0]
    r = reb[0] if len(reb) else np.inf
    b = cas[0] if len(cas) else np.inf
    if r == b == np.inf:
        return k, "indécis"
    return k, "rebond" if r < b else "cassure"


def main():
    S, _ = charger_strategie(RACINE / "strategies/xau_intraday_v2_broker.py")
    d = donnees.charger("Or", "5m", DEBUT, FIN).reset_index(drop=True)
    s = S()
    s.preparer(d)
    x, zones = s.x, s.zones
    tm5 = d.t.values
    cl, hh, ll = d.close.to_numpy(), d.high.to_numpy(), d.low.to_numpy()
    n = len(d)
    tf = x.m15.tf.values
    rng = np.random.default_rng(42)
    lignes, vus = [], {"zone": set(), "témoin": set()}
    debut_test = np.datetime64("2019-01-01")
    for j in range(len(tf)):
        zs = zones[j]
        if not zs or tf[j] < debut_test:
            continue
        A, c = x.A15[j], x.c15[j]
        if not np.isfinite(A) or A <= 0:
            continue
        k0 = int(np.searchsorted(tm5, tf[j]))   # première M5 qui commence après la clôture de j
        jour = str(tf[j])[:10]
        for z in zs:
            lo, hi, w = z
            for genre in ("zone", "témoin"):
                if genre == "zone":
                    zl, zh = lo, hi
                else:
                    for _ in range(10):
                        dlt = rng.uniform(0.5, 2.0) * A * rng.choice([-1, 1])
                        zl, zh = lo + dlt, hi + dlt
                        if not any(zl <= b[1] and zh >= b[0] for b in zs):
                            break
                    else:
                        continue
                if zl - c >= DIST_MIN * A:
                    cote = 1
                elif c - zh >= DIST_MIN * A:
                    cote = -1
                else:
                    continue
                cle = (round((zl + zh) / 2, 0), jour)
                if cle in vus[genre]:
                    continue
                k, res = issue(cl, hh, ll, k0, n, zl, zh, cote, A)
                if k is None:
                    continue
                vus[genre].add(cle)
                h = pd.Timestamp(tm5[k]).hour
                lignes.append({"genre": genre, "jour": jour, "an": int(jour[:4]), "poids": w, "cote": cote,
                               "largeur_atr": (zh - zl) / A, "issue": res,
                               "session": "Asie" if h < 7 else ("Londres" if h < 13 else ("New York" if h < 20 else "soir"))})
    ev = pd.DataFrame(lignes)
    ev.to_csv(SORTIE.with_suffix(".evenements.csv"), index=False)

    def taux(e):
        dec = e[e.issue != "indécis"]
        return (dec.issue == "rebond").mean() * 100 if len(dec) else np.nan, len(dec)

    def ecart_ic(e, n_boot=2000):
        jours = e.jour.unique()
        par = {g: e[e.genre == g] for g in ("zone", "témoin")}
        agg = {}
        for g, x_ in par.items():
            dec = x_[x_.issue != "indécis"]
            t = dec.groupby("jour").issue.agg(reb=lambda v: (v == "rebond").sum(), tot="size")
            agg[g] = t.reindex(jours).fillna(0).to_numpy()
        r = np.random.default_rng(0)
        diffs = []
        for _ in range(n_boot):
            idx = r.integers(0, len(jours), len(jours))
            a, b = agg["zone"][idx].sum(0), agg["témoin"][idx].sum(0)
            diffs.append((a[0] / a[1] - b[0] / b[1]) * 100)
        return np.percentile(diffs, 2.5), np.percentile(diffs, 97.5)

    def ligne(nom, e):
        tz, nz = taux(e[e.genre == "zone"])
        tt, nt = taux(e[e.genre == "témoin"])
        bas, haut = ecart_ic(e)
        return f"| {nom} | {tz:.1f} % ({nz}) | {tt:.1f} % ({nt}) | {tz - tt:+.1f} | {bas:+.1f} à {haut:+.1f} |"

    tete = ["| Coupe | Rebond zones (n) | Rebond témoins (n) | Écart (pts) | IC 95 % |", "|---|---|---|---|---|"]
    tz, _ = taux(ev[ev.genre == "zone"])
    tt, _ = taux(ev[ev.genre == "témoin"])
    bas, haut = ecart_ic(ev)
    passe = (tz - tt) >= 5 and bas > 0
    out = [f"# Test des zones v2 contre des niveaux au hasard — 2019 → avril 2026", "",
           __doc__.split("Usage")[0].strip(), "",
           f"## Verdict : {'✅ les zones ont un pouvoir mesurable' if passe else '❌ les zones ne font pas mieux que le hasard (seuil : +5 pts et IC > 0)'}",
           "", *tete, ligne("Toutes", ev)]
    for p_ in sorted(ev.poids.unique()):
        if (ev.poids == p_).sum() >= 200:
            out.append(ligne(f"Poids {p_}", ev[ev.poids == p_]))
    big = ev[ev.poids >= 5]
    if len(big) >= 200:
        out.append(ligne("Poids >= 5", big))
    for c_, nom in ((1, "Résistances (prix vient d'en dessous)"), (-1, "Supports (prix vient d'au-dessus)")):
        out.append(ligne(nom, ev[ev.cote == c_]))
    for se in ("Londres", "New York", "Asie", "soir"):
        if (ev.session == se).sum() >= 200:
            out.append(ligne(f"Session {se}", ev[ev.session == se]))
    out.append(ligne("2019-2024", ev[ev.an <= 2024]))
    out.append(ligne("2025-2026", ev[ev.an >= 2025]))
    ind = ev.groupby("genre").issue.apply(lambda v: (v == "indécis").mean() * 100)
    out += ["", f"Indécis (ni rebond ni cassure en 4 h) : zones {ind.get('zone', 0):.0f} %, témoins {ind.get('témoin', 0):.0f} %.",
            f"Largeur moyenne des zones : {ev[ev.genre == 'zone'].largeur_atr.mean():.2f} ATR (témoins identiques par construction)."]
    SORTIE.write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
