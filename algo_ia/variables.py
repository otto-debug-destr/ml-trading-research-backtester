"""Variables (features) et cible. Règle d'or : la ligne du jour t n'utilise que des données <= t.
La cible, elle, regarde le futur (t+1 -> t+2) : elle ne sert QU'À l'entraînement et au score."""
import numpy as np
import pandas as pd

VARIABLES = [
    "r1", "r5", "r20", "r60", "r120", "r250", "vol20", "vol60", "ratio_vol",
    "ecart_ma20", "ecart_ma100", "pos_bougie", "amplitude", "jour_semaine",
    "vix", "vix_d5", "dgs10_d20", "pente", "credit", "dollar_r20",
    "spx_r5", "spx_r20", "code_marche",
]


def variables_marche(d):
    """d : un seul marché, trié par date."""
    d = d.copy()
    lr = np.log(d.close).diff()
    vol20 = lr.rolling(20).std()
    vol60 = lr.rolling(60).std()
    for n in [1, 5, 20, 60, 120, 250]:
        d[f"r{n}"] = np.log(d.close / d.close.shift(n)) / (vol20 * np.sqrt(n))
    d["vol20"] = vol20 * np.sqrt(252)
    d["vol60"] = vol60 * np.sqrt(252)
    d["ratio_vol"] = vol20 / vol60
    d["ecart_ma20"] = np.log(d.close / d.close.rolling(20).mean()) / vol20
    d["ecart_ma100"] = np.log(d.close / d.close.rolling(100).mean()) / vol20
    rng = (d.high - d.low).replace(0, np.nan)
    d["pos_bougie"] = (d.close - d.low) / rng
    d["amplitude"] = np.log(d.high / d.low) / vol20
    d["jour_semaine"] = d.Date.dt.day_of_week
    # Exécution : on entre à l'ouverture de t+1, on sort à l'ouverture de t+2.
    d["rend_pos"] = d.open.shift(-2) / d.open.shift(-1) - 1
    d["spread_exec"] = d.spread_bps.shift(-1)  # spread du jour où l'on traite
    d["vol_jour"] = vol20  # pour la taille de position (connue en t)
    d["r250_brut"] = np.log(d.close / d.close.shift(250))
    return d


def construire(panel, macro, codes=None, panel_spx=None):
    """Retourne la table complète (une ligne = un marché un jour t).
    panel_spx : panel contenant le S&P 500 (par défaut, le panel lui-même)."""
    t = pd.concat([variables_marche(g) for _, g in panel.groupby("marche")], ignore_index=True)
    ref = panel if panel_spx is None else panel_spx

    # Macro connue en t (déjà décalée d'un jour ouvré dans charger_macro).
    m = macro.copy()
    m_feat = pd.DataFrame(index=m.index)
    m_feat["vix"] = m.VIXCLS
    m_feat["vix_d5"] = m.VIXCLS - m.VIXCLS.shift(5)
    m_feat["dgs10_d20"] = m.DGS10 - m.DGS10.shift(20)
    m_feat["pente"] = m.T10Y2Y
    m_feat["credit"] = m.BAA10Y
    m_feat["dollar_r20"] = np.log(m.DTWEXBGS / m.DTWEXBGS.shift(20))
    m_feat = m_feat.reset_index().rename(columns={m_feat.index.name or "index": "Date"})
    m_feat = m_feat.sort_values("Date")

    # S&P 500 du jour t (clôture connue au moment du signal).
    spx = ref[ref.marche == "S&P 500"][["Date", "close"]].sort_values("Date").copy()
    spx["spx_r5"] = np.log(spx.close / spx.close.shift(5))
    spx["spx_r20"] = np.log(spx.close / spx.close.shift(20))
    spx = spx[["Date", "spx_r5", "spx_r20"]]
    if spx.empty:
        raise ValueError("Le S&P 500 est nécessaire pour les variables croisées.")

    t = t.sort_values("Date")
    t = pd.merge_asof(t, m_feat, on="Date", direction="backward")
    t = pd.merge_asof(t, spx, on="Date", direction="backward")
    if codes is None:
        codes = {m: i for i, m in enumerate(sorted(t.marche.unique()))}
    t["code_marche"] = t.marche.map(codes).fillna(-1).astype(int)
    t["cible"] = (t.rend_pos > 0).astype(float)
    t.loc[t.rend_pos.isna(), "cible"] = np.nan
    return t.sort_values(["marche", "Date"]).reset_index(drop=True), codes
