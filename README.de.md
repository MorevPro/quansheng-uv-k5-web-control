# Websteuerung für das Quansheng UV-K5

[English](README.md) · [Русский](README.ru.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [中文](README.zh.md) · [Español](README.es.md)

## Funktionen

Steuere das Quansheng UV-K5 im Browser. Die Oberfläche zeigt das Funkgerätedisplay, die Tastatur und die Signalstärke.

- **Frequenzen.** Stelle eine Frequenz mit einem Klick ein, sortiere die Liste nach Frequenz oder Name und speichere Favoriten. Der Betreiber kann die gemeinsame Liste bearbeiten.
- **Suchlauf.** Der Suchlauf hält am ersten Kanal mit erkannter Aktivität an. Mit Spektrumanalysator und Wasserfall kannst du einen Frequenzbereich betrachten.
- **Empfang (RX).** Höre den Empfangston live und zeichne ihn in einem kompatiblen Browser auf.
- **Senden (TX).** Der Betreiber kann die Funkgerätetastatur aus der Ferne bedienen und Einstellungen ändern. Wenn der Audioweg für das Senden angeschlossen und aktiviert ist, halte die PTT-Taste gedrückt und sprich ins Mikrofon des Browsers. Nutzer können hören, Frequenzen aus der Liste auswählen und die Liste scannen.

![Bedienoberfläche mit Funkgerätedisplay, Spektrum, Wasserfall, Frequenzliste und PTT-Taste](assets/operator-panel.png)

## Geräte anschließen

Verbinde das Quansheng UV-K5 mit einem Linux-Rechner. Verwende einen passenden USB–UART-Adapter mit 3,3-V-Logik und 38 400 Baud. Über UART laufen Befehle und Anzeigedaten. Für den Empfang verbindest du den Lautsprecherausgang über eine passende Dämpfung mit dem Eingang einer ALSA-Soundkarte. Für Sendeaudio führst du ein separates Kabel vom Soundkartenausgang zum Mikrofoneingang des Funkgeräts.

Installiere die [Quansheng-Dock-Firmware](https://github.com/nicsure/quansheng-dock-fw). Dieses Projekt wurde mit [Version 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q) getestet. [Quansheng Dock](https://github.com/nicsure/QuanshengDock) ist die ursprüngliche Desktop-Steuerung und die Referenz für das Protokoll.

### Anschlussplan

```mermaid
flowchart LR
    subgraph TVBOX["Linux"]
        direction TB
        TVC["USB: Befehle"]
        TVA["USB: Audio"]
    end
    subgraph MEGA["USB UART (Arduino Mega 2560)"]
        direction TB
        MU["USB"]
        MT["D18 / TX1 — 5 V"]
        MR["D19 / RX1"]
        MG["GND"]
    end
    subgraph CARD["USB-Soundkarte"]
        direction TB
        SU["USB"]
        OT["3,5-mm-Ausgang: TIP / L"]
        OR["Ausgang: RING / R — offen lassen"]
        OG["OUT: SLEEVE / GND"]
        MI["Mikrofoneingang: TIP / Signal — Soundkarte prüfen (TIP und RING am Eingang können verbunden werden)"]
        MG2["MIC IN: SLEEVE / GND"]
    end
    subgraph RADIO["Quansheng UV-K5"]
        direction TB
        subgraph J35["3,5-mm-Stecker"]
            direction TB
            T35["TIP — offen lassen"]
            R35["RING — Mikrofoneingang / Sendeaudio"]
            S35["SLEEVE — UART RX, keine Masse"]
        end
        subgraph J25["2,5-mm-Stecker"]
            direction TB
            T25["TIP — Lautsprecherausgang / Empfangsaudio"]
            R25["RING — UART TX"]
            S25["SLEEVE — GND"]
        end
    end
    R1["R1: 1 kΩ (?)"]
    U(("U ≈ 3,3 V (?)"))
    R2["R2: 2 kΩ (?)"]
    R3["R3: 47 kΩ"]
    C1["C1: 47 µF, Pluspol zum Funkgerät"]
    R4["R4: 47 kΩ"]
    C2["C2: 1–10 µF ungepolt oder 47 µF mit geprüfter Polarität"]
    G(("Gemeinsame Masse (GND)"))
    TVC ---|01| MU
    TVA ---|02| SU
    MT ---|03| R1
    R1 ---|04| U
    U ---|05| S35
    U ---|06| R2
    R2 ---|07| G
    R25 ---|08| MR
    OT ---|09| R3
    R3 ---|10| C1
    C1 ---|11| R35
    T25 ---|12| R4
    R4 ---|13| C2
    C2 ---|14| MI
    OG ---|15| G
    MG2 ---|16| G
    MG ---|17| G
    S25 ---|18| G
```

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

[frequency-presets.json](frequency-presets.json) enthält eine Startliste für VHF, UHF und CB mit nummerierten LPD- und PMR-Kanälen sowie den 40 CB-Kanälen des Rasters C. Die Kanalnamen bleiben in ihrer ursprünglichen Schreibweise. Änderungen der gemeinsamen Liste werden in `/var/lib/sdr-audio/frequencies.json` gespeichert. Der Suchlauf hält am ersten Kanal mit erkannter Aktivität an.
