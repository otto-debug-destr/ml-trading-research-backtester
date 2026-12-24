"""Étape 2 : table des trades de la règle primaire (cassure de la 1re heure), cible triple barrière, variables du marché.

Une ligne = une cassure (marché, jour, session). Rien ici ne regarde après l'heure d'entrée, SAUF la cible
(résultat du trade), qui par construction est le futur. Les tests tests/test_mlintra_fuite.py le vérifient.
"""
from datetime import date

import numpy as np
import pandas as pd

from . import sessions as S
from .donnees import charger_marche

DEMI_VIE_SIGMA = 20
MIN_SESSIONS_SIGMA = 40
MIN_BOUGIES_ACTIVES = 4


def commission_par_cote(marche: str, classe: str, prix: float, protocole: dict) -> float:
    """Commission d'un côté, en unités de prix (hypothèses du protocole v1.3, remplacées avant la porte 0)."""
    if marche == "Or":
        return 0.03
    if classe == "change" or marche == "Argent":
        return 0.30e-4 * prix
    return 0.0


def _fin_de_mois(jours: pd.Series) -> pd.Series:
    j = pd.to_datetime(jours)
    dernier = j + pd.offsets.BMonthEnd(0)
    avant_dernier = dernier - pd.offsets.BDay(1)
    return ((j == dernier) | (j == avant_dernier)).astype(int)


def _sigma_par_type(sess: pd.DataFrame) -> pd.Series:
    """σ connu AVANT chaque session : EWMA (demi-vie 20) des r² des sessions PASSÉES valides du même type."""
    out = pd.Series(np.nan, index=sess.index)
    for nom, g in sess.groupby("session", sort=False):
        g = g.sort_values("debut")
        ok = g["valide_sigma"]
        r2 = (g["r_session"] ** 2).where(ok)
        hist = r2.dropna()
        ew = hist.ewm(halflife=DEMI_VIE_SIGMA).mean()
        n = pd.Series(np.arange(1, len(hist) + 1), index=hist.index)
        # valeur disponible pour la session SUIVANTE seulement
        ew = ew.reindex(g.index).ffill().shift(1)
        n = n.reindex(g.index).ffill().shift(1)
        out.loc[g.index] = np.sqrt(ew.where(n >= MIN_SESSIONS_SIGMA))
    return out


def _indicateurs_horaires(d: pd.DataFrame) -> pd.DataFrame:
    """Indicateurs calculés à la CLÔTURE de chaque bougie, avec les bougies passées et la bougie elle-même."""
    lr = np.log(d["mc"]).diff().where(d["active"])
    x = pd.DataFrame(index=d.index)
    x["r_1h"] = lr
    x["r_4h"] = lr.rolling("4h").sum()
    x["r_1j"] = lr.rolling("24h").sum()
    x["r_5j"] = lr.rolling("120h").sum()
    x["vol_24h"] = lr.rolling("24h", min_periods=6).std()
    x["vol_5j"] = lr.rolling("120h", min_periods=30).std()
    x["spread_bps_24h"] = (d["spread"] / d["mo"]).where(d["active"]).rolling("24h", min_periods=3).median() * 1e4
    x["haut_20j"] = d["mh"].where(d["active"]).rolling("20D", min_periods=50).max()
    x["bas_20j"] = d["ml"].where(d["active"]).rolling("20D", min_periods=50).min()
    x["mc"] = d["mc"]
    return x


def _simuler(sens, arr, e, fin_idx, prix_entree, sigma, glis_stop_mult):
    """Triple barrière de la bougie e (entrée à son ouverture) jusqu'à la dernière bougie de session fin_idx (incluse).
    Retourne (indice de sortie, prix de sortie, motif, ambigu) ou None si aucune barrière n'est touchée."""
    bo, bh, bl, ao, ah, al, spr = arr
    if sens > 0:
        obj, stop = prix_entree * np.exp(sigma), prix_entree * np.exp(-sigma)
        for j in range(e, fin_idx + 1):
            if j > e:
                if bo[j] <= stop:
                    return j, bo[j] - glis_stop_mult * spr[j], "stop_ouverture", 0
                if bo[j] >= obj:
                    return j, bo[j], "objectif_ouverture", 0
            ts, to = bl[j] <= stop, bh[j] >= obj
            if ts:
                return j, stop - glis_stop_mult * spr[j], "stop", int(to)
            if to:
                return j, obj, "objectif", 0
    else:
        obj, stop = prix_entree * np.exp(-sigma), prix_entree * np.exp(sigma)
        for j in range(e, fin_idx + 1):
            if j > e:
                if ao[j] >= stop:
                    return j, ao[j] + glis_stop_mult * spr[j], "stop_ouverture", 0
                if ao[j] <= obj:
                    return j, ao[j], "objectif_ouverture", 0
            ts, to = ah[j] >= stop, al[j] <= obj
            if ts:
                return j, stop + glis_stop_mult * spr[j], "stop", int(to)
            if to:
                return j, obj, "objectif", 0
    return None


def table_sessions(d: pd.DataFrame) -> pd.DataFrame:
    """Toutes les sessions d'un marché : bornes, indices de bougies, validité pour sigma, rendement, sigma (passé)."""
    idx = d.index
    t_ns = idx.asi8
    cal = S.calendrier(idx[0].date(), idx[-1].date())
    deb_i = np.searchsorted(t_ns, cal["debut"].map(lambda x: x.value).to_numpy(), "left")
    fin_i = np.searchsorted(t_ns, cal["fin"].map(lambda x: x.value).to_numpy(), "left")   # exclu
    cal["i0"], cal["i1"] = deb_i, fin_i
    act = d["active"].to_numpy()
    mo, mc = d["mo"].to_numpy(), d["mc"].to_numpy()
    premiere_ok = (deb_i < len(idx)) & (t_ns[np.minimum(deb_i, len(idx) - 1)] == cal["debut"].map(lambda x: x.value).to_numpy())
    cal["premiere_ok"] = premiere_ok
    n_act = np.array([act[a:b].sum() if b > a else 0 for a, b in zip(deb_i, fin_i)])
    cal["valide_sigma"] = premiere_ok & (n_act >= MIN_BOUGIES_ACTIVES)
    cal["r_session"] = np.where(cal["valide_sigma"],
                                np.log(mc[np.maximum(fin_i - 1, 0)] / mo[np.minimum(deb_i, len(idx) - 1)]), np.nan)
    lr_abs = np.abs(np.log(d["mc"]).diff().where(d["active"]).fillna(0).to_numpy())
    cal["chemin"] = [lr_abs[a:b].sum() if b > a else np.nan for a, b in zip(deb_i, fin_i)]
    cal = cal.sort_values("debut").reset_index(drop=True)
    cal["sigma"] = _sigma_par_type(cal).to_numpy()

    return cal


def construire_marche(marche: str, cfg: dict, protocole: dict, d: pd.DataFrame | None = None,
                      bougies_annonce: set | None = None) -> pd.DataFrame:
    """Toutes les cassures d'un marché, avec cible et variables du marché. `d` injectable pour les tests."""
    if d is None:
        d = charger_marche(cfg["fichier"])
    bougies_annonce = bougies_annonce or set()
    d = d.copy()
    d.index = d.index.as_unit("ns")
    # protocole v1.5 : spread du verdict = Dukascopy x max(1 ; rapport broker/Dukascopy), milieu inchangé
    k = float(((protocole or {}).get("couts", {}).get("multiplicateur_spread") or {}).get(marche, 1.0))
    if k != 1.0:
        for x in ("o", "h", "l", "c"):
            m_ = d[f"m{x}"]
            d[f"b{x}"] = m_ - k * (m_ - d[f"b{x}"])
            d[f"a{x}"] = m_ + k * (d[f"a{x}"] - m_)
        d["spread"] = d["spread"] * k
    # cotation croisée (ask < bid) → spread vide : on reprend le dernier spread connu (passé seulement)
    d["spread"] = d["spread"].ffill()
    classe = cfg["classe"]
    idx = d.index
    t_ns = idx.asi8
    cal = table_sessions(d)
    act = d["active"].to_numpy()
    mo, mc = d["mo"].to_numpy(), d["mc"].to_numpy()

    # session précédente (tout type), terminée avant le début de la session courante, valide
    prev_r, prev_eff, prev_close = [], [], []
    dern = None
    for row in cal.itertuples():
        prev_r.append(np.nan if dern is None else dern[0])
        prev_eff.append(np.nan if dern is None else dern[1])
        prev_close.append(np.nan if dern is None else dern[2])
        if row.valide_sigma:
            dern = (row.r_session, abs(row.r_session) / row.chemin if row.chemin > 0 else np.nan, mc[row.i1 - 1])
    cal["prev_r"], cal["prev_eff"], cal["prev_close"] = prev_r, prev_eff, prev_close

    ind = _indicateurs_horaires(d)
    indv = {c: ind[c].to_numpy() for c in ind.columns}
    arr = tuple(d[c].to_numpy() for c in ("bo", "bh", "bl", "ao", "ah", "al", "spread"))
    bo, bh, bl, ao, ah, al, spr = arr
    mh, ml = d["mh"].to_numpy(), d["ml"].to_numpy()
    lignes = []

    # --- 2. cassures
    for row in cal.itertuples():
        # décision avec l'information disponible : 1re bougie présente et active, sigma connu (passé)
        if not row.premiere_ok or not act[row.i0] or not np.isfinite(row.sigma):
            continue
        a, b = row.i0, row.i1
        haut, bas = mh[a], ml[a]
        sig_i, sens = None, 0
        for k in range(a + 1, b):
            if mc[k] > haut:
                sig_i, sens = k, 1
                break
            if mc[k] < bas:
                sig_i, sens = k, -1
                break
        # pas de signal, ou signal sur la dernière bougie de la session (critère d'horloge, pas de futur)
        if sig_i is None or t_ns[sig_i] + 3_600_000_000_000 >= row.fin.value or sig_i + 1 >= b:
            continue
        e = sig_i + 1
        sigma = float(row.sigma)
        prix_entree = ao[e] if sens > 0 else bo[e]
        res = _simuler(sens, arr, e, b - 1, prix_entree, sigma, 0.5)
        if res is not None:
            j, prix_sortie, motif, ambigu = res
            if motif.startswith("stop") and idx[j] in bougies_annonce:
                prix_sortie += (-1.5 if sens > 0 else 1.5) * (spr[j] if np.isfinite(spr[j]) else spr[e])  # 2 spreads au total sur une annonce
        else:
            ambigu = 0
            if b < len(idx) and t_ns[b] == row.fin.value:
                j, motif = b, "temps"
            elif b < len(idx) and t_ns[b] <= row.limite_secours.value:
                j, motif = b, "temps_secours"
            else:
                j, motif = b - 1, "temps_cloture"
            if motif == "temps_cloture":
                prix_sortie = bc_or_ac(d, j, sens)
            else:
                prix_sortie = bo[j] if sens > 0 else ao[j]
        pnl_px = (prix_sortie - prix_entree) * sens
        # coût du spread par rapport au milieu : demi-spread à l'entrée + demi-spread à la sortie
        demi_spr = 0.5 * (spr[e] + (spr[j] if np.isfinite(spr[j]) else spr[e]))
        comm = 2 * commission_par_cote(marche, classe, prix_entree, protocole)
        pnl_net = pnl_px / prix_entree - comm / prix_entree
        mc_s = indv["mc"][sig_i]
        lignes.append({
            "marche": marche, "classe": classe, "jour": row.jour, "session": row.session, "ete_us": row.ete_us,
            "t_signal": idx[sig_i], "t_entree": idx[e], "t_sortie": idx[j], "sens": sens,
            "prix_entree": prix_entree, "prix_sortie": prix_sortie, "sigma": sigma, "motif_sortie": motif,
            "ambigu": ambigu, "pnl_brut_frac": (pnl_px + demi_spr) / prix_entree,
            "cout_spread_frac": demi_spr / prix_entree, "cout_commission_frac": comm / prix_entree,
            "pnl_net_frac": pnl_net, "cible": int(pnl_net > 0),
            # --- variables (connues à la clôture de la bougie de signal = heure d'entrée)
            "v_largeur_zone": np.log(haut / bas) / sigma,
            "v_rang_signal": sig_i - a,
            "v_ecart_ouverture": np.log(mo[a] / row.prev_close) / sigma if np.isfinite(row.prev_close) else np.nan,
            "v_r_1h": indv["r_1h"][sig_i] / sigma, "v_r_4h": indv["r_4h"][sig_i] / sigma,
            "v_r_session_prec": row.prev_r / sigma, "v_r_1j": indv["r_1j"][sig_i] / sigma,
            "v_r_5j": indv["r_5j"][sig_i] / sigma,
            "v_vol_24h": indv["vol_24h"][sig_i] / sigma, "v_vol_5j": indv["vol_5j"][sig_i] / sigma,
            "v_ratio_vol": indv["vol_24h"][sig_i] / indv["vol_5j"][sig_i] if indv["vol_5j"][sig_i] > 0 else np.nan,
            "v_efficacite_prec": row.prev_eff,
            "v_spread_bps_24h": indv["spread_bps_24h"][sig_i],
            "v_dist_haut_20j": np.log(mc_s / indv["haut_20j"][sig_i]) / sigma,
            "v_dist_bas_20j": np.log(mc_s / indv["bas_20j"][sig_i]) / sigma,
        })
    t = pd.DataFrame(lignes)
    if len(t):
        t["v_jour_semaine"] = pd.to_datetime(t["jour"]).dt.weekday
        t["v_fin_de_mois"] = _fin_de_mois(t["jour"]).to_numpy()
    return t


def bc_or_ac(d: pd.DataFrame, j: int, sens: int) -> float:
    return float(d["bc"].iat[j] if sens > 0 else d["ac"].iat[j])
