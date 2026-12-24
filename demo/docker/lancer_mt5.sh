#!/bin/bash
# Lance le conteneur MT5 sur le VPS. Ports publiés UNIQUEMENT sur 127.0.0.1 (accès par tunnel SSH), réseau Docker
# dédié (les autres conteneurs ne joignent ni le pont ni le VNC). Le .env du broker n'est NI copié dans l'image NI
# monté dans le conteneur : seul le code Python de l'hôte le lit.
set -eu
# PALIER (décision du 20/11/2026, MT5 « debugger found » sous Wine 10) :
#   0 = rien ; 1 = --cap-add SYS_PTRACE (seccomp par défaut) ; 2 = palier 1 + seccomp=unconfined (isolation affaiblie)
PALIER="${PALIER:-0}"
case "$PALIER" in
  0) EXTRA=() ;;
  1) EXTRA=(--cap-add SYS_PTRACE) ;;
  2) EXTRA=(--cap-add SYS_PTRACE --security-opt seccomp=unconfined) ;;
  *) echo "PALIER inconnu"; exit 1 ;;
esac
D="$HOME/algo-demo"
S="$D/secrets/vnc_password"
test -s "$S" || { echo "secrets/vnc_password manquant"; exit 1; }
chown 1000:1000 "$S" && chmod 400 "$S"          # lisible par l'utilisateur mt5 (uid 1000) du conteneur, seulement lui
docker network inspect mt5net >/dev/null 2>&1 || docker network create mt5net >/dev/null
docker rm -f mt5 2>/dev/null || true
docker run -d --name mt5 \
  --network mt5net \
  --restart unless-stopped --stop-timeout 30 \
  --memory 1200m --memory-swap 2400m \
  "${EXTRA[@]}" \
  -p 127.0.0.1:5901:5900 \
  -p 127.0.0.1:8001:8001 \
  -v mt5_wine:/home/mt5/.wine \
  -v "$S:/run/secrets/vnc_password:ro" \
  algo-demo/mt5:2
