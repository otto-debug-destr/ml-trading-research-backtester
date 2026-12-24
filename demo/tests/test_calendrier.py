"""Calendrier : 19:00 New York / 07:30 Londres (hiver, été, semaines de décalage), jour de trading, fériés identiques
à gold/base.jours_feries sur 2019-2027, heure du serveur broker."""
from datetime import date, datetime, timedelta, timezone

import pytest

import calendrier as K

U = timezone.utc


def d(s):
    return datetime.fromisoformat(s).replace(tzinfo=U)


# ------------------------------------------------------------------ test obligatoire n° 2
@pytest.mark.parametrize("jour, entree, sortie, cas", [
    ("2026-11-24", "2026-11-24 00:00", "2026-11-24 07:30", "hiver (EST / GMT) — 1er trade visé"),
    ("2026-01-15", "2026-01-15 00:00", "2026-01-15 07:30", "hiver"),
    ("2026-07-15", "2026-07-14 23:00", "2026-07-15 06:30", "été (EDT / BST)"),
    ("2026-03-09", "2026-03-08 23:00", "2026-03-09 07:30", "nuit du passage à l'heure d'été US (8 mars)"),
    ("2026-03-10", "2026-03-09 23:00", "2026-03-10 07:30", "décalage de mars : NY en été, Londres en hiver"),
    ("2026-03-27", "2026-03-26 23:00", "2026-03-27 07:30", "décalage de mars, dernier jour"),
    ("2026-03-30", "2026-03-29 23:00", "2026-03-30 06:30", "nuit du passage à l'heure d'été UK (29 mars)"),
    ("2026-10-26", "2026-10-25 23:00", "2026-10-26 07:30", "nuit du retour à l'heure d'hiver UK (25 oct.)"),
    ("2026-10-28", "2026-10-27 23:00", "2026-10-28 07:30", "décalage d'octobre : NY en été, Londres en hiver"),
    ("2026-11-02", "2026-11-02 00:00", "2026-11-02 07:30", "nuit du retour à l'heure d'hiver US (1er nov.)"),
    ("2025-03-11", "2025-03-10 23:00", "2025-03-11 07:30", "décalage de mars 2025"),
    ("2025-10-29", "2025-10-28 23:00", "2025-10-29 07:30", "décalage d'octobre 2025"),
])
def test_19h_new_york_et_7h30_londres(jour, entree, sortie, cas):
    j = date.fromisoformat(jour)
    assert K.entree_utc(j) == d(entree), cas
    assert K.sortie_utc(j) == d(sortie), cas
    assert K.entree_utc(j).astimezone(K.NY).strftime("%H:%M") == "19:00"
    assert K.sortie_utc(j).astimezone(K.LDN).strftime("%H:%M") == "07:30"
    # l'entrée de 19:00 NY appartient bien au jour de trading j, et la sortie aussi (pas de traversée du rollover)
    assert K.jour_trading(K.entree_utc(j)) == j and K.jour_trading(K.sortie_utc(j)) == j


def test_jour_trading_rollover_17h_ny():
    assert K.jour_trading(d("2026-11-23 21:59")) == date(2026, 11, 23)     # 16:59 NY
    assert K.jour_trading(d("2026-11-23 22:00")) == date(2026, 11, 24)     # 17:00 NY
    assert K.jour_trading(d("2026-07-14 20:59")) == date(2026, 7, 14)      # 16:59 EDT
    assert K.jour_trading(d("2026-07-14 21:00")) == date(2026, 7, 15)      # 17:00 EDT
    with pytest.raises(ValueError):
        K.jour_trading(datetime(2026, 11, 23, 22, 0))                      # naïf refusé


def test_jour_trading_identique_gold_formules():
    pd = pytest.importorskip("pandas")
    F = pytest.importorskip("gold.formules")
    t = pd.Series(pd.date_range("2019-01-01", "2027-12-31", freq="137min"))
    ref = F.jour_trading(t)
    for x, r in zip(t.iloc[::7], ref.iloc[::7]):
        assert K.jour_trading(x.to_pydatetime().replace(tzinfo=U)) == r.date()


def test_jours_feries_identiques_gold_base_2019_2027():
    B = pytest.importorskip("gold.base")
    annees = range(2019, 2028)
    assert K.jours_feries(annees) == B.jours_feries(annees)
    # et année par année, comme Commun les appelle (année − 1 .. année + 1)
    for a in annees:
        assert K.jours_feries(range(a - 1, a + 2)) == B.jours_feries(range(a - 1, a + 2))


def test_feries_novembre_decembre_2026():
    assert K.est_ferie(date(2026, 11, 26))          # Thanksgiving
    assert K.est_ferie(date(2026, 11, 27))          # lendemain
    assert not K.est_ferie(date(2026, 11, 24)) and not K.est_ferie(date(2026, 11, 25))
    assert K.est_ferie(date(2026, 12, 24)) and K.est_ferie(date(2026, 12, 25))
    assert K.est_ferie(date(2027, 1, 1))


def test_ecart_serveur_et_conversions():
    assert K.ecart_serveur(d("2026-11-23 08:15")) == timedelta(hours=2)    # relevé du 23/11/2026 : +7199 s
    assert K.ecart_serveur(d("2026-07-15 08:00")) == timedelta(hours=3)
    assert K.ecart_serveur(d("2026-03-10 08:00")) == timedelta(hours=3)    # suit New York, pas Londres
    for s in ["2026-11-24 00:00", "2026-07-14 23:00", "2026-03-08 06:59", "2026-03-08 07:01",
              "2026-11-01 05:59", "2026-11-01 07:01"]:
        t = d(s)
        assert K.serveur_vers_utc(K.utc_vers_serveur(t)) == t
    # minuit serveur = 17:00 New York (rollover) en hiver et en été
    for s in ["2026-11-24 00:00", "2026-07-15 00:00"]:
        t = K.serveur_vers_utc(d(s).timestamp())
        assert t.astimezone(K.NY).strftime("%H:%M") == "17:00"
