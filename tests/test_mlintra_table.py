"""Étape 2 du protocole ML intraday : sessions, cible triple barrière et TESTS ANTI-FUITE des variables."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from mlintra import protocole as P
from mlintra import sessions as S
from mlintra import table as T
from mlintra.donnees import FIN_UTILISABLE, charger_marche


def test_empreinte_du_protocole_verifiee():
    p = P.charger()
    assert p["version"] == "1.5" and p["statut"].startswith("GELÉ")


def test_sessions_heure_locale_et_ete():
    # hiver : Londres 08-14 = 08-14 UTC ; New York 09-16 = 14-21 UTC
    d, f = S.bornes("Europe", date(2024, 1, 10))
    assert (d.hour, f.hour) == (8, 14)
    d, f = S.bornes("US", date(2024, 1, 10))
    assert (d.hour, f.hour) == (14, 21)
    # été : Londres 07-13 UTC ; New York 13-20 UTC ; Tokyo toujours 00-07
    d, f = S.bornes("Europe", date(2024, 7, 10))
    assert (d.hour, f.hour) == (7, 13)
    d, f = S.bornes("US", date(2024, 7, 10))
    assert (d.hour, f.hour) == (13, 20)
    d, f = S.bornes("Asie", date(2024, 7, 10))
    assert (d.hour, f.hour) == (0, 7)
    # la session US finit toujours 1 h avant le rollover (17:00 New York)
    for j in (date(2024, 1, 10), date(2024, 7, 10)):
        assert S.limite_sortie_secours(j) < S.bornes("US", j)[1] + pd.Timedelta(hours=1)


def test_calendrier_sans_asie_du_lundi():
    c = S.calendrier(date(2024, 1, 8), date(2024, 1, 12))   # lundi → vendredi
    assert not ((c["session"] == "Asie") & (pd.to_datetime(c["jour"]).dt.weekday == 0)).any()
    assert len(c) == 5 * 3 - 1


def test_fin_de_mois():
    j = pd.Series([date(2024, 1, 30), date(2024, 1, 31), date(2024, 1, 29), date(2024, 2, 1)])
    assert T._fin_de_mois(j).tolist() == [1, 1, 0, 0]


def _barres(bid_ohlc, spread=0.0002):
    b = np.array(bid_ohlc, dtype=float)
    return (b[:, 0], b[:, 1], b[:, 2], b[:, 0] + spread, b[:, 1] + spread, b[:, 2] + spread, np.full(len(b), spread))


def test_barriere_meme_bougie_compte_le_stop():
    arr = _barres([[1.0, 1.0, 1.0, 1.0], [1.0, 1.05, 0.95, 1.0]])
    j, prix, motif, ambigu = T._simuler(1, arr, 1, 1, 1.0, 0.01, 0.5)
    assert motif == "stop" and ambigu == 1 and prix < 1.0


def test_barriere_ouverture_au_dela_du_stop():
    arr = _barres([[1.0, 1.001, 0.999, 1.0], [0.97, 0.98, 0.96, 0.97]])
    j, prix, motif, _ = T._simuler(1, arr, 0, 1, 1.0, 0.01, 0.5)
    assert motif == "stop_ouverture" and prix == pytest.approx(0.97 - 0.5 * 0.0002)


def test_barriere_ouverture_au_dela_de_l_objectif_vente():
    # vente : barrières sur l'ask ; l'ask ouvre sous l'objectif → sortie à cette ouverture
    arr = _barres([[1.0, 1.001, 0.999, 1.0], [0.95, 0.96, 0.94, 0.95]])
    j, prix, motif, _ = T._simuler(-1, arr, 0, 1, 1.0, 0.01, 0.5)
    assert motif == "objectif_ouverture" and prix == pytest.approx(0.95 + 0.0002)


@pytest.fixture(scope="module")
def eurusd():
    d = charger_marche("eurusd-h1")
    return d[(d.index >= "2009-01-01") & (d.index < "2012-01-01")]


def test_pas_de_donnees_apres_avril_2026():
    d = charger_marche("xauusd-h1", debut="2026-03-01")
    assert d.index.max() < FIN_UTILISABLE


@pytest.mark.parametrize("coupure", ["2010-06-15 10:00", "2011-03-02 17:00", "2011-10-20 03:00"])
def test_fuite_variables_insensibles_au_futur(eurusd, coupure):
    """Tronquer les données à la coupure ne change AUCUNE variable des trades entrés avant la coupure."""
    p = P.charger()
    cfg = p["donnees"]["marches"]["EURUSD"]
    c = pd.Timestamp(coupure, tz="UTC")
    complet = T.construire_marche("EURUSD", cfg, p, d=eurusd)
    tronque = T.construire_marche("EURUSD", cfg, p, d=eurusd[eurusd.index < c])
    a = complet[complet["t_entree"] < c].set_index(["t_entree"])
    b = tronque[tronque["t_entree"] < c].set_index(["t_entree"])
    assert len(a) > 100 and a.index.equals(b.index), "les mêmes trades doivent exister"
    cols = [k for k in a.columns if k.startswith("v_")] + ["sigma", "sens", "t_signal", "prix_entree"]
    pd.testing.assert_frame_equal(a[cols], b[cols])


def test_fuite_futur_bruite_ne_change_rien(eurusd):
    """Remplacer tous les prix après la coupure par du bruit ne change aucune variable avant la coupure."""
    p = P.charger()
    cfg = p["donnees"]["marches"]["EURUSD"]
    c = pd.Timestamp("2011-01-12 12:00", tz="UTC")
    rng = np.random.default_rng(0)
    bruit = eurusd.copy()
    apres = bruit.index >= c
    f = rng.uniform(0.9, 1.1, apres.sum())
    for col in ("bo", "bh", "bl", "bc", "ao", "ah", "al", "ac", "mo", "mh", "ml", "mc"):
        bruit.loc[apres, col] = bruit.loc[apres, col].to_numpy() * f
    a = T.construire_marche("EURUSD", cfg, p, d=eurusd)
    b = T.construire_marche("EURUSD", cfg, p, d=bruit)
    a = a[a["t_entree"] < c].set_index("t_entree")
    b = b[b["t_entree"] < c].set_index("t_entree")
    cols = [k for k in a.columns if k.startswith("v_")] + ["sigma"]
    pd.testing.assert_frame_equal(a[cols], b[cols])


def test_cible_coherente(eurusd):
    p = P.charger()
    t = T.construire_marche("EURUSD", p["donnees"]["marches"]["EURUSD"], p, d=eurusd)
    assert (t["t_entree"] > t["t_signal"]).all() and (t["t_sortie"] >= t["t_entree"]).all()
    assert ((t["pnl_net_frac"] > 0) == (t["cible"] == 1)).all()
    # le coût (spread + commission) sépare exactement le brut du net
    ecart = t["pnl_brut_frac"] - t["cout_spread_frac"] - t["cout_commission_frac"] - t["pnl_net_frac"]
    assert ecart.abs().max() < 1e-12
    assert set(t["motif_sortie"]) <= {"stop", "objectif", "stop_ouverture", "objectif_ouverture",
                                      "temps", "temps_secours", "temps_cloture"}
