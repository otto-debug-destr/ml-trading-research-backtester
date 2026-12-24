# Protocole « phase 3 : stratégies documentées » — figé le 28/11/2026, AVANT tout résultat

Suite des phases précédentes (28/11). Code : `mlintra/strategies_phase3.py`.
Cadre identique à la phase 2 : 10 marchés Dukascopy, trades mensuels (entrée/sortie aux clôtures de fin de mois),
coûts v2 (spread + commission v1.5 + swap = sens × portage historique − marge broker mesurée), taille au risque
(sigma EWMA, 0,25 % par trade, plafond de levier 5× à l'entrée). Aucun paramètre choisi après coup : valeurs des papiers.

## Essais (N cumulé = 85 + 4 = 89)
- **S1 momentum transversal** (Asness, Moskowitz, Pedersen 2013) : chaque fin de mois, classement des marchés disponibles
  par rendement 12−1 mois en écarts-types ; achat du tiers supérieur, vente du tiers inférieur (arrondi à l'entier).
- **S2 portage du change** (Lustig-Verdelhan ; Koijen et al. 2018) : EURUSD, USDJPY, AUDUSD ; sens = signe du portage
  (différentiel de taux connu à l'entrée) ; aucune position si |portage| < 0,25 %/an (bruit de taux nuls).
- **S3 tendance multi-vitesses** (Baltas & Kosowski 2013, croisements de moyennes exponentielles) : signal = moyenne de
  signe(EMA8 − EMA24), signe(EMA16 − EMA48), signe(EMA32 − EMA96) sur les clôtures journalières ; sens = signe,
  taille = |moyenne| (1/3 ou 1).
- **S4 tendance + portage combinés** (Koijen et al. 2018, §6) : sens = signe(z_tendance + z_portage), où
  z_tendance = rendement 12 mois en écarts-types et z_portage = portage annuel / sigma annuel ; tous les marchés
  (portage des matières premières et indices = − taux, Brent = 0).

## Choix et confirmation
- Dev = Sharpe net 2009-2016 (comme phases 1-2). Candidat = meilleur des 4 **si** Sharpe dev ≥ 0,40 ; sinon fin.
- Zone B (2017-2021, une fois) : Sharpe net > 0,30 et Sharpe coûts ×2 > 0 ; t et Deflated Sharpe (N = 89) rapportés.
- Zone C (2022-04/2026, une fois, si B passe) : Sharpe net > 0.
- Réserve : ces familles sont connues ; leur succès passé dans la littérature est la raison du choix, pas une garantie.
