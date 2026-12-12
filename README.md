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
    subgraph TVBOX["Linux"]
        direction TB
        TVC["USB: commands"]
        TVA["USB: audio"]
    end
    subgraph MEGA["USB UART (Arduino Mega 2560)"]
        direction TB
        MU["USB"]
        MT["D18 / TX1 — 5 V"]
        MR["D19 / RX1"]
        MG["GND"]
    end
    subgraph CARD["USB sound card"]
        direction TB
        SU["USB"]
        OT["3.5 mm OUT: TIP / L"]
        OR["OUT: RING / R — leave open"]
        OG["OUT: SLEEVE / GND"]
        MI["MIC IN: TIP / signal — check sound card (input TIP and RING may be joined)"]
        MG2["MIC IN: SLEEVE / GND"]
    end
    subgraph RADIO["Quansheng UV-K5"]
        direction TB
        subgraph J35["3.5 mm plug"]
            direction TB
            T35["TIP — leave open"]
            R35["RING — MIC IN / TX audio"]
            S35["SLEEVE — UART RX, not ground"]
        end
        subgraph J25["2.5 mm plug"]
            direction TB
            T25["TIP — speaker out / RX audio"]
            R25["RING — UART TX"]
            S25["SLEEVE — GND"]
        end
    end
    R1["R1: 1 kΩ (?)"]
    U(("U ≈ 3.3 V (?)"))
    R2["R2: 2 kΩ (?)"]
    R3["R3: 47 kΩ"]
    C1["C1: 47 µF, positive terminal toward the radio"]
    R4["R4: 47 kΩ"]
    C2["C2: 1–10 µF non-polarized or 47 µF with polarity checked"]
    G(("Common GND"))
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

Leave the adapter’s power pin and the radio’s 3.5 mm tip open. The 3.5 mm sleeve carries UART RX. The common ground is the 2.5 mm sleeve. Check the sound card’s input pinout and start with low audio levels.

## Software modules

- [audio-server.mjs](audio-server.mjs) is the main engine. Node.js handles sign-in, serves the panel and sends commands to the Python bridge. FFmpeg streams received audio and handles microphone audio for PTT when enabled.
- [dock_bridge.py](dock_bridge.py) sends commands to the radio and reads its screen and spectrum. It connects directly over USB by default. [QDNH](https://github.com/nicsure/QDNH) is an optional local serial host.
- [control.html](control.html) is the browser interface. It shows the radio screen, audio controls, frequency list and waterfall.
- [tx-worklet.js](tx-worklet.js) captures microphone samples for PTT in the browser's AudioWorklet.

## Web development

Edit `control.html` for the layout, controls and translations. Edit `audio-server.mjs` for the server and `dock_bridge.py` for radio commands. No npm install or build step is needed. On Linux, run these commands from the repository with Node.js, Python 3 and FFmpeg installed.

```sh
node --check audio-server.mjs
node --check tx-worklet.js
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
sudo install -m 0644 audio-server.mjs scan-ai.mjs control.html tx-worklet.js dock_bridge.py frequency-presets.json /opt/sdr-audio/
sudo install -m 0644 sdr-audio.service /etc/systemd/system/
sudo sync -f /opt/sdr-audio
sudo systemctl daemon-reload
sudo systemctl enable sdr-audio
sudo systemctl restart sdr-audio
```

Set two distinct passwords, `CONTROL_PASSWORD` for the operator and `USER_PASSWORD` for the viewer. With `SERIAL_DEVICE=auto`, the server finds a single USB serial adapter and reconnects when it is plugged back in. For several adapters or a wired onboard UART, set `SERIAL_DEVICE` to the corresponding Linux device, such as `/dev/ttyS0`. Verify the board's pinout and signal voltage before wiring an onboard UART. Find the capture and playback devices with `arecord -L` and `aplay -L`.

Use [nginx.example.conf](nginx.example.conf) to forward HTTPS to `127.0.0.1:8090`. Set your domain and certificate paths, then run `sudo nginx -t` and `sudo systemctl reload nginx`. Check the service with `curl http://127.0.0.1:8090/healthz`. The `online` field reports the radio link and `audio` reports the receive stream.

Open the site root and enter either password. The operator can edit the shared list and control the radio. Viewers can listen, tune or scan using the list, and manage favorites in their browser. The PTT button is disabled for viewers.

### Receive and transmit

- Click **Sound** or select a channel to start playback. Allow a few seconds for the MP3 stream to buffer. **Sound** highlights when playback starts. The panel reconnects after a stalled stream and resumes audio after PTT or a spectrum sweep ends.
- For PTT, wire the configured ALSA playback output to the radio's microphone input. Set `RADIO_PROTOCOL=dock`, `TX_ENABLED=1` and `TX_ALSA_DEVICE`, then open the panel over HTTPS and grant microphone access. Hold **🎙️ PTT** until it turns red. The server switches the radio to FM before keying it over UART and sends browser microphone audio through the ALSA output. Release PTT to return to the previous receive modulation.
- If PTT preparation fails, the panel reports the reason returned by the server, such as an unavailable audio output or a lost UART connection. To check receive audio separately, open `/live.mp3` while signed in.
- The spectrum analyzer, channel scanner and Scan AI save the radio's squelch setting, set SQL to zero and restore the saved level when scanning finishes or is stopped. The UV-K5 mutes receive audio during the spectrum sweep.

Optional QDNH setup uses [qdnh.service](qdnh.service), [start-qdnh.py](start-qdnh.py) and the [systemd drop-in](sdr-audio-qdnh.conf). Install QDNH and its .NET runtime under `/opt/qdnh/app/` and `/opt/qdnh/dotnet/`, put the launcher in `/opt/qdnh/` and set `SERIAL_DEVICE` to a specific port. Install the service and put the drop-in in `/etc/systemd/system/sdr-audio.service.d/` before reloading systemd and restarting the panel.

## Frequency list

[frequency-presets.json](frequency-presets.json) contains starter entries for VHF, UHF and CB. It includes the numbered LPD and PMR channels in UHF and 40 CB channels in grid C. Channel names keep their original spelling. Shared edits are saved in `/var/lib/sdr-audio/frequencies.json`. The scanner stops on the first channel with detected activity.

## Scan AI

Install the ARM64 or x86-64 [gigastt release](https://github.com/ekhodzitsky/gigastt/releases)
as `/usr/local/bin/gigastt`, install `sdr-gigastt.service` in
`/etc/systemd/system/` and start it with `sudo systemctl enable --now sdr-gigastt`.
Set `SCAN_AI_PORT=9876` in `/etc/sdr-control.env` and restart `sdr-audio`.
Use Node.js 22 or newer and the Quansheng Dock radio protocol.

The operator panel starts continuous scanning with **Scan AI**. It captures
60 seconds on a detected frequency and immediately resumes scanning while
local GigaAM processes the clip. The transcript panel shows timestamps,
frequencies, confidence and points. The journal button beside a channel opens
its entries. Logs persist as per-frequency JSONL files under
`/var/lib/sdr-audio/scan-ai/`.
