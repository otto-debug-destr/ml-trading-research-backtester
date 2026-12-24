"""Tests de non-régression du correctif v2 (n° 2 à 5 du correctif ; le n° 1 demande les bougies du 10/11/2026)."""
import numpy as np
import pandas as pd

from xau import v2


def test_rr_cap():  # n° 3
    f = v2.filtres(1, 100.0, 99.0, 104.0, (98.0, 99.5, 4), 5.0, 0.1, [0, 0, 0], 10 * 60, 1, "retest")
    assert f["rr_cap"] is False or f["rr_cap"] == False


def test_session_cut():  # n° 4 (10/11/2026 = mardi)
    assert v2.session_autorise(8 * 60 + 30, 1, "sweep") is False
    assert v2.session_autorise(9 * 60 + 5, 1, "sweep") is True
    assert v2.session_autorise(12 * 60, 1, "sweep") is False
    assert v2.session_autorise(12 * 60, 1, "retest") is True


def test_sweep_confirmation():  # n° 5
    atr, zone = 6.0, (4030.0, 4033.0, 4)
    X = 4036.0
    sw = (4034.0, X, zone[0] - 0.5 * atr, 4031.0)
    assert v2.sweep(sw, (4031, 4040, 4030, X - 1), [4034, 4035], zone, atr) is None
    r = v2.sweep(sw, (4031, 4040, 4030, X + 1), [4034, 4035], zone, atr)
    assert r is not None and r[0] == 1 and r[1] == X + 1
    assert r[2] == sw[2] - 0.5 * atr


def test_cible_repli_2R():
    zones = [(130.0, 131.0, 3)]
    assert v2.cible(zones, 1, 100.0, 99.0, 1.0) == 102.0      # zone à ~30 R -> repli 2 R
    assert abs(v2.cible([(102.0, 103.0, 3)], 1, 100.0, 99.0, 1.0) - 101.7) < 1e-9


def test_zones_sans_regard_futur():  # n° 2
    rng = np.random.default_rng(3)
    n = 600
    c = 4000 + np.cumsum(rng.normal(0, 3, n))
    o = np.r_[c[0], c[:-1]]
    h, l = np.maximum(o, c) + 1, np.minimum(o, c) - 1
    A = np.full(n, 5.0)
    date = pd.date_range("2026-01-05", periods=n, freq="15min").normalize().to_numpy()
    pdh, pdl = np.full(n, 4010.0), np.full(n, 3990.0)
    ah, ab = np.full(n, 4005.0), np.full(n, 3995.0)
    complet = v2.zones_v2(o, h, l, c, A, date, pdh, pdl, ah, ab)
    for k in (250, 400, 550):
        coupe = v2.zones_v2(o[:k], h[:k], l[:k], c[:k], A[:k], date[:k], pdh[:k], pdl[:k], ah[:k], ab[:k])
        assert coupe[k - 1] == complet[k - 1]
