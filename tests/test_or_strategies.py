"""Or intraday (protocole 1.1) : stratégies, témoin aléatoire, coûts, levier, métriques, registre.
Données réelles : 3 mois de dev (déc. 2019 -> fév. 2020, après le 2019-11-26) précédés de la chauffe."""
import json

import numpy as np
import pandas as pd
import pytest

from algo_ia import stats
from bt import moteur
from bt.moteur import Strategie
from gold import aleatoire as AL
from gold import base as B
from gold import couts as C
from gold import formules as F
from gold import lancer as L
from gold import metriques as M
from gold import protocole as P

NY, LDN = F.NY, F.LDN
FENETRE = ("2019-12-01", "2020-03-01")


@pytest.fixture(scope="module")
def donnees():
    return B.charger_periode("dev", *FENETRE)


def lancer(variante, donnees, couts="sans_frais", params=None):
    d, deb, fin = donnees
    return B.simuler_or(B.classe_variante(variante, "dev", couts, params, periode_debut=deb, periode_fin=fin), d)


def loc(t, tz):
    return pd.to_datetime(pd.Series(t)).dt.tz_localize("UTC").dt.tz_convert(tz)


# --------------------------------------------------------------------------- 3. anti-futur
@pytest.mark.parametrize("variante", list(B.VARIANTES))
def test_verifier_futur(donnees, variante):
    d, deb, fin = donnees
    ok, msg = B.verifier_futur_or(B.classe_variante(variante, "dev", periode_debut=deb, periode_fin=fin), d)
    assert ok, msg


# --------------------------------------------------------------------------- 5. SE_A / SE_B horaires
def test_se_a_horaires(donnees):
    tr = B.trades_df(lancer("SE_A", donnees))
    assert len(tr) > 30
    e = loc(tr.entree, NY)
    assert ((e.dt.hour == 19) & (e.dt.minute == 0)).all()
    assert (tr.sens == 1).all()
    assert set(tr.motif) <= {"horaire", "stop"}
    s = loc(tr.sortie, LDN)
    h = tr.motif == "horaire"
    assert ((s[h].dt.hour == 7) & (s[h].dt.minute == 30)).all()
    # stop : avant 07:30 Londres
    st = s[~h]
    assert len(st) == 0 or (((st.dt.hour * 60 + st.dt.minute) < 7 * 60 + 30)
                            | ((st.dt.hour * 60 + st.dt.minute) > 20 * 60)).all()


def test_se_b_et_se_ab_horaires(donnees):
    tr = B.trades_df(lancer("SE_B", donnees))
    e, s = loc(tr.entree, NY), loc(tr.sortie, NY)
    assert ((e.dt.hour == 8) & (e.dt.minute == 0)).all() and (tr.sens == -1).all()
    h = tr.motif == "horaire"
    assert ((s[h].dt.hour == 16) & (s[h].dt.minute == 45)).all()
    ab = B.trades_df(lancer("SE_AB", donnees))
    a = B.trades_df(lancer("SE_A", donnees))
    assert len(ab) == len(a) + len(tr)
    assert set(ab.jambe) == {"A", "B"}
    # chaque jambe a sa propre taille : identique à la jambe seule
    m = ab[ab.jambe == "B"].set_index("entree").taille
    assert np.allclose(m.loc[tr.entree].to_numpy(), tr.taille.to_numpy())


# --------------------------------------------------------------------------- 6. EOD
def test_eod_un_trade_par_jour_30_min(donnees):
    tr = B.trades_df(lancer("EOD", donnees))
    assert len(tr) > 30
    assert tr.groupby("jour_trading").size().max() == 1
    e = loc(tr.entree, NY)
    assert ((e.dt.hour == 13) & (e.dt.minute == 0)).all()
    duree = tr.sortie - tr.entree
    hs = tr.motif == "settlement"
    assert (duree[hs] == pd.Timedelta(minutes=30)).all()
    assert (duree[~hs] <= pd.Timedelta(minutes=30)).all()
    assert set(tr.motif) <= {"settlement", "stop"}
    # sens = signe de r_ROD (settlement de la veille -> 13:00 ET)
    assert (np.sign(tr.r_rod) == tr.sens).all()


def test_eod_r_rod_depuis_settlement_veille(donnees):
    r = lancer("EOD", donnees)
    s, k = r.strategie, r.strategie.k
    i13 = np.flatnonzero(k.est(NY, "13:00"))[30]
    i_set = np.flatnonzero(k.est(NY, "13:30") & (k.jt_i == k.jt_i[i13] - 1))
    assert len(i_set) == 1
    assert s.r_rod(i13) == pytest.approx(k.c[i13] / k.c[i_set[0]] - 1, abs=0)


# --------------------------------------------------------------------------- NA
def test_na_regles(donnees):
    r = lancer("NA", donnees)
    s = r.strategie
    tr = B.trades_df(r)
    assert len(tr) > 30
    k = s.k
    i_dec = np.searchsorted(k.t, tr.entree.to_numpy(dtype="datetime64[ns]")) - 1
    # décisions sur les bougies qui clôturent à :00 / :30 Londres, au moins 30 min après l'ouverture
    assert set(F.fin_bougie_locale(pd.Series(k.t[i_dec]), LDN).dt.minute) <= {0, 30}
    assert (s.tau[i_dec] >= 30).all()
    # pas d'entrée après 15:30 ET, tout fermé à 16:45 ET au plus tard
    e, so = loc(tr.entree, NY), loc(tr.sortie, NY)
    assert ((e.dt.hour * 60 + e.dt.minute) <= 15 * 60 + 30).all()
    assert ((so.dt.hour * 60 + so.dt.minute) <= 16 * 60 + 45).all()
    # entrée : clôture au-delà de max(haut, prix moyen) / min(bas, prix moyen)
    c = k.c[i_dec]
    lon, sho = tr.sens == 1, tr.sens == -1
    assert (c[lon] > np.fmax(s.haut, s.pm)[i_dec][lon]).all()
    assert (c[sho] < np.fmin(s.bas, s.pm)[i_dec][sho]).all()
    assert set(tr.motif) <= {"stop suiveur", "16:45 ET", "stop", "retournement"}


@pytest.mark.parametrize("variante", ["NA-T", "SE_AB-T", "EOD-T"])
def test_variantes_t_dans_le_sens_de_la_tendance(donnees, variante):
    r = lancer(variante, donnees)
    tr = B.trades_df(r)
    k = r.strategie.k
    e = np.searchsorted(k.t, tr.entree.to_numpy(dtype="datetime64[ns]"))
    assert len(tr) > 0
    assert (k.tend[e - 1] == tr.sens.to_numpy()).all()
    base = B.trades_df(lancer(variante.replace("-T", ""), donnees))
    assert len(tr) <= len(base)


def test_tendance_definie_dans_la_fenetre(donnees):
    d, deb, _ = donnees
    k = B.commun(d)
    assert (k.tend[k.jt >= np.datetime64(deb)] != 0).mean() > 0.9


# --------------------------------------------------------------------------- 7. témoin aléatoire
@pytest.mark.parametrize("variante", ["NA", "SE_AB", "EOD-T"])
def test_temoin_memes_instants_tailles_seul_le_sens_change(donnees, variante):
    d, deb, fin = donnees
    r = lancer(variante, donnees)
    st = sorted(r.trades, key=lambda x: x["entree"])
    tm, pj = AL.simuler_direct(variante, d, r, 3, "dev", periode_debut=deb, periode_fin=fin)
    assert len(tm) == len(st)
    assert [x["entree"] for x in tm] == [x["entree"] for x in st]
    assert np.allclose([x["taille"] for x in tm], [x["taille"] for x in st], rtol=0, atol=0)
    sens = np.array([x["sens"] for x in tm])
    attendu = np.array([AL.tirer_sens(P.GRAINE + 3, n) for n in range(len(tm))])
    assert (sens == attendu).all()
    assert 0.3 < (sens == 1).mean() < 0.7
    assert (sens != np.array([x["sens"] for x in st])).any()
    # sortie au plus tard à l'entrée originale suivante, jamais à cheval sur deux jours
    for a, b in zip(tm[:-1], st[1:]):
        assert a["sortie"] <= b["entree"]
    assert set(x["motif"] for x in tm) <= {"règle", "entrée originale suivante", "stop"}


@pytest.mark.parametrize("variante", ["NA", "NA-T", "SE_AB", "EOD"])
def test_temoin_precalcul_equivalent_simulation_directe(donnees, variante):
    d, deb, fin = donnees
    kw = {"periode_debut": deb, "periode_fin": fin}
    r = lancer(variante, donnees)
    pre = AL.precalculer(variante, d, r, "dev", **kw)
    for k in (0, 1, 41):
        tm, pj = AL.simuler_direct(variante, d, r, k, "dev", **kw)
        sens = AL.matrice_sens(pre["n"], [k])[0]
        pp = AL.pnl_tirage(pre, sens)
        assert np.max(np.abs(pp - pj.to_numpy())) < 1e-12          # P&L journalier (moteur bougie par bougie)
        assert AL.sharpes_tirages(pre, [k])[0] == pytest.approx(M.sharpe(pj.to_numpy()), abs=1e-9)
        for x in tm:                                                # trades identiques, bit pour bit
            y = (pre["trades_long"] if x["sens"] == 1 else pre["trades_short"])[x["numero"]]
            for c in ("entree", "sortie", "prix_entree", "prix_sortie", "taille", "pnl", "motif"):
                assert x[c] == y[c]


def test_temoin_independant_du_decoupage():
    pre = {"n": 40, "jours": pd.DatetimeIndex(pd.date_range("2020-01-01", periods=10)),
           "pnl_long": np.linspace(-1, 1, 40) / 100, "pnl_short": -np.linspace(-1, 1, 40) / 100 - 1e-4,
           "jour": np.repeat(np.arange(10), 4)}
    tout = AL.sharpes_tirages(pre, range(12))
    morceaux = np.r_[AL.sharpes_tirages(pre, range(0, 5)), AL.sharpes_tirages(pre, range(5, 12))]
    assert (tout == morceaux).all()
    assert AL.tirer_sens(P.GRAINE, 7) == AL.tirer_sens(P.GRAINE, 7)
    assert AL.p_valeur(1.0, np.array([0.5, 1.0, 2.0])) == 0.75


# --------------------------------------------------------------------------- 8. coûts (information coûts broker)
def _plat(n=2000, prix=2000.0, hs=1e-4, choc_des=None):
    t = pd.date_range("2020-01-06 00:00", periods=n, freq="5min")
    d = pd.DataFrame({"t": t, "open": prix, "high": prix + 1.0, "low": prix - 1.0, "close": prix,
                      "demi_spread": hs})
    if choc_des is not None:
        d.loc[choc_des:, "high"] = prix + 15.0
        d.loc[choc_des:, "low"] = prix - 15.0
    d["jour"] = d.t.dt.normalize()
    return d


def _aller_retour(d, i0, i1, couts):
    class AR(Strategie):
        unite = "5m"

        def preparer(self, dd):
            C.appliquer(dd, couts)

        def bougie(self, i, pos):
            if i == i0:
                return self.acheter(taille=1.0)
            if i == i1:
                return self.fermer()
            return None
    return moteur.simuler(AR, d).trades[0]["pnl"]


def test_couts_aller_retour_sans_mouvement():
    hs, prix = 1.2e-4, 2000.0
    d = _plat(hs=hs, prix=prix)
    c = P.COUTS_BROKER
    attendu = -2 * (hs * c["facteur_spread_broker"]
                    + (c["glissement_usd_normal"] + c["commission_usd_par_once_par_cote"]) / prix)
    assert _aller_retour(d, 1500, 1600, "broker") == pytest.approx(attendu, rel=1e-12, abs=0)
    assert _aller_retour(d, 1500, 1600, "sans_frais") == 0.0
    # période agitée : glissement 1,0 $
    d = _plat(hs=hs, prix=prix, choc_des=1490)
    rel = C.atr_relatif_m15(d)
    assert rel[1501] > c["seuil_choc_atr_relatif"] and rel[1520] > c["seuil_choc_atr_relatif"]
    attendu = -2 * (hs * c["facteur_spread_broker"]
                    + (c["glissement_usd_choc"] + c["commission_usd_par_once_par_cote"]) / prix)
    assert _aller_retour(d, 1500, 1519, "broker") == pytest.approx(attendu, rel=1e-12, abs=0)


def test_couts_broker_meme_logique_que_xau_intraday_regles(donnees):
    from xau.contexte import Contexte
    d, _, _ = donnees
    d = d[d.t >= "2020-01-01"].reset_index(drop=True)
    x = Contexte(d.copy(), zones=False)
    rel_v3 = np.where(x.j15 >= 0, x.rel15[np.maximum(x.j15, 0)], np.nan)
    np.testing.assert_array_equal(C.atr_relatif_m15(d), rel_v3)
    glis = np.where(rel_v3 > 1.8, 1.0, 0.2)
    v3 = d.demi_spread * (0.35 / 0.63) + (glis + 0.035) / d.close     # strategies/xau_intraday_regles(_broker)
    assert np.allclose(C.cout_broker_par_cote(d), v3.to_numpy(), rtol=2e-3, atol=0)  # 0,556 vs 0,35/0,63
    exact = d.demi_spread * 0.556 + (glis + 0.035) / d.close
    np.testing.assert_allclose(C.cout_broker_par_cote(d), exact.to_numpy(), rtol=1e-14)


@pytest.mark.parametrize("variante", ["EOD", "SE_AB", "NA"])
def test_couts_broker_sur_trades_reels(donnees, variante):
    d, _, _ = donnees
    r = lancer(variante, donnees, couts="broker")
    tr = B.trades_df(r)
    k = r.strategie.k
    cout = C.cout_broker_par_cote(d)
    e = np.searchsorted(k.t, tr.entree.to_numpy(dtype="datetime64[ns]"))
    s = np.searchsorted(k.t, tr.sortie.to_numpy(dtype="datetime64[ns]"))
    brut = tr.sens * tr.taille * (tr.prix_sortie / tr.prix_entree - 1)
    attendu = brut - tr.taille * (cout[e] + cout[s])
    assert np.allclose(tr.pnl, attendu, rtol=1e-9, atol=1e-12)
    # sans frais : P&L = mouvement de prix seul
    t0 = B.trades_df(lancer(variante, donnees))
    assert np.allclose(t0.pnl, t0.sens * t0.taille * (t0.prix_sortie / t0.prix_entree - 1), rtol=1e-12, atol=1e-15)
    assert (r.strategie.d.demi_spread > 0).all()


def test_sans_frais_aucun_cout(donnees):
    r = lancer("SE_AB", donnees)
    assert (r.strategie.d.demi_spread == 0).all() and "glissement" not in r.strategie.d
    assert (r.frais == 0).all() and r.strategie.commission == 0


# --------------------------------------------------------------------------- levier 1:500, risque 2 %
def test_levier_max_500():
    assert moteur.LEVIER_MAX == 10.0               # bt/moteur.py n'est pas modifié
    with B.levier_compte():
        assert moteur.LEVIER_MAX == 500
    assert moteur.LEVIER_MAX == 10.0
    d = _plat(n=300)

    class Serre(Strategie):
        unite = "5m"

        def bougie(self, i, pos):
            return self.acheter(risque=0.02, stop=self.c.close[i] * (1 - 0.0005)) if i == 100 else None

    assert moteur.simuler(Serre, d).trades[0]["taille"] == 10.0           # plafonné à 10 sans le compte
    with B.levier_compte():
        assert moteur.simuler(Serre, d).trades[0]["taille"] == pytest.approx(40.0, rel=1e-9)   # 2 % / 0,05 %
    with pytest.raises(ZeroDivisionError):           # valeur d'origine rétablie même après une erreur
        with B.levier_compte():
            1 / 0
    assert moteur.LEVIER_MAX == 10.0


def test_preparer_refuse_un_autre_levier(donnees):
    d, deb, fin = donnees
    with pytest.raises(RuntimeError, match="Levier"):
        moteur.simuler(B.classe_variante("EOD", "dev", periode_debut=deb, periode_fin=fin), d)


@pytest.mark.parametrize("variante", ["NA", "SE_AB", "EOD"])
def test_taille_risque_2_pourcent_au_stop(donnees, variante):
    tr = B.trades_df(lancer(variante, donnees))
    dist = (tr.prix_entree - tr.stop_initial).abs() / tr.prix_entree
    assert np.allclose(tr.taille, 0.02 / dist, rtol=1e-12)
    assert (tr.taille < 500).all()


def test_stop_catastrophe(donnees):
    for v, k_atr, nom in (("NA", 4.0, "A15"), ("SE_A", 3.0, "A60"), ("EOD", 3.0, "A15")):
        r = lancer(v, donnees)
        k = r.strategie.k
        tr = B.trades_df(r)
        i = np.searchsorted(k.t, tr.entree.to_numpy(dtype="datetime64[ns]")) - 1
        attendu = k.c[i] - tr.sens.to_numpy() * k_atr * getattr(k, nom)[i]
        assert np.allclose(tr.stop_initial, attendu, rtol=1e-12)


# --------------------------------------------------------------------------- métriques
def test_deflated_sharpe_k_identique_a_stats():
    rng = np.random.default_rng(1)
    r = pd.Series(rng.normal(0.0005, 0.01, 800))
    srs = list(rng.normal(0, 0.03, 24)) + [r.mean() / r.std()]
    assert M.deflated_sharpe_k(r, len(srs), np.var(srs, ddof=1)) == pytest.approx(
        stats.deflated_sharpe(r, srs), abs=1e-15)
    assert P.N_ESSAIS == 25


def test_metriques_calcul():
    jours = pd.date_range("2020-01-01", periods=6)
    pnl = pd.Series([0.01, 0.0, -0.02, 0.0, 0.01, 0.005], index=jours)
    tr = pd.DataFrame({"pnl": [0.01, -0.02, 0.01, 0.005], "taille": [2.0, 2.0, 1.0, 1.0]})
    m = M.calculer(pnl, tr, "2020-01-01", "2020-01-07", sharpes_aleatoires=np.array([-1.0, 0.0, 5.0]))
    assert set(P.METRIQUES) <= set(m)
    x = pnl.to_numpy()
    assert m["sharpe"] == pytest.approx(x.mean() / x.std(ddof=1) * np.sqrt(252))
    assert m["t_stat"] == pytest.approx(x.mean() / (x.std(ddof=1) / np.sqrt(6)))
    assert m["profit_factor"] == pytest.approx(0.025 / 0.02)
    assert m["taux_gagnants"] == 0.75
    assert m["esperance_par_trade_en_bps_du_notionnel"] == pytest.approx((0.005 - 0.01 + 0.01 + 0.005) / 4 * 1e4)
    assert m["max_drawdown"] == pytest.approx(0.99 / 1.01 - 1)
    assert m["duree_max_drawdown_jours"] == 4
    assert m["capital_final_reinvesti"] == pytest.approx(100000 * np.prod(1 + x))
    assert m["p_aleatoire"] == pytest.approx(2 / 4)


def test_criteres_dev():
    m = {"sharpe": 0.5, "t_stat": 2.1, "p_aleatoire": 0.04, "n_trades": 250}
    assert all(M.criteres_dev(m, [0.1, 0.2]).values())
    assert not M.criteres_dev(m, [0.1, -0.01])["sensibilite"]
    assert not M.criteres_dev({**m, "n_trades": 199}, [0.1])["n_trades_min"]


# --------------------------------------------------------------------------- grille
def test_grille_sensibilite():
    tailles = {"NA": 9, "NA-T": 9, "SE_A": 3, "SE_B": 6, "SE_AB": 8, "SE_AB-T": 8, "EOD": 2, "EOD-T": 2}
    for v, n in tailles.items():
        g = L.grille(v)
        assert len(g) == n and len({L._cle(p) for p in g}) == n, v
    from gold.rapport import _est_reference
    for v in tailles:
        assert sum(_est_reference(v, p) for p in L.grille(v)) == 1, v


def test_grille_change_bien_les_reglages(donnees):
    a = B.trades_df(lancer("SE_A", donnees, params={"decalage_A": 30}))
    e = loc(a.entree, NY)
    assert ((e.dt.hour == 19) & (e.dt.minute == 30)).all()
    b = B.trades_df(lancer("SE_B", donnees, params={"entree_B": "09:00", "sortie_B": "15:45"}))
    s = loc(b.sortie[b.motif == "horaire"], NY)
    assert ((s.dt.hour == 15) & (s.dt.minute == 45)).all()
    e60 = B.trades_df(lancer("EOD", donnees, params={"fenetre_minutes": 60}))
    assert ((loc(e60.entree, NY).dt.hour == 12) & (loc(e60.entree, NY).dt.minute == 30)).all()


# --------------------------------------------------------------------------- registre et lanceur (temporaires)
def test_lanceur_registre_temporaire(tmp_path):
    reg = tmp_path / "registre.csv"
    ancien = L.lire_registre(L.REGISTRE)
    ancien.to_csv(reg, index=False)
    avant = L.REGISTRE.read_bytes()
    L.executer("A", ["EOD", "SE_A"], dossier=tmp_path / "out", registre=reg, rapport=tmp_path / "R.md",
               processus=1, n_tirages=5, fenetre=FENETRE, journal=lambda *a: None)
    assert L.REGISTRE.read_bytes() == avant                         # le vrai registre n'a pas bougé
    x = L.lire_registre(reg)
    pd.testing.assert_frame_equal(x.iloc[:len(ancien)][ancien.columns], ancien, check_dtype=False)
    nouv = x.iloc[len(ancien):]
    assert set(nouv["mode"]) == {"strategie", "aleatoire", "sensibilite", "info_couts_broker"}
    assert (nouv.sha256_protocole == P.SHA256_ATTENDU).all() and (nouv.periode == "dev").all()
    assert (nouv.statut == "ok").all()
    assert ((nouv["mode"] == "strategie").sum(), (nouv["mode"] == "aleatoire").sum()) == (2, 2)
    assert (nouv["mode"] == "sensibilite").sum() == 2 + 3
    for c in ("periode", "sha256_protocole", "variante", "statut"):
        assert c in x
    # fichiers et rapport
    out = tmp_path / "out"
    tr = pd.read_csv(out / "EOD_dev_trades.csv")
    assert len(tr) > 0 and len(pd.read_csv(out / "EOD_dev_aleatoire.csv")) == 5
    v = json.loads((out / "verdict_dev.json").read_text())
    assert set(v) == {"EOD", "SE_A"} and not v["EOD"]["passe"]      # 3 mois : < 200 trades
    txt = (tmp_path / "R.md").read_text()
    for s in ("Verdict en 5 lignes", "Sharpe par année", "Témoin aléatoire", "Grille de sensibilité",
              "coûts broker", "Choix d'implémentation", "Erreurs commises", "--accord-explicite"):
        assert s in txt
    # runs ratés inscrits aussi (statut=erreur)
    L.executer("A", ["NA"], dossier=tmp_path / "out", registre=reg, rapport=tmp_path / "R.md", processus=1,
               n_tirages=5, fenetre=("2026-01-01", "2026-02-01"), journal=lambda *a: None)
    y = L.lire_registre(reg)
    assert len(y) == len(x) + 1 and y.iloc[-1].statut == "erreur" and y.iloc[-1].variante == "NA"


def test_rapport_recalcule_depuis_les_csv(tmp_path):
    reg = tmp_path / "registre.csv"
    L.executer("A", ["EOD"], dossier=tmp_path / "out", registre=reg, rapport=tmp_path / "R.md",
               processus=1, n_tirages=5, fenetre=FENETRE, journal=lambda *a: None)
    from gold import rapport as R
    x = R.charger(tmp_path / "out", "EOD", "dev")
    assert x["ok"] and x["ecart_moteur"] < 1e-12
    assert x["anti_futur"]


# --------------------------------------------------------------------------- révision du 20/11/2026
def test_na_sigma_defini_apres_jour_ferie(donnees):
    """Un jour férié à clôture anticipée (MLK 2020-01-20 : pas de tau 720 = 15:00 ET) ne doit plus rendre sigma
    NaN pendant les 14 jours suivants : sigma = moyenne sur les 14 jours de trading NON fériés précédents."""
    d, deb, fin = donnees
    k = B.commun(d)
    z = k.zone("08:00", 14, 1.0)
    ny = F.fin_bougie_locale(d.t, NY).dt.strftime("%H:%M").to_numpy()
    for jour in ("2020-02-05", "2020-02-06"):
        for hh in ("15:00", "15:30"):
            m = (k.jt == np.datetime64(jour)) & (ny == hh)
            assert m.sum() == 1 and np.isfinite(z["sigma"][m]).all(), (jour, hh)
    # Identique à la formule de référence appliquée aux seules bougies des jours non fériés ; NaN les jours fériés
    garde = np.flatnonzero(~k.ferie)
    ref = F.zone_de_bruit(d.iloc[garde].reset_index(drop=True), "08:00", 14, 1.0)
    np.testing.assert_array_equal(z["sigma"][garde], ref.sigma.to_numpy(dtype=float))
    assert np.isnan(z["sigma"][k.ferie]).all()
    # Aucune bougie de vérification NA (jour non férié, <= 15:30 ET, dans la fenêtre) avec sigma NaN
    mn = k.minute_locale(LDN)
    verif = np.isin(mn, (0, 30)) & (np.nan_to_num(z["tau"], nan=-1) >= 30) & k.avant_ou_a(NY, "15:30") \
        & ~k.ferie & (k.jt >= np.datetime64(deb)) & (k.jt < np.datetime64(fin))
    assert verif.sum() > 1000 and not np.isnan(z["sigma"][verif]).any()


def test_na_entre_l_apres_midi_apres_un_jour_ferie(donnees):
    """La stratégie NA elle-même voit une zone définie l'après-midi des 14 jours qui suivent MLK 2020."""
    r = lancer("NA", donnees)
    s = r.strategie
    ny = F.fin_bougie_locale(donnees[0].t, NY).dt.strftime("%H:%M").to_numpy()
    m = (s.k.jt >= np.datetime64("2020-01-21")) & (s.k.jt <= np.datetime64("2020-02-07")) & s.verif \
        & np.isin(ny, ("13:30", "14:00", "14:30", "15:00", "15:30")) & ~s.k.ferie
    assert m.sum() > 50 and np.isfinite(s.haut[m]).all() and np.isfinite(s.bas[m]).all()


def test_drawdown_perte_le_premier_jour():
    """Le capital de départ est le premier sommet du drawdown."""
    assert M.drawdown(pd.Series([-0.10, 0, 0, 0.05, 0, 0])) == (pytest.approx(-0.10), 6)
    assert M.drawdown(pd.Series([-0.05, -0.05, 0.02, 0, 0, 0])) == (pytest.approx(-0.10), 6)
    assert M.drawdown(pd.Series([0.01, -0.02, 0.0])) == (pytest.approx(0.99 / 1.01 - 1), 2)
    m = M.calculer(pd.Series([-0.10, 0, 0, 0.05, 0, 0], index=pd.date_range("2020-01-01", periods=6)),
                   pd.DataFrame({"pnl": [-0.10, 0.05], "taille": [1.0, 1.0]}), "2020-01-01", "2020-01-07")
    assert m["max_drawdown"] == pytest.approx(-0.10) and m["duree_max_drawdown_jours"] == 6


def _faux_examen(tmp_path, monkeypatch):
    """executer('C') sans lire aucune donnée : travail() et le rapport sont remplacés par des faux."""
    (tmp_path / "verdict_hors_echantillon.json").write_text(json.dumps(
        {v: {"passe": True} for v in P.VARIANTES}))

    def faux_travail(variante, periode, dossier, **kw):
        return {"variante": variante, "temps": {}, "ok": True,
                "lignes": [L._ligne(variante, periode, "strategie", "ok", 1.0, 0.1)]}
    monkeypatch.setattr(L, "travail", faux_travail)
    from gold import rapport as R
    monkeypatch.setattr(R, "generer", lambda **kw: None)
    return dict(dossier=tmp_path, registre=tmp_path / "r.csv", rapport=tmp_path / "R.md", processus=1,
                accord_explicite=True, journal=lambda *a: None)


def test_examen_final_un_seul_passage(tmp_path, monkeypatch):
    kw = _faux_examen(tmp_path, monkeypatch)
    with pytest.raises(PermissionError):
        L.executer("C", ["NA", "EOD", "SE_A"], **kw)                  # 3 stratégies : refusé
    L.executer("C", ["NA", "EOD"], **kw)                              # premier passage : accepté
    with pytest.raises(PermissionError):
        L.executer("C", ["SE_A", "SE_B"], **kw)                       # autres variantes : refusé
    with pytest.raises(PermissionError):
        L.executer("C", ["NA"], **kw)                                 # même variante : refusé
    x = L.lire_registre(kw["registre"])
    assert sorted(x[x.periode == "examen_final"].variante) == ["EOD", "NA"]


def test_examen_final_refuse_si_fichiers_d_examen(tmp_path, monkeypatch):
    kw = _faux_examen(tmp_path, monkeypatch)
    (tmp_path / "NA_examen_final_controle.json").write_text("{}")     # passage interrompu avant le registre
    with pytest.raises(PermissionError):
        L.executer("C", ["EOD"], **kw)


def test_relance_temoin_plante_pas_de_vieux_tirages(tmp_path, monkeypatch):
    """Relance où le témoin plante : l'ancien fichier de tirages ne doit PAS servir à p_aleatoire."""
    from gold import rapport as R
    out, reg = tmp_path / "out", tmp_path / "r.csv"
    L.lire_registre(L.REGISTRE).to_csv(reg, index=False)
    L.travail("EOD", "dev", out, avec_grille=False, n_tirages=5, fenetre=FENETRE)
    f = L.fichiers(out, "EOD", "dev")
    assert len(pd.read_csv(f["aleatoire"])) == 5
    # simule un fichier d'un run précédent (tirages très mauvais : p_aleatoire passerait), puis le témoin plante
    pd.DataFrame({"k": range(5), "graine": range(5), "sharpe": [-99.0] * 5}).to_csv(f["aleatoire"], index=False)

    def plante(*a, **k):
        raise RuntimeError("témoin cassé")
    monkeypatch.setattr(AL, "precalculer", plante)
    res = L.travail("EOD", "dev", out, avec_grille=False, n_tirages=5, fenetre=FENETRE)
    assert ("aleatoire", "erreur") in {(x["mode"], x["statut"]) for x in res["lignes"]}
    assert not f["aleatoire"].exists()
    r = R.calculer_tout(out, registre=reg)["dev"]["EOD"]
    assert np.isnan(r["m"]["p_aleatoire"]) and not r["c"]["p_aleatoire_max"] and not r["passe"]
    # même un vieux fichier remis à la main est ignoré (erreur témoin au contrôle)
    pd.DataFrame({"k": range(5), "graine": range(5), "sharpe": [-99.0] * 5}).to_csv(f["aleatoire"], index=False)
    assert R.charger(out, "EOD", "dev")["aleatoire"] is None


def test_relance_strategie_plante_pas_de_vieux_pnl(tmp_path, monkeypatch):
    from gold import rapport as R
    out = tmp_path / "out"
    L.travail("EOD", "dev", out, avec_grille=False, n_tirages=3, fenetre=FENETRE)
    assert R.charger(out, "EOD", "dev")["ok"]

    def plante(*a, **k):
        raise RuntimeError("stratégie cassée")
    monkeypatch.setattr(B, "simuler_or", plante)
    L.travail("EOD", "dev", out, avec_grille=False, n_tirages=3, fenetre=FENETRE)
    f = L.fichiers(out, "EOD", "dev")
    assert not any(f[k].exists() for k in ("trades", "trades_broker", "pnl", "aleatoire", "grille"))
    assert not R.charger(out, "EOD", "dev")["ok"]


def test_temoin_longueur_differente_ignoree(tmp_path):
    from gold import rapport as R
    out = tmp_path / "out"
    L.travail("EOD", "dev", out, avec_grille=False, n_tirages=4, fenetre=FENETRE)
    f = L.fichiers(out, "EOD", "dev")
    pd.read_csv(f["aleatoire"]).iloc[:2].to_csv(f["aleatoire"], index=False)
    assert R.charger(out, "EOD", "dev")["aleatoire"] is None


def test_eod_settlement_veille_saute_les_feries():
    """Décision (20/11/2026) : après un férié, la « veille » = dernier jour non férié avec settlement."""
    import numpy as np
    import pandas as pd
    from gold.base import commun
    from strategies.or_eod import OrEOD
    # Semaine du lundi 20/01/2020 (Martin Luther King, férié fédéral) : vendredi 17, lundi 20 (férié), mardi 21.
    t = pd.date_range("2020-01-15 23:00", "2020-01-21 22:00", freq="5min")
    t = t[(t.dayofweek != 5) & ~((t.dayofweek == 6) & (t.hour < 23))]   # pas de samedi ni de dimanche avant 18:00 ET
    d = pd.DataFrame({"t": t, "open": 1500.0, "high": 1501.0, "low": 1499.0})
    d["close"] = 1500.0 + np.arange(len(d)) * 0.01
    k = commun(d)
    s = OrEOD.__new__(OrEOD)
    s.k = k
    s.p = {"fenetre_minutes": 30}
    s.preparer_strategie(d)
    jt = pd.Series(k.jt)
    i_mar = np.flatnonzero((jt == pd.Timestamp("2020-01-21")).to_numpy())[0]
    est13h30 = k.est("America/New_York", "13:30")
    i_ven = np.flatnonzero(est13h30 & (jt == pd.Timestamp("2020-01-17")).to_numpy())[0]
    assert s.settle_veille[i_mar] == d.close.iloc[i_ven]
