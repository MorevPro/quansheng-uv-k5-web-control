# Quansheng UV-K5 web control

[English](README.md) · [Русский](README.ru.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [中文](README.zh.md) · [Español](README.es.md)

## What it can do

Control a Quansheng UV-K5 from a browser. The panel shows the radio’s display, keypad and signal level.

- **Frequencies.** Tune with one click, sort the list by frequency or name, and save favorites. Operators can edit the shared list.
- **Scanning.** Scan the frequency list and stop on the first channel with detected activity. Use the spectrum analyzer and waterfall to explore a band.
- **Receive (RX).** Listen to live audio and record it in a compatible browser.
- **Transmit (TX).** Operators can use the radio keypad and change settings remotely. With the transmit audio path connected and enabled, hold PTT to talk through the browser microphone. Viewers can listen, tune and scan with the list.

![Operator panel showing the radio display, spectrum, waterfall, frequency list and PTT](assets/operator-panel.png)

## What to connect

Connect a Quansheng UV-K5 to a Linux computer. Use a compatible 3.3 V USB–UART adapter at 38,400 baud. The UART carries commands and display data. For sound, connect the radio’s speaker output to the input of an ALSA sound card with suitable attenuation. To transmit audio, run a separate connection from the sound card output to the radio’s microphone input.

The radio runs [Quansheng Dock firmware](https://github.com/nicsure/quansheng-dock-fw). This project was tested with [version 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q). [Quansheng Dock](https://github.com/nicsure/QuanshengDock) is the upstream desktop controller and protocol reference.

### Wiring diagram

```mermaid
flowchart LR
    host["Linux computer"]
    uart["USB–UART adapter<br/>3.3 V logic, 38,400 baud"]
    audio["USB sound card"]
    ground(("Common ground"))

    subgraph radio["Quansheng UV-K5"]
        serialRx["3.5 mm sleeve · UART RX"]
        serialTx["2.5 mm ring · UART TX"]
        speaker["2.5 mm tip · speaker out"]
        mic["3.5 mm ring · microphone in"]
        radioGround["2.5 mm sleeve · GND"]
    end

    host <-->|USB| uart
    host <-->|USB| audio
    uart -->|TXD| serialRx
    serialTx -->|RXD| uart
    speaker --> rxPath["Receive audio<br/>Attenuator and DC blocking capacitor"]
    rxPath -->|Line or mic input| audio
    audio -->|One output channel| txPath["Optional transmit audio<br/>Attenuator and DC blocking capacitor"]
    txPath --> mic
    uart ---|GND| ground
    audio ---|Audio GND| ground
    radioGround --- ground
```

Leave the adapter’s power pin and the radio’s 3.5 mm tip open. The 3.5 mm sleeve carries UART RX. The common ground is the 2.5 mm sleeve. Check the sound card’s input pinout and start with low audio levels.

## Software modules

- [audio-server.mjs](audio-server.mjs) is the main engine. Node.js handles sign-in, serves the panel and sends commands to the Python bridge. FFmpeg streams received audio and handles microphone audio for PTT when enabled.
- [dock_bridge.py](dock_bridge.py) sends commands to the radio and reads its screen and spectrum. It connects directly over USB by default. [QDNH](https://github.com/nicsure/QDNH) is an optional local serial host.
- [control.html](control.html) is the browser interface. It shows the radio screen, audio controls, frequency list and waterfall.

## Web development

Edit `control.html` for the layout, controls and translations. Edit `audio-server.mjs` for the server and `dock_bridge.py` for radio commands. No npm install or build step is needed. On Linux, run these commands from the repository with Node.js, Python 3 and FFmpeg installed.

```sh
node --check audio-server.mjs
python3 -m py_compile dock_bridge.py
mkdir -p .local-state
STATE_DIRECTORY="$PWD/.local-state" CONTROL_PASSWORD=operator-demo USER_PASSWORD=user-demo node audio-server.mjs
```

Open [the local server](http://127.0.0.1:8090/healthz) to check startup. Test browser sign-in and the microphone through HTTPS. The demo passwords above are for local testing.

## Deployment on Linux

Run these commands from the repository on Debian or Ubuntu. On a first install, create the service account and configuration file. For updates, keep your existing `/etc/sdr-control.env` and skip the commands that create them.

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

Set two distinct passwords, `CONTROL_PASSWORD` for the operator and `USER_PASSWORD` for the viewer. With `SERIAL_DEVICE=auto`, the server finds a single USB serial adapter and reconnects when it is plugged back in. With several adapters, set `SERIAL_DEVICE` explicitly. Find audio devices with `arecord -L` and `aplay -L`.

Use [nginx.example.conf](nginx.example.conf) to forward HTTPS to `127.0.0.1:8090`. Set your domain and certificate paths, then run `sudo nginx -t` and `sudo systemctl reload nginx`. Check the service with `curl http://127.0.0.1:8090/healthz`. The `online` field reports the radio link and `audio` reports the receive stream.

Open the site root and enter either password. The operator can edit the shared list and control the radio. Viewers can listen, tune or scan using the list, and manage favorites in their browser. The PTT button is disabled for viewers. To use PTT as the operator, connect the transmit audio path, set `TX_ALSA_DEVICE` and `TX_ENABLED=1`, then grant the browser microphone access. Running the spectrum sweep on the UV-K5 temporarily interrupts receive audio.

Optional QDNH setup uses [qdnh.service](qdnh.service), [start-qdnh.py](start-qdnh.py) and the [systemd drop-in](sdr-audio-qdnh.conf). Install QDNH and its .NET runtime under `/opt/qdnh/app/` and `/opt/qdnh/dotnet/`, put the launcher in `/opt/qdnh/` and set `SERIAL_DEVICE` to a specific port. Install the service and put the drop-in in `/etc/systemd/system/sdr-audio.service.d/` before reloading systemd and restarting the panel.

## Frequency list

[frequency-presets.json](frequency-presets.json) contains starter entries for VHF, UHF and CB. It includes the numbered LPD and PMR channels in UHF and 40 CB channels in grid C. Channel names keep their original spelling. Shared edits are saved in `/var/lib/sdr-audio/frequencies.json`. The scanner stops on the first channel with detected activity.
