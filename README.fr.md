# Commande web du Quansheng UV-K5

[English](README.md) · [Русский](README.ru.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [中文](README.zh.md) · [Español](README.es.md)

## Fonctionnalités

Commandez le Quansheng UV-K5 depuis un navigateur. Le panneau affiche l’écran de la radio, son clavier et le niveau du signal.

- **Fréquences.** Changez de fréquence en un clic, triez la liste par fréquence ou par nom et enregistrez vos favoris. L’opérateur peut modifier la liste commune.
- **Balayage.** Balayez la liste jusqu’au premier canal où une activité est détectée. L’analyseur de spectre et l’affichage en cascade permettent d’explorer une bande.
- **Réception (RX).** Écoutez l’audio en direct et enregistrez-le dans un navigateur compatible.
- **Émission (TX).** L’opérateur peut utiliser le clavier de la radio et modifier ses réglages à distance. Une fois la voie audio d’émission branchée et activée, maintenez le bouton PTT pour parler dans le microphone du navigateur. Les utilisateurs peuvent écouter, changer de fréquence et balayer la liste.

![Panneau opérateur avec écran radio, spectre, cascade, liste des fréquences et bouton PTT](assets/operator-panel.png)

## Matériel à connecter

Reliez le Quansheng UV-K5 à un ordinateur sous Linux avec un adaptateur USB–UART 3,3 V compatible. Réglez la vitesse à 38 400 bauds. L’UART transporte les commandes et les données de l’écran. Pour écouter la radio, reliez la sortie du haut-parleur à l’entrée d’une carte son ALSA avec une atténuation adaptée. Pour émettre, reliez séparément la sortie de la carte son à l’entrée microphone de la radio.

Installez le [micrologiciel Quansheng Dock](https://github.com/nicsure/quansheng-dock-fw). Le projet a été testé avec la [version 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q). [Quansheng Dock](https://github.com/nicsure/QuanshengDock) est le logiciel de commande d’origine et la référence du protocole.

[Schéma de câblage](README.md#wiring-diagram)

## Modules logiciels

- [audio-server.mjs](audio-server.mjs) est le moteur principal. Node.js gère la connexion, sert l’interface et envoie les commandes au pont Python. FFmpeg diffuse l’audio reçu et traite le microphone lorsque le PTT est activé.
- [dock_bridge.py](dock_bridge.py) envoie les commandes et lit l’écran et le spectre. Il se connecte directement en USB par défaut. [QDNH](https://github.com/nicsure/QDNH) est un hôte série local facultatif.
- [control.html](control.html) est l’interface du navigateur. Elle affiche l’écran, les commandes audio, les fréquences et la chute d’eau.

## Développement web

Modifiez `control.html` pour l’interface et les traductions, `audio-server.mjs` pour le serveur et `dock_bridge.py` pour les commandes radio. Aucune installation npm ni compilation du site n’est nécessaire. Depuis le dépôt, exécutez ces commandes sous Linux avec Node.js, Python 3 et FFmpeg.

```sh
node --check audio-server.mjs
python3 -m py_compile dock_bridge.py
mkdir -p .local-state
STATE_DIRECTORY="$PWD/.local-state" CONTROL_PASSWORD=operator-demo USER_PASSWORD=user-demo node audio-server.mjs
```

Vérifiez que [le serveur local](http://127.0.0.1:8090/healthz) répond. Testez la connexion dans le navigateur et le microphone en HTTPS. Les mots de passe de démonstration sont réservés aux essais locaux.

## Déploiement sous Linux

Exécutez ces commandes depuis le dépôt sur Debian ou Ubuntu. Lors d’une mise à jour, conservez `/etc/sdr-control.env` et passez les commandes de création du compte et du fichier de configuration.

```sh
sudo apt install nodejs python3 ffmpeg alsa-utils nginx
sudo useradd --system --home-dir /opt/sdr-audio --shell /usr/sbin/nologin sdr-audio
sudo install -d /opt/sdr-audio
sudo install -m 0600 sdr-control.env.example /etc/sdr-control.env
sudoedit /etc/sdr-control.env
sudo install -m 0644 audio-server.mjs control.html dock_bridge.py frequency-presets.json /opt/sdr-audio/
sudo install -m 0644 sdr-audio.service /etc/systemd/system/
sudo sync -f /opt/sdr-audio
sudo systemctl daemon-reload
sudo systemctl enable sdr-audio
sudo systemctl restart sdr-audio
```

Choisissez deux mots de passe différents, `CONTROL_PASSWORD` pour l’opérateur et `USER_PASSWORD` pour l’utilisateur. Avec `SERIAL_DEVICE=auto`, le serveur détecte un seul adaptateur série USB et se reconnecte quand il revient. Avec plusieurs adaptateurs, indiquez le port voulu. Repérez les cartes son avec `arecord -L` et `aplay -L`.

Utilisez [l’exemple Nginx](nginx.example.conf) pour rediriger le HTTPS vers `127.0.0.1:8090`. Renseignez le domaine et les chemins du certificat, puis lancez `sudo nginx -t` et `sudo systemctl reload nginx`. Vérifiez le service avec `curl http://127.0.0.1:8090/healthz`. Le champ `online` indique la connexion radio et `audio` l’état du flux reçu.

Ouvrez la page d’accueil et saisissez l’un des mots de passe. L’opérateur commande la radio et modifie la liste commune. L’utilisateur peut écouter, changer de fréquence, balayer la liste et garder ses favoris dans son navigateur. Pour utiliser le PTT en mode opérateur, branchez l’audio d’émission, renseignez `TX_ALSA_DEVICE`, activez `TX_ENABLED=1` et autorisez le microphone. Le balayage du spectre interrompt temporairement l’audio reçu.

## Liste des fréquences

[frequency-presets.json](frequency-presets.json) contient une liste de départ pour les bandes VHF, UHF et CB, avec les canaux LPD et PMR numérotés et les 40 canaux CB de la grille C. Les noms d’origine sont conservés. Les modifications de la liste commune sont enregistrées dans `/var/lib/sdr-audio/frequencies.json`. Le balayage s’arrête au premier canal sur lequel une activité est détectée.
