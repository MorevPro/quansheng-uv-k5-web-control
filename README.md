# Quansheng UV-K5 web control

[English](README.md) · [Русский](README.ru.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [中文](README.zh.md) · [Español](README.es.md)

## What it can do

Control a Quansheng UV-K5 from a browser. The panel shows the radio’s display, keypad and signal level.

- **Frequencies.** Tune with one click, sort the list by frequency or name, and save favorites. Operators can edit the shared list.
- **Scanning.** Scan the frequency list and stop on the first channel with detected activity. Use the spectrum analyzer and waterfall to explore a band.
- **Receive (RX).** Listen to live audio and record it in a compatible browser.
- **Transmit (TX).** Operators can use the radio keypad and change settings remotely. With the transmit audio path connected and enabled, hold PTT to talk through the browser microphone. Viewers can listen, tune and scan with the list.

![Operator panel showing the radio display, spectrum, waterfall, frequency list and PTT](assets/operator-panel.png)

## SI4732 reception on the UV-K5 V1

Use a V1 radio with the SI4732 hardware modification and [Dock 0.32.21x](https://github.com/MorevPro/quansheng-dock-fw). The operator can tune from the **SI4732** panel or select a station. The browser mirrors the full 128 × 64 LCD while the radio changes receivers.

| Band | Mode | Step | Examples in the panel (kHz) |
|---|---|---|---|
| LW, MW and SW · 150–30,000 kHz | AM | 1 kHz | `153`, `1413`, `5990` |
| Single sideband · 150–30,000 kHz | USB, LSB | 1 kHz | USB `14250`, LSB `7100` |
| FM broadcast · 64–108 MHz | WFM | 10 kHz | `90300`, `101500` |

The panel takes **kHz**. The **+** dialog saves presets in **MHz**. For 90.3 MHz, select WFM and enter `90300` in the panel or `90.3` in the directory. Below 18 MHz, or for LSB and WFM, the directory selects SI4732 automatically. For AM or USB from 18 to 30 MHz, tick **SI4732** to use it. WFM needs the module’s FM antenna input connected.

PTT is locked during SI4732 tuning and reception. Press **VHF/UHF** to return to the BK4819 for narrowband FM, the spectrum analyzer, list scanning and Scan AI. In VFO mode, tap **1** to enter a digit or hold **1 BAND** for at least 0.4 seconds and release to change the main receiver’s band.

Search by name, MHz or kHz and combine the band and region filters. **Scheduled now · RU** uses the [B26](https://muromdx.com/resources/radioveshchanie-na-russkom-yazyke) snapshot of Russian-language broadcasts in UTC, 25 October 2026 through 27 March 2027. The directory includes Moscow FM, European stations and 40 CRI frequencies. Clear the schedule filter to see local FM and entries without a timetable.

One V1 confirmed tuning at all seven frequencies above and returned to VHF/UHF without a restart. This test covered frequency readback and LCD updates. Station intelligibility and the physical PTT lock were not tested.

## What to connect

Connect a Quansheng UV-K5 to a Linux computer. Use a compatible 3.3 V USB–UART adapter at 38,400 baud. The UART carries commands and display data. For sound, connect the radio’s speaker output to the input of an ALSA sound card with suitable attenuation. To transmit audio, run a separate connection from the sound card output to the radio’s microphone input.

For a standard radio, use [Dock 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q). SI4732 entries are reference-only on that version. [Quansheng Dock](https://github.com/nicsure/QuanshengDock) is the original desktop client and protocol reference.

### Wiring diagram

[![PC audio and USB–UART connections to the UV-K5 V1 via 2.5 mm and 3.5 mm TRS plugs](assets/scheme-quansheng-pc.png)](assets/scheme-quansheng-pc.png)

The diagram shows the optional R3/R4 divider for a 5 V TXD signal. With a 3.3 V TTL adapter, connect TXD directly to UART RX. Click the diagram for the full-size image.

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

[frequency-presets.json](frequency-presets.json) contains starter entries for VHF, UHF, CB and SI4732. It includes the numbered LPD and PMR channels in UHF and 40 CB channels in grid C. Channel names keep their original spelling. Shared edits are saved in `/var/lib/sdr-audio/frequencies.json`. The scanner stops on the first channel with detected activity.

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
