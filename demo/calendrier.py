"""Calendrier de SE_A en démo (protocole or-intraday-1.1) : heures 19:00 New York / 07:30 Londres, jour de trading,
jours fériés, heure du serveur broker. Bibliothèque standard (zoneinfo) + holidays, sans pandas ni bt/.

Mêmes règles que le backtest :
- jour de trading (gold/formules.jour_trading) : à partir de 17:00 heure de New York, on est dans le jour SUIVANT ;
- instants (gold/base.Commun.instant) : hhmm (heure locale) dans le jour de trading J = [17:00 NY la veille, 17:00 NY J) ;
- fériés (gold/base.jours_feries) : holidays.US (jours « observed » inclus) + lendemain de Thanksgiving + 24/12.
  Un test compare les deux listes sur 2019-2027.
- heure serveur du broker = UTC + (décalage de New York + 7 h) : UTC+2 en hiver US, UTC+3 en été US, donc minuit
  serveur = 17:00 New York = rollover.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import holidays

NY = ZoneInfo("America/New_York")
LDN = ZoneInfo("Europe/London")
UTC = timezone.utc

ENTREE = (NY, "19:00")          # protocole 1.1, SE_A : entrée
SORTIE = (LDN, "07:30")         # protocole 1.1, SE_A : sortie
ROLLOVER = time(17, 0)          # heure de New York
FENETRE_ENTREE = timedelta(minutes=10)   # [19:00, 19:10) NY, sinon jour manqué
DECALAGE_SERVEUR_MOINS_NY = timedelta(hours=7)


def utc(dt: datetime) -> datetime:
    """datetime conscient en UTC (refuse un datetime naïf : ambiguïté interdite)."""
    if dt.tzinfo is None:
        raise ValueError("datetime naïf refusé : préciser le fuseau")
    return dt.astimezone(UTC)


def depuis_ts(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def jour_trading(t: datetime) -> date:
    """Jour de trading de l'instant t : la journée qui commence au rollover de 17:00 heure de New York."""
    loc = utc(t).astimezone(NY)
    return loc.date() + timedelta(days=1 if loc.time() >= ROLLOVER else 0)


def _local(jour: date, tz: ZoneInfo, hh: int, mm: int) -> datetime:
    # fold=1 = l'instant en heure d'HIVER si l'heure est ambiguë (comme ambiguous=False de pandas dans gold/base) ;
    # 19:00 NY, 07:30 Londres et 17:00 NY ne tombent jamais dans un changement d'heure (02:00 NY / 01:00 Londres).
    return datetime(jour.year, jour.month, jour.day, hh, mm, tzinfo=tz, fold=1).astimezone(UTC)


def instant(jour: date, tz: ZoneInfo, hhmm: str) -> datetime:
    """Instant UTC de hhmm (heure locale tz) DANS le jour de trading `jour` = [17:00 NY la veille, 17:00 NY jour).
    Même construction que gold/base.Commun.instant."""
    h, m = map(int, hhmm.split(":"))
    debut = _local(jour - timedelta(days=1), NY, 17, 0)
    fin = _local(jour, NY, 17, 0)
    for j in (jour, jour - timedelta(days=1)):
        c = _local(j, tz, h, m)
        if debut <= c < fin:
            return c
    raise ValueError(f"{hhmm} {tz} hors du jour de trading {jour}")


def entree_utc(jour: date) -> datetime:
    """19:00 New York dans le jour de trading `jour` (c'est-à-dire la VEILLE au soir, heure de New York)."""
    return instant(jour, *ENTREE)


def sortie_utc(jour: date) -> datetime:
    """07:30 Londres dans le jour de trading `jour`."""
    return instant(jour, *SORTIE)


def jours_feries(annees) -> set:
    """Copie conforme de gold/base.jours_feries (sans pandas) : holidays.US « observed » inclus, lendemain de
    Thanksgiving, 24 décembre."""
    annees = list(annees)
    h = holidays.US(years=annees)
    out = set(h.keys())
    out |= {k + timedelta(days=1) for k, v in h.items() if "Thanksgiving" in v}
    out |= {date(a, 12, 24) for a in annees}
    return out


def est_ferie(jour: date) -> bool:
    return jour in jours_feries(range(jour.year - 1, jour.year + 2))


def est_semaine(jour: date) -> bool:
    """Jour de trading du lundi au vendredi (l'entrée du dimanche 19:00 NY compte pour le lundi)."""
    return jour.weekday() < 5


def ecart_serveur(t: datetime) -> timedelta:
    """Écart attendu heure serveur − UTC à l'instant t : décalage de New York + 7 h (UTC+2 hiver, UTC+3 été US)."""
    return utc(t).astimezone(NY).utcoffset() + DECALAGE_SERVEUR_MOINS_NY


def serveur_vers_utc(ts_serveur: float) -> datetime:
    """Horodatage du serveur MT5 (secondes « heure serveur » comme si c'était UTC) -> datetime UTC.
    Seule heure ambiguë : celle qui se répète au retour à l'heure d'hiver US (dimanche 01:00-02:00 NY, marché
    fermé) ; on prend alors le premier instant."""
    s = depuis_ts(ts_serveur)
    for h in (3, 2):
        t = s - timedelta(hours=h)
        if ecart_serveur(t) == timedelta(hours=h):
            return t
    return s - ecart_serveur(s - timedelta(hours=2))      # heure sautée au passage à l'heure d'été (impossible)


def utc_vers_serveur(t: datetime) -> float:
    return (utc(t) + ecart_serveur(t)).timestamp()


def iso(t: datetime | None) -> str:
    return "" if t is None else utc(t).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
