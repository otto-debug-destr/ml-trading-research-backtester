# Protocole « phase 7 : momentum sur univers futures élargi » — figé le 28/11/2026, AVANT tout résultat

Hypothèse : le momentum n'a pas assez de marchés (10) ; la littérature (Moskowitz-Ooi-Pedersen : 58) tire son Sharpe de la largeur.
Données : futures continus Yahoo (contrat le plus proche raccordé), clôtures journalières, coupés avant le 01/05/2026.
Univers fixé d'avance (financiers + métaux, roulement faible ; marchés liés aux scellés exclus ; début ≤ 2003) :
ZT ZF ZN ZB (obligations US), ES NQ YM (indices US), 6E 6J 6A (devises), GC SI HG PL (métaux) = 14 marchés.
RTY exclu (début 2017). Code : `mlintra/futures_larges_phase7.py`.

## Règles (N cumulé = 97 + 2 = 99)
- **F0** : momentum 12 mois mensuel (signe du rendement 12 mois), entrée/sortie aux clôtures de fin de mois.
- **F1** : momentum transversal (tiers supérieur acheté, tiers inférieur vendu, rendement 12−1 mois en écarts-types).
Taille au risque (sigma EWMA demi-vie 42 j × √21, 0,25 % par trade, plafond 5×).

## Coûts
2 bps du notionnel par aller-retour mensuel (tick + commission de micro/mini-futures, roulement inclus car il tombe
dans la fenêtre mensuelle) ; test coûts ×2. Biais connu : la série raboutée ignore le rendement de roulement
(portage) ; il est faible sur les financiers et les métaux, mais non nul.

## Choix et confirmation
Dev = 2002-2016. Candidat = meilleur de F0/F1 si Sharpe ≥ 0,40 et t ≥ 2. Zone B (2017-2021, une fois ; 3e regard sur B) :
Sharpe > 0,30 et coûts ×2 > 0 ; Deflated Sharpe (N = 99) rapporté. Zone C (2022-04/2026) si B passe : Sharpe > 0.
