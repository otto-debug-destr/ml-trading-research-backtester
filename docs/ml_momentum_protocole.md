# Protocole « ML momentum mensuel » — figé le 28/11/2026, AVANT tout résultat

Empreinte sha256 de ce fichier : `docs/ml_momentum_protocole.sha256`. Code : `mlintra/ml_momentum.py`.
Pipeline ML, modèles, seuils, zones, critères, contrôles anti-fuite = ceux du protocole ML intraday v1.5, sauf écarts listés ici.

## 1. Règle primaire (Moskowitz, Ooi, Pedersen 2012, *JFE*)
- 10 marchés Dukascopy (bougies 1 h bid/ask agrégées en jours), dernier jour de bourse de chaque mois.
- **Sens** = signe du rendement milieu sur 12 mois (clôture fin de mois M / clôture fin de mois M−12).
- **Entrée** à la clôture de la dernière bougie active du mois M (achat ask, vente bid) ; **sortie** à la clôture de la
  dernière bougie active du mois M+1. Un trade = un marché × un mois. Aucune heure, aucun paramètre optimisé.
- **Sigma** (taille seulement) : EWMA des rendements journaliers milieu passés (demi-vie 42 j ≈ centre de masse 60 j de MOP),
  min 120 jours, × √21 (horizon 1 mois).

## 2. Coûts
- Spread : vrai bid/ask Dukascopy × multiplicateur v1.5 (DAX 1,094, Nikkei 2,453) ; commission par côté v1.5.
- **Portage** (swap/financement des positions de plusieurs jours) : forfait **3 %/an du notionnel**, toutes positions,
  au prorata des jours calendaires tenus. Compté dans `cout_commission_frac`, donc doublé par le test coûts ×2.
- Non modélisé : dividendes des indices (prix seuls), différentiel de taux exact en change.

## 3. Cible et variables
- Cible = 1 si P&L net du trade (spread + commission + portage) > 0.
- Variables connues à l'entrée : rendements 1, 3, 6, 12 et 12−1 mois en écarts-types ; ratio vol 1 mois / sigma ;
  distance au plus haut et au plus bas 12 mois ; part de mois haussiers sur 12 × sens ; spread médian 20 j ; mois de l'année ;
  contexte macro (décalages v1.4), CPI, or session précédente, dollar (version sans la paire tradée).
- Pas de variables d'annonce (fenêtre d'un mois : toujours vraies).

## 4. Zones et validation
- Dev = entrées 2006-2016 ; zone A = marche en avant 2009-2016 + CPCV (6 blocs, embargo 30 j ouvrés) ; B = 2017-2021 ;
  C = 2022-04/2026 ; D (marchés scellés) **interdite sans validation écrite**.
- Réserve connue : le momentum 12 mois a déjà servi de comparateur sur 2012-2026 → B et C ne sont hors échantillon que
  pour le FILTRE ML, pas pour la règle. Le chevauchement d'un mois entre la dernière cible d'entraînement et l'année de
  calibration n'atteint pas l'année de validation.
- **Porte 0** : 12 sous-ensembles (classe ×4, sens ×2, VIX tiers haut/reste, dollar 5 j hausse/baisse,
  2006-2010 / 2011-2016), Bonferroni 0,05/12, + clause brut − coût (t ≥ 2). Si elle échoue : zone A quand même,
  marquée « hors protocole » (diagnostic seulement) ; B et C restent verrouillées par la zone A.
- Deflated Sharpe : N = 58 + 12 = **70** essais. Achat-conservation = panier des 10 marchés à risque égal.
- Critères zones A, B, C : inchangés (v1.5).
