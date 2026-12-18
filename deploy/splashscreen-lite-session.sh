#!/bin/sh
set -eu

xset s off
xset s noblank
xset -dpms || :
systemctl --user unset-environment WAYLAND_DISPLAY
systemctl --user import-environment DISPLAY
if [ -n "${XAUTHORITY:-}" ]; then
    systemctl --user import-environment XAUTHORITY
else
    systemctl --user unset-environment XAUTHORITY
fi

openbox &
wm=$!
trap 'systemctl --user stop splashscreen-kiosk.service; kill "$wm" 2>/dev/null || :' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
systemctl --user restart splashscreen-kiosk.service
wait "$wm"
