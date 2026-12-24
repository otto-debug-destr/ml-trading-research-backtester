"""SE_A en démo avec un pont MT5 SIMULÉ (conftest.FakeRoot) : aucun appel réseau.

Tests obligatoires du cahier des charges § 4 : 1 (refus non DÉMO), 3 (fériés), 4 (redémarrage en plein trade), 5 (journal = P&L
broker au centime) ; le 2 (horaires) est dans test_calendrier.py."""
import json

import pytest

import pont as P
import se_a as S
from conftest import Banc, FakeRoot, Horloge, ts
from journal import MODELE, Journal, cout_modele_cote, ligne_trade

T0 = ts("2026-11-23 23:55")          # lundi 18:55 NY ; entrée 19:00 NY = mardi 00:00 UTC (jour de trading 24/11)
ENTREE = ts("2026-11-24 00:00")
SORTIE = ts("2026-11-24 07:30")      # 07:30 Londres (GMT)


def etat_existant(tmp_path, jour="2026-11-23"):
    (tmp_path / "etat.json").write_text(json.dumps({"version": 1, "dernier_jour": jour, "position": None}))


def un_trade(b: Banc, fin=SORTIE + 120):
    b.jusqua(ENTREE + 600)
    b.robot.pas()
    b.h.t = SORTIE - 300
    b.jusqua(fin)


# =========================================================================== 1. refus si compte non DÉMO
def test_1_refus_ordre_si_compte_non_demo(tmp_path):
    h = Horloge(T0)
    root = FakeRoot(h)
    root.trade_mode = 2                                   # ACCOUNT_TRADE_MODE_REAL
    pont = P.Pont(connecteur=lambda: (None, root), log=lambda *_: None)
    pont.connecter()
    with pytest.raises(P.CompteNonDemo):
        pont.acheter(3600.10, 3570.0, 0.66)
    root.positions.append({"ticket": 5, "magic": P.MAGIC, "type": 0, "volume": 0.01})
    with pytest.raises(P.CompteNonDemo):
        pont.fermer_position(root.positions[0], 3600.0)
    root.trade_mode = 1                                   # concours : refusé aussi
    with pytest.raises(P.CompteNonDemo):
        pont.acheter(3600.10, 3570.0, 0.66)
    assert root.ordres == [] and pont.envois == 0


def test_code_de_sortie_3_si_compte_non_demo(tmp_path):
    h = Horloge(T0)
    root = FakeRoot(h)
    root.trade_mode = 2
    j = Journal(tmp_path / "res")
    pont = P.Pont(connecteur=lambda: (None, root), log=lambda *_: None)
    code = S.main(pont=pont, journal=j, etat=tmp_path / "etat.json", systeme=h, dormir=lambda s: None,
                  ntp=lambda: True, max_pas=50, verrou=tmp_path / "se_a.lock")
    assert code == 3 and root.ordres == []
    assert "compte_non_demo" in j.incidents.read_text(encoding="utf-8")


def test_code_3_si_le_compte_change_avant_l_envoi(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(ENTREE - 5)
    b.root.trade_mode = 2                                 # le compte change entre le démarrage et 19:00 NY
    with pytest.raises(P.CompteNonDemo):
        b.jusqua(ENTREE + 60)
    assert b.achats() == []


# =========================================================================== 3. aucun ordre un jour férié
@pytest.mark.parametrize("debut, jour", [("2026-11-25 23:55", "2026-11-26"),     # Thanksgiving
                                         ("2026-11-26 23:55", "2026-11-27"),     # lendemain de Thanksgiving
                                         ("2026-12-23 23:55", "2026-12-24"),     # 24 décembre
                                         ("2026-12-31 23:55", "2027-01-01")])    # jour de l'an
def test_3_aucun_ordre_jour_ferie(tmp_path, banc, debut, jour):
    etat_existant(tmp_path, "2026-11-01")
    b = banc(ts(debut))
    b.jusqua(ts(debut) + 1800)
    assert b.achats() == []
    assert any(x["jour_trading"] == jour and x["decision"] == "ferie" for x in b.decisions())


def test_pas_d_ordre_le_week_end(tmp_path, banc):
    etat_existant(tmp_path, "2026-11-01")
    b = banc(ts("2026-11-27 23:55"))                      # vendredi 18:55 NY -> jour de trading samedi
    b.jusqua(ts("2026-11-28 00:30"))
    assert b.achats() == []
    assert b.decisions()[-1]["decision"] == "week_end"


# =========================================================================== 4. redémarrage en plein trade
def test_4_redemarrage_en_plein_trade_pas_de_second_ordre_et_sortie_a_l_heure(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(ENTREE + 180)
    assert len(b.achats()) == 1
    # redémarrage dans la fenêtre d'entrée, état conservé
    b.nouveau_robot()
    b.jusqua(ENTREE + 420)
    assert len(b.achats()) == 1
    # redémarrage avec etat.json PERDU : la position du broker est reprise, pas de nouvel ordre
    (tmp_path / "etat.json").unlink()
    b.nouveau_robot()
    b.jusqua(ENTREE + 590)
    assert len(b.achats()) == 1
    assert any(i["type"] == "position_adoptee" for i in b.incidents())
    # nuit, puis sortie à 07:30 Londres
    b.h.t = SORTIE - 120
    b.nouveau_robot()
    b.jusqua(SORTIE + 120)
    assert len(b.achats()) == 1 and len(b.ventes()) == 1
    lignes = b.journal.lire()
    assert len(lignes) == 1 and lignes[0]["sortie_tardive"] == "0" and lignes[0]["motif_sortie"] == "horaire"
    t_sortie = lignes[0]["t_decision_sortie_utc"]
    assert "2026-11-24T07:30:00" <= t_sortie < "2026-11-24T07:30:30"
    assert b.root.positions == []


def test_pas_de_second_ordre_si_une_position_magic_existe(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    t = b.root._serveur() - 600                           # position magic ouverte avant (autre instance, crash...)
    b.root.positions.append({"ticket": 777, "time": int(t), "time_msc": int(t * 1000), "type": 0, "magic": P.MAGIC,
                             "identifier": 777, "volume": 0.01, "price_open": 3599.0, "sl": 3560.0, "tp": 0.0,
                             "price_current": 3600.0, "swap": 0.0, "profit": 0.0, "symbol": "XAUUSD+",
                             "comment": "SE_A demo"})
    b.jusqua(ENTREE + 900)
    assert b.achats() == []
    assert any(i["type"] == "position_adoptee" for i in b.incidents())


def test_pas_de_renvoi_si_reponse_d_order_send_perdue(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    envoi = b.root.order_send

    def envoi_puis_panne(req):
        envoi(req)
        raise EOFError("connexion coupée après l'envoi")
    b.root.order_send = envoi_puis_panne
    b.jusqua(ENTREE + 20)
    b.root.order_send = envoi
    b.nouveau_robot()
    b.jusqua(ENTREE + 590)
    assert len(b.achats()) == 1
    e = json.loads(b.etat.read_text())["position"]["entree"]
    assert e["ask"] is not None and "perdue" in e["note"]       # infos d'envoi conservées pour le journal


# =========================================================================== 5. journal = P&L broker au centime
def test_5_journal_recalcule_le_cout_et_retombe_sur_le_pnl_broker(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.commission_par_cote = -0.07
    un_trade(b)
    (l,) = b.journal.lire()
    f = {k: float(v) for k, v in l.items() if k in ("pnl_net_usd", "pnl_net_recalcule_usd", "cout_reel_usd_once",
                                                       "glissement_entree_usd", "glissement_sortie_usd",
                                                       "commission_usd", "cout_modele_usd_once", "pnl_brut_usd")}
    assert abs(f["pnl_net_recalcule_usd"] - f["pnl_net_usd"]) < 0.005
    assert f["glissement_entree_usd"] == pytest.approx(0.03) and f["glissement_sortie_usd"] == pytest.approx(0.02)
    assert f["commission_usd"] == pytest.approx(-0.14 * 65)          # 0,65 lot : commission proportionnelle
    # 0,05 + 0,03 + 0,07 (entrée) + 0,05 + 0,02 + 0,07 (sortie)
    assert f["cout_reel_usd_once"] == pytest.approx(0.29)
    # modèle : spread Dukascopy équivalent (spread broker / 0,556) -> composante spread = demi-spread broker
    assert f["cout_modele_usd_once"] == pytest.approx(2 * (0.05 + 0.2 + 0.035))
    assert l["base_modele"] == "spread_broker_observe_converti_dukascopy"
    assert l["base_recalcul"] == "milieux_moins_cout" and l["statut_cout_sortie"] == "mesure"


def test_journal_identite_avec_swap_commission_et_prix_quelconques():
    """Deals « réels » arbitraires : P&L net broker = (milieu sortie − milieu entrée) × onces − coût × onces."""
    entree = {"trade_id": 1, "bid": 4012.37, "ask": 4012.61, "prix_demande": 4012.61, "atr_rel_m15": 2.1}
    sortie = {"bid": 3998.04, "ask": 3998.33, "prix_demande": 3998.04, "atr_rel_m15": 0.9, "motif": "horaire"}
    deals = [{"entry": 0, "volume": 0.01, "price": 4012.70, "commission": -0.06, "fee": -0.01, "swap": 0.0,
              "profit": 0.0},
             {"entry": 1, "volume": 0.01, "price": 3997.95, "commission": -0.06, "fee": 0.0, "swap": -0.69,
              "profit": round((3997.95 - 4012.70) * 1, 2)}]
    l = ligne_trade(entree, sortie, deals, 100.0)
    assert l["pnl_net_usd"] == pytest.approx(-14.75 - 0.13 - 0.69)
    assert abs(l["pnl_net_recalcule_usd"] - l["pnl_net_usd"]) < 0.005
    assert l["glissement_entree_usd"] == pytest.approx(0.09) and l["glissement_sortie_usd"] == pytest.approx(0.09)
    assert l["cout_modele_entree_usd_once"] == pytest.approx(0.12 + 1.0 + 0.035)   # choc ATR > 1,8
    assert l["cout_modele_litteral_usd_once"] == pytest.approx(0.556 * 0.12 + 1.0 + 0.035 + 0.556 * 0.145 + 0.235)


def test_constantes_du_modele_identiques_au_protocole():
    Pr = pytest.importorskip("gold.protocole")
    assert MODELE == Pr.COUTS_BROKER
    assert cout_modele_cote(0.10, 1.0) == pytest.approx(0.556 * 0.05 + 0.2 + 0.035)


# =========================================================================== fenêtre, filtres, SL
def test_fenetre_entree_depassee_jour_manque(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(ENTREE + 610)                                # service lancé à 19:10:10 NY
    b.jusqua(ENTREE + 1200)
    assert b.achats() == []
    assert any(i["type"] == "jour_manque" for i in b.incidents())


def test_premier_demarrage_apres_la_fenetre_sans_incident(tmp_path, banc):
    b = banc(ENTREE + 3600)                               # aucun etat.json : tout premier lancement
    b.jusqua(ENTREE + 3700)
    assert b.achats() == [] and b.incidents() == []
    assert b.decisions()[-1]["decision"] == "premier_demarrage_apres_fenetre"


def test_entree_dans_la_fenetre_seulement(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(ENTREE - 1)
    assert b.achats() == []
    b.jusqua(ENTREE + 10)
    assert len(b.achats()) == 1


def test_filtre_spread(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.ask = b.root.bid + 0.31                        # médiane 20 j = 10 points = 0,10 $ ; 0,31 > 3 × 0,10
    b.jusqua(ENTREE + 900)
    assert b.achats() == []
    (l,) = b.journal.lire()
    assert l["statut"] == "non_entre_spread" and float(l["spread_median_20j_usd"]) == pytest.approx(0.10)
    assert not any(i["type"] == "jour_manque" for i in b.incidents())


def test_spread_juste_sous_le_seuil_entre(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.ask = b.root.bid + 0.29
    b.jusqua(ENTREE + 60)
    assert len(b.achats()) == 1


def test_sl_toujours_present_et_ordre_conforme(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    un_trade(b)
    (achat,) = b.achats()
    # ATR14 H1 simulé = 10 $ -> SL = ask − 30 $
    assert achat["sl"] == pytest.approx(3600.10 - 30.0) and 0 < achat["sl"] < achat["price"]
    # taille : 2 % de 100 000 $ = 2 000 $ au stop ; (30 $ + marge 0,50 $) × 100 oz = 3 050 $ par lot -> 0,6557 -> 0,65
    assert achat["volume"] == 0.65 and achat["magic"] == 20261120 and achat["deviation"] == 20
    assert achat["type_filling"] == 1 and achat["comment"] == "SE_A demo" and achat["type"] == 0
    (vente,) = b.ventes()
    assert str(vente["position"]) == b.journal.lire()[0]["trade_id"]
    assert vente["type"] == 1 and vente["volume"] == 0.65


def test_sl_respecte_trade_stops_level(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    for k in b.root.demi_range:
        b.root.demi_range[k] = 0.01                       # ATR minuscule : SL trop près du prix
    b.jusqua(ENTREE + 30)
    (achat,) = b.achats()
    assert achat["sl"] <= b.root.bid - 20 * 0.01 - 0.01 + 1e-9


def test_leve_erreur_si_sl_absent(tmp_path):
    h = Horloge(T0)
    root = FakeRoot(h)
    pont = P.Pont(connecteur=lambda: (None, root), log=lambda *_: None)
    pont.connecter()
    with pytest.raises(P.SLManquant):
        pont.acheter(3600.10, None, 0.01)
    req = pont._requete("ORDER_TYPE_BUY", 3600.10, 0.66)
    for sl in (None, 0.0, float("nan"), 3600.10, 3700.0):
        r = dict(req)
        if sl is not None:
            r["sl"] = sl
        with pytest.raises(P.SLManquant):
            pont._envoyer(r)
    for v in (0.0, 0.005, 0.015, 2.01, 50.0, float("nan"), float("inf"), -0.5, None, True, "0.5"):
        with pytest.raises(ValueError):
            pont._envoyer(dict(req, sl=3570.0, volume=v))  # hors [0,01 ; 2,00] ou pas multiple de 0,01
    assert root.ordres == []


def test_entree_refusee_pas_de_nouvel_essai(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.retcode = 10004
    b.jusqua(ENTREE + 900)
    assert len(b.root.ordres) == 1
    assert any(i["type"] == "entree_refusee" for i in b.incidents())


# =========================================================================== sorties, pannes, contrôles
def test_sortie_tardive_apres_panne(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(ENTREE + 60)
    b.h.t = SORTIE - 1800
    b.jusqua(SORTIE - 1700)
    b.root.muet = True                                    # pont muet de 07:01 à 08:00
    b.jusqua(SORTIE + 1800)
    assert b.ventes() == []
    b.root.muet = False
    b.jusqua(SORTIE + 1900)
    assert len(b.ventes()) == 1
    (l,) = b.journal.lire()
    assert l["sortie_tardive"] == "1"
    types = [i["type"] for i in b.incidents()]
    assert "pont_muet" in types and "sortie_tardive" in types and "pont_retabli" in types


def test_sortie_par_le_stop(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(ENTREE + 60)
    b.root.toucher_sl()
    b.jusqua(ENTREE + 120)
    (l,) = b.journal.lire()
    assert l["motif_sortie"] == "stop" and float(l["pnl_brut_usd"]) == pytest.approx((3570.10 - 3600.13) * 65, abs=0.01)
    assert float(l["risque_usd_au_stop"]) <= 2000.0 and float(l["volume_lots"]) == 0.65
    assert b.ventes() == []
    b.jusqua(ENTREE + 600)
    assert len(b.achats()) == 1                           # pas de ré-entrée après le stop


def test_ecart_serveur_anormal_aucun_ordre(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.decalage_serveur = 3 * 3600                    # UTC+3 en hiver US : rollover ≠ 17:00 NY
    b.jusqua(ENTREE + 900)
    assert b.achats() == []
    types = {i["type"] for i in b.incidents()}
    assert "ecart_serveur" in types and "jour_manque" in types


def test_trading_algo_desactive_incident_sans_ordre(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.terminal_ok["trade_allowed"] = False
    b.jusqua(ENTREE + 900)
    assert b.achats() == []
    assert any(i["type"] == "trading_interdit" for i in b.incidents())


def test_marche_ferme_pas_d_entree_note_au_journal(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.tick_fige = int((ts("2026-11-20 21:59") + 7200) * 1000)   # dernier tick vendredi : rien ne bouge
    b.jusqua(ENTREE + 900)
    assert b.achats() == []
    (l,) = b.journal.lire()
    assert l["statut"] == "non_entre_marche_ferme"
    assert not any(i["type"] in ("jour_manque", "ecart_serveur") for i in b.incidents())


def test_ntp_non_synchronise_aucun_ordre(tmp_path):
    etat_existant(tmp_path)
    b = Banc(tmp_path, T0)
    b.nouveau_robot(ntp=False)
    b.jusqua(ENTREE + 900)
    assert b.achats() == []
    assert any(i["type"] == "ntp" for i in b.incidents())


def test_login_via_env_si_compte_vide_sans_afficher_les_identifiants(tmp_path):
    (tmp_path / ".env").write_text("MT5_LOGIN=123456\nMT5_PASSWORD=motdepasse-secret\nMT5_SERVER=Serveur-Demo\n")
    h = Horloge(T0)
    root = FakeRoot(h)
    root.compte_vide = True
    logs = []
    pont = P.Pont(connecteur=lambda: (None, root), env=str(tmp_path / ".env"), log=logs.append)
    pont.connecter()
    assert root.logins == 1
    assert not any(s in " ".join(logs) for s in ("123456", "motdepasse-secret", "Serveur-Demo"))
    root2 = FakeRoot(h)
    P.Pont(connecteur=lambda: (None, root2), env=str(tmp_path / ".env"), log=logs.append).connecter()
    assert root2.logins == 0                              # compte déjà connecté : pas de login


def test_battement_de_coeur(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(T0 + 130)
    hb = json.loads((b.journal.dossier / "heartbeat").read_text())
    assert hb["pont_ok"] is True and hb["source_heure"] == "broker"


# =========================================================================== indicateurs = backtest
def test_atr_wilder_identique_xau_contexte():
    pd = pytest.importorskip("pandas")
    np = pytest.importorskip("numpy")
    C = pytest.importorskip("xau.contexte")
    rng = np.random.default_rng(1)
    c = 3000 + np.cumsum(rng.normal(0, 3, 400))
    df = pd.DataFrame({"open": c, "high": c + rng.uniform(0, 5, 400), "low": c - rng.uniform(0, 5, 400), "close": c})
    ref = C.atr_rma(df, 14).to_numpy()
    b = df.to_dict("records")
    assert S.atr_wilder(b) == pytest.approx(ref[-1], rel=1e-12)
    assert S.atr_serie(b) == pytest.approx(list(ref), rel=1e-12)


def test_atr_relatif_m15_identique_gold_couts():
    pd = pytest.importorskip("pandas")
    np = pytest.importorskip("numpy")
    C = pytest.importorskip("xau.contexte")
    rng = np.random.default_rng(2)
    n = 1200
    t = pd.date_range("2026-01-05", periods=n, freq="15min")
    c = 3000 + np.cumsum(rng.normal(0, 2, n))
    m15 = pd.DataFrame({"t": t, "open": c, "high": c + rng.uniform(0, 4, n), "low": c - rng.uniform(0, 4, n),
                        "close": c})
    m15["tf"] = m15.t + pd.Timedelta("15min")
    A = C.atr_rma(m15, 14)
    moy = pd.Series(A.values, index=m15.tf).rolling("5D").mean().values
    ref = (A / moy).to_numpy()[-1]
    bougies = [{"time": int(x.timestamp()), "open": o, "high": h, "low": lo, "close": cl}
               for x, o, h, lo, cl in zip(m15.t, m15.open, m15.high, m15.low, m15.close)]
    fin = bougies[-1]["time"] + 900
    assert S.atr_relatif_m15(bougies, fin) == pytest.approx(ref, rel=1e-12)
    # la bougie en cours (non clôturée) est ignorée
    assert S.atr_relatif_m15(bougies, fin - 1) != pytest.approx(ref, rel=1e-12)


# =========================================================================== taille au risque 2 %
def test_taille_lots_arrondi_vers_le_bas_et_plafond():
    T = S.taille_lots
    assert T(100000, 0.02, 3600.10, 3570.10, 100, 0.01, 0.01, 100) == 0.66     # 2000 / 3000 = 0,666
    assert T(100000, 0.02, 3600.00, 3540.00, 100, 0.01, 0.01, 100) == 0.33     # stop 60 $ : 0,333
    assert T(100000, 0.02, 3600.00, 3595.00, 100, 0.01, 0.01, 100) == P.VOLUME_MAX   # 4 lots -> plafond 2,00
    assert T(100000, 0.02, 3600.00, 3595.00, 100, 0.01, 0.01, 1.5) == 1.5     # plafond broker plus bas
    assert T(100, 0.02, 3600.00, 3540.00, 100, 0.01, 0.01, 100) is None       # < lot min : pas d'entrée
    for args in [(0, 0.02, 3600, 3540), (100000, 0.02, 3600, 3600), (100000, 0.02, 3600, 3700),
                 (float("nan"), 0.02, 3600, 3540), (100000, 0.02, float("inf"), 3540)]:
        assert T(*args, 100, 0.01, 0.01, 100) is None
    for solde in (1234.5, 99999.99, 100000, 250000):
        for d in (0.37, 7.3, 31.11, 59.99, 123.4):
            v = T(solde, 0.02, 3600.0, 3600.0 - d, 100, 0.01, 0.01, 100)
            if v is not None:
                assert P.volume_valide(v) and d * 100 * v <= 0.02 * solde + 1e-6


def test_taille_suit_le_solde_et_le_risque_ne_depasse_jamais_2_pourcent(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.solde = 50000.0
    b.jusqua(ENTREE + 60)
    (achat,) = b.achats()
    assert achat["volume"] == 0.32                        # 1000 / 3050 = 0,328
    assert (achat["price"] - achat["sl"]) * 100 * achat["volume"] <= 1000.0 + 1e-6


def test_solde_illisible_aucun_ordre(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.solde = None
    b.jusqua(ENTREE + 60)
    assert b.achats() == []
    types = {i["type"] for i in b.incidents()}
    assert "solde" in types and "exception" not in types


@pytest.mark.parametrize("solde", [0.0, -5.0, float("nan"), "100000"])
def test_solde_invalide_aucun_ordre(tmp_path, banc, solde):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.solde = solde
    b.jusqua(ENTREE + 60)
    assert b.achats() == []
    types = {i["type"] for i in b.incidents()}
    assert "solde" in types and "exception" not in types


def test_glissement_entree_risque_reste_sous_2_pourcent(tmp_path, banc):
    """Taille calculée sur ask + 0,50 $ : un glissement d'entrée de 0,45 $ garde (exécuté − SL) × 100 × lots ≤ 2 %."""
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.glis_entree = 0.45
    b.jusqua(ENTREE + 60)
    (achat,) = b.achats()
    pos = b.root.positions[0]
    assert (pos["price_open"] - pos["sl"]) * 100 * pos["volume"] <= 2000.0 + 1e-6
    e = json.loads(b.etat.read_text())["position"]["entree"]
    assert e["risque_usd_au_stop"] == pytest.approx((pos["price_open"] - pos["sl"]) * 100 * pos["volume"])


def test_fermeture_partielle_reliquat_ferme_et_une_seule_ligne_complete(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.commission_par_cote = -0.07
    b.jusqua(ENTREE + 60)
    (achat,) = b.achats()
    v = achat["volume"]
    b.root.partiel_sortie = 0.30                          # 1re fermeture : 0,30 lot seulement
    b.jusqua(SORTIE + 300)
    ventes = b.ventes()
    assert [x["volume"] for x in ventes] == [v, round(v - 0.30, 2)]
    assert b.root.positions == []
    (l,) = b.journal.lire()                               # UNE ligne, avec toute la sortie
    assert float(l["volume_lots"]) == v
    assert abs(float(l["pnl_net_recalcule_usd"]) - float(l["pnl_net_usd"])) < 0.005
    types = [i["type"] for i in b.incidents()]
    assert "fermeture_partielle" in types
    assert not {"recalcul_pnl", "etat_perime", "position_adoptee", "exception"} & set(types)
    assert json.loads(b.etat.read_text())["position"] is None
