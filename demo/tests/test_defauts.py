"""Défauts trouvés lors des 3 révisions de l'étape 2 (23/11/2026) : un test par défaut, qui le reproduisait avant le
correctif (pont MT5 SIMULÉ, aucun appel réseau, aucun ordre réel)."""
import csv
import fcntl
import json

import pytest

import pont as P
import se_a as S
from conftest import Banc, FakeRoot, Horloge, ts
from journal import Journal, cout_modele_cote, cout_modele_cote_broker, ligne_trade

T0 = ts("2026-11-23 23:55")          # lundi 18:55 NY
ENTREE = ts("2026-11-24 00:00")      # lundi 19:00 NY (jour de trading 24/11)
SORTIE = ts("2026-11-24 07:30")      # 07:30 Londres


def etat_existant(tmp_path, jour="2026-11-23"):
    (tmp_path / "etat.json").write_text(json.dumps({"version": 1, "dernier_jour": jour, "position": None}))


def types(b):
    return [i["type"] for i in b.incidents()]


# =========================================================================== D1 : deux instances concurrentes
def test_d1_deux_instances_concurrentes_un_seul_achat(tmp_path):
    etat_existant(tmp_path)
    b = Banc(tmp_path, T0)
    pont_b = P.Pont(connecteur=lambda: (None, b.root), env=str(tmp_path / ".env"), log=b.logs.append)
    rob_b = S.SEA(pont_b, b.journal, b.etat, systeme=b.h, ntp=lambda: True, log=b.logs.append)
    rob_b.demarrer()
    while b.h.t < ENTREE:
        b.robot.pas()
        rob_b.pas()
        b.h.t += 5
    lire = b.root.copy_rates_from_pos
    fait = []

    def m5_lent(s, tf, debut, n):           # pendant la lecture M5 de A, B fait un cycle complet
        if tf == 5 and not fait:
            fait.append(1)
            rob_b.pas()
        return lire(s, tf, debut, n)
    b.root.copy_rates_from_pos = m5_lent
    b.robot.pas()
    assert fait and len(b.achats()) == 1, f"achats: {len(b.achats())}"
    for _ in range(30):                    # cycles suivants : aucune fermeture de « doublon »
        b.h.t += 5
        b.robot.pas()
        rob_b.pas()
    assert len(b.achats()) == 1 and b.ventes() == [] and len(b.root.positions) == 1


def test_d1_verrou_d_instance_main_refuse_une_seconde_instance(tmp_path):
    verrou = tmp_path / "se_a.lock"
    h = Horloge(T0)
    root = FakeRoot(h)
    f = open(verrou, "w")
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)        # une première instance tient le verrou
    try:
        pont = P.Pont(connecteur=lambda: (None, root), log=lambda *_: None)
        code = S.main(pont=pont, journal=Journal(tmp_path / "res"), etat=tmp_path / "etat.json", systeme=h,
                      dormir=lambda s: None, ntp=lambda: True, max_pas=5, verrou=verrou)
        assert code == S.CODE_DEJA_EN_COURS and root.appels == [] and root.ordres == []
    finally:
        f.close()
    # verrou libéré : l'instance démarre
    code = S.main(pont=P.Pont(connecteur=lambda: (None, root), log=lambda *_: None), journal=Journal(tmp_path / "r2"),
                  etat=tmp_path / "etat.json", systeme=h, dormir=lambda s: None, ntp=lambda: True, max_pas=2,
                  verrou=verrou)
    assert code == 0


# =========================================================================== D2 : login dans les journaux
class RootLoginBridge(FakeRoot):
    """Comme bridge.exposed_login : int(login) côté pont (ValueError qui contient la valeur)."""

    def login(self, login, password, server):
        int(login)
        return super().login(login, password, server)


class RootLoginBavard(FakeRoot):
    def login(self, login, password, server):
        raise RuntimeError(f"échec pour {login} / {password} / {server}")


@pytest.mark.parametrize("valeur", ['"99887766"', "'99887766'", "99887766 # démo", " 99887766 "])
def test_d2_login_jamais_dans_incidents_ni_logs(tmp_path, valeur):
    (tmp_path / ".env").write_text(f"MT5_LOGIN={valeur}\nMT5_PASSWORD=secret-xyz\nMT5_SERVER=Srv-Demo\n")
    b = Banc(tmp_path, T0, root=None)
    b.root.__class__ = RootLoginBridge
    b.root.compte_vide = True
    b.nouveau_robot()
    b.jusqua(T0 + 120)
    texte = " ".join(b.logs) + (b.journal.incidents.read_text() if b.journal.incidents.exists() else "")
    for s in ("99887766", "secret-xyz", "Srv-Demo"):
        assert s not in texte
    assert b.root.logins >= 1                       # login nettoyé : accepté


@pytest.mark.parametrize("valeur", ["99887766", "abc123", ""])
def test_d2_exception_du_pont_sur_login_jamais_recopiee(tmp_path, valeur):
    (tmp_path / ".env").write_text(f"MT5_LOGIN={valeur}\nMT5_PASSWORD=secret-xyz\nMT5_SERVER=Srv-Demo\n")
    b = Banc(tmp_path, T0)
    b.root.__class__ = RootLoginBavard
    b.root.compte_vide = True
    b.nouveau_robot()
    b.jusqua(T0 + 400)
    texte = " ".join(b.logs) + (b.journal.incidents.read_text() if b.journal.incidents.exists() else "")
    for s in ("secret-xyz", "Srv-Demo") + ((valeur,) if valeur else ()):
        assert s not in texte
    assert b.root.ordres == []


# =========================================================================== D3 : account_info vide un instant
class RootCompteClignotant(FakeRoot):
    vide_dans = None

    def account_info(self):
        if self.vide_dans is not None:
            self.vide_dans -= 1
            if self.vide_dans == 0:
                self.vide_dans = None
                return self._j("account_info", None)
        return super().account_info()


def test_d3_account_info_vide_un_instant_pas_de_code_3_et_sortie_faite(tmp_path):
    etat_existant(tmp_path)
    b = Banc(tmp_path, T0)
    b.root.__class__ = RootCompteClignotant
    b.jusqua(ENTREE + 60)
    b.h.t = SORTIE - 300
    b.jusqua(SORTIE - 5)
    b.root.vide_dans = 2               # 1 = trading_autorise (OK), 2 = contrôle DÉMO juste avant l'envoi
    code = S.main(pont=P.Pont(connecteur=lambda: (None, b.root), log=b.logs.append), journal=b.journal,
                  etat=b.etat, systeme=b.h, dormir=lambda s: setattr(b.h, "t", b.h.t + s), ntp=lambda: True,
                  max_pas=40, verrou=tmp_path / "se_a.lock")
    assert code == 0
    assert b.root.positions == [] and len(b.ventes()) >= 1
    assert "compte_non_demo" not in types(b)


def test_d3_trade_mode_reel_toujours_code_3(tmp_path):
    h = Horloge(T0)
    root = FakeRoot(h)
    pont = P.Pont(connecteur=lambda: (None, root), log=lambda *_: None)
    pont.connecter()
    root.compte_vide = True
    with pytest.raises(P.ErreurPont):
        pont.verifier_demo()               # illisible : on retentera, pas de code 3
    root.compte_vide = False
    root.trade_mode = 2
    with pytest.raises(P.CompteNonDemo):
        pont.verifier_demo()


def test_d3_envoi_annule_avant_order_send_jour_pas_perdu(tmp_path):
    etat_existant(tmp_path)
    b = Banc(tmp_path, T0)
    b.root.__class__ = RootCompteClignotant
    b.jusqua(ENTREE - 5)
    b.root.vide_dans = 2               # trading_autorise OK, puis contrôle DÉMO de l'achat illisible
    b.jusqua(ENTREE + 60)
    assert len(b.achats()) == 1        # nouvel essai au cycle suivant, dans la fenêtre


# =========================================================================== D4 : etat.json périmé
def test_d4_etat_json_perime_pas_de_double_ligne(tmp_path):
    etat_existant(tmp_path)
    b = Banc(tmp_path, T0)
    b.jusqua(ENTREE + 60)
    instantane = b.etat.read_text()
    b.h.t = SORTIE - 120
    b.jusqua(SORTIE + 120)
    assert len(b.journal.lire()) == 1
    b.etat.write_text(instantane)
    b.nouveau_robot()
    b.jusqua(SORTIE + 400)
    assert len(b.journal.lire()) == 1
    assert "etat_perime" in types(b)
    assert json.loads(b.etat.read_text())["position"] is None


def test_d4_etat_json_illisible_signale_et_sauvegarde(tmp_path):
    (tmp_path / "etat.json").write_text("{pas du json")
    b = Banc(tmp_path, T0)
    assert "etat_illisible" in types(b)
    assert list(tmp_path.glob("etat.json.illisible-*"))


# =========================================================================== D5 : jour manqué noté « marché fermé »
def test_d5_redemarrage_en_fin_de_fenetre_jour_manque_pas_marche_ferme(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(ENTREE + 597)                          # relance à 19:09:57 NY, ticks vivants
    b.jusqua(ENTREE + 700)
    assert b.achats() == []
    assert not any(l["statut"] == "non_entre_marche_ferme" for l in b.journal.lire())
    assert "jour_manque" in types(b) and b.decisions()[-1]["decision"] == "manque"


def test_d5_relance_puis_pont_muet_jour_manque(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(ENTREE + 30)
    b.robot.pas()
    b.root.muet = True
    b.h.t += 5
    b.jusqua(ENTREE + 900)
    b.root.muet = False
    b.jusqua(ENTREE + 1000)
    assert "jour_manque" in types(b)
    assert not any(l["statut"] == "non_entre_marche_ferme" for l in b.journal.lire())


def test_d5_marche_vu_ferme_puis_pont_muet_jour_manque(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.root.tick_fige = int((ts("2026-11-23 22:59") + 7200) * 1000)
    b.jusqua(ENTREE + 60)                           # marché vu fermé à 19:01
    b.root.muet = True
    b.jusqua(ENTREE + 900)
    b.root.muet = False
    b.jusqua(ENTREE + 1000)
    assert "jour_manque" in types(b)


# =========================================================================== D6 : exemption du premier démarrage
def test_d6_premier_demarrage_avant_la_fenetre_pont_absent_jour_manque(tmp_path, banc):
    b = banc(ENTREE - 1800)                         # aucun etat.json, lancé à 18:30 NY
    b.root.muet = True
    b.jusqua(ENTREE + 1200)                         # pont indisponible jusqu'à 19:20 NY
    b.root.muet = False
    b.jusqua(ENTREE + 1300)
    assert b.decisions()[-1]["decision"] == "manque"
    assert "jour_manque" in types(b)


# =========================================================================== D7 : position bloquée après le rollover
def test_d7_position_bloquee_rollover_signale_et_vraie_cause(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(ENTREE + 60)
    b.h.t = SORTIE - 300
    b.root.terminal_ok["trade_allowed"] = False     # Algo Trading coupé de 07:25 Londres à 19:30 NY le lendemain
    b.jusqua(ts("2026-11-25 00:30"), pas=30)
    b.root.terminal_ok["trade_allowed"] = True
    b.jusqua(ts("2026-11-25 00:40"))
    assert len(b.ventes()) == 1 and b.journal.lire()[0]["sortie_tardive"] == "1"
    inc = b.incidents()
    assert [i["type"] for i in inc].count("rollover_traverse") == 1
    (jm,) = [i for i in inc if i["type"] == "jour_manque"]
    assert jm["jour_trading"] == "2026-11-25" and "encore ouverte" in jm["message"]


# =========================================================================== D8 : week-end, fermeture refusée en boucle
def test_d8_week_end_pas_de_fermeture_en_boucle(tmp_path, banc):
    etat_existant(tmp_path, "2026-12-03")
    b = banc(ts("2026-12-03 23:55"))                # jeudi 18:55 NY
    b.jusqua(ts("2026-12-04 00:01"))
    assert len(b.achats()) == 1
    b.h.t = ts("2026-12-04 07:25")
    b.root.terminal_ok["trade_allowed"] = False     # sortie du vendredi bloquée
    b.jusqua(ts("2026-12-04 22:00"), pas=30)        # vendredi 17:00 NY : fermeture du marché
    b.root.tick_fige = int(b.root._serveur() * 1000)
    b.root.retcode = 10018
    b.jusqua(ts("2026-12-04 23:00"), pas=30)
    b.root.terminal_ok["trade_allowed"] = True      # Algo Trading revient à 18:00 NY, marché fermé
    n0 = len(b.root.ordres)
    b.jusqua(ts("2026-12-06 23:00"), pas=30)        # tout le week-end
    assert len(b.root.ordres) - n0 == 0
    t = types(b)
    assert t.count("sortie_marche_ferme") == 1 and t.count("fermeture_refusee") == 0
    b.root.tick_fige, b.root.retcode = None, 10009  # réouverture dimanche 18:00 NY
    b.jusqua(ts("2026-12-06 23:10"))
    assert len(b.ventes()) == 1 and b.root.positions == []


def test_d8_fermeture_refusee_une_ligne_par_heure(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(ENTREE + 60)
    b.root.retcode = 10004                          # requote à chaque essai, marché ouvert
    b.h.t = SORTIE - 60
    b.jusqua(SORTIE + 1800)
    assert len(b.ventes()) > 10                     # on retente bien toutes les 30 s
    assert types(b).count("fermeture_refusee") == 1


# =========================================================================== D9 : courte panne à la sortie
def test_d9_sortie_apres_panne_courte_marquee_tardive(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(ENTREE + 60)
    b.h.t = SORTIE - 600
    b.jusqua(SORTIE - 595)                          # service arrêté de 07:20 à 07:39
    b.h.t = SORTIE + 540
    b.nouveau_robot()
    b.jusqua(SORTIE + 700)
    (l,) = b.journal.lire()
    assert l["sortie_tardive"] == "1" and "sortie_tardive" in types(b)


# =========================================================================== D10 : tick lu avant les lectures lourdes
class RootPrixMouvant(FakeRoot):
    bouge = None                                    # {"M5": +0.5} ou {"M15": -0.4}

    def copy_rates_from_pos(self, s, tf, debut, n):
        nom = {5: "M5", 15: "M15", 16385: "H1"}[tf]
        out = super().copy_rates_from_pos(s, tf, debut, n)
        if self.bouge and nom in self.bouge:
            d = self.bouge.pop(nom)
            self.bid, self.ask = round(self.bid + d, 2), round(self.ask + d, 2)
        return out


def test_d10_bid_ask_lus_au_moment_de_l_envoi(tmp_path):
    etat_existant(tmp_path)
    b = Banc(tmp_path, T0)
    b.root.__class__ = RootPrixMouvant
    b.jusqua(ENTREE - 5)
    b.root.bouge = {"M5": 0.5}
    b.jusqua(ENTREE + 60)
    b.h.t = SORTIE - 60
    b.jusqua(SORTIE - 5)
    b.root.bouge = {"M15": -0.4}
    b.jusqua(SORTIE + 120)
    (l,) = b.journal.lire()
    assert float(l["ask_entree"]) == pytest.approx(3600.60)
    assert float(l["glissement_entree_usd"]) == pytest.approx(0.03)
    assert float(l["bid_sortie"]) == pytest.approx(3600.10)
    assert float(l["glissement_sortie_usd"]) == pytest.approx(0.02)
    assert float(l["cout_reel_usd_once"]) == pytest.approx(0.29)
    assert l["t_tick_entree_utc"] and l["t_tick_sortie_utc"]


# =========================================================================== D11 : facteur 0,556 appliqué deux fois
def test_d11_modele_sur_spread_broker_sans_double_facteur():
    for s in (0.10, 0.35):
        assert cout_modele_cote_broker(s, 1.0) == pytest.approx(s / 2 + 0.235)
        assert cout_modele_cote_broker(s, 2.0) == pytest.approx(s / 2 + 1.035)
    assert cout_modele_cote(0.63, 1.0) == pytest.approx(0.556 * 0.315 + 0.235)     # formule gold/couts intacte


def test_d11_journal_base_et_colonne_litterale(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(ENTREE + 60)
    b.h.t = SORTIE - 60
    b.jusqua(SORTIE + 120)
    (l,) = b.journal.lire()
    assert l["base_modele"] == "spread_broker_observe_converti_dukascopy"
    assert float(l["cout_modele_usd_once"]) == pytest.approx(2 * (0.05 + 0.235))
    assert float(l["cout_modele_litteral_usd_once"]) == pytest.approx(2 * (0.556 * 0.05 + 0.235))


# =========================================================================== D12 : contrôle indépendant des cotations
class RootLatence(FakeRoot):
    saut = 0.0

    def order_send(self, req):
        self.bid, self.ask = round(self.bid + self.saut, 2), round(self.ask + self.saut, 2)
        return super().order_send(req)


def test_d12_cotation_order_send_divergente_incident(tmp_path):
    etat_existant(tmp_path)
    b = Banc(tmp_path, T0)
    b.root.__class__ = RootLatence
    b.root.saut = 0.10                              # le marché bouge entre la lecture du tick et l'exécution
    b.jusqua(ENTREE + 60)
    b.h.t = SORTIE - 60
    b.root.saut = 0.0
    b.jusqua(SORTIE + 120)
    (l,) = b.journal.lire()
    assert float(l["ask_order_send_entree"]) == pytest.approx(3600.20)
    assert "cotation_divergente" in types(b)
    assert abs(float(l["ecart_recalcul_usd"])) < 0.005        # l'identité, elle, ne voit rien


def test_d12_cotations_concordantes_pas_d_incident(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(ENTREE + 60)
    b.h.t = SORTIE - 60
    b.jusqua(SORTIE + 120)
    (l,) = b.journal.lire()
    assert "cotation_divergente" not in types(b)
    assert float(l["ecart_cotation_entree_usd"]) == pytest.approx(0.0)
    assert float(l["delai_tick_execution_entree_s"]) < 2


# =========================================================================== D13 : sortie tardive exclue des coûts
def test_d13_sortie_tardive_couts_de_sortie_exclus():
    entree = {"trade_id": 1, "bid": 3600.0, "ask": 3600.1, "prix_demande": 3600.1, "atr_rel_m15": 1.0}
    sortie = {"bid": 3610.0, "ask": 3610.1, "prix_demande": 3610.0, "atr_rel_m15": 1.0, "motif": "horaire",
              "sortie_tardive": True}
    deals = [{"entry": 0, "volume": 0.01, "price": 3600.13, "commission": -0.07, "fee": 0.0, "swap": 0.0,
              "profit": 0.0},
             {"entry": 1, "volume": 0.01, "price": 3609.98, "commission": -0.07, "fee": 0.0, "swap": 0.0,
              "profit": 9.85}]
    l = ligne_trade(entree, sortie, deals, 100.0)
    for k in ("glissement_sortie_usd", "cout_reel_sortie_usd_once", "cout_modele_sortie_usd_once",
              "cout_reel_usd_once", "cout_modele_usd_once", "ecart_reel_moins_modele_usd_once"):
        assert l[k] is None, k
    assert l["cout_reel_entree_usd_once"] == pytest.approx(0.05 + 0.03 + 0.07)
    assert l["glissement_sortie_info_tardive_usd"] == pytest.approx(0.02)
    assert l["statut_cout_sortie"] == "tardive_exclue"
    assert abs(l["ecart_recalcul_usd"]) < 0.005


# =========================================================================== D14 : sortie par le stop
def test_d14_stop_pnl_recontrole_et_couts_connus(tmp_path, banc):
    etat_existant(tmp_path)
    b = banc(T0)
    b.jusqua(ENTREE + 60)
    sl = b.root.positions[0]["sl"]
    b.root.bid, b.root.ask = round(sl - 0.05, 2), round(sl + 0.05, 2)
    b.root.toucher_sl(glissement=0.12)
    b.jusqua(ENTREE + 120)
    (l,) = b.journal.lire()
    assert l["motif_sortie"] == "stop"
    assert l["pnl_net_recalcule_usd"] != "" and abs(float(l["ecart_recalcul_usd"])) < 0.005
    assert float(l["commission_usd_once"]) == pytest.approx(0.14)
    assert float(l["swap_usd_once"]) == pytest.approx(0.0)
    assert float(l["glissement_stop_usd"]) == pytest.approx(0.12)
    assert l["statut_cout_sortie"] == "approximatif_spread_au_constat" and l["base_recalcul"] == "prix_executes"
    assert l["cout_reel_usd_once"] != "" and l["cout_modele_usd_once"] != ""


def test_d14_fermeture_externe_pnl_recontrole():
    entree = {"trade_id": 1, "bid": 3600.0, "ask": 3600.1, "prix_demande": 3600.1, "atr_rel_m15": 1.0}
    sortie = {"motif": "externe(reason=0)"}
    deals = [{"entry": 0, "volume": 0.01, "price": 3600.13, "commission": -0.07, "fee": 0.0, "swap": 0.0,
              "profit": 0.0},
             {"entry": 1, "volume": 0.01, "price": 3605.00, "commission": -0.07, "fee": 0.0, "swap": -0.69,
              "profit": 4.87}]
    l = ligne_trade(entree, sortie, deals, 100.0)
    assert l["pnl_net_recalcule_usd"] == pytest.approx(4.87 - 0.14 - 0.69)
    assert abs(l["ecart_recalcul_usd"]) < 0.005
    assert l["commission_usd_once"] == pytest.approx(0.14) and l["swap_usd_once"] == pytest.approx(0.69)
    assert l["statut_cout_sortie"] == "cout_sortie_indisponible"
