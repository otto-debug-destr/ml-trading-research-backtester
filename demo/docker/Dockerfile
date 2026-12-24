# Image MT5 légère pour le compte DÉMO (20/11/2026).
# Sources officielles uniquement, versions épinglées :
#   - Debian bookworm-slim (digest), wine-staging 11.10 (dl.winehq.org, clé vérifiée par empreinte),
#   - Python 3.11.9 Windows (python.org, sha256 + signature GPG de Steve Dower vérifiées le 20/11/2026),
#   - MetaTrader5 / rpyc / numpy (PyPI, versions épinglées), installateur MT5 de MetaQuotes (download.mql5.com).
# Aucun identifiant broker dans l'image. Pas de KasmVNC : Xvfb + openbox + x11vnc (moins de RAM).
FROM debian:bookworm-slim@sha256:734a72b3d6142a71993b4bc580ca01d8ca687f77a2c422d96a961d3376b179bc

# wine-staging 11.10 : Wine 10.0 stable déclenche « A debugger has been found » (bug WineHQ 58043, corrigé en 11.5/11.6 ;
# MetaQuotes demande au moins 11.7 + Windows 11). 11.10 = dernière staging du dépôt bookworm. Constaté le 20/11/2026.
ARG WINE_VERSION=11.10~bookworm-1
ARG WINEHQ_KEY_FPR=D43F640145369C51D786DDEA76F1A20FF987672F
ARG PY_URL=https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe
ARG PY_SHA256=5ee42c4eee1e6b4464bb23722f90b45303f79442df63083f05322f1785f5fdde
ARG MT5_URL=https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe

ENV DEBIAN_FRONTEND=noninteractive \
    WINEPREFIX=/home/mt5/.wine WINEARCH=win64 WINEDEBUG=-all \
    WINEDLLOVERRIDES="mscoree,mshtml=" DISPLAY=:1 LANG=C.UTF-8

RUN dpkg --add-architecture i386 \
 && apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg xvfb xauth x11vnc openbox procps \
        fonts-liberation cabextract \
 && mkdir -pm755 /etc/apt/keyrings \
 && curl -fsSL https://dl.winehq.org/wine-builds/winehq.key -o /tmp/winehq.key \
 && gpg --show-keys --with-colons /tmp/winehq.key | awk -F: '/^fpr/{print $10; exit}' | grep -qx "$WINEHQ_KEY_FPR" \
 && gpg --dearmor -o /etc/apt/keyrings/winehq-archive.key /tmp/winehq.key \
 && curl -fsSL https://dl.winehq.org/wine-builds/debian/dists/bookworm/winehq-bookworm.sources \
        -o /etc/apt/sources.list.d/winehq-bookworm.sources \
 && apt-get update \
 && apt-get install -y --install-recommends \
        winehq-staging=$WINE_VERSION wine-staging=$WINE_VERSION \
        wine-staging-amd64=$WINE_VERSION wine-staging-i386=$WINE_VERSION \
 && apt-mark hold winehq-staging wine-staging wine-staging-amd64 wine-staging-i386 \
 && apt-get purge -y gnupg && apt-get autoremove -y && apt-get clean && rm -rf /var/lib/apt/lists/* /tmp/winehq.key

RUN useradd -m -u 1000 mt5
USER mt5
WORKDIR /home/mt5

# Préfixe Wine + Python 3.11.9 (vérifié par sha256) + paquets épinglés.
# numpy 1.26.4 et pas 2.x : numpy 2.2 plantait sous Wine 10.0 (ucrtbase.dll.crealf non implémentée, constaté le 20/11/2026).
RUN curl -fsSL "$PY_URL" -o /tmp/py.exe \
 && echo "$PY_SHA256  /tmp/py.exe" | sha256sum -c - \
 && xvfb-run -a sh -c 'wineboot --init && wineserver -w && winecfg -v win11 && wineserver -w \
      && wine /tmp/py.exe /quiet InstallAllUsers=0 TargetDir=C:\\Python311 PrependPath=0 \
           Include_test=0 Include_doc=0 Include_tcltk=0 Include_launcher=0 Include_pip=1 \
      && wineserver -w' \
 && rm /tmp/py.exe \
 && xvfb-run -a sh -c "wine 'C:\\Python311\\python.exe' -m pip install --no-cache-dir --disable-pip-version-check \
        MetaTrader5==5.0.6231 rpyc==6.0.2 plumbum==2.0.2 typing-extensions==4.16.0 numpy==1.26.4 \
      && wine 'C:\\Python311\\python.exe' -c \"import MetaTrader5, rpyc, numpy; print('imports ok', MetaTrader5.__version__, rpyc.__version__, numpy.__version__)\" \
      && winecfg -v win11 && wineserver -w"

# Terminal MT5 (installateur officiel MetaQuotes). EXCEPTION à l'épinglage : MetaQuotes ne publie pas de build figée,
# l'installateur télécharge la build courante (et MT5 se met à jour seul) ; l'empreinte de l'installateur est notée.
# L'installateur lance le terminal à la fin : on attend que le processus terminal64.exe démarre (installation finie,
# 15 min max), puis on arrête Wine (pas d'attente sans fin).
RUN curl -fsSL "$MT5_URL" -o /tmp/mt5setup.exe && sha256sum /tmp/mt5setup.exe \
 && xvfb-run -a sh -c 'wine /tmp/mt5setup.exe /auto & \
      T="$WINEPREFIX/drive_c/Program Files/MetaTrader 5/terminal64.exe"; n=0; \
      while ! pgrep -f "[t]erminal64.exe" >/dev/null && [ $n -lt 180 ]; do sleep 5; n=$((n+1)); done; \
      sleep 30; wineserver -k; wineserver -w; ls -la "$T" && test -f "$T"' \
 && rm -f /tmp/mt5setup.exe && echo "MT5 installé"

# Outils X (paquets Debian officiels) pour retirer la fenêtre invisible plein écran que Wine laisse parfois au-dessus
# de MT5 et qui avale tous les clics (constaté le 20/11/2026 après un redémarrage).
USER root
RUN apt-get update && apt-get install -y --no-install-recommends x11-utils xdotool && rm -rf /var/lib/apt/lists/*
USER mt5

COPY --chown=mt5:mt5 bridge.py /home/mt5/.wine/drive_c/bridge/bridge.py
COPY --chown=mt5:mt5 entrypoint.sh /home/mt5/entrypoint.sh
ARG IMAGE_VERSION=2
RUN cp -a /home/mt5/.wine/drive_c/bridge /home/mt5/bridge-src \
 && echo "$IMAGE_VERSION" > /home/mt5/image_version && cp /home/mt5/image_version /home/mt5/.wine/.image_version

HEALTHCHECK --interval=60s --timeout=10s --start-period=600s --retries=5 \
  CMD pgrep -f '[t]erminal64.exe' >/dev/null && pgrep -f '[b]ridge.py' >/dev/null || exit 1
ENTRYPOINT ["/bin/bash", "/home/mt5/entrypoint.sh"]
