# Choix faits pour l'étape 2 (autonomie complète : option la plus prudente à chaque fois)

Date : 23/11/2026.

## Ordres et sécurité
1. **Contrôle DÉMO dans le pont lui-même** (`Pont._envoyer`, unique point d'envoi) : `trade_mode == ACCOUNT_TRADE_MODE_DEMO`
   relu juste avant CHAQUE `order_send` (ouverture ET fermeture). Concours (1) et réel (2) refusés. Aussi contrôlé au
   démarrage et à chaque reconnexion. Échec -> `CompteNonDemo` -> incident `compte_non_demo` + code de sortie 3.
2. **Requête d'ordre envoyée en tuple de paires**, pas en dict : testé le 23/11 avec rpyc 6.0.2, un dict passe par
   référence et `dict(requete)` du pont plante (« sequence element #0 has length 6 »). Pas besoin de toucher
   `bridge.py` (aucune reconstruction d'image nécessaire pour l'étape 2).
3. **Écriture AVANT l'envoi** (`etat.json` : jour marqué traité + infos de la tentative) : si le service meurt
   pendant l'envoi, il ne renvoie jamais d'ordre ce jour-là ; la position éventuelle est reprise depuis le broker.
4. **Anti-doublon à 3 niveaux** : etat.json, positions magic du broker, et deals d'entrée magic depuis 19:00 NY
   (couvre une position déjà sortie par le stop). Une position magic en trop serait fermée immédiatement (incident).
5. **Entrée refusée par le broker (requote...) : pas de nouvel essai ce jour-là** (incident `entree_refusee`).
6. **Position étrangère (autre magic) sur XAUUSD+ : pas d'entrée** (incident) ; les autres symboles sont ignorés.
7. **Position magic sans SL** (impossible en principe) : fermeture immédiate + incident `sans_sl`.
8. Ouverture refusée si SL absent, nul, NaN ou au-dessus du prix (`SLManquant`), volume hors [0,01 ; 2,00] lot ou
   pas multiple de 0,01 (voir « Taille »), magic/symbole
   inattendus. Seuls les ACHATS sont ouverts ; la fermeture vise la position par son ticket.
9. SL = **ask (prix demandé) − 3 × ATR14 H1**, arrondi vers le bas au pas de prix ; si trop près
   (< `trade_stops_level` = 20 points sous le bid), abaissé juste en dessous (note dans le journal).
10. `trading_autorise` exige : terminal connecté, `terminal_info.trade_allowed`, pas de `tradeapi_disabled`,
    `account_info.trade_allowed` et `trade_expert`. Sinon incident et aucun ordre (entrée comme sortie).

## Horaires
11. Heure courante = **dernier tick vivant du broker − écart attendu (NY + 7 h)** + temps écoulé depuis sa réception.
    « Vivant » = `time_msc` a changé depuis l'observation précédente il y a moins de 60 s (un tick figé du vendredi
    ne sert jamais d'horloge). Sinon repli sur l'horloge système (NTP).
12. Écart mesuré (tick − horloge NTP) comparé à l'attendu à ± 90 s, **à chaque tick vivant** ; s'il diffère :
    incident `ecart_serveur` (une fois par jour) et aucune entrée.
13. **NTP vérifié** (`timedatectl show -p NTPSynchronized`) avant chaque entrée (re-test toutes les 10 min, 1 min si
    faux) ; non synchronisé -> pas d'entrée + incident `ntp`.
14. Fenêtre d'entrée **[19:00, 19:10) NY**. Dépassée : incident `jour_manque`, SAUF (a) tout premier lancement
    (pas d'etat.json) dont la fenêtre était DÉJÀ FINIE au lancement du processus -> `premier_demarrage_apres_fenetre`
    sans incident (déploiement du 23/11 en journée) ; une fenêtre qui commence après le lancement n'est jamais
    exemptée (correctif D6), (b) marché fermé : tick vu FIGÉ (même `time_msc` depuis > 60 s) au dernier cycle de la
    fenêtre, et ce cycle a eu lieu dans ses 2 dernières minutes -> ligne `non_entre_marche_ferme`, comme le backtest
    qui n'a pas de bougie. « Horloge en cours d'établissement » (juste après un démarrage, tick pas encore vu changer)
    n'est PAS « marché fermé » : le jour est noté manqué (correctif D5).
15. Jours de trading : lundi-vendredi (entrée du dimanche 19:00 NY = jour du lundi). Vendredi 19:00 NY = samedi :
    pas d'entrée (`week_end`).
16. Sortie « tardive » = ordre de sortie envoyé plus de **1 min** après 07:30 Londres (deux essais à 30 s ; avant :
    10 min, correctif D9). Incident `sortie_tardive` à chaque fois. Le trade reste au journal (`sortie_tardive = 1`,
    P&L et contrôle du P&L gardés) mais ses coûts de sortie et aller-retour sont laissés VIDES dans le journal même ;
    les valeurs mesurées sont dans `*_info_tardive` (correctif D13).
17. Fermeture refusée : nouvel essai toutes les 30 s (sans risque de doublon : fermeture par ticket), incident
    `fermeture_refusee` au plus une fois par ticket et par heure. Marché fermé (tick figé ou symbole non FULL) :
    AUCUN envoi, un seul incident `sortie_marche_ferme`, fermeture à la réouverture (correctif D8). Juste après un
    démarrage, la sortie attend que le tick ait bougé une fois (≈ 5 s).
18. Heure serveur ambiguë (heure répétée au retour à l'heure d'hiver US, dimanche 01:00-02:00 NY, marché fermé) :
    premier instant retenu.

## Filtres et indicateurs
19. Spread : médiane du champ `spread` des bougies M5 dont l'ouverture est dans les **20 derniers jours calendaires**
    (≈ 3 900 bougies), × point. Test **une seule fois**, au premier essai dans la fenêtre : si spread courant > 3 ×
    médiane -> pas d'entrée ce jour (pas de nouvel essai à 19:05 : la règle du backtest est « à 19:00 »).
    Moins de 1 000 bougies M5 -> pas d'entrée + incident.
20. ATR14 H1 : récurrence de Wilder identique à `xau/contexte.atr_rma` (test d'égalité), sur les bougies H1
    **clôturées** (ouverture + 1 h ≤ maintenant serveur), 1 000 bougies, minimum 100 sinon pas d'entrée.
21. ATR relatif M15 du modèle de coûts : même calcul que `gold/couts.atr_relatif_m15` (test d'égalité), sur les
    bougies M15 du broker (1 500).

## Journal
22. Signes : commission / frais / swap = valeurs du broker (négatif = payé). Coût réel par once =
    demi-spreads + glissements − (commission + frais)/onces − swap/onces ; contrôle sur chaque trade :
    P&L net recalculé (milieux et coût) − P&L net du broker (deals) ; écart > 0,01 $ -> incident `recalcul_pnl`.
23. Base du modèle = **spread broker observé à l'envoi, converti en spread Dukascopy équivalent** (spread broker /
    0,556), colonne `base_modele = spread_broker_observe_converti_dukascopy` (correctif D11). Raison : le 0,556 de
    `gold/couts.py` (= 0,35 / 0,63, `strategies/xau_intraday_*_broker.py`) sert justement à passer d'un spread
    Dukascopy à un spread broker ; l'appliquer à un spread déjà broker le comptait deux fois (modèle sous-estimé de
    0,044 $/once A/R à 0,10 $ de spread). La composante spread du modèle vaut donc le demi-spread broker observé :
    l'écart réel − modèle porte sur glissement, commission et swap. Le facteur 0,556 lui-même ne se valide qu'en
    comparant, dans le rapport, au spread Dukascopy des mêmes jours (téléchargé après coup). La lecture littérale du
    cahier des charges (0,556 × spread broker) reste dans `cout_modele_litteral_usd_once`, pour information.
24. Les cas « pas d'entrée » (spread, marché fermé) sont une ligne de `journal_couts.csv` avec
    `statut = non_entre_*` et coûts vides (le rapport filtre `statut == trade`). Chaque jour de trading a aussi une
    ligne dans `decisions.csv`.
25. Sortie par le stop : prix demandé = SL, glissement = SL − exécuté (`glissement_stop_usd`) ; spread de sortie =
    tick relu au constat si le constat a lieu < 60 s après l'exécution (`statut_cout_sortie =
    approximatif_spread_au_constat`), sinon `cout_sortie_indisponible`. Fermeture externe : `cout_sortie_indisponible`.
    Dans tous les cas : commission/once, swap/once et P&L recontrôlé par les prix exécutés (`base_recalcul =
    prix_executes`), incident `recalcul_pnl` si écart > 0,01 $ (correctif D14).

## Installation
26. Dépendances : rpyc/plumbum (déjà là), **holidays 0.108** (même version que le venv du backtest, pour une liste
    de fériés identique) + python-dateutil/six. Ni pandas ni numpy. Tout dans `~/algo-demo/.venv`.
27. Seule chose installée hors `~/algo-demo` et Docker : l'unité systemd `/etc/systemd/system/se-a-demo.service`.
28. Pas d'alerte téléphone installée (non prévu dans cette version).
29. `Dockerfile` : HEALTHCHECK corrigé (`'[t]erminal64.exe'`, `'[b]ridge.py'`) ; vérifié dans le conteneur : le
    nouveau motif trouve les deux processus, l'ancien jamais (statut actuel « unhealthy » à tort). Effet après
    reconstruction de l'image seulement.

## Correctifs après révision (23/11/2026, 14 défauts, tests dans `tests/test_defauts.py`)
30. **Une seule instance** (D1) : `main()` prend un verrou `fcntl.flock` exclusif non bloquant sur
    `~/algo-demo/app/se_a.lock` ; déjà pris -> message clair, aucune action, code de sortie **4** (systemd relance
    toutes les 30 s : le service reprend dès que l'autre instance s'arrête). En plus, juste avant l’achat : nouvelle lecture
    de `etat.json` sur disque (`dernier_jour`, `position`), des positions magic et des deals d'entrée ; l'un d'eux
    montre une entrée -> aucun ordre (incident `autre_instance` ou `position_apparue`).
31. **Identifiants** (D2) : le login est nettoyé (espaces, guillemets, commentaire `# ...`) et contrôlé EN LOCAL
    (`isdigit`) avant l'appel ; message fixe sans la valeur. Une exception du pont pendant `login` n'est jamais
    recopiée (seulement son type). Mot de passe : seuls des guillemets englobants sont retirés.
32. **account_info illisible** (D3 : None, vide, `trade_mode` absent) -> `ErreurPont` : aucun ordre, nouvel essai au
    cycle suivant, pas de code 3. `trade_mode` lu et ≠ DEMO -> code 3 comme avant. Contrôle toujours fait avant
    chaque envoi. Si l'achat échoue AVANT `order_send` (compteur d'envois inchangé), le jour est rouvert (incident
    `envoi_annule`) pour un nouvel essai dans la fenêtre ; si `order_send` a été appelé sans réponse : pas de nouvel
    essai (incident `envoi_incertain`), la position éventuelle est reprise depuis le broker.
33. **etat.json périmé ou illisible** (D4) : un trade déjà présent dans `journal_couts.csv` (ou égal à
    `dernier_trade`) n'est jamais réécrit (incident `etat_perime`, état vidé). `etat.json` illisible : copie gardée
    (`etat.json.illisible-<horodatage>`), incident `etat_illisible`, la réalité du broker fait foi.
34. **Rollover traversé** (D7) : position encore ouverte à 17:00 NY de son jour -> incident unique
    `rollover_traverse` ; un jour suivant manqué à cause d'elle donne la vraie raison (« position du jour X encore
    ouverte »).
35. **Tick de l'envoi** (D10) : lectures lourdes (M5, H1, M15) d'abord, puis tick relu JUSTE avant `acheter` /
    `fermer_position` ; bid, ask, prix demandé, spread (filtre × 3 refait sur ce tick), SL et `t_envoi` viennent de
    lui ; son heure est journalisée (`t_tick_*_utc`).
36. **Contrôles indépendants de l'identité du P&L** (D12) : cotation renvoyée par `order_send` (ask à l'entrée, bid à
    la sortie) comparée au tick journalisé, incident `cotation_divergente` au-delà de 0,05 $ (si le broker laisse ces
    champs à 0, contrôle indisponible : colonne vide) ; âge de la cotation à l'exécution (`delai_tick_execution_*_s`),
    incident `tick_ancien` au-delà de 10 s.
37. Journal : si l'en-tête d'un CSV existant diffère des colonnes actuelles, l'ancien fichier est renommé
    (`*.ancien-<horodatage>.csv`) au lieu d'être mélangé.
38. Rien de nouveau installé : uniquement du code dans `~/algo-demo/app` (+ le fichier verrou `se_a.lock`).

## Taille (changement du 23/11/2026)
Le cahier des charges imposait 0,01 lot fixe (§ 2 point 3 et § 7). La taille retenue est celle du cadre de backtest :
**2 % du solde perdu si le stop catastrophe est touché**, recalculée à chaque entrée (≈ 0,33 lot avec un stop à 60 $).
- `taille_lots` : lots = 2 % × solde ÷ ((ask + 0,50 $ − SL final) × 100 oz), **arrondi vers le bas** au pas de 0,01 ; SL final =
  après l'ajustement `trade_stops_level`. La marge de 0,50 $ couvre un glissement d'entrée (exécution « market » : `deviation` ignorée) ; risque au stop
  ≤ 2 % hors glissement au stop. `risque_usd_au_stop` journalisé = (prix exécuté − SL) × 100 × volume exécuté.
- Solde = `account_info.balance` lu juste avant l'envoi (le compte démo démarre à 100 000 $) ; illisible -> pas
  d'ordre, nouvel essai au cycle suivant (incident `solde`).
- Plafond dur **2,00 lots** dans le pont (`VOLUME_MAX`, garde-fou si l'ATR est anormalement petit) et plafond
  `volume_max` du broker ; sous 0,01 lot -> pas d'entrée (incident `taille_impossible`), jamais de risque > 2 %.
- Le pont refuse tout volume non fini, booléen, hors bornes ou non multiple de 0,01, à l'ouverture comme à la fermeture.
- Journal : colonnes `solde_entree_usd` et `risque_usd_au_stop` ; `volume_lots`/`onces` suivent la taille réelle.
- Effet sur la mesure : les coûts sont par once (spread, glissement, commission/once, swap/once), donc comparables
  au backtest quelle que soit la taille ; la commission et le swap en $ sont proportionnels au volume.
- Marge : 0,33 lot × 100 oz × 3 600 $ ÷ 500 ≈ 240 $ ; au plafond 2 lots ≈ 1 450 $ : négligeable sur 100 000 $.
- **Exécution partielle (IOC)**, possible dès que la taille dépasse le lot minimum (révision du 23/11) :
  à l'entrée, volume et risque journalisés = volume réellement exécuté ; à la sortie, la ligne du journal n'est écrite
  qu'une fois la position disparue (incident `fermeture_partielle`, reliquat refermé 30 s plus tard, coûts de sortie
  = 1re tentative, tous les deals de sortie agrégés). Testé (`test_fermeture_partielle_*`).
