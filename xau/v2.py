"""Correctif v2 (12/11/2026), traduit en fonctions pures sur tableaux numpy.
Chaque fonction reprend la logique du correctif ; les écarts éventuels sont signalés « ÉCART ».
Zone = (bas, haut, poids)."""
import numpy as np

CFG = dict(
    swing_left=3, swing_right=3, swing_keep=10,
    round_step=10.0, round_n=4,
    impulse_k=1.5, impulse_keep=8, fenetre_m15=200,
    merge_tol_min=3.0, merge_tol_atr=0.3, zone_min_weight=3,
    retest_break_body_atr=0.6, retest_break_dist_atr=0.15,
    retest_return_min=1, retest_return_max=16,
    retest_touch_pad_atr=0.3, retest_wick_ratio=0.40, retest_allow_m15_rejection=True,
    sweep_zone_min_weight=4, sweep_depth_min_atr=0.25, sweep_depth_max_atr=1.2, sweep_hold_m5=2,
    comp_bars=6, comp_range_atr=2.0,
    rr_min=1.3, rr_max=3.0, tp_fallback_rr=2.0, sweep_rr_min=1.5,
    sl_pad_atr=0.5, sl_max_atr=2.0, entry_max_dist_atr=0.8, impulse_against_atr=1.5,
    session_start=9 * 60, session_end=17 * 60, lunch_no_sweep=(11 * 60 + 30, 13 * 60),
    vwap_band_atr=0.15, spread_max_atr=0.08,
)


def fusionner(niveaux, tol):
    zones = []
    for p, w in sorted(niveaux):
        if zones and p - zones[-1][1] <= tol:
            lo, hi, ww = zones[-1]
            zones[-1] = (lo, max(hi, p), ww + w)
        else:
            zones.append((p, p, w))
    return zones


def niveaux_ronds(prix, pas, n):
    base = np.floor(prix / pas) * pas
    return [base + k * pas for k in range(-n, n + 1)]


def prochaine_zone(zones, sens, depuis, pad):
    if sens == 1:
        c = [z for z in zones if z[0] > depuis + pad]
        return (min(c, key=lambda z: z[0])[0] - pad) if c else None
    c = [z for z in zones if z[1] < depuis - pad]
    return (max(c, key=lambda z: z[1])[1] + pad) if c else None


def cible(zones, sens, entree, sl, atr):
    """TP = prochaine zone si 1,3 <= RR <= 3 ; zone au-delà de 3 R -> repli à 2 R ; sinon pas de trade."""
    risque = abs(entree - sl)
    if risque <= 0:
        return None
    tp = prochaine_zone(zones, sens, entree, 0.3 * atr)
    if tp is not None:
        rr = abs(tp - entree) / risque
        if CFG["rr_min"] <= rr <= CFG["rr_max"]:
            return tp
        if rr > CFG["rr_max"]:
            return entree + CFG["tp_fallback_rr"] * risque * sens
    return None


def bougie_rejet(o, h, l, c, zone, sens, ratio):
    lo, hi = zone[0], zone[1]
    rng = h - l
    if rng <= 0:
        return False
    if sens == -1:
        return c < lo and c < o and (h - max(o, c)) / rng >= ratio and h >= lo
    return c > hi and c > o and (min(o, c) - l) / rng >= ratio and l <= hi


def session_autorise(minute_utc, jour_semaine, setup):
    if jour_semaine >= 5:
        return False
    if not (CFG["session_start"] <= minute_utc < CFG["session_end"]):
        return False
    a, b = CFG["lunch_no_sweep"]
    if setup == "sweep" and a <= minute_utc < b:
        return False
    return True


def tendance_autorise(sens, prix, vwap, atr):
    """VWAP seul ; bande neutre de ±0,15 ATR : aucun trade."""
    if not np.isfinite(vwap) or abs(prix - vwap) < CFG["vwap_band_atr"] * atr:
        return False
    return prix > vwap if sens == 1 else prix < vwap


def sweep(sw, conf, closes_m5, zone, atr):
    """sw, conf : (open, high, low, close) des 2 dernières M15 clôturées. closes_m5 : dernières clôtures M5.
    Retourne (sens, entree, sl) ou None. Même structure if/elif que le correctif."""
    lo, hi, w = zone
    if w < CFG["sweep_zone_min_weight"]:
        return None
    dmin, dmax = CFG["sweep_depth_min_atr"] * atr, CFG["sweep_depth_max_atr"] * atr
    n = CFG["sweep_hold_m5"]
    if dmin <= lo - sw[2] <= dmax and sw[3] >= lo:
        if conf[3] <= sw[1]:
            return None
        if not (np.asarray(closes_m5[-n:]) > lo).all():
            return None
        return 1, float(conf[3]), sw[2] - CFG["sl_pad_atr"] * atr
    elif dmin <= sw[1] - hi <= dmax and sw[3] <= hi:
        if conf[3] >= sw[2]:
            return None
        if not (np.asarray(closes_m5[-n:]) < hi).all():
            return None
        return -1, float(conf[3]), sw[1] + CFG["sl_pad_atr"] * atr
    return None


def filtres(sens, entree, sl, tp, zone, atr, spread, corps_3_m15, minute, jour_semaine, setup):
    """all_pass du correctif. corps_3_m15 : (close - open) des 3 dernières M15. Retourne dict de booléens."""
    f = {}
    f["spread"] = spread <= CFG["spread_max_atr"] * atr
    if zone is not None:
        dist = (entree - zone[1]) if sens == 1 else (zone[0] - entree)
        f["distance"] = dist <= CFG["entry_max_dist_atr"] * atr
    rr = abs(tp - entree) / abs(entree - sl)
    f["rr_cap"] = rr <= CFG["rr_max"]
    corps = np.asarray(corps_3_m15)
    contre = (corps < -CFG["impulse_against_atr"] * atr).any() if sens == 1 else \
        (corps > CFG["impulse_against_atr"] * atr).any()
    f["no_impulse_against"] = not contre
    f["session"] = session_autorise(minute, jour_semaine, setup)
    return f


def zones_v2(m15_o, m15_h, m15_l, m15_c, A, date_utc, pdh, pdl, asie_h, asie_b):
    """Zones à la clôture de chaque M15 j (liste par j). Fenêtre = 200 dernières M15 clôturées (feed du correctif).
    Swings : une bougie n'est swing que si ses 3 suivantes sont clôturées."""
    n = len(m15_c)
    L, R = CFG["swing_left"], CFG["swing_right"]
    corps = np.abs(m15_c - m15_o)
    est_sh = np.zeros(n, bool)
    est_sl = np.zeros(n, bool)
    for k in range(L, n - R):
        est_sh[k] = m15_h[k] == m15_h[k - L:k + R + 1].max()
        est_sl[k] = m15_l[k] == m15_l[k - L:k + R + 1].min()
    out = [None] * n
    debut_jour = 0
    for j in range(n):
        if j > 0 and date_utc[j] != date_utc[j - 1]:
            debut_jour = j
        a = A[j]
        if not np.isfinite(a) or not np.isfinite(pdh[j]):
            continue
        w0 = max(0, j - CFG["fenetre_m15"] + 1)
        raw = [(pdh[j], 3), (pdl[j], 3)]
        if np.isfinite(asie_h[j]):
            raw += [(asie_h[j], 2), (asie_b[j], 2)]
        sw = []
        for k in range(w0 + L, j - R + 1):     # confirmé : k + R <= j
            if est_sh[k]:
                sw.append(m15_h[k])
            if est_sl[k]:
                sw.append(m15_l[k])
        raw += [(p, 1) for p in sw[-CFG["swing_keep"]:]]
        raw += [(r, 2) for r in niveaux_ronds(m15_c[j], CFG["round_step"], CFG["round_n"])]
        idx = np.where(corps[w0:j + 1] >= CFG["impulse_k"] * a)[0] + w0
        raw += [(m15_o[i], 2) for i in idx[-CFG["impulse_keep"]:]]
        tol = max(CFG["merge_tol_min"], CFG["merge_tol_atr"] * a)
        zs = fusionner(raw, tol)
        hh, ll = m15_h[debut_jour:j + 1], m15_l[debut_jour:j + 1]
        garde = []
        for z in zs:
            touches = int(((ll <= z[1]) & (hh >= z[0])).sum())
            if z[2] - (1 if touches > 3 else 0) >= CFG["zone_min_weight"]:
                garde.append(z)
        out[j] = garde
    return out
