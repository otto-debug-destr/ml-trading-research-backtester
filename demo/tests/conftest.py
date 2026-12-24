"""Pont MT5 SIMULÉ (aucun appel réseau) : FakeRoot imite demo/docker/bridge.py (chaque méthode renvoie du texte JSON,
les requêtes d'ordre arrivent en tuple de paires), avec une horloge contrôlée par le test."""
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

DEMO = Path(__file__).resolve().parents[1]
if str(DEMO) not in sys.path:
    sys.path.insert(0, str(DEMO))

import calendrier as K  # noqa: E402
import pont as P  # noqa: E402
import se_a as S  # noqa: E402
from journal import Journal  # noqa: E402

# Valeurs relevées le 23/11/2026 sur le pont réel (lecture seule)
CONSTANTES = {"ACCOUNT_TRADE_MODE_DEMO": 0, "ACCOUNT_TRADE_MODE_CONTEST": 1, "ACCOUNT_TRADE_MODE_REAL": 2,
              "TIMEFRAME_M5": 5, "TIMEFRAME_M15": 15, "TIMEFRAME_H1": 16385, "TRADE_ACTION_DEAL": 1,
              "ORDER_TYPE_BUY": 0, "ORDER_TYPE_SELL": 1, "ORDER_FILLING_IOC": 1, "ORDER_TIME_GTC": 0,
              "TRADE_RETCODE_DONE": 10009, "TRADE_RETCODE_DONE_PARTIAL": 10010, "TRADE_RETCODE_REQUOTE": 10004,
              "DEAL_ENTRY_IN": 0, "DEAL_ENTRY_OUT": 1, "POSITION_TYPE_BUY": 0, "SYMBOL_TRADE_MODE_FULL": 4,
              "DEAL_REASON_CLIENT": 0, "DEAL_REASON_EXPERT": 3, "DEAL_REASON_SL": 4}

SYMBOLE_INFO = {"name": "XAUUSD+", "digits": 2, "point": 0.01, "trade_tick_size": 0.01, "trade_contract_size": 100.0,
                "volume_min": 0.01, "volume_step": 0.01, "volume_max": 100.0, "trade_stops_level": 20, "trade_freeze_level": 0,
                "trade_mode": 4, "trade_exemode": 2, "filling_mode": 2, "swap_mode": 1, "swap_long": -69.21,
                "swap_short": 30.92, "currency_profit": "USD"}


def ts(s: str) -> float:
    """'2026-11-24 00:00' (UTC) -> timestamp."""
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()


class FakeRoot:
    def __init__(self, horloge):
        self.h = horloge                 # objet avec .t (timestamp UTC système)
        self.trade_mode = 0
        self.solde = 100000.0
        self.partiel_sortie = None       # volume exécuté à la prochaine fermeture (exécution partielle IOC)
        self.compte_vide = False
        self.terminal_ok = {"connected": True, "trade_allowed": True, "tradeapi_disabled": False}
        self.bid, self.ask = 3600.00, 3600.10
        self.glis_entree, self.glis_sortie = 0.03, 0.02
        self.commission_par_cote = -0.07   # par 0,01 lot
        self.swap = 0.0
        self.spread_bougies = 10
        self.demi_range = {"H1": 5.0, "M15": 2.0, "M5": 1.0}
        self.decalage_serveur = None       # None = décalage attendu (NY + 7 h)
        self.tick_fige = None              # time_msc figé (marché fermé)
        self.muet = False
        self.positions, self.deals, self.ordres = [], [], []
        self.appels = []
        self.logins = 0
        self.n = 1000
        self.retcode = 10009

    # ---------------------------------------------------------------- utilitaires
    def _serveur(self):
        e = self.decalage_serveur
        if e is None:
            e = K.ecart_serveur(K.depuis_ts(self.h.t)).total_seconds()
        return self.h.t + e

    def __getattr__(self, nom):
        raise AttributeError(nom)

    def _j(self, nom, x):
        if self.muet:
            raise EOFError("pont muet")
        self.appels.append(nom)
        return json.dumps(x)

    # ---------------------------------------------------------------- API du pont
    def initialize(self):
        return self._j("initialize", True)

    def login(self, login, password, server):
        self.logins += 1
        self.compte_vide = False
        return self._j("login", {"ok": True, "erreur": [1, "Success"]})

    def last_error(self):
        return self._j("last_error", [1, "Success"])

    def constante(self, nom):
        return self._j("constante", CONSTANTES[nom])

    def account_info(self):
        if self.compte_vide:
            return self._j("account_info", None)
        return self._j("account_info", {"trade_mode": self.trade_mode, "trade_allowed": True, "trade_expert": True,
                                        "currency": "USD", "leverage": 500, "margin_mode": 2,
                                        "balance": self.solde, "equity": self.solde})

    def terminal_info(self):
        return self._j("terminal_info", dict(self.terminal_ok))

    def symbol_select(self, s, a=True):
        return self._j("symbol_select", True)

    def symbol_info(self, s):
        return self._j("symbol_info", {**SYMBOLE_INFO, "bid": self.bid, "ask": self.ask})

    def symbol_info_tick(self, s):
        msc = self.tick_fige if self.tick_fige is not None else int(self._serveur() * 1000)
        return self._j("symbol_info_tick", {"time": msc // 1000, "time_msc": msc, "bid": self.bid, "ask": self.ask,
                                            "last": 0.0, "volume": 0, "flags": 6, "volume_real": 0.0})

    def copy_rates_from_pos(self, s, tf, debut, n):
        duree = {5: 300, 15: 900, 16385: 3600}[tf]
        nom = {5: "M5", 15: "M15", 16385: "H1"}[tf]
        dr = self.demi_range[nom]
        dernier = math.floor(self._serveur() / duree) * duree
        out = []
        for k in range(n - 1 + debut, debut - 1, -1):
            t = dernier - k * duree
            out.append({"time": int(t), "open": self.bid, "high": self.bid + dr, "low": self.bid - dr,
                        "close": self.bid, "tick_volume": 100, "spread": self.spread_bougies, "real_volume": 0})
        return self._j("copy_rates_from_pos", out)

    def positions_get(self, s=None):
        return self._j("positions_get", [p for p in self.positions if s is None or p["symbol"] == s])

    def history_deals_get(self, a, b):
        return self._j("history_deals_get", [d for d in self.deals if a <= d["time"] <= b])

    def history_orders_get(self, a, b):
        return self._j("history_orders_get", [])

    def order_check(self, req):
        raise AssertionError("order_check non utilisé")

    def _deal(self, ordre, pos_id, entry, type_, prix, vol, profit, reason, magic):
        self.n += 1
        t = self._serveur()
        d = {"ticket": self.n, "order": ordre, "time": int(t), "time_msc": int(t * 1000), "type": type_,
             "entry": entry, "magic": magic, "position_id": pos_id, "reason": reason, "volume": vol,
             "price": prix, "commission": round(self.commission_par_cote * vol / 0.01, 2),
             "swap": self.swap if entry == 1 else 0.0, "profit": profit, "fee": 0.0, "symbol": "XAUUSD+",
             "comment": "", "external_id": ""}
        self.deals.append(d)
        return d

    def order_send(self, req):
        assert isinstance(req, tuple), "la requête doit arriver en tuple de paires"
        r = dict(req)
        self.ordres.append(r)
        if self.muet:
            raise EOFError("pont muet")
        self.appels.append("order_send")
        if self.retcode != 10009:
            return json.dumps({"retcode": self.retcode, "comment": "Requote", "deal": 0, "order": 0, "price": 0.0})
        self.n += 1
        ordre = self.n
        if "position" in r:
            p = next(p for p in self.positions if p["ticket"] == r["position"])
            prix = round(self.bid - self.glis_sortie, 2)
            v = p["volume"] if self.partiel_sortie is None else self.partiel_sortie
            self.partiel_sortie = None
            profit = round((prix - p["price_open"]) * v * 100, 2)
            d = self._deal(ordre, p["ticket"], 1, 1, prix, v, profit, 3, r["magic"])
            if v < p["volume"] - 1e-9:
                p["volume"] = round(p["volume"] - v, 2)
                return json.dumps({"retcode": 10010, "deal": d["ticket"], "order": ordre, "volume": v,
                                   "price": prix, "bid": self.bid, "ask": self.ask, "comment": "Partial",
                                   "request_id": 1, "retcode_external": 0})
            self.positions.remove(p)
        else:
            prix = round(self.ask + self.glis_entree, 2)
            t = self._serveur()
            self.positions.append({"ticket": ordre, "time": int(t), "time_msc": int(t * 1000), "type": 0,
                                   "magic": r["magic"], "identifier": ordre, "volume": r["volume"],
                                   "price_open": prix, "sl": r["sl"], "tp": 0.0, "price_current": self.bid,
                                   "swap": 0.0, "profit": 0.0, "symbol": r["symbol"], "comment": r["comment"]})
            d = self._deal(ordre, ordre, 0, 0, prix, r["volume"], 0.0, 3, r["magic"])
        return json.dumps({"retcode": 10009, "deal": d["ticket"], "order": ordre, "volume": r["volume"],
                           "price": prix, "bid": self.bid, "ask": self.ask, "comment": "Request executed",
                           "request_id": 1, "retcode_external": 0})

    # ---------------------------------------------------------------- simulation broker
    def toucher_sl(self, glissement=0.0):
        """Le prix descend sur le SL : le broker ferme la position (reason SL), exécutée `glissement` $ sous le SL."""
        p = self.positions[0]
        prix = round(p["sl"] - glissement, 2)
        profit = round((prix - p["price_open"]) * p["volume"] * 100, 2)
        self._deal(0, p["ticket"], 1, 1, prix, p["volume"], profit, 4, p["magic"])
        self.positions.remove(p)


class Horloge:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class Banc:
    """Robot SE_A + pont simulé + horloge contrôlée, dans un dossier temporaire."""

    def __init__(self, tmp, t0, root=None):
        self.tmp = Path(tmp)
        self.h = Horloge(t0)
        self.root = root or FakeRoot(self.h)
        self.journal = Journal(self.tmp / "resultats")
        self.etat = self.tmp / "etat.json"
        self.logs = []
        self.pont = P.Pont(connecteur=lambda: (None, self.root), env=str(self.tmp / ".env"), log=self.logs.append)
        self.robot = None
        self.nouveau_robot()

    def nouveau_robot(self, ntp=True):
        """(Re)démarrage du service : nouvelle instance, nouvelle connexion, état relu sur disque."""
        self.pont = P.Pont(connecteur=lambda: (None, self.root), env=str(self.tmp / ".env"), log=self.logs.append)
        self.robot = S.SEA(self.pont, self.journal, self.etat, systeme=self.h, ntp=lambda: ntp,
                           log=self.logs.append)
        self.robot.demarrer()
        return self.robot

    def jusqua(self, t_fin, pas=5):
        while self.h.t < t_fin:
            self.robot.pas()
            self.h.t += pas

    def achats(self):
        return [o for o in self.root.ordres if "position" not in o]

    def ventes(self):
        return [o for o in self.root.ordres if "position" in o]

    def incidents(self):
        import csv
        f = self.journal.incidents
        return list(csv.DictReader(open(f, encoding="utf-8"))) if f.exists() else []

    def decisions(self):
        import csv
        f = self.journal.decisions
        return list(csv.DictReader(open(f, encoding="utf-8"))) if f.exists() else []


@pytest.fixture
def banc(tmp_path):
    def fabrique(t0, **kw):
        return Banc(tmp_path, t0, **kw)
    return fabrique
