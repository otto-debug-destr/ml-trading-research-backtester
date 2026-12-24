"""Usage : python -m mlintra.repetition [n_arbres]. Répétition générale des zones A et B sur P&L SYNTHÉTIQUE
(aucun P&L réel calculé). Sorties dans resultats/ml_intraday/repetition/, jamais dans le dossier des vraies zones."""

import json, sys, time
from pathlib import Path
import numpy as np, pandas as pd
from mlintra import zones as Z, protocole as P

RACINE = Path(__file__).resolve().parents[1]
Z.SORTIE = RACINE / "resultats" / "ml_intraday" / "repetition"; Z.SORTIE.mkdir(parents=True, exist_ok=True)
for f in Z.SORTIE.glob("*.json"): f.unlink()
vrai = P.charger
P.charger = lambda verifier=True: {**vrai(verifier), "couts": {**vrai(verifier)["couts"], "figes": True}}
(Z.SORTIE / "porte0.json").write_text(json.dumps({"continuer": True}))

t = pd.read_parquet(RACINE / "resultats" / "ml_intraday" / "trades_base.parquet")
rng = np.random.default_rng(11)
# cible synthétique faiblement liée à une vraie variable, P&L synthétique cohérent avec la cible
signal = t["v_r_session_prec"].fillna(0).clip(-3, 3).to_numpy()
proba = 1 / (1 + np.exp(-0.15 * signal))
t["cible"] = (rng.random(len(t)) < proba).astype(int)
dist = 1 - np.exp(-t["sigma"].to_numpy())
t["pnl_net_frac"] = np.where(t["cible"] == 1, 1, -1) * dist * rng.uniform(0.2, 1.0, len(t))
t["pnl_brut_frac"] = t["pnl_net_frac"]
t["cout_spread_frac"] = 0.0; t["cout_commission_frac"] = 0.0
t = t[pd.to_datetime(t["jour"]) < "2022-01-01"].reset_index(drop=True)

N = int(sys.argv[1]) if len(sys.argv) > 1 else 30
t0 = time.time()
a = Z.zone_A(t, n_arbres=N)
print(f"zone A : {time.time()-t0:.0f} s ; passe={a['passe']} choix={a.get('choix')}")
print(json.dumps(a.get("diagnostics", {}), indent=1, default=float))
print("barre B :", json.dumps(a.get("barre_zone_B", {}), default=float))
if a["passe"]:
    t1 = time.time()
    b = Z.zone_B(t, n_arbres=N)
    print(f"zone B : {time.time()-t1:.0f} s ; passe={b['passe']} sharpe={b['sharpe']:.2f}")
    print(json.dumps(b["criteres"], indent=1, default=float))
    try:
        Z.zone_B(t, n_arbres=N); print("ERREUR : zone B rejouée")
    except Z.GardeFou as e:
        print("verrou zone B OK :", e)
