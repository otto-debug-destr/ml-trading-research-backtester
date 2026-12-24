"""Phase 7 : le signal et la taille d'un trade ne dépendent que des clôtures jusqu'à l'entrée incluse."""
import numpy as np
import pandas as pd
import pytest

from mlintra import futures_larges_phase7 as F7


@pytest.mark.parametrize("marche,k", [("ZN", 60), ("GC", 150), ("ES", 250)])
def test_troncature(monkeypatch, marche, k):
    if not (F7.D / f"{marche}.csv").exists():
        pytest.skip("données absentes")
    plein = F7.trades()
    ref = plein[plein["marche"] == marche].iloc[k]
    vrai = pd.read_csv

    def lecture_coupee(f, *a, **kw):
        d = vrai(f, *a, **kw)
        if str(f).endswith(f"{marche}.csv"):
            d = d[pd.to_datetime(d["Date"]) <= pd.Timestamp(ref["t_sortie"]).tz_localize(None).normalize()]
        return d
    monkeypatch.setattr(F7.pd, "read_csv", lecture_coupee)
    t = F7.trades()
    x = t[(t["marche"] == marche) & (t["jour"] == ref["jour"])].iloc[0]
    assert np.isclose(x["r12"], ref["r12"]) and np.isclose(x["sigma"], ref["sigma"]) and np.isclose(x["mvt"], ref["mvt"])


def test_aucune_donnee_apres_avril_2026():
    t = F7.trades()
    assert pd.to_datetime(t["t_sortie"]).max() < pd.Timestamp("2026-05-01", tz="UTC")
