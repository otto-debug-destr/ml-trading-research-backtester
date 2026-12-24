"""SE_A en compte DÉMO MT5 (protocole or-intraday-1.1, identique au backtest) — mesure des coûts réels.

Règles (cahier des charges § 2-3) :
- entrée : achat au marché à 19:00 New York (taille : 2 % du solde perdu au stop, voir taille_lots), fenêtre [19:00, 19:10) NY (sinon jour manqué -> incident),
  jours de trading du lundi au vendredi non fériés (calendrier.jours_feries = gold/base.jours_feries) ;
  pas d'entrée si marché fermé (aucun tick vivant) ou si spread > 3 × médiane du champ `spread` des bougies M5 des
  20 derniers jours (cas noté au journal) ;
- stop catastrophe : prix demandé (ask) − 3 × ATR14 H1 (Wilder, bougies H1 CLÔTURÉES du broker), posé comme SL de
  l'ordre, au moins trade_stops_level points sous le bid ;
- sortie : vente au marché à 07:30 Londres ; si l'heure est dépassée (panne) : fermeture dès la reconnexion,
  trade marqué « sortie tardive » ;
- heure : UTC tirée des ticks du broker (tick − écart serveur, écart vérifié = décalage New York + 7 h), repli sur
  l'horloge système (NTP vérifié) sans tick vivant ;
- au démarrage et à chaque cycle : la réalité du broker (positions, deals) fait foi sur etat.json ;
- compte non DÉMO -> aucun ordre, code de sortie 3 (systemd ne relance pas : RestartPreventExitStatus=3) ;
  account_info illisible un instant -> aucun ordre, nouvel essai (pas de code 3) ;
- une seule instance : verrou fcntl sur se_a.lock (sinon sortie immédiate, code 4) ; juste avant l'achat, etat.json
  (disque), positions et deals sont relus ;
- bid / ask / prix demandé = tick relu JUSTE avant l'envoi, après les lectures lourdes (bougies).
"""
from __future__ import annotations

import fcntl
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import calendrier as K
from journal import Journal, ligne_non_entree, ligne_trade
from pont import MAGIC, VOLUME_MAX, CompteNonDemo, ErreurPont, Pont, volume_valide

ICI = Path(__file__).resolve().parent
ETAT = ICI / "etat.json"
PAS_S = 5                     # cadence de la boucle
BATTEMENT_S = 60              # battement de cœur
MUET_S = 300                  # pont muet 5 min -> reconnexion + incident
RECONNEXION_S = 30            # au plus une tentative de reconnexion toutes les 30 s
RETENTE_FERMETURE_S = 30
TICK_VIVANT_S = 60            # un tick est « vivant » s'il a changé il y a moins de 60 s
TOLERANCE_ECART_S = 90        # écart mesuré (tick − horloge) vs attendu
TOLERANCE_TARDIVE = timedelta(minutes=1)   # envoi de la sortie plus d'1 min après 07:30 Londres = sortie tardive
FIN_FENETRE_VUE = timedelta(minutes=2)     # « marché fermé » exige un tick figé vu dans les 2 dernières minutes
CONSTAT_STOP_MAX = timedelta(seconds=60)   # spread de sortie d'un stop lu au constat seulement si constat < 60 s
SEUIL_COTATION_USD = 0.05                  # |cotation order_send − tick journalisé| au-delà : incident
DELAI_TICK_MAX_S = 10.0                    # âge de la cotation journalisée à l'exécution au-delà : incident
VERROU = ICI / "se_a.lock"
CODE_COMPTE_NON_DEMO = 3
CODE_DEJA_EN_COURS = 4
K_STOP = 3.0                  # protocole 1.1 : stop_catastrophe_atr_h1
N_ATR = 14
MULT_SPREAD = 3.0
JOURS_SPREAD = 20
MIN_H1 = 100                  # bougies H1 clôturées minimum pour l'ATR
MIN_M5 = 1000                 # bougies M5 minimum pour la médiane du spread
CONTRAT_DEFAUT = 100.0
RISQUE = 0.02                 # choix (23/11/2026) : 2 % du solde perdu si le stop catastrophe est touché
MARGE_TAILLE_USD = 0.50       # taille calculée sur ask + 0,50 $ : un glissement d'entrée ≤ 0,50 $ garde le risque ≤ 2 %
ABSENT = "aucun cycle complet pendant [19:00, 19:10) NY : service arrêté ou pont/MT5 indisponible"


# ============================================================================================== taille
def taille_lots(solde: float, risque: float, prix: float, sl: float, contrat: float,
                vmin: float, pas: float, vmax: float) -> float | None:
    """Lots tels que la perte au stop (prix − sl) × contrat × lots ≤ risque × solde, arrondis VERS LE BAS au pas,
    plafonnés à min(vmax du broker, VOLUME_MAX du pont). None si le résultat est sous le lot minimum (ou entrées
    invalides) : on n'entre pas plutôt que de risquer plus que prévu."""
    vals = (solde, risque, prix, sl, contrat, vmin, pas, vmax)
    if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in vals):
        return None
    if solde <= 0 or risque <= 0 or contrat <= 0 or pas <= 0 or prix - sl <= 0:
        return None
    brut = risque * solde / ((prix - sl) * contrat)
    n = math.floor(brut / pas + 1e-9)
    lots = round(min(n * pas, min(vmax, VOLUME_MAX)), 8)
    lots = round(math.floor(lots / pas + 1e-9) * pas, 2)
    if lots < vmin - 1e-9:
        return None
    return lots


# ============================================================================================== indicateurs
def atr_wilder(bougies: list, n: int = N_ATR) -> float | None:
    """ATR de Wilder (même récurrence que xau/contexte.atr_rma : ewm(alpha=1/n, adjust=False), 1er TR = h − l)."""
    a, pc = None, None
    for b in bougies:
        h, l = b["high"], b["low"]
        tr = h - l if pc is None else max(h - l, abs(h - pc), abs(l - pc))
        a = tr if a is None else a + (tr - a) / n
        pc = b["close"]
    return a


def atr_serie(bougies: list, n: int = N_ATR) -> list:
    out, a, pc = [], None, None
    for b in bougies:
        h, l = b["high"], b["low"]
        tr = h - l if pc is None else max(h - l, abs(h - pc), abs(l - pc))
        a = tr if a is None else a + (tr - a) / n
        pc = b["close"]
        out.append(a)
    return out


def cloturees(bougies: list, duree_s: int, maintenant_serveur: float) -> list:
    return [b for b in bougies if b["time"] + duree_s <= maintenant_serveur]


def atr_relatif_m15(bougies_m15: list, maintenant_serveur: float) -> float | None:
    """gold/couts.atr_relatif_m15 : ATR14 M15 / moyenne de cet ATR sur 5 jours (fenêtre (t − 5 j, t] sur les
    clôtures), dernière bougie M15 clôturée."""
    b = cloturees(sorted(bougies_m15, key=lambda x: x["time"]), 900, maintenant_serveur)
    if len(b) < N_ATR + 1:
        return None
    A = atr_serie(b)
    tf = [x["time"] + 900 for x in b]
    fin = tf[-1]
    fen = [a for a, t in zip(A, tf) if fin - 5 * 86400 < t <= fin]
    moy = sum(fen) / len(fen)
    return A[-1] / moy if moy > 0 else None


def plancher_tick(x: float, tick: float, digits: int) -> float:
    return round(math.floor(x / tick + 1e-9) * tick, digits)


def ntp_synchronise() -> bool | None:
    try:
        r = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], capture_output=True,
                           text=True, timeout=5)
        return r.stdout.strip() == "yes"
    except Exception:
        return None


# ============================================================================================== horloge broker
class Horloge:
    """UTC à partir des ticks du broker. Un tick est vivant s'il a CHANGÉ (time_msc) depuis l'observation précédente
    il y a moins de 60 s (un tick figé du vendredi ne sert jamais d'horloge)."""

    def __init__(self):
        self.msc = None
        self.vu = None
        self.changements = 0
        self.ecart_mesure = None
        self.statut = "etablissement"   # 'etablissement' (pas encore vu changer) | 'fige' (> 60 s) | 'vivant'

    def observer(self, tick: dict | None, sys_ts: float):
        """-> (maintenant UTC, source 'broker'|'systeme', ecart_ok True|False|None). Met à jour self.statut."""
        attendu = K.ecart_serveur(K.depuis_ts(sys_ts)).total_seconds()
        if tick and tick.get("time_msc") and tick["time_msc"] != self.msc:
            if self.msc is not None:
                self.changements += 1
            self.msc, self.vu = tick["time_msc"], sys_ts
        if self.msc is None:
            self.statut = "etablissement"
            return K.depuis_ts(sys_ts), "systeme", None
        if sys_ts - self.vu > TICK_VIVANT_S:
            self.statut = "fige"              # même time_msc depuis plus de 60 s : marché fermé (ou flux coupé)
            return K.depuis_ts(sys_ts), "systeme", None
        if self.changements < 1:
            self.statut = "etablissement"     # juste après un démarrage : rien ne prouve encore que le marché bouge
            return K.depuis_ts(sys_ts), "systeme", None
        self.statut = "vivant"
        self.ecart_mesure = self.msc / 1000 - self.vu
        if abs(self.ecart_mesure - attendu) > TOLERANCE_ECART_S:
            return K.depuis_ts(sys_ts), "systeme", False
        return K.depuis_ts(self.msc / 1000 - attendu + (sys_ts - self.vu)), "broker", True


# ============================================================================================== état
def _dt(x):
    return datetime.fromisoformat(x) if isinstance(x, str) and x else None


def charger_etat(chemin: Path) -> dict:
    try:
        with open(chemin, encoding="utf-8") as f:
            e = json.load(f)
        return e if isinstance(e, dict) else {}
    except (OSError, ValueError):
        return {}


def sauver_etat(chemin: Path, etat: dict):
    tmp = Path(str(chemin) + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(etat, f, ensure_ascii=False, indent=1, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, chemin)


# ============================================================================================== robot
class SEA:
    def __init__(self, pont: Pont, journal: Journal, etat_chemin: Path = ETAT, systeme=time.time,
                 ntp=ntp_synchronise, log=print):
        self.pont, self.journal, self.etat_chemin = pont, journal, Path(etat_chemin)
        self.systeme, self.ntp, self.log = systeme, ntp, log
        self.premier = not self.etat_chemin.exists()   # 1er lancement : pas d'incident pour le jour déjà entamé
        self.t_lancement = systeme()                     # exemption seulement si la fenêtre était FINIE au lancement
        self.etat_illisible = None
        self.etat = {}
        if self.etat_chemin.exists():
            try:
                with open(self.etat_chemin, encoding="utf-8") as f:
                    self.etat = json.load(f)
                if not isinstance(self.etat, dict):
                    raise ValueError("etat.json n'est pas un objet")
            except (OSError, ValueError):
                self.etat = {}
                copie = self.etat_chemin.with_name(f"{self.etat_chemin.name}.illisible-{int(systeme())}")
                try:
                    shutil.copy2(self.etat_chemin, copie)
                except OSError:
                    copie = None
                self.etat_illisible = str(copie)
        self.etat.setdefault("version", 1)
        self.etat.setdefault("dernier_jour", None)
        self.etat.setdefault("position", None)
        self.horloge = Horloge()
        self.dernier_ok = systeme()
        self.muet_signale = False
        self.derniere_reconnexion = -1e18
        self.derniere_fermeture = -1e18
        self.dernier_battement = -1e18
        self.source = "systeme"
        self.attente = {}               # jour -> dernière raison de non-entrée dans la fenêtre
        self.attente_t = {}             # jour -> instant (UTC) de cette raison
        self.deja = set()               # incidents déjà signalés (clé)
        self._ntp = (None, -1e18)
        self._consts = {}

    # ------------------------------------------------------------------ utilitaires
    def _sauver(self):
        self.etat["maj_utc"] = K.iso(K.depuis_ts(self.systeme()))
        sauver_etat(self.etat_chemin, self.etat)

    def _incident(self, t, type_, message, jour=None, cle=None):
        if cle is not None:
            if cle in self.deja:
                return
            self.deja.add(cle)
        self.log(f"INCIDENT {type_} : {message}")
        self.journal.incident(t, type_, message, jour)

    def _decision(self, t, jour, decision, detail=""):
        self.log(f"{K.iso(t)} jour {jour} : {decision} {detail}")
        self.journal.decision(t, jour, decision, detail)
        self.etat["dernier_jour"] = str(jour)
        self.etat["decision_dernier_jour"] = decision
        self._sauver()

    def _c(self, nom):
        if nom not in self._consts:
            self._consts[nom] = self.pont.constante(nom)
        return self._consts[nom]

    def maintenant(self):
        """Heure UTC courante (broker si un tick vivant a été vu, sinon système)."""
        sys_ts = self.systeme()
        if self.source == "broker" and self.horloge.vu is not None:
            att = K.ecart_serveur(K.depuis_ts(sys_ts)).total_seconds()
            return K.depuis_ts(self.horloge.msc / 1000 - att + (sys_ts - self.horloge.vu))
        return K.depuis_ts(sys_ts)

    def _ntp_ok(self) -> bool | None:
        v, t = self._ntp
        if self.systeme() - t > 600 or v is not True and self.systeme() - t > 60:
            self._ntp = (self.ntp(), self.systeme())
        return self._ntp[0]

    def _battement(self, sys_ts):
        if sys_ts - self.dernier_battement < BATTEMENT_S:
            return
        self.dernier_battement = sys_ts
        p = self.etat.get("position")
        txt = json.dumps({"t_utc_systeme": K.iso(K.depuis_ts(sys_ts)), "pont_ok": sys_ts - self.dernier_ok < MUET_S,
                          "dernier_contact_pont_utc": K.iso(K.depuis_ts(self.dernier_ok)),
                          "source_heure": self.source, "position": p["ticket"] if p else None,
                          "dernier_jour": self.etat.get("dernier_jour")})
        chemin = self.journal.dossier / "heartbeat"
        try:
            tmp = Path(str(chemin) + ".tmp")
            tmp.write_text(txt + "\n", encoding="utf-8")
            os.replace(tmp, chemin)
        except OSError as e:
            self.log(f"battement impossible : {e}")

    # ------------------------------------------------------------------ démarrage / boucle
    def demarrer(self):
        t = K.depuis_ts(self.systeme())
        self.log("SE_A démo : démarrage (compte DÉMO exigé, taille = %.0f %% du solde au stop, plafond %.2f lot, magic %d)" % (RISQUE * 100, VOLUME_MAX, MAGIC))
        if self.etat_illisible:
            self._incident(t, "etat_illisible", f"etat.json illisible : copie gardée ({self.etat_illisible}), "
                           "état repris vide ; la réalité du broker (positions, deals, journal) fait foi")
        try:
            self.pont.connecter()
            self.pont.verifier_demo()           # CompteNonDemo -> code 3
            self.dernier_ok = self.systeme()
        except ErreurPont as e:
            self._incident(t, "pont_indisponible_demarrage", str(e))
        if self.etat.get("position"):
            self.log(f"état relu : position {self.etat['position']['ticket']} (vérifiée auprès du broker au 1er cycle)")

    def pas(self):
        sys_ts = self.systeme()
        try:
            if not self.pont.connecte():
                if sys_ts - self.derniere_reconnexion < RECONNEXION_S:
                    raise ErreurPont("pont non connecté (prochaine tentative dans < 30 s)")
                self.derniere_reconnexion = sys_ts
                self.pont.connecter()
                self.pont.verifier_demo()
            ti = self.pont.terminal()
            if not ti.get("connected"):
                raise ErreurPont("terminal MT5 non connecté au serveur du broker")
            tick = self.pont.tick()
            now, self.source, ecart_ok = self.horloge.observer(tick, sys_ts)
            self.dernier_ok = sys_ts
            if self.muet_signale:
                self.muet_signale = False
                self._incident(now, "pont_retabli", "pont et MT5 de nouveau joignables")
            self._cycle(now, ecart_ok, tick)
        except CompteNonDemo:
            raise
        except ErreurPont as e:
            self.log(f"pont : {e}")
            if sys_ts - self.dernier_ok >= MUET_S and not self.muet_signale:
                self.muet_signale = True
                self._incident(K.depuis_ts(sys_ts), "pont_muet",
                               f"pont/MT5 sans réponse depuis {int(sys_ts - self.dernier_ok)} s : reconnexion ({e})")
                self.pont.fermer_connexion()
        except Exception as e:      # bug ou réponse inattendue : on le note, on n'envoie rien, on continue
            self._incident(K.depuis_ts(sys_ts), "exception", f"{type(e).__name__}: {str(e)[:300]}",
                           cle=("exception", type(e).__name__, str(e)[:100], int(sys_ts // 3600)))
        finally:
            self._battement(sys_ts)

    def _cycle(self, now, ecart_ok, tick):
        jour = K.jour_trading(now)
        if ecart_ok is False:
            m = self.horloge.ecart_mesure
            att = K.ecart_serveur(now).total_seconds()
            self._incident(now, "ecart_serveur",
                           f"écart heure serveur − UTC mesuré {m / 3600:.3f} h, attendu {att / 3600:.0f} h "
                           "(décalage New York + 7 h) : rollover broker ≠ 17:00 NY ? aucun ordre d'entrée",
                           jour, cle=("ecart", str(jour)))
        positions = self.pont.positions_magic()
        if self._reconcilier(positions, now):
            positions = self.pont.positions_magic()
        p = self.etat.get("position")
        if p:
            vraie = next((x for x in positions if x["ticket"] == p["ticket"]), None)
            if vraie:
                self._surveiller_rollover(p, jour, now)
                self._gerer_sortie(vraie, now, tick)
            return
        self._gerer_entree(jour, now, ecart_ok, tick)

    def _surveiller_rollover(self, p: dict, jour: date, now):
        """Position encore ouverte au rollover de 17:00 NY de son jour de trading (sortie bloquée) : incident unique ;
        et si la fenêtre d'entrée d'un jour suivant est atteinte, la vraie raison du jour manqué est notée."""
        jp = date.fromisoformat(p["jour_trading"])
        if now >= K._local(jp, K.NY, 17, 0) and not p.get("rollover_signale"):
            p["rollover_signale"] = True
            self._sauver()
            self._incident(now, "rollover_traverse", f"position {p['ticket']} (jour {jp}) encore ouverte au rollover "
                           "de 17:00 NY : swap facturé, règle « aucune position à travers le rollover » violée",
                           str(jp), cle=("rollover", p["ticket"]))
        if jour > jp and now >= K.entree_utc(jour):
            self.attente[str(jour)] = f"position du jour {jp} encore ouverte (sortie bloquée) : aucune nouvelle entrée"
            self.attente_t[str(jour)] = now

    # ------------------------------------------------------------------ réconciliation (le broker fait foi)
    def _fenetre_deals(self, now, ts_serveur_debut=None):
        fin = K.utc_vers_serveur(now) + 86400
        debut = ts_serveur_debut - 2 * 86400 if ts_serveur_debut else fin - 4 * 86400
        return debut, fin

    def _reconcilier(self, positions: list, now) -> bool:
        """Aligne etat.json sur le broker. Renvoie True si un ordre de fermeture a été envoyé."""
        envoye = False
        p_etat = self.etat.get("position")
        tickets = {x["ticket"] for x in positions}
        if p_etat and p_etat["ticket"] not in tickets:
            self._finaliser(now)                       # fermée hors service (SL, manuelle) ou confirmation perdue
            p_etat = self.etat.get("position")
            if p_etat:
                return False                           # deals pas encore visibles : on attend
        triees = sorted(positions, key=lambda x: (x.get("time_msc", 0), x["ticket"]))
        if not p_etat and triees:
            self._adopter(triees[0], now)
            p_etat = self.etat.get("position")
        for x in triees:
            if x["ticket"] != p_etat["ticket"]:
                self._incident(now, "doublon", f"position magic en trop {x['ticket']} : fermeture immédiate",
                               cle=("doublon", x["ticket"]))
                envoye |= self._fermer_simple(x, now, "doublon")
        for x in triees:
            if x["ticket"] == p_etat["ticket"] and not x.get("sl"):
                self._incident(now, "sans_sl", f"position {x['ticket']} sans SL : fermeture immédiate",
                               cle=("sans_sl", x["ticket"]))
                p_etat["force_sortie"] = "sans_sl"
                self._sauver()
        return envoye

    def _adopter(self, pos: dict, now):
        t_ouv = K.serveur_vers_utc(pos["time_msc"] / 1000 if pos.get("time_msc") else pos["time"])
        jour = K.jour_trading(t_ouv)
        base = self.etat.pop("tentative", None)
        if base and base.get("jour_trading") == str(jour):     # envoi dont la réponse a été perdue (panne)
            note = "réponse d'order_send perdue : position retrouvée chez le broker"
        else:
            base, note = {}, "position adoptée (absente de etat.json)"
        entree = {**base, "trade_id": pos["ticket"], "jour_trading": str(jour), "symbole": pos.get("symbol"),
                  "volume": pos.get("volume"), "sl": pos.get("sl"), "prix_execute": pos.get("price_open"),
                  "t_execution": K.iso(t_ouv), "note": note}
        self.etat["position"] = {"ticket": pos["ticket"], "jour_trading": str(jour),
                                 "sortie_utc": K.iso(K.sortie_utc(jour)), "entree": entree, "sortie_tentee": None}
        self.etat["dernier_jour"] = max(str(jour), self.etat.get("dernier_jour") or "")
        self._sauver()
        self._incident(now, "position_adoptee", f"position {pos['ticket']} (jour {jour}) reprise depuis le broker "
                       f"({note}) : aucune nouvelle entrée ce jour", str(jour))

    def _fermer_simple(self, pos, now, motif) -> bool:
        tick = self.pont.tick() or {}
        try:
            res = self.pont.fermer_position(pos, tick.get("bid", pos.get("price_current")))
        except ValueError as e:
            self._incident(now, "fermeture_refusee", f"{pos['ticket']} : {e}",
                           cle=("fermeture_refusee", pos["ticket"], int(self.systeme() // 3600)))
            return False
        ok = self.pont.succes(res)
        if not ok:
            self._incident(now, "fermeture_refusee", f"{pos['ticket']} ({motif}) retcode {res.get('retcode')} "
                           f"{res.get('comment')}", cle=("fermeture_refusee", pos["ticket"], int(self.systeme() // 3600)))
        return ok

    # ------------------------------------------------------------------ sortie
    def _t_tick(self, tick: dict) -> str | None:
        msc = (tick or {}).get("time_msc")
        return K.iso(K.serveur_vers_utc(msc / 1000)) if msc else None

    def _gerer_sortie(self, pos: dict, now, tick):
        p = self.etat["position"]
        h_sortie = _dt(p["sortie_utc"])
        force = p.get("force_sortie")
        if now < h_sortie and not force:
            return
        if self.horloge.statut == "etablissement":
            return                                   # juste après un démarrage : on attend de voir le tick bouger
        if self.horloge.statut == "fige":
            self._incident(now, "sortie_marche_ferme", f"position {pos['ticket']} : marché fermé (aucun tick vivant), "
                           "fermeture à la réouverture", p["jour_trading"], cle=("sortie_marche_ferme", pos["ticket"]))
            return
        sys_ts = self.systeme()
        if sys_ts - self.derniere_fermeture < RETENTE_FERMETURE_S:
            return
        self.derniere_fermeture = sys_ts
        ok, raison = self.pont.trading_autorise()
        if not ok:
            self._incident(now, "trading_interdit", f"sortie impossible : {raison}", p["jour_trading"],
                           cle=("trading_interdit_sortie", p["ticket"]))
            return
        if self.pont.info_symbole().get("trade_mode") != self._c("SYMBOL_TRADE_MODE_FULL"):
            self._incident(now, "sortie_marche_ferme", f"position {pos['ticket']} : symbole non négociable "
                           "(trade_mode != FULL), fermeture à la réouverture", p["jour_trading"],
                           cle=("sortie_marche_ferme", pos["ticket"]))
            return
        try:                                         # lecture lourde AVANT le tick de l'envoi
            atr_rel = atr_relatif_m15(self.pont.bougies("M15", 1500), K.utc_vers_serveur(now))
        except ErreurPont:
            atr_rel = None
        tick = self.pont.tick() or {}                # tick relu JUSTE avant l'envoi
        bid, ask = tick.get("bid"), tick.get("ask")
        if not bid:
            self._incident(now, "sortie_sans_prix", "aucun prix pour fermer : nouvel essai dans 30 s", p["jour_trading"],
                           cle=("sortie_sans_prix", pos["ticket"], int(sys_ts // 3600)))
            return
        t_envoi = self.maintenant()
        tardive = t_envoi > h_sortie + TOLERANCE_TARDIVE
        p["sortie_tentee"] = {"motif": force or "horaire", "sortie_tardive": bool(tardive),
                              "t_decision": K.iso(now), "t_envoi": K.iso(t_envoi), "bid": bid, "ask": ask,
                              "prix_demande": bid, "atr_rel_m15": atr_rel, "t_tick": self._t_tick(tick),
                              "note": "sortie tardive (heure de sortie dépassée : panne)" if tardive else None}
        if p.get("sortie_partielle"):                # reliquat d'une fermeture partielle : on garde la 1re tentative
            p["sortie_tentee"] = {**p["sortie_partielle"],
                                  "note": "fermeture en plusieurs ordres (exécution partielle) ; coûts de sortie = "
                                          "1re tentative"}
        self._sauver()                               # écrit AVANT l'envoi
        res = self.pont.fermer_position(pos, bid)
        if not self.pont.succes(res):
            self._incident(now, "fermeture_refusee", f"position {pos['ticket']} : retcode {res.get('retcode')} "
                           f"{res.get('comment')} ; nouvel essai toutes les 30 s", p["jour_trading"],
                           cle=("fermeture_refusee", pos["ticket"], int(sys_ts // 3600)))
            return
        if not p.get("sortie_partielle"):
            p["sortie_tentee"]["bid_order_send"] = res.get("bid")
            p["sortie_tentee"]["ask_order_send"] = res.get("ask")
        self._sauver()
        reste = [x for x in self.pont.positions_magic() if x.get("ticket") == pos["ticket"]]
        if reste:                                    # exécution partielle (IOC) : on ne finalise pas, on recommence
            p.setdefault("sortie_partielle", dict(p["sortie_tentee"]))
            self._sauver()
            self._incident(now, "fermeture_partielle", f"position {pos['ticket']} : {res.get('volume')} lot exécuté, "
                           f"reste {reste[0].get('volume')} lot ; nouvel essai dans {RETENTE_FERMETURE_S} s",
                           p["jour_trading"], cle=("fermeture_partielle", pos["ticket"], int(sys_ts)))
            return
        if tardive:
            self._incident(now, "sortie_tardive", f"position {pos['ticket']} fermée à {K.iso(t_envoi)} au lieu de "
                           f"{p['sortie_utc']} (exclue du calcul des coûts de sortie)", p["jour_trading"])
        self._finaliser(now)

    def _finaliser(self, now) -> bool:
        """Position disparue chez le broker : lit ses deals, écrit la ligne du journal, vide l'état."""
        p = self.etat["position"]
        e = p["entree"]
        deja = {str(x.get("trade_id")) for x in self.journal.lire() if x.get("statut") == "trade"}
        if str(p["ticket"]) in deja or str(p["ticket"]) == str(self.etat.get("dernier_trade")):
            self._incident(now, "etat_perime", f"trade {p['ticket']} déjà au journal : etat.json périmé (restauré ?), "
                           "état vidé sans nouvelle ligne", p["jour_trading"], cle=("etat_perime", p["ticket"]))
            self.etat["position"] = None
            self._sauver()
            return True
        t_ref = _dt(e.get("t_execution")) or _dt(e.get("t_envoi")) or now
        deals = self.pont.deals_position(p["ticket"], *self._fenetre_deals(now, K.utc_vers_serveur(t_ref)))
        outs = [d for d in deals if d.get("entry") == self._c("DEAL_ENTRY_OUT")]
        if not outs:
            depuis = p.setdefault("disparue_depuis", K.iso(now))
            self._sauver()
            if now - _dt(depuis) < timedelta(minutes=2):
                return False
            self._incident(now, "deals_introuvables", f"position {p['ticket']} disparue sans deal de sortie lisible",
                           p["jour_trading"])
        s = dict(p.get("sortie_tentee") or {})
        if outs:
            dernier = outs[-1]
            raison = dernier.get("reason")
            t_exec = K.serveur_vers_utc(dernier["time_msc"] / 1000 if dernier.get("time_msc") else dernier["time"])
            s["t_execution"] = t_exec
            if raison == self._c("DEAL_REASON_SL"):
                s = {"motif": "stop", "t_execution": t_exec, "prix_demande": e.get("sl"),
                     "note": "sortie par le stop catastrophe : coût de sortie indisponible (constat trop tardif)"}
                if now - t_exec <= CONSTAT_STOP_MAX:     # spread de sortie approximatif : tick relu au constat
                    try:
                        tk = self.pont.tick() or {}
                        if tk.get("bid") and tk.get("ask") and tk["ask"] >= tk["bid"]:
                            s.update(bid=tk["bid"], ask=tk["ask"], note="sortie par le stop catastrophe : spread de "
                                     "sortie = tick relu au constat (approximatif) ; glissement = SL − exécuté")
                        s["atr_rel_m15"] = atr_relatif_m15(self.pont.bougies("M15", 1500), K.utc_vers_serveur(t_exec))
                    except ErreurPont:
                        pass
            elif raison != self._c("DEAL_REASON_EXPERT") or not p.get("sortie_tentee"):
                s = {"motif": f"externe(reason={raison})", "t_execution": t_exec,
                     "note": "fermée hors du service (manuelle ?)"}
                self._incident(now, "fermeture_externe", f"position {p['ticket']} fermée hors du service "
                               f"(reason={raison})", p["jour_trading"])
        ins = [d for d in deals if d.get("entry") == self._c("DEAL_ENTRY_IN")]
        if ins and not e.get("t_execution"):
            e["t_execution"] = K.iso(K.serveur_vers_utc(ins[0]["time_msc"] / 1000))
        ent = {**e, "t_decision": _dt(e.get("t_decision")), "t_envoi": _dt(e.get("t_envoi")),
               "t_tick": _dt(e.get("t_tick")),
               "t_execution": _dt(e.get("t_execution"))}
        so = {**s, "t_decision": _dt(s.get("t_decision")), "t_envoi": _dt(s.get("t_envoi")),
              "t_tick": _dt(s.get("t_tick")),
              "t_execution": s.get("t_execution") if isinstance(s.get("t_execution"), datetime)
              else _dt(s.get("t_execution"))}
        contrat = float(self.pont.info_symbole().get("trade_contract_size") or CONTRAT_DEFAUT)
        ligne = ligne_trade(ent, so, deals, contrat, self._c("DEAL_ENTRY_IN"), self._c("DEAL_ENTRY_OUT"))
        self.journal.ligne(ligne)
        ec = ligne.get("ecart_recalcul_usd")
        if ec is not None and abs(ec) > 0.01:
            self._incident(now, "recalcul_pnl", f"trade {p['ticket']} : P&L recalculé ({ligne.get('base_recalcul')}) "
                           f"− P&L broker = {ec} $", p["jour_trading"])
        for cote in ("entree", "sortie"):             # contrôles indépendants de l'identité du P&L
            c = ligne.get(f"ecart_cotation_{cote}_usd")
            if c is not None and abs(c) > SEUIL_COTATION_USD:
                self._incident(now, "cotation_divergente", f"trade {p['ticket']} ({cote}) : cotation d'order_send − "
                               f"tick journalisé = {c} $ (> {SEUIL_COTATION_USD} $)", p["jour_trading"])
            dl = ligne.get(f"delai_tick_execution_{cote}_s")
            if dl is not None and dl > DELAI_TICK_MAX_S:
                self._incident(now, "tick_ancien", f"trade {p['ticket']} ({cote}) : tick journalisé {dl} s avant "
                               f"l'exécution (> {DELAI_TICK_MAX_S} s)", p["jour_trading"])
        self.log(f"trade {p['ticket']} journalisé : coût réel {ligne.get('cout_reel_usd_once')} $/once, "
                 f"modèle {ligne.get('cout_modele_usd_once')} $/once")
        self.etat["position"] = None
        self.etat["dernier_trade"] = p["ticket"]
        self._sauver()
        return True

    # ------------------------------------------------------------------ entrée
    def _attendre(self, now, jour, raison, incident=None):
        self.attente[str(jour)] = raison
        self.attente_t[str(jour)] = now
        if incident:
            self._incident(now, incident, raison, str(jour), cle=(incident, str(jour)))

    def _deja_entre(self, jour, now) -> bool:
        """Réalité du broker : un deal d'entrée magic depuis 19:00 NY (− 1 min) de ce jour = déjà entré."""
        te = K.entree_utc(jour) - timedelta(minutes=1)
        debut = K.utc_vers_serveur(te)
        for d in self.pont.deals(debut, K.utc_vers_serveur(now) + 3600):
            if d.get("magic") == MAGIC and d.get("entry") == self._c("DEAL_ENTRY_IN") and d.get("time", 0) >= debut:
                return True
        return False

    def _gerer_entree(self, jour: date, now, ecart_ok, tick):
        sj = str(jour)
        if (self.etat.get("dernier_jour") or "") >= sj:
            return
        te = K.entree_utc(jour)
        if now < te:
            return
        if not K.est_semaine(jour):
            return self._decision(now, sj, "week_end")
        if K.est_ferie(jour):
            return self._decision(now, sj, "ferie", "jour de trading férié US / lendemain de Thanksgiving / 24-12")
        fin = te + K.FENETRE_ENTREE
        if now >= fin:
            raison, t_raison = self.attente.get(sj), self.attente_t.get(sj)
            if self.premier and raison is None and fin <= K.depuis_ts(self.t_lancement):
                return self._decision(now, sj, "premier_demarrage_apres_fenetre")
            if raison == "marche_ferme":
                if t_raison is not None and t_raison >= fin - FIN_FENETRE_VUE:
                    self.journal.ligne(ligne_non_entree(sj, "non_entre_marche_ferme", now, self.pont.symbole,
                                                        note="aucun tick vivant pendant [19:00, 19:10) NY"))
                    return self._decision(now, sj, "marche_ferme")
                raison = (f"marché vu fermé à {K.iso(t_raison)}, puis aucun cycle complet jusqu'à la fin de la "
                          "fenêtre (pont/MT5 indisponible ?)")
            self._incident(now, "jour_manque", f"entrée 19:00 NY du jour {sj} manquée ({raison or ABSENT})", sj)
            return self._decision(now, sj, "manque", raison or ABSENT)
        # ---------------- dans la fenêtre [19:00, 19:10) NY
        if self._deja_entre(jour, now):
            return self._decision(now, sj, "deja_entre", "deal d'entrée magic trouvé chez le broker")
        if ecart_ok is False:          # ticks vivants mais écart serveur − UTC ≠ décalage NY + 7 h
            return self._attendre(now, sj, "écart heure serveur anormal (rollover ≠ 17:00 NY ?)",
                                  "ecart_serveur_entree")
        if self.source != "broker" or ecart_ok is not True:
            if self.horloge.statut == "fige":
                return self._attendre(now, sj, "marche_ferme")
            return self._attendre(now, sj, "horloge broker en cours d'établissement (tick pas encore vu changer)")
        if self._ntp_ok() is not True:
            return self._attendre(now, sj, "horloge système non synchronisée (NTP)", "ntp")
        ok, raison = self.pont.trading_autorise()
        if not ok:
            return self._attendre(now, sj, raison, "trading_interdit")
        si = self.pont.info_symbole()
        if si.get("trade_mode") != self._c("SYMBOL_TRADE_MODE_FULL"):
            return self._attendre(now, sj, "marche_ferme")
        autres = [x for x in self.pont.positions() if x.get("magic") != MAGIC]
        if autres:
            return self._attendre(now, sj, f"{len(autres)} position(s) étrangère(s) sur {self.pont.symbole}",
                                  "position_etrangere")
        point, digits = float(si["point"]), int(si["digits"])
        tick_size = float(si.get("trade_tick_size") or point)
        n_serv = K.utc_vers_serveur(now)
        # ------------- lectures lourdes d'abord (médiane du spread, ATR H1, ATR relatif M15)
        m5 = [b for b in self.pont.bougies("M5", 6000) if b["time"] >= n_serv - JOURS_SPREAD * 86400]
        if len(m5) < MIN_M5:
            return self._attendre(now, sj, f"médiane du spread indisponible ({len(m5)} bougies M5)", "spread_median")
        median = statistics.median(b["spread"] for b in m5) * point
        if median <= 0:
            return self._attendre(now, sj, "médiane du spread nulle", "spread_median")
        h1 = cloturees(sorted(self.pont.bougies("H1", 1000), key=lambda b: b["time"]), 3600, n_serv)
        atr = atr_wilder(h1) if len(h1) >= MIN_H1 else None
        if not atr or not math.isfinite(atr) or atr <= 0:
            return self._attendre(now, sj, f"ATR14 H1 indisponible ({len(h1)} bougies H1 clôturées)", "atr")
        try:
            atr_rel = atr_relatif_m15(self.pont.bougies("M15", 1500), n_serv)
        except ErreurPont:
            atr_rel = None
        # ------------- tick relu JUSTE avant l'envoi : bid, ask, prix demandé, spread et SL viennent de lui
        tick = self.pont.tick() or {}
        self.horloge.observer(tick, self.systeme())
        bid, ask = tick.get("bid"), tick.get("ask")
        if not bid or not ask or ask < bid:
            return self._attendre(now, sj, "marche_ferme")
        spread = ask - bid
        if spread > MULT_SPREAD * median:
            self.journal.ligne(ligne_non_entree(sj, "non_entre_spread", now, self.pont.symbole, bid, ask, median,
                                                f"spread {spread:.2f} $ > 3 × médiane 20 j {median:.4f} $"))
            return self._decision(now, sj, "spread", f"{spread:.2f} > 3 × {median:.4f}")
        sl = plancher_tick(ask - K_STOP * atr, tick_size, digits)
        limite = bid - int(si.get("trade_stops_level") or 0) * point
        note = None
        if sl > limite - point:
            sl = plancher_tick(limite - point, tick_size, digits)
            note = "SL abaissé pour respecter trade_stops_level"
        # ------------- taille : 2 % du solde au stop (SL final, après ajustement trade_stops_level)
        compte = self.pont.compte()
        solde = compte.get("balance") if isinstance(compte, dict) else None
        if not isinstance(solde, (int, float)) or not math.isfinite(solde) or solde <= 0:
            return self._attendre(now, sj, "solde du compte illisible : taille impossible", "solde")
        contrat = float(si.get("trade_contract_size") or CONTRAT_DEFAUT)
        volume = taille_lots(float(solde), RISQUE, ask + MARGE_TAILLE_USD, sl, contrat, float(si.get("volume_min") or 0.01),
                             float(si.get("volume_step") or 0.01), float(si.get("volume_max") or VOLUME_MAX))
        if volume is None or not volume_valide(volume):
            self._incident(now, "taille_impossible", f"taille calculée invalide ({volume}) pour solde {solde}, "
                           f"ask {ask}, SL {sl} : pas d'entrée ce jour", sj)
            return self._decision(now, sj, "taille_impossible", str(volume))
        risque_usd = (ask + MARGE_TAILLE_USD - sl) * contrat * volume     # majorant prévu (remplacé après exécution)
        # ------------- anti-doublon relu juste avant l'envoi (autre instance, état sur disque, broker)
        disque = charger_etat(self.etat_chemin)
        if (disque.get("dernier_jour") or "") >= sj or disque.get("position"):
            self.etat = {"version": 1, "dernier_jour": None, "position": None, **disque}
            return self._incident(now, "autre_instance", f"etat.json sur disque déjà à jour pour {sj} (autre instance "
                                  "?) : aucun ordre, état relu", sj, cle=("autre_instance", sj))
        if self.pont.positions_magic():
            return self._incident(now, "position_apparue", "position magic apparue pendant le cycle : aucun ordre, "
                                  "reprise au cycle suivant", sj, cle=("position_apparue", sj))
        if self._deja_entre(jour, now):
            return self._decision(now, sj, "deja_entre", "deal d'entrée magic trouvé chez le broker (relu avant envoi)")
        # ------------- écriture AVANT l'envoi : un redémarrage ne renverra jamais d'ordre pour ce jour
        t_envoi = self.maintenant()
        entree = {"trade_id": None, "jour_trading": sj, "symbole": self.pont.symbole, "volume": volume,
                  "solde_entree": solde, "risque_usd_au_stop": risque_usd,
                  "t_decision": K.iso(now), "t_envoi": K.iso(t_envoi), "t_tick": self._t_tick(tick),
                  "bid": bid, "ask": ask, "prix_demande": ask, "sl": sl, "atr14_h1": atr, "atr_rel_m15": atr_rel,
                  "spread_median_20j_usd": median, "note": note}
        ancien = (self.etat.get("dernier_jour"), self.etat.get("decision_dernier_jour"))
        self.etat["dernier_jour"] = sj
        self.etat["decision_dernier_jour"] = "envoi_en_cours"
        self.etat["tentative"] = entree
        self._sauver()
        avant = self.pont.envois
        try:
            res = self.pont.acheter(ask, sl, volume)    # contrôle DÉMO + SL + volume dans le pont
        except ErreurPont as e:
            if self.pont.envois == avant:               # order_send jamais appelé : rien n'est parti, on annule
                self.etat["dernier_jour"], self.etat["decision_dernier_jour"] = ancien
                self.etat.pop("tentative", None)
                self._sauver()
                return self._attendre(now, sj, f"envoi annulé avant order_send ({e})", "envoi_annule")
            self._incident(now, "envoi_incertain", f"order_send sans réponse ({e}) : pas de nouvel essai ce jour ; "
                           "une position éventuelle sera reprise depuis le broker", sj)
            raise
        if not self.pont.succes(res):
            self._incident(now, "entree_refusee", f"retcode {res.get('retcode')} {res.get('comment')} "
                           "(pas de nouvel essai ce jour)", sj)
            return self._decision(now, sj, "entree_refusee", str(res.get("retcode")))
        ticket = res.get("order")
        mags = self.pont.positions_magic()
        if len(mags) == 1:
            ticket = mags[0]["ticket"]
        entree["trade_id"] = ticket
        entree["prix_execute"] = res.get("price")
        entree["ask_order_send"], entree["bid_order_send"] = res.get("ask"), res.get("bid")
        for d in self.pont.deals(n_serv - 3600, K.utc_vers_serveur(now) + 3600):
            if d.get("ticket") == res.get("deal"):
                entree["prix_execute"] = d["price"]
                entree["t_execution"] = K.iso(K.serveur_vers_utc(d["time_msc"] / 1000))
        v_exec = res.get("volume")
        if isinstance(v_exec, (int, float)) and math.isfinite(v_exec) and 0 < v_exec <= volume + 1e-9:
            entree["volume"] = float(v_exec)              # exécution partielle possible (IOC)
        if mags and len(mags) == 1 and isinstance(mags[0].get("volume"), (int, float)):
            entree["volume"] = float(mags[0]["volume"])
        px = entree.get("prix_execute")
        if isinstance(px, (int, float)) and math.isfinite(px) and px > 0:
            entree["risque_usd_au_stop"] = (px - sl) * contrat * entree["volume"]
        self.etat["position"] = {"ticket": ticket, "jour_trading": sj, "sortie_utc": K.iso(K.sortie_utc(jour)),
                                 "entree": entree, "sortie_tentee": None}
        self.etat.pop("tentative", None)
        self._decision(now, sj, "entree", f"ticket {ticket} {entree['volume']} lot prix {entree['prix_execute']} SL {sl} "
                       f"risque {entree['risque_usd_au_stop']:.0f} $")


# ============================================================================================== programme
def main(pont=None, journal=None, etat=ETAT, systeme=time.time, dormir=time.sleep, ntp=ntp_synchronise,
         max_pas=None, verrou=VERROU) -> int:
    # une seule instance (service systemd OU lancement à la main) : verrou exclusif non bloquant
    try:
        fv = open(verrou, "a")
    except OSError as e:
        print(f"ARRÊT : verrou {verrou} impossible à ouvrir ({type(e).__name__}) : aucune action", file=sys.stderr,
              flush=True)
        return CODE_DEJA_EN_COURS
    try:
        fcntl.flock(fv, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fv.close()
        print(f"ARRÊT : une autre instance de se_a.py tourne déjà (verrou {verrou} pris) : aucune action",
              file=sys.stderr, flush=True)
        return CODE_DEJA_EN_COURS
    try:
        journal = journal or Journal()
        pont = pont or Pont()
        robot = SEA(pont, journal, etat, systeme=systeme, ntp=ntp)
        n = 0
        try:
            robot.demarrer()
            while max_pas is None or n < max_pas:
                robot.pas()
                n += 1
                dormir(PAS_S)
        except CompteNonDemo as e:
            msg = f"ARRÊT : {e}"
            print(msg, file=sys.stderr, flush=True)
            journal.incident(K.depuis_ts(systeme()), "compte_non_demo", msg)
            return CODE_COMPTE_NON_DEMO
        except KeyboardInterrupt:
            return 0
        return 0
    finally:
        fv.close()                                   # libère le verrou


if __name__ == "__main__":
    sys.exit(main())
