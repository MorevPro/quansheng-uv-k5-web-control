# Quansheng UV-K5 web control

A browser control panel for a Quansheng UV-K5 running Quansheng Dock firmware. It shows the radio display, buttons, signal level and a sequential spectrum/waterfall scan. It streams receive audio from a Linux USB sound card and includes an optional push-to-talk audio path.

The server is a small Node.js program with no npm dependencies. The server connects directly to a USB serial port by default and also supports [QDNH (Quansheng Dock Network Host)](https://github.com/nicsure/QDNH) over localhost. The radio needs [Quansheng Dock firmware](https://github.com/nicsure/quansheng-dock-fw); this setup was developed against [release 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q). The [Quansheng Dock project](https://github.com/nicsure/QuanshengDock) documents the control protocol and radio features.

## Hardware

- A Linux host with Node.js, Python 3, `ffmpeg`, and a USB serial connection. An ALSA sound card is needed for audio.
- A UV-K5 with compatible Quansheng Dock firmware and a 38400 baud radio serial connection. An optional [Arduino Mega UART bridge](mega-uart-bridge/README.md) is included.
- For receive audio, connect the radio speaker output through suitable attenuation and a coupling capacitor to the USB sound card input. Keep grounds common and set input gain so the audio does not clip.
- For transmit audio, a separate connection from the sound card output to the radio microphone input and a tested PTT path are required. `TX_ENABLED=0` is the default.

## Install on Linux

The commands below use Debian/Ubuntu paths. Adapt package and device names for your system. The web server binds to `127.0.0.1:8090`; expose it with an HTTPS reverse proxy.

1. Install dependencies and create a service account:

   ```sh
   sudo apt update
   sudo apt install nodejs python3 ffmpeg alsa-utils nginx
   sudo useradd --system --home-dir /opt/sdr-audio --shell /usr/sbin/nologin --groups audio,dialout sdr-audio
   sudo install -d -o sdr-audio -g sdr-audio /opt/sdr-audio
   ```

2. Install the application and its service:

   ```sh
   sudo install -m 0644 audio-server.mjs control.html dock_bridge.py /opt/sdr-audio/
   sudo install -m 0600 sdr-control.env.example /etc/sdr-control.env
   sudoedit /etc/sdr-control.env
   sudo install -m 0644 sdr-audio.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now sdr-audio.service
   ```

   On an existing installation, edit the existing `/etc/sdr-control.env` instead of replacing it. Set two distinct passwords, `CONTROL_PASSWORD` and `USER_PASSWORD`. Use `SERIAL_DEVICE=auto` to discover a single `ttyUSB*` or `ttyACM*` device and reconnect when its port changes. If you have multiple USB serial devices, set `SERIAL_DEVICE` explicitly. Select the receive and transmit ALSA devices with `arecord -L` and `aplay -L`.

3. Set up HTTPS using `nginx.example.conf`. Replace `radio.example.com` and the certificate paths, install the configuration, run `sudo nginx -t`, and reload Nginx. The sign-in cookie requires HTTPS.

## Sign in

Open `/` and enter the operator or user password. The operator lands at `/operator` and can change radio settings and use PTT when the transmit audio path is ready. The user lands at `/user` and can view the radio and listen to receive audio. PTT remains visible and disabled in user mode.

## Check the installation

```sh
sudo systemctl is-active sdr-audio.service
curl http://127.0.0.1:8090/healthz
sudo journalctl -u sdr-audio.service -n 50 --no-pager
```

The `online` and `audio` fields show radio connectivity and receive audio availability independently. After sign-in, `/api/radio` also reports the selected port and whether the serial transport is open. Set `TX_ENABLED=1` after connecting the transmit audio path. The browser needs HTTPS and microphone permission to transmit audio.

## Optional QDNH connection

Install QDNH and its matching .NET runtime under `/opt/qdnh/app/` and `/opt/qdnh/dotnet/`, respectively. Install `start-qdnh.py` in `/opt/qdnh/` and `qdnh.service` in `/etc/systemd/system/`. Set `SERIAL_DEVICE` to a specific port for QDNH, then install `sdr-audio-qdnh.conf` as `/etc/systemd/system/sdr-audio.service.d/qdnh.conf`. Run `sudo systemctl daemon-reload` and `sudo systemctl restart sdr-audio.service`.

## Files

- `control.html`: browser UI, audio player, radio controls, scan and waterfall.
- `audio-server.mjs`: local HTTP server, authentication, audio stream and radio API.
- `dock_bridge.py`: Quansheng Dock protocol bridge to QDNH or a direct serial device.
- `start-qdnh.py`, `qdnh.service`, `sdr-audio-qdnh.conf`: optional local QDNH connection.
- `sdr-audio.service`, `sdr-control.env.example`, `nginx.example.conf`: deployment examples.
- `mega-uart-bridge/`: optional Arduino Mega 2560 serial bridge.

This repository contains no user credentials, radio firmware binaries, or site-specific configuration.
