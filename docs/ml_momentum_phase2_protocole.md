# Protocole « momentum phase 2 » — figé le 28/11/2026, AVANT tout résultat

Garde-fous : toute la recherche se fait sur le dev (entrées 2006-2016) ; chaque essai est compté dans le Deflated Sharpe ;
la zone B (2017-2021) n'est jouée qu'UNE fois, pour UN candidat ; zone C idem ; zone D interdite sans accord écrit.
Code : `mlintra/ml_momentum2.py`. Empreinte : `docs/ml_momentum_phase2_protocole.sha256`.

## 1. Coûts v2 (mesure, pas un essai) — remplacent le forfait de portage 3 %/an de la phase 1
Swaps broker lus en lecture seule le 28/11/2026 (`resultats/ml_momentum/swaps_broker_2026-11-28.json`), convertis en %/an
du notionnel. Décomposition : portage symétrique c = (long − court)/2 ; marge par côté = −(long + court)/2.
Historique : swap(t) = sens × portage(t) − marge mesurée, au prorata des jours calendaires.
- Portage(t) en change = taux court de la devise de base − taux de la devise de cotation (EUR : ECBDFR ; USD : DFF ;
  JPY et AUD : taux au jour le jour OCDE mensuels FRED IRSTCI01JPM156N / IRSTCI01AUM156N, utilisables 2 mois après le mois).
- Or, argent : portage = −DFF. Indices : portage = −taux de la devise (DFF ; ECBDFR pour le DAX ; JPY pour le Nikkei),
  dividendes ignorés (prudent pour les achats). Brent : portage historique inconnu → 0.
- Spread et commission : inchangés (v1.5).

## 2. Essais (tous évalués sur dev, comptés : N = 70 + 3 + 12 = 85)
- **R0 (référence)** : momentum 12 mois mensuel, coûts v2.
- **R1** : vote de 3 horizons (signes 1, 3, 12 mois ; sens = majorité). Pas de paramètre libre.
- **R2** : R0 seulement si le portage dans le sens du trade est ≥ 0 (« tendance + portage », Koijen et al. 2018).
- **ML** : méta-étiquetage de R0 (pipeline v1.5, 4 modèles × 3 seuils) avec variables phase 1 + **COT** + **portage**.
  COT (CFTC « legacy », futures) : positions nettes non commerciales / open interest, en écart-type sur 156 semaines
  passées, et leur variation sur 4 semaines, × sens ; commerciaux idem. Disponible le mardi du rapport + 6 jours.
  Correspondance : EUR 099741, JPY 097741 (signe inversé pour USDJPY), AUD 232741, or 088691, argent 084691,
  WTI 067651 (pour le Brent), S&P 13874A, Nasdaq 209742, Nikkei 240741 ; DAX sans COT (manquant).
  Portage : portage annuel × sens / sigma annuel.

## 3. Choix et confirmation
- Critère de dev pour R0/R1/R2 : Sharpe net 2009-2016 (même période que la marche en avant ML).
  Pour le ML : règles de la zone A v1.5 (marche en avant + CPCV, diagnostics), comparé à R0.
- **Candidat retenu** = meilleur Sharpe de dev parmi R1, R2 et le ML (s'il passe sa zone A), à condition de battre R0
  d'au moins 0,10 en dev. Sinon : aucun candidat, fin de la phase 2.
- **Zone B (une fois)** : le candidat passe si, sur 2017-2021 : Sharpe net > 0 ; Sharpe ≥ Sharpe(R0) + 0,10 ;
  Sharpe coûts ×2 > 0 ; t ≥ 2 rapporté ; Deflated Sharpe (N = 85) rapporté. Zone C (une fois) si B passe : Sharpe > 0.
- Réserve : le momentum 12 mois a déjà servi de comparateur sur 2012-2026 ; B et C ne sont « neufs » que pour
  l'AMÉLIORATION (R1, R2 ou le filtre ML), pas pour R0.
