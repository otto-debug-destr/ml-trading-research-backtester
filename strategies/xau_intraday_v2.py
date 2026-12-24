"""Algo XAUUSD intraday — v2 (correctif_v2.py du 12/11/2026), règles seules, sans IA.
Remplacé par le correctif : zones, cibles, retest, sweep, sessions, tendance (VWAP seul), filtres.
Inchangé (spec v1) : setup 3 (sauf compression 2,0 A), régime de volatilité, news, gestion du trade
(BE, partielle, trailing, stops temporels, clôtures forcées), coupe-circuits, coûts."""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

from xau.contexte import Contexte
from xau import v2

_spec = importlib.util.spec_from_file_location("xau_v1", Path(__file__).with_name("xau_intraday_regles.py"))
v1 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v1)

CHAUFFE = pd.Timedelta(days=21)


class XauIntradayV2(v1.XauIntradayRegles):
    """XAUUSD 5 min, v2 : zones élargies (swings x10, ronds à 10 $, impulsions 1,5 ATR), retest assoupli avec rejet
    M5 ou M15, sweep confirmé au-delà de l'extrême opposé, TP plafonné à 3 R (repli 2 R), sessions 09-17 UTC,
    tendance = VWAP seul. Règles seules, sans veto IA."""
    nom = "XAUUSD intraday - règles seules (spec 12/11)"   # même idée -> compté comme 2e version
    unite = "5m"
    marches = ["Or"]
    debut = "2025-04-10"
    fin = "2026-05-01"

    def preparer(self, d):
        d["demi_spread"] = d.demi_spread * self.facteur_spread
        self.x = Contexte(d, zones=False)
        x = self.x
        rel = np.where(x.j15 >= 0, x.rel15[np.maximum(x.j15, 0)], np.nan)
        glis = np.where(rel > v1.REL_CHOC, v1.GLISSEMENT_CHOC, v1.GLISSEMENT_NORMAL)
        d["demi_spread"] = d.demi_spread + (glis + v1.COMMISSION_COTE) / d.close
        debut_trading = d.t.iloc[0] + CHAUFFE   # 3 semaines de chauffe (ATR moyen 5 j, veille, swings)
        self.i_debut = int(np.searchsorted(d.t.values, np.datetime64(debut_trading)))
        self.news_ns = x.news.values.astype("datetime64[ns]")
        self.tc_ns = x.tc.values
        self.etat, self.consommes = None, set()
        self.reset_serie, self.pause_jusqu, self.arret_definitif = 0, None, False

        # --- veille (journée 22:00 -> 22:00) et Asie (00:00-07:00 UTC, complète) pour chaque M15
        m = x.m15
        jt = m.jour_trading
        agg = pd.DataFrame({"jt": jt, "h": m.high, "l": m.low}).groupby("jt").agg(h=("h", "max"), l=("l", "min"))
        prec = agg.shift(1)
        pdh = jt.map(prec.h).to_numpy(dtype=float)
        pdl = jt.map(prec.l).to_numpy(dtype=float)
        date = m.t.dt.normalize()
        heure = m.t.dt.hour
        asie = pd.DataFrame({"d": date, "h": m.high, "l": m.low})[heure < 7].groupby("d").agg(h=("h", "max"),
                                                                                           l=("l", "min"))
        complete = (heure * 60 + m.t.dt.minute + 15) >= 7 * 60
        asie_h = np.where(complete, date.map(asie.h), np.nan).astype(float)
        asie_b = np.where(complete, date.map(asie.l), np.nan).astype(float)
        self.zones = v2.zones_v2(x.o15, x.h15, x.l15, x.c15, x.A15, date.to_numpy(), pdh, pdl, asie_h, asie_b)

    # ............................................................ entrées v2
    def _entrer(self, i, j, A):
        x, c = self.x, self.c
        mn, js = x.minute[i], x.jour_semaine[i]
        if js >= 5 or x.ferie[i] or not (v2.CFG["session_start"] <= mn < v2.CFG["session_end"]):
            return None
        if self._news_proche(self.tc_ns[i], v1.NEWS_AVANT, v1.NEWS_APRES):
            return None
        if self._coupe_circuits(i):
            return None
        rel = x.rel15[j]
        if not np.isfinite(rel) or rel < v1.REL_MORT:
            return None
        choc = rel > v1.REL_CHOC
        sens_choc = int(np.sign(x.c15[j] - x.o15[max(0, j - 3)])) if choc else 0
        zones = self.zones[j] or []
        spread = x.spread_usd[i]
        corps3 = x.c15[max(0, j - 2):j + 1] - x.o15[max(0, j - 2):j + 1]

        for nom, f in (("retest", self._retest), ("breakout", self._cassure), ("sweep", self._sweep)):
            if nom == "sweep" and choc:
                continue
            sig = f(i, j, A, zones)
            if sig is None:
                continue        # comme la boucle live du correctif : setup suivant
            sens, entree, sl, tp, zone, prix_stop = sig
            if choc and sens != sens_choc:
                continue
            fl = v2.filtres(sens, entree, sl, tp, zone, A, spread, corps3, mn, js, nom)
            if not all(fl.values()):
                continue
            o = self._ordre_v2(i, sens, nom, zone, entree, sl, tp, prix_stop, choc, A, fl)
            if o is not None:
                return o
        return None

    def _ordre_v2(self, i, sens, setup, zone, entree, sl, tp, prix_stop, choc, A, fl):
        self._i = i
        cle = round((zone[0] + zone[1]) / 2, 0) if zone is not None else round(prix_stop, 1)
        rr_min = v2.CFG["sweep_rr_min"] if setup == "sweep" else v2.CFG["rr_min"]
        r = self._ordre(sens, setup, cle, entree, sl, tp, choc, prix_stop=prix_stop, rr_min=rr_min,
                        sl_max=v2.CFG["sl_max_atr"], A=A)
        if r is None:
            return None
        _, ordre = r
        ordre.info.update({"tendance_vwap": True, "poids_zone": zone[2] if zone is not None else None})
        return ordre

    def _retest(self, i, j, A, zones):
        x, c = self.x, self.c
        K = v2.CFG
        for z in zones:
            lo, hi, _ = z
            brk = None
            for k in range(j, max(j - K["retest_return_max"], 0), -1):
                corps = abs(x.c15[k] - x.o15[k])
                if corps < K["retest_break_body_atr"] * A:
                    continue
                if x.c15[k] > hi + K["retest_break_dist_atr"] * A and x.o15[k] <= hi:
                    brk = (1, k)
                    break
                if x.c15[k] < lo - K["retest_break_dist_atr"] * A and x.o15[k] >= lo:
                    brk = (-1, k)
                    break
            if brk is None:
                continue
            sens, k = brk
            age = j - k
            if not (K["retest_return_min"] <= age <= K["retest_return_max"]):
                continue
            if not v2.tendance_autorise(sens, c.close[i], x.vwap[i], A):
                continue
            pad = K["retest_touch_pad_atr"] * A
            hh, ll = x.h15[k + 1:j + 1], x.l15[k + 1:j + 1]
            if not ((ll <= hi + pad) & (hh >= lo - pad)).any():
                continue
            # Rejet sur la M5 actuelle, ou sur la M15 qui vient de clôturer.
            # ÉCART : la M15 n'est testée qu'à sa clôture (le correctif la re-teste à chaque M5 pendant 15 min,
            # avec une entrée affichée au prix de la M15 alors que le marché a bougé).
            cands = [(c.open[i], c.high[i], c.low[i], c.close[i])]
            if K["retest_allow_m15_rejection"] and x.cloture15[i]:
                cands.append((x.o15[j], x.h15[j], x.l15[j], x.c15[j]))
            for (o_, h_, l_, c_) in cands:
                if not v2.bougie_rejet(o_, h_, l_, c_, z, sens, K["retest_wick_ratio"]):
                    continue
                sl = h_ + K["sl_pad_atr"] * A if sens == -1 else l_ - K["sl_pad_atr"] * A
                if abs(c_ - sl) > K["sl_max_atr"] * A:
                    continue
                tp = v2.cible(zones, sens, c_, sl, A)
                if tp is None or abs(tp - c_) / abs(c_ - sl) < K["rr_min"]:
                    continue
                return sens, c_, sl, tp, z, None
        return None

    def _sweep(self, i, j, A, zones):
        x, c = self.x, self.c
        if not x.cloture15[i] or j < 2:
            return None
        sw = (x.o15[j - 1], x.h15[j - 1], x.l15[j - 1], x.c15[j - 1])
        conf = (x.o15[j], x.h15[j], x.l15[j], x.c15[j])
        closes = c.close[max(0, i - v2.CFG["sweep_hold_m5"] + 1):i + 1]
        for z in zones:
            r = v2.sweep(sw, conf, closes, z, A)
            if r is None:
                continue
            sens, entree, sl = r
            if not v2.tendance_autorise(sens, c.close[i], x.vwap[i], A):
                continue
            if abs(entree - sl) > v2.CFG["sl_max_atr"] * A:
                continue
            tp = v2.cible(zones, sens, entree, sl, A)
            if tp is None or abs(tp - entree) / abs(entree - sl) < v2.CFG["sweep_rr_min"]:
                continue
            return sens, entree, sl, tp, z, None
        return None

    def _cassure(self, i, j, A, zones):
        """Setup 3 de la spec v1, compression à 2,0 A ; tendance = VWAP seul (cohérent avec le correctif)."""
        x, c = self.x, self.c
        n = v2.CFG["comp_bars"]
        if j < n + 1:
            return None
        H, L = x.h15[j - n + 1:j + 1].max(), x.l15[j - n + 1:j + 1].min()
        hauteur = H - L
        if hauteur > v2.CFG["comp_range_atr"] * A:
            return None
        baisse = sum(x.h15[k] < x.h15[k - 1] for k in range(j - 2, j + 1)) >= 2
        hausse = sum(x.l15[k] > x.l15[k - 1] for k in range(j - 2, j + 1)) >= 2
        if not (baisse or hausse):
            return None
        for sens in (1, -1):
            if not v2.tendance_autorise(sens, c.close[i], x.vwap[i], A):
                continue
            if sens == 1:
                entree = H + v1.S3_DECAL * A
                if c.close[i] >= entree:
                    return None
                sl = max(L - v1.S3_MARGE_SL * A, entree - v1.S3_SL_MAX * A)
                tp = entree + v1.S3_TP * hauteur
                zt = v2.prochaine_zone(zones, 1, entree, 0.3 * A)
                if zt is not None and zt < tp:
                    tp = zt
            else:
                entree = L - v1.S3_DECAL * A
                if c.close[i] <= entree:
                    return None
                sl = min(H + v1.S3_MARGE_SL * A, entree + v1.S3_SL_MAX * A)
                tp = entree - v1.S3_TP * hauteur
                zt = v2.prochaine_zone(zones, -1, entree, 0.3 * A)
                if zt is not None and zt > tp:
                    tp = zt
            if abs(tp - entree) / abs(entree - sl) < v1.S3_RR:
                return None
            return sens, entree, sl, tp, None, entree
        return None
