# Commande web du Quansheng UV-K5

[English](README.md) · [Русский](README.ru.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [中文](README.zh.md) · [Español](README.es.md)

## Fonctionnalités

Commandez le Quansheng UV-K5 depuis un navigateur. Le panneau affiche l’écran de la radio, son clavier et le niveau du signal.

- **Fréquences.** Changez de fréquence en un clic, triez la liste par fréquence ou par nom et enregistrez vos favoris. L’opérateur peut modifier la liste commune.
- **Balayage.** Balayez la liste jusqu’au premier canal où une activité est détectée. L’analyseur de spectre et l’affichage en cascade permettent d’explorer une bande.
- **Réception (RX).** Écoutez l’audio en direct et enregistrez-le dans un navigateur compatible.
- **Émission (TX).** L’opérateur peut utiliser le clavier de la radio et modifier ses réglages à distance. Une fois la voie audio d’émission branchée et activée, maintenez le bouton PTT pour parler dans le microphone du navigateur. Les utilisateurs peuvent écouter, changer de fréquence et balayer la liste.

![Panneau opérateur avec écran radio, spectre, cascade, liste des fréquences et bouton PTT](assets/operator-panel.png)

## Réception sur UV-K5 V1 avec le SI4732

Sur un UV-K5 V1 équipé du module SI4732, utilisez [Dock 0.32.21x](https://github.com/MorevPro/quansheng-dock-fw). L’opérateur peut saisir une fréquence dans le panneau **SI4732** ou choisir une station dans le répertoire. L’écran LCD de 128 × 64 pixels reste entièrement visible pendant le changement de récepteur.

| Bande | Mode | Pas | Saisie dans le panneau (kHz) |
|---|---|---|---|
| Grandes, moyennes et courtes ondes · 150–30 000 kHz | AM | 1 kHz | `153`, `1413`, `5990` |
| Bande latérale unique · 150–30 000 kHz | USB, LSB | 1 kHz | USB `14250`, LSB `7100` |
| Radiodiffusion FM · 64–108 MHz | WFM | 10 kHz | `90300`, `101500` |

Le panneau utilise les **kHz**. La fenêtre **+** du répertoire utilise les **MHz**. Pour 90,3 MHz, choisissez WFM et saisissez `90300` dans le panneau ou `90,3` dans le répertoire. En dessous de 18 MHz et pour les modes LSB et WFM, le répertoire sélectionne automatiquement le SI4732. Entre 18 et 30 MHz, cochez **SI4732** pour les modes AM et USB. En WFM, l’entrée d’antenne FM du module doit être raccordée.

Le PTT est bloqué pendant le réglage et la réception sur le SI4732. Appuyez sur **VHF/UHF** pour revenir au BK4819 et retrouver la FM à bande étroite, l’analyseur de spectre, le balayage de la liste et Scan AI. En mode VFO, un appui bref sur **1** saisit le chiffre. Maintenez **1 BAND** au moins 0,4 seconde puis relâchez pour changer de bande sur le récepteur principal.

Recherchez une station par nom ou par fréquence en MHz ou kHz et combinez les filtres de bande et de région. **Au programme maintenant · russe** utilise les horaires [B26](https://muromdx.com/resources/radioveshchanie-na-russkom-yazyke) en UTC du 25 octobre 2026 au 27 mars 2027. Le répertoire couvre la FM à Moscou, des stations européennes et 40 fréquences de CRI. Désactivez le filtre horaire pour voir la FM locale et les entrées sans horaires.

Un UV-K5 V1 a confirmé les sept fréquences du tableau. La transmission du LCD et le retour en VHF/UHF ont fonctionné sans redémarrage. L’intelligibilité des stations et le verrouillage du bouton PTT physique restent à vérifier.

## Matériel à connecter

Reliez le Quansheng UV-K5 à un ordinateur sous Linux avec un adaptateur USB–UART 3,3 V compatible. Réglez la vitesse à 38 400 bauds. L’UART transporte les commandes et les données de l’écran. Pour écouter la radio, reliez la sortie du haut-parleur à l’entrée d’une carte son ALSA avec une atténuation adaptée. Pour émettre, reliez séparément la sortie de la carte son à l’entrée microphone de la radio.

Pour un appareil standard, utilisez [Dock 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q). Les entrées SI4732 sont alors consultables à titre indicatif. [Quansheng Dock](https://github.com/nicsure/QuanshengDock) est le logiciel de bureau d’origine et la référence du protocole.

### Schéma de câblage

[![Connexions audio et USB–UART entre le PC et les fiches jack de 2,5 et 3,5 mm du UV-K5 V1](assets/scheme-quansheng-pc.png)](assets/scheme-quansheng-pc.png)

Le pont diviseur R3/R4 en pointillé est prévu pour un signal TXD de 5 V. Avec un adaptateur TTL de 3,3 V, reliez directement TXD à UART RX. Cliquez sur le schéma pour l’agrandir.

Laissez la broche d’alimentation de l’adaptateur et la pointe du connecteur 3,5 mm de la radio libres. Le manchon du connecteur 3,5 mm correspond à UART RX. La masse commune se trouve sur le manchon du connecteur 2,5 mm. Vérifiez le brochage de l’entrée de la carte son et commencez avec des niveaux audio faibles.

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
sudo install -m 0644 audio-server.mjs scan-ai.mjs control.html tx-worklet.js dock_bridge.py frequency-presets.json /opt/sdr-audio/
sudo install -m 0644 sdr-audio.service /etc/systemd/system/
sudo sync -f /opt/sdr-audio
sudo systemctl daemon-reload
sudo systemctl enable sdr-audio
sudo systemctl restart sdr-audio
```

Choisissez deux mots de passe différents, `CONTROL_PASSWORD` pour l’opérateur et `USER_PASSWORD` pour l’utilisateur. Avec `SERIAL_DEVICE=auto`, le serveur détecte un seul adaptateur série USB et se reconnecte quand il revient. Avec plusieurs adaptateurs, indiquez le port voulu. Repérez les cartes son avec `arecord -L` et `aplay -L`.

Utilisez [l’exemple Nginx](nginx.example.conf) pour rediriger le HTTPS vers `127.0.0.1:8090`. Renseignez le domaine et les chemins du certificat, puis lancez `sudo nginx -t` et `sudo systemctl reload nginx`. Vérifiez le service avec `curl http://127.0.0.1:8090/healthz`. Le champ `online` indique la connexion radio et `audio` l’état du flux reçu.

Ouvrez la page d’accueil et saisissez l’un des mots de passe. L’opérateur commande la radio et modifie la liste commune. L’utilisateur peut écouter, changer de fréquence, balayer la liste et garder ses favoris dans son navigateur. Le bouton PTT est désactivé pour les utilisateurs. Pour utiliser le PTT en mode opérateur, branchez l’audio d’émission, renseignez `TX_ALSA_DEVICE`, activez `TX_ENABLED=1` et autorisez le microphone. Le balayage du spectre interrompt temporairement l’audio reçu.

Pour utiliser QDNH, utilisez [qdnh.service](qdnh.service), [start-qdnh.py](start-qdnh.py) et le [fichier complémentaire systemd](sdr-audio-qdnh.conf). Installez QDNH et son environnement .NET dans `/opt/qdnh/app/` et `/opt/qdnh/dotnet/`, placez le script de lancement dans `/opt/qdnh/` et indiquez le port voulu dans `SERIAL_DEVICE`. Installez le service dans `/etc/systemd/system/` et le fichier complémentaire dans `/etc/systemd/system/sdr-audio.service.d/`, puis rechargez systemd et redémarrez le panneau.

## Liste des fréquences

[frequency-presets.json](frequency-presets.json) contient une liste de départ pour les bandes VHF, UHF et CB et pour le SI4732, avec les canaux LPD et PMR numérotés et les 40 canaux CB de la grille C. Les noms d’origine sont conservés. Les modifications de la liste commune sont enregistrées dans `/var/lib/sdr-audio/frequencies.json`. Le balayage s’arrête au premier canal sur lequel une activité est détectée.
