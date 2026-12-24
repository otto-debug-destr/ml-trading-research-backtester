"""Pont RPyC RESTREINT vers le paquet Python MetaTrader5 (côté Wine).

N'expose QUE les fonctions MT5 utiles à la démo, et ne renvoie que du texte JSON (dict, list, nombres,
chaînes sérialisés) : pas de pickle, pas d'accès aux attributs, pas de service « classic ». Le client de l'hôte se connecte
avec rpyc.connect(..., service=rpyc.VoidService) : le conteneur ne peut rien exécuter chez l'hôte.
Écoute 0.0.0.0:8001 DANS le conteneur ; publié seulement sur 127.0.0.1 de l'hôte, réseau Docker dédié.
"""
import functools
import json

import MetaTrader5 as mt5
import rpyc
from rpyc.utils.server import ThreadedServer


def _simple(x):
    """Convertit les retours MT5 (namedtuple, tableaux numpy structurés, tuples) en types Python simples."""
    if x is None or isinstance(x, (bool, int, float, str)):
        return x
    if hasattr(x, "_asdict"):
        return {k: _simple(v) for k, v in x._asdict().items()}
    if hasattr(x, "dtype") and getattr(x.dtype, "names", None):        # tableau numpy structuré
        return [{n: _simple(r[n].item() if hasattr(r[n], "item") else r[n]) for n in x.dtype.names} for r in x]
    if hasattr(x, "item"):
        return x.item()
    if isinstance(x, (list, tuple)):
        return [_simple(v) for v in x]
    if isinstance(x, dict):
        return {k: _simple(v) for k, v in x.items()}
    return str(x)


def _json(f):
    """Toutes les réponses partent en TEXTE JSON : le client reçoit une copie, jamais un objet distant."""
    @functools.wraps(f)
    def g(*a, **k):
        return json.dumps(_simple(f(*a, **k)))
    return g


class PontMT5(rpyc.Service):
    """Chaque méthode exposed_* correspond à une fonction du paquet MetaTrader5 et renvoie du JSON (str).
    Côté hôte : json.loads(conn.root.account_info())."""

    @_json
    def exposed_initialize(self, path=None):
        return mt5.initialize(path) if path else mt5.initialize()

    @_json
    def exposed_login(self, login, password, server):
        """Connexion au compte. Les identifiants viennent du .env lu par le code de l'hôte (jamais affichés ni
        journalisés ici) ; seule la réussite et le code d'erreur MT5 sont renvoyés."""
        # Si le terminal est sur un compte refusé, initialize() sans identifiants échoue (-6) et login() n'a pas de
        # connexion IPC (-10004) : on passe donc les identifiants directement à initialize().
        ok = mt5.initialize(login=int(login), password=str(password), server=str(server), timeout=60000)
        if not ok:
            ok = mt5.login(int(login), password=str(password), server=str(server), timeout=60000)
        return {"ok": bool(ok), "erreur": mt5.last_error()}

    @_json
    def exposed_shutdown(self):
        return mt5.shutdown()

    @_json
    def exposed_last_error(self):
        return _simple(mt5.last_error())

    @_json
    def exposed_version(self):
        return _simple(mt5.version())

    @_json
    def exposed_account_info(self):
        return _simple(mt5.account_info())

    @_json
    def exposed_terminal_info(self):
        return _simple(mt5.terminal_info())

    @_json
    def exposed_symbol_select(self, symbole, activer=True):
        return mt5.symbol_select(symbole, bool(activer))

    @_json
    def exposed_symbol_info(self, symbole):
        return _simple(mt5.symbol_info(symbole))

    @_json
    def exposed_symbol_info_tick(self, symbole):
        return _simple(mt5.symbol_info_tick(symbole))

    @_json
    def exposed_symbols_get(self, groupe="*"):
        return [s.name for s in (mt5.symbols_get(group=groupe) or [])]

    @_json
    def exposed_copy_rates_from_pos(self, symbole, timeframe, debut, n):
        return _simple(mt5.copy_rates_from_pos(symbole, int(timeframe), int(debut), int(n)))

    @_json
    def exposed_copy_ticks_range(self, symbole, ts_debut, ts_fin, drapeaux):
        return _simple(mt5.copy_ticks_range(symbole, int(ts_debut), int(ts_fin), int(drapeaux)))

    @_json
    def exposed_positions_get(self, symbole=None):
        return _simple(mt5.positions_get(symbol=symbole) if symbole else mt5.positions_get())

    @_json
    def exposed_history_deals_get(self, ts_debut, ts_fin):
        return _simple(mt5.history_deals_get(int(ts_debut), int(ts_fin)))

    @_json
    def exposed_history_orders_get(self, ts_debut, ts_fin):
        return _simple(mt5.history_orders_get(int(ts_debut), int(ts_fin)))

    @_json
    def exposed_order_check(self, requete):
        return _simple(mt5.order_check(dict(requete)))

    @_json
    def exposed_order_send(self, requete):
        return _simple(mt5.order_send(dict(requete)))

    @_json
    def exposed_constante(self, nom):
        """Valeur d'une constante MT5 (ex. 'ACCOUNT_TRADE_MODE_DEMO', 'TIMEFRAME_H1'). Majuscules seulement."""
        if not nom.isupper() or not hasattr(mt5, nom):
            raise ValueError("constante inconnue")
        return getattr(mt5, nom)


if __name__ == "__main__":
    print("bridge listening on 8001 (service restreint)", flush=True)
    ThreadedServer(PontMT5, hostname="0.0.0.0", port=8001, reuse_addr=True,
                   protocol_config={"allow_public_attrs": False, "allow_all_attrs": False,
                                    "allow_pickle": False, "sync_request_timeout": 120}).start()
