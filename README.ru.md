# Веб-пульт Quansheng UV-K5

[English](README.md) · [Русский](README.ru.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [中文](README.zh.md) · [Español](README.es.md)

## Что умеет веб-пульт

Управляйте Quansheng UV-K5 из браузера. Веб-пульт показывает экран рации, клавиатуру и уровень сигнала.

- **Частоты.** Переключайтесь одним нажатием, сортируйте список по частоте или названию и сохраняйте избранное. Оператор может редактировать общий список.
- **Сканирование.** Поиск по списку останавливается на первом канале с обнаруженной активностью. Для обзора диапазона есть анализатор спектра и водопад.
- **Приём (RX).** Слушайте прямой эфир и записывайте звук в браузере с поддержкой записи.
- **Передача (TX).** Оператор может удалённо пользоваться клавиатурой рации и менять настройки. Если передающий аудиотракт подключён и включён, удерживайте PTT и говорите в микрофон браузера. Пользователь может слушать, переключать и сканировать частоты из списка.

![Пульт оператора с экраном рации, спектром, водопадом, списком частот и кнопкой PTT](assets/operator-panel.png)

## Что подключить

Подключите Quansheng UV-K5 к компьютеру с Linux через совместимый адаптер USB–UART на 3,3 В. Установите скорость 38 400 бод. По UART идут команды и данные экрана. Для приёма соедините выход динамика рации со входом звуковой карты ALSA через подходящий аттенюатор. Для передачи звука соедините выход звуковой карты с микрофонным входом рации отдельным кабелем.

Установите [прошивку Quansheng Dock](https://github.com/nicsure/quansheng-dock-fw). Проект проверен с [версией 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q). Исходный настольный пульт и описание протокола доступны в проекте [Quansheng Dock](https://github.com/nicsure/QuanshengDock).

### Схема подключения

```mermaid
flowchart LR
    subgraph TVBOX["Linux"]
        direction TB
        TVC["USB: команды"]
        TVA["USB: звук"]
    end
    subgraph MEGA["USB UART (Arduino Mega 2560)"]
        direction TB
        MU["USB"]
        MT["D18 / TX1 — 5 В"]
        MR["D19 / RX1"]
        MG["GND"]
    end
    subgraph CARD["USB-звуковая карта"]
        direction TB
        SU["USB"]
        OT["OUT 3,5 мм: TIP / L"]
        OR["OUT: RING / R — не подключать"]
        OG["OUT: SLEEVE / GND"]
        MI["MIC IN: TIP / сигнал — сверить с картой (входные TIP и RING можно объединить)"]
        MG2["MIC IN: SLEEVE / GND"]
    end
    subgraph RADIO["Quansheng UV-K5"]
        direction TB
        subgraph J35["Штекер 3,5 мм"]
            direction TB
            T35["TIP — не подключать"]
            R35["RING — MIC IN / звук TX"]
            S35["SLEEVE — UART RX, не земля"]
        end
        subgraph J25["Штекер 2,5 мм"]
            direction TB
            T25["TIP — SPK OUT / звук RX"]
            R25["RING — UART TX"]
            S25["SLEEVE — GND"]
        end
    end
    R1["R1: 1 кОм (?)"]
    U(("U ≈ 3,3 В (?)"))
    R2["R2: 2 кОм (?)"]
    R3["R3: 47 кОм"]
    C1["C1: 47 мкФ, плюс к рации"]
    R4["R4: 47 кОм"]
    C2["C2: неполярный 1–10 мкФ или 47 мкФ с проверкой полярности"]
    G(("Общая GND"))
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

Оставьте контакт питания адаптера и кончик штекера 3,5 мм рации неподключёнными. На основании штекера 3,5 мм находится UART RX. Общая земля находится на основании штекера 2,5 мм. Проверьте распиновку входа звуковой карты и начните с низкого уровня звука.

## Программные модули

- [audio-server.mjs](audio-server.mjs) — основной движок. Node.js отвечает за вход, веб-пульт и отправку команд мосту. FFmpeg передаёт приёмный звук в браузер и обрабатывает микрофон при включённой PTT.
- [dock_bridge.py](dock_bridge.py) — мост Python. Он отправляет команды и читает экран и спектр рации. По умолчанию работает напрямую через USB. При желании можно использовать локальный [QDNH](https://github.com/nicsure/QDNH).
- [control.html](control.html) — интерфейс браузера с экраном, звуком, списком частот и водопадом.

## Веб-разработка

Меняйте интерфейс и переводы в `control.html`, сервер в `audio-server.mjs`, команды рации в `dock_bridge.py`. Установка пакетов npm и сборка не нужны. Запустите команды из папки репозитория в Linux с Node.js, Python 3 и FFmpeg.

```sh
node --check audio-server.mjs
python3 -m py_compile dock_bridge.py
mkdir -p .local-state
STATE_DIRECTORY="$PWD/.local-state" CONTROL_PASSWORD=operator-demo USER_PASSWORD=user-demo node audio-server.mjs
```

Откройте [локальную проверку](http://127.0.0.1:8090/healthz). Вход через браузер и микрофон проверяйте по HTTPS. Пароли из примера предназначены для локальной разработки.

## Развёртывание в Linux

Выполните команды на Debian или Ubuntu из папки репозитория. При первой установке создайте системного пользователя и файл настроек. При обновлении пропустите команды их создания и сохраните действующий `/etc/sdr-control.env`.

```sh
sudo apt install nodejs python3 ffmpeg alsa-utils nginx
sudo useradd --system --home-dir /opt/sdr-audio --shell /usr/sbin/nologin sdr-audio
sudo install -d /opt/sdr-audio
sudo install -m 0600 sdr-control.env.example /etc/sdr-control.env
sudoedit /etc/sdr-control.env
sudo install -m 0644 audio-server.mjs scan-ai.mjs control.html dock_bridge.py frequency-presets.json /opt/sdr-audio/
sudo install -m 0644 sdr-audio.service /etc/systemd/system/
sudo sync -f /opt/sdr-audio
sudo systemctl daemon-reload
sudo systemctl enable sdr-audio
sudo systemctl restart sdr-audio
```

Задайте разные пароли `CONTROL_PASSWORD` для оператора и `USER_PASSWORD` для пользователя. С `SERIAL_DEVICE=auto` сервер находит единственный USB-порт и восстанавливает связь после переподключения. Если портов несколько, задайте нужный явно. Устройства звука покажут `arecord -L` и `aplay -L`.

Возьмите [пример Nginx](nginx.example.conf) для проксирования HTTPS на `127.0.0.1:8090`. Укажите домен и пути к сертификату, затем выполните `sudo nginx -t` и `sudo systemctl reload nginx`. Проверка сервиса доступна через `curl http://127.0.0.1:8090/healthz`. Поле `online` показывает связь с рацией, `audio` — наличие звукового потока.

Откройте главную страницу и введите один из паролей. Оператор управляет рацией и редактирует общий список. Пользователь слушает, переключает и сканирует частоты, хранит избранное в браузере. У пользователя кнопка PTT заблокирована. PTT доступна оператору после подключения передающего аудиотракта, настройки `TX_ALSA_DEVICE`, включения `TX_ENABLED=1` и выдачи браузеру доступа к микрофону. Спектральный проход UV-K5 временно прерывает приём звука.

Для подключения через QDNH используйте [qdnh.service](qdnh.service), [start-qdnh.py](start-qdnh.py) и [дополнение systemd](sdr-audio-qdnh.conf). Установите QDNH и .NET в `/opt/qdnh/app/` и `/opt/qdnh/dotnet/`, поместите скрипт запуска в `/opt/qdnh/` и явно задайте порт в `SERIAL_DEVICE`. Установите `qdnh.service` в `/etc/systemd/system/`, а дополнение для веб-пульта — в `/etc/systemd/system/sdr-audio.service.d/`. Затем перечитайте настройки systemd и перезапустите пульт.

## Справочник частот

В [frequency-presets.json](frequency-presets.json) есть начальный список VHF, UHF и CB. В него входят нумерованные каналы LPD и PMR, а также 40 каналов сетки C диапазона CB. Названия сохранены в исходном написании. Общие изменения записываются в `/var/lib/sdr-audio/frequencies.json`. Сканирование останавливается на первом канале с обнаруженной активностью.
