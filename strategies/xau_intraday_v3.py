"""Algo XAUUSD intraday — v3 (algo_v3_entries.py du 12/11/2026) : entrées en ORDRE LIMITE au bord de la zone.
Setup A : pullback limite après cassure M15. Setup B : fade de zone forte (poids >= 5).
TP plafonné à 1,5 R, BE à 0,8 R (entrée ± 0,3 $), partielle 50 % à 1 R, stop temporel 6 M15 sous +0,5 R.
Dépend du correctif v2 : zones (build_zones), prochaine zone, VWAP de session, sessions.
Spreads du broker (0,30-0,40 $). Glissement 0,2 $ seulement sur sorties au marché et stops."""
import importlib.util
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from xau import v2

_s = importlib.util.spec_from_file_location("_v2b", Path(__file__).with_name("xau_intraday_v2_broker.py"))
_m = importlib.util.module_from_spec(_s)
_s.loader.exec_module(_m)
v1 = _m._m.v1

CFG3 = dict(
    pb_break_body_atr=0.6, pb_break_close_dist_atr=0.15, pb_limit_offset_atr=0.10, pb_sl_beyond_zone_atr=0.6,
    pb_expiry_bars_m15=8,
    fade_zone_min_weight=5, fade_sl_beyond_atr=0.8, fade_require_vwap=True, fade_approach_atr=0.5,
    fade_expiry_bars_m15=4,
    rr_min=1.0, rr_cap=1.5, time_stop_bars_m15=6, be_at_r=0.8, be_offset_usd=0.3,
    partial_at_r=1.0, partial_pct=0.5,
    sl_max_atr=1.8, spread_max_atr=0.08, impulse_against_atr=1.5,
    session_start_h=9, session_end_h=17, vwap_band_atr=0.15,
)
MIN = np.timedelta64(1, "m")


def cap_tp(sens, entree, sl, tp_zone, rr_cap, rr_min):
    """TP = la prochaine zone si elle est entre rr_min et rr_cap, sinon rr_cap. None si < rr_min."""
    risque = abs(entree - sl)
    tp_cap = entree + rr_cap * risque * sens
    if tp_zone is None:
        return tp_cap
    rr_zone = abs(tp_zone - entree) / risque
    if rr_zone < rr_min:
        return None
    return tp_zone if rr_zone <= rr_cap else tp_cap


@dataclass
class OrdreAttente:
    setup: str
    sens: int
    prix: float
    sl: float
    tp: float
    zone: tuple
    expire: np.datetime64
    annuler_si_dedans: bool
    ident: tuple


class XauIntradayV3(_m.XauIntradayV2Broker):
    """XAUUSD 5 min, v3 : ordre limite au bord de la zone (pullback après cassure, fade de zone forte), TP <= 1,5 R.
    Spreads broker. Règles seules, sans veto IA."""
    nom = "XAUUSD intraday - règles seules (spec 12/11)"   # même idée -> 3e version, comptée dans les essais
    debut = "2020-06-10"
    fin = "2025-05-01"

    def preparer(self, d):
        super().preparer(d)        # v2 broker : spread x 0,556, contexte, zones v2 ; glissement inclus dans le spread
        x = self.x
        rel = np.where(x.j15 >= 0, x.rel15[np.maximum(x.j15, 0)], np.nan)
        glis = np.where(rel > v1.REL_CHOC, v1.GLISSEMENT_CHOC, v1.GLISSEMENT_NORMAL) / d.close
        d["demi_spread"] = d.demi_spread - glis       # on sort le glissement du spread...
        d["glissement"] = glis                         # ... pour que le moteur ne le compte pas sur les limites
        self.attente = None
        self.idents = set()
        self.stats = {"pullback": [0], "fade": [0]}   # ordres limite posés (exécutés = trades du setup)

    # ............................................................ décision
    def bougie(self, i, pos):
        x, c = self.x, self.c
        j = x.j15[i]
        if j < 30 or i < self.i_debut:
            return None
        A = x.A15[j]
        if not np.isfinite(A):
            return None
        tc = self.tc_ns[i]
        mn, js = x.minute[i], x.jour_semaine[i]
        if pos is not None:
            self._nouvelle_position(pos)
            # ÉCART (spec v1 conservée) : clôture forcée 21:45, 19:00 le vendredi
            if (21 * 60 + 45 <= mn < 22 * 60) or (js == 4 and mn >= 19 * 60):
                return self.fermer("clôture forcée")
        elif self.attente is not None and self._attente_executee():
            self.attente = None
        # Boucle v3 : coupe-circuit / hors session / news -> on annule tout et on ne fait rien d'autre
        if self._coupe_circuits(i):
            self.attente = None
            return None
        if not (CFG3["session_start_h"] * 60 <= mn < CFG3["session_end_h"] * 60) or js >= 5 or \
                self._news_proche(tc, v1.NEWS_AVANT, v1.NEWS_APRES):
            self.attente = None
            return None
        spread_ok = x.spread_usd[i] <= CFG3["spread_max_atr"] * A
        if pos is not None:
            self.attente = None
            return self._gerer_v3(i, A, pos) if spread_ok else None
        if self.attente is not None:
            if spread_ok:
                a = self.attente
                if tc >= a.expire:
                    self.attente = None
                    return None
                if a.annuler_si_dedans and a.zone[0] <= x.c15[j] <= a.zone[1]:
                    self.attente = None
                    return None
            return self._emettre(self.attente)      # l'ordre limite reste chez le broker
        if not spread_ok or x.ferie[i]:
            return None
        zones = self.zones[j] or []
        for f in (self._pullback, self._fade):
            a = f(i, j, A, zones)
            if a is None:
                continue
            mnc = x.minute[i]
            a.contexte = {"session": "Londres" if mnc < 11 * 60 + 30 else ("creux" if mnc < 13 * 60 else "New York"),
                          "A": float(A), "atr_rel": float(x.rel15[j]), "demi_taille": False,
                          "structure_h1": int(x.structure[i]),
                          "biais_vwap": 1 if self.c.close[i] > x.vwap[i] else -1,
                          "spread_signal": float(x.spread_usd[i])}
            self.attente = a
            self.idents.add(a.ident)
            self.stats[a.setup][0] += 1
            return self._emettre(a)
        return None

    def _emettre(self, a):
        info = {"setup": a.setup, "cle": (a.setup, round((a.zone[0] + a.zone[1]) / 2, 0)), "risque": v1.RISQUE,
                "rr_prevu": abs(a.tp - a.prix) / abs(a.prix - a.sl), "ident": a.ident, "poids_zone": a.zone[2],
                **getattr(a, "contexte", {})}
        f = self.acheter if a.sens == 1 else self.vendre
        return f(risque=v1.RISQUE, stop=a.sl, objectif=a.tp, prix_limite=a.prix, info=info)

    def _attente_executee(self):
        """L'ordre en attente a-t-il été exécuté puis clôturé dans la même bougie ?"""
        t = self.trades[-1] if self.trades else None
        if t is not None and t.get("ident") == self.attente.ident:
            jour = str(pd.Timestamp(t["entree"]) + pd.Timedelta(hours=2))[:10]
            self.consommes.add((t["setup"], t["cle"][1], jour))
            return True
        return False

    def _nouvelle_position(self, pos):
        if self.etat is None or self.etat["i"] != pos.i_entree:
            info = pos.info or {}
            self.etat = {"i": pos.i_entree, "partiel": False, "be": False,
                         "ouverture": self.d.t.values[pos.i_entree], "R": abs(pos.prix_entree - pos.stop_initial)}
            jour = str(self.x.jour_trading.iloc[pos.i_entree])[:10]
            self.consommes.add((info.get("setup"), info.get("cle", (None, None))[1], jour))

    # ............................................................ gestion v3
    def _gerer_v3(self, i, A, pos):
        e = self.etat
        gain_r = pos.sens * (self.c.close[i] - pos.prix_entree) / e["R"]
        ouvertes = int((self.tc_ns[i] - e["ouverture"]) / (15 * MIN))
        if ouvertes >= CFG3["time_stop_bars_m15"] and gain_r < 0.5:
            return self.fermer("temporel")
        be = pos.prix_entree + pos.sens * CFG3["be_offset_usd"]
        if gain_r >= CFG3["partial_at_r"] and not e["partiel"]:
            e["partiel"] = True
            stop = None
            if gain_r >= CFG3["be_at_r"] and not e["be"]:
                e["be"] = True
                stop = be if pos.sens * (be - pos.stop) > 0 else None
            return self.reduire(CFG3["partial_pct"], stop=stop)
        if gain_r >= CFG3["be_at_r"] and not e["be"]:
            e["be"] = True
            if pos.sens * (be - pos.stop) > 0:
                return self.modifier(stop=be)
        return None

    # ............................................................ setups
    def _vwap_ok(self, sens, i, A):
        return v2.tendance_autorise(sens, self.c.close[i], self.x.vwap[i], A)

    def _impulsion_contre(self, j, sens, A):
        corps = self.x.c15[max(0, j - 2):j + 1] - self.x.o15[max(0, j - 2):j + 1]
        return (corps < -CFG3["impulse_against_atr"] * A).any() if sens == 1 else \
            (corps > CFG3["impulse_against_atr"] * A).any()

    def _deja_consomme(self, setup, zone, i):
        jour = str(self.x.jour_trading.iloc[i])[:10]
        return (setup, round((zone[0] + zone[1]) / 2, 0), jour) in self.consommes

    def _pullback(self, i, j, A, zones):
        x = self.x
        o, cl = x.o15[j], x.c15[j]
        if abs(cl - o) < CFG3["pb_break_body_atr"] * A:
            return None
        for z in zones:
            lo, hi, w = z
            if cl > hi + CFG3["pb_break_close_dist_atr"] * A and o <= hi:
                sens, prix, sl = 1, hi - CFG3["pb_limit_offset_atr"] * A, lo - CFG3["pb_sl_beyond_zone_atr"] * A
            elif cl < lo - CFG3["pb_break_close_dist_atr"] * A and o >= lo:
                sens, prix, sl = -1, lo + CFG3["pb_limit_offset_atr"] * A, hi + CFG3["pb_sl_beyond_zone_atr"] * A
            else:
                continue
            ident = ("pullback", round((lo + hi) / 2, 1), int(j))   # identifiant setup + zone + bougie M15
            if ident in self.idents or self._deja_consomme("pullback", z, i):
                continue
            if abs(prix - sl) > CFG3["sl_max_atr"] * A:
                continue
            if not self._vwap_ok(sens, i, A) or self._impulsion_contre(j, sens, A):
                continue
            tp = cap_tp(sens, prix, sl, v2.prochaine_zone(zones, sens, prix, 0.3 * A), CFG3["rr_cap"], CFG3["rr_min"])
            if tp is None:
                continue
            return OrdreAttente("pullback", sens, float(prix), float(sl), float(tp), z,
                                self.tc_ns[i] + CFG3["pb_expiry_bars_m15"] * 15 * MIN, True, ident)
        return None

    def _fade(self, i, j, A, zones):
        px = self.c.close[i]
        for z in zones:
            lo, hi, w = z
            if w < CFG3["fade_zone_min_weight"]:
                continue
            if 0 < px - hi < CFG3["fade_approach_atr"] * A:
                sens, prix, sl = 1, hi, lo - CFG3["fade_sl_beyond_atr"] * A
            elif 0 < lo - px < CFG3["fade_approach_atr"] * A:
                sens, prix, sl = -1, lo, hi + CFG3["fade_sl_beyond_atr"] * A
            else:
                continue
            if self._deja_consomme("fade", z, i):
                continue
            if CFG3["fade_require_vwap"] and not self._vwap_ok(sens, i, A):
                continue
            if abs(prix - sl) > CFG3["sl_max_atr"] * A:
                continue
            tp = cap_tp(sens, prix, sl, v2.prochaine_zone(zones, sens, prix, 0.3 * A), CFG3["rr_cap"], CFG3["rr_min"])
            if tp is None:
                continue
            ident = ("fade", round((lo + hi) / 2, 1), int(i))
            return OrdreAttente("fade", sens, float(prix), float(sl), float(tp), z,
                                self.tc_ns[i] + CFG3["fade_expiry_bars_m15"] * 15 * MIN, False, ident)
        return None
