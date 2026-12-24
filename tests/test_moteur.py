import numpy as np
import pandas as pd
import pytest

from bt.moteur import Strategie, simuler, verifier_futur
from bt import ind


def bougies(ohlc, hs=0.0):
    d = pd.DataFrame(ohlc, columns=["open", "high", "low", "close"], dtype=float)
    d["t"] = pd.date_range("2020-01-01", periods=len(d), freq="D")
    d["jour"] = d.t
    d["demi_spread"] = hs
    return d


def aleatoire(n=800, graine=0):
    rng = np.random.default_rng(graine)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    o = np.r_[100, c[:-1]] * np.exp(rng.normal(0, 0.002, n))
    return bougies(np.c_[o, np.maximum(o, c) * 1.004, np.minimum(o, c) * 0.996, c], hs=0.0001)


def faire(fonction_bougie):
    class S(Strategie):
        def bougie(self, i, pos):
            return fonction_bougie(self, i, pos)
    return S


def test_ordre_au_marche_a_l_ouverture_suivante():
    d = bougies([[100, 101, 99, 100], [102, 103, 101, 102], [104, 105, 103, 104]])
    S = faire(lambda s, i, pos: s.acheter() if i == 0 else None)
    r = simuler(S, d)
    t = r.trades[0]
    assert t["prix_entree"] == 102
    assert t["prix_sortie"] == 104 and t["motif"] == "fin des données"


def test_stop_prioritaire_si_stop_et_objectif_meme_bougie():
    d = bougies([[100, 100, 100, 100], [100, 100.5, 99.5, 100], [100, 110, 90, 100], [100, 100, 100, 100]])
    S = faire(lambda s, i, pos: s.acheter(stop=95, objectif=105) if i == 0 else None)
    r = simuler(S, d)
    assert r.trades[0]["motif"] == "stop" and r.trades[0]["prix_sortie"] == 95


def test_gap_sous_le_stop_sortie_a_l_ouverture():
    d = bougies([[100, 100, 100, 100], [100, 101, 99, 100], [90, 91, 89, 90], [90, 90, 90, 90]])
    S = faire(lambda s, i, pos: s.acheter(stop=95) if i == 0 else None)
    r = simuler(S, d)
    assert r.trades[0]["prix_sortie"] == 90


def test_stop_entree_execute_seulement_si_touche():
    d = bougies([[100, 100, 100, 100], [100, 101, 99, 100], [100, 106, 99, 105], [105, 105, 105, 105]])
    S = faire(lambda s, i, pos: s.acheter(prix_stop=105) if pos is None and i < 2 else None)
    r = simuler(S, d)
    assert len(r.trades) == 1 and r.trades[0]["prix_entree"] == 105
    assert r.trades[0]["entree"] == d.t[2]


def test_frais_aller_retour():
    d = bougies([[100, 100, 100, 100]] * 4, hs=0.001)
    S = faire(lambda s, i, pos: s.acheter(taille=2.0) if i == 0 else (s.fermer() if i == 1 else None))
    r = simuler(S, d)
    assert r.pnl.sum() == pytest.approx(-2 * 2.0 * 0.001)
    assert r.trades[0]["pnl"] == pytest.approx(-2 * 2.0 * 0.001)


def test_taille_par_risque():
    d = bougies([[100, 100, 100, 100], [100, 100, 100, 100], [100, 100, 90, 95], [95, 95, 95, 95]])
    S = faire(lambda s, i, pos: s.acheter(risque=0.01, stop=98) if i == 0 else None)
    r = simuler(S, d)
    assert r.trades[0]["pnl"] == pytest.approx(-0.01)  # stop touché = perte de 1 % du capital


def test_pnl_coherent_avec_trades():
    d = aleatoire()

    class Croisement(Strategie):
        def preparer(self, d):
            d["a"], d["b"] = ind.sma(d.close, 10), ind.sma(d.close, 30)

        def bougie(self, i, pos):
            c = self.c
            if c.a[i] > c.b[i] and (pos is None or pos.sens == -1):
                return self.acheter(stop=c.close[i] * 0.97)
            if c.a[i] < c.b[i] and (pos is None or pos.sens == 1):
                return self.vendre()
    r = simuler(Croisement, d)
    assert r.pnl.sum() == pytest.approx(sum(t["pnl"] for t in r.trades))


def test_detecteur_attrape_la_triche():
    d = aleatoire()

    class Tricheuse(Strategie):
        def position_cible(self, d):
            return np.sign(d.close.shift(-1) - d.close)  # regarde la clôture de demain

    class Honnete(Strategie):
        def position_cible(self, d):
            return np.sign(d.close - ind.sma(d.close, 20))

    assert verifier_futur(Tricheuse, d)[0] is False
    assert verifier_futur(Honnete, d)[0] is True


def test_detecteur_attrape_normalisation_sur_tout_l_historique():
    d = aleatoire()

    class Tricheuse2(Strategie):
        def position_cible(self, d):
            return np.sign(d.close - d.close.mean())  # moyenne de TOUTE la série = futur
    assert verifier_futur(Tricheuse2, d)[0] is False


def test_detecteur_attrape_lecture_bougie_suivante():
    d = aleatoire()

    class Tricheuse3(Strategie):
        def preparer(self, d):
            d["mm"] = ind.sma(d.close, 20)

        def bougie(self, i, pos):
            c = self.c
            if pos is None and c.close[i] > c.mm[i] and c.close[min(i + 1, len(c.close) - 1)] > c.close[i]:
                return self.acheter(stop=c.close[i] * 0.98, objectif=c.close[i] * 1.02)
    assert verifier_futur(Tricheuse3, d)[0] is False


def test_ordre_avec_nan_est_rejete():
    d = bougies([[100, 100, 100, 100], [100, 101, 99, 100], [100, 101, 99, 100]])
    S = faire(lambda s, i, pos: s.acheter(prix_stop=float("nan"), stop=95) if i == 0 else None)
    assert simuler(S, d).trades == []


def test_sortie_partielle():
    d = bougies([[100, 100, 100, 100], [100, 100, 100, 100], [110, 110, 110, 110],
                 [120, 120, 120, 120], [120, 120, 120, 120]])
    S = faire(lambda s, i, pos: s.acheter(taille=1.0, info={"setup": "x"}) if i == 0 else (
        s.reduire(0.5, stop=105) if i == 1 else (s.fermer() if i == 2 else None)))
    r = simuler(S, d)
    assert len(r.trades) == 1
    assert r.trades[0]["pnl"] == pytest.approx(0.5 * 0.10 + 0.5 * 0.20)
    assert r.trades[0]["setup"] == "x" and r.trades[0]["stop_final"] == 105
    assert r.pnl.sum() == pytest.approx(r.trades[0]["pnl"])


def test_mfe_mae_jusqu_au_prix_de_sortie():
    # achat à 100 ; bougie suivante monte à 104 et descend à 97 ; puis stop touché à 95 dans une bougie qui va à 90
    d = bougies([[100, 100, 100, 100], [100, 104, 97, 101], [99, 99, 90, 92], [92, 92, 92, 92]])
    S = faire(lambda s, i, pos: s.acheter(stop=95, objectif=110) if i == 0 else None)
    t = simuler(S, d).trades[0]
    assert t["plus_haut"] == 104 and t["plus_bas"] == 95   # pas 90 : on est sorti à 95
    assert t["stop_initial"] == 95 and t["objectif_initial"] == 110


def test_glissement_pas_sur_limite_ni_objectif():
    d = bougies([[100, 100, 100, 100], [100, 100, 98, 99], [99, 103, 99, 102], [102, 102, 102, 102]])
    d["glissement"] = 0.01
    S = faire(lambda s, i, pos: s.acheter(taille=1.0, prix_limite=98.5, stop=90, objectif=102) if i == 0 else None)
    t = simuler(S, d).trades[0]
    assert t["prix_entree"] == 98.5 and t["motif"] == "objectif"
    assert t["pnl"] == pytest.approx(1.0 * (102 / 98.5 - 1))      # aucun glissement payé
    S2 = faire(lambda s, i, pos: s.acheter(taille=1.0) if i == 0 else (s.fermer() if i == 1 else None))
    t2 = simuler(S2, d).trades[0]
    assert t2["pnl"] == pytest.approx((99 / 100 - 1) - 2 * 0.01)  # marché + sortie signal : glissement x2
