# Algo de trading avec IA — conception et pré-enregistrement

Rédigé le 12/11/2026, **avant** tout lancement. Ces règles ne changent plus une fois les
résultats vus. Toute modification après coup = nouvel essai, compté comme tel.

## But

Savoir si un modèle d'apprentissage automatique (l'« IA ») gagne de l'argent **après frais**
sur des marchés liquides, en trading journalier, mieux que des règles simples.
Pas d'argent réel. Si le verdict est positif : 3 mois en papier (paper trading) avant toute décision.

## Ce que ce n'est pas

- Pas un bot branché sur un courtier.
- Pas de réglage des paramètres en regardant les résultats.
- Pas de « on retire les années qui vont mal ».

## Données (déjà présentes dans `~/projets/algo-donnees`)

- `panel/journalier.parquet` : 10 marchés (EUR/USD, USD/JPY, AUD/USD, Or, Argent, Brent,
  S&P 500, Nasdaq 100, DAX, Nikkei), 2005 → 30/10/2026, OHLC + spread réel (bps).
- Macro FRED journalière, **décalée d'un jour ouvré** (publiée le lendemain) :
  VIX, taux 10 ans US, pente 10 ans-2 ans, spread crédit BAA, dollar large.
  Les séries mensuelles (CPI, chômage) sont exclues : leurs dates FRED ne sont pas les dates
  de publication, risque de voir le futur.
- **Marchés scellés** (`scelle/`) : GBP/USD, USD/CAD, USD/CHF, NZD/USD, ASX 200, CAC 40, FTSE 100.
  Jamais ouverts avant le test final. Utilisés **une seule fois**, code gelé.

## Timing (pour ne jamais voir le futur)

- Signal calculé à la clôture du jour t, avec uniquement des données ≤ t.
- Position prise à l'ouverture de t+1, tenue jusqu'à l'ouverture de t+2.
- Rendement d'une position = Open(t+2) / Open(t+1) − 1.

## L'IA

- LightGBM (arbres de décision boostés), un seul modèle pour les 10 marchés (marché = variable catégorielle).
- Cible : le rendement de la position (ci-dessus) est-il positif ? (classification)
- Variables : rendements passés (1, 5, 20, 60, 120, 250 j) normalisés par la volatilité,
  volatilité 20 j et 60 j, écart aux moyennes 20 j / 100 j, position de la clôture dans la bougie,
  amplitude du jour, jour de la semaine, macro décalée, rendements récents du S&P 500 et du dollar.
- Paramètres fixés une fois pour toutes : 300 arbres, pas 0,02, 15 feuilles,
  min 200 observations par feuille, 70 % des lignes et des colonnes par arbre, λ = 1, graine 42.
- Entraînement « walk-forward » : chaque 1er janvier de 2012 à 2026, on réentraîne sur tout
  le passé disponible (moins 5 jours d'embargo) et on prédit l'année suivante. Les prédictions
  testées n'ont donc jamais été vues à l'entraînement.

## Passage de la prédiction à la position

- p = probabilité de hausse. Signal = clip((p − 0,5) / 0,05, −1, +1).
- Taille = signal × (0,6 % / volatilité 20 j du marché) → chaque marché pèse le même risque,
  plafond 3× le capital par marché.
- Portefeuille = moyenne des 10 marchés.
- Frais = |changement de position| × demi-spread réel du jour. Pas de swap/financement (limite connue).

## Comparaisons (mêmes tailles, mêmes frais)

1. Acheter et garder (signal = +1).
2. Momentum 12 mois (signal = signe du rendement 250 j). Règle classique publiée.
3. Régression logistique sur les mêmes variables (IA « simple »).
4. LightGBM (l'IA testée).

4 essais au total → pris en compte dans le Sharpe « dégonflé » (Deflated Sharpe Ratio).

## Verdict (fixé à l'avance)

**Étape 1 — 2012 à 2026, 10 marchés** : l'IA passe si
- Sharpe net > 0 avec borne basse de l'intervalle à 95 % (bootstrap par blocs de 20 j) > 0, **et**
- elle bat le meilleur des comparateurs 1-3 en Sharpe net, **et**
- Deflated Sharpe > 0,95.

**Étape 2 — marchés scellés**, code gelé, lancé une seule fois : Sharpe net > 0.

Les deux passent → paper trading 3 mois. Sinon → on note pourquoi, pas d'argent réel.

---

## Résultat étape 1 (lancée le 12/11/2026, une seule fois) : **ÉCHEC**

| Stratégie | Sharpe net | Sharpe brut | Frais ×2 | Rend./an | Perte max |
|---|---|---|---|---|---|
| Acheter et garder | 0,68 | 0,71 | 0,66 | 4,0 % | −15,1 % |
| Momentum 12 mois | **0,70** | 0,77 | 0,64 | 3,5 % | −13,7 % |
| Régression logistique | 0,39 | 0,64 | 0,15 | 1,7 % | −10,3 % |
| IA LightGBM | 0,26 | 0,70 | −0,18 | 1,1 % | −11,4 % |

- IC95 du Sharpe IA : [−0,23 ; +0,74] → contient 0.
- Deflated Sharpe 0,55 (seuil 0,95). P(IA > momentum) = 8 %.
- Précision de direction 52,5 %, alors que « toujours dire hausse » donne 52,7 % : l'IA n'a rien appris
  de plus que la tendance haussière moyenne.
- Avant frais, l'IA fait comme acheter et garder (0,70). Elle change de position ~106 fois le capital
  par an : 1,84 %/an de frais, qui mangent tout.

Conséquence (règle fixée à l'avance) : pas d'étape 2. Les marchés scellés restent intacts
pour une future hypothèse. Pas d'argent réel.

---

## Essai 2 — ensemble classifiers (pré-enregistré le 17/11/2026, avant lancement)

But : relancer l'étape 1 avec des modèles « ensemble classifier » (plusieurs modèles qui
votent). Tout le reste est **identique** à l'étape 1 : mêmes données, mêmes variables, même cible,
même walk-forward 2012-2026 (embargo 5 jours), même passage proba → position, mêmes frais,
mêmes comparateurs. Marchés scellés non touchés.

Nouveaux modèles (paramètres fixés ici, pas de réglage après coup) :

5. **Forêt aléatoire** (bagging d'arbres) : 500 arbres, min 200 observations par feuille,
   √(nb variables) variables tirées à chaque question, 70 % des lignes par arbre (tirage avec remise),
   graine 42. Valeurs manquantes remplacées par la médiane de l'entraînement. Sans le code du
   marché (comme la régression logistique).
6. **Extra Trees** (arbres « extrêmement aléatoires ») : mêmes réglages, seuils tirés au hasard,
   chaque arbre voit toutes les lignes (pas de tirage), graine 42.
7. **Vote souple** : moyenne simple des probabilités de la régression logistique, de LightGBM et de
   la forêt aléatoire.

Essais comptés pour le Deflated Sharpe : les 4 de l'étape 1 + ces 3 = **7**.

Verdict, pour chacun des 3 modèles (mêmes critères qu'à l'étape 1) :
- Sharpe net > 0 avec borne basse IC95 (bootstrap blocs 20 j) > 0, **et**
- bat le meilleur des comparateurs 1-3 (acheter et garder, momentum 12 mois, régression logistique), **et**
- Deflated Sharpe > 0,95 (7 essais).

Si au moins un passe → validation écrite avant toute étape 2 (marchés scellés, une seule fois).
Sinon → pas d'étape 2, on note pourquoi.

### Résultat essai 2 (lancé le 17/11/2026, une seule fois) : **ÉCHEC des 3 modèles**

Reproduction de l'étape 1 vérifiée (écart des probabilités LightGBM et logit = 0).

| Stratégie | Sharpe net | Sharpe brut | Frais ×2 | Rend./an | Perte max | IC95 |
|---|---|---|---|---|---|---|
| Momentum 12 mois (meilleur comparateur) | **0,70** | 0,77 | 0,64 | 3,5 % | −13,7 % | [0,23 ; 1,20] |
| Forêt aléatoire | 0,45 | 0,78 | 0,12 | 1,8 % | −14,0 % | [−0,05 ; 0,99] |
| Extra Trees | 0,49 | 0,70 | 0,28 | 1,8 % | −11,8 % | [−0,03 ; 1,02] |
| Vote souple | 0,42 | 0,75 | 0,09 | 1,8 % | −12,1 % | [−0,08 ; 0,95] |

- Deflated Sharpe (7 essais) : 0,81 / 0,85 / 0,78 (seuil 0,95). P(modèle > momentum) : 21 % / 25 % / 17 %.
- Précision de direction ≈ 53 % pour 52,7 % de jours de hausse : presque rien appris de plus.
- Avant frais, la forêt (0,78) égale le momentum (0,77) ; les frais (0,8 à 1,4 %/an, rotation 46 à 79× le capital)
  la font retomber. Mieux que LightGBM seul (0,26), mais aucun critère rempli.

Conséquence : pas d'étape 2, marchés scellés intacts.
