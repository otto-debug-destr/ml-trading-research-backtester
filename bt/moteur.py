"""Moteur de backtest bougie par bougie.

Règles d'exécution (identiques pour toutes les stratégies) :
- La stratégie décide à la CLÔTURE de la bougie i, avec les données <= i.
- L'ordre est exécuté pendant la bougie i+1 :
    * au marché          -> ouverture de i+1
    * stop d'entrée       -> si le prix touche le niveau ; prix = niveau, ou l'ouverture si gap au-delà
    * limite d'entrée     -> si le prix touche le niveau ; prix = niveau, ou l'ouverture si gap favorable
  Un ordre non exécuté est annulé (la stratégie le renvoie si elle le veut encore).
- Stop / objectif vérifiés sur le plus haut / plus bas. Si les deux sont touchés dans la même bougie,
  le stop passe en premier (hypothèse prudente). Gap au-delà du stop = sortie à l'ouverture.
- Frais : demi-spread réel payé à l'entrée et à la sortie (+ commission optionnelle).
- P&L en fraction du capital de départ, sans capitalisation. taille=1.0 = 1x le capital.
"""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

LEVIER_MAX = 10.0


@dataclass
class Ordre:
    type: str                 # acheter | vendre | fermer | modifier | reduire
    taille: float = None      # fraction du capital (1.0 = 1x) ; pour reduire : part fermée (0.5 = 50 %)
    risque: float = None      # fraction du capital perdue si le stop est touché (calcule la taille)
    stop: float = None
    objectif: float = None
    prix_stop: float = None   # ordre stop d'entrée
    prix_limite: float = None # ordre limite d'entrée
    info: dict = None         # étiquettes recopiées dans le trade (ex. setup, risque initial)

    def cle(self):
        r = lambda x: None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), 10)
        return (self.type, r(self.taille), r(self.risque), r(self.stop), r(self.objectif),
                r(self.prix_stop), r(self.prix_limite))


@dataclass
class Position:
    sens: int
    prix_entree: float
    taille: float
    i_entree: int
    stop: float = None
    objectif: float = None
    ref: float = 0.0
    frais_entree: float = 0.0
    plus_haut: float = 0.0    # extrêmes atteints depuis l'entrée (pour stops suiveurs)
    plus_bas: float = 0.0
    bougies: int = 0          # nombre de bougies écoulées depuis l'entrée
    pnl_total: float = 0.0    # tout le P&L de cette position (frais, partielles, valorisation)
    info: dict = None
    taille_initiale: float = 0.0
    stop_initial: float = None
    objectif_initial: float = None
    reduite: bool = False

    def gain_latent(self, prix):
        return self.sens * (prix / self.prix_entree - 1)


class Colonnes:
    """Accès rapide aux colonnes : self.c.close[i], self.c.mm20[i]..."""

    def __init__(self, d):
        self.__dict__.update({k: d[k].to_numpy() for k in d.columns})


class Strategie:
    """Classe de base. Une stratégie définit :
    - nom, unite ('1h' | '4h' | '1d'), marches ('tous' ou liste), debut, fin
    - preparer(self, d)  : ajoute des colonnes (indicateurs) au DataFrame d
    - ET soit position_cible(self, d) -> Series (+1 long, -1 short, 0 rien, |x| = taille)
      soit bougie(self, i, pos) -> Ordre ou None (logique bougie par bougie, stops, objectifs...)
    """
    nom = "Sans nom"
    unite = "1d"
    marches = "tous"
    debut = "2014-01-01"
    fin = "2026-11-01"
    commission = 0.0  # en fraction du notionnel, par côté

    def preparer(self, d):
        pass

    # --- ordres
    def acheter(self, taille=None, risque=None, stop=None, objectif=None, prix_stop=None, prix_limite=None,
                info=None):
        return Ordre("acheter", taille, risque, stop, objectif, prix_stop, prix_limite, info)

    def vendre(self, taille=None, risque=None, stop=None, objectif=None, prix_stop=None, prix_limite=None,
               info=None):
        return Ordre("vendre", taille, risque, stop, objectif, prix_stop, prix_limite, info)

    def reduire(self, part=0.5, stop=None):
        """Ferme une partie de la position (0.5 = moitié) à l'ouverture suivante ; peut déplacer le stop."""
        return Ordre("reduire", taille=part, stop=stop)

    def fermer(self, motif=None):
        return Ordre("fermer", info={"motif": motif} if motif else None)

    def modifier(self, stop=None, objectif=None):
        return Ordre("modifier", stop=stop, objectif=objectif)


@dataclass
class Resultat:
    marche: str
    t: np.ndarray
    jour: np.ndarray
    pnl: np.ndarray
    expo: np.ndarray
    frais: np.ndarray
    trades: list = field(default_factory=list)
    ordres: list = field(default_factory=list)
    strategie: object = None


def _vide(x):
    return x is None or (isinstance(x, float) and np.isnan(x))


def simuler(classe, d, marche="?"):
    """Lance une stratégie (classe) sur les bougies d d'un marché."""
    s = classe()
    d = d.copy().reset_index(drop=True)
    s.preparer(d)
    s.d = d
    s.c = Colonnes(d)
    s.marche = marche
    cible = None
    if hasattr(s, "position_cible"):
        cible = pd.Series(s.position_cible(d), index=d.index).fillna(0).to_numpy(dtype=float)

    o, h, l, c = (d[k].to_numpy(dtype=float) for k in ["open", "high", "low", "close"])
    hs = d["demi_spread"].to_numpy(dtype=float) + s.commission
    # Glissement optionnel (colonne 'glissement', fraction du prix) : payé sur les ordres au marché, les ordres
    # stop et les sorties hors objectif ; PAS sur les entrées limite ni les sorties à l'objectif.
    gl = d["glissement"].to_numpy(dtype=float) if "glissement" in d else np.zeros(len(d))
    t = d["t"].to_numpy()
    n = len(d)
    pnl, frais, expo = np.zeros(n), np.zeros(n), np.zeros(n)
    trades, journal = [], []
    s.trades = trades  # la stratégie peut lire les trades clôturés (coupe-circuits)
    pos, attente = None, None

    def ajouter(i, montant):
        pnl[i] += montant
        pos.pnl_total += montant

    def payer(i, montant):
        ajouter(i, -montant)
        frais[i] += montant

    def sortir(i, px, motif):
        nonlocal pos
        # MFE/MAE : extrêmes atteints pendant le trade, jusqu'au prix de sortie (pas au-delà dans la bougie de sortie)
        pos.plus_haut, pos.plus_bas = max(pos.plus_haut, px), min(pos.plus_bas, px)
        ajouter(i, pos.sens * pos.taille * (px - pos.ref) / pos.prix_entree)
        payer(i, pos.taille * (hs[i] + (0.0 if motif == "objectif" else gl[i])))
        tr = {"marche": marche, "entree": t[pos.i_entree], "sortie": t[i], "sens": pos.sens,
              "prix_entree": pos.prix_entree, "prix_sortie": px, "taille": pos.taille_initiale,
              "pnl": pos.pnl_total, "bougies": i - pos.i_entree, "motif": motif, "stop_final": pos.stop,
              "stop_initial": pos.stop_initial, "objectif_initial": pos.objectif_initial,
              "plus_haut": pos.plus_haut, "plus_bas": pos.plus_bas, "partielle": pos.reduite}
        if pos.info:
            tr.update(pos.info)
        trades.append(tr)
        pos = None

    for i in range(n):
        # 1) exécution de l'ordre décidé à la clôture précédente
        if attente is not None:
            od = attente
            attente = None
            champs = (od.taille, od.risque, od.stop, od.objectif, od.prix_stop, od.prix_limite)
            if any(x is not None and not np.isfinite(x) for x in champs):
                od = Ordre("rien")  # valeur manquante (NaN) dans l'ordre : rejeté
            if od.type == "fermer":
                if pos is not None:
                    sortir(i, o[i], (od.info or {}).get("motif", "signal"))
            elif od.type == "reduire":
                if pos is not None and not _vide(od.taille):
                    part = float(np.clip(od.taille, 0, 1))
                    q = pos.taille * part
                    ajouter(i, pos.sens * q * (o[i] - pos.ref) / pos.prix_entree)
                    ajouter(i, pos.sens * (pos.taille - q) * (o[i] - pos.ref) / pos.prix_entree)
                    pos.ref = o[i]
                    payer(i, q * (hs[i] + gl[i]))
                    pos.taille -= q
                    pos.reduite = True
                    if not _vide(od.stop):
                        pos.stop = od.stop
                    if pos.taille <= 1e-12:
                        pos.taille = 0.0
                        sortir(i, o[i], "partielle")
            elif od.type == "modifier":
                if pos is not None:
                    if not _vide(od.stop):
                        pos.stop = od.stop
                    if not _vide(od.objectif):
                        pos.objectif = od.objectif
            elif od.type in ("acheter", "vendre"):
                sens = 1 if od.type == "acheter" else -1
                if pos is not None and pos.sens != sens:
                    sortir(i, o[i], "retournement")
                if pos is None:
                    px = None
                    limite = False
                    if not _vide(od.prix_stop):
                        if sens == 1 and h[i] >= od.prix_stop:
                            px = max(o[i], od.prix_stop)
                        elif sens == -1 and l[i] <= od.prix_stop:
                            px = min(o[i], od.prix_stop)
                    elif not _vide(od.prix_limite):
                        limite = True
                        if sens == 1 and l[i] <= od.prix_limite:
                            px = min(o[i], od.prix_limite)
                        elif sens == -1 and h[i] >= od.prix_limite:
                            px = max(o[i], od.prix_limite)
                    else:
                        px = o[i]
                    if px is not None and not _vide(od.stop) and sens * (px - od.stop) <= 0:
                        px = None  # stop du mauvais côté du prix d'exécution (gap) : ordre rejeté
                    if px is not None:
                        if not _vide(od.risque):
                            if _vide(od.stop):
                                raise ValueError("risque= demande un stop")
                            taille = od.risque / (abs(px - od.stop) / px)
                        else:
                            taille = 1.0 if _vide(od.taille) else float(od.taille)
                        taille = float(np.clip(taille, 0, LEVIER_MAX))
                        if taille > 0:
                            f = taille * (hs[i] + (0.0 if limite else gl[i]))
                            pos = Position(sens, px, taille, i, None if _vide(od.stop) else od.stop,
                                           None if _vide(od.objectif) else od.objectif, ref=px,
                                           frais_entree=f, plus_haut=px, plus_bas=px,
                                           info=dict(od.info) if od.info else None, taille_initiale=taille,
                                           stop_initial=None if _vide(od.stop) else od.stop,
                                           objectif_initial=None if _vide(od.objectif) else od.objectif)
                            payer(i, f)

        # 2) stop / objectif pendant la bougie
        if pos is not None:
            ouv = o[i] if pos.i_entree < i else pos.prix_entree
            if pos.sens == 1:
                if pos.stop is not None and l[i] <= pos.stop:
                    sortir(i, min(ouv, pos.stop), "stop")
                elif pos.objectif is not None and h[i] >= pos.objectif:
                    sortir(i, max(ouv, pos.objectif), "objectif")
            else:
                if pos.stop is not None and h[i] >= pos.stop:
                    sortir(i, max(ouv, pos.stop), "stop")
                elif pos.objectif is not None and l[i] <= pos.objectif:
                    sortir(i, min(ouv, pos.objectif), "objectif")

        # 3) valorisation à la clôture
        if pos is not None:
            ajouter(i, pos.sens * pos.taille * (c[i] - pos.ref) / pos.prix_entree)
            pos.ref = c[i]
            pos.plus_haut = max(pos.plus_haut, h[i])
            pos.plus_bas = min(pos.plus_bas, l[i])
            pos.bougies = i - pos.i_entree
            expo[i] = pos.sens * pos.taille

        # 4) décision à la clôture. Sur la dernière bougie, l'ordre est noté (utile au contrôle
        #    anti-triche) mais jamais exécuté.
        if True:
            if cible is not None:
                v = cible[i]
                sens_v = int(np.sign(v))
                actuel = 0 if pos is None else pos.sens
                if sens_v != actuel:
                    od = s.fermer() if sens_v == 0 else (
                        s.acheter(taille=abs(v)) if sens_v == 1 else s.vendre(taille=abs(v)))
                else:
                    od = None
            else:
                od = s.bougie(i, pos)
            if od is not None:
                if not isinstance(od, Ordre):
                    raise TypeError(f"bougie() doit renvoyer un Ordre ou None, pas {type(od)}")
                journal.append((i,) + od.cle())
                attente = od

    if pos is not None:
        sortir(n - 1, c[n - 1], "fin des données")
    return Resultat(marche, t, d["jour"].to_numpy(), pnl, expo, frais, trades, journal, s)


def verifier_futur(classe, d, n_coupures=12, graine=0):
    """Anti-triche : relance la stratégie sur des données coupées juste après la bougie k-1.
    Les ordres décidés jusqu'à k-1 inclus doivent être IDENTIQUES à ceux du test complet.
    Coupures choisies surtout juste après des bougies où un ordre a été passé (là où une triche
    d'une seule bougie se voit). Retourne (ok, message)."""
    complet = simuler(classe, d).ordres
    n = len(d)
    rng = np.random.default_rng(graine)
    avec_ordre = sorted({x[0] for x in complet if 50 < x[0] < n - 2})
    ks = []
    if avec_ordre:
        ks += [i + 1 for i in rng.choice(avec_ordre, min(len(avec_ordre), n_coupures * 2 // 3), replace=False)]
    ks += list(rng.integers(n // 5, n - 2, n_coupures - len(ks)))
    for k in sorted(set(int(k) for k in ks)):
        try:
            coupe = simuler(classe, d.iloc[:k]).ordres
        except Exception as e:
            return False, (f"La stratégie plante quand les données s'arrêtent au {d.t.iloc[k - 1]} "
                           f"({type(e).__name__}) : elle lit probablement des bougies futures.")
        a = [x for x in complet if x[0] < k]
        b = [x for x in coupe if x[0] < k]
        if a != b:
            diff = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
            ref = a[diff] if diff < len(a) else b[diff]
            return False, (f"Les ordres changent quand on retire le futur (bougie du {d.t.iloc[ref[0]]}). "
                           "La stratégie regarde l'avenir.")
    return True, f"Aucun ordre ne dépend du futur ({len(set(ks))} coupures testées)."


def acheter_et_garder(d, marche="?"):
    """Référence : 1x long en permanence, frais d'entrée une fois."""
    c = d.close.to_numpy(dtype=float)
    r = np.zeros(len(c))
    r[1:] = c[1:] / c[:-1] - 1
    r[0] -= d.demi_spread.iloc[0]
    return pd.Series(r, index=pd.Index(d.jour.to_numpy())).groupby(level=0).sum()
