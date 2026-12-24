"""Chargement du protocole gelé + vérification de son empreinte sha256 avant tout calcul."""
import hashlib
import json
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
FICHIER = RACINE / "docs" / "ml_intraday_protocole.json"
EMPREINTE = RACINE / "docs" / "ml_intraday_protocole.sha256"


class ProtocoleModifie(RuntimeError):
    pass


def charger(verifier: bool = True) -> dict:
    brut = FICHIER.read_bytes()
    if verifier:
        attendu = EMPREINTE.read_text().split()[0]
        obtenu = hashlib.sha256(brut).hexdigest()
        if obtenu != attendu:
            raise ProtocoleModifie(f"empreinte du protocole {obtenu[:12]}… ≠ empreinte gelée {attendu[:12]}…")
    return json.loads(brut)
