import numpy as np
import pandas as pd
import pytest

from algo_ia.variables import construire, VARIABLES
from algo_ia.backtest import rendements, signal_depuis_proba
from algo_ia.modeles import walk_forward


def faux_panel(n=900, graine=1):
    rng = np.random.default_rng(graine)
    dates = pd.bdate_range("2008-01-01", periods=n)
    lignes = []
    for m in ["S&P 500", "EUR/USD"]:
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
        o = c * np.exp(rng.normal(0, 0.002, n))
        h = np.maximum(o, c) * 1.003
        l = np.minimum(o, c) * 0.997
        lignes.append(pd.DataFrame({"Date": dates, "marche": m, "open": o, "high": h, "low": l,
                                    "close": c, "spread_bps": 1.0}))
    return pd.concat(lignes, ignore_index=True)


def faux_macro(dates):
    rng = np.random.default_rng(2)
    m = pd.DataFrame(index=dates)
    for c in ["VIXCLS", "DGS10", "T10Y2Y", "BAA10Y", "DTWEXBGS"]:
        m[c] = 50 + np.cumsum(rng.normal(0, 1, len(dates)))
    return m


def test_variables_ne_voient_pas_le_futur():
    p = faux_panel()
    macro = faux_macro(pd.bdate_range("2007-06-01", "2012-12-31"))
    t1, _ = construire(p, macro)
    coupure = p.Date.sort_values().unique()[600]
    p2 = p.copy()
    futur = p2.Date > coupure
    for k in ["open", "high", "low", "close"]:
        p2.loc[futur, k] *= 3.0  # on bouleverse le futur
    macro2 = macro.copy()
    macro2.loc[macro2.index > coupure] *= -5
    t2, _ = construire(p2, macro2)
    a = t1[t1.Date <= coupure].set_index(["marche", "Date"])[VARIABLES]
    b = t2[t2.Date <= coupure].set_index(["marche", "Date"])[VARIABLES]
    pd.testing.assert_frame_equal(a, b)


def test_cible_est_ouverture_t1_vers_t2():
    p = faux_panel(300)
    macro = faux_macro(pd.bdate_range("2007-06-01", "2010-12-31"))
    t, _ = construire(p, macro)
    g = t[t.marche == "EUR/USD"].reset_index(drop=True)
    i = 100
    attendu = g.open[i + 2] / g.open[i + 1] - 1
    assert g.rend_pos[i] == pytest.approx(attendu)


def test_frais_demi_spread_sur_changement():
    p = faux_panel(300)
    macro = faux_macro(pd.bdate_range("2007-06-01", "2010-12-31"))
    t, _ = construire(p, macro)
    sig = pd.Series(1.0, index=t.index)
    port_frais, det = rendements(t, sig)
    port_sans, _ = rendements(t, sig, mult_frais=0.0)
    # Signal constant : frais seulement à l'entrée et quand la taille (vol) bouge -> petits mais > 0.
    assert (port_sans - port_frais).sum() > 0
    assert det["frais"].sum() < det["brut"].abs().sum()


def test_signal_borne():
    p = np.array([0.0, 0.45, 0.5, 0.52, 0.55, 1.0])
    s = signal_depuis_proba(p)
    assert list(s) == pytest.approx([-1, -1, 0, 0.4, 1, 1])


def test_walk_forward_ne_predit_pas_annee_entrainement():
    p = faux_panel(1500)
    macro = faux_macro(pd.bdate_range("2007-06-01", "2015-12-31"))
    t, _ = construire(p, macro)
    proba = walk_forward(t, [2012], "logit")
    predit = t.Date[proba.notna()]
    assert predit.min() >= pd.Timestamp("2012-01-01")
    assert predit.max() < pd.Timestamp("2013-01-01")
