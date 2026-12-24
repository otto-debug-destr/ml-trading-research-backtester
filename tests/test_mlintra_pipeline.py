"""Étape 4 : découpages, modèles, portefeuille, statistiques, garde-fous, contrôles anti-fuite."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mlintra import decoupage as D
from mlintra import modeles as M
from mlintra import porte0 as P0
from mlintra import portefeuille as PF
from mlintra import stats as ST
from mlintra import zones as Z


def _jours(debut="2006-01-02", fin="2016-12-30"):
    j = pd.bdate_range(debut, fin)
    return pd.Series(np.repeat(j.date, 3))


# ------------------------------------------------------------------ découpages
def test_marche_en_avant_chronologie_et_purge():
    j = _jours()
    for a in range(2009, 2017):
        m = D.marche_en_avant(j, a)
        jj = pd.to_datetime(j)
        assert jj[m["train"]].max() < pd.Timestamp(f"{a - 1}-01-01") - pd.Timedelta(days=0)
        assert (jj[m["cal"]].dt.year == a - 1).all() and (jj[m["val"]].dt.year == a).all()
        assert jj[m["cal"]].max() < pd.Timestamp(f"{a}-01-01") - pd.Timedelta(days=1) + pd.Timedelta(hours=1)
        assert not (m["train"] & m["val"]).any() and not (m["cal"] & m["val"]).any()


def test_cpcv_15_combinaisons_5_chemins_couverture():
    j = _jours()
    b = D.blocs_cpcv(j)
    assert set(b) == set(range(6))
    combos = D.combinaisons_cpcv()
    assert len(combos) == 15
    ch = D.chemins_cpcv()
    assert len(ch) == 5 and all(sorted(c) == list(range(6)) for c in ch)
    for c in combos:
        m = D.masques_cpcv(j, b, c)
        jj = pd.to_datetime(j)
        assert not (m["train"] & m["val"]).any() and not (m["cal"] & m["val"]).any()
        assert not (m["train"] & m["cal"]).any()
        # calibration contiguë et postérieure à tout l'entraînement, avec 30 jours ouvrés d'écart
        assert jj[m["train"]].max() + pd.offsets.BDay(30) <= jj[m["cal"]].min() + pd.Timedelta(days=1)
        # embargo : aucun entraînement dans les 30 jours ouvrés après un bloc test
        for t in c:
            fin = jj[b == t].max()
            proche = (jj > fin) & (jj <= fin + pd.offsets.BDay(30))
            assert not (m["train"] & proche).any()


def test_plis_internes_purges():
    j = _jours("2006-01-02", "2010-12-31")
    for pl in D.plis_internes(j):
        assert not (pl["train"] & pl["val"]).any()


# ------------------------------------------------------------------ portefeuille
def test_multiplicateur_et_decision():
    assert PF.multiplicateur([0.5])[0] == 0.0
    assert 0 < PF.multiplicateur([0.6])[0] < PF.multiplicateur([0.7])[0] < 1
    m = PF.decisions(np.array([0.52, 0.58, 0.9]), 0.55, np.array([0.0, 0.2, 0.1]))
    assert m[0] == 0 and m[1] == 0 and m[2] > 0          # sous le seuil ; désaccord > 0,15 ; ok


def _trades(n=50, ecart_h=0):
    t0 = pd.Timestamp("2020-01-06 08:00", tz="UTC")
    return pd.DataFrame({"t_entree": [t0 + pd.Timedelta(hours=ecart_h * k) for k in range(n)],
                         "t_sortie": [t0 + pd.Timedelta(hours=ecart_h * k + 5) for k in range(n)],
                         "sigma": 0.001, "pnl_net_frac": 0.001, "cout_spread_frac": 0.0001,
                         "cout_commission_frac": 0.0})


def test_plafond_de_levier_a_l_entree():
    t = _trades(50, 0)                                   # 50 trades ouverts en même temps
    l = PF.livre(t, np.ones(50))
    assert l["notionnel"].sum() <= PF.LEVIER_MAX * PF.CAPITAL + 1e-6
    l2 = PF.livre(t, np.ones(50), plafond=False)
    assert l2["notionnel"].sum() > PF.LEVIER_MAX * PF.CAPITAL
    l3 = PF.livre(t, np.ones(50), cout_mult=2.0)
    assert (l3["pnl_capital"] <= l["pnl_capital"] + 1e-15).all()


# ------------------------------------------------------------------ statistiques
def test_t_regroupe_moins_optimiste_que_naif():
    rng = np.random.default_rng(0)
    g = np.repeat(np.arange(200), 10)
    choc = np.repeat(rng.normal(0, 1, 200), 10)           # trades d'un même jour très liés
    x = 0.05 + choc + rng.normal(0, 0.1, 2000)
    mu, t = ST.t_regroupe(x, g)
    t_naif = x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))
    assert abs(t) < abs(t_naif) / 2


def test_sr0_et_barre_dsr():
    assert ST.sr0(0.01, 44) == pytest.approx(ST.sr0(0.25, 44))        # plancher V = 0,25
    assert 1.0 < ST.sr0(0.25, 44) < 1.4
    barre = ST.sharpe_minimal_pour_dsr(0.25, 44, len(pd.bdate_range("2017-01-01", "2021-12-31")))
    assert barre > ST.sr0(0.25, 44)


def test_pbo_sur_bruit_proche_de_la_moitie():
    rng = np.random.default_rng(3)
    R = rng.normal(0, 0.01, (2000, 12))
    c = ST.cscv(R, S=16, choisi=0)
    assert 0.25 < c["pbo"] < 0.75 and 0 <= c["proba_perte"] <= 1


# ------------------------------------------------------------------ modèles (données synthétiques apprenables)
def _synthetique(n_jours=400, graine=0):
    rng = np.random.default_rng(graine)
    j = pd.bdate_range("2010-01-04", periods=n_jours)
    lignes = []
    for d in j:
        for s in ("Asie", "Europe", "US"):
            x = rng.normal()
            lignes.append({"jour": d.date(), "session": s, "classe": "change", "sens": 1, "ete_us": 0,
                           "v_x": x, "v_bruit": rng.normal(), "v_trou": np.nan if rng.random() < 0.1 else rng.normal(),
                           "cible": int(x + rng.normal(0, 0.7) > 0)})
    return pd.DataFrame(lignes)


def test_modeles_apprennent_un_signal_et_restent_calibres():
    from sklearn.metrics import roc_auc_score
    t = _synthetique()
    tr, ca, va = t.iloc[:600], t.iloc[600:900], t.iloc[900:]
    o = M.entrainer_et_predire(tr, ca, va, n_arbres=40)
    for k in ("logistique", "foret", "extra_trees", "lightgbm", "vote_souple"):
        p = o[k]["val"]
        assert ((p >= 0.01) & (p <= 0.99)).all()
        assert roc_auc_score(va["cible"], p) > 0.75, k


def test_preparation_manquants_meme_politique():
    t = _synthetique(50)
    prep = M.Preparation().fit(t)
    X = prep.transform(t)
    assert not np.isnan(X).any() and "manque_v_trou" in prep.colonnes


def test_tirage_par_blocs_garde_les_blocs_entiers():
    t = _synthetique(30)
    b = M.blocs(t)
    assert len(np.unique(b)) == 90                       # 30 jours × 3 sessions


# ------------------------------------------------------------------ garde-fous
def _protocole_sans_gel(monkeypatch):
    from mlintra import protocole as P
    vrai = P.charger

    def faux(verifier=True):
        p = vrai(verifier)
        p["couts"].pop("figes", None)
        return p
    monkeypatch.setattr(P, "charger", faux)


def test_porte0_refusee_tant_que_couts_non_figes(monkeypatch):
    _protocole_sans_gel(monkeypatch)
    with pytest.raises(P0.CoutsNonFiges):
        P0.lancer()


def test_zone_A_refusee_tant_que_couts_non_figes(monkeypatch):
    _protocole_sans_gel(monkeypatch)
    with pytest.raises(Z.GardeFou):
        Z.zone_A(pd.DataFrame())


def test_couts_figes_dans_le_protocole():
    from mlintra import protocole as P
    c = P.charger()["couts"]
    assert c["figes"] is True and c["multiplicateur_spread"]["Nikkei"] > 1 and min(c["multiplicateur_spread"].values()) >= 1


def test_zone_B_refusee_sans_zone_A():
    if (Z.SORTIE / "zone_A.json").exists():
        pytest.skip("zone A déjà jouée")
    with pytest.raises(Z.GardeFou):
        Z.zone_B(pd.DataFrame())


def test_separation_detectee():
    t = pd.DataFrame({"jour": ["2010-01-04", "2010-01-04"], "session": ["US", "US"]})
    with pytest.raises(Z.GardeFou):
        Z._verifier_separation(t, {"train": np.array([True, False]), "cal": np.array([False, False]),
                                   "val": np.array([False, True])})


# ------------------------------------------------------------------ contrôles anti-fuite sur les vraies variables dev
@pytest.fixture(scope="module")
def dev_reduit():
    f = Path(__file__).resolve().parents[1] / "resultats" / "ml_intraday" / "trades_base.parquet"
    if not f.exists():
        pytest.skip("table non construite")
    t = pd.read_parquet(f)
    j = pd.to_datetime(t["jour"])
    return t[(j >= "2008-01-01") & (j < "2016-01-01") & t["marche"].isin(["EURUSD", "Or", "USDJPY"])].reset_index(drop=True)


def test_canari_detecte(dev_reduit):
    assert Z.controle_canari(dev_reduit, 2012) > 0.95


def test_cibles_melangees_rien_a_trouver(dev_reduit):
    r = Z.controle_cibles_melangees(dev_reduit, n=4, annees=(2011, 2013))
    assert abs(r["moyenne"]) < 1.0
