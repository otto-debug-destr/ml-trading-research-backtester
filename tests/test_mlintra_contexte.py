"""Étape 3 : contexte économique — dates de disponibilité, annonces, dollar sans la paire tradée."""
import pandas as pd
import pytest

from mlintra import contexte as C
from mlintra import protocole as P
from mlintra.table import construire_marche


def test_annonces_heure_new_york_avec_ete():
    a = C.annonces()
    cpi_hiver = a[(a["type"] == "CPI") & (a["jour"] == pd.Timestamp("2012-01-19").date())]["t"].iloc[0]
    nfp_ete = a[(a["type"] == "NFP") & (a["jour"] == pd.Timestamp("2010-07-02").date())]["t"].iloc[0]
    assert (cpi_hiver.hour, cpi_hiver.minute) == (13, 30)
    assert (nfp_ete.hour, nfp_ete.minute) == (12, 30)
    assert a["jour"].min() < pd.Timestamp("2005-02-01").date()
    # 8 réunions FOMC programmées par an (2005-2011 complétées)
    f = a[a["type"] == "FOMC"]
    assert f.groupby(pd.to_datetime(f["jour"]).dt.year).size().loc[2005:2011].eq(8).all()


def test_bougie_annonce_contient_l_heure():
    a = C.annonces()
    b = C.bougies_annonce(a)
    assert pd.Timestamp("2012-01-19 13:00", tz="UTC") in b


@pytest.fixture(scope="module")
def trades_ctx():
    p = P.charger()
    out = []
    for m in ("EURUSD", "USDJPY", "Or"):
        cfg = p["donnees"]["marches"][m]
        t = construire_marche(m, cfg, p)
        out.append(t[(pd.to_datetime(t["jour"]) >= "2010-01-01") & (pd.to_datetime(t["jour"]) < "2011-01-01")])
    return C.ajouter_contexte(pd.concat(out, ignore_index=True))


def test_aucune_donnee_economique_posterieure_a_l_entree(trades_ctx):
    t = trades_ctx
    assert t["dispo_max"].notna().all()
    assert (t["dispo_max"] <= t["t_entree"]).all()
    for c in [c for c in t.columns if c.startswith("dispo_")]:
        ok = t[c].isna() | (t[c] <= t["t_entree"])
        assert ok.all(), c


def test_dollar_sans_la_paire_tradee(trades_ctx):
    t = trades_ctx
    # pour EURUSD, l'indice ne contient que USDJPY : corrélation avec le propre rendement d'EURUSD faible
    e = t[t["marche"] == "EURUSD"]
    assert abs(e["v_usd_z1h"].corr(e["v_r_1h"])) < 0.5
    assert t["v_usd_z1h"].notna().mean() > 0.95


def test_decalages_par_serie():
    tables = C.macro_quotidienne()
    noms = {[c for c in t.columns if c.startswith("dispo_")][0][6:] for t in tables}
    assert noms == set(C.DECALAGES)
    assert C.DECALAGES["DGS10"] == 3 and C.DECALAGES["DCOILWTICO"] == 8 and C.DECALAGES["VIXCLS"] == 2
