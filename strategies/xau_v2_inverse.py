"""TEST_INVERSE (point 5 de algo_v3_entries.py) : les signaux de la v2 (spreads broker) pris À L'ENVERS, au marché,
SL = ancien TP, TP = ancien SL, 0,5 % de risque ; la cassure (ordre stop) devient un ordre limite au même prix. Mesure seulement : pas de BE/partielle/trailing ni de stop temporel,
pas de coupe-circuit ; seule la clôture forcée 21:45 (19:00 vendredi) est gardée."""
import importlib.util
from pathlib import Path

_s = importlib.util.spec_from_file_location("_v2b_inv", Path(__file__).with_name("xau_intraday_v2_broker.py"))
_m = importlib.util.module_from_spec(_s)
_s.loader.exec_module(_m)


class XauV2Inverse(_m.XauIntradayV2Broker):
    """Signaux v2 inversés (mesure du contretemps de l'entrée sur confirmation)."""
    nom = "XAUUSD - test inverse v2 (mesure)"

    def _coupe_circuits(self, i):
        return None

    def _entrer(self, i, j, A):
        o = super()._entrer(i, j, A)
        if o is None:
            return None
        info = dict(o.info, setup=o.info["setup"] + "_inverse")
        f = self.vendre if o.type == "acheter" else self.acheter
        # Signal au marché -> inverse au marché. Ordre stop d'entrée en attente (cassure) -> ordre LIMITE au même
        # prix dans l'autre sens : on n'entre que si la cassure se produit, comme l'original.
        return f(risque=0.005, stop=o.objectif, objectif=o.stop, prix_limite=o.prix_stop, info=info)

    def _gerer(self, i, j, A, pos):
        if self.etat is None or self.etat["i"] != pos.i_entree:
            self.etat = {"i": pos.i_entree}
            self.consommes.add((pos.info or {}).get("cle"))
        mn, js = self.x.minute[i], self.x.jour_semaine[i]
        if (21 * 60 + 45 <= mn < 22 * 60) or (js == 4 and mn >= 19 * 60):
            return self.fermer("clôture forcée")
        return None
