"""Connecte MT5 au compte démo à partir de ~/algo-demo/.env (droits 600).
N'affiche JAMAIS les identifiants : seulement le serveur, la réussite et le code d'erreur MT5."""
import json
import os
import sys

import rpyc

ENV = os.path.expanduser("~/algo-demo/.env")


def lire_env(chemin=ENV):
    v = {}
    with open(chemin, encoding="utf-8") as f:
        for ligne in f:
            ligne = ligne.rstrip("\n")
            if "=" in ligne and not ligne.lstrip().startswith("#"):
                k, x = ligne.split("=", 1)
                v[k.strip()] = x
    return v


if __name__ == "__main__":
    e = lire_env()
    r = rpyc.connect("127.0.0.1", 8001, service=rpyc.VoidService, config={"sync_request_timeout": 120}).root
    json.loads(r.initialize())
    res = json.loads(r.login(e["MT5_LOGIN"], e["MT5_PASSWORD"], e["MT5_SERVER"]))
    print("serveur:", e["MT5_SERVER"], "| connexion:", res["ok"], "| code MT5:", res["erreur"])
    sys.exit(0 if res["ok"] else 1)
