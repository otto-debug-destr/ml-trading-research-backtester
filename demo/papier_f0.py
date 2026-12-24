"""Suivi PAPIER mensuel de F0 (momentum 12 mois, 14 futures) et de F0-LF (achat ou cash, sans levier).

AUCUN ordre, aucun courtier : lit les clôtures Yahoo, calcule le signal de fin de mois, journalise les positions
et le P&L papier du mois écoulé. Python standard uniquement (pas de pandas). Idempotent : ne fait rien si le
dernier mois terminé est déjà journalisé. Usage : python3 papier_f0.py [dossier_sortie]
Règles identiques à mlintra/futures_larges_phase7.py (F0) et mlintra/etf_phase9.py (F0-LF).
"""
import csv
import json
import math
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

MARCHES = {"ZT": "obligations", "ZF": "obligations", "ZN": "obligations", "ZB": "obligations", "ES": "indices",
           "NQ": "indices", "YM": "indices", "6E": "change", "6J": "change", "6A": "change", "GC": "metaux",
           "SI": "metaux", "HG": "metaux", "PL": "metaux"}
CAPITAL, RISQUE, LEVIER_MAX, COUT, FRAIS_ETF_MOIS = 100_000.0, 0.0025, 5.0, 2e-4, 0.002 / 12
SORTIE = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/algo-demo/resultats/papier_f0")


def clotures(code):
    u = f"https://query1.finance.yahoo.com/v8/finance/chart/{code}%3DF?range=3y&interval=1d"
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
        res = json.load(r)["chart"]["result"][0]
    out = {}
    for ts, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]):
        if c and c > 0:
            out[datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")] = float(c)
    return sorted(out.items())


def fins_de_mois(serie, mois_courant):
    fm = {}
    for d, c in serie:
        if d[:7] < mois_courant:                                   # seulement les mois TERMINÉS
            fm[d[:7]] = (d, c)
    return [fm[k] for k in sorted(fm)]


def sigma_mensuel(serie, jusqua):
    """EWMA (demi-vie 42 j, min 120 obs) des rendements log journaliers jusqu'à la date incluse, × √21."""
    lam = 0.5 ** (1 / 42)
    num = den = 0.0
    n, prev = 0, None
    for d, c in serie:
        if d > jusqua:
            break
        if prev:
            r = math.log(c / prev)
            num, den, n = lam * num + r * r, lam * den + 1.0, n + 1
        prev = c
    return math.sqrt(num / den) * math.sqrt(21) if n >= 120 else None


def signaux(donnees, i_mois):
    """Signal à la fin de mois d'indice i_mois (dans la liste des fins de mois de chaque marché)."""
    lignes = []
    for m, (serie, fm) in donnees.items():
        if len(fm) <= i_mois + 12 - 12 or i_mois < 12 or i_mois >= len(fm):
            continue
        d, c = fm[i_mois]
        r12 = math.log(c / fm[i_mois - 12][1])
        s = sigma_mensuel(serie, d)
        if s is None or r12 == 0:
            continue
        lignes.append({"marche": m, "date": d, "prix": c, "r12": r12, "sigma": s, "sens": 1 if r12 > 0 else -1})
    return lignes


def ponderer(lignes):
    """Tailles calculées sur TOUS les marchés du mois ensemble (comme dans le backtest)."""
    total = 0.0
    for l in sorted(lignes, key=lambda x: x["marche"]):
        voulu = RISQUE * CAPITAL / (1 - math.exp(-l["sigma"]))
        l["notionnel_F0"] = min(voulu, max(LEVIER_MAX * CAPITAL - total, 0.0))
        total += l["notionnel_F0"]
    elig = [l for l in lignes if l["sens"] > 0]
    s_inv = sum(1 / l["sigma"] for l in elig)
    for l in lignes:
        l["poids_LF"] = (1 / l["sigma"]) / s_inv * len(elig) / len(MARCHES) if l["sens"] > 0 and s_inv else 0.0
    return lignes


def main():
    os.makedirs(SORTIE, exist_ok=True)
    journal = os.path.join(SORTIE, "journal.csv")
    deja = set()
    if os.path.exists(journal):
        with open(journal) as f:
            deja = {r["mois_signal"] for r in csv.DictReader(f)}
    mois_courant = datetime.now(timezone.utc).strftime("%Y-%m")
    donnees = {}
    for m in MARCHES:
        s = clotures(m)
        donnees[m] = (s, fins_de_mois(s, mois_courant))
        time.sleep(1)
    n = min(len(fm) for _, fm in donnees.values())
    lignes_out = []
    # aligne par mois calendaire : on prend les 2 derniers mois terminés (le dernier = nouveau signal, l'avant-dernier = P&L)
    mois_communs = sorted(set.intersection(*[{d[:7] for d, _ in fm} for _, fm in donnees.values()]))
    for mois in mois_communs[-2:]:
        if mois in deja:
            continue
        idx = {m: [d[:7] for d, _ in fm].index(mois) for m, (_, fm) in donnees.items()}
        sig = []
        for m, (serie, fm) in donnees.items():
            sig += signaux({m: (serie, fm)}, idx[m])
        sig = ponderer(sig)
        # P&L papier du mois écoulé pour le signal précédent
        prec = [k for k in mois_communs if k < mois]
        pnl_F0 = pnl_LF = None
        if prec:
            p_idx = {m: [d[:7] for d, _ in fm].index(prec[-1]) for m, (_, fm) in donnees.items() if prec[-1] in [d[:7] for d, _ in fm]}
            anciens = []
            for m, (serie, fm) in donnees.items():
                if m in p_idx:
                    anciens += signaux({m: (serie, fm)}, p_idx[m])
            anciens = ponderer(anciens)
            pnl_F0 = pnl_LF = 0.0
            for a in anciens:
                fm = donnees[a["marche"]][1]
                mvt = fm[p_idx[a["marche"]] + 1][1] / a["prix"] - 1
                pnl_F0 += a["notionnel_F0"] * (a["sens"] * mvt - COUT) / CAPITAL
                pnl_LF += a["poids_LF"] * (mvt - COUT - FRAIS_ETF_MOIS)
        for l in sig:
            lignes_out.append({"mois_signal": mois, "marche": l["marche"], "classe": MARCHES[l["marche"]], "date": l["date"],
                               "prix": round(l["prix"], 4), "r12_%": round(l["r12"] * 100, 2), "sens_F0": l["sens"],
                               "notionnel_F0_%": round(l["notionnel_F0"] / CAPITAL * 100, 1),
                               "poids_LF_%": round(l["poids_LF"] * 100, 1),
                               "pnl_mois_precedent_F0_%": "" if pnl_F0 is None else round(pnl_F0 * 100, 3),
                               "pnl_mois_precedent_LF_%": "" if pnl_LF is None else round(pnl_LF * 100, 3)})
    if not lignes_out:
        print("rien de nouveau")
        return
    neuf = not os.path.exists(journal)
    with open(journal, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(lignes_out[0]))
        if neuf:
            w.writeheader()
        w.writerows(lignes_out)
    dernier = max(l["mois_signal"] for l in lignes_out)
    with open(os.path.join(SORTIE, "dernier_signal.txt"), "w") as f:
        f.write(f"Signal papier F0 / F0-LF — fin {dernier} (aucun ordre réel)\n")
        for l in [x for x in lignes_out if x["mois_signal"] == dernier]:
            f.write(f"{l['marche']:3s} {l['classe']:12s} F0 {'ACHAT' if l['sens_F0'] > 0 else 'VENTE':5s} "
                    f"{l['notionnel_F0_%']:6.1f} % | F0-LF {l['poids_LF_%']:5.1f} %\n")
        p = [x for x in lignes_out if x["mois_signal"] == dernier][0]
        f.write(f"P&L papier du mois écoulé : F0 {p['pnl_mois_precedent_F0_%']} % | F0-LF {p['pnl_mois_precedent_LF_%']} %\n")
    print(open(os.path.join(SORTIE, "dernier_signal.txt")).read())


if __name__ == "__main__":
    main()
