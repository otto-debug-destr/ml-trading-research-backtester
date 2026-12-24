# Protocole « phase 4 : effets de calendrier et d'annonce sur les indices » — figé le 28/11/2026, AVANT tout résultat

Suite des phases précédentes (28/11). Code : `mlintra/calendrier_phase4.py`.
Données : clôtures journalières Yahoo (^GSPC, ^NDX, ^GDAXI, ^N225), coupées avant le 01/05/2026 dès la lecture.
Dates d'annonce : fichiers CPI / NFP / FOMC programmés 2005-2026 (BLS, Fed).
Coûts : 1 spread aller-retour par trade = spread médian Dukascopy × multiplicateur v1.5 (S&P 1,01 bp ; Nasdaq 0,46 ;
DAX 1,08 × 1,094 ; Nikkei 1,28 × 2,453) ; swap d'achat par nuit calendaire = (taux de la devise + marge broker mesurée)/365
(USD : DFF ; EUR : ECBDFR ; JPY : taux OCDE, décalages phase 2). Dividendes ignorés (prudent). Taille : 1× le capital par
trade, panier à poids égaux quand plusieurs indices.

## Essais (N cumulé = 89 + 3 = 92), paramètres des papiers
- **E1 tournant du mois** (Lakonishok-Smidt 1988 ; McConnell-Xu 2008) : achat des 4 indices à la clôture de l'avant-dernier
  jour de bourse du mois, vente à la clôture du 3e jour de bourse du mois suivant (4 séances tenues).
- **E2 FOMC** (Lucca-Moench 2015, version clôture à clôture) : achat du S&P 500 à la clôture de la veille d'une réunion
  programmée, vente à la clôture du jour de la réunion.
- **E3 jours d'annonce** (Savor-Wilson 2013) : achat du S&P 500 à la clôture de la veille d'un jour CPI, NFP ou FOMC,
  vente à la clôture du jour d'annonce.

## Choix et confirmation
- Dev = 2005-2016 (données Yahoo complètes). Candidat = meilleur Sharpe net de dev **si** Sharpe ≥ 0,40 **et** t ≥ 2.
- Zone B (2017-2021, une fois) : Sharpe net > 0,30 et Sharpe coûts ×2 > 0 ; t et Deflated Sharpe (N = 92) rapportés.
- Zone C (2022-04/2026, une fois, si B passe) : Sharpe net > 0.
- Réserve : E2 est connu pour s'affaiblir après 2015 ; E1 est l'effet le plus ancien et le plus répliqué.
