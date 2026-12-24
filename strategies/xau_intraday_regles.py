"""Algo XAUUSD intraday — moteur de règles SEUL (sans IA), selon la spécification du 12/11/2026.
Paramètres = valeurs par défaut de la spec, aucune optimisation."""
import numpy as np
import pandas as pd

from bt.moteur import Strategie
from xau.contexte import Contexte

# ---------------- paramètres (valeurs par défaut de la spec)
RISQUE = 0.005
# Setup 1
S1_CORPS, S1_DIST, S1_RETOUR_MIN, S1_RETOUR_MAX, S1_PAD = 1.0, 0.3, 2, 8, 0.2
S1_MECHE, S1_MARGE_SL, S1_RR = 0.5, 0.5, 1.3
# Setup 2
S2_POIDS, S2_SWEEP_MIN, S2_SWEEP_MAX, S2_MARGE_SL, S2_RR, S2_TEMPS = 4, 0.2, 1.0, 0.5, 1.5, 4
# Setup 3
S3_N, S3_HAUTEUR, S3_DECAL, S3_MARGE_SL, S3_SL_MAX, S3_TP, S3_RR = 6, 1.5, 0.1, 0.3, 1.5, 1.5, 1.3
# Communs / filtres
PAD_TP, SL_MAX, SPREAD_MAX, DIST_ZONE, IMPULSION_CONTRAIRE = 0.3, 2.0, 0.08, 0.8, 1.5
REL_MORT, REL_CHOC = 0.6, 1.8
NEWS_AVANT, NEWS_APRES = 15, 10   # minutes
# Gestion
BE_R, PARTIEL_R, TRAIL_N, TRAIL_MARGE, TEMPS_S13 = 1.0, 1.5, 3, 0.3, 8
# Coupe-circuits
PERTE_JOUR, PERTE_SEMAINE, DD_MAX, PERTES_SUITE, TRADES_JOUR = -0.015, -0.04, -0.10, 3, 3
# Coûts (en plus du spread réel bid/ask) : glissement par ordre et commission 7 $/lot aller-retour
GLISSEMENT_NORMAL, GLISSEMENT_CHOC, COMMISSION_COTE = 0.2, 1.0, 0.035  # $ par once

DEBUT_TRADING = "2025-05-01"


def _min(h, m=0):
    return h * 60 + m


class XauIntradayRegles(Strategie):
    """XAUUSD 5 min : retest après cassure, sweep et retour, cassure de compression, autour des zones
    (PDH/PDL, Asie, Londres, swings, chiffres ronds, pivot, impulsions). Règles seules, sans veto IA."""
    nom = "XAUUSD intraday - règles seules (spec 12/11)"
    unite = "5m"
    marches = ["Or"]
    debut = "2025-04-10"     # 3 semaines de chauffe pour l'ATR moyen 5 jours, la veille, la structure H1
    fin = "2026-05-01"       # 12 premiers mois ; mai -> oct. 2026 VERROUILLÉS (test final)
    facteur_spread = 1.0     # 1,0 = spread Dukascopy ; 0,556 = broker utilisé (0,30-0,40 $ vs 0,63 $ médian)

    # ............................................................ préparation
    def preparer(self, d):
        d["demi_spread"] = d.demi_spread * self.facteur_spread
        self.x = Contexte(d)
        x = self.x
        rel = np.where(x.j15 >= 0, x.rel15[np.maximum(x.j15, 0)], np.nan)
        glis = np.where(rel > REL_CHOC, GLISSEMENT_CHOC, GLISSEMENT_NORMAL)
        # Coût par côté = demi-spread réel + glissement + commission (le moteur le paie à l'entrée et à la sortie)
        d["demi_spread"] = d.demi_spread + (glis + COMMISSION_COTE) / d.close
        # 3 semaines de chauffe après le début des données (période A : 2025-04-10 -> 2025-05-01)
        self.i_debut = int(np.searchsorted(d.t.values, (d.t.iloc[0] + pd.Timedelta(days=21)).to_datetime64()))
        self.news_ns = x.news.values.astype("datetime64[ns]")
        self.tc_ns = x.tc.values
        self.etat = None
        self.consommes = set()
        self.reset_serie = 0
        self.pause_jusqu = None
        self.arret_definitif = False

    # ............................................................ outils
    def _A(self, j):
        return self.x.A15[j]

    def _news_proche(self, tc, avant, apres):
        k = np.searchsorted(self.news_ns, tc - np.timedelta64(apres, "m"))
        return k < len(self.news_ns) and self.news_ns[k] <= tc + np.timedelta64(avant, "m")

    def _impulsion_contraire(self, j, sens, A):
        for k in range(max(0, j - 2), j + 1):
            corps = self.x.c15[k] - self.x.o15[k]
            if sens == 1 and corps <= -IMPULSION_CONTRAIRE * A:
                return True
            if sens == -1 and corps >= IMPULSION_CONTRAIRE * A:
                return True
        return False

    def _zone_suivante(self, zones, sens, depuis, A, exclure=None):
        """Prochaine zone de poids >= 3 dans le sens du trade -> niveau d'objectif (bord proche - 0,3 A)."""
        if sens == 1:
            cands = [z for z in zones if z[0] > depuis and z is not exclure]
            return min(cands, key=lambda z: z[0])[0] - PAD_TP * A if cands else None
        cands = [z for z in zones if z[1] < depuis and z is not exclure]
        return max(cands, key=lambda z: z[1])[1] + PAD_TP * A if cands else None

    def _cle_zone(self, z):
        return round((z[0] + z[1]) / 2, 0)

    # ............................................................ coupe-circuits
    def _maj_compteurs(self):
        """Met à jour les compteurs quand de nouveaux trades sont clôturés (incrémental)."""
        if not hasattr(self, "_vus"):
            self._vus, self._cum, self._pic = 0, 0.0, 0.0
            self._pnl_jour, self._pnl_sem, self._entrees_jour = {}, {}, {}
        tr = self.trades
        while self._vus < len(tr):
            x = tr[self._vus]
            self._vus += 1
            s, e = pd.Timestamp(x["sortie"]), pd.Timestamp(x["entree"])
            self._cum += x["pnl"]
            self._pic = max(self._pic, self._cum)
            if self._cum - self._pic <= DD_MAX:
                self.arret_definitif = True
            self._pnl_jour[s.date()] = self._pnl_jour.get(s.date(), 0.0) + x["pnl"]
            iso = s.isocalendar()
            k = iso[0] * 100 + iso[1]
            self._pnl_sem[k] = self._pnl_sem.get(k, 0.0) + x["pnl"]
            self._entrees_jour[e.date()] = self._entrees_jour.get(e.date(), 0) + 1
            # 3 pertes de suite -> pause jusqu'à la prochaine session (07:00 ou 13:00 UTC)
            serie = 0
            for y in tr[self.reset_serie:][::-1]:
                if y["pnl"] < 0:
                    serie += 1
                else:
                    break
            if serie >= PERTES_SUITE:
                cands = [s.normalize() + pd.Timedelta(hours=h) for h in (7, 13, 31)]
                self.pause_jusqu = np.datetime64(min(c for c in cands if c > s), "ns")
                self.reset_serie = len(tr)

    def _coupe_circuits(self, i):
        self._maj_compteurs()
        if self.arret_definitif:
            return "arrêt -10 %"
        jour = self.x.date_utc.iloc[i].date()
        if self._pnl_jour.get(jour, 0.0) <= PERTE_JOUR:
            return "perte jour"
        if self._pnl_sem.get(int(self.x.semaine[i]), 0.0) <= PERTE_SEMAINE:
            return "perte semaine"
        if self._entrees_jour.get(jour, 0) >= TRADES_JOUR:
            return "3 trades"
        if self.pause_jusqu is not None and self.tc_ns[i] < self.pause_jusqu:
            return "pause 3 pertes"
        return None

    # ............................................................ décision
    def bougie(self, i, pos):
        x = self.x
        j = x.j15[i]
        if j < 30 or i < self.i_debut:
            return None
        A = self._A(j)
        if not np.isfinite(A):
            return None
        if pos is not None:
            return self._gerer(i, j, A, pos)
        self.etat = None
        return self._entrer(i, j, A)

    # ............................................................ gestion du trade ouvert
    def _gerer(self, i, j, A, pos):
        x, c = self.x, self.c
        if self.etat is None or self.etat["i"] != pos.i_entree:
            info = pos.info or {}
            self.etat = {"i": pos.i_entree, "setup": info.get("setup"), "R": abs(pos.prix_entree - pos.stop),
                         "be": False, "partiel": False, "news": False}
            self.consommes.add(info.get("cle"))
        e = self.etat
        mn, js = x.minute[i], x.jour_semaine[i]
        # 1) clôture forcée 21:45 (19:00 le vendredi)
        if (mn >= _min(21, 45) and mn < _min(22)) or (js == 4 and mn >= _min(19)):
            return self.fermer("clôture forcée")
        # 2) news qui approche : gain >= 0,5 A -> stop à l'entrée, sinon on sort 5 min avant
        if not e["news"] and self._news_proche(self.tc_ns[i], 5, 0):
            e["news"] = True
            if pos.gain_latent(c.close[i]) * pos.prix_entree >= 0.5 * A:
                if pos.sens * (pos.prix_entree - pos.stop) > 0:
                    return self.modifier(stop=pos.prix_entree)
            else:
                return self.fermer("news")
        fav = (pos.plus_haut - pos.prix_entree) if pos.sens == 1 else (pos.prix_entree - pos.plus_bas)
        nb = i - pos.i_entree + 1  # bougies M5 depuis l'entrée, entrée comprise
        # 3) stops temporels
        if e["setup"] == "sweep" and nb >= 3 * S2_TEMPS and fav < 0.5 * A:
            return self.fermer("temporel")
        if e["setup"] in ("retest", "breakout") and nb >= 3 * TEMPS_S13 and not e["be"]:
            return self.fermer("temporel")
        spread = x.spread_usd[i]
        be_niveau = pos.prix_entree + pos.sens * spread
        # 4) sortie partielle à 1,5 R (avec stop au moins à l'équilibre)
        if not e["partiel"] and fav >= PARTIEL_R * e["R"]:
            e["partiel"] = e["be"] = True
            nouveau = be_niveau if pos.sens * (be_niveau - pos.stop) > 0 else pos.stop
            return self.reduire(0.5, stop=nouveau)
        # 5) break-even à 1 R
        if not e["be"] and fav >= BE_R * e["R"]:
            e["be"] = True
            if pos.sens * (be_niveau - pos.stop) > 0:
                return self.modifier(stop=be_niveau)
        # 6) trailing après la partielle : extrême des 3 dernières M5 -/+ 0,3 A, ne recule jamais
        if e["partiel"]:
            if pos.sens == 1:
                sl = c.low[i - TRAIL_N + 1:i + 1].min() - TRAIL_MARGE * A
            else:
                sl = c.high[i - TRAIL_N + 1:i + 1].max() + TRAIL_MARGE * A
            if pos.sens * (sl - pos.stop) > 0 and pos.sens * (c.close[i] - sl) > 0:
                return self.modifier(stop=sl)
        return None

    # ............................................................ recherche d'entrée
    def _entrer(self, i, j, A):
        x, c = self.x, self.c
        mn, js = x.minute[i], x.jour_semaine[i]
        # Sessions
        if mn < _min(7) or mn >= _min(20) or (js == 4 and mn >= _min(19)) or js >= 5 or x.ferie[i]:
            return None
        autorises = {"retest", "breakout", "sweep"}
        if _min(11, 30) <= mn < _min(13):
            autorises.discard("sweep")
        if _min(17) <= mn < _min(20):
            autorises = {"retest"}
        # News : aucune entrée de 15 min avant à 10 min après
        if self._news_proche(self.tc_ns[i], NEWS_AVANT, NEWS_APRES):
            return None
        if self._coupe_circuits(i):
            return None
        # Régime de volatilité
        rel = x.rel15[j]
        if not np.isfinite(rel) or rel < REL_MORT:
            return None
        choc = rel > REL_CHOC
        sens_choc = int(np.sign(x.c15[j] - x.o15[max(0, j - 3)])) if choc else 0
        if choc:
            autorises.discard("sweep")
        # Spread
        if x.spread_usd[i] > SPREAD_MAX * A:
            return None
        # Tendance H1 + VWAP
        struct = x.structure[i]
        biais_vwap = 1 if c.close[i] > x.vwap[i] else -1
        accord = struct if struct != 0 and struct == biais_vwap else 0
        zones = x.zones15[j] or []

        for nom, f in (("retest", self._setup_retest), ("breakout", self._setup_cassure),
                       ("sweep", self._setup_sweep)):
            if nom not in autorises:
                continue
            sig = f(i, j, A, zones, accord, struct, biais_vwap)
            if sig is None:
                continue
            sens, ordre = sig
            if choc and sens != sens_choc:
                continue
            return ordre
        return None

    def _taille(self, demi):
        return RISQUE / 2 if demi else RISQUE

    def _ordre(self, sens, setup, cle, entree, sl, tp, demi, prix_stop=None, rr_min=1.3, sl_max=SL_MAX, A=None):
        if tp is None or sl is None:
            return None
        risque = abs(entree - sl)
        if risque <= 0 or risque > sl_max * A:
            return None
        if abs(tp - entree) / risque < rr_min or sens * (tp - entree) <= 0:
            return None
        jour = str(self.x.jour_trading.iloc[self._i])[:10]
        cle_c = (setup, cle, jour)
        if cle_c in self.consommes:
            return None
        j = self.x.j15[self._i]
        mn = self.x.minute[self._i]
        session = "Londres" if mn < _min(11, 30) else ("creux" if mn < _min(13) else (
            "New York" if mn < _min(17) else "après-midi US"))
        info = {"setup": setup, "cle": cle_c, "risque": self._taille(demi), "rr_prevu": abs(tp - entree) / risque,
                "session": session, "atr_rel": float(self.x.rel15[j]), "A": float(A), "demi_taille": demi,
                "structure_h1": int(self.x.structure[self._i]),
                "biais_vwap": 1 if self.c.close[self._i] > self.x.vwap[self._i] else -1,
                "spread_signal": float(self.x.spread_usd[self._i])}
        f = self.acheter if sens == 1 else self.vendre
        return sens, f(risque=self._taille(demi), stop=sl, objectif=tp, prix_stop=prix_stop, info=info)

    # ............................................................ setup 1 : retest après cassure
    def _setup_retest(self, i, j, A, zones, accord, struct, biais):
        self._i = i
        if accord == 0:
            return None
        x, c = self.x, self.c
        sens = accord
        for z in zones:
            bas, haut = z[0], z[1]
            # cassure : clôture M15 au-delà de la zone de + de 0,3 A avec un corps >= 1 A, il y a 2 à 8 bougies
            b_ok = None
            for b in range(j - S1_RETOUR_MIN, max(j - S1_RETOUR_MAX, 1) - 1, -1):
                Ab = x.A15[b - 1]
                corps = x.c15[b] - x.o15[b]
                if sens == -1 and x.c15[b] < bas - S1_DIST * Ab and -corps >= S1_CORPS * Ab and x.c15[b - 1] >= bas:
                    b_ok = b
                    break
                if sens == 1 and x.c15[b] > haut + S1_DIST * Ab and corps >= S1_CORPS * Ab and x.c15[b - 1] <= haut:
                    b_ok = b
                    break
            if b_ok is None:
                continue
            # invalidation : une clôture M15 de retour dans la zone depuis la cassure
            apres = x.c15[b_ok + 1:j + 1]
            if (sens == -1 and (apres >= bas).any()) or (sens == 1 and (apres <= haut).any()):
                continue
            # retour : la zone (élargie de 0,2 A) a été touchée par une M5 depuis la clôture de la cassure
            # (comme touched_since() dans le code de la spec) ; rejet = la M5 actuelle
            i0 = int(np.searchsorted(self.tc_ns, x.m15.tf.values[b_ok], side="left")) + 1
            o_, h_, l_, c_ = c.open[i], c.high[i], c.low[i], c.close[i]
            rng = h_ - l_
            if rng <= 0 or i0 > i:
                continue
            if sens == -1:
                touche = c.high[i0:i + 1].max() >= bas - S1_PAD * A
                meche = h_ - max(o_, c_)
                rejet = c_ < bas and c_ < o_ and meche >= S1_MECHE * rng
            else:
                touche = c.low[i0:i + 1].min() <= haut + S1_PAD * A
                meche = min(o_, c_) - l_
                rejet = c_ > haut and c_ > o_ and meche >= S1_MECHE * rng
            if not (touche and rejet):
                continue
            if abs(c_ - (bas if sens == -1 else haut)) > DIST_ZONE * A:
                continue
            if self._impulsion_contraire(j, sens, A):
                continue
            sl = h_ + S1_MARGE_SL * A if sens == -1 else l_ - S1_MARGE_SL * A
            tp = self._zone_suivante(zones, sens, bas if sens == -1 else haut, A, exclure=z)
            if tp is not None and sens * (tp - c_) <= 0:
                continue
            o = self._ordre(sens, "retest", self._cle_zone(z), c_, sl, tp, False, rr_min=S1_RR, A=A)
            if o:
                return o
        return None

    # ............................................................ setup 3 : cassure de compression
    def _setup_cassure(self, i, j, A, zones, accord, struct, biais):
        self._i = i
        if accord == 0 or j < S3_N + 1:
            return None
        x, c = self.x, self.c
        hs, ls = x.h15[j - S3_N + 1:j + 1], x.l15[j - S3_N + 1:j + 1]
        H, L = hs.max(), ls.min()
        hauteur = H - L
        if hauteur > S3_HAUTEUR * A:
            return None
        baisse_hauts = sum(x.h15[k] < x.h15[k - 1] for k in range(j - 2, j + 1)) >= 2
        hausse_bas = sum(x.l15[k] > x.l15[k - 1] for k in range(j - 2, j + 1)) >= 2
        if not (baisse_hauts or hausse_bas):
            return None
        sens = accord
        if sens == 1:
            entree = H + S3_DECAL * A
            if c.close[i] >= entree:
                return None
            sl = max(L - S3_MARGE_SL * A, entree - S3_SL_MAX * A)
            tp = entree + S3_TP * hauteur
            z = self._zone_suivante(zones, 1, entree, A)
            if z is not None and z < tp:
                tp = z
        else:
            entree = L - S3_DECAL * A
            if c.close[i] <= entree:
                return None
            sl = min(H + S3_MARGE_SL * A, entree + S3_SL_MAX * A)
            tp = entree - S3_TP * hauteur
            z = self._zone_suivante(zones, -1, entree, A)
            if z is not None and z > tp:
                tp = z
        if self._impulsion_contraire(j, sens, A):
            return None
        return self._ordre(sens, "breakout", round(H, 1), entree, sl, tp, False, prix_stop=entree,
                           rr_min=S3_RR, A=A)

    # ............................................................ setup 2 : sweep et retour
    def _setup_sweep(self, i, j, A, zones_j, accord, struct, biais):
        self._i = i
        x = self.x
        if not x.cloture15[i] or j < 3:
            return None
        zones = [z for z in (x.zones15[j - 2] or []) if z[2] >= S2_POIDS]
        demi = struct != 0 and struct != biais  # structure et VWAP se contredisent -> taille / 2
        c_ = x.c15[j]
        for z in zones:
            bas, haut = z[0], z[1]
            for s in (j, j - 1):
                # long : mèche sous la zone de 0,2 à 1 A, puis clôture de retour au-dessus
                pen_l = bas - x.l15[s]
                if S2_SWEEP_MIN * A <= pen_l <= S2_SWEEP_MAX * A:
                    retour = (s == j and c_ > bas) or (s == j - 1 and x.c15[j - 1] <= bas and c_ > bas)
                    if retour and c_ > (x.h15[s] + x.l15[s]) / 2:
                        ext = x.l15[s:j + 1].min()
                        sl = ext - S2_MARGE_SL * A
                        tp = self._zone_suivante(zones_j, 1, haut, A)
                        if abs(c_ - bas) <= DIST_ZONE * A and not self._impulsion_contraire(j, 1, A):
                            o = self._ordre(1, "sweep", self._cle_zone(z), c_, sl, tp, demi, rr_min=S2_RR, A=A)
                            if o:
                                return o
                # short : mèche au-dessus de la zone, puis clôture de retour en dessous
                pen_h = x.h15[s] - haut
                if S2_SWEEP_MIN * A <= pen_h <= S2_SWEEP_MAX * A:
                    retour = (s == j and c_ < haut) or (s == j - 1 and x.c15[j - 1] >= haut and c_ < haut)
                    if retour and c_ < (x.h15[s] + x.l15[s]) / 2:
                        ext = x.h15[s:j + 1].max()
                        sl = ext + S2_MARGE_SL * A
                        tp = self._zone_suivante(zones_j, -1, bas, A)
                        if abs(c_ - haut) <= DIST_ZONE * A and not self._impulsion_contraire(j, -1, A):
                            o = self._ordre(-1, "sweep", self._cle_zone(z), c_, sl, tp, demi, rr_min=S2_RR, A=A)
                            if o:
                                return o
        return None
