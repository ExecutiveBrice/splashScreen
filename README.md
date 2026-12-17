# SplashScreen

SplashScreen diffuse des images et des vidéos en boucle sur un écran et permet d’alimenter la file depuis un téléphone ou un ordinateur connecté au même Wi-Fi. Le lecteur conserve les proportions des médias. Les bandes inutilisées restent noires.

## Diffusion automatique sur Raspberry Pi

Branchez l’écran en HDMI au Raspberry Pi et ouvrez un terminal dans le bureau de Raspberry Pi OS avec Labwc. Si vous avez démarré le serveur manuellement, arrêtez-le avant l’installation. Depuis le répertoire du projet, installez le lecteur avec le compte qui ouvrira le bureau.

```sh
sudo apt update
sudo apt install python3-venv python3-tk ffmpeg
sh scripts/install-kiosk.sh
```

Le script demande `sudo` pour installer le service web qui démarre avec le Pi. Le serveur tourne sous le compte du kiosque et écoute sur le port HTTP 80. Le lecteur natif ouvre le diaporama en plein écran dès l’ouverture du bureau et lit les médias enregistrés sur le Pi, même si le Wi-Fi ou le serveur web est indisponible. Pour mettre à jour une installation existante, relancez `sh scripts/install-kiosk.sh` depuis le même compte.

Le lecteur utilise Tk. Raspberry Pi OS avec Labwc prend en charge les applications Tk via XWayland. [Documentation Raspberry Pi](https://www.raspberrypi.com/news/a-new-release-of-raspberry-pi-os/)

Dans les réglages de Raspberry Pi OS, activez la connexion automatique au bureau et désactivez la mise en veille de l’écran pour que le kiosque démarre seul et reste visible. [Connexion automatique](https://www.raspberrypi.com/documentation/computers/configuration.html#require-a-password-from-startup) · [Mise en veille de l’écran](https://www.raspberrypi.com/documentation/computers/configuration.html#configure-screen-blanking)

Pour interrompre le kiosque pendant la session, exécutez `systemctl --user stop splashscreen-kiosk.service`. Pour le relancer, utilisez `systemctl --user start splashscreen-kiosk.service`.

## Ajouter des images et des vidéos via le Wi-Fi

Sur un appareil relié au même Wi-Fi et compatible mDNS, ouvrez `http://raspberrypi.local/` si le Pi porte son nom par défaut. La commande `hostname -s` affiche le nom à utiliser avant `.local`. Pour obtenir `http://splashscreen.local/`, réglez le nom d’hôte du Pi sur `splashscreen` dans les paramètres de Raspberry Pi OS ou avec `sudo raspi-config`. Avahi publie automatiquement ce nom sur le réseau local. [Documentation Raspberry Pi](https://www.raspberrypi.com/documentation/computers/remote-access.html#resolve-raspberrypilocal-with-mdns)

Si le nom `.local` ne se résout pas sur votre appareil, ouvrez `http://ADRESSE_IP_DU_PI/`. La commande `hostname -I` affiche les adresses du Pi.

Sélectionnez un ou plusieurs fichiers ou déposez-les dans la zone d’envoi. Ils rejoignent la fin de la file dans l’ordre de sélection. Pendant la diffusion, le lecteur suspend le carrousel et passe les nouveaux médias en priorité, dans l’ordre d’arrivée. Il reprend ensuite le média interrompu.

- Images JPEG, PNG, WebP et GIF jusqu’à 20 Mio et 32 mégapixels. Chaque nouvelle image s’affiche 10 secondes en priorité.
- Vidéos MP4 (H.264) et WebM (VP8 ou VP9) jusqu’à 50 Mo (50 000 000 octets). Les vidéos sont lues en entier, sans son.

Le Raspberry Pi rejoint le Wi-Fi via les réglages de son système. SplashScreen écoute sur le réseau local et donne accès à l’ajout de médias à tout appareil capable de joindre son port HTTP. Utilisez-le sur un réseau de confiance.

## Lancer le lecteur à la main

Sur un ordinateur avec Python 3.11 ou supérieur et Tk, exécutez ces commandes depuis le répertoire du projet. Installez FFmpeg (commandes `ffmpeg` et `ffprobe`) pour prendre en charge les vidéos.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python player.py
```

Appuyez sur **Échap** pour fermer le lecteur lancé à la main. Pour ouvrir l’interface de gestion, activez le même environnement virtuel dans un second terminal, lancez `python main.py` et ouvrez `http://localhost:8000/`.

Par défaut, chaque image reste à l’écran huit secondes. En mode manuel, passez à cinq secondes avec `python player.py --duration 5`. Les médias et l’ordre de passage sont conservés dans `data/images.sqlite3`, y compris après un redémarrage. Si vous utilisez `--data-dir`, indiquez le même dossier au lecteur et au serveur.
