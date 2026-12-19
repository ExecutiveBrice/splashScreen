#!/bin/sh
set -eu

mode=${1:-}
if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$mode" != --lite ]; }; then
    echo "Utilisation : sh scripts/install-kiosk.sh [--lite]" >&2
    exit 1
fi

if [ "$(uname -s)" != Linux ] || [ "$(id -u)" -eq 0 ]; then
    echo "Lancez ce script depuis le compte du kiosque sur Raspberry Pi OS, sans sudo." >&2
    exit 1
fi

for command in python3 systemctl systemd-escape sudo curl ffmpeg ffprobe; do
    if ! command -v "$command" >/dev/null 2>&1; then
        echo "Commande manquante : $command. Consultez le README pour les prérequis." >&2
        exit 1
    fi
done
if ! command -v chromium >/dev/null 2>&1 && ! command -v chromium-browser >/dev/null 2>&1; then
    echo "Installez Chromium pour le kiosque SplashScreen." >&2
    exit 1
fi
if [ "$mode" = --lite ]; then
    for command in Xorg lightdm openbox xset; do
        if ! command -v "$command" >/dev/null 2>&1 && [ ! -x "/usr/sbin/$command" ]; then
            echo "Commande manquante : $command. Installez les paquets du mode Lite indiqués dans le README." >&2
            exit 1
        fi
    done
fi
if ! systemctl --user show-environment >/dev/null; then
    echo "Reconnectez-vous avec le compte du kiosque pour ouvrir une session systemd utilisateur." >&2
    exit 1
fi

project=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
config_dir=${XDG_CONFIG_HOME:-"$HOME/.config"}
install_dir="$HOME/.local/share/splashscreen"
project_link="$install_dir/project"
systemd_dir="$config_dir/systemd/user"
autostart_dir="$config_dir/autostart"
kiosk_user=$(id -un)
server_service=$(systemd-escape --template=splashscreen-server@.service -- "$kiosk_user")

if [ -e "$project_link" ] && [ ! -L "$project_link" ]; then
    echo "Libérez l’emplacement $project_link avant de poursuivre." >&2
    exit 1
fi

if [ ! -x "$project/.venv/bin/python" ]; then
    python3 -m venv "$project/.venv"
fi
"$project/.venv/bin/python" -m pip install -r "$project/requirements.txt"

mkdir -p "$install_dir" "$systemd_dir"
ln -sfnT "$project" "$project_link"
install -m 644 "$project/deploy/splashscreen-kiosk.service" "$systemd_dir/"
if [ "$mode" != --lite ]; then
    mkdir -p "$autostart_dir"
    install -m 644 "$project/deploy/splashscreen-kiosk.desktop" "$autostart_dir/"
fi

sudo install -m 644 "$project/deploy/splashscreen-server@.service" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable "$server_service"
sudo systemctl restart "$server_service"

systemctl --user daemon-reload
if [ -f "$systemd_dir/splashscreen-server.service" ]; then
    systemctl --user disable --now splashscreen-server.service
fi
if [ "$mode" = --lite ]; then
    sudo install -D -m 755 "$project/deploy/splashscreen-lite-session.sh" /usr/local/bin/splashscreen-lite-session
    sudo install -D -m 644 "$project/deploy/splashscreen-lite.desktop" /usr/share/xsessions/splashscreen-lite.desktop
    sudo install -d -m 755 /etc/splashscreen
    sudo tee /etc/splashscreen/lightdm.conf >/dev/null <<EOF
[LightDM]
sessions-directory=/usr/share/xsessions

[Seat:seat0]
xserver-command=X -nocursor
greeter-session=lightdm-gtk-greeter
user-session=splashscreen-lite
autologin-user=$kiosk_user
autologin-user-timeout=0
autologin-session=splashscreen-lite
allow-guest=false
EOF
    sudo /usr/sbin/lightdm --config=/etc/splashscreen/lightdm.conf --show-config
    sudo install -D -m 644 "$project/deploy/90-splashscreen-lightdm.conf" \
        /etc/systemd/system/lightdm.service.d/90-splashscreen.conf
    sudo systemctl daemon-reload
    sudo systemctl enable lightdm.service
    sudo systemctl set-default graphical.target
    echo "Redémarrez le Pi pour ouvrir automatiquement la session du kiosque sur HDMI."
else
    if { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; } && [ -z "${SSH_CONNECTION:-}" ]; then
        systemctl --user import-environment DISPLAY XAUTHORITY WAYLAND_DISPLAY
        systemctl --user restart splashscreen-kiosk.service
    fi
    echo "SplashScreen démarrera à la prochaine ouverture du bureau."
fi
echo "Adresse sur le réseau local (mDNS) : http://$(hostname -s).local/"
