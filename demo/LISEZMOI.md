# SE_A en démo MT5 — déploiement (étape 2)

Code : `pont.py` (client du pont MT5), `calendrier.py` (horaires / fériés), `se_a.py` (boucle), `journal.py`
(journaux). Résultats sur le VPS : `~/algo-demo/resultats/demo/` (`journal_couts.csv`, `incidents.csv`,
`decisions.csv`, `heartbeat`). État : `~/algo-demo/app/etat.json`. Choix : `CHOIX.md`.

Tests (sur le Mac, pont simulé, aucun réseau) :
`cd ~/projets/algo-ia && .venv/bin/python -m pytest demo/tests -q`

## Déploiement en 6 commandes (depuis le Mac)

```bash
# 1. dossiers sur le VPS
ssh mon-vps 'mkdir -p ~/algo-demo/app ~/algo-demo/resultats/demo'
# 2. copie du code (ni tests ni identifiants)
cd ~/projets/algo-ia/demo && scp pont.py calendrier.py journal.py se_a.py broker.json requirements.txt se-a-demo.service mon-vps:~/algo-demo/app/
# 3. dépendances épinglées dans le venv de l'hôte
ssh mon-vps '~/algo-demo/.venv/bin/pip install -r ~/algo-demo/app/requirements.txt'
# 4. vérification à blanc (lecture seule : compte DÉMO ? aucun ordre)
ssh mon-vps 'cd ~/algo-demo/app && ~/algo-demo/.venv/bin/python -c "import pont, calendrier; p = pont.Pont(); p.connecter(); print(\"DEMO:\", p.est_demo(), p.trading_autorise())"'
# 5. service systemd (redémarrage auto ; code 3 = compte non démo = pas de relance)
ssh mon-vps 'cp ~/algo-demo/app/se-a-demo.service /etc/systemd/system/ && systemctl daemon-reload && systemctl enable --now se-a-demo'
# 6. contrôle
ssh mon-vps 'systemctl status se-a-demo --no-pager | head -5; cat ~/algo-demo/resultats/demo/heartbeat; tail -3 ~/algo-demo/resultats/demo/decisions.csv'
```

La commande 4 doit afficher `DEMO: True (True, '')`. Si elle affiche `False`, ne pas lancer la 5.

Au premier lancement (lundi 23/11 en journée), le jour déjà entamé est noté `premier_demarrage_apres_fenetre`
(sans incident). Premier trade : lundi 19:00 New York = mardi 24/11 00:00 UTC, sortie 07:30 Londres = 07:30 UTC.
Pas d'entrée mercredi 25 et jeudi 26 au soir (Thanksgiving et lendemain).

Une seule instance à la fois (verrou `~/algo-demo/app/se_a.lock`) : ne pas lancer `se_a.py` à la main pendant
que le service tourne (il refuserait de démarrer, code 4).

Suivi : `ssh mon-vps 'journalctl -u se-a-demo -n 50 --no-pager'`. Arrêt : `ssh mon-vps 'systemctl stop se-a-demo'`
(une position ouverte garde son SL côté broker ; au redémarrage elle est reprise et fermée à l'heure, ou tout de
suite avec « sortie tardive » si l'heure est passée).
