"""Or intraday — EOD : momentum de fin de séance COMEX (Baltussen, Da, Lammers & Martens, JFE 2021).
Protocole or-intraday-1.1.

Settlement COMEX de l'or = 13:30 heure de New York (vérifié sur cmegroup.com : Gold 13:29:00-13:30:00 ET).
- r_ROD = prix(settlement - 30 min, aujourd'hui) / prix(settlement, jour de trading précédent) - 1,
  prix(X) = clôture de la bougie M5 qui CLÔTURE à X. « Veille » = dernier jour de trading NON FÉRIÉ précédent qui a
  une bougie de 13:30 ET (décision du 20/11/2026, calendrier COMEX).
- Entrée à settlement - 30 min (13:00 ET) : achat si r_ROD > 0, vente si r_ROD < 0, rien si r_ROD == 0.
- Sortie au settlement (13:30 ET) : première bougie qui clôture à 13:30 ou après.
- Stop catastrophe 3 ATR14 M15 ; taille : 2 % du capital risqué au stop catastrophe.
- EOD-T : seulement si sens = tendance D1.
Grille de sensibilité (dev) : fenêtre ∈ {30, 60} min (signal, entrée et sortie décalés d'autant).
"""
import numpy as np

from gold import protocole as P
from gold.base import NY, OrIntraday, _hhmm

_S = P.S["EOD"]
_SETTLE = P.H["settlement_comex_or"]


class OrEOD(OrIntraday):
    """EOD : suit le rendement du reste de la journée (depuis le settlement de la veille) pendant la dernière
    demi-heure avant le settlement COMEX."""
    nom = "Or intraday 1.1 - EOD"
    variante = "EOD"
    k_stop = float(_S["stop_catastrophe_atr_m15"])
    atr_stop = "A15"

    def params_defaut(self):
        return {"fenetre_minutes": 30}

    def preparer_strategie(self, d):
        k = self.k
        assert _SETTLE["tz"] == NY
        settle = _SETTLE["heure"]
        entree = _hhmm(settle, -int(self.p["fenetre_minutes"]))
        self.est_entree = k.est(NY, entree)
        self.sortie = k.apres(NY, settle)
        est_settle = k.est(NY, settle)
        # Prix de settlement par jour de trading (clôture de la bougie qui clôture à 13:30 ET), NaN si absente
        px_jour = np.full(len(k.jours), np.nan)
        ii = np.flatnonzero(est_settle)
        px_jour[k.jt_i[ii]] = k.c[ii]
        # Settlement de « la veille » = dernier jour de trading NON FÉRIÉ précédent qui a une bougie de 13:30 ET
        # (décision du 20/11/2026, calendrier COMEX : pas de settlement normal un jour férié écourté).
        px_ok = np.where(k.ferie_jour, np.nan, px_jour)
        dernier = np.full(len(px_ok), np.nan)
        vu = np.nan
        for j in range(len(px_ok)):
            dernier[j] = vu                      # strictement avant le jour j
            if np.isfinite(px_ok[j]):
                vu = px_ok[j]
        self.settle_veille = dernier[k.jt_i]

    def r_rod(self, i):
        return self.cl[i] / self.settle_veille[i] - 1

    def regle_sortie(self, i, sens, info):
        return bool(self.sortie[i])

    def decision(self, i, pos):
        if pos is not None:
            return self.fermer("settlement") if self.sortie[i] else None
        if not self.est_entree[i]:
            return None
        r = self.r_rod(i)
        if not np.isfinite(r) or r == 0:
            return None
        s = 1 if r > 0 else -1
        if self._peut_entrer(i, s) and not self.sortie[i]:
            return self._ordre(i, s, info={"r_rod": float(r)})
        return None


class OrEODT(OrEOD):
    """EOD-T : EOD filtrée par la tendance D1."""
    nom = "Or intraday 1.1 - EOD-T"
    variante = "EOD-T"
    filtre_tendance = True
