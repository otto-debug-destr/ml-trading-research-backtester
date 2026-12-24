# Rapport or intraday — protocole or-intraday-1.1

Généré le 2026-11-20 12:42. sha256 de gold/protocole.json : `eeecb143e42140704fc4cd6767cb70a2efa812fc150e6385d8bbe28fae6d73fa`. Données : XAUUSD M5 Dukascopy (prix milieu). Capital 100 000, risque 2 % au stop catastrophe, levier max 1:500. Verdict sans frais.

## Verdict en 5 lignes

1. Étape A (dev, 2019-06-01 → 2025-01-01, fin exclue) : 8 variante(s) testée(s), 0 passe(nt) tous les critères.
2. Ne passent pas l'étape A : NA, NA-T, SE_A, SE_B, SE_AB, SE_AB-T, EOD, EOD-T.
3. Aucune variante ne passe l'étape A : le travail s'arrête là (pas d'étape B).
4. Examen final (mai → oct. 2026) : NON lancé. Recommandation : aucune variante.
5. Le verdict est sans frais ; la colonne « coûts broker (info) » montre ce que coûteraient les frais réels.

## Étape A — dev (2019-06-01 → 2025-01-01)

Métriques (P&L en fraction du capital de 100 000 ; verdict sans frais) :

| variante | trades | trades/mois | espérance/trade (bps) | gagnants | profit factor | rendement/an | vol/an | Sharpe | t-stat | max DD | durée DD (j) | pire mois | skew/jour | Sharpe sans coûts | p aléatoire | Deflated Sharpe | Sharpe coûts broker (info) | capital final réinvesti |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| NA | 3082 | 46.0 | 1.01 | 31.7 % | 1.06 | 11.3 % | 30.0 % | 0.38 | 0.90 | -45.2 % | 1053 | -16.0 % | 2.30 | 0.38 | 0.505 | 0.000 | -2.35 | 148,237 |
| NA-T | 1634 | 24.4 | 0.61 | 33.3 % | 1.09 | 9.0 % | 21.9 % | 0.41 | 0.99 | -39.0 % | 1138 | -12.0 % | 3.07 | 0.41 | 0.477 | 0.000 | -1.60 | 146,631 |
| SE_A | 1382 | 20.6 | 0.67 | 50.4 % | 1.12 | 9.5 % | 14.5 % | 0.66 | 1.57 | -17.8 % | 467 | -8.3 % | 0.42 | 0.66 | 0.036 | 0.001 | -1.10 | 162,358 |
| SE_B | 1383 | 20.6 | 0.29 | 47.0 % | 0.99 | -1.5 % | 28.0 % | -0.05 | -0.13 | -48.8 % | 939 | -15.8 % | 1.01 | -0.05 | 0.804 | 0.000 | -1.05 | 73,628 |
| SE_AB | 2765 | 41.2 | 0.48 | 48.7 % | 1.03 | 8.0 % | 30.8 % | 0.26 | 0.62 | -37.2 % | 504 | -15.1 % | 0.80 | 0.26 | 0.479 | 0.000 | -1.47 | 121,131 |
| SE_AB-T | 1382 | 20.6 | -0.35 | 49.9 % | 1.06 | 6.3 % | 19.1 % | 0.33 | 0.79 | -31.3 % | 1047 | -11.1 % | 0.88 | 0.33 | 0.152 | 0.000 | -1.05 | 129,113 |
| EOD | 1383 | 20.6 | 0.00 | 49.3 % | 0.97 | -1.2 % | 7.2 % | -0.17 | -0.40 | -19.1 % | 709 | -4.3 % | -0.13 | -0.17 | 0.669 | 0.000 | -5.95 | 92,048 |
| EOD-T | 747 | 11.1 | -0.07 | 51.9 % | 1.04 | 0.9 % | 5.5 % | 0.17 | 0.40 | -8.3 % | 378 | -4.7 % | -0.65 | 0.17 | 0.353 | 0.000 | -3.93 | 104,429 |

Critères :

| variante | sharpe_net_min | t_stat_min | p_aleatoire_max | n_trades_min | sensibilite | anti_futur | PASSE |
|---|---|---|---|---|---|---|---|
| NA | ❌ | ❌ | ❌ | ✅ | ✅ | ✅ | ❌ |
| NA-T | ✅ | ❌ | ❌ | ✅ | ✅ | ✅ | ❌ |
| SE_A | ✅ | ❌ | ✅ | ✅ | ✅ | ✅ | ❌ |
| SE_B | ❌ | ❌ | ❌ | ✅ | ❌ | ✅ | ❌ |
| SE_AB | ❌ | ❌ | ❌ | ✅ | ✅ | ✅ | ❌ |
| SE_AB-T | ❌ | ❌ | ❌ | ✅ | ✅ | ✅ | ❌ |
| EOD | ❌ | ❌ | ❌ | ✅ | ❌ | ✅ | ❌ |
| EOD-T | ❌ | ❌ | ❌ | ✅ | ✅ | ✅ | ❌ |

Contrôle : écart max entre le P&L recalculé depuis les CSV de trades et le P&L du moteur = 5.6e-17.

## Étape B — hors échantillon (2025-01-01 → 2026-05-01)

Pas encore lancée.

Mots techniques : Sharpe = rendement moyen / variabilité, ramené à l'année ; t-stat = force statistique du rendement moyen (> 2 : peu probable par hasard) ; p aléatoire = part des tirages au hasard qui font au moins aussi bien ; Deflated Sharpe = probabilité que le Sharpe soit réel compte tenu des 25 essais (variance des Sharpe des essais : 3.94e-03, dont 17 essais antérieurs lus dans le registre) ; drawdown = plus forte baisse depuis un sommet.

## Sharpe par année

dev :

| variante | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 |
|---|---|---|---|---|---|---|
| NA | 1.19 | 1.67 | -1.15 | -0.94 | 1.14 | 0.48 |
| NA-T | 1.82 | 1.37 | -1.04 | -0.93 | 0.85 | 0.77 |
| SE_A | 1.17 | -0.19 | 0.99 | -0.61 | 0.82 | 1.86 |
| SE_B | -0.15 | -0.93 | 0.37 | -0.15 | 1.29 | -0.93 |
| SE_AB | 0.46 | -0.95 | 0.81 | -0.40 | 1.53 | 0.02 |
| SE_AB-T | 1.70 | -0.97 | -0.20 | 0.01 | 1.01 | 1.02 |
| EOD | -0.58 | -0.95 | 0.63 | -0.32 | -0.77 | 0.96 |
| EOD-T | -0.66 | -0.04 | 0.59 | 0.54 | 0.62 | -0.11 |

P&L par année (dev, % du capital) :

| variante | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 |
|---|---|---|---|---|---|---|
| NA | 20.3 % | 53.1 % | -32.5 % | -29.3 % | 39.2 % | 13.7 % |
| NA-T | 26.5 % | 30.3 % | -20.0 % | -21.9 % | 19.3 % | 17.4 % |
| SE_A | 11.3 % | -2.8 % | 14.9 % | -8.5 % | 11.5 % | 28.1 % |
| SE_B | -2.4 % | -24.6 % | 10.7 % | -4.1 % | 39.5 % | -27.5 % |
| SE_AB | 8.9 % | -27.4 % | 25.6 % | -12.6 % | 51.0 % | 0.6 % |
| SE_AB-T | 19.5 % | -15.4 % | -4.6 % | 0.2 % | 20.3 % | 15.9 % |
| EOD | -3.0 % | -6.4 % | 3.8 % | -2.2 % | -6.3 % | 7.3 % |
| EOD-T | -3.1 % | -0.2 % | 2.3 % | 2.9 % | 3.9 % | -0.6 % |

## Témoin aléatoire

Mêmes instants d'entrée et mêmes tailles, sens tiré au hasard (protocole : 500 tirages ; nombre réel dans la dernière colonne). Percentiles du Sharpe des tirages :

dev :

| variante | Sharpe stratégie | p5 | p50 | p95 | p aléatoire | tirages |
|---|---|---|---|---|---|---|
| NA | 0.38 | -0.14 | 0.38 | 0.93 | 0.505 | 500 |
| NA-T | 0.41 | -0.22 | 0.40 | 0.93 | 0.477 | 500 |
| SE_A | 0.66 | -0.74 | -0.06 | 0.63 | 0.036 | 500 |
| SE_B | -0.05 | -0.40 | 0.29 | 0.92 | 0.804 | 500 |
| SE_AB | 0.26 | -0.38 | 0.24 | 0.92 | 0.479 | 500 |
| SE_AB-T | 0.33 | -0.80 | -0.07 | 0.57 | 0.152 | 500 |
| EOD | -0.17 | -0.65 | -0.01 | 0.72 | 0.669 | 500 |
| EOD-T | 0.17 | -0.65 | -0.00 | 0.68 | 0.353 | 500 |

### Comment lire le témoin : il n'est pas centré sur 0

Pour chaque entrée, le pré-calcul joue le trade en LONG (L) et en SHORT (S) ; un tirage prend L ou S à pile ou face.
Son P&L moyen vaut donc (L + S) / 2, et pas 0. L + S = 0 seulement si les deux sens sortent au même instant et au même
prix. Dès que la sortie dépend du sens (stop catastrophe, stop suiveur), la symétrie est cassée.

- **SE_B (dev)** : tout long +96,8 % du capital (Sharpe 0,58), tout short −8,4 % (Sharpe −0,05), L + S = +88,4 %.
  Les 671 trades sans stop somment à 0 exactement ; tout l'écart vient des trades où un stop est touché d'un côté
  et pas de l'autre. Médiane des tirages : Sharpe 0,29 = l'effet de (L + S) / 2 = +44 % ; en forçant S = −L, elle
  tombe à −0,01. Ce n'est pas un bug : un recalcul sans le moteur retrouve les chiffres à 1 % près, et sur une
  marche aléatoire synthétique (200 graines) L + S et la médiane restent autour de 0. Le +88 % n'est pas un effet
  de marché démontré : t = 1,8, 71 % du total vient de 10 jours, et il tombe à t = 0,7 avec un stop à 4 ATR.
- **NA (dev)** : tout long +26,6 % (Sharpe 0,19), tout short +77,7 % (Sharpe 0,58), L + S = +104,3 % (t = 1,6).
  Dans le sens du signal, un trade dure 139 min en moyenne (médiane 60) ; à contresens, 30 min (médiane 30), car le
  stop suiveur du sens opposé se déclenche presque toujours au premier contrôle. Les 1 141 trades où les deux sens
  sortent au même instant par la règle somment à 0 ; les +100 % viennent des 1 904 trades où le sens du signal
  reste ouvert plus longtemps. Médiane des tirages : 0,38, égale au Sharpe de NA (0,375) ; en forçant S = −L, elle
  tombe à 0,02.

**Conséquence pour la p-valeur** : elle mesure si le choix du SENS fait mieux qu'un sens tiré au hasard avec les
mêmes entrées, tailles et règles de sortie, pas si la stratégie fait mieux que 0. Pour NA, p = 0,50 : suivre la
cassure ne fait pas mieux que pile ou face ; le Sharpe de 0,38 vient de la forme de la sortie (couper vite ce qui va
contre, laisser courir le reste), que n'importe quel sens obtient aussi.

## Grille de sensibilité (dev, stabilité seulement)

Elle ne sert PAS à choisir un réglage : les paramètres de référence restent ceux du protocole. Critère : toutes les combinaisons ont un Sharpe > 0.

**NA** : ✅

| réglage | Sharpe | trades | statut |
|---|---|---|---|
| V=0.8,lookback_jours=10 | 0.47 | 3627 | ok |
| V=0.8,lookback_jours=14 | 0.32 | 3596 | ok |
| V=0.8,lookback_jours=20 | 0.14 | 3565 | ok |
| V=1.0,lookback_jours=10 | 0.39 | 3118 | ok |
| V=1.0,lookback_jours=14 (référence) | 0.38 | 3082 | ok |
| V=1.0,lookback_jours=20 | 0.46 | 3018 | ok |
| V=1.2,lookback_jours=10 | 0.61 | 2651 | ok |
| V=1.2,lookback_jours=14 | 0.38 | 2620 | ok |
| V=1.2,lookback_jours=20 | 0.47 | 2520 | ok |

**NA-T** : ✅

| réglage | Sharpe | trades | statut |
|---|---|---|---|
| V=0.8,lookback_jours=10 | 0.70 | 1905 | ok |
| V=0.8,lookback_jours=14 | 0.54 | 1887 | ok |
| V=0.8,lookback_jours=20 | 0.38 | 1886 | ok |
| V=1.0,lookback_jours=10 | 0.54 | 1653 | ok |
| V=1.0,lookback_jours=14 (référence) | 0.41 | 1634 | ok |
| V=1.0,lookback_jours=20 | 0.43 | 1610 | ok |
| V=1.2,lookback_jours=10 | 0.54 | 1390 | ok |
| V=1.2,lookback_jours=14 | 0.35 | 1380 | ok |
| V=1.2,lookback_jours=20 | 0.37 | 1328 | ok |

**SE_A** : ✅

| réglage | Sharpe | trades | statut |
|---|---|---|---|
| decalage_A=-30 | 0.24 | 1383 | ok |
| decalage_A=0 (référence) | 0.66 | 1382 | ok |
| decalage_A=30 | 0.66 | 1381 | ok |

**SE_B** : ❌

| réglage | Sharpe | trades | statut |
|---|---|---|---|
| entree_B=07:00,sortie_B=15:45 | -0.09 | 1383 | ok |
| entree_B=07:00,sortie_B=16:45 | -0.00 | 1383 | ok |
| entree_B=08:00,sortie_B=15:45 | -0.17 | 1383 | ok |
| entree_B=08:00,sortie_B=16:45 (référence) | -0.05 | 1383 | ok |
| entree_B=09:00,sortie_B=15:45 | 0.02 | 1383 | ok |
| entree_B=09:00,sortie_B=16:45 | 0.11 | 1383 | ok |

**SE_AB** : ✅

| réglage | Sharpe | trades | statut |
|---|---|---|---|
| decalage_A=-30,entree_B=08:00,sortie_B=16:45 | 0.06 | 2766 | ok |
| decalage_A=0,entree_B=08:00,sortie_B=16:45 (référence) | 0.26 | 2765 | ok |
| decalage_A=30,entree_B=08:00,sortie_B=16:45 | 0.27 | 2764 | ok |
| decalage_A=0,entree_B=07:00,sortie_B=15:45 | 0.22 | 2765 | ok |
| decalage_A=0,entree_B=07:00,sortie_B=16:45 | 0.30 | 2765 | ok |
| decalage_A=0,entree_B=08:00,sortie_B=15:45 | 0.16 | 2765 | ok |
| decalage_A=0,entree_B=09:00,sortie_B=15:45 | 0.38 | 2765 | ok |
| decalage_A=0,entree_B=09:00,sortie_B=16:45 | 0.45 | 2765 | ok |

**SE_AB-T** : ✅

| réglage | Sharpe | trades | statut |
|---|---|---|---|
| decalage_A=-30,entree_B=08:00,sortie_B=16:45 | 0.11 | 1383 | ok |
| decalage_A=0,entree_B=08:00,sortie_B=16:45 (référence) | 0.33 | 1382 | ok |
| decalage_A=30,entree_B=08:00,sortie_B=16:45 | 0.32 | 1382 | ok |
| decalage_A=0,entree_B=07:00,sortie_B=15:45 | 0.25 | 1382 | ok |
| decalage_A=0,entree_B=07:00,sortie_B=16:45 | 0.26 | 1382 | ok |
| decalage_A=0,entree_B=08:00,sortie_B=15:45 | 0.32 | 1382 | ok |
| decalage_A=0,entree_B=09:00,sortie_B=15:45 | 0.28 | 1382 | ok |
| decalage_A=0,entree_B=09:00,sortie_B=16:45 | 0.28 | 1382 | ok |

**EOD** : ❌

| réglage | Sharpe | trades | statut |
|---|---|---|---|
| fenetre_minutes=30 (référence) | -0.17 | 1383 | ok |
| fenetre_minutes=60 | 0.37 | 1383 | ok |

**EOD-T** : ✅

| réglage | Sharpe | trades | statut |
|---|---|---|---|
| fenetre_minutes=30 (référence) | 0.17 | 747 | ok |
| fenetre_minutes=60 | 0.87 | 749 | ok |

## Sans frais contre coûts broker (information)

Le verdict est sans frais. Avec le modèle de coûts du broker (v3 : demi-spread Dukascopy x 0,556, glissement 0,2 $ ou 1,0 $ en période agitée, commission 0,035 $/once par côté) :

dev :

| variante | rendement/an sans frais | rendement/an broker | Sharpe sans frais | Sharpe broker | part du gain mangée |
|---|---|---|---|---|---|
| NA | 11.3 % | -73.3 % | 0.38 | -2.35 | 751 % |
| NA-T | 9.0 % | -35.8 % | 0.41 | -1.60 | 497 % |
| SE_A | 9.5 % | -15.9 % | 0.66 | -1.10 | 267 % |
| SE_B | -1.5 % | -29.4 % | -0.05 | -1.05 | gain nul ou négatif sans frais |
| SE_AB | 8.0 % | -45.3 % | 0.26 | -1.47 | 663 % |
| SE_AB-T | 6.3 % | -20.0 % | 0.33 | -1.05 | 420 % |
| EOD | -1.2 % | -43.3 % | -0.17 | -5.95 | gain nul ou négatif sans frais |
| EOD-T | 0.9 % | -22.3 % | 0.17 | -3.93 | 2561 % |

## Choix d'implémentation

- Verdict SANS frais (protocole 1.1) : demi-spread, glissement et commission à 0. Les coûts broker de la v3 (gold/couts.py, même calcul que strategies/xau_intraday_regles.py) ne servent qu'à la colonne « info ».
- Taille : 2 % du capital perdu si le stop catastrophe est touché (risque=0.02 + stop= du moteur). Le levier du moteur est porté à 500 (bt.moteur.LEVIER_MAX) pendant chaque simulation, sans modifier bt/moteur.py.
- « HH:MM » = décision sur la bougie M5 qui CLÔTURE à HH:MM, exécution à l'ouverture de la suivante (donc à HH:MM). Sorties horaires : première bougie qui clôture à l'heure dite ou après, dans le même jour de trading.
- Jour de trading = de 17:00 à 17:00 heure de New York. Aucune nouvelle entrée les jours fériés fédéraux US (holidays.US, jours « observed » inclus), le lendemain de Thanksgiving et le 24 décembre.
- Garde rollover : erreur (AssertionError) si une position est ouverte sur la bougie qui clôture à 17:00 ET, ou si un trade entre et sort dans deux jours de trading différents.
- NA : entrée seulement si clôture > max(haut, prix moyen de session) (vente : < min(bas, prix moyen)), pour ne pas entrer puis ressortir aussitôt par le stop suiveur. Zone inconnue (sigma NaN, moins de 14 jours d'historique) = pas d'entrée ; le stop suiveur utilise ce qui est défini. Retournement en un seul ordre (le moteur ferme puis ouvre sur la même bougie). Pour NA-T, un retournement contre la tendance devient une simple fermeture.
- NA, sigma (validé le 20/11/2026) : la formule de référence est appliquée aux seules bougies des jours NON fériés, puis réalignée (zone NaN les jours fériés, où aucune entrée n'est permise). sigma = moyenne au même instant sur les 14 jours de trading non fériés précédents. Sans cela, un jour férié à clôture anticipée (pas de 13:30 / 15:00 ET) rendait sigma NaN pendant 14 jours (~40 % des jours du dev touchés l'après-midi). Limite restante : tau est compté depuis 08:00 Londres ; les semaines où New York et Londres ne changent pas d'heure le même jour n'ont pas le tau de 16:30 ET, d'où sigma NaN à 16:30 ET pendant les 14 jours suivants (154 jours du dev, stop suiveur seulement, réduit au prix moyen) ; une bougie manquante le 2022-10-18 rend aussi sigma NaN à 11:30 / 12:30 ET pendant 14 jours (14 bougies de vérification sur 34 396).
- Prix moyen de session = moyenne cumulée du prix typique (h+l+c)/3 depuis 08:00 Londres (Dukascopy n'a pas de volume réel ; formule de référence gold/formules.py).
- EOD : settlement COMEX de l'or = 13:30 ET (vérifié sur cmegroup.com : Gold 13:29:00-13:30:00 ET). Prix du settlement = clôture de la bougie M5 qui clôture à 13:30 ET ; « veille » = dernier jour de trading NON FÉRIÉ précédent qui a une bougie de 13:30 ET (décision du 20/11/2026, calendrier COMEX).
- NA : sigma = moyenne sur les 14 jours de trading NON fériés précédents (décision du 20/11/2026). Limite connue et acceptée : les semaines où New York et Londres ne changent pas d'heure le même jour, sigma est vide à 16:30 ET ; le stop suiveur se réduit alors au prix moyen de session.
- SE_AB : les deux jambes dans la même simulation (elles ne se chevauchent jamais), chacune avec sa propre taille. SE_AB-T : chaque jambe seulement si son sens = tendance D1.
- Témoin aléatoire : mêmes instants d'ENTRÉE et mêmes tailles que la stratégie ; sens tiré par np.random.default_rng([20261118 + k, numéro du trade]) ; sortie = règle de la stratégie pour le sens tiré (NA : stop suiveur long ou short), stop catastrophe du sens tiré, et au plus tard à l'instant de l'entrée originale suivante. Calcul : chaque entrée est simulée une fois en long et une fois en short (4 passages du moteur), puis chaque tirage additionne le résultat du sens tiré. Équivalence exacte avec la simulation directe prouvée par un test (écart < 1e-12 sur le P&L journalier, trades identiques).
- Deflated Sharpe : n_essais = 17 + 8 = 25 imposé par le protocole. La variance des Sharpe des essais = variance des Sharpe journaliers des 17 essais antérieurs du registre + des 8 variantes en dev. Même formule que algo_ia.stats.deflated_sharpe, avec k et la variance séparés (gold/metriques.deflated_sharpe_k).
- Étape B : Deflated Sharpe calculé sur le P&L journalier dev + hors échantillon mis bout à bout.
- Métriques : P&L journalier en fraction du capital de départ (100 000), jours sans trade = 0, jours de chauffe exclus. Max drawdown sur la courbe non composée 1 + somme cumulée du P&L, le capital de départ étant le premier sommet. Durée de drawdown en jours de trading. Capital final réinvesti = 100 000 x produit(1 + P&L journalier), pour information.
- Grille de sensibilité : les variantes -T utilisent la grille de leur stratégie de base (avec le filtre). SE_AB(-T) : grille SE_A (SE_B au réglage de référence) puis grille SE_B (SE_A au réglage de référence), 8 combinaisons. Le réglage de référence fait partie de la grille.
- Registre : gold/lancer.py ajoute ses lignes à resultats/registre.csv (anciennes lignes intactes) avec les colonnes periode, sha256_protocole, variante, statut, reglage. Modes : strategie, aleatoire (1 ligne par lot de tirages, Sharpe = médiane), sensibilite et info_couts_broker (ne comptent pas dans n_essais).

## Erreurs commises et corrigées

- Deux interruptions (coupures réseau) pendant l'écriture du code : tous les fichiers gold/ et strategies/or_*.py ont été relus contre le protocole 1.1 et les décisions du 18/11 avant les tests.
- Témoin : la simulation directe calculait d'abord son P&L journalier à partir des trades, comme le pré-calcul. Corrigé : elle utilise le P&L bougie par bougie du moteur, pour que le test d'équivalence compare deux calculs indépendants.
- Révision du 20/11/2026 (avant tout run A/B), défauts corrigés avec un test chacun : (1) NA, sigma NaN 14 jours après chaque jour férié (voir choix NA, sigma) ; (2) l'examen final pouvait être relancé avec d'autres variantes : désormais refusé dès qu'une ligne examen_final existe au registre ou qu'un fichier d'examen existe ; (3) max drawdown : une perte le premier jour n'était pas comptée (le capital de départ n'était pas un sommet) ; (4) un témoin (ou un calcul broker, ou une stratégie) qui plante à la relance laissait le rapport relire l'ancien fichier : les sorties d'une variante sont maintenant effacées au début de chaque run, et le rapport ignore des tirages marqués en erreur ou de mauvaise longueur ; (5) OR_PERIODE=examen_final est refusé à l'import de gold.base (./backtest ne peut plus demander les bougies de l'examen).
- Registre : pandas lisait la variante « NA » comme une case vide (valeur manquante). Corrigé dans gold/lancer.py et bt/lanceur.py (lecture avec keep_default_na=False, seules les cases vides sont manquantes), sinon un run ./backtest ultérieur aurait effacé ce nom en réécrivant le registre. Les anciennes lignes se relisent à l'identique.

## Commandes

```bash
cd ~/projets/algo-ia
# Étape A (dev) : 8 variantes x [stratégie + 500 tirages + grille]
.venv/bin/python -m gold.lancer --etape A
# Une seule variante (relance) :
.venv/bin/python -m gold.lancer --etape A --variantes NA
# Étape B (hors échantillon), seulement les variantes qui ont passé A :
.venv/bin/python -m gold.lancer --etape B --variantes <aucune>
# Rapport seul (recalculé depuis les CSV) :
.venv/bin/python -m gold.lancer --rapport
# Examen final : NE PAS LANCER sans la validation écrite (une seule fois, 2 variantes max) :
.venv/bin/python -m gold.lancer --etape C --variantes <variantes> --accord-explicite
```
