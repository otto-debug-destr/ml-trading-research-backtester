from bt.moteur import Strategie
from bt import ind


class CassureAvecStop(Strategie):
    """Exemple bougie par bougie : achat à la cassure du plus haut 20 jours (ordre stop),
    stop à 2 ATR, objectif à 4 ATR, 1 % du capital risqué par trade. Miroir à la vente."""
    nom = "Exemple - cassure 20 j, stop 2 ATR"
    unite = "1d"

    def preparer(self, d):
        d["haut20"] = ind.plus_haut(d.high, 20)
        d["bas20"] = ind.plus_bas(d.low, 20)
        d["atr"] = ind.atr(d, 14)

    def bougie(self, i, pos):
        c = self.c
        if pos is not None:
            return None  # on laisse le stop ou l'objectif sortir
        a = c.atr[i]
        if a != a:  # pas encore assez d'historique (NaN)
            return None
        # Un seul ordre par bougie : on vise le côté le plus proche du prix.
        if c.haut20[i] - c.close[i] <= c.close[i] - c.bas20[i]:
            entree = c.haut20[i]
            return self.acheter(prix_stop=entree, stop=entree - 2 * a, objectif=entree + 4 * a, risque=0.01)
        entree = c.bas20[i]
        return self.vendre(prix_stop=entree, stop=entree + 2 * a, objectif=entree - 4 * a, risque=0.01)
