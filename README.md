# Quansheng UV-K5 web control

A browser control panel for a Quansheng UV-K5 running Quansheng Dock firmware. It shows the radio display, buttons, signal level and a sequential spectrum/waterfall scan. It streams receive audio from a Linux USB sound card and includes an optional push-to-talk audio path.

The server is a small Node.js program with no npm dependencies. The radio connection uses [QDNH (Quansheng Dock Network Host)](https://github.com/nicsure/QDNH) over localhost. The radio needs [Quansheng Dock firmware](https://github.com/nicsure/quansheng-dock-fw); this setup was developed against [release 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q). The [Quansheng Dock project](https://github.com/nicsure/QuanshengDock) documents the control protocol and radio features.

## Hardware

- A Linux host with Node.js, Python 3, `ffmpeg`, an ALSA USB sound card, and a working QDNH installation.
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
   sudo install -d -o sdr-audio -g sdr-audio /opt/sdr-audio /opt/qdnh/app /opt/qdnh/dotnet
   ```

2. Install QDNH from its [Linux repository](https://github.com/nicsure/QDNH) and the matching .NET runtime. Put `QDNH.dll` and its accompanying files in `/opt/qdnh/app/`, and the `dotnet` executable in `/opt/qdnh/dotnet/`. Follow the QDNH repository's build/release instructions for your architecture.

3. Copy this repository's `audio-server.mjs`, `control.html`, and `dock_bridge.py` to `/opt/sdr-audio/`, and `start-qdnh.py` to `/opt/qdnh/`. Copy `sdr-control.env.example` to `/etc/sdr-control.env`, set a unique `CONTROL_PASSWORD`, and set `SERIAL_DEVICE` to your stable `/dev/serial/by-id/` path. Select the ALSA device shown by `arecord -L`. Protect the environment file:

   ```sh
   sudo chmod 600 /etc/sdr-control.env
   sudo chown root:root /etc/sdr-control.env
   sudo chown -R sdr-audio:sdr-audio /opt/sdr-audio /opt/qdnh
   ```

4. Install and start the included units:

   ```sh
   sudo cp qdnh.service sdr-audio.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now qdnh.service sdr-audio.service
   sudo systemctl status qdnh.service sdr-audio.service
   ```

5. Set up HTTPS. `nginx.example.conf` is a starting point for a certificate already installed on the host. Replace `radio.example.com`, install the configuration in Nginx, run `sudo nginx -t`, and reload Nginx. The application uses a `Secure` session cookie, so sign in over HTTPS. The page is at `/control`; `/` serves the audio player.

## Check the installation

```sh
sudo systemctl is-active qdnh.service sdr-audio.service
curl -I http://127.0.0.1:8090/healthz
sudo journalctl -u qdnh.service -u sdr-audio.service -n 50 --no-pager
```

`/healthz` reports the audio encoder state. After signing in, `/api/radio` reports `online: true` when the serial connection and radio are working. The UI disables radio buttons and PTT while the radio is disconnected. Set `TX_ENABLED=1` only after the transmit audio connection and PTT have been tested. The browser needs HTTPS permission to use its microphone.

## Files

- `control.html`: browser UI, audio player, radio controls, scan and waterfall.
- `audio-server.mjs`: local HTTP server, authentication, audio stream and radio API.
- `dock_bridge.py`: Quansheng Dock protocol bridge to QDNH or a direct serial device.
- `start-qdnh.py`, `qdnh.service`: private QDNH serial host.
- `sdr-audio.service`, `sdr-control.env.example`, `nginx.example.conf`: deployment examples.
- `mega-uart-bridge/`: optional Arduino Mega 2560 serial bridge.

This repository contains no user credentials, radio firmware binaries, or site-specific configuration.
