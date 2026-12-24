"""ML momentum mensuel : aucune variable ne doit dépendre de données postérieures à l'entrée."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mlintra import ml_momentum as MM
from mlintra import protocole as P
from mlintra.donnees import charger_marche

F = Path(__file__).resolve().parents[1] / "resultats" / "ml_momentum" / "trades.parquet"


@pytest.fixture(scope="module")
def t():
    if not F.exists():
        pytest.skip("table non construite")
    return pd.read_parquet(F)


def test_protocole_gele():
    MM._verifier_protocole()


def test_entree_fin_de_mois_sortie_mois_suivant(t):
    h = pd.Timedelta(hours=1)
    e, s = pd.to_datetime(t["t_entree"]) - h, pd.to_datetime(t["t_sortie"]) - h          # ouverture des bougies
    assert ((s.dt.to_period("M") - e.dt.to_period("M")).apply(lambda x: x.n) == 1).all()
    assert (t["dispo_max"] <= t["t_entree"]).all()
    assert pd.to_datetime(t["t_sortie"]).max() <= pd.Timestamp("2026-05-01", tz="UTC")


def test_sens_egal_signe_12_mois(t):
    assert (np.sign(t["v_r_12m"]) == t["sens"]).all()


@pytest.mark.parametrize("marche,k", [("EURUSD", 40), ("Or", 90), ("SP500", 20)])
def test_troncature(monkeypatch, t, marche, k):
    p = P.charger()
    cfg = p["donnees"]["marches"][marche]
    plein = MM.construire_marche(marche, cfg, p)
    ref = plein.iloc[k]
    d = charger_marche(cfg["fichier"])
    coupe = d[d.index < pd.Timestamp(ref["t_sortie"])]          # rien après la clôture de sortie du trade k
    monkeypatch.setattr(MM, "charger_marche", lambda _f: coupe)
    tronq = MM.construire_marche(marche, cfg, p)
    assert len(tronq) == k + 1
    v = [c for c in plein.columns if c.startswith("v_")] + ["sens", "sigma", "prix_entree"]
    a, b = tronq.iloc[k][v].astype(float), ref[v].astype(float)
    assert np.allclose(a, b, equal_nan=True), (a - b)[~np.isclose(a, b, equal_nan=True)]
