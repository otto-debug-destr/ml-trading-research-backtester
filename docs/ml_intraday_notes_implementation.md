# ML intraday : notes d'implémentation

Ce fichier liste les choix faits en codant. Il ne change pas le protocole gelé (v1.3, sha256 dans `docs/ml_intraday_protocole.sha256`). Chaque point **resserre** une règle sans jamais l'élargir.

## Étape 2 (25/11/2026) : table des cassures

1. **« Session valide » ne regarde plus le futur.**
   - Le protocole demande « au moins 4 bougies actives dans la session ». Mais c'est seulement en fin de session qu'on sait s'il y en a eu 4 : utiliser cette règle pour décider de trader, c'est regarder le futur.
   - **Pour trader**, il faut donc seulement que la 1re bougie soit présente et active, et que σ soit connu (calculé sur le passé).
   - La règle des 4 bougies sert uniquement à choisir **quelles sessions passées entrent dans le calcul de σ**. Elle ne s'applique qu'à des sessions terminées.
2. **« Signal sur la dernière bougie » se décide à l'horloge.** On ne trade pas si la bougie du signal se termine à l'heure de fin de session. On ne compte pas le nombre de bougies présentes, qui dépend du futur. Si la bougie d'entrée manque (trou dans les données), on ne trade pas : c'est une contrainte d'exécution.
3. **Coût du spread**, mesuré par rapport au prix milieu : un demi-spread à l'entrée plus un demi-spread à la sortie. P&L brut = P&L net + ce coût + la commission (vérifié à 1e-12 près par un test).
4. **Date de début des trades** : la plus tardive entre le 02/01/2006 et 1 an (environ 252 jours ouvrés) après la première donnée du marché.
5. **Trades ambigus en dev** (objectif et stop touchés dans la même bougie) : **0,2 %**, très en dessous du seuil de 10 %. Pas de ré-étiquetage en M1.
6. **Commissions et spreads broker** : ce sont encore les hypothèses du protocole, avec un facteur de spread de 1. Elles seront remplacées par les valeurs mesurées avant la porte 0, et la table sera reconstruite.
7. **Glissement de stop les jours d'annonce** : 0,5 spread pour l'instant. Le passage à 2 spreads est branché, mais il n'est actif qu'avec le calendrier des annonces (étape 3).

## Résultat de l'étape 2

| | |
|---|---|
| Trades au total | 94 550 |
| dont en dev (2006-2016) | 38 776 |
| Trades ambigus en dev | 0,2 % |
| Tests du projet | 208, tous réussis |

Parmi les tests :
- **2 tests anti-fuite** : on tronque les données, ou on remplace tout le futur par du bruit, et aucune variable d'un trade passé ne doit changer ;
- les sessions à l'heure locale, avec l'heure d'été ;
- les cas limites de la triple barrière.

**Aucun P&L n'a été regardé.**

## Étape 3 (25/11/2026) : contexte économique

1. **Calendriers d'annonces 2005-2011 complétés** à partir des sources officielles, relevés le 25/11/2026 :
   - **CPI** et **NFP** : archives BLS, 84 publications chacun ;
   - **FOMC** : pages historiques de la Fed, 56 réunions programmées. Les 13 conférences téléphoniques d'urgence sont exclues.
   - **Contrôle :** la même méthode, appliquée à 2012, redonne exactement le fichier existant.
   - **Fichiers :** `algo-donnees/news/*_2005_2011.csv` et `algo-donnees/fomc/fomc_programmees_2005_2011.csv`.
2. **Indice dollar Dukascopy (DOLLAR.IDX)** : il ne commence qu'en **décembre 2017**. On applique donc la **solution de repli prévue par le protocole** : un indice reconstruit à partir d'EURUSD et USDJPY. Quand on trade une de ces deux paires, l'indice est recalculé sans elle :
   - EURUSD → seulement USDJPY ;
   - USDJPY → seulement l'inverse d'EURUSD.
3. **Unité des variables dollar.** Le protocole dit « en σ ». J'ai pris le σ **du dollar lui-même** : rendement ÷ (écart-type horaire sur 120 jours × √heures).
   - La « session précédente » du dollar est remplacée par 1 h, 4 h, 1 jour et 5 jours : le dollar n'a pas de session propre.
   - Le rang sur 1 an est un rang journalier, décalé d'un jour.
4. **CPI.** Le mois de référence est le mois qui précède la publication. La valeur est utilisable 1 h après 08:30 New York, le jour de publication.
5. **Disponibilité.** Chaque trade garde la date de disponibilité de chaque donnée utilisée (colonnes `dispo_*`). La construction **s'arrête** si l'une d'elles est postérieure à l'entrée, et un test le vérifie aussi.
6. **Glissement de stop les jours d'annonce** (2 spreads) : activé pour les bougies qui contiennent une annonce.
7. **Reste à faire avant la porte 0 :**
   - vérifier les décalages macro avec ALFRED (50 dates par série) ;
   - figer les spreads broker et les commissions mesurés.

### Résultat de l'étape 3

| | |
|---|---|
| Variables | 43 |
| Valeurs manquantes en dev | moins de 1 % par variable |
| Tests du projet | 213, tous réussis |

**Aucun P&L n'a été regardé.**

## Étape 4 (26/11/2026) : pipeline

### Les modules

| Module | Rôle |
|---|---|
| `decoupage.py` | Marche en avant (entraînement ≤ Y−2, calibration Y−1, validation Y, 1 jour de purge). CPCV : 6 blocs, 15 combinaisons, 5 chemins, purge 1 j, embargo 30 jours ouvrés, calibration sur un bloc contigu. Validation croisée interne purgée par mois |
| `modeles.py` | Logistique. Forêt et Extra Trees : 500 arbres codés à la main, tirés par blocs date-session. LightGBM. Isotone + bornes [0,01 ; 0,99]. Vote souple. Poids = 1/concurrence × équilibre des classes. Valeurs manquantes : médiane + indicatrice pour tous les modèles |
| `portefeuille.py` | m de López de Prado, seuil, filtre de désaccord, risque 0,25 % × m, plafond 5× **à l'entrée**, P&L par jour ouvré UTC, livre en R, coûts × 2 |
| `stats.py` | Sharpe ; t regroupé par date ; SR0 et Deflated Sharpe (plancher V = 0,25) ; barre de Sharpe pour un DSR ≥ 0,95 ; CSCV (PBO et probabilité de perte de l'essai choisi) |
| `temoins.py` | Règle seule ; filtre au hasard stratifié marché × session × année (1 000 tirages) ; achat-conservation à risque égal ; toujours acheteur |
| `porte0.py` | 15 sous-ensembles avec t regroupé et Bonferroni, plus la clause « brut − coût » |
| `zones.py` | Zones A, B, C et leurs garde-fous |
| `verif_alfred.py` | Vérification des décalages macro |

### Garde-fous

| Étape | Refusée si |
|---|---|
| Porte 0 | Coûts pas figés (`couts.figes` absent du protocole) |
| Zone A | Coûts pas figés, ou porte 0 négative. Elle lance d'abord les contrôles anti-fuite, et s'arrête si l'un d'eux échoue |
| Zone B | Zone A non passée, ou barre absente. Une seule exécution : le fichier de résultat sert de verrou |
| Zone C | Zone B non passée. Une seule exécution |
| Zone D | Non automatisée : validation écrite nécessaire |

Contrôle supplémentaire : une erreur se déclenche si une date-session se retrouve à la fois en entraînement (ou calibration) et en validation.

### Deux contrôles adaptés pour ne pas voir de P&L

1. **Cibles mélangées.** On mélange les cibles **et on remplace le P&L par du bruit de moyenne nulle**. Avec le vrai P&L, le Sharpe d'un filtre aléatoire aurait révélé la performance de la règle seule en dev avant la porte 0.
2. **Canari.** On ne mesure que l'AUC de la logistique (> 0,95 exigé), jamais un P&L.

### Écart entraînement-validation

Les plis internes reprennent le pipeline complet. La calibration utilise les derniers 10 % de chaque pli d'entraînement. Comme l'isotone est monotone, l'AUC n'est quasiment pas modifiée.

### Mesures

| | |
|---|---|
| Durée d'un entraînement complet (500 arbres, environ 28 000 lignes) | 17 s |
| Durée estimée de la zone A | 20 à 30 min |
| Tests du projet | 230, tous réussis |

## Étape 4 — clôture (26/11/2026)

**Répétition générale sur P&L synthétique** (`python -m mlintra.repetition`, sorties dans `resultats/ml_intraday/repetition/`) :
zone A 290 s, passe, choix `vote_souple@0.5` ; barre B : Sharpe minimal 2,15 pour DSR ≥ 0,95, 0,88 pour t ≥ 2 ;
zone B 121 s, Sharpe 2,11, t 4,8, tous les critères OK sauf DSR 0,945 < 0,95 → refus correct. Verrou anti-rejeu de la zone B vérifié.
Correctif : `hasard_ok` et `indices_ok` convertis en booléens.

**Vérification ALFRED** (`resultats/ml_intraday/verif_alfred.json`) : PARTIELLE, 16 points sur 40.
Le script `verif_alfred.py` ne passe pas (Akamai renvoie timeout/404 depuis cette connexion) ; mesures faites via Firecrawl jusqu'à épuisement des crédits.
Délai de publication FRED mesuré : VIX 0 à 1 jour ouvré ; DGS10 1 à 2 ; T10Y2Y 0 à 1.
Deux dépassements au sens strict FRED (VIX 2012, DGS10 2010) ; aucun au sens source primaire (CBOE, Trésor publient le soir du jour t).
Décision à prendre avant la zone A. Séries non mesurées : T10YIE, BAA10Y, DFF, ECBDFR, DCOILWTICO.

**Reste bloqué jusqu'aux coûts figés (relevé des spreads broker, fin vers le 09/12)** : porte 0, zone A.

**Amendement v1.4 (26/11/2026, validé)** : décalages macro FRED +1 jour ouvré
(VIX 2, DGS10/T10Y2Y/T10YIE/BAA10Y/DFF 3, ECBDFR 2, WTI 8 ; CPI inchangé). Référence = mise en ligne FRED.
Nouvelle empreinte 125c933a… ; ancienne version gardée dans `docs/ml_intraday_protocole_v1.3.json.bak`.
Table reconstruite (94 550 trades, 43 variables, < 1 % manquant) ; 230 tests OK.

## Coûts figés et porte 0 (26/11/2026)

**Protocole v1.5** (sha e5ec1b66…) : coûts figés. Relevé broker de 22 h,
75e centile des rapports horaires → multiplicateur de spread DAX 1,094, Nikkei 2,453, autres 1 (broker moins cher que Dukascopy).
Correctifs : spread vide sur cotation croisée Dukascopy (3 trades AUDUSD 2007) → dernier spread connu.

**Porte 0 : ÉCHEC → STOP avant le ML (règle du protocole).** Dev 2006-2016, 38 776 trades :
P&L brut moyen −2,75 bps (négatif AVANT coûts), spread −6,84, commission −0,48, net −10,07 bps ; 41 % de gagnants.
Les 15 sous-ensembles sont significativement NÉGATIFS (t de −3 à −34) ; clause brut − coût : −10,1 bps, t −37.
Seul brut positif : Brent +2,4 bps (net −4,7). Argent : spread 37 bps par trade.
Zone A non lancée (interdite par la porte 0).

## Amendement « ML EURUSD sessions » (26/11/2026)

Code : `mlintra/ml_eurusd_sessions.py` ; sorties : `resultats/ml_eurusd_sessions/` ; tests : `tests/test_mlintra_eurusd_sessions.py`.
Règle primaire = Breedon & Ranaldo (vente 02→08 h NY, achat 08→16 h NY), 1 jambe = 1 trade, sortie au temps, 39 variables
(dont contexte macro/annonces/dollar sans EURUSD), sigma EWMA de la même jambe (taille seulement). 11 001 jambes, dev 6 161.

Porte 0 (dev 2005-2016) : ÉCHOUÉE. Meilleur sous-ensemble jambe matin +1,22 bps net, t 1,98 (p 0,048 > 0,00625) ;
brut − coût +0,67 bps, t 1,32. Profil annuel : effet fort 2015-2017 (+2,1 à +3,9 bps/jambe), ≈ 0 depuis 2018.
Zone A lancée quand même EN DIAGNOSTIC (porte0.json marqué « force_hors_protocole »). Réserve : la règle seule a été vue
sur 2015-2026 lors du test des candidats → B et C ne testent proprement que le filtre ML.
Zone A (diagnostic, 217 s) : ÉCHOUÉE. Contrôles anti-fuite OK (canari AUC 1,0 ; cibles mélangées moyenne ≈ 0).
Règle seule : Sharpe marche en avant 0,41, médiane CPCV 0,38. Meilleur ML (médiane CPCV) : logistique@0,5 = 0,345 < règle
(gain −0,03) ; perte log modèle 0,712 > probabilité constante 0,694 → le modèle prédit moins bien qu'une constante.
Les Sharpe en marche en avant de 0,78 (forêt@0,5, vote@0,6) ne tiennent pas en CPCV (0,31 et −0,04). Zones B/C non jouées (verrou).
Conclusion : le ML n'ajoute rien à la règle de session EURUSD ; la règle seule est faible et ≈ 0 depuis 2018.

## ML momentum mensuel (28/11/2026) — protocole docs/ml_momentum_protocole.md (sha d35e97e3…), figé avant résultat

Code `mlintra/ml_momentum.py`, tests `tests/test_mlintra_momentum.py` (troncature ×3 OK), sorties `resultats/ml_momentum/`.
1 950 trades mensuels (dev 840). Par trade en dev : brut +23,3 bps, spread −11,8, commission + portage 3 %/an −25,3, net −13,7.
Porte 0 : échouée (aucun sous-ensemble significatif ; brut − coût −13,7 bps, t −0,5). Zone A en diagnostic (64 s) : ÉCHOUÉE.
Règle seule −0,09 (marche en avant) / −0,07 (CPCV) ; meilleur ML logistique@0,55 = −0,10 en CPCV ; perte log 0,885 > constante 0,720 ;
probabilité de perte CSCV 0,37 > 0,20. Contrôles anti-fuite OK (canari 1,0 ; mélange −0,05).
Information (2012-2026, règle seule) : Sharpe brut 0,61 ; net sans portage 0,51 ; net avec portage 3 % 0,04.

## CLÔTURE DU PROJET (28/11/2026)
Les 4 règles testées échouent ; aucune zone B/C jouée (vierges) ; zone D jamais touchée. 242 tests verts.

## Diagnostic « pourquoi le ML n'améliore rien » (28/11/2026)
AUC hors échantillon (marche en avant 2009-2016) : EURUSD sessions 0,496-0,505 (4 156 prédictions) ; momentum 0,445-0,492 (660, bruit ±0,044).
AUC pondérée par |gain| identique → la cible binaire n'est pas la cause ; AUC indépendante de la calibration → l'isotonique n'est pas la cause.
Corrélation de rang variable par variable avec le P&L net (dev) : aucune ne passe Bonferroni (EURUSD max |t| 2,3 < 3,17 ; momentum max |t| 3,0 < 3,15).
Le pipeline sait apprendre quand l'information existe (répétition synthétique : Sharpe 2,1 ; canari AUC 1,0).
Conclusion : les variables (prix + macro) ne contiennent pas l'information sur quels trades gagnent. Levier restant = données nouvelles
(positions COT de la CFTC, différentiel de taux / portage), pas un autre modèle.

## Recherche continue (28/11/2026) — phases 2 à 7, chaque protocole figé (sha) avant résultat
| Phase | Essai | Dev | Zone B | Zone C |
|---|---|---|---|---|
| 2 | coûts v2 (swaps broker mesurés) ; R0 / R1 vote / R2 tendance+portage / ML + COT + portage | 0,08 / 0,01 / 0,12 / CPCV < 0 | — | — |
| 3 | S1 transversal / S2 portage change / S3 EMA / S4 tendance+portage (CFD) | 0,14 / −0,02 / −0,05 / 0,04 | — | — |
| 4 | E1 tournant du mois / E2 FOMC / E3 jours d'annonce | 0,12 / 0,75 (t 2,6) / 0,45 | E2 : 0,17 ❌ | — |
| 5 | mêmes règles, coûts futures (sans marge de swap) | R0 0,31 / R2 0,32 / S1 0,32 / S4 0,28 | — | — |
| 6 | mélange à poids égaux des 4 | 0,33 | — | — |
| 7 | **F0 momentum 12 mois, 14 futures Yahoo (obligations, indices US, devises, métaux)** | **0,58 (t 2,3)** | **0,81** ✅ | **0,60** ✅ |
Robustesse F0 : corrigé du portage des futures (taux historiques) 0,53 / 0,81 / 0,52 ; coûts ×2 en C 0,47 ; signal de la veille 0,58 / 0,74 / 0,60 ;
les 4 classes positives en B et C. Deflated Sharpe (N = 99) 0,13 : non concluant au sens strict (5 ans de B, 99 essais).
Tests : tests/test_futures_phase7.py (troncature ×3). Résultats : resultats/futures_larges_phase7/.
Limites : séries Yahoo raboutées (roulement approximé) ; ≈ 15-20 k$ de dépôt pour 14 micro-futures ; non exécutable en CFD (marges de swap).
Étape suivante possible : examen sur la fenêtre scellée mai-oct. 2026 → validation écrite requise.

## EXAMEN FINAL F0 (28/11/2026, accord écrit) — protocole docs/examen_F0_protocole.md (sha c690c8b8…) figé avant téléchargement
Fenêtre scellée 01/05 → 31/10/2026, 84 trades, joué une fois (verrou resultats/examen_F0/examen.json). Contrôle : dev identique (0,578).
P&L net +2,15 % du capital (corrigé du portage +1,82 % ; coûts ×2 +1,92 %) ; Sharpe annualisé 0,73 (corrigé 0,62). **PASSE.**
Par mois : +1,55 / −1,31 / +1,05 / +1,52 / +1,76 / −2,42 %. Par classe : obligations +2,72, indices +0,81, devises −0,03, métaux −1,35 %.
Réserve : 6 mois = peu informatif statistiquement (écrit d'avance).

## Phases 8-9 (12/12/2026)
- Phase 8 multi-primes (docs/multiprimes_phase8_protocole.md) : P1 0,37 / P2 0,57 en dev < critères (F0 seul 0,54). Fin.
- Phase 9 F0-LF achat-ou-cash sans levier (docs/etf_phase9_protocole.md) : dev 0,67, B 0,72, C 0,35 → passe (B/C déjà vus pour F0).
  2002-2026 : +2,1 %/an au-dessus du cash, vol 3,5 %, pire baisse −7,3 %.
- Suivi papier mensuel déployé sur un VPS (demo/papier_f0.py, Python standard, cron 06:30 UTC idempotent).
