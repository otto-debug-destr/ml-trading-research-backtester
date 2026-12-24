#!/bin/bash
# Démarre : écran virtuel, gestionnaire de fenêtres, VNC (mot de passe obligatoire), MT5, pont Python restreint.
set -u
trap 'echo "arrêt demandé : fermeture propre de Wine"; wineserver -k; wineserver -w; exit 0' TERM INT
rm -f /tmp/.X1-lock /tmp/.X11-unix/X1
S=/run/secrets/vnc_password
if [ ! -r "$S" ] || [ ! -s "$S" ]; then echo "ERREUR : $S illisible ou vide (VNC sans mot de passe refusé)"; exit 1; fi
if [ "$(cat /home/mt5/image_version)" != "$(cat "$WINEPREFIX/.image_version" 2>/dev/null)" ]; then
  echo "ATTENTION : le volume mt5_wine vient d'une autre version de l'image (Python/paquets/MT5 non mis à jour)."
  echo "            Pour repartir de l'image : docker volume rm mt5_wine (il faudra se reconnecter au compte démo)."
fi
# Le pont est recopié à chaque démarrage (le volume du préfixe Wine garde sinon l'ancienne version)
mkdir -p "$WINEPREFIX/drive_c/bridge" && cp -f /home/mt5/bridge-src/bridge.py "$WINEPREFIX/drive_c/bridge/bridge.py"
Xvfb :1 -screen 0 1280x800x16 -nolisten tcp &
sleep 2
openbox &
x11vnc -display :1 -passwdfile "$S" -forever -shared -rfbport 5900 -quiet -noxdamage &
# Garde-fou clics : une fenêtre « InputOnly » plein écran visible pendant 2 contrôles de suite (6 s) est retirée.
(
  vu=""
  while sleep 3; do
    b=""
    for w in $(xwininfo -root -children 2>/dev/null | grep -oE "^ +0x[0-9a-f]+"); do
      i=$(xwininfo -id "$w" 2>/dev/null)
      echo "$i" | grep -q "Class: InputOnly" && echo "$i" | grep -q "IsViewable" \
        && echo "$i" | grep -q -- "-geometry 1280x800+0+0" && b="$b $w"
    done
    for w in $b; do case " $vu " in *" $w "*) xdotool windowunmap "$w" && echo "fenêtre bloquante $w retirée";; esac; done
    vu="$b"
  done
) &
wine 'C:\Program Files\MetaTrader 5\terminal64.exe' &
sleep 20
wine 'C:\Python311\python.exe' 'C:\bridge\bridge.py' &
# Si un des processus s'arrête, le conteneur s'arrête (Docker le relance : --restart unless-stopped)
wait -n
echo "un processus s'est arrêté ; arrêt du conteneur pour redémarrage"
wineserver -k
exit 1
