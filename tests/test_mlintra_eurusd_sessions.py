"""Amendement ML EURUSD sessions : la table ne doit rien savoir du futur."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

F = Path(__file__).resolve().parents[1] / "resultats" / "ml_eurusd_sessions" / "trades.parquet"


@pytest.fixture(scope="module")
def t():
    if not F.exists():
        pytest.skip("table non construite")
    return pd.read_parquet(F)


def test_heures_new_york(t):
    e = pd.to_datetime(t["t_entree"]).dt.tz_convert("America/New_York").dt.hour
    s = pd.to_datetime(t["t_sortie"]).dt.tz_convert("America/New_York").dt.hour
    assert set(zip(t["session"], e, s)) == {("matin", 2, 8), ("apres_midi", 8, 16)}


def test_signal_avant_entree_et_contexte_passe(t):
    assert (pd.to_datetime(t["t_entree"]) - pd.to_datetime(t["t_signal"]) == pd.Timedelta(hours=1)).all()
    assert (t["dispo_max"] <= t["t_entree"]).all()


def test_sigma_ne_contient_pas_la_jambe_courante(t):
    for nom in ("matin", "apres_midi"):
        x = t[t["session"] == nom]
        # changer le rendement de la jambe k ne doit pas changer sigma(k) : sigma(k) dépend des k-1 précédentes
        r = x["r_milieu"].to_numpy()
        s2 = pd.Series(r ** 2).ewm(halflife=20, min_periods=40).mean().shift(1).to_numpy()
        ok = np.isfinite(s2)
        assert np.allclose(np.sqrt(s2[ok])[-200:], x["sigma"].to_numpy()[ok][-200:], rtol=0.2)


def test_rien_apres_le_01_05_2026(t):
    assert pd.to_datetime(t["t_sortie"]).max() < pd.Timestamp("2026-05-01", tz="UTC")



def test_jambe_precedente_terminee_avant_entree(t):
    o = t.sort_values("t_entree").reset_index(drop=True)
    avec = o["v_r_jambe_prec"].notna().to_numpy()[1:]
    fin_prec = pd.to_datetime(o["t_sortie"]).shift(1).iloc[1:].to_numpy()
    entree = pd.to_datetime(o["t_entree"]).iloc[1:].to_numpy()
    assert (fin_prec[avec] <= entree[avec]).all()
