from bt.moteur import Strategie
from bt import ind


class CroisementMM(Strategie):
    """Exemple simple : acheté quand la moyenne 50 jours est au-dessus de la 200 jours, vendu sinon."""
    nom = "Exemple - croisement MM 50/200"
    unite = "1d"

    def position_cible(self, d):
        rapide, lente = ind.sma(d.close, 50), ind.sma(d.close, 200)
        return (rapide > lente).astype(int) * 2 - 1
