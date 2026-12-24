"""Client du pont RPyC restreint (demo/docker/bridge.py) vers MetaTrader 5, compte DÉMO uniquement.

- Chaque méthode du pont renvoie du TEXTE JSON : on fait json.loads ici, jamais d'objet distant.
- Les requêtes d'ordre partent en TUPLE de paires (clé, valeur) : un dict serait passé par référence RPyC et le
  `dict(requete)` du pont échoue (vérifié le 23/11/2026 avec rpyc 6.0.2) ; un tuple de str/float/int est copié.
- Avant CHAQUE envoi : account_info().trade_mode == ACCOUNT_TRADE_MODE_DEMO, sinon CompteNonDemo (le service
  s'arrête avec le code de sortie 3) et AUCUN ordre.
- Ouverture : SL obligatoire (sinon SLManquant), volume multiple de 0,01 dans [0,01 ; VOLUME_MAX] (taille au risque
  2 % calculée par se_a.py, choix du 23/11/2026), magic 20261120, deviation 20, IOC.
- Les identifiants du .env ne sont jamais affichés, journalisés ni gardés en mémoire après le login.
"""
from __future__ import annotations

import json
import math
import os

HOTE, PORT = "127.0.0.1", 8001
ENV = os.path.expanduser("~/algo-demo/.env")
SYMBOLE = "XAUUSD+"
VOLUME_MIN = 0.01
VOLUME_PAS = 0.01
VOLUME_MAX = 2.00            # plafond dur (garde-fou), quel que soit le calcul de taille
MAGIC = 20261120
DEVIATION = 20
COMMENTAIRE = "SE_A demo"


def volume_valide(v) -> bool:
    """Volume accepté par le pont : nombre fini, multiple de VOLUME_PAS, dans [VOLUME_MIN ; VOLUME_MAX]."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return False
    n = round(v / VOLUME_PAS)
    return abs(n * VOLUME_PAS - v) < 1e-9 and VOLUME_MIN - 1e-9 <= v <= VOLUME_MAX + 1e-9


class ErreurPont(Exception):
    """Pont injoignable, MT5 muet ou réponse inattendue (on retentera)."""


class CompteNonDemo(Exception):
    """Le compte connecté n'est pas un compte DÉMO : aucun ordre, arrêt du service (code 3)."""


class SLManquant(ValueError):
    """Ordre d'ouverture sans stop catastrophe : refusé."""


def _sans_guillemets(x: str) -> str:
    x = x.strip()
    if len(x) >= 2 and x[0] == x[-1] and x[0] in "\"'":
        return x[1:-1]
    return x


def lire_env(chemin=ENV) -> dict:
    """Lit le .env (format courant : guillemets autour de la valeur acceptés). Le mot de passe n'est pas autrement
    modifié ; le login est nettoyé et contrôlé à part (identifiants_mt5)."""
    v = {}
    with open(chemin, encoding="utf-8") as f:
        for ligne in f:
            ligne = ligne.rstrip("\r\n")
            if "=" in ligne and not ligne.lstrip().startswith("#"):
                k, x = ligne.split("=", 1)
                v[k.strip()] = x
    return v


def identifiants_mt5(e: dict) -> tuple:
    """(login, mot de passe, serveur) nettoyés. Le login doit être numérique : contrôle LOCAL, avant tout appel au
    pont, avec un message qui ne contient jamais la valeur. Lève KeyError si une clé manque, ValueError sinon."""
    login = _sans_guillemets(e["MT5_LOGIN"].split("#", 1)[0])      # un login n'a jamais de « # »
    if not login.isdigit():
        raise ValueError("MT5_LOGIN non numérique dans .env")
    mdp = e["MT5_PASSWORD"]
    m = mdp.strip()
    if len(m) >= 2 and m[0] == m[-1] and m[0] in "\"'":     # MT5_PASSWORD="..." : guillemets retirés, rien d'autre
        mdp = m[1:-1]
    serveur = _sans_guillemets(e["MT5_SERVER"].split(" #", 1)[0])
    if not mdp or not serveur:
        raise ValueError("MT5_PASSWORD ou MT5_SERVER vide dans .env")
    return login, mdp, serveur


def _connecteur_rpyc():
    import rpyc   # import tardif : les tests n'en ont pas besoin
    c = rpyc.connect(HOTE, PORT, service=rpyc.VoidService, config={"sync_request_timeout": 120})
    return c, c.root


def _erreurs_reseau():
    err = [EOFError, OSError, ConnectionError, TimeoutError]
    try:
        from rpyc.core.async_ import AsyncResultTimeout
        err.append(AsyncResultTimeout)
    except Exception:   # rpyc absent (tests)
        pass
    return tuple(err)


class Pont:
    def __init__(self, connecteur=_connecteur_rpyc, env=ENV, symbole=SYMBOLE, log=print):
        self._connecteur = connecteur
        self._env = env
        self.symbole = symbole
        self.log = log
        self._conn = None
        self._root = None
        self._const = {}
        self.envois = 0          # nombre d'order_send réellement appelés (contrôle)

    # ------------------------------------------------------------------ connexion
    def connecte(self) -> bool:
        return self._root is not None

    def fermer_connexion(self):
        try:
            if self._conn is not None and hasattr(self._conn, "close"):
                self._conn.close()
        except Exception:
            pass
        self._conn = self._root = None

    def connecter(self):
        """Connexion au pont, initialize, puis login via .env SEULEMENT si account_info est vide."""
        self.fermer_connexion()
        try:
            self._conn, self._root = self._connecteur()
        except Exception as e:
            self._conn = self._root = None
            raise ErreurPont(f"pont injoignable : {type(e).__name__}") from None
        if not self._brut("initialize"):
            self.log("initialize MT5 a échoué : tentative de login via .env")
        if not self._brut("account_info"):
            self._login()
        if not self._brut("account_info"):
            self.fermer_connexion()
            raise ErreurPont("MT5 sans compte connecté après login")
        self._brut("symbol_select", self.symbole, True)

    def _login(self):
        try:
            ids = identifiants_mt5(lire_env(self._env))
        except (OSError, KeyError):
            raise ErreurPont("login impossible : .env absent ou incomplet") from None
        except ValueError as e:      # message fixe, sans la valeur
            raise ErreurPont(f"login impossible : {e}") from None
        try:
            res = self._brut("login", *ids)
        finally:
            del ids
        # seul le résultat est journalisé, jamais les identifiants
        self.log(f"login MT5 : ok={bool(res and res.get('ok'))} code={res.get('erreur') if res else None}")

    def _brut(self, nom, *args):
        if self._root is None:
            raise ErreurPont("pont non connecté")
        try:
            txt = getattr(self._root, nom)(*args)
        except _erreurs_reseau() as e:
            self.fermer_connexion()
            raise ErreurPont(f"pont muet pendant {nom} : {type(e).__name__}") from None
        except Exception as e:     # exception distante du pont (ex. constante inconnue)
            if nom == "login":     # le texte de l'exception peut contenir les identifiants : jamais recopié
                raise ErreurPont(f"login refusé par le pont : {type(e).__name__}") from None
            raise ErreurPont(f"{nom} refusé par le pont : {type(e).__name__}: {str(e)[:200]}") from None
        try:
            return json.loads(txt)
        except (TypeError, ValueError):
            raise ErreurPont(f"{nom} : réponse non JSON") from None

    def appel(self, nom, *args):
        """Appel avec (re)connexion si besoin : une seule tentative de reconnexion par appel."""
        if self._root is None:
            self.connecter()
        return self._brut(nom, *args)

    # ------------------------------------------------------------------ lectures
    def constante(self, nom):
        if nom not in self._const:
            self._const[nom] = self.appel("constante", nom)
        return self._const[nom]

    def compte(self) -> dict:
        return self.appel("account_info") or {}

    def terminal(self) -> dict:
        return self.appel("terminal_info") or {}

    def info_symbole(self) -> dict:
        return self.appel("symbol_info", self.symbole) or {}

    def tick(self) -> dict | None:
        t = self.appel("symbol_info_tick", self.symbole)
        return t or None

    def bougies(self, unite: str, n: int, debut: int = 0) -> list:
        """Bougies (time = OUVERTURE en heure serveur), de la plus ancienne à la plus récente."""
        tf = self.constante(f"TIMEFRAME_{unite}")
        return self.appel("copy_rates_from_pos", self.symbole, tf, debut, n) or []

    def positions(self) -> list:
        return self.appel("positions_get", self.symbole) or []

    def positions_magic(self) -> list:
        return [p for p in self.positions() if p.get("magic") == MAGIC]

    def deals(self, ts_serveur_debut: float, ts_serveur_fin: float) -> list:
        return self.appel("history_deals_get", int(ts_serveur_debut), int(ts_serveur_fin)) or []

    def deals_position(self, position_id: int, ts_serveur_debut: float, ts_serveur_fin: float) -> list:
        return sorted((d for d in self.deals(ts_serveur_debut, ts_serveur_fin) if d.get("position_id") == position_id),
                      key=lambda d: (d.get("time_msc", 0), d.get("ticket", 0)))

    # ------------------------------------------------------------------ contrôles
    def est_demo(self) -> bool:
        ai = self.compte()
        return bool(ai) and ai.get("trade_mode") == self.constante("ACCOUNT_TRADE_MODE_DEMO")

    def verifier_demo(self):
        """account_info illisible (None, vide, trade_mode absent : reconnexion MT5 en cours...) -> ErreurPont (aucun
        ordre, nouvel essai au cycle suivant). trade_mode lu et != DEMO -> CompteNonDemo (code de sortie 3)."""
        ai = self.compte()
        if not isinstance(ai, dict) or ai.get("trade_mode") is None:
            raise ErreurPont("account_info illisible : contrôle DÉMO impossible, aucun ordre (nouvel essai)")
        if ai.get("trade_mode") != self.constante("ACCOUNT_TRADE_MODE_DEMO"):
            raise CompteNonDemo("Le compte MT5 connecté n'est PAS un compte DÉMO (trade_mode != "
                                "ACCOUNT_TRADE_MODE_DEMO) : aucun ordre envoyé, arrêt du service.")

    def trading_autorise(self) -> tuple[bool, str]:
        ti, ai = self.terminal(), self.compte()
        if not ti.get("connected"):
            return False, "terminal MT5 non connecté au serveur du broker"
        if not ti.get("trade_allowed"):
            return False, "trading algorithmique désactivé dans MT5 (terminal_info.trade_allowed = False)"
        if ti.get("tradeapi_disabled"):
            return False, "API de trading désactivée (terminal_info.tradeapi_disabled = True)"
        if not ai.get("trade_allowed") or not ai.get("trade_expert"):
            return False, "trading refusé par le compte (account_info.trade_allowed / trade_expert)"
        return True, ""

    # ------------------------------------------------------------------ ordres
    def _envoyer(self, requete: dict) -> dict:
        """Unique point d'envoi : contrôles durs, puis order_send. Lève CompteNonDemo, SLManquant, ValueError."""
        if not volume_valide(requete.get("volume")):
            raise ValueError(f"volume {requete.get('volume')} refusé : multiple de {VOLUME_PAS} dans "
                             f"[{VOLUME_MIN} ; {VOLUME_MAX}] exigé")
        if requete.get("magic") != MAGIC or requete.get("symbol") != self.symbole:
            raise ValueError("magic ou symbole inattendu")
        if "position" not in requete:     # ouverture : achat seulement, SL obligatoire sous le prix
            sl = requete.get("sl")
            if sl is None or not isinstance(sl, (int, float)) or not math.isfinite(sl) or sl <= 0:
                raise SLManquant("ordre d'ouverture sans SL : refusé")
            if requete.get("type") != self.constante("ORDER_TYPE_BUY") or sl >= requete["price"]:
                raise SLManquant("ouverture : achat avec SL sous le prix uniquement")
        self.verifier_demo()                                 # AVANT CHAQUE ENVOI
        self.envois += 1
        res = self.appel("order_send", tuple(requete.items()))
        if not res:
            err = self.appel("last_error")
            raise ErreurPont(f"order_send sans réponse (last_error={err})")
        return res

    def _requete(self, type_ordre: str, prix: float, volume: float) -> dict:
        return {"action": self.constante("TRADE_ACTION_DEAL"), "symbol": self.symbole, "volume": float(volume),
                "type": self.constante(type_ordre), "price": float(prix), "deviation": DEVIATION, "magic": MAGIC,
                "comment": COMMENTAIRE, "type_time": self.constante("ORDER_TIME_GTC"),
                "type_filling": self.constante("ORDER_FILLING_IOC")}

    def acheter(self, prix_demande: float, sl: float | None, volume: float) -> dict:
        """Achat de `volume` lots au marché avec SL côté broker. Renvoie le résultat d'order_send (dict)."""
        if sl is None:
            raise SLManquant("ordre d'ouverture sans SL : refusé")
        r = self._requete("ORDER_TYPE_BUY", prix_demande, volume)
        r["sl"] = float(sl)
        r["tp"] = 0.0
        return self._envoyer(r)

    def fermer_position(self, position: dict, prix_demande: float) -> dict:
        """Ferme la position (achat) par son ticket : vente au marché du même volume."""
        if position.get("magic") != MAGIC:
            raise ValueError("refus : position sans le magic SE_A")
        if position.get("type") != self.constante("POSITION_TYPE_BUY"):
            raise ValueError("refus : SE_A ne gère que des achats")
        r = self._requete("ORDER_TYPE_SELL", prix_demande, float(position["volume"]))
        r["position"] = int(position["ticket"])
        return self._envoyer(r)

    def succes(self, res: dict) -> bool:
        return res.get("retcode") in (self.constante("TRADE_RETCODE_DONE"),
                                      self.constante("TRADE_RETCODE_DONE_PARTIAL"))

