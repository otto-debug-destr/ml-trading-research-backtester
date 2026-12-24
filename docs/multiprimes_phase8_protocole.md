# Protocole « phase 8 : portefeuille multi-primes » — figé le 12/12/2026, AVANT tout résultat

Hypothèse issue du diagnostic du 01/12 :
une seule prime (F0) est modeste ; plusieurs primes documentées et peu corrélées, combinées, donnent un meilleur Sharpe.
Code : `mlintra/multiprimes_phase8.py`.

## Composantes (rendements mensuels)
- **F0** : momentum 12 mois sur 14 futures (phase 7), net de coûts, corrigé du portage.
- **Facteurs actions US de Kenneth French** (base académique, sans biais du survivant) : UMD (momentum actions),
  HML (valeur), RMW (rentabilité / qualité), CMA (investissement prudent). Long-short, rendements avant frais.
- Frais d'exécution retirés d'avance (ordre de grandeur Novy-Marx & Velikov 2016) : UMD −3 %/an, HML −1 %/an,
  RMW −1 %/an, CMA −1 %/an.
- Données coupées avant le 01/05/2026 dès la lecture (fenêtre mai-oct. 2026 toujours scellée pour toute nouvelle stratégie).

## Portefeuilles (N cumulé = 99 + 2 = 101)
- **P1** : F0 + UMD + HML + RMW + CMA, poids inverses à la volatilité des 36 mois PASSÉS (min 24), somme = 1, rééquilibrage mensuel.
- **P2** : P1 + le marché actions (Mkt−RF, frais −0,1 %/an), même règle de poids.
Aucun autre paramètre.

## Choix et confirmation
- Dev = 2002-2016 (début de F0). Candidat = meilleur Sharpe de P1/P2 si Sharpe dev ≥ 0,80 ET ≥ Sharpe de F0 seul + 0,20.
- Zone B (2017-2021, une fois) : passe si Sharpe ≥ 0,50 ET ≥ Sharpe de F0 seul sur B. Deflated Sharpe (N = 101) rapporté.
- Zone C (2022-04/2026, une fois, si B passe) : Sharpe > 0, comparé à F0 seul.
- Réserve écrite d'avance : ces facteurs sont publiés depuis 1993-2015 ; la littérature montre une baisse après publication
  (McLean-Pontiff 2016) et la valeur a fortement perdu en 2018-2020.
