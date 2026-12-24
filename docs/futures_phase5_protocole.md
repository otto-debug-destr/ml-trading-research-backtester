# Protocole « phase 5 : même signal, instrument futures » — figé le 28/11/2026, AVANT tout résultat

Constat des phases 1-4 : le momentum a un Sharpe brut de 0,61 (2012-2026) mais les marges de swap CFD broker
(1,7 à 11 %/an par côté) l'annulent. Hypothèse : avec des contrats à terme (pas de marge de financement ; le portage est
inclus dans le prix du contrat), les règles de tendance redeviennent rentables. Code : `mlintra/futures_phase5.py`.

## Coûts « futures »
Spread Dukascopy × multiplicateur v1.5 et commission v1.5 (inchangés, prudents pour des micro-futures liquides) ;
portage = sens × portage historique (phase 2) ; **marge de swap = 0**. Roulement des contrats non modélisé
(coût ≈ 1 spread par trimestre, couvert par le test coûts ×2).

## Essais (N cumulé = 92 + 4 = 96)
R0 (momentum 12 mois), R2 (tendance si portage ≥ 0), S1 (momentum transversal), S4 (tendance + portage), définis comme
en phases 2-3, sans aucun changement.

## Choix et confirmation
- Dev = Sharpe net 2009-2016. Candidat = meilleur **si** Sharpe ≥ 0,40 ; sinon fin.
- Zone B (2017-2021, une fois pour cette famille) : Sharpe > 0,30 et coûts ×2 > 0 ; t, Deflated Sharpe (N = 96) rapportés.
  Note : la zone B a déjà été regardée une fois (phase 4, E2 FOMC, autre famille) ; c'est le 2e regard sur B.
- Zone C si B passe : Sharpe > 0.
- Contrainte pratique notée d'avance : 10 micro-futures demandent ≈ 10 à 15 k$ de dépôt de garantie.
