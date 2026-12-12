# Control web del Quansheng UV-K5

[English](README.md) · [Русский](README.ru.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [中文](README.zh.md) · [Español](README.es.md)

## Qué puede hacer

Controla el Quansheng UV-K5 desde el navegador. El panel muestra la pantalla de la radio, el teclado y el nivel de señal.

- **Frecuencias.** Sintoniza con un clic, ordena la lista por frecuencia o por nombre y guarda tus favoritos. El operador puede editar la lista compartida.
- **Escaneo.** Recorre la lista hasta el primer canal en el que se detecte actividad. Usa el analizador de espectro y la cascada para explorar una banda.
- **Recepción (RX).** Escucha el audio en directo y grábalo desde un navegador compatible.
- **Transmisión (TX).** El operador puede usar el teclado y cambiar los ajustes de la radio a distancia. Con la ruta de audio de transmisión conectada y activada, mantén pulsado PTT para hablar por el micrófono del navegador. Los usuarios pueden escuchar, sintonizar desde la lista y escanearla.

![Panel del operador con pantalla de radio, espectro, cascada, lista de frecuencias y botón PTT](assets/operator-panel.png)

## Equipo que hay que conectar

Conecta el Quansheng UV-K5 a un ordenador con Linux mediante un adaptador USB–UART compatible de 3,3 V. Configúralo a 38 400 baudios. El UART transporta órdenes y datos de pantalla. Para escuchar, conecta la salida del altavoz de la radio a la entrada de una tarjeta de sonido ALSA con la atenuación adecuada. Para transmitir audio, conecta por separado la salida de la tarjeta a la entrada de micrófono de la radio.

Instala el [firmware Quansheng Dock](https://github.com/nicsure/quansheng-dock-fw). El proyecto se ha probado con la [versión 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q). [Quansheng Dock](https://github.com/nicsure/QuanshengDock) es el programa original de escritorio y la referencia del protocolo.

### Esquema de conexiones

```mermaid
flowchart LR
    subgraph TVBOX["Linux"]
        direction TB
        TVC["USB: órdenes"]
        TVA["USB: audio"]
    end
    subgraph MEGA["USB UART (Arduino Mega 2560)"]
        direction TB
        MU["USB"]
        MT["D18 / TX1 — 5 V"]
        MR["D19 / RX1"]
        MG["GND"]
    end
    subgraph CARD["Tarjeta de sonido USB"]
        direction TB
        SU["USB"]
        OT["Salida de 3,5 mm: TIP / L"]
        OR["Salida: RING / R — dejar sin conectar"]
        OG["OUT: SLEEVE / GND"]
        MI["Entrada de micrófono: TIP / señal — verificar la tarjeta (se pueden unir TIP y RING de la entrada)"]
        MG2["MIC IN: SLEEVE / GND"]
    end
    subgraph RADIO["Quansheng UV-K5"]
        direction TB
        subgraph J35["Conector de 3,5 mm"]
            direction TB
            T35["TIP — dejar sin conectar"]
            R35["RING — entrada de micrófono / audio TX"]
            S35["SLEEVE — UART RX, no es masa"]
        end
        subgraph J25["Conector de 2,5 mm"]
            direction TB
            T25["TIP — salida de altavoz / audio RX"]
            R25["RING — UART TX"]
            S25["SLEEVE — GND"]
        end
    end
    R1["R1: 1 kΩ (?)"]
    U(("U ≈ 3,3 V (?)"))
    R2["R2: 2 kΩ (?)"]
    R3["R3: 47 kΩ"]
    C1["C1: 47 µF, terminal positivo hacia la radio"]
    R4["R4: 47 kΩ"]
    C2["C2: 1–10 µF no polarizado o 47 µF previa comprobación de la polaridad"]
    G(("Masa común (GND)"))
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

Deja sin conectar el pin de alimentación del adaptador y la punta del conector de 3,5 mm de la radio. La base del conector de 3,5 mm lleva UART RX. La masa común está en la base del conector de 2,5 mm. Comprueba los contactos de la entrada de la tarjeta de sonido y empieza con un nivel de audio bajo.

## Módulos de software

- [audio-server.mjs](audio-server.mjs) es el programa principal. Node.js gestiona el acceso, sirve la interfaz y envía órdenes al puente Python. FFmpeg transmite el audio recibido y procesa el micrófono si se habilita el PTT.
- [dock_bridge.py](dock_bridge.py) envía órdenes y lee la pantalla y el espectro. Se conecta directamente por USB de forma predeterminada. [QDNH](https://github.com/nicsure/QDNH) es un servidor serie local opcional.
- [control.html](control.html) es la interfaz del navegador. Muestra la pantalla, los controles de audio, la lista de frecuencias y la cascada.

## Desarrollo web

Edita `control.html` para cambiar la interfaz y las traducciones, `audio-server.mjs` para el servidor y `dock_bridge.py` para las órdenes de radio. No hace falta instalar paquetes npm ni compilar el sitio. Ejecuta estos comandos desde el repositorio en Linux con Node.js, Python 3 y FFmpeg instalados.

```sh
node --check audio-server.mjs
python3 -m py_compile dock_bridge.py
mkdir -p .local-state
STATE_DIRECTORY="$PWD/.local-state" CONTROL_PASSWORD=operator-demo USER_PASSWORD=user-demo node audio-server.mjs
```

Comprueba que responde [el servidor local](http://127.0.0.1:8090/healthz). Prueba el acceso desde el navegador y el micrófono mediante HTTPS. Las contraseñas de ejemplo son para pruebas locales.

## Despliegue en Linux

Ejecuta estos comandos desde el repositorio en Debian o Ubuntu. La primera vez, crea la cuenta del servicio y el archivo de configuración. Para actualizar, conserva `/etc/sdr-control.env` y omite los comandos que crean la cuenta y el archivo.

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

Define dos contraseñas distintas, `CONTROL_PASSWORD` para el operador y `USER_PASSWORD` para el usuario. Con `SERIAL_DEVICE=auto`, el servidor detecta un único adaptador serie USB y se reconecta al volver a enchufarlo. Si hay varios, indica el puerto deseado. Usa `arecord -L` y `aplay -L` para ver los dispositivos de audio.

Usa el [ejemplo de Nginx](nginx.example.conf) para reenviar HTTPS a `127.0.0.1:8090`. Indica el dominio y las rutas del certificado y ejecuta `sudo nginx -t` y `sudo systemctl reload nginx`. Comprueba el servicio con `curl http://127.0.0.1:8090/healthz`. El campo `online` indica el enlace con la radio y `audio` indica el estado del flujo de recepción.

Abre la página de inicio e introduce una de las contraseñas. El operador puede controlar la radio y editar la lista común. El usuario puede escuchar, cambiar de frecuencia, escanear la lista y guardar favoritos en el navegador. El botón PTT está desactivado para los usuarios. Para usar PTT como operador, conecta la salida de audio de transmisión, ajusta `TX_ALSA_DEVICE`, activa `TX_ENABLED=1` y concede permiso al micrófono. El barrido del espectro interrumpe temporalmente el audio recibido.

Para usar QDNH, utiliza [qdnh.service](qdnh.service), [start-qdnh.py](start-qdnh.py) y el [archivo de configuración adicional de systemd](sdr-audio-qdnh.conf). Instala QDNH y el entorno de ejecución .NET en `/opt/qdnh/app/` y `/opt/qdnh/dotnet/`, coloca el script de arranque en `/opt/qdnh/` e indica el puerto concreto en `SERIAL_DEVICE`. Instala el servicio en `/etc/systemd/system/` y el archivo adicional en `/etc/systemd/system/sdr-audio.service.d/`. Después, recarga systemd y reinicia el panel.

## Lista de frecuencias

[frequency-presets.json](frequency-presets.json) contiene una lista inicial de VHF, UHF y CB, con los canales numerados LPD y PMR y los 40 canales de la cuadrícula C de CB. Los nombres de los canales conservan su grafía original. Los cambios en la lista común se guardan en `/var/lib/sdr-audio/frequencies.json`. El escaneo se detiene en el primer canal con actividad detectada.
