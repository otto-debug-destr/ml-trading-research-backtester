"""Charge le protocole figé (gold/protocole.json), calcule son sha256 et expose les paramètres.

Le fichier JSON n'est jamais modifié par le code. Son empreinte attendue est écrite ci-dessous : si le fichier
change, `verifier_empreinte()` refuse de lancer quoi que ce soit (un protocole modifié = nouvel essai, à valider)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

CHEMIN = Path(__file__).resolve().parent / "protocole.json"
SHA256_ATTENDU = "5d751746ab4f560cd249864418e4f860e13202faf6df3665dfe0d15e041d65d6"   # version or-intraday-1.1

# Garde-fou dur : aucune bougie >= cette date dans un chargement dev / hors_echantillon.
LIMITE_EXAMEN = pd.Timestamp("2026-05-01")


def sha256() -> str:
    return hashlib.sha256(CHEMIN.read_bytes()).hexdigest()


def verifier_empreinte() -> str:
    s = sha256()
    if s != SHA256_ATTENDU:
        raise RuntimeError(f"gold/protocole.json a changé (sha256 {s[:12]}… au lieu de {SHA256_ATTENDU[:12]}…). "
                           "Le protocole est figé : arrêt. Créer une nouvelle version.")
    return s


P = json.loads(CHEMIN.read_text(encoding="utf-8"))

VERSION = P["version"]
VARIANTES = list(P["variantes_testees"])
PERIODES = ("dev", "hors_echantillon", "examen_final")
CAPITAL = float(P["compte"]["capital"])
RISQUE = float(P["compte"]["risque_par_trade"])
LEVIER = float(P["compte"]["levier_max"])
N_ESSAIS = int(P["n_essais_anterieurs_or_intraday"]) + len(VARIANTES)      # 17 + 8 = 25
N_TIRAGES = int(P["temoin_aleatoire"]["n_tirages"])
GRAINE = int(P["temoin_aleatoire"]["graine_de_base"])
H = P["horaires"]
S = P["strategies"]
COUTS_BROKER = P["couts"]["info_couts_broker"]
CRITERES = P["criteres"]
GRILLE = P["grille_sensibilite_dev_uniquement"]
METRIQUES = list(P["metriques"]["a_reporter"])


def bornes(periode: str):
    """(debut, fin) de la période évaluée (fin exclue)."""
    if periode not in PERIODES:
        raise ValueError(f"Période inconnue {periode} (choix : {PERIODES})")
    x = P["periodes"][periode]
    return pd.Timestamp(x["debut"]), pd.Timestamp(x["fin"])


def chauffe(periode: str) -> pd.Timestamp:
    """Début des données chargées. Dev : chauffe_debut du protocole (2018-05-01, pour r252).
    Autres périodes : même avance (13 mois) avant le début de la période."""
    avance = pd.Timestamp(P["periodes"]["dev"]["debut"]) - pd.Timestamp(P["periodes"]["chauffe_debut"])
    return bornes(periode)[0] - avance
