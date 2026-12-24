"""Journaux de la démo SE_A (dossier ~/algo-demo/resultats/demo/) :

- journal_couts.csv : une ligne par trade (statut « trade ») + une ligne par entrée refusée pour marché fermé ou
  spread anormal (statut « non_entre_* », colonnes de coûts vides) ;
- incidents.csv     : pannes, sorties tardives, écarts d'heure, positions inattendues... ;
- decisions.csv     : une ligne par jour de trading (entrée, férié, week-end, manqué...).

Conventions de signe : commission, frais et swap = valeurs du broker (négatif = facturé). Glissement : défavorable
positif (achat : exécuté − ask ; vente : bid − exécuté). Coût réel aller-retour en $ par once :
    demi-spread entrée + demi-spread sortie + glissement entrée + glissement sortie
    − (commission + frais) / onces − swap / onces
d'où l'identité vérifiée sur chaque trade (et par un test) :
    P&L net broker = (milieu sortie − milieu entrée) × onces − coût réel × onces.
Coût du modèle (gold/couts.py, information broker du protocole 1.1), par côté en $ par once :
    0,556 × demi-spread DUKASCOPY + glissement (0,2 $, ou 1,0 $ si ATR relatif M15 > 1,8) + 0,035 $ de commission.
Le 0,556 (= 0,35 / 0,63) convertit un spread Dukascopy en spread broker. Le spread Dukascopy du jour n'existe pas en
direct : on donne au modèle le spread Dukascopy ÉQUIVALENT au spread broker observé à l'envoi (spread broker / 0,556),
donc la composante spread du modèle = demi-spread broker observé (base_modele = spread_broker_observe_converti_dukascopy).
La lecture littérale (0,556 × spread broker, facteur appliqué deux fois) reste dans cout_modele_litteral_usd_once.

Sortie tardive : coûts de sortie (glissement, coût réel et modèle de sortie, coûts aller-retour, écart) laissés VIDES,
valeurs dans les colonnes *_info_tardive (cahier des charges § 3). Sortie par le stop : spread de sortie = tick relu au constat
(approximatif) ; fermeture externe : coût de sortie indisponible. Statut dans 'statut_cout_sortie'.
Le P&L est TOUJOURS recontrôlé : par les milieux et le coût quand ils existent, sinon par les prix exécutés.
"""
from __future__ import annotations

import csv
import math
import os
import time
from datetime import datetime
from pathlib import Path

from calendrier import iso

# Constantes du modèle de coûts : copie de gold/protocole.json -> couts.info_couts_broker (test d'égalité).
MODELE = {"facteur_spread_broker": 0.556, "glissement_usd_normal": 0.2, "glissement_usd_choc": 1.0,
          "seuil_choc_atr_relatif": 1.8, "commission_usd_par_once_par_cote": 0.035}
BASE_MODELE = "spread_broker_observe_converti_dukascopy"

COLONNES = [
    "trade_id", "statut", "jour_trading", "symbole", "volume_lots", "onces",
    "t_decision_entree_utc", "t_envoi_entree_utc", "t_execution_entree_utc",
    "bid_entree", "ask_entree", "milieu_entree", "prix_demande_entree", "prix_execute_entree", "spread_entree_usd",
    "sl", "atr14_h1", "spread_median_20j_usd",
    "t_decision_sortie_utc", "t_envoi_sortie_utc", "t_execution_sortie_utc",
    "bid_sortie", "ask_sortie", "milieu_sortie", "prix_demande_sortie", "prix_execute_sortie", "spread_sortie_usd",
    "motif_sortie", "sortie_tardive",
    "glissement_entree_usd", "glissement_sortie_usd",
    "commission_usd", "frais_usd", "swap_usd",
    "pnl_brut_usd", "pnl_net_usd", "pnl_net_recalcule_usd", "ecart_recalcul_usd",
    "demi_spread_entree_usd", "demi_spread_sortie_usd",
    "cout_reel_entree_usd_once", "cout_reel_sortie_usd_once", "cout_reel_usd_once", "cout_reel_bps",
    "base_modele", "atr_rel_m15_entree", "atr_rel_m15_sortie",
    "cout_modele_entree_usd_once", "cout_modele_sortie_usd_once", "cout_modele_usd_once", "cout_modele_bps",
    "ecart_reel_moins_modele_usd_once", "note",
    # ajouts du 23/11/2026 (défauts corrigés)
    "t_tick_entree_utc", "t_tick_sortie_utc", "delai_tick_execution_entree_s", "delai_tick_execution_sortie_s",
    "ask_order_send_entree", "bid_order_send_sortie", "ecart_cotation_entree_usd", "ecart_cotation_sortie_usd",
    "base_recalcul", "statut_cout_sortie", "commission_usd_once", "swap_usd_once", "glissement_stop_usd",
    "glissement_sortie_info_tardive_usd", "cout_reel_sortie_info_tardive_usd_once", "cout_modele_litteral_usd_once",
    # ajout du 23/11/2026 : taille au risque 2 % (choix)
    "solde_entree_usd", "risque_usd_au_stop",
]
COLONNES_INCIDENTS = ["t_utc", "type", "jour_trading", "message"]
COLONNES_DECISIONS = ["t_utc", "jour_trading", "decision", "detail"]


def dossier_resultats() -> Path:
    return Path(os.environ.get("ALGO_DEMO_RESULTATS", os.path.expanduser("~/algo-demo/resultats/demo")))


def _num(x):
    return x is not None and isinstance(x, (int, float)) and math.isfinite(x)


def _r(x, n=6):
    return round(x, n) if _num(x) else None


class Journal:
    def __init__(self, dossier: Path | None = None):
        self.dossier = Path(dossier) if dossier else dossier_resultats()
        self.dossier.mkdir(parents=True, exist_ok=True)
        self.couts = self.dossier / "journal_couts.csv"
        self.incidents = self.dossier / "incidents.csv"
        self.decisions = self.dossier / "decisions.csv"

    @staticmethod
    def _ajouter(chemin: Path, colonnes, ligne: dict):
        nouveau = not chemin.exists() or chemin.stat().st_size == 0
        if not nouveau:                    # en-tête d'une ancienne version : fichier mis de côté, jamais mélangé
            with open(chemin, newline="", encoding="utf-8") as f:
                entete = next(csv.reader(f), [])
            if entete != list(colonnes):
                os.replace(chemin, chemin.with_name(f"{chemin.stem}.ancien-{int(time.time())}{chemin.suffix}"))
                nouveau = True
        with open(chemin, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=colonnes, extrasaction="raise")
            if nouveau:
                w.writeheader()
            w.writerow({k: ("" if ligne.get(k) is None else ligne.get(k)) for k in colonnes})
            f.flush()
            os.fsync(f.fileno())

    def incident(self, t: datetime, type_: str, message: str, jour=None):
        self._ajouter(self.incidents, COLONNES_INCIDENTS,
                      {"t_utc": iso(t), "type": type_, "jour_trading": jour, "message": message})

    def decision(self, t: datetime, jour, decision: str, detail: str = ""):
        self._ajouter(self.decisions, COLONNES_DECISIONS,
                      {"t_utc": iso(t), "jour_trading": jour, "decision": decision, "detail": detail})

    def ligne(self, ligne: dict):
        self._ajouter(self.couts, COLONNES, ligne)

    def lire(self) -> list[dict]:
        if not self.couts.exists():
            return []
        with open(self.couts, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))


# ---------------------------------------------------------------------------------------------- modèle de coûts
def glissement_modele(atr_rel: float | None) -> float | None:
    if not _num(atr_rel):
        return None
    return MODELE["glissement_usd_choc"] if atr_rel > MODELE["seuil_choc_atr_relatif"] else MODELE["glissement_usd_normal"]


def cout_modele_cote(spread_usd: float | None, atr_rel: float | None) -> float | None:
    """Coût du modèle pour un côté, en $ par once (gold/couts.cout_broker_par_cote × prix)."""
    g = glissement_modele(atr_rel)
    if not _num(spread_usd) or g is None:
        return None
    return MODELE["facteur_spread_broker"] * spread_usd / 2 + g + MODELE["commission_usd_par_once_par_cote"]


def cout_modele_cote_broker(spread_broker_usd: float | None, atr_rel: float | None) -> float | None:
    """Coût du modèle pour un côté à partir du spread BROKER observé : la formule de gold/couts reçoit le spread
    Dukascopy équivalent (spread broker / 0,556), soit demi-spread broker + glissement + 0,035 $."""
    if not _num(spread_broker_usd):
        return None
    return cout_modele_cote(spread_broker_usd / MODELE["facteur_spread_broker"], atr_rel)


# ---------------------------------------------------------------------------------------------- calcul d'une ligne
def ligne_trade(entree: dict, sortie: dict, deals: list, onces_par_lot: float, deal_in=0, deal_out=1) -> dict:
    """Construit la ligne du journal à partir de l'état d'entrée, de l'état de sortie et des deals du broker.

    entree : jour_trading, trade_id, t_decision/t_envoi (datetime), bid, ask, prix_demande, sl, atr14_h1,
             atr_rel_m15, spread_median_20j_usd, t_execution (datetime, optionnel), prix_execute (optionnel)
    sortie : motif, sortie_tardive, t_decision/t_envoi/t_execution (datetime ou None), bid, ask, prix_demande,
             atr_rel_m15
    deals  : deals de la position (history_deals_get filtré sur position_id).
    """
    ins = [d for d in deals if d.get("entry") == deal_in]
    outs = [d for d in deals if d.get("entry") == deal_out]
    volume = sum(d.get("volume", 0.0) for d in ins) or entree.get("volume")
    onces = (volume or 0) * onces_par_lot

    def prix_moyen(ds):
        v = sum(d.get("volume", 0.0) for d in ds)
        return sum(d["price"] * d["volume"] for d in ds) / v if v else None

    px_e = prix_moyen(ins) if ins else entree.get("prix_execute")
    px_s = prix_moyen(outs) if outs else sortie.get("prix_execute")
    commission = sum(d.get("commission", 0.0) for d in deals)
    frais = sum(d.get("fee", 0.0) for d in deals)
    swap = sum(d.get("swap", 0.0) for d in deals)
    brut = sum(d.get("profit", 0.0) for d in deals)
    net = brut + commission + frais + swap

    be, ae, bs, as_ = entree.get("bid"), entree.get("ask"), sortie.get("bid"), sortie.get("ask")
    mil_e = (be + ae) / 2 if _num(be) and _num(ae) else None
    mil_s = (bs + as_) / 2 if _num(bs) and _num(as_) else None
    spr_e = ae - be if mil_e is not None else None
    spr_s = as_ - bs if mil_s is not None else None
    dem_e, dem_s = entree.get("prix_demande"), sortie.get("prix_demande")
    g_e = px_e - dem_e if _num(px_e) and _num(dem_e) else None            # achat : exécuté − demandé (ask)
    g_s = dem_s - px_s if _num(px_s) and _num(dem_s) else None            # vente : demandé (bid) − exécuté

    comm_once = -(commission + frais) / onces if onces else None
    swap_once = -swap / onces if onces else None
    # commission par côté : celle de chaque deal
    comm_e = -sum(d.get("commission", 0.0) + d.get("fee", 0.0) for d in ins) / onces if onces else None
    comm_s = -sum(d.get("commission", 0.0) + d.get("fee", 0.0) for d in outs) / onces if onces else None
    c_e = spr_e / 2 + g_e + comm_e if all(_num(x) for x in (spr_e, g_e, comm_e)) else None
    c_s = (spr_s / 2 + g_s + comm_s + swap_once) if all(_num(x) for x in (spr_s, g_s, comm_s, swap_once)) else None
    cout_brut = c_e + c_s if _num(c_e) and _num(c_s) else None

    motif = sortie.get("motif") or ""
    tardive = bool(sortie.get("sortie_tardive"))
    if tardive:
        statut_s = "tardive_exclue"
    elif motif == "stop":
        statut_s = "approximatif_spread_au_constat" if _num(c_s) else "cout_sortie_indisponible"
    elif motif.startswith("externe") or not _num(c_s):
        statut_s = "cout_sortie_indisponible"
    else:
        statut_s = "mesure"
    # identité milieux − coût seulement quand le prix demandé de sortie est le bid journalisé (sortie par le service) ;
    # stop (demandé = SL, spread lu au constat) et externe : contrôle par les prix exécutés.
    if statut_s in ("mesure", "tardive_exclue") and all(_num(x) for x in (mil_s, mil_e, cout_brut)):
        recalc, base_recalc = (mil_s - mil_e) * onces - cout_brut * onces, "milieux_moins_cout"
    elif _num(px_e) and _num(px_s) and onces:
        recalc, base_recalc = (px_s - px_e) * onces + commission + frais + swap, "prix_executes"
    else:
        recalc, base_recalc = None, None

    m_e = cout_modele_cote_broker(spr_e, entree.get("atr_rel_m15"))
    m_s = cout_modele_cote_broker(spr_s, sortie.get("atr_rel_m15"))
    l_e = cout_modele_cote(spr_e, entree.get("atr_rel_m15"))
    l_s = cout_modele_cote(spr_s, sortie.get("atr_rel_m15"))
    if tardive:      # cahier des charges § 3 : sortie tardive exclue du calcul des coûts de sortie
        g_s_out, c_s_out, m_s_out = None, None, None
    else:
        g_s_out, c_s_out, m_s_out = g_s, c_s, m_s
    cout = c_e + c_s_out if _num(c_e) and _num(c_s_out) else None
    modele = m_e + m_s_out if _num(m_e) and _num(m_s_out) else None
    litteral = l_e + l_s if _num(l_e) and _num(l_s) and not tardive else None
    bps = (lambda x: x / mil_e * 1e4 if _num(x) and _num(mil_e) else None)

    def delai(tick_t, exec_t):
        return _r((exec_t - tick_t).total_seconds(), 3) if isinstance(tick_t, datetime) and \
            isinstance(exec_t, datetime) else None

    def ecart_cot(res, journal):    # cotation renvoyée par order_send (0 = non renseignée par le broker)
        return _r(res - journal) if _num(res) and res > 0 and _num(journal) else None

    return {
        "trade_id": entree.get("trade_id"), "statut": "trade", "jour_trading": entree.get("jour_trading"),
        "symbole": entree.get("symbole"), "volume_lots": volume, "onces": _r(onces, 6),
        "t_decision_entree_utc": iso(entree.get("t_decision")), "t_envoi_entree_utc": iso(entree.get("t_envoi")),
        "t_execution_entree_utc": iso(entree.get("t_execution")),
        "bid_entree": be, "ask_entree": ae, "milieu_entree": _r(mil_e, 3), "prix_demande_entree": dem_e,
        "prix_execute_entree": _r(px_e, 3), "spread_entree_usd": _r(spr_e),
        "sl": entree.get("sl"), "atr14_h1": _r(entree.get("atr14_h1")),
        "spread_median_20j_usd": _r(entree.get("spread_median_20j_usd")),
        "t_decision_sortie_utc": iso(sortie.get("t_decision")), "t_envoi_sortie_utc": iso(sortie.get("t_envoi")),
        "t_execution_sortie_utc": iso(sortie.get("t_execution")),
        "bid_sortie": bs, "ask_sortie": as_, "milieu_sortie": _r(mil_s, 3), "prix_demande_sortie": dem_s,
        "prix_execute_sortie": _r(px_s, 3), "spread_sortie_usd": _r(spr_s),
        "motif_sortie": sortie.get("motif"), "sortie_tardive": int(tardive),
        "glissement_entree_usd": _r(g_e), "glissement_sortie_usd": _r(g_s_out),
        "commission_usd": _r(commission), "frais_usd": _r(frais), "swap_usd": _r(swap),
        "pnl_brut_usd": _r(brut, 2), "pnl_net_usd": _r(net, 2), "pnl_net_recalcule_usd": _r(recalc, 4),
        "ecart_recalcul_usd": _r(recalc - net, 4) if _num(recalc) else None,
        "demi_spread_entree_usd": _r(spr_e / 2 if _num(spr_e) else None),
        "demi_spread_sortie_usd": _r(spr_s / 2 if _num(spr_s) else None),
        "cout_reel_entree_usd_once": _r(c_e), "cout_reel_sortie_usd_once": _r(c_s_out),
        "cout_reel_usd_once": _r(cout), "cout_reel_bps": _r(bps(cout), 3),
        "base_modele": BASE_MODELE, "atr_rel_m15_entree": _r(entree.get("atr_rel_m15")),
        "atr_rel_m15_sortie": _r(sortie.get("atr_rel_m15")),
        "cout_modele_entree_usd_once": _r(m_e), "cout_modele_sortie_usd_once": _r(m_s_out),
        "cout_modele_usd_once": _r(modele), "cout_modele_bps": _r(bps(modele), 3),
        "ecart_reel_moins_modele_usd_once": _r(cout - modele) if _num(cout) and _num(modele) else None,
        "note": sortie.get("note") or entree.get("note"),
        "t_tick_entree_utc": iso(entree.get("t_tick")), "t_tick_sortie_utc": iso(sortie.get("t_tick")),
        "delai_tick_execution_entree_s": delai(entree.get("t_tick"), entree.get("t_execution")),
        "delai_tick_execution_sortie_s": delai(sortie.get("t_tick"), sortie.get("t_execution")),
        "ask_order_send_entree": entree.get("ask_order_send"), "bid_order_send_sortie": sortie.get("bid_order_send"),
        "ecart_cotation_entree_usd": ecart_cot(entree.get("ask_order_send"), ae),
        "ecart_cotation_sortie_usd": ecart_cot(sortie.get("bid_order_send"), bs),
        "base_recalcul": base_recalc, "statut_cout_sortie": statut_s,
        "commission_usd_once": _r(comm_once), "swap_usd_once": _r(swap_once),
        "glissement_stop_usd": _r(g_s) if motif == "stop" else None,
        "glissement_sortie_info_tardive_usd": _r(g_s) if tardive else None,
        "cout_reel_sortie_info_tardive_usd_once": _r(c_s) if tardive else None,
        "cout_modele_litteral_usd_once": _r(litteral),
        "solde_entree_usd": entree.get("solde_entree"), "risque_usd_au_stop": _r(entree.get("risque_usd_au_stop"), 2),
    }


def ligne_non_entree(jour, statut: str, t_decision: datetime, symbole: str, bid=None, ask=None,
                     median=None, note="") -> dict:
    mil = (bid + ask) / 2 if _num(bid) and _num(ask) else None
    return {"statut": statut, "jour_trading": jour, "symbole": symbole, "t_decision_entree_utc": iso(t_decision),
            "bid_entree": bid, "ask_entree": ask, "milieu_entree": _r(mil, 3),
            "spread_entree_usd": _r(ask - bid) if mil is not None else None,
            "spread_median_20j_usd": _r(median), "base_modele": BASE_MODELE, "note": note}
