"""Or intraday (protocole 1.1) : horaires, heure d'été, rollover, fériés, zone de bruit, garde-fous de dates,
protocole figé. Données réelles : au plus 3 mois de dev (précédés de la chauffe nécessaire)."""
import numpy as np
import pandas as pd
import pytest

from gold import base as B
from gold import formules as F
from gold import lancer as L
from gold import protocole as P

NY, LDN = F.NY, F.LDN
FENETRE = ("2019-12-01", "2020-03-01")    # 3 mois de dev, après le 2019-11-26 (tendance r252 définie)


@pytest.fixture(scope="module")
def donnees():
    return B.charger_periode("dev", *FENETRE)


def _ts(x):
    return pd.Series(pd.to_datetime(x))


# --------------------------------------------------------------------------- protocole figé
def test_protocole_fige_et_sha256():
    assert P.sha256() == P.SHA256_ATTENDU
    assert P.verifier_empreinte() == P.SHA256_ATTENDU
    assert P.VERSION == "or-intraday-1.1"
    assert P.VARIANTES == ["NA", "NA-T", "SE_A", "SE_B", "SE_AB", "SE_AB-T", "EOD", "EOD-T"]
    assert P.N_ESSAIS == 25
    assert P.CAPITAL == 100000 and P.RISQUE == 0.02 and P.LEVIER == 500
    assert (P.H["settlement_comex_or"]["tz"], P.H["settlement_comex_or"]["heure"]) == (NY, "13:30")


# --------------------------------------------------------------------------- 1. heure d'été
def test_heure_ete_new_york_et_londres():
    # 13:30 ET = 18:30 UTC en hiver, 17:30 UTC en été (bougie qui CLÔTURE à 13:30)
    assert F.est_a(_ts(["2025-01-15 18:25", "2025-07-15 17:25", "2025-07-15 18:25"]), NY, "13:30").tolist() == \
        [True, True, False]
    # 08:00 Londres = 08:00 UTC en hiver, 07:00 UTC en été
    assert F.est_a(_ts(["2025-01-15 07:55", "2025-07-15 06:55", "2025-07-15 07:55"]), LDN, "08:00").tolist() == \
        [True, True, False]


def test_rollover_bougie_17h_jour_suivant():
    t = _ts(["2025-01-15 21:55", "2025-01-15 22:00", "2025-07-15 20:55", "2025-07-15 21:00"])  # 16:55 / 17:00 ET
    jt = F.jour_trading(t)
    assert jt.iloc[0] == pd.Timestamp("2025-01-15") and jt.iloc[1] == pd.Timestamp("2025-01-16")
    assert jt.iloc[2] == pd.Timestamp("2025-07-15") and jt.iloc[3] == pd.Timestamp("2025-07-16")


def test_instants_par_jour_de_trading_avec_zoneinfo():
    # bougies synthétiques sur deux jours de trading, hiver et été
    t = pd.concat([pd.Series(pd.date_range("2025-01-14 23:00", "2025-01-15 21:55", freq="5min")),
                   pd.Series(pd.date_range("2025-07-14 22:00", "2025-07-15 20:55", freq="5min"))],
                  ignore_index=True)
    d = pd.DataFrame({"t": t, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0})
    k = B.Commun.__new__(B.Commun)   # seulement les horaires (pas d'ATR)
    k.t = t.to_numpy(dtype="datetime64[ns]")
    k.tc = k.t + np.timedelta64(5, "m")
    k.jt = F.jour_trading(t).to_numpy(dtype="datetime64[ns]")
    k.jours, k.ij = np.unique(k.jt, return_inverse=True)
    k._d, k._cache = d, {}
    hiver, ete = 0, len(t) - 1
    assert k.instant(NY, "13:30")[hiver] == np.datetime64("2025-01-15T18:30")
    assert k.instant(NY, "13:30")[ete] == np.datetime64("2025-07-15T17:30")
    assert k.instant(LDN, "08:00")[hiver] == np.datetime64("2025-01-15T08:00")
    assert k.instant(LDN, "08:00")[ete] == np.datetime64("2025-07-15T07:00")
    # 19:00 ET appartient au jour de trading SUIVANT (rollover 17:00 ET) : 19:00 ET la veille
    assert k.instant(NY, "19:00")[hiver] == np.datetime64("2025-01-15T00:00")
    assert k.instant(NY, "19:00")[ete] == np.datetime64("2025-07-14T23:00")
    assert k.instant(LDN, "07:30")[ete] == np.datetime64("2025-07-15T06:30")


def test_horaires_strategies_sur_donnees(donnees):
    d, deb, fin = donnees
    k = B.commun(d)
    tc_ny = F.fin_bougie_locale(d.t, NY)
    assert ((tc_ny.dt.hour == 17) & (tc_ny.dt.minute == 0)).to_numpy().tolist() == k.est(NY, "17:00").tolist()
    # pas d'offset fixe : 13:30 ET tombe à 18:30 UTC en janvier
    i = np.flatnonzero(k.est(NY, "13:30") & (d.t.dt.month == 1).to_numpy())[0]
    assert (d.t.iloc[i] + pd.Timedelta(minutes=5)).hour == 18


# --------------------------------------------------------------------------- fériés
def test_calendrier_feries():
    f = B.jours_feries(range(2019, 2026))
    import datetime as dt
    for j in ["2019-07-04", "2019-11-28", "2019-11-29", "2019-12-24", "2019-12-25", "2020-01-20", "2020-07-03",
              "2021-06-18", "2023-11-24", "2024-12-24", "2025-01-20"]:
        assert dt.date.fromisoformat(j) in f, j
    for j in ["2019-12-23", "2020-01-21", "2023-11-27"]:
        assert dt.date.fromisoformat(j) not in f, j


@pytest.mark.parametrize("variante", list(B.VARIANTES))
def test_aucune_entree_les_jours_feries(donnees, variante):
    d, deb, fin = donnees
    r = B.simuler_or(B.classe_variante(variante, "dev", periode_debut=deb, periode_fin=fin), d)
    tr = B.trades_df(r)
    fer = B.jours_feries(range(2019, 2021))
    assert len(tr) > 0
    assert not any(pd.Timestamp(j).date() in fer for j in tr.jour_trading)
    # la fenêtre contient bien des jours fériés avec des bougies (MLK 20/01/2020, Presidents' Day 17/02/2020)
    jours_donnees = set(pd.DatetimeIndex(B.commun(d).jours).date)
    assert pd.Timestamp("2020-01-20").date() in jours_donnees and pd.Timestamp("2020-02-17").date() in jours_donnees


# --------------------------------------------------------------------------- 4. rollover
@pytest.mark.parametrize("variante", list(B.VARIANTES))
def test_aucune_position_a_17h_et(donnees, variante):
    d, deb, fin = donnees
    r = B.simuler_or(B.classe_variante(variante, "dev", periode_debut=deb, periode_fin=fin), d)
    k = r.strategie.k
    assert (r.expo[k.est(NY, "17:00")] == 0).all()
    tr = B.trades_df(r)
    e = np.searchsorted(k.t, tr.entree.to_numpy(dtype="datetime64[ns]"))
    s = np.searchsorted(k.t, tr.sortie.to_numpy(dtype="datetime64[ns]"))
    assert (k.jt_i[e] == k.jt_i[s]).all()
    # aucune entrée pendant la chauffe ni hors fenêtre
    assert (tr.jour_trading >= deb).all() and (tr.jour_trading < fin).all()


def test_garde_rollover_leve_une_erreur(donnees):
    d, deb, fin = donnees
    base = B.classe_variante("SE_A", "dev", periode_debut=deb, periode_fin=fin)

    class SansSortie(base):
        k_stop = 1e6

        def regle_sortie(self, i, sens, info):
            return False

    with pytest.raises(AssertionError, match="rollover"):
        B.simuler_or(SansSortie, d)


def test_garde_meme_jour_de_trading(donnees):
    d, deb, fin = donnees
    r = B.simuler_or(B.classe_variante("EOD", "dev", periode_debut=deb, periode_fin=fin), d)
    B.verifier_trades(r)
    r.trades[0] = {**r.trades[0], "sortie": r.trades[0]["sortie"] + np.timedelta64(1, "D")}
    with pytest.raises(AssertionError):
        B.verifier_trades(r)


# --------------------------------------------------------------------------- 2. zone de bruit sans futur
def test_zone_de_bruit_tronquee_identique(donnees):
    d, _, _ = donnees
    d = d[d.t >= "2019-10-01"].reset_index(drop=True)           # 14 j de lookback + la fenêtre
    complet = F.zone_de_bruit(d, "08:00", 14, 1.0)
    pm = F.prix_moyen_session(d, "08:00")
    rng = np.random.default_rng(0)
    for N in sorted(rng.integers(len(d) // 3, len(d) - 1, 4)) + [len(d) - 1]:
        z = F.zone_de_bruit(d.iloc[:N].copy(), "08:00", 14, 1.0)
        pd.testing.assert_frame_equal(z, complet.iloc[:N], check_dtype=False)
        np.testing.assert_array_equal(F.prix_moyen_session(d.iloc[:N].copy(), "08:00"), pm[:N])
    assert complet.sigma.notna().sum() > 1000


# --------------------------------------------------------------------------- garde-fou dates
def test_garde_fou_dates():
    d, deb, fin = B.charger_periode("hors_echantillon", "2026-04-01", "2026-05-01", avance=pd.Timedelta(days=3))
    assert P.LIMITE_EXAMEN == pd.Timestamp("2026-05-01")
    assert len(d) > 0 and d.t.max() < P.LIMITE_EXAMEN
    d, _, _ = B.charger_periode("dev", "2024-12-01", "2025-01-01", avance=pd.Timedelta(days=1))
    assert d.t.max() < pd.Timestamp("2025-01-01")
    with pytest.raises(ValueError):
        B.charger_periode("hors_echantillon", "2026-04-01", "2026-06-01")
    with pytest.raises(ValueError):
        B.charger_periode("dev", "2024-12-01", "2025-02-01")
    with pytest.raises(PermissionError):
        B.charger_periode("examen_final")
    with pytest.raises(PermissionError):
        B.charger_periode("examen_final", accord_explicite=False)


def test_examen_final_refuse_sans_accord(tmp_path):
    with pytest.raises(SystemExit):
        L.main(["--etape", "C", "--variantes", "EOD"])
    with pytest.raises(PermissionError):
        L.executer("C", ["EOD"], dossier=tmp_path, registre=tmp_path / "r.csv", rapport=tmp_path / "R.md")
    assert not (tmp_path / "r.csv").exists()
    # étape B : seulement les variantes qui ont passé A
    with pytest.raises(PermissionError):
        L.executer("B", ["EOD"], dossier=tmp_path, registre=tmp_path / "r.csv", rapport=tmp_path / "R.md")


def test_tests_n_ecrivent_pas_dans_le_vrai_registre():
    with pytest.raises(RuntimeError):
        L.inscrire([{"date": "x"}], registre=L.REGISTRE)


def test_or_periode_examen_final_refuse_par_variable_d_environnement():
    """OR_PERIODE=examen_final : ./backtest ne doit jamais demander de bougie de l'examen (espion sur charger)."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    racine = Path(__file__).resolve().parent.parent
    code = ("import sys\nsys.path.insert(0, %r)\nfrom bt import lanceur, donnees\nappels = []\n"
            "def espion(*a, **k):\n    appels.append(a); raise RuntimeError('espion')\n"
            "donnees.charger = espion\n"
            "try:\n    lanceur.lancer(%r, journal=lambda *a: None)\n"
            "except PermissionError as e:\n    print('REFUS', e)\n"
            "except Exception as e:\n    print('AUTRE', type(e).__name__, e)\n"
            "print('APPELS', appels)\n") % (str(racine), str(racine / "strategies/or_eod.py"))
    env = {**os.environ, "OR_PERIODE": "examen_final"}
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=racine,
                       timeout=120)
    assert "REFUS" in p.stdout and "APPELS []" in p.stdout, p.stdout + p.stderr
    for per in ("dev", "hors_echantillon"):
        q = subprocess.run([sys.executable, "-c", "import gold.base"], env={**os.environ, "OR_PERIODE": per},
                           capture_output=True, text=True, cwd=racine, timeout=120)
        assert q.returncode == 0, q.stderr
