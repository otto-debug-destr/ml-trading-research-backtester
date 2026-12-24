# Examen final F0 — fenêtre scellée mai-oct. 2026 — figé le 28/11/2026 AVANT téléchargement des données

Accord écrit donné le 28/11/2026. Joué UNE seule fois, aucune relance, aucun changement après coup.

- Règle : F0 exactement comme en phase 7 (`mlintra/futures_larges_phase7.py`, sha du protocole phase 7 inchangé) :
  14 futures Yahoo, momentum 12 mois, fin de mois, risque égal 0,25 %, 2 bps/aller-retour.
- Données : téléchargées le jour de l'examen dans `algo-donnees/examen_F0_2026/` (clôtures jusqu'au 30/10/2026 inclus) ;
  taux DFF, ECBDFR, OCDE JPY/AUD jusqu'au 31/10/2026 pour la correction du portage.
- Fenêtre jugée : P&L journalier du 01/05/2026 au 31/10/2026 (6 trades mensuels par marché, entrées fin avril → fin septembre).
- **Critère de réussite (les deux) : P&L net cumulé > 0 ET P&L corrigé du portage > 0 sur la fenêtre.**
- Rapportés sans critère : Sharpe annualisé (6 mois : très bruité), P&L par classe, P&L par mois, coûts ×2.
- Réserve écrite d'avance : 6 mois est trop court pour juger un Sharpe de 0,5 ; même parfait, un échec ou une réussite
  sur 6 mois reste peu informatif (écart-type du Sharpe ≈ 1,4 sur 6 mois).
