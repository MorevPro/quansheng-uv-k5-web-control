# Control web del Quansheng UV-K5

[English](README.md) · [Русский](README.ru.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [中文](README.zh.md) · [Español](README.es.md)

## Qué puede hacer

Controla el Quansheng UV-K5 desde el navegador. El panel muestra la pantalla de la radio, el teclado y el nivel de señal.

- **Frecuencias.** Sintoniza con un clic, ordena la lista por frecuencia o por nombre y guarda tus favoritos. El operador puede editar la lista compartida.
- **Escaneo.** Recorre la lista hasta el primer canal en el que se detecte actividad. Usa el analizador de espectro y la cascada para explorar una banda.
- **Recepción (RX).** Escucha el audio en directo y grábalo desde un navegador compatible.
- **Transmisión (TX).** El operador puede usar el teclado y cambiar los ajustes de la radio a distancia. Con la ruta de audio de transmisión conectada y activada, mantén pulsado PTT para hablar por el micrófono del navegador. Los usuarios pueden escuchar, sintonizar desde la lista y escanearla.

![Panel del operador con pantalla de radio, espectro, cascada, lista de frecuencias y botón PTT](assets/operator-panel.png)

## Recepción con SI4732 en el UV-K5 V1

Para un UV-K5 V1 con el módulo SI4732 instalado, usa [Dock 0.32.21x](https://github.com/MorevPro/quansheng-dock-fw). El operador puede introducir una frecuencia en el panel **SI4732** o seleccionar una emisora de la lista. Al cambiar de receptor se sigue viendo la pantalla LCD completa de 128 × 64 píxeles.

| Banda | Modo | Paso | Ejemplos en el panel (kHz) |
|---|---|---|---|
| Onda larga, media y corta · 150–30 000 kHz | AM | 1 kHz | `153`, `1413`, `5990` |
| Banda lateral única · 150–30 000 kHz | USB, LSB | 1 kHz | USB `14250`, LSB `7100` |
| Radiodifusión FM · 64–108 MHz | WFM | 10 kHz | `90300`, `101500` |

El panel usa **kHz** y el formulario **+** de la lista usa **MHz**. Para 90,3 MHz, selecciona WFM e introduce `90300` en el panel o `90,3` en la lista. Por debajo de 18 MHz y en los modos LSB y WFM, la lista selecciona el SI4732 automáticamente. Para AM o USB entre 18 y 30 MHz, marca **SI4732**. WFM requiere que la entrada de antena FM del módulo esté conectada.

El PTT queda bloqueado durante la sintonización y la recepción con el SI4732. Pulsa **VHF/UHF** para volver al BK4819 y usar la FM de banda estrecha, el analizador de espectro, el barrido de la lista y Scan AI. En modo VFO, un toque en **1** introduce el dígito. Mantén pulsado **1 BAND** al menos 0,4 segundos y suéltalo para cambiar la banda del receptor principal.

Busca por nombre, MHz o kHz y combina los filtros de banda y región. **Ahora según la programación · ruso** aplica los horarios [B26](https://muromdx.com/resources/radioveshchanie-na-russkom-yazyke) en UTC del 25 de octubre de 2026 al 27 de marzo de 2027. La lista incluye emisoras FM de Moscú, estaciones europeas y 40 frecuencias de CRI. Desactiva el filtro horario para ver la FM local y las entradas sin horario.

Un UV-K5 V1 confirmó las siete frecuencias de la tabla. La transmisión de la pantalla LCD y el retorno a VHF/UHF funcionaron sin reiniciar. Quedan por comprobar la inteligibilidad de cada emisora y el bloqueo del botón PTT físico.

## Equipo que hay que conectar

Conecta el Quansheng UV-K5 a un ordenador con Linux mediante un adaptador USB–UART compatible de 3,3 V. Configúralo a 38 400 baudios. El UART transporta órdenes y datos de pantalla. Para escuchar, conecta la salida del altavoz de la radio a la entrada de una tarjeta de sonido ALSA con la atenuación adecuada. Para transmitir audio, conecta por separado la salida de la tarjeta a la entrada de micrófono de la radio.

Para una radio de serie, usa [Dock 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q). En esa versión, las entradas SI4732 sirven de referencia. [Quansheng Dock](https://github.com/nicsure/QuanshengDock) es el programa de escritorio original y la referencia del protocolo.

### Esquema de conexiones

[![Conexiones de audio y USB–UART entre el PC y las clavijas TRS de 2,5 y 3,5 mm del UV-K5 V1](assets/scheme-quansheng-pc.png)](assets/scheme-quansheng-pc.png)

El divisor R3/R4 en línea discontinua se usa con una señal TXD de 5 V. Con un adaptador TTL de 3,3 V, conecta TXD directamente a UART RX. Pulsa el esquema para verlo a tamaño completo.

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

[frequency-presets.json](frequency-presets.json) contiene una lista inicial de VHF, UHF, CB y SI4732, con los canales numerados LPD y PMR y los 40 canales de la cuadrícula C de CB. Los nombres de los canales conservan su grafía original. Los cambios en la lista común se guardan en `/var/lib/sdr-audio/frequencies.json`. El escaneo se detiene en el primer canal con actividad detectada.
