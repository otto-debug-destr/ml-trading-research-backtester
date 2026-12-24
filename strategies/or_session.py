"""Or intraday — effet de session (SE). Protocole or-intraday-1.1.

- Jambe A (Asie, achat) : entrée 19:00 ET, sortie 07:30 heure de Londres.
- Jambe B (US, vente)   : entrée 08:00 ET, sortie 16:45 ET.
- SE_AB : les deux jambes, chacune avec sa propre taille (elles ne se chevauchent pas).
- SE_AB-T : chaque jambe seulement si son sens = tendance D1 (A si tendance +1, B si tendance -1).
Entrée et sortie purement horaires (sortie à la première bougie qui clôture à l'heure dite ou après).
Stop catastrophe 3 ATR14 H1 ; taille : 2 % du capital risqué au stop catastrophe.
Grille de sensibilité (dev) : décalage A ∈ {-30, 0, +30} min (entrée et sortie), B entrée ∈ {07:00, 08:00, 09:00}
x sortie ∈ {15:45, 16:45}.
"""
import numpy as np

from gold import protocole as P
from gold.base import LDN, NY, OrIntraday, _hhmm

_A, _B = P.S["SE_A"], P.S["SE_B"]
_SENS = {"achat": 1, "vente": -1}


class OrSession(OrIntraday):
    """Base effet de session (ne pas utiliser directement)."""
    nom = "Or intraday 1.1 - SE"
    jambes = ("A", "B")
    k_stop = float(_A["stop_catastrophe_atr_h1"])
    atr_stop = "A60"

    def params_defaut(self):
        return {"decalage_A": 0, "entree_B": _B["entree"]["heure"], "sortie_B": _B["sortie"]["heure"]}

    def preparer_strategie(self, d):
        k, p = self.k, self.p
        dec = int(p["decalage_A"])
        assert _A["entree"]["tz"] == NY and _A["sortie"]["tz"] == LDN and _B["entree"]["tz"] == NY
        self.entree = {"A": k.est(NY, _hhmm(_A["entree"]["heure"], dec)),
                       "B": k.est(NY, p["entree_B"])}
        self.sortie = {"A": k.apres(LDN, _hhmm(_A["sortie"]["heure"], dec)),
                       "B": k.apres(NY, p["sortie_B"])}
        self.sens = {"A": _SENS[_A["entree"]["sens"]], "B": _SENS[_B["entree"]["sens"]]}

    def regle_sortie(self, i, sens, info):
        return bool(self.sortie[info["jambe"]][i])

    def decision(self, i, pos):
        if pos is not None:
            return self.fermer("horaire") if self.regle_sortie(i, pos.sens, pos.info) else None
        for j in self.jambes:
            if self.entree[j][i]:
                s = self.sens[j]
                if self._peut_entrer(i, s) and not self.sortie[j][i]:
                    return self._ordre(i, s, info={"jambe": j})
        return None


class OrSessionA(OrSession):
    """SE_A : achat 19:00 ET -> 07:30 Londres."""
    nom = "Or intraday 1.1 - SE_A"
    variante = "SE_A"
    jambes = ("A",)


class OrSessionB(OrSession):
    """SE_B : vente 08:00 ET -> 16:45 ET."""
    nom = "Or intraday 1.1 - SE_B"
    variante = "SE_B"
    jambes = ("B",)


class OrSessionAB(OrSession):
    """SE_AB : les deux jambes."""
    nom = "Or intraday 1.1 - SE_AB"
    variante = "SE_AB"
    jambes = ("A", "B")


class OrSessionABT(OrSessionAB):
    """SE_AB-T : les deux jambes, chacune seulement dans le sens de la tendance D1."""
    nom = "Or intraday 1.1 - SE_AB-T"
    variante = "SE_AB-T"
    filtre_tendance = True
