#!/bin/sh
set -eu

if [ "$(id -u)" -eq 0 ]; then
    echo "Lancez Chromium sous le compte du kiosque." >&2
    exit 1
fi

if [ -n "${WAYLAND_DISPLAY:-}" ]; then
    platform=wayland
else
    : "${DISPLAY:?Session X11 absente}"
    platform=x11
fi

if command -v chromium >/dev/null 2>&1; then
    browser=chromium
elif command -v chromium-browser >/dev/null 2>&1; then
    browser=chromium-browser
else
    echo "Installez Chromium pour le kiosque SplashScreen." >&2
    exit 1
fi

profile=${RUNTIME_DIRECTORY:?Répertoire du kiosque absent}
url='http://127.0.0.1/player?kiosk=1'
until curl --fail --silent --noproxy 127.0.0.1 --max-time 2 "$url" >/dev/null; do
    sleep 2
done

exec "$browser" --ozone-platform="$platform" --kiosk \
    --autoplay-policy=no-user-gesture-required --no-first-run --noerrdialogs \
    --disable-background-networking --user-data-dir="$profile" --disk-cache-size=16777216 "$url"
