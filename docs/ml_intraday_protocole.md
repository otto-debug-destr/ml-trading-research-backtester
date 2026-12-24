# Protocole ML intraday : cassure de la 1re heure + filtre par ensemble de classifieurs

**Version 1.3, 25/11/2026. Protocole figé après 4 révisions.**

- **Fichier qui fait foi :** `docs/ml_intraday_protocole.json`
- **sha256 :** `125c933ad7e10124fa7609b492093e4805c6f76f00cc3254975aa91da2065ca9 (gelé v1.4, 26/11/2026)`

### Ce qui a changé en v1.2 et v1.3 (révisions 2 à 4)

- **Arrêt « PBO > 0,20 » remplacé.** Nos 12 essais reposent sur le même signal, donc la PBO aurait été proche de 0,5 même avec un vrai avantage. On s'arrête désormais si le modèle choisi **perd dans plus de 20 % des combinaisons**. La PBO reste affichée pour info.
- **Deflated Sharpe :** un plancher de variance est déclaré d'avance, pour que la barre ne soit pas trop facile.
- **Commission sur l'or :** 0,03 $/oz par côté, confirmée par un trade en démo.
- **Spreads broker :** relevés en lecture seule sur la démo pendant 10 jours ouvrés. Le coût retenu est le plus élevé des deux (Dukascopy ou broker). Il est figé avant la porte 0.
- **Calibration du CPCV :** un seul bloc continu (les 20 % les plus récents) avec 30 jours d'écart.
- **Écart entre entraînement et validation :** défini par une validation croisée purgée.
- **Modèle « toujours la moyenne » :** il prend le taux de réussite de l'année Y−1.
- **Conversion en dollars :** taille convertie au prix d'entrée.
- **Sortie de secours :** au plus tard à 15:00 New York, 2 h avant le rollover, en été comme en hiver.

---

## 1. Ce que la révision quant a changé (v1.0 → v1.1)

### Bloquants corrigés

| Problème | Correction |
|---|---|
| L'examen final était entraîné jusqu'en 2026 puis noté sur 2013-2026. Le modèle avait donc **déjà vu les mêmes périodes**, via des marchés liés (EURUSD ↔ GBPUSD) | Chaque année Y des marchés scellés est notée par le modèle qui s'arrête à Y−2. Le modèle connaît la **classe d'actifs** du marché, pas son nom (les marchés scellés lui sont inconnus) |
| Porte 0 ambiguë et trop facile | Le ML porte **toujours sur les 10 marchés × 3 sessions**. Le t-stat tient compte du fait que les trades d'un même jour bougent ensemble. La clause « brut, t ≥ 2 » devient « brut > coût moyen, t ≥ 2 » |

### Majeurs corrigés

| Problème | Correction |
|---|---|
| Ces données ont déjà été beaucoup regardées : l'or depuis 2019, le ML journalier sur les mêmes marchés en 2012-2026 | C'est écrit noir sur blanc : **B et C ne sont pas des données vierges.** Le seul vrai test propre est l'**examen final D**. L'or est toujours affiché à part depuis 2019-06 |
| « Sharpe ≥ 0,5 » ne servait à rien : sur 5 ans, t ≥ 2 exige déjà un Sharpe d'environ 0,9. Et la barre du Deflated Sharpe n'était pas définie | Le critère inutile est retiré. Les données du calcul du Deflated Sharpe sont fixées. La barre chiffrée est **publiée après le dev et avant la confirmation** |
| Les sessions en heure UTC fixe ne suivaient pas l'heure d'été : en hiver, la « session US » démarrait avant l'ouverture de Wall Street | Sessions **à l'heure locale** : Tokyo 09-16, Londres 08-14, New York 09-16. CPI et NFP tombent toujours juste avant la session US |
| Décalage d'1 jour sur les données macro : trop court pour les taux (publiés le lendemain à 16 h à New York) et le pétrole (publié une fois par semaine) | Un décalage **par série** : VIX 2 jours, taux 3 jours, pétrole 8 jours (v1.4 : +1 jour après la vérification ALFRED). Contrôle sur 50 dates avec l'historique de publication réel (ALFRED). L'indice dollar hebdomadaire est retiré |
| Commissions oubliées | Ajoutées : change 0,3 bp par côté, or 0,03 $/oz (mesuré). Les hypothèses sont vérifiées sur la fiche broker **avant** le dev |
| Les indices sont quasi absents du dev (données à partir de 2012-2014) | Le choix en dev est publié **avec et sans** les indices. Nouveau critère en zone B : **Sharpe des indices ≥ 0** |

### Mineurs corrigés (pour que deux personnes codent la même chose)

- **Prix qui saute l'objectif :** sortie au prix d'ouverture.
- **Spread :** compté une seule fois.
- **σ :** calculé en rendements log.
- **Barrières :** testées dès la bougie d'entrée.
- **Bougie de sortie manquante :** une règle est prévue.
- **Poids :** 1 ÷ (nombre de trades à la même date-session). Les tirages se font par blocs de date-session, codés à la main.
- **Valeurs manquantes :** une seule politique pour les 4 modèles.
- **Variables d'époque retirées :** S&P 500 et Brent comme variables transversales. Ils n'existent qu'à partir de 2011-2012, donc le modèle s'en servirait pour reconnaître la période.
- **Embargo CPCV :** 30 jours ouvrés.
- **Probabilités :** bornées à [0,01 ; 0,99]. Le désaccord est défini comme max − min des 3 membres.
- **Plafond de levier :** appliqué **seulement à l'entrée**. Les résultats sont aussi publiés en R, sans plafond.
- **Devises :** P&L converti en USD.
- **Filtre au hasard :** tirages stratifiés par marché × session × année.
- **FOMC d'urgence :** exclus.
- **Entraînement :** jusqu'à Y−2, puis calibration sur Y−1, ce qui laisse plus de données les premières années.

### Tes 3 objectifs, ajoutés

| Objectif | Comment |
|---|---|
| **Zéro fuite** | 8 tests automatiques, dont un **canari**, une **séparation stricte** et les **décalages macro** (détail en section 9) |
| **Pas de sur-apprentissage** | **PBO** > 0,20 → stop. **Écart entraînement-validation** > 0,10 d'AUC → stop. Pire chemin CPCV < 0 → stop |
| **Pas de sous-apprentissage** | Le modèle doit faire **mieux que « toujours prédire la moyenne »** (perte logarithmique), sinon stop. Forêts vs logistique publié. Courbe d'apprentissage publiée |

Ces diagnostics **peuvent arrêter le projet mais ne servent jamais à régler le modèle.** Sinon ils deviendraient eux-mêmes une source de sur-apprentissage.

**Les tests anti-fuite (section 9) :**
1. Décaler le futur ne change aucune variable.
2. Chaque donnée macro est disponible avant l'entrée.
3. Des cibles mélangées donnent un Sharpe ≈ 0.
4. **Canari :** la réponse glissée exprès dans les variables doit être détectée.
5. Aucune date-session à la fois en entraînement et en validation.
6. Aucune statistique calculée sur la période de validation.
7. Purge et embargo du CPCV vérifiés.
8. Contrôle anti-triche du moteur.

---

## 2. À savoir avant de lancer

- **La barre est haute.** Sur 5 ans, t ≥ 2 demande un Sharpe d'environ 0,9. Avec le Deflated Sharpe sur 44 essais, il faudra probablement plus de 1. **Un échec est le résultat le plus probable.** C'est voulu : si ça passe, ce ne sera pas un coup de chance.
- **Le seul test vraiment propre est l'examen final** (marchés scellés et démo), parce que les autres données ont déjà été regardées.

---

## 3. Résumé du protocole (le détail est dans le JSON)

- **Marchés :** 10, chacun à partir de sa première date. Trades à partir de 2006 (il faut 252 jours d'historique).
- **Sessions à l'heure locale :** Tokyo 09-16, Londres 08-14, New York 09-16. Pas de swap.
- **Règle de base :**
  - zone = 1re bougie de la session ;
  - signal = une bougie clôture au-dessus ou au-dessous ;
  - entrée à l'ouverture suivante ;
  - 1 seul trade par session et par marché.
- **Cible :** objectif +1σ, stop −1σ, sortie à la fin de la session. L'IA prédit si le trade gagne après tous les coûts.
- **Coûts :** spread réel, commission, glissement sur les stops (plus fort les jours d'annonce).
- **Variables :**
  - le marché lui-même ;
  - l'or ; le VIX ;
  - le calendrier, avec la classe d'actifs ;
  - les annonces FOMC, CPI et NFP ;
  - la macro décalée série par série ;
  - le dollar en temps réel.
- **Modèles :** logistique, forêt aléatoire, Extra Trees et LightGBM, plus un vote souple calibré. Tous les réglages sont fixés. 12 essais. Deflated Sharpe sur N = 44.
- **Zones :**

  | Zone | Période | Méthode | Passages |
  |---|---|---|---|
  | A, dev | 2006-2016 | Marche en avant (2009-2016) + CPCV | Libre, dans la grille |
  | B, confirmation | 2017-2021 | Même méthode, réglages gelés | 1 |
  | C, test | 2022 → 04/2026 | Même méthode | 1 |
  | D, examen | Marchés scellés + démo | Modèle gelé | 1, avec accord écrit |

- **Porte 0 :** la règle seule doit montrer quelque chose (15 sous-ensembles, t regroupé par date). Sinon stop avant le ML.
- **Critères de la zone B, tous obligatoires :**
  1. t ≥ 2.
  2. Au moins **+0,2** de Sharpe de plus que la règle seule.
  3. Bat ≥ 95 % des tirages du filtre au hasard.
  4. Bat l'achat-conservation.
  5. ≥ 4 années positives sur 5.
  6. Sharpe > 0 avec les coûts × 2.
  7. Sharpe des indices ≥ 0.
  8. Deflated Sharpe ≥ 0,95.

---

## Ce que tu dois faire

Avant la zone A, il reste deux vérifications : les commissions broker et les dates de publication macro.
