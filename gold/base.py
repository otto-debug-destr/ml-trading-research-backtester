"""Classe commune `OrIntraday(Strategie)` : chargement des données par période (avec garde-fous), préparation
commune (horaires avec heure d'été, jour de trading, ATR, tendance, fériés), stop catastrophe, filtre de
tendance, garde rollover, mode témoin aléatoire, et lancement avec le levier du compte (1:500).

Conventions (bt/donnees.py, gold/formules.py) : `t` = OUVERTURE de la bougie M5 en UTC naïf. Le moteur décide à
la CLÔTURE de la bougie i et exécute à l'ouverture de la bougie i+1. Une heure « HH:MM » du protocole = décision
sur la bougie qui CLÔTURE à HH:MM, exécution à l'ouverture de la bougie qui commence à HH:MM.
"""
from __future__ import annotations

import contextlib
import importlib
import os
from collections import OrderedDict

import holidays
import numpy as np
import pandas as pd

from bt import donnees, moteur
from bt.moteur import Strategie
from xau.contexte import agreger, atr_rma, index_cloture
from . import couts as C
from . import formules as F
from . import protocole as P

NY, LDN = F.NY, F.LDN
CINQ_MIN = pd.Timedelta(minutes=5)


# =========================================================================== #
#  Données (garde-fou dur sur les dates)
# =========================================================================== #
def charger_periode(periode: str = "dev", debut=None, fin=None, accord_explicite: bool = False,
                    avance: pd.Timedelta | None = None):
    """Bougies M5 de l'or pour une fenêtre [debut, fin) de la période, précédées de la chauffe.

    Retourne (d, debut, fin). `avance` = durée de chauffe (défaut : celle du protocole, 13 mois, pour r252).
    Garde-fous :
      - dev / hors_echantillon : la fenêtre doit être dans la période, et AUCUNE bougie >= 2026-05-01 n'est lue
        (lecture filtrée du cache parquet) ni renvoyée (assertion) ;
      - examen_final : refusé sans accord_explicite=True.
    """
    d0, f0 = P.bornes(periode)
    debut = pd.Timestamp(debut) if debut is not None else d0
    fin = pd.Timestamp(fin) if fin is not None else f0
    if not (d0 <= debut < fin <= f0):
        raise ValueError(f"Fenêtre {debut.date()} -> {fin.date()} hors de la période {periode} "
                         f"({d0.date()} -> {f0.date()}).")
    if periode == "examen_final":
        if not accord_explicite:
            raise PermissionError("Période examen_final : refusée sans la validation écrite "
                                  "(option --accord-explicite). Elle ne se passe qu'une fois.")
        limite = fin
    else:
        if fin > P.LIMITE_EXAMEN:
            raise PermissionError(f"Garde-fou : {periode} ne peut pas lire de bougie >= {P.LIMITE_EXAMEN.date()}.")
        limite = min(fin, P.LIMITE_EXAMEN)
    avance = P.bornes("dev")[0] - P.chauffe("dev") if avance is None else avance
    depart = debut - avance

    cache = donnees.CACHE / "xauusd_m5.parquet"
    if cache.exists():
        d = pd.read_parquet(cache, filters=[("t", "<", limite), ("t", ">=", depart)])
    else:  # construit le cache depuis les CSV Dukascopy (dossier dukascopy/m5, jamais scelle/)
        d = donnees.charger_h1("Or", m5=True)
    d = d[(d.t >= depart) & (d.t < limite)].sort_values("t").reset_index(drop=True)
    if periode != "examen_final":
        assert len(d) == 0 or d.t.max() < P.LIMITE_EXAMEN, "garde-fou : bougie de la période d'examen chargée"
    d["jour"] = (d.t + donnees.DECALAGE_JOUR).dt.normalize()
    return d, debut, fin


# =========================================================================== #
#  Préparation commune (mise en cache : la même série sert à plusieurs runs)
# =========================================================================== #
def _hhmm(hhmm: str, decalage_min: int = 0) -> str:
    h, m = map(int, hhmm.split(":"))
    x = (h * 60 + m + decalage_min) % (24 * 60)
    return f"{x // 60:02d}:{x % 60:02d}"


def jours_feries(annees) -> set:
    """Jours de trading sans nouvelle entrée : fériés fédéraux US (holidays.US, jours « observed » inclus),
    lendemain de Thanksgiving, 24 décembre."""
    h = holidays.US(years=list(annees))
    out = set(h.keys())
    out |= {k + pd.Timedelta(days=1).to_pytimedelta() for k, v in h.items() if "Thanksgiving" in v}
    out |= {pd.Timestamp(f"{a}-12-24").date() for a in annees}
    return out


class Commun:
    """Tableaux numpy communs à toutes les variantes, calculés une fois par série de bougies."""

    def __init__(self, d: pd.DataFrame):
        self.n = len(d)
        self.t = d.t.to_numpy(dtype="datetime64[ns]")
        self.tc = self.t + np.timedelta64(5, "m")
        self.o, self.h, self.l, self.c = (d[k].to_numpy(dtype=float) for k in ["open", "high", "low", "close"])
        jt = F.jour_trading(d.t)
        self.jt = jt.to_numpy(dtype="datetime64[ns]")
        self.jours, self.ij = np.unique(self.jt, return_inverse=True)   # jours de trading triés, indice par bougie
        self.jt_i = self.ij.astype(np.int64)

        # ATR14 (Wilder) M15 et H1 sur bougies CLÔTURÉES (même calcul que xau/contexte.py)
        tc = d.t + CINQ_MIN
        for nom, regle in (("A15", "15min"), ("A60", "1h")):
            a = agreger(d, regle)
            A = atr_rma(a, 14).to_numpy()
            j = index_cloture(a.tf, tc)
            setattr(self, nom, np.where(j >= 0, A[np.maximum(j, 0)], np.nan))

        # Tendance D1 (formule de référence), valable pendant le jour j (clôtures jusqu'à j-1)
        cl = F.clotures_journalieres(d)
        tend = F.tendance_journaliere(cl).reindex(pd.DatetimeIndex(self.jours)).fillna(0).to_numpy()
        self.tend = tend[self.ij].astype(int)

        # Jours fériés / clôture anticipée (calendrier connu d'avance)
        jours = pd.DatetimeIndex(self.jours)
        fer = jours_feries(range(jours.year.min() - 1, jours.year.max() + 2)) if len(jours) else set()
        self.ferie_jour = np.array([x.date() in fer for x in jours], dtype=bool) if len(jours) else np.zeros(0, bool)
        self.ferie = self.ferie_jour[self.ij] if len(jours) else np.zeros(0, bool)

        self._d = d[["t", "open", "high", "low", "close"]]
        self._cache = {}

    # ----------------------------------------------------------------- horaires
    def est(self, tz: str, hhmm: str) -> np.ndarray:
        """True sur la bougie qui CLÔTURE exactement à hhmm (heure locale tz) — formules.est_a."""
        cle = ("est", tz, hhmm)
        if cle not in self._cache:
            self._cache[cle] = F.est_a(self._d.t, tz, hhmm)
        return self._cache[cle]

    def instant(self, tz: str, hhmm: str) -> np.ndarray:
        """Pour chaque bougie : instant UTC (naïf) de hhmm (heure locale tz) dans SON jour de trading
        [17:00 ET la veille, 17:00 ET). Calculé avec zoneinfo via pandas (heure d'été), jamais d'offset fixe."""
        cle = ("instant", tz, hhmm)
        if cle not in self._cache:
            h, m = map(int, hhmm.split(":"))
            J = pd.DatetimeIndex(self.jours)
            faux = np.zeros(len(J), dtype=bool)

            def utc(base, tzx, hh, mm):
                x = (base + pd.Timedelta(hours=hh, minutes=mm)).tz_localize(
                    tzx, ambiguous=faux, nonexistent="shift_forward")
                return x.tz_convert("UTC").tz_localize(None).to_numpy(dtype="datetime64[ns]")

            fin = utc(J, NY, 17, 0)
            deb = utc(J - pd.Timedelta(days=1), NY, 17, 0)
            c0 = utc(J, tz, h, m)
            c1 = utc(J - pd.Timedelta(days=1), tz, h, m)
            ok0 = (c0 >= deb) & (c0 < fin)
            ok1 = (c1 >= deb) & (c1 < fin)
            par_jour = np.where(ok0, c0, np.where(ok1, c1, np.datetime64("NaT")))
            self._cache[cle] = par_jour[self.ij]
        return self._cache[cle]

    def apres(self, tz: str, hhmm: str) -> np.ndarray:
        """True si la bougie CLÔTURE à hhmm ou après, dans son jour de trading (sortie robuste à une bougie
        manquante)."""
        cle = ("apres", tz, hhmm)
        if cle not in self._cache:
            inst = self.instant(tz, hhmm)
            self._cache[cle] = ~np.isnat(inst) & (self.tc >= inst)
        return self._cache[cle]

    def avant_ou_a(self, tz: str, hhmm: str) -> np.ndarray:
        """True si la bougie CLÔTURE à hhmm ou avant, dans son jour de trading."""
        cle = ("avant", tz, hhmm)
        if cle not in self._cache:
            inst = self.instant(tz, hhmm)
            self._cache[cle] = ~np.isnat(inst) & (self.tc <= inst)
        return self._cache[cle]

    def minute_locale(self, tz: str) -> np.ndarray:
        cle = ("minute", tz)
        if cle not in self._cache:
            self._cache[cle] = F.fin_bougie_locale(self._d.t, tz).dt.minute.to_numpy()
        return self._cache[cle]

    # ----------------------------------------------------------------- zone de bruit (NA)
    def zone(self, ouverture: str, lookback: int, V: float):
        """Zone de bruit (formule de référence F.zone_de_bruit, inchangée) calculée sur les bougies des jours NON
        fériés, puis réalignée (NaN les jours fériés, où aucune entrée n'est permise de toute façon).

        Pourquoi : les jours fériés US à clôture anticipée ont des bougies mais pas de session complète (pas de tau
        630 = 13:30 ET, 720 = 15:00 ET...). Avec rolling(14, min_periods=14) de la formule, un seul de ces jours
        rendait sigma NaN pour ces tau pendant les 14 jours suivants (~40 % des jours du dev touchés l'après-midi).
        sigma = moyenne au même instant sur les 14 jours de trading NON fériés précédents (révision 20/11/2026,
        à valider)."""
        cle = ("zone", ouverture, lookback, V)
        if cle not in self._cache:
            garde = np.flatnonzero(~self.ferie)
            sous = self._d.iloc[garde].reset_index(drop=True)   # la formule attend un index 0..n-1
            z = F.zone_de_bruit(sous, ouverture_ldn=ouverture, lookback=lookback, V=V)
            out = {}
            for k in z.columns:
                a = np.full(self.n, np.nan)
                a[garde] = z[k].to_numpy(dtype=float)
                out[k] = a
            self._cache[cle] = out
        return self._cache[cle]

    def prix_moyen(self, ouverture: str):
        cle = ("pm", ouverture)
        if cle not in self._cache:
            self._cache[cle] = F.prix_moyen_session(self._d, ouverture_ldn=ouverture)
        return self._cache[cle]


_COMMUNS: "OrderedDict[tuple, Commun]" = OrderedDict()


def commun(d: pd.DataFrame) -> Commun:
    cle = (len(d), d.t.iloc[0].value if len(d) else 0, d.t.iloc[-1].value if len(d) else 0,
           hash(d.close.to_numpy(dtype=float).tobytes()), hash(d.open.to_numpy(dtype=float).tobytes()),
           hash(d.high.to_numpy(dtype=float).tobytes()), hash(d.low.to_numpy(dtype=float).tobytes()))
    if cle not in _COMMUNS:
        _COMMUNS[cle] = Commun(d)
        while len(_COMMUNS) > 6:
            _COMMUNS.popitem(last=False)
    _COMMUNS.move_to_end(cle)
    return _COMMUNS[cle]


# =========================================================================== #
#  Classe commune
# =========================================================================== #
_PERIODE_DEFAUT = os.environ.get("OR_PERIODE", "dev")
if _PERIODE_DEFAUT not in ("dev", "hors_echantillon"):
    # Garde-fou : les attributs debut/fin de la classe servent à ./backtest (bt/lanceur.py) pour CHARGER les données
    # avant toute autre garde. L'examen final ne passe que par `python -m gold.lancer --etape C --accord-explicite`.
    raise PermissionError(f"OR_PERIODE={_PERIODE_DEFAUT!r} refusé : seuls 'dev' et 'hors_echantillon' sont permis par "
                          "variable d'environnement. Examen final : python -m gold.lancer --etape C --accord-explicite.")


class OrIntraday(Strategie):
    """Base des stratégies or intraday (protocole or-intraday-1.1). Ne trade pas seule."""
    nom = "Or intraday 1.1"
    unite = "5m"
    marches = ["Or"]
    periode = _PERIODE_DEFAUT
    debut = str(P.chauffe(_PERIODE_DEFAUT).date())          # début des données (chauffe incluse)
    fin = str(P.bornes(_PERIODE_DEFAUT)[1].date())
    periode_debut = str(P.bornes(_PERIODE_DEFAUT)[0].date())  # jours évalués : [periode_debut, periode_fin)
    periode_fin = str(P.bornes(_PERIODE_DEFAUT)[1].date())
    variante = None
    filtre_tendance = False
    couts = "sans_frais"
    params: dict = {}
    k_stop = None          # multiple d'ATR du stop catastrophe
    atr_stop = "A15"       # "A15" (ATR14 M15) ou "A60" (ATR14 H1)
    temoin = None          # mode témoin aléatoire (voir gold/aleatoire.py)

    # ................................................................. préparation
    def preparer(self, d):
        if moteur.LEVIER_MAX != P.LEVIER:
            raise RuntimeError(f"Levier du moteur = {moteur.LEVIER_MAX}, attendu {P.LEVIER} (compte 1:500). "
                               "Lancer via gold.base.simuler_or / verifier_futur_or.")
        C.appliquer(d, self.couts)
        self.commission = 0.0
        self.k = k = commun(d)
        self.p = {**self.params_defaut(), **(self.params or {})}
        self.jt = k.jt_i
        self.rollover = k.est(NY, P.H["rollover"]["heure"])
        pdeb, pfin = np.datetime64(pd.Timestamp(self.periode_debut)), np.datetime64(pd.Timestamp(self.periode_fin))
        self.dans_periode = (k.jt >= pdeb) & (k.jt < pfin)
        self.jour_actif = self.dans_periode & ~k.ferie
        self.cl = k.c
        self.A = getattr(k, self.atr_stop)
        self.preparer_strategie(d)
        if self.temoin is not None:
            self._preparer_temoin()

    def params_defaut(self) -> dict:
        return {}

    def preparer_strategie(self, d):
        raise NotImplementedError

    # ................................................................. outils communs
    def _stop_catastrophe(self, i, sens):
        a = self.A[i]
        if not np.isfinite(a) or a <= 0:
            return np.nan
        return self.cl[i] - sens * self.k_stop * a

    def _filtre_tendance(self, i, sens):
        return (not self.filtre_tendance) or self.k.tend[i] == sens

    def _peut_entrer(self, i, sens):
        return bool(self.jour_actif[i]) and self._filtre_tendance(i, sens) and \
            np.isfinite(self._stop_catastrophe(i, sens))

    def _ordre(self, i, sens, info=None, taille=None):
        stop = self._stop_catastrophe(i, sens)
        f = self.acheter if sens == 1 else self.vendre
        if taille is None:
            return f(risque=P.RISQUE, stop=stop, info=info)
        return f(taille=taille, stop=stop, info=info)

    def _garde(self, i, i_entree):
        if self.rollover[i] or self.jt[i] != self.jt[i_entree]:
            raise AssertionError(f"Garde rollover : position ouverte sur la bougie du {self.k.t[i]} "
                                 f"(entrée {self.k.t[i_entree]}) qui clôture à 17:00 ET ou change de jour de trading.")

    def regle_sortie(self, i, sens, info) -> bool:
        """Sortie (horaire / stop suiveur) décidée à la clôture de i pour une position de sens `sens`.
        Utilisée à l'identique par la stratégie, le témoin direct et le témoin pré-calculé."""
        raise NotImplementedError

    def decision(self, i, pos):
        raise NotImplementedError

    # ................................................................. boucle
    def bougie(self, i, pos):
        if pos is not None:
            self._garde(i, pos.i_entree)
        if self.temoin is not None:
            return self._bougie_temoin(i, pos)
        return self.decision(i, pos)

    # ................................................................. témoin aléatoire (simulation directe)
    def _preparer_temoin(self):
        from .aleatoire import tirer_sens
        tm = self.temoin
        t_dec = np.asarray(tm["t_dec"], dtype="datetime64[ns]")
        idx = np.searchsorted(self.k.t, t_dec)
        ok = (idx < self.k.n) & (self.k.t[np.minimum(idx, self.k.n - 1)] == t_dec)
        if not ok.all():
            raise ValueError("témoin : instants de décision introuvables dans les données")
        self._t_idx = idx
        self._k_par_i = {int(i): n for n, i in enumerate(idx)}
        self._tirer = tirer_sens

    def _bougie_temoin(self, i, pos):
        tm = self.temoin
        if pos is not None:
            n = pos.info["numero"]
            if n + 1 < len(self._t_idx) and i == self._t_idx[n + 1]:
                return self.fermer("entrée originale suivante")
            if self.regle_sortie(i, pos.sens, pos.info):
                return self.fermer("règle")
            return None
        n = self._k_par_i.get(i)
        if n is None or n % 2 != tm["parite"]:
            return None
        sens = int(tm["sens_force"]) if tm.get("sens_force") else self._tirer(tm["graine"], n)
        info = dict(tm["infos"][n] or {})
        info["numero"] = n
        return self._ordre(i, sens, info=info, taille=float(tm["tailles"][n]))


# =========================================================================== #
#  Variantes, lancement avec le levier du compte
# =========================================================================== #
VARIANTES = {   # variante -> (module de strategies/, classe)
    "NA": ("strategies.or_na", "OrNA"),
    "NA-T": ("strategies.or_na", "OrNAT"),
    "SE_A": ("strategies.or_session", "OrSessionA"),
    "SE_B": ("strategies.or_session", "OrSessionB"),
    "SE_AB": ("strategies.or_session", "OrSessionAB"),
    "SE_AB-T": ("strategies.or_session", "OrSessionABT"),
    "EOD": ("strategies.or_eod", "OrEOD"),
    "EOD-T": ("strategies.or_eod", "OrEODT"),
}


def classe_variante(variante: str, periode: str = "dev", couts: str = "sans_frais", params: dict | None = None,
                    temoin: dict | None = None, periode_debut=None, periode_fin=None):
    """Sous-classe configurée (le moteur instancie la classe sans argument)."""
    if variante not in VARIANTES:
        raise ValueError(f"Variante inconnue {variante} (choix : {list(VARIANTES)})")
    mod, nom = VARIANTES[variante]
    base = getattr(importlib.import_module(mod), nom)
    d0, f0 = P.bornes(periode)
    attrs = {"periode": periode, "couts": couts,
             "debut": str(P.chauffe(periode).date()), "fin": str(f0.date()),
             "periode_debut": str(pd.Timestamp(periode_debut or d0).date()),
             "periode_fin": str(pd.Timestamp(periode_fin or f0).date()),
             "params": dict(params or {}), "temoin": temoin, "__module__": base.__module__}
    return type(f"{nom}_{periode}", (base,), attrs)


@contextlib.contextmanager
def levier_compte():
    """bt.moteur.LEVIER_MAX = 500 (compte simulé, 1:500) pendant la simulation, puis valeur d'origine."""
    ancien = moteur.LEVIER_MAX
    moteur.LEVIER_MAX = P.LEVIER
    try:
        yield
    finally:
        moteur.LEVIER_MAX = ancien


def verifier_trades(r):
    """Garde : entrée et sortie de chaque trade dans le même jour de trading, sinon AssertionError."""
    if not r.trades:
        return
    k = r.strategie.k
    e = np.searchsorted(k.t, np.array([x["entree"] for x in r.trades], dtype="datetime64[ns]"))
    s = np.searchsorted(k.t, np.array([x["sortie"] for x in r.trades], dtype="datetime64[ns]"))
    mauvais = np.flatnonzero(k.jt_i[e] != k.jt_i[s])
    if len(mauvais):
        x = r.trades[mauvais[0]]
        raise AssertionError(f"Trade à cheval sur deux jours de trading : entrée {x['entree']} sortie {x['sortie']}")


def simuler_or(classe, d):
    with levier_compte():
        r = moteur.simuler(classe, d, "Or")
    verifier_trades(r)
    return r


def verifier_futur_or(classe, d, **kw):
    with levier_compte():
        return moteur.verifier_futur(classe, d, **kw)


def pnl_journalier(r, brut=False) -> pd.Series:
    """P&L par jour de trading de la période évaluée (fraction du capital), jours sans trade inclus (0).
    Les jours de chauffe ne comptent pas."""
    s = r.strategie
    v = r.pnl + r.frais if brut else r.pnl
    m = s.dans_periode
    x = pd.Series(v[m]).groupby(s.k.jt[m]).sum()
    x.index = pd.DatetimeIndex(x.index, name="jour_trading")
    return x


def trades_df(r) -> pd.DataFrame:
    """Trades du moteur + jour de trading + rendement sur notionnel."""
    tr = pd.DataFrame(r.trades)
    if len(tr) == 0:
        return pd.DataFrame(columns=["entree", "sortie", "sens", "prix_entree", "prix_sortie", "taille", "pnl",
                                     "motif", "jour_trading"])
    k = r.strategie.k
    e = np.searchsorted(k.t, tr.entree.to_numpy(dtype="datetime64[ns]"))
    tr["jour_trading"] = k.jt[e]
    tr["rendement_notionnel"] = tr.pnl / tr.taille
    return tr
