# Protocole « phase 9 : F0 en version achat-ou-cash (exécutable en ETF) » — figé le 12/12/2026, AVANT tout résultat

But : rendre F0 exécutable avec un petit capital, chez un courtier ordinaire, sans levier, sans vente à découvert, sans swap.
Règle **F0-LF** : mêmes 14 marchés, même signal (rendement 12 mois en fin de mois) ; si > 0 : position acheteuse,
sinon : rien (cash). Taille : poids inverses à la volatilité passée (sigma de la phase 7), puis **somme des poids ≤ 100 %
du capital** (pas de levier). Coûts : 2 bps par aller-retour mensuel + 0,20 %/an de frais de gestion d'ETF sur la part investie.
Le cash ne rapporte rien dans le calcul (prudent : un vrai compte toucherait un intérêt).
Code : `mlintra/etf_phase9.py`. N cumulé = 102.

Critères : dev 2002-2016 Sharpe ≥ 0,40 ; B 2017-2021 Sharpe > 0,30 ; C 2022-04/2026 Sharpe > 0.
Réserve écrite d'avance : F0 (version achat-vente) a déjà été regardé sur B et C ; F0-LF lui est très corrélé, donc B et C
ne sont pas neufs pour cette variante. Son intérêt est l'exécution, pas une nouvelle preuve statistique.
On rapporte aussi le rendement annuel, la volatilité, la pire baisse et le gain en euros pour 3 500 €.
