# Websteuerung für das Quansheng UV-K5

[English](README.md) · [Русский](README.ru.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [中文](README.zh.md) · [Español](README.es.md)

## Funktionen

Steuere das Quansheng UV-K5 im Browser. Die Oberfläche zeigt das Funkgerätedisplay, die Tastatur und die Signalstärke.

- **Frequenzen.** Stelle eine Frequenz mit einem Klick ein, sortiere die Liste nach Frequenz oder Name und speichere Favoriten. Der Betreiber kann die gemeinsame Liste bearbeiten.
- **Suchlauf.** Der Suchlauf hält am ersten Kanal mit erkannter Aktivität an. Mit Spektrumanalysator und Wasserfall kannst du einen Frequenzbereich betrachten.
- **Empfang (RX).** Höre den Empfangston live und zeichne ihn in einem kompatiblen Browser auf.
- **Senden (TX).** Der Betreiber kann die Funkgerätetastatur aus der Ferne bedienen und Einstellungen ändern. Wenn der Audioweg für das Senden angeschlossen und aktiviert ist, halte die PTT-Taste gedrückt und sprich ins Mikrofon des Browsers. Nutzer können hören, Frequenzen aus der Liste auswählen und die Liste scannen.

![Bedienoberfläche mit Funkgerätedisplay, Spektrum, Wasserfall, Frequenzliste und PTT-Taste](assets/operator-panel.png)

## Empfang mit SI4732 am UV-K5 V1

Für ein UV-K5 V1 mit eingebautem SI4732 verwende [Dock 0.32.21x](https://github.com/MorevPro/quansheng-dock-fw). Beim Umschalten zwischen den Empfängern bleibt das vollständige LCD mit 128 × 64 Pixeln sichtbar.

Mit der Testversion **0.32.21y** führt langes Drücken von **0** zu 7100 kHz AM. kHz eingeben und **M** drücken. **F** wechselt AM/USB/LSB. Der Analysator schaltet den Ton während der RSSI-Messung benachbarter Frequenzen stumm. Zum Zurückkehren stoppen oder im Wasserfall eine Frequenz wählen.

| Bereich | Betriebsart | Schrittweite | kHz |
|---|---|---|---|
| Lang-, Mittel- und Kurzwelle · 150–30 000 kHz | AM | 1 kHz | `153`, `1413`, `5990` |
| Einseitenband · 150–30 000 kHz | USB, LSB | 1 kHz | USB `14250`, LSB `7100` |
| UKW-Rundfunk · 64–108 MHz | WFM | 10 kHz | `90300`, `101500` |

Die Kanalwahl schaltet den Empfänger automatisch um. Über **+** Frequenzen in MHz eingeben, etwa `0.153` AM oder `90.3` WFM. Für WFM muss der FM-Eingang angeschlossen sein.

Während der Abstimmung und des Empfangs mit dem SI4732 ist PTT gesperrt. Scan AI unterstützt gemischte Listen und überspringt nahezu stumme SI4732-Kanäle anhand des Audiopegels. Zur Rückkehr einen Kanal des Hauptempfängers wählen. Im VFO-Modus gibt ein kurzer Druck auf **1** die Ziffer ein. Halte **1 BAND** mindestens 0,4 Sekunden lang gedrückt und lasse die Taste los, um das Band des Hauptempfängers zu wechseln.

Suche nach Sendername, MHz oder kHz und kombiniere die Filter für Band und Region. **Jetzt laut Sendeplan · Russisch** nutzt den russischsprachigen Sendeplan [B26](https://muromdx.com/resources/radioveshchanie-na-russkom-yazyke) in UTC vom 25. Oktober 2026 bis 27. März 2027. Die Liste enthält Moskauer UKW-Sender, europäische Programme und 40 CRI-Frequenzen. Deaktiviere den Zeitfilter für lokale Sender und Einträge ohne Sendeplan.

Ein V1 bestätigte alle sieben Frequenzen in der Tabelle. Die LCD-Übertragung und die Rückkehr zu VHF/UHF ohne Neustart funktionierten. Die Verständlichkeit einzelner Sender und die Sperre der physischen PTT-Taste wurden nicht geprüft.

## Geräte anschließen

Verbinde das Quansheng UV-K5 mit einem Linux-Rechner. Verwende einen passenden USB–UART-Adapter mit 3,3-V-Logik und 38 400 Baud. Über UART laufen Befehle und Anzeigedaten. Für den Empfang verbindest du den Lautsprecherausgang über eine passende Dämpfung mit dem Eingang einer ALSA-Soundkarte. Für Sendeaudio führst du ein separates Kabel vom Soundkartenausgang zum Mikrofoneingang des Funkgeräts.

Für ein Standardgerät eignet sich [Dock 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q). Die SI4732-Einträge dienen dort nur zur Information. [Quansheng Dock](https://github.com/nicsure/QuanshengDock) ist die ursprüngliche Desktop-Anwendung und die Referenz für das Protokoll.

### Anschlussplan

[![Audio- und USB–UART-Verbindungen zwischen PC und UV-K5 V1 mit 2,5- und 3,5-mm-Klinkensteckern](assets/scheme-quansheng-pc.png)](assets/scheme-quansheng-pc.png)

Der gestrichelte Spannungsteiler R3/R4 ist für TXD mit 5 V vorgesehen. Bei 3,3-V-TTL verbindest du TXD direkt mit UART RX. Ein Klick öffnet den Plan in Originalgröße.

Lass den Stromversorgungspin des Adapters und die 3,5-mm-Spitze des Funkgeräts frei. Am 3,5-mm-Schaft liegt UART RX an. Die gemeinsame Masse liegt am 2,5-mm-Schaft. Prüfe die Pinbelegung des Soundkarteneingangs und beginne mit niedrigen Audiopegeln.

## Softwaremodule

- [audio-server.mjs](audio-server.mjs) ist das Hauptprogramm. Node.js verwaltet die Anmeldung, liefert die Weboberfläche und sendet Befehle an die Python-Brücke. FFmpeg streamt den Empfangston und verarbeitet bei aktiviertem PTT das Mikrofon.
- [dock_bridge.py](dock_bridge.py) sendet Befehle und liest Anzeige und Spektrum. Standardmäßig verbindet sich das Programm direkt über USB. [QDNH](https://github.com/nicsure/QDNH) kann als lokaler serieller Host dienen.
- [control.html](control.html) ist die Browseroberfläche mit Funkgerätanzeige, Audiosteuerung, Frequenzliste und Wasserfall.

## Webentwicklung

Bearbeite `control.html` für Oberfläche und Übersetzungen, `audio-server.mjs` für den Server und `dock_bridge.py` für Funkbefehle. Es sind keine npm-Installation und kein Build nötig. Führe die Befehle im Repository unter Linux mit Node.js, Python 3 und FFmpeg aus.

```sh
node --check audio-server.mjs
python3 -m py_compile dock_bridge.py
mkdir -p .local-state
STATE_DIRECTORY="$PWD/.local-state" CONTROL_PASSWORD=operator-demo USER_PASSWORD=user-demo node audio-server.mjs
```

Prüfe, ob [der lokale Server](http://127.0.0.1:8090/healthz) antwortet. Teste Browseranmeldung und Mikrofon über HTTPS. Die Beispielpasswörter sind für lokale Tests gedacht.

## Bereitstellung unter Linux

Führe die Befehle aus dem Repository auf Debian oder Ubuntu aus. Bei einem Update behältst du `/etc/sdr-control.env` und überspringst die Befehle zum Anlegen des Kontos und der Konfigurationsdatei.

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

Setze unterschiedliche Passwörter für Betreiber (`CONTROL_PASSWORD`) und Nutzer (`USER_PASSWORD`). Mit `SERIAL_DEVICE=auto` erkennt der Server einen einzelnen USB-UART-Adapter und verbindet sich nach dem Wiedereinstecken erneut. Bei mehreren Adaptern gibst du den gewünschten Port direkt an. Audiogeräte findest du mit `arecord -L` und `aplay -L`.

Nutze die [Nginx-Beispielkonfiguration](nginx.example.conf), um HTTPS an `127.0.0.1:8090` weiterzuleiten. Trage Domain und Zertifikatspfade ein und führe `sudo nginx -t` und `sudo systemctl reload nginx` aus. Prüfe den Dienst mit `curl http://127.0.0.1:8090/healthz`. `online` zeigt die Funkgeräteverbindung, `audio` den Empfangsstream.

Öffne die Startseite und gib eines der Passwörter ein. Der Betreiber steuert das Funkgerät und bearbeitet die gemeinsame Liste. Nutzer können hören, Frequenzen umschalten, die Liste scannen und Favoriten im Browser speichern. Die PTT-Taste ist für Nutzer deaktiviert. Für PTT muss der Betreiber den Sendeaudioweg anschließen, `TX_ALSA_DEVICE` einstellen, `TX_ENABLED=1` setzen und dem Browser Mikrofonzugriff erlauben. Der Spektrumsuchlauf unterbricht vorübergehend den Empfangston.

Für die optionale Verbindung über QDNH brauchst du [qdnh.service](qdnh.service), [start-qdnh.py](start-qdnh.py) und die [systemd-Ergänzung](sdr-audio-qdnh.conf). Installiere QDNH und die .NET-Laufzeit in `/opt/qdnh/app/` und `/opt/qdnh/dotnet/`. Lege das Startskript in `/opt/qdnh/` ab und gib den Port in `SERIAL_DEVICE` direkt an. Installiere den Dienst in `/etc/systemd/system/` und die Ergänzung in `/etc/systemd/system/sdr-audio.service.d/`. Lade anschließend systemd neu und starte die Websteuerung erneut.

## Frequenzliste

[frequency-presets.json](frequency-presets.json) enthält eine Startliste für VHF, UHF, CB und SI4732 mit nummerierten LPD- und PMR-Kanälen sowie den 40 CB-Kanälen des Rasters C. Die Kanalnamen bleiben in ihrer ursprünglichen Schreibweise. Änderungen der gemeinsamen Liste werden in `/var/lib/sdr-audio/frequencies.json` gespeichert. Der Suchlauf hält am ersten Kanal mit erkannter Aktivität an.
