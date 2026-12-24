"""Or intraday — NA (Noise Area, Zarattini, Aziz & Barbon 2024), adapté à l'or. Protocole or-intraday-1.1.

Référence d'ouverture : 08:00 heure de Londres. Zone de bruit = ouverture x (1 ± V x sigma), sigma = mouvement
moyen au même instant sur les 14 jours de trading précédents (gold/formules.zone_de_bruit).
- Décisions seulement sur les bougies qui clôturent à :00 ou :30 heure de Londres, à partir de ouverture + 30 min.
- Entrée achat si clôture > max(haut, prix moyen de session) ; vente si clôture < min(bas, prix moyen de session)
  (choix validé : évite d'entrer puis de sortir aussitôt par le stop suiveur). sigma inconnu -> pas d'entrée.
- Stop suiveur : long sort si clôture < max(haut, prix moyen) ; short sort si clôture > min(bas, prix moyen),
  calculé sur ce qui est défini.
- Retournement en un ordre (le moteur ferme puis ouvre dans la même bougie).
- Pas de nouvelle entrée après 15:30 ET ; tout est fermé à 16:45 ET.
- Stop catastrophe 4 ATR14 M15 ; taille : 2 % du capital risqué au stop catastrophe.
- NA-T : seulement dans le sens de la tendance D1 ; un retournement contre la tendance devient une fermeture.
"""
import numpy as np

from gold import protocole as P
from gold.base import LDN, NY, OrIntraday

_S = P.S["NA"]


class OrNA(OrIntraday):
    """NA : momentum intraday sur la sortie de la zone de bruit, or M5."""
    nom = "Or intraday 1.1 - NA"
    variante = "NA"
    k_stop = float(_S["stop_catastrophe_atr_m15"])
    atr_stop = "A15"

    def params_defaut(self):
        return {"V": float(_S["V"]), "lookback_jours": int(_S["lookback_jours"])}

    def preparer_strategie(self, d):
        k, p = self.k, self.p
        ouv = P.H[_S["reference_ouverture"]]["heure"]
        z = k.zone(ouv, int(p["lookback_jours"]), float(p["V"]))
        self.haut, self.bas, self.tau = z["haut"], z["bas"], z["tau"]
        self.pm = k.prix_moyen(ouv)
        mn = k.minute_locale(LDN)
        self.verif = np.isin(mn, (0, 30)) & (np.nan_to_num(self.tau, nan=-1.0) >= 30)
        self.entree_ok = k.avant_ou_a(NY, _S["derniere_entree"]["heure"])
        self.forcee = k.apres(NY, _S["sortie_forcee"]["heure"])
        with np.errstate(invalid="ignore"):
            self.lim_long = np.fmax(self.haut, self.pm)     # max sur ce qui est défini
            self.lim_short = np.fmin(self.bas, self.pm)

    def _signal(self, i):
        """+1 / -1 / 0 sur une bougie de vérification (zone définie)."""
        if not self.verif[i] or not np.isfinite(self.haut[i]):
            return 0
        c = self.cl[i]
        if c > self.lim_long[i]:
            return 1
        if c < self.lim_short[i]:
            return -1
        return 0

    def regle_sortie(self, i, sens, info):
        if self.forcee[i]:
            return True
        if not self.verif[i]:
            return False
        c = self.cl[i]
        if sens == 1:
            return bool(np.isfinite(self.lim_long[i]) and c < self.lim_long[i])
        return bool(np.isfinite(self.lim_short[i]) and c > self.lim_short[i])

    def decision(self, i, pos):
        if self.forcee[i]:
            return self.fermer("16:45 ET") if pos is not None else None
        sig = self._signal(i)
        entree = sig != 0 and bool(self.entree_ok[i]) and self._peut_entrer(i, sig)
        if pos is not None:
            if entree and sig == -pos.sens:
                return self._ordre(i, sig)                 # retournement (1 ordre)
            if self.regle_sortie(i, pos.sens, pos.info):
                return self.fermer("stop suiveur")
            return None
        return self._ordre(i, sig) if entree else None


class OrNAT(OrNA):
    """NA-T : NA filtrée par la tendance D1 (trades seulement dans le sens de la tendance)."""
    nom = "Or intraday 1.1 - NA-T"
    variante = "NA-T"
    filtre_tendance = True
