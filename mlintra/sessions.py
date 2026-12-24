"""Sessions à l'heure locale (Tokyo 09-16, Londres 08-14, New York 09-16), converties en UTC."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

UTC = ZoneInfo("UTC")
NY = ZoneInfo("America/New_York")
SESSIONS = {
    "Asie": (ZoneInfo("Asia/Tokyo"), 9, 16),
    "Europe": (ZoneInfo("Europe/London"), 8, 14),
    "US": (NY, 9, 16),
}
ORDRE = ["Asie", "Europe", "US"]


def bornes(nom: str, jour: date) -> tuple[pd.Timestamp, pd.Timestamp]:
    tz, h0, h1 = SESSIONS[nom]
    d = datetime.combine(jour, time(h0), tz).astimezone(UTC)
    f = datetime.combine(jour, time(h1), tz).astimezone(UTC)
    return pd.Timestamp(d), pd.Timestamp(f)


def limite_sortie_secours(jour: date) -> pd.Timestamp:
    """15:00 New York le jour de la session (2 h avant le rollover de 17:00 New York)."""
    return pd.Timestamp(datetime.combine(jour, time(15), NY).astimezone(UTC))


def heure_ete_us(jour: date) -> int:
    return int(bool(datetime.combine(jour, time(12), NY).dst()))


def calendrier(debut: date, fin: date) -> pd.DataFrame:
    """Une ligne par (jour ouvré local, session). L'Asie du lundi est exclue."""
    lignes = []
    j = debut
    while j <= fin:
        if j.weekday() < 5:
            for nom in ORDRE:
                if nom == "Asie" and j.weekday() == 0:
                    continue
                d, f = bornes(nom, j)
                lignes.append({"jour": j, "session": nom, "debut": d, "fin": f, "ete_us": heure_ete_us(j),
                               "limite_secours": limite_sortie_secours(j)})
        j += timedelta(days=1)
    return pd.DataFrame(lignes)
