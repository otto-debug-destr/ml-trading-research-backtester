"""Étape 3 : contexte économique aligné sur les dates de DISPONIBILITÉ, dollar en temps réel, or, annonces.

Règle : une valeur observée à la date t n'est utilisable qu'à partir de 00:00 UTC du jour ouvré t + décalage
(décalages par série, protocole v1.3). Chaque trade garde la plus récente date de disponibilité utilisée
(colonne `dispo_max`) et un test vérifie qu'elle est < heure d'entrée.
"""
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .donnees import charger_marche
from .table import table_sessions

DONNEES = Path.home() / "projets" / "algo-donnees"
NY = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")

DECALAGES = {"VIXCLS": 2, "DGS10": 3, "T10Y2Y": 3, "T10YIE": 3, "BAA10Y": 3, "DFF": 3, "ECBDFR": 2, "DCOILWTICO": 8}  # v1.4 : +1 j
DOSSIER_SERIE = {"DFF": "taux", "ECBDFR": "taux"}


# ------------------------------------------------------------------ annonces
def _dates(fichiers) -> list[str]:
    out = []
    for f in fichiers:
        lignes = [l.strip() for l in open(f) if l.strip() and not l.startswith("#")]
        out += [l for l in lignes[1:]]
    return sorted(set(out))


def annonces() -> pd.DataFrame:
    """Une ligne par annonce : type, heure UTC (CPI/NFP 08:30 New York ; FOMC 14:00 New York)."""
    cpi = _dates([DONNEES / "news" / "cpi_dates_2005_2011.csv", DONNEES / "news" / "cpi_dates.csv"])
    nfp = _dates([DONNEES / "news" / "nfp_dates_2005_2011.csv", DONNEES / "news" / "nfp_dates.csv"])
    fomc = _dates([DONNEES / "fomc" / "fomc_programmees_2005_2011.csv", DONNEES / "fomc" / "fomc_programmees.csv"])
    lignes = []
    for typ, dates, h, m in (("CPI", cpi, 8, 30), ("NFP", nfp, 8, 30), ("FOMC", fomc, 14, 0)):
        for d in dates:
            j = datetime.strptime(d, "%Y-%m-%d").date()
            lignes.append({"type": typ, "jour": j,
                           "t": pd.Timestamp(datetime.combine(j, time(h, m), NY).astimezone(UTC)).as_unit("ns")})
    return pd.DataFrame(lignes).sort_values("t").reset_index(drop=True)


def bougies_annonce(a: pd.DataFrame) -> set:
    """Bougies d'1 h qui contiennent une annonce (pour le glissement de stop à 2 spreads)."""
    return set(a["t"].dt.floor("h"))


def variables_annonces(trades: pd.DataFrame, a: pd.DataFrame, cal_debut: pd.Series, cal_fin: pd.Series) -> pd.DataFrame:
    """Annonce dans l'heure qui précède la session / pendant la session / dans les 24 h après le début.
    Ces dates sont publiées des semaines à l'avance : aucune fuite."""
    t = np.sort(pd.DatetimeIndex(a["t"]).as_unit("ns").asi8)
    deb = pd.DatetimeIndex(cal_debut).as_unit("ns").asi8
    fin = pd.DatetimeIndex(cal_fin).as_unit("ns").asi8
    H = 3_600_000_000_000

    def compte(lo, hi):
        return np.searchsorted(t, hi, "left") - np.searchsorted(t, lo, "left")

    return pd.DataFrame({
        "v_annonce_avant": (compte(deb - H, deb) > 0).astype(int),
        "v_annonce_session": (compte(deb, fin) > 0).astype(int),
        "v_annonce_24h": (compte(deb, deb + 24 * H) > 0).astype(int),
    }, index=trades.index)


# ------------------------------------------------------------------ séries FRED
def _fred(nom: str) -> pd.Series:
    f = DONNEES / DOSSIER_SERIE.get(nom, "macro") / f"{nom}.csv"
    s = pd.read_csv(f)
    s.columns = ["date", "v"]
    s["v"] = pd.to_numeric(s["v"], errors="coerce")
    return s.dropna().set_index(pd.to_datetime(s.dropna()["date"]))["v"]


def _z_variation(s: pd.Series, k: int) -> pd.Series:
    d1 = s.diff()
    sd = d1.rolling(252, min_periods=120).std()
    return s.diff(k) / (sd * np.sqrt(k))


def _rang(s: pd.Series, n: int = 252) -> pd.Series:
    return s.rolling(n, min_periods=120).rank(pct=True)


def _signe_dernier_changement(s: pd.Series) -> pd.Series:
    d = np.sign(s.diff())
    return d.where(d != 0).ffill().fillna(0)


def macro_quotidienne() -> pd.DataFrame:
    """Variables macro à leur date d'OBSERVATION, calculées avec les observations ≤ t, puis datées à leur
    DISPONIBILITÉ (t + décalage en jours ouvrés, 00:00 UTC)."""
    sorties = []
    vix = _fred("VIXCLS")
    sorties.append(("VIXCLS", pd.DataFrame({"v_vix_rang": _rang(vix), "v_vix_var5": vix.pct_change(5)})))
    dgs10 = _fred("DGS10")
    sorties.append(("DGS10", pd.DataFrame({"v_taux10_z5": _z_variation(dgs10, 5), "v_taux10_z20": _z_variation(dgs10, 20)})))
    pente = _fred("T10Y2Y")
    sorties.append(("T10Y2Y", pd.DataFrame({"v_pente_signe": np.sign(pente), "v_pente_z20": _z_variation(pente, 20)})))
    bei = _fred("T10YIE")
    sorties.append(("T10YIE", pd.DataFrame({"v_inflation_attendue_z20": _z_variation(bei, 20)})))
    baa = _fred("BAA10Y")
    sorties.append(("BAA10Y", pd.DataFrame({"v_credit_rang": _rang(baa)})))
    dff = _fred("DFF")
    sorties.append(("DFF", pd.DataFrame({"v_fed": dff, "v_fed_sens": _signe_dernier_changement(dff)})))
    ecb = _fred("ECBDFR")
    sorties.append(("ECBDFR", pd.DataFrame({"v_bce": ecb, "v_bce_sens": _signe_dernier_changement(ecb)})))
    wti = _fred("DCOILWTICO")
    wti = wti[wti > 0]
    sorties.append(("DCOILWTICO", pd.DataFrame({"v_petrole_r20": np.log(wti).diff(20)})))
    tables = []
    for nom, df in sorties:
        dispo = (df.index + pd.offsets.BDay(DECALAGES[nom])).tz_localize("UTC").as_unit("ns")
        df = df.copy()
        df.index = dispo
        df[f"dispo_{nom}"] = dispo
        tables.append(df.sort_index())
    return tables


def cpi_publie() -> pd.DataFrame:
    """Inflation CPI (non désaisonnalisée) sur 1 an et sa variation sur 3 mois, datées à la PUBLICATION + 1 h."""
    cpi = _fred("CPIAUCNS")
    a = annonces()
    pub = a[a["type"] == "CPI"].copy()
    # mois de référence = mois précédant la publication
    pub["ref"] = (pd.to_datetime(pub["jour"]).dt.to_period("M") - 1).dt.to_timestamp()
    yoy = np.log(cpi).diff(12)
    v = pd.DataFrame({"v_inflation_1an": yoy, "v_inflation_var3m": yoy.diff(3)})
    m = pub.merge(v, left_on="ref", right_index=True, how="inner")
    m["dispo"] = m["t"] + pd.Timedelta(hours=1)
    out = m.set_index("dispo")[["v_inflation_1an", "v_inflation_var3m"]].sort_index()
    out["dispo_CPI"] = out.index
    return out


def joindre_asof(trades: pd.DataFrame, table: pd.DataFrame, cle: str = "t_entree") -> pd.DataFrame:
    """Dernière valeur DISPONIBLE au plus tard à l'heure d'entrée (strictement avant)."""
    g = trades[[cle]].reset_index().sort_values(cle)
    tab = table.copy()
    tab.index.name = "_dispo"
    tab = tab.reset_index().sort_values("_dispo")
    m = pd.merge_asof(g, tab, left_on=cle, right_on="_dispo", direction="backward", allow_exact_matches=False)
    return m.set_index("index").drop(columns=[cle, "_dispo"]).sort_index()


# ------------------------------------------------------------------ dollar en temps réel
POIDS = {"EUR": -0.576 / 0.712, "JPY": 0.136 / 0.712}


def dollar_horaire() -> dict:
    """Indice dollar reconstruit (EURUSD + USDJPY, pondérations DXY renormalisées), en log, prix milieu de clôture.
    Trois versions : complet, sans EURUSD (pour trader EURUSD), sans USDJPY (pour trader USDJPY)."""
    eur = np.log(charger_marche("eurusd-h1")["mc"])
    jpy = np.log(charger_marche("usdjpy-h1")["mc"])
    x = pd.concat({"eur": eur, "jpy": jpy}, axis=1).dropna()
    return {"complet": POIDS["EUR"] * x["eur"] + POIDS["JPY"] * x["jpy"],
            "sans_EURUSD": x["jpy"],
            "sans_USDJPY": -x["eur"]}


def variables_dollar(serie: pd.Series) -> pd.DataFrame:
    """Calculées à la CLÔTURE de chaque bougie avec les bougies passées. z = rendement / (écart-type horaire × √h)."""
    r = serie.diff()
    sd = r.rolling("120D", min_periods=500).std()
    j = serie.resample("1D").last().dropna()
    # le rang journalier d'un jour n'est connu qu'à sa fin : on décale d'un jour
    rang = j.rolling(252, min_periods=120).rank(pct=True).shift(1).reindex(serie.index, method="ffill")
    haut = serie.rolling("20D", min_periods=50).max()
    bas = serie.rolling("20D", min_periods=50).min()
    return pd.DataFrame({
        "v_usd_z1h": r / sd, "v_usd_z4h": serie.diff(4) / (sd * 2), "v_usd_z1j": serie.diff(24) / (sd * np.sqrt(24)),
        "v_usd_z5j": serie.diff(120) / (sd * np.sqrt(120)),
        "v_usd_pos20j": (serie - bas) / (haut - bas),
        "v_usd_ecart60j": (serie - serie.rolling("60D", min_periods=150).mean()) / serie.rolling("60D", min_periods=150).std(),
        "v_usd_rang1an": rang,
    }, index=serie.index)


# ------------------------------------------------------------------ or : session précédente
def or_session_precedente() -> pd.DataFrame:
    """Rendement de la dernière session d'or TERMINÉE, en sigma de l'or, daté à la fin de cette session."""
    cal = table_sessions(charger_marche("xauusd-h1"))
    c = cal[cal["valide_sigma"] & cal["sigma"].notna()].copy()
    c["v_or_session_prec"] = c["r_session"] / c["sigma"]
    out = c.set_index(pd.DatetimeIndex(c["fin"]).as_unit("ns"))[["v_or_session_prec"]].sort_index()
    out["dispo_or"] = out.index
    return out


# ------------------------------------------------------------------ assemblage
def ajouter_contexte(trades: pd.DataFrame) -> pd.DataFrame:
    t = trades.copy()
    t["t_entree"] = pd.to_datetime(t["t_entree"]).dt.as_unit("ns")
    t["t_signal"] = pd.to_datetime(t["t_signal"]).dt.as_unit("ns")
    a = annonces()
    # bornes de la session de chaque trade
    from .sessions import bornes
    bs = [bornes(s, j) for s, j in zip(t["session"], t["jour"])]
    deb = pd.Series([b[0] for b in bs], index=t.index).dt.as_unit("ns")
    fin = pd.Series([b[1] for b in bs], index=t.index).dt.as_unit("ns")
    t = t.join(variables_annonces(t, a, deb, fin))

    blocs = macro_quotidienne() + [cpi_publie(), or_session_precedente()]
    for tab in blocs:
        t = t.join(joindre_asof(t, tab))
    # l'or n'a pas de « session précédente de l'or » pertinente pour lui-même : on garde quand même (connue, passée)

    # dollar : valeur à la CLÔTURE de la bougie de signal (= heure d'entrée) → jointure sur t_signal, exacte permise
    usd = dollar_horaire()
    for version, masque in (("complet", ~t["marche"].isin(["EURUSD", "USDJPY"])),
                            ("sans_EURUSD", t["marche"] == "EURUSD"), ("sans_USDJPY", t["marche"] == "USDJPY")):
        v = variables_dollar(usd[version])
        v.index = v.index.as_unit("ns")
        sous = t.loc[masque, ["t_signal"]].reset_index().sort_values("t_signal")
        m = pd.merge_asof(sous, v.reset_index().rename(columns={"t": "_t_usd"}).sort_values("_t_usd"),
                          left_on="t_signal", right_on="_t_usd", direction="backward")
        m = m.set_index("index").drop(columns=["t_signal"])
        for c in m.columns:
            t.loc[m.index, c] = m[c]
    t["dispo_usd"] = t.pop("_t_usd") + pd.Timedelta(hours=1)        # clôture de la bougie utilisée
    dispo_cols = [c for c in t.columns if c.startswith("dispo_")]
    t["dispo_max"] = t[dispo_cols].max(axis=1)
    return t
