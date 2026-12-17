#!/bin/sh
set -eu

if [ "$(uname -s)" != Linux ] || [ "$(id -u)" -eq 0 ]; then
    echo "Lancez ce script depuis le compte graphique sur Raspberry Pi OS, sans sudo." >&2
    exit 1
fi

for command in python3 systemctl systemd-escape sudo ffmpeg ffprobe; do
    if ! command -v "$command" >/dev/null 2>&1; then
        echo "Commande manquante : $command. Consultez le README pour les prérequis." >&2
        exit 1
    fi
done
if ! systemctl --user show-environment >/dev/null; then
    echo "Ouvrez une session avec le compte qui affichera le diaporama." >&2
    exit 1
fi

project=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
config_dir=${XDG_CONFIG_HOME:-"$HOME/.config"}
install_dir="$HOME/.local/share/splashscreen"
project_link="$install_dir/project"
systemd_dir="$config_dir/systemd/user"
autostart_dir="$config_dir/autostart"
server_service=$(systemd-escape --template=splashscreen-server@.service -- "$(id -un)")

if [ -e "$project_link" ] && [ ! -L "$project_link" ]; then
    echo "Libérez l’emplacement $project_link avant de poursuivre." >&2
    exit 1
fi

if [ ! -x "$project/.venv/bin/python" ]; then
    python3 -m venv "$project/.venv"
fi
if ! "$project/.venv/bin/python" -c 'import tkinter'; then
    echo "Installez python3-tk pour le lecteur HDMI." >&2
    exit 1
fi
"$project/.venv/bin/python" -m pip install -r "$project/requirements.txt"

mkdir -p "$install_dir" "$systemd_dir" "$autostart_dir"
ln -sfnT "$project" "$project_link"
install -m 644 "$project/deploy/splashscreen-kiosk.service" "$systemd_dir/"
install -m 644 "$project/deploy/splashscreen-kiosk.desktop" "$autostart_dir/"

sudo install -m 644 "$project/deploy/splashscreen-server@.service" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable "$server_service"
sudo systemctl restart "$server_service"

systemctl --user daemon-reload
if [ -f "$systemd_dir/splashscreen-server.service" ]; then
    systemctl --user disable --now splashscreen-server.service
fi
if [ -n "${DISPLAY:-}" ] && [ -z "${SSH_CONNECTION:-}" ]; then
    systemctl --user import-environment DISPLAY XAUTHORITY
    systemctl --user restart splashscreen-kiosk.service
fi

echo "SplashScreen démarrera à la prochaine ouverture du bureau."
echo "Adresse sur le réseau local (mDNS) : http://$(hostname -s).local/"
