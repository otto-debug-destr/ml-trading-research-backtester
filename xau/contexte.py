"""Préparation multi-unités pour l'algo XAUUSD intraday (spec du 12/11/2026).

Tout est calculé à partir des bougies 5 min. Une bougie M15 ou H1 n'est utilisable par une bougie M5
qu'une fois CLÔTURÉE (heure de clôture <= heure de clôture de la bougie M5). Les heures sont en UTC.
"""
from zoneinfo import ZoneInfo

import holidays
import numpy as np
import pandas as pd

from bt.donnees import RACINE

NY = ZoneInfo("America/New_York")


# ----------------------------------------------------------------- outils
def agreger(d, regle):
    """M5 -> unité supérieure. Retourne le DataFrame agrégé (t = ouverture, tf = clôture)."""
    cle = d.t.dt.floor(regle)
    g = d.groupby(cle, sort=True)
    a = pd.DataFrame({"open": g.open.first(), "high": g.high.max(), "low": g.low.min(),
                      "close": g.close.last()})
    a.index.name = "t"
    a = a.reset_index()
    a["tf"] = a.t + pd.Timedelta(regle)
    return a


def atr_rma(a, n=14):
    pc = a.close.shift()
    tr = pd.concat([a.high - a.low, (a.high - pc).abs(), (a.low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def index_cloture(tf_sup, tc_m5):
    """Pour chaque bougie M5 (clôture tc), indice de la dernière bougie supérieure clôturée (-1 si aucune)."""
    return np.searchsorted(tf_sup.values, tc_m5.values, side="right") - 1


def structure_h1(h1, fenetre=20, cote=2):
    """+1 haussière, -1 baissière, 0 range, sur les `fenetre` dernières H1 clôturées.
    Swing = plus haut (bas) dépassant `cote` bougies de chaque côté ; confirmé `cote` bougies plus tard."""
    hi, lo = h1.high.to_numpy(), h1.low.to_numpy()
    n = len(h1)
    out = np.zeros(n, dtype=int)
    for j in range(n):
        a = max(0, j - fenetre + 1)
        sh, sl = [], []
        for k in range(a + cote, j - cote + 1):
            if hi[k] > hi[k - cote:k].max() and hi[k] > hi[k + 1:k + cote + 1].max():
                sh.append(hi[k])
            if lo[k] < lo[k - cote:k].min() and lo[k] < lo[k + 1:k + cote + 1].min():
                sl.append(lo[k])
        if len(sh) >= 2 and len(sl) >= 2:
            if sh[-1] > sh[-2] and sl[-1] > sl[-2]:
                out[j] = 1
            elif sh[-1] < sh[-2] and sl[-1] < sl[-2]:
                out[j] = -1
    return out


def heures_news():
    """CPI et NFP 8 h 30 New York, FOMC 14 h 00 New York -> UTC (naïf). Seules news disponibles."""
    out = []
    for f, h, m in [("news/cpi_dates.csv", 8, 30), ("news/nfp_dates.csv", 8, 30),
                    ("fomc/fomc_programmees.csv", 14, 0)]:
        for s in pd.read_csv(RACINE / f, comment="#").iloc[:, 0]:
            loc = pd.Timestamp(s).replace(hour=h, minute=m).tz_localize(NY)
            out.append(loc.tz_convert("UTC").tz_localize(None))
    return pd.DatetimeIndex(sorted(set(out)))


def fusionner(niveaux, tol):
    """niveaux : liste (prix, poids, étiquette). Zones = niveaux à moins de tol les uns des autres.
    Retourne une liste [bas, haut, poids, étiquettes]."""
    zones = []
    for p, w, e in sorted(niveaux):
        if zones and p - zones[-1][1] <= tol:
            z = zones[-1]
            z[1] = max(z[1], p)
            z[2] += w
            z[3] = z[3] + "+" + e
        else:
            zones.append([p, p, w, e])
    return zones


# ----------------------------------------------------------------- préparation
class Contexte:
    """Tous les tableaux utiles à la stratégie, calculés une fois."""

    def __init__(self, d, nb_ronds=3, pas_rond=25.0, swings_gardes=6, impulsions_gardees=6, zones=True):
        self.d = d
        t = d.t
        self.tc = (t + pd.Timedelta("5min"))
        tc = self.tc
        self.minute = (tc.dt.hour * 60 + tc.dt.minute).to_numpy()
        self.jour_semaine = tc.dt.day_of_week.to_numpy()
        self.date_utc = tc.dt.normalize()
        self.jour_trading = (t + pd.Timedelta(hours=2)).dt.normalize()   # journée 22:00 -> 22:00
        self.spread_usd = (2 * d.demi_spread * d.close).to_numpy()
        self.semaine = (tc.dt.isocalendar().year.astype(int) * 100 + tc.dt.isocalendar().week.astype(int)).to_numpy()

        # Jours fériés US et Royaume-Uni (Angleterre)
        ans = range(t.dt.year.min(), t.dt.year.max() + 1)
        feries = set(holidays.US(years=ans)) | set(holidays.UK(subdiv="ENG", years=ans))
        self.ferie = np.array([x.date() in feries for x in self.date_utc])

        # --- M15
        m15 = agreger(d, "15min")
        m15["A"] = atr_rma(m15, 14)
        s = pd.Series(m15.A.values, index=m15.tf)
        m15["A_moy5j"] = s.rolling("5D").mean().values
        m15["rel"] = m15.A / m15.A_moy5j
        m15["jour_trading"] = (m15.t + pd.Timedelta(hours=2)).dt.normalize()
        self.m15 = m15
        self.j15 = index_cloture(m15.tf, tc)
        self.cloture15 = np.zeros(len(d), dtype=bool)
        ok = self.j15 >= 0
        self.cloture15[ok] = (m15.tf.values[self.j15[ok]] == tc.values[ok])
        self.o15, self.h15, self.l15, self.c15 = (m15[k].to_numpy() for k in ["open", "high", "low", "close"])
        self.A15, self.rel15 = m15.A.to_numpy(), m15.rel.to_numpy()

        # --- H1 : structure
        h1 = agreger(d, "1h")
        h1["structure"] = structure_h1(h1)
        j1 = index_cloture(h1.tf, tc)
        self.structure = np.where(j1 >= 0, h1.structure.to_numpy()[np.maximum(j1, 0)], 0)

        # --- VWAP de session depuis 00:00 UTC (pas de volume chez Dukascopy : moyenne temporelle du prix typique)
        typ = (d.high + d.low + d.close) / 3
        cle_date = t.dt.normalize()
        self.vwap = (typ.groupby(cle_date).cumsum() / typ.groupby(cle_date).cumcount().add(1)).to_numpy()

        # --- News
        self.news = heures_news()
        self.news = self.news[(self.news >= t.min() - pd.Timedelta("1D")) & (self.news <= t.max() + pd.Timedelta("1D"))]

        # --- Zones par bougie M15 clôturée
        self.zones15 = self._zones(m15, nb_ronds, pas_rond, swings_gardes, impulsions_gardees) if zones else None

    # .............................................................
    def _zones(self, m15, nb_ronds, pas_rond, swings_gardes, impulsions_gardees):
        n = len(m15)
        o, h, l, c, A = self.o15, self.h15, self.l15, self.c15, self.A15
        jt = m15.jour_trading.to_numpy()
        tt = m15.t.to_numpy()
        heure = (m15.t.dt.hour * 60 + m15.t.dt.minute).to_numpy()
        date_utc = m15.t.dt.normalize().to_numpy()

        # Veille (journée de trading précédente) : PDH, PDL, clôture
        jours = pd.Series(jt).drop_duplicates().to_numpy()
        agg = pd.DataFrame({"jt": jt, "h": h, "l": l, "c": c}).groupby("jt").agg(h=("h", "max"), l=("l", "min"),
                                                                              c=("c", "last"))
        veille = {jours[k]: agg.loc[jours[k - 1]] for k in range(1, len(jours))}

        # Bougies de news : la M15 qui contient l'heure de la news
        news15 = set(pd.DatetimeIndex(self.news).floor("15min").to_numpy())

        zones = [None] * n
        swings = []          # (indice, prix)
        impulsions = []      # (indice, jour_trading, prix)
        niveaux_news = []    # (jour_trading, prix)
        asie = {}            # date -> [haut, bas] (00:00-07:00)
        londres = {}         # date -> [haut, bas] (07:00-12:00)
        for j in range(n):
            # swings fractals 3/3 : la bougie j-3 est confirmée à la clôture de j
            k = j - 3
            if k >= 3:
                if h[k] > h[k - 3:k].max() and h[k] > h[k + 1:j + 1].max():
                    swings.append((k, h[k]))
                if l[k] < l[k - 3:k].min() and l[k] < l[k + 1:j + 1].min():
                    swings.append((k, l[k]))
            # origine d'impulsion : corps > 2 x ATR (ATR de la bougie précédente)
            if j >= 1 and abs(c[j] - o[j]) > 2 * A[j - 1]:
                impulsions.append((j, jt[j], o[j]))
            if tt[j] in news15:
                niveaux_news += [(jt[j], h[j]), (jt[j], l[j])]
            du = date_utc[j]
            if heure[j] < 7 * 60:
                x = asie.setdefault(du, [-np.inf, np.inf])
                x[0], x[1] = max(x[0], h[j]), min(x[1], l[j])
            elif heure[j] < 12 * 60:
                x = londres.setdefault(du, [-np.inf, np.inf])
                x[0], x[1] = max(x[0], h[j]), min(x[1], l[j])

            if np.isnan(A[j]):
                continue
            niv = []
            v = veille.get(jt[j])
            if v is not None:
                niv += [(v.h, 3, "PDH"), (v.l, 3, "PDL"), ((v.h + v.l + v.c) / 3, 1, "pivot")]
            fin = heure[j] + 15  # minute de clôture de la bougie j
            if du in asie and fin >= 7 * 60:
                niv += [(asie[du][0], 2, "AsieH"), (asie[du][1], 2, "AsieB")]
            if du in londres and fin >= 12 * 60:
                niv += [(londres[du][0], 2, "LonH"), (londres[du][1], 2, "LonB")]
            niv += [(p, 1, "swing") for _, p in swings[-swings_gardes:]]
            base = np.floor(c[j] / pas_rond) * pas_rond
            niv += [(base + pas_rond * q, 2, "rond") for q in range(-nb_ronds + 1, nb_ronds + 1)]
            limite = jt[j] - np.timedelta64(1, "D")
            while impulsions and impulsions[0][1] < limite:   # hors fenêtre pour toujours (jt croissant)
                impulsions.pop(0)
            while niveaux_news and niveaux_news[0][0] < jt[j]:
                niveaux_news.pop(0)
            if len(swings) > 50:
                del swings[:-50]
            recentes = [p for (ii, jj, p) in impulsions if jj >= limite]
            niv += [(p, 2, "impulsion") for p in recentes[-impulsions_gardees:]]
            niv += [(p, 3, "news") for (jj, p) in niveaux_news if jj == jt[j]]

            tol = max(3.0, 0.3 * A[j])
            zs = fusionner(niv, tol)
            # Pénalité : zone traversée plus de 3 fois dans la journée -> -1 point
            debut = j
            while debut > 0 and jt[debut - 1] == jt[j]:
                debut -= 1
            hh, ll = h[debut:j + 1], l[debut:j + 1]
            gardees = []
            for z in zs:
                trav = int(((ll < z[0]) & (hh > z[1])).sum())
                w = z[2] - (1 if trav > 3 else 0)
                if w >= 3:
                    gardees.append((z[0], z[1], w, z[3]))
            zones[j] = gardees
        return zones
