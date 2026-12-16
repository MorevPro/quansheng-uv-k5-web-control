#!/usr/bin/env python3
"""Headless bridge for nicsure's Quansheng Dock UART protocol.

Reads JSON commands on stdin and writes JSON snapshots on stdout.  The radio
firmware supports Dock 0.32.21q and the SI4732 fork. PTT is gated by the web server and a watchdog.
Protocol reference: https://github.com/nicsure/QuanshengDock (GPL-2.0).
"""

import base64
from collections import deque
import json
import hashlib
from glob import glob
import os
import select
import signal
import socket
from statistics import median
import sys
import termios
import time

XOR = bytes.fromhex("16 6c 14 e6 2e 91 0d 40 21 35 d5 40 13 03 e9 80")
KEYS = {**{str(n): n for n in range(10)},
        "MENU": 10, "UP": 11, "DOWN": 12, "EXIT": 13,
        "BAND": 1, "SCAN": 14, "FN": 15, "SIDE1": 18, "SIDE2": 17}
PTT = 16
RELEASE = 19
SCREEN_POLL_INTERVAL = 2.0
SCREEN_REDRAW_DELAY = 0.06
SCREEN_REPLY_TIMEOUT = 0.75
DOCK_SESSION = bytes.fromhex("6a 39 57 64")
SQL_SETTINGS_ADDRESS = 0x0E70
MODULATIONS = ("FM", "AM", "USB")
HF_MODES = ("off", "AM", "USB", "LSB", "WFM")
WFM_FIRMWARES = ("0.32.21w", "0.32.21x", "0.32.21y")
HF_FIRMWARES = ("0.32.21h", *WFM_FIRMWARES)
HF_TIMEOUT = 10.0


def valid_receiver_command(mode, khz, firmware):
    if type(khz) is not int:
        return False
    if mode == "off":
        return khz == 0
    if mode == "WFM":
        return ((firmware or "").replace("_", ".").endswith(WFM_FIRMWARES)
                and 64000 <= khz <= 108000 and khz % 10 == 0)
    return mode in ("AM", "USB", "LSB") and 150 <= khz <= 30000


def crc16(data):
    crc = 0
    for value in data:
        crc ^= value << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xffff
    return crc


def frame(command, payload=b""):
    plain = command.to_bytes(2, "little") + len(payload).to_bytes(2, "little") + payload
    body = plain + crc16(plain).to_bytes(2, "little")
    cipher = bytes(value ^ XOR[i % 16] for i, value in enumerate(body))
    return b"\xab\xcd" + len(plain).to_bytes(2, "little") + cipher + b"\xdc\xba"


def serial_open(path):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attrs = termios.tcgetattr(fd)
        attrs[0] = 0
        attrs[1] = 0
        attrs[2] = termios.CS8 | termios.CLOCAL | termios.CREAD
        attrs[3] = 0
        attrs[4] = termios.B38400
        attrs[5] = termios.B38400
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except (OSError, termios.error):
        os.close(fd)
        raise
    return fd


def qdnh_open(host, port, password):
    """Connect to QDNH's serial TCP port using its SHA-256 challenge."""
    sock = socket.create_connection((host, port), timeout=5)
    try:
        salt = bytearray()
        while len(salt) < 32:
            chunk = sock.recv(32 - len(salt))
            if not chunk:
                raise ConnectionError("QDNH closed during authentication")
            salt.extend(chunk)
        sock.sendall(hashlib.sha256(password.encode("ascii") + salt).digest())
        sock.settimeout(None)
        return sock.detach()
    finally:
        sock.close()


def emit(snapshot):
    print(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), flush=True)


def parse_buffer(buf, snapshot, sweep=None, eeprom_replies=None, hf_replies=None):
    changed = False
    screen_received = False
    while buf:
        if buf[0] == 0xef:
            # GetScreen replies with EF followed by the 128x64 monochrome
            # LCD framebuffer (8 pages of 128 columns, 8 vertical pixels/byte).
            if len(buf) < 1025:
                break
            snapshot["screen_b64"] = base64.b64encode(bytes(buf[1:1025])).decode("ascii")
            del buf[:1025]
            snapshot["online"] = True
            snapshot["last_seen"] = int(time.time())
            changed = True
            screen_received = True
        elif buf[0] == 0xb5:
            if len(buf) < 6:
                break
            kind, x, row, scale, length = buf[1:6]
            if kind > 10:
                del buf[0]
                continue
            total = 6 + (0 if kind == 6 else length)
            if len(buf) < total:
                break
            data = bytes(buf[6:total])
            del buf[:total]
            snapshot["online"] = True
            snapshot["last_seen"] = int(time.time())
            changed = True
            if kind in (0, 1, 2, 3):
                while x > 128:
                    x -= 128
                    row += 1
                text = data.decode("ascii", "replace").rstrip("\x00")
                snapshot["screen"][f"{row}:{x}"] = {"row": row, "x": x, "text": text,
                                                        "scale": 1.5 if kind == 0 else (2 if kind == 3 else scale / 6)}
            elif kind == 5:
                snapshot["screen"] = {k: v for k, v in snapshot["screen"].items()
                                      if not x <= v["row"] <= row}
            elif kind == 6:
                snapshot["mode"] = "TX" if x & 1 else "RX" if x & 2 else "ожидание"
                snapshot["battery_v"] = round(min(length * 0.04, 8.4), 2)
            elif kind == 7:
                snapshot["cursor"] = {"row": x, "active": bool(row)}
            elif kind == 8:
                snapshot["signal"] = x
        elif buf[0] == 0xab:
            if len(buf) < 2:
                break
            if buf[1] != 0xcd:
                del buf[0]
                continue
            if len(buf) < 4:
                break
            length = int.from_bytes(buf[2:4], "little")
            if length > 256:
                del buf[0]
                continue
            total = length + 8
            if len(buf) < total:
                break
            packet = bytes(buf[:total])
            del buf[:total]
            if packet[-2:] != b"\xdc\xba":
                continue
            plain = bytes(value ^ XOR[i % 16] for i, value in enumerate(packet[4:4 + length]))
            if len(plain) >= 4 and plain[:2] == b"\x15\x05":
                snapshot["firmware"] = plain[4:].split(b"\0", 1)[0].decode("ascii", "replace")
                snapshot["online"] = True
                snapshot["last_seen"] = int(time.time())
                changed = True
            elif hf_replies is not None and len(plain) == 10 and plain[:4] == b"\x80\x09\x06\x00":
                mode, result = plain[4:6]
                if mode == 5:
                    sequence = int.from_bytes(plain[8:10], "little")
                    hf_replies[sequence] = ("RSSI", result, int.from_bytes(plain[6:8], "little"))
                elif mode < len(HF_MODES) and result <= 3:
                    sequence = int.from_bytes(plain[8:10], "little")
                    khz = int.from_bytes(plain[6:8], "little")
                    hf_replies[sequence] = (HF_MODES[mode], result, khz * 10 if HF_MODES[mode] == "WFM" else khz)
            elif (eeprom_replies is not None and len(plain) == 16
                  and plain[:4] == b"\x1c\x05\x0c\x00" and plain[6] == 8):
                eeprom_replies[int.from_bytes(plain[4:6], "little")] = plain[8:16]
            elif (len(plain) >= 6 and plain[:2] == b"\x08\x09"
                  and snapshot["spectrum"]["active"] and sweep is not None):
                count, sync = plain[4:6]
                if count > len(plain) - 6:
                    continue
                if sync == 0 and sweep:
                    if len(sweep) == snapshot["spectrum"]["bins"]:
                        snapshot["spectrum"]["levels"] = sweep.copy()
                        snapshot["spectrum"]["seq"] += 1
                        snapshot["spectrum"]["updated_at"] = int(time.time())
                        changed = True
                    sweep.clear()
                sweep.extend(plain[6:6 + count])
                snapshot["online"] = True
                snapshot["last_seen"] = int(time.time())
        else:
            del buf[0]
    return changed, screen_received


def usb_serial_ports():
    return glob("/dev/ttyUSB[0-9]*") + glob("/dev/ttyACM[0-9]*")


def main(path):
    qdnh_host = os.environ.get("QDNH_HOST")
    qdnh_port = int(os.environ.get("QDNH_PORT", "18823"))
    qdnh_password = os.environ.get("CONTROL_PASSWORD", "")
    auto_detect = path == "auto" and not qdnh_host
    snapshot = {"online": False, "transport_connected": False, "multiple_serial_ports": False,
                "device": None, "firmware": None, "mode": None, "preset_busy": False,
                "channel_scan": {"active": False},
                "current_preset_id": None, "resume_after_preset_id": None,
                "battery_v": None, "signal": None, "cursor": None, "screen": {},
                "screen_b64": None, "last_seen": None, "modulation_applied": None,
                "hf": None, "hf_pending": False, "hf_error": None, "hf_request_id": None,
                "spectrum": {"active": False, "center_mhz": 145.5, "span_mhz": 1.0,
                             "bins": 25, "levels": [], "seq": 0, "run_id": 0,
                             "updated_at": None}}
    buf = bytearray()
    sweep = []
    command_buf = bytearray()
    pending_keys = deque()
    fd = None
    release_at = None
    ptt_active = False
    ptt_last_seen = 0
    next_key_at = 0
    next_poll = 0
    screen_action = None
    screen_reply_deadline = None
    screen_retry_frame = None
    last_emit = 0
    preset_tune = None
    preset_modulation = None
    pending_modulation = None
    scan_queue = deque()
    scan_target = None
    scan_samples = []
    scan_sequence = -1
    scan_ready = 0
    scan_deadline = 0
    previous_spectrum = None
    scan_retried = False
    after_scan_setup = None
    settings_read = None
    settings_replies = {}
    saved_sql = None
    restore_sql = False
    sql_restoring = False
    keep_scan_open = False
    ptt_id = None
    releasing_ptt_id = None
    hf_sequence = 0
    hf_request = None
    hf_replies = {}
    hf_scan = None
    previous_modulation = None
    restore_modulation = None
    modulation_restoring = None

    def read_settings(address, on_read):
        nonlocal settings_read
        settings_replies.pop(address, None)
        settings_read = (address, time.monotonic() + 1, on_read)
        payload = address.to_bytes(2, "little") + b"\x08\x00" + DOCK_SESSION
        os.write(fd, frame(0x051B, payload))

    def stop_channel_scan(result, found=None):
        nonlocal scan_target, next_poll, previous_spectrum, restore_sql
        status = snapshot["channel_scan"]
        status.update(active=False, result=result, found=found)
        scan_queue.clear()
        scan_target = None
        if previous_spectrum is not None:
            snapshot["spectrum"] = previous_spectrum
            previous_spectrum = None
        snapshot["spectrum"]["active"] = bool(found)
        if not keep_scan_open:
            restore_sql = True
        if not found and after_scan_setup is None:
            os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
            snapshot["spectrum"]["active"] = False
            sweep.clear()
            buf.clear()
            next_poll = time.monotonic() + 0.3
        emit(snapshot)

    def advance_channel_scan(retry=False):
        nonlocal scan_target, scan_ready, scan_deadline, scan_sequence, scan_retried
        status = snapshot["channel_scan"]
        if not retry:
            if not scan_queue:
                stop_channel_scan("error" if status["unread"] == status["total"] else "quiet")
                return
            scan_target = scan_queue.popleft()
            status["checked"] += 1
            status["current"] = scan_target[0]
        scan_retried = retry
        _, frequency, _ = scan_target
        payload = (round(frequency * 100000).to_bytes(4, "little") + (5000).to_bytes(4, "little")
                   + (3).to_bytes(2, "little"))
        spectrum = snapshot["spectrum"]
        command = 0x0809 if spectrum["active"] else 0x0808
        spectrum.update(active=True, bins=3, levels=[], center_mhz=frequency, span_mhz=0.1)
        sweep.clear()
        scan_samples.clear()
        scan_sequence = spectrum["seq"]
        scan_ready = time.monotonic() + 0.12
        scan_deadline = scan_ready + 1.15
        os.write(fd, frame(command, payload))
        emit(snapshot)

    def send_hf(operation, khz=0, preset_id=None):
        nonlocal hf_sequence, hf_request
        hf_sequence = hf_sequence % 65535 + 1
        # Operation 5 uses 10 kHz units to fit the 16-bit Dock field.
        if operation == 5:
            khz //= 10
        os.write(fd, frame(0x0880, bytes((operation, 0)) + khz.to_bytes(2, "little")
                           + hf_sequence.to_bytes(2, "little")))
        timeout = 1.0 if operation == 0 else HF_TIMEOUT
        hf_request = (hf_sequence, time.monotonic() + timeout, operation, preset_id)
        snapshot["hf_pending"] = True

    def probe_hf():
        nonlocal hf_sequence
        hf_sequence = hf_sequence % 65535 + 1
        point = hf_scan["first"] + len(hf_scan["row"]) * hf_scan["step"]
        hf_scan.update(sequence=hf_sequence, point=point, deadline=time.monotonic() + 1.5)
        os.write(fd, frame(0x0880, bytes((6, 0)) + point.to_bytes(2, "little")
                           + hf_sequence.to_bytes(2, "little")))

    def end_hf_scan():
        nonlocal hf_scan
        if hf_scan:
            snapshot["spectrum"] = hf_scan["previous"]
            hf_scan = None

    def begin_hf_scan(bins, step):
        nonlocal hf_scan
        hf = snapshot["hf"]
        fm = hf["mode"] == "WFM"
        scale = 10 if fm else 1
        low, high = (6400, 10800) if fm else (150, 30000)
        width = (bins - 1) * step
        first = max(low, min(high - width, hf["frequency_khz"] // scale - width // 2))
        hf_scan = dict(first=first, step=step, row=[], previous=snapshot["spectrum"])
        snapshot["spectrum"] = dict(active=True, hf=True, bins=bins, seq=0, levels=[],
            run_id=time.monotonic_ns(), center_mhz=(first + width / 2) * scale / 1000,
            span_mhz=width * scale / 1000, updated_at=None)
        probe_hf()
        emit(snapshot)

    def hf_blocks_radio():
        return (snapshot["hf_pending"]
                or (snapshot["hf"] is not None and snapshot["hf"]["mode"] != "off"))

    def request_screen(now, retry_if_unchanged=False):
        nonlocal next_poll, screen_reply_deadline, screen_retry_frame
        os.write(fd, frame(0x0803))
        next_poll = now + SCREEN_POLL_INTERVAL
        screen_reply_deadline = now + SCREEN_REPLY_TIMEOUT
        screen_retry_frame = (snapshot["screen_b64"],) if retry_if_unchanged else None

    def tune_frequency(frequency, preset_id=None, resume=False):
        payload = round(frequency * 100000).to_bytes(4, "little") + bytes(6)
        os.write(fd, frame(0x0809, payload))
        snapshot["spectrum"]["active"] = False
        snapshot["tuned_mhz"] = frequency
        snapshot["current_preset_id"] = preset_id
        snapshot["resume_after_preset_id"] = preset_id if resume else None
        sweep.clear()
        emit(snapshot)

    def queue_modulation(modulation):
        nonlocal pending_modulation
        # Firmware menu item 13 is Demodu, with FM, AM and USB at indices 0–2.
        pending_keys.extend(("EXIT", "EXIT", "MENU", "1", "3",
                             "MENU", str(MODULATIONS.index(modulation)),
                             "MENU", "EXIT", "EXIT"))
        snapshot["modulation_requested"] = modulation
        snapshot["modulation_applied"] = None
        snapshot["preset_busy"] = True
        pending_modulation = modulation
        emit(snapshot)

    def queue_squelch(level):
        # Sql is the last visible menu item in Dock 0.32.21q.
        pending_keys.extend(("EXIT", "EXIT", "MENU", "0", "1", "UP",
                             "MENU", str(level), "MENU", "EXIT", "EXIT"))

    def scan_sql_read(data):
        nonlocal saved_sql, after_scan_setup
        if not snapshot["spectrum"].get("preparing"):
            return
        if data is None or data[1] > 9:
            after_scan_setup = None
            snapshot["spectrum"]["preparing"] = False
            snapshot["scan_error"] = "sql_read_failed"
            if snapshot["channel_scan"]["active"]:
                stop_channel_scan("error")
            return
        saved_sql = data[1]
        snapshot["scan_sql_previous"] = saved_sql
        if saved_sql:
            queue_squelch(0)

    def prepare_scan(start_scan):
        nonlocal after_scan_setup, release_at, screen_action, restore_sql
        if release_at is not None or snapshot["spectrum"]["active"]:
            os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
            release_at = None
        snapshot["spectrum"]["active"] = False
        sweep.clear()
        screen_action = None
        pending_keys.clear()
        snapshot["preset_busy"] = True
        snapshot["scan_error"] = None
        snapshot["spectrum"]["preparing"] = True
        restore_sql = False
        after_scan_setup = start_scan
        if saved_sql is None:
            read_settings(SQL_SETTINGS_ADDRESS, scan_sql_read)
        emit(snapshot)

    def start_spectrum(center, span, bins, step, payload):
        sweep.clear()
        buf.clear()
        snapshot["spectrum"]["run_id"] += 1
        snapshot["spectrum"].update(active=True, center_mhz=center,
                                    span_mhz=step * (bins - 1) / 100000,
                                    requested_span_mhz=span, bins=bins, levels=[],
                                    updated_at=None)
        os.write(fd, frame(0x0808, payload))
        emit(snapshot)

    def begin_preset(frequency, modulation, preset_id):
        nonlocal preset_tune, release_at
        pending_keys.clear()
        if release_at is not None:
            os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
            release_at = None
        snapshot["preset_busy"] = True
        if not snapshot["spectrum"]["active"]:
            # A zero-density tune is handled only inside the Dock scan loop.
            payload = round(frequency * 100000).to_bytes(4, "little") + bytes(4) + b"\x01\x00"
            os.write(fd, frame(0x0808, payload))
        preset_tune = (time.monotonic() + 0.15, frequency, modulation, preset_id, False)
        emit(snapshot)

    def preset_selection(command):
        frequency = command.get("preset_mhz")
        modulation = command.get("modulation")
        if (ptt_active or not isinstance(frequency, (int, float))
                or isinstance(frequency, bool) or not 18 <= frequency <= 600
                or modulation not in ("FM", "AM", "USB")):
            return None
        return frequency, modulation, command.get("preset_id")

    def prepare_ptt(session_id):
        nonlocal ptt_id, ptt_last_seen
        ptt_id = session_id
        ptt_last_seen = time.monotonic()
        snapshot["preset_busy"] = True
        snapshot["ptt_ready"] = None
        snapshot["ptt_failed"] = None
        snapshot["ptt_released"] = None
        if snapshot["modulation_applied"] in MODULATIONS:
            set_tx_modulation(snapshot["modulation_applied"])
        else:
            read_settings(0x0EA8, read_tx_vfo)

    def read_tx_vfo(data):
        if ptt_id is None:
            return
        if data is None or data[3] > 1:
            set_tx_modulation(None)
            return
        vfo = data[3]
        read_settings(0x0E80, lambda indices: read_tx_channel(vfo, indices))

    def read_tx_channel(vfo, indices):
        if ptt_id is None:
            return
        channel = indices[vfo * 3] if indices is not None else 255
        if channel < 200:
            address = channel * 16
        elif channel < 207:
            address = 0x0C80 + (channel - 200) * 32 + vfo * 16
        else:
            set_tx_modulation(None)
            return
        read_settings(address + 8, lambda data: set_tx_modulation(
            MODULATIONS[data[3] >> 4] if data is not None and data[3] >> 4 < len(MODULATIONS) else None))

    def set_tx_modulation(modulation):
        nonlocal ptt_id, previous_modulation
        if ptt_id is None:
            return
        if modulation is None:
            snapshot["ptt_failed"] = ptt_id
            ptt_id = None
            return
        previous_modulation = modulation
        if modulation == "FM":
            snapshot["modulation_applied"] = "FM"
        else:
            queue_modulation("FM")

    def release_ptt():
        nonlocal ptt_active, ptt_id, previous_modulation, restore_modulation, screen_action, next_key_at
        nonlocal releasing_ptt_id
        if ptt_active:
            os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
            next_key_at = time.monotonic() + 0.25
        ptt_active = False
        releasing_ptt_id = ptt_id
        ptt_id = snapshot["ptt_ready"] = None
        if previous_modulation and previous_modulation != "FM":
            restore_modulation = previous_modulation
        previous_modulation = None
        screen_action = (time.monotonic() + SCREEN_REDRAW_DELAY, True)
        emit(snapshot)

    def stop_on_signal(_signum, _frame):
        if fd is not None:
            try:
                os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
            except OSError:
                pass
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop_on_signal)
    signal.signal(signal.SIGINT, stop_on_signal)
    while True:
        if fd is None:
            device = path
            if auto_detect:
                candidates = usb_serial_ports()
                snapshot["multiple_serial_ports"] = len(candidates) > 1
                if len(candidates) != 1:
                    emit(snapshot)
                    time.sleep(2)
                    continue
                device = candidates[0]
            try:
                fd = (qdnh_open(qdnh_host, qdnh_port, qdnh_password)
                      if qdnh_host else serial_open(device))
                connected_at = time.monotonic()
                buf.clear()
                # QuanshengDock performs this harmless wake/redraw key cycle
                # before requesting the screen (Comms.OpenPortLoop).
                os.write(fd, frame(0x0801, (13).to_bytes(2, "little")))
                time.sleep(0.05)
                os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                os.write(fd, frame(0x0514, DOCK_SESSION))
                send_hf(0)
                request_screen(time.monotonic())
                snapshot["device"] = device
                snapshot["transport_connected"] = True
                emit(snapshot)
            except (OSError, termios.error):
                if fd is not None:
                    os.close(fd)
                    fd = None
                snapshot["online"] = False
                snapshot["transport_connected"] = False
                emit(snapshot)
                time.sleep(2)
                continue
        try:
            now = time.monotonic()
            deadlines = [now + 0.1]
            deadlines.extend(t for t in (release_at, screen_reply_deadline) if t is not None)
            deadlines.extend(task[0] for task in (preset_tune, preset_modulation) if task)
            if settings_read:
                deadlines.append(settings_read[1])
            if screen_reply_deadline is None and release_at is None:
                if pending_keys and not ptt_active:
                    deadlines.append(next_key_at)
                elif not snapshot["preset_busy"] and not snapshot["spectrum"]["active"]:
                    deadlines.append(screen_action[0] if screen_action else next_poll)
            readable, _, _ = select.select([fd, 0], [], [], max(0, min(deadlines) - now))
            if fd in readable:
                chunk = os.read(fd, 4096)
                if not chunk:
                    raise ConnectionError("QDNH disconnected")
                buf.extend(chunk)
                was_online = snapshot["online"]
                changed, screen_received = parse_buffer(buf, snapshot, sweep, settings_replies, hf_replies)
                # A power cycle can leave the USB adapter open. Re-establish
                # capabilities when frames return after the initial probe timed out.
                if (not was_online and snapshot["online"] and hf_request is None
                        and not ptt_active and not ptt_id):
                    os.write(fd, frame(0x0514, DOCK_SESSION))
                    send_hf(0)
                if screen_received:
                    if screen_action is None and screen_retry_frame == (snapshot["screen_b64"],):
                        screen_action = (time.monotonic() + SCREEN_REDRAW_DELAY, False)
                    screen_reply_deadline = screen_retry_frame = None
                if screen_received or (changed and time.monotonic() - last_emit > 0.15):
                    emit(snapshot)
                    last_emit = time.monotonic()
            # Sequence zero is a local keypad change or the probe watchdog.
            local = hf_replies.pop(0, None)
            if local and local[0] != "RSSI" and local[1] in (0, 3):
                end_hf_scan()
                snapshot.update(hf=dict(mode=local[0], frequency_khz=local[2]),
                                hf_error="receiver" if local[1] else None,
                                current_preset_id=None, modulation_applied=None,
                                last_seen=time.time(), signal=None)
                screen_action = (time.monotonic(), False)
                emit(snapshot)
            if hf_scan:
                sample = hf_replies.pop(hf_scan["sequence"], None)
                if sample and sample[0] == "RSSI" and sample[2] == hf_scan["point"]:
                    snapshot["last_seen"] = time.time()
                    row = hf_scan["row"]
                    row.append(sample[1])
                    spec = snapshot["spectrum"]
                    if len(row) == spec["bins"]:
                        spec.update(levels=row, seq=spec["seq"]+1, updated_at=time.time())
                        hf_scan["row"] = []
                        emit(snapshot)
                    probe_hf()
                elif sample or time.monotonic() > hf_scan["deadline"]:
                    end_hf_scan()
                    snapshot["scan_error"] = "SI4732 RSSI"
                    send_hf(0)
                    emit(snapshot)
            if hf_request:
                sequence, deadline, operation, preset_id = hf_request
                reply = hf_replies.pop(sequence, None)
                if reply is not None and reply[0] != "RSSI":
                    mode, result, khz = reply
                    snapshot["hf"] = {"mode": mode, "frequency_khz": khz}
                    snapshot["last_seen"] = time.time()
                    if mode != "off":
                        snapshot["mode"] = "RX"
                    snapshot["hf_pending"] = False
                    snapshot["hf_error"] = (None, "invalid", "busy", "receiver")[result]
                    if operation and result in (0, 3):
                        snapshot["current_preset_id"] = preset_id if result == 0 else None
                        snapshot["resume_after_preset_id"] = None
                        snapshot["modulation_applied"] = None
                        snapshot["signal"] = None
                        snapshot["mode"] = "RX" if mode != "off" else None
                        screen_action = (time.monotonic(), False)
                    hf_request = None
                    emit(snapshot)
                elif time.monotonic() >= deadline:
                    hf_request = None
                    if snapshot["hf"] is not None or (snapshot["firmware"] or "").replace("_", ".").endswith(HF_FIRMWARES):
                        # Keep TX gated until a status query establishes the actual receiver.
                        snapshot["hf_error"] = "timeout"
                        send_hf(0)
                    else:
                        snapshot["hf_pending"] = False
                    emit(snapshot)
            hf_replies.clear()
            if 0 in readable:
                chunk = os.read(0, 4096)
                if not chunk:
                    return
                command_buf.extend(chunk)
                while b"\n" in command_buf:
                    line, _, command_buf = command_buf.partition(b"\n")
                    try:
                        command = json.loads(line)
                    except (ValueError, UnicodeDecodeError):
                        continue
                    key = command.get("key") if isinstance(command, dict) else None
                    ptt = command.get("ptt") if isinstance(command, dict) else None
                    if not isinstance(command, dict):
                        continue
                    if command.get("scan_squelch_restore") and keep_scan_open:
                        keep_scan_open = False
                        restore_sql = True
                        snapshot["preset_busy"] = True
                        if snapshot["channel_scan"]["active"]:
                            stop_channel_scan("stopped")
                            after_scan_setup = None
                            snapshot["spectrum"]["preparing"] = False
                        continue
                    if "hf_scan" in command:
                        bins, step = command["hf_scan"], command.get("step")
                        if (not hf_scan and not hf_request and snapshot["hf"]
                                and snapshot["hf"]["mode"] != "off" and not snapshot["hf_error"]
                                and (snapshot["firmware"] or "").replace("_", ".").endswith("0.32.21y")
                                and type(bins) is int and 3 <= bins <= 127 and bins % 2
                                and type(step) is int and step in (1, 2, 5, 10)):
                            begin_hf_scan(bins, step)
                        continue
                    if hf_scan and ("hf" in command or command.get("scan") == "stop"):
                        end_hf_scan()
                        if "hf" not in command:
                            hf = snapshot["hf"]
                            send_hf(HF_MODES.index(hf["mode"]) + 1, hf["frequency_khz"], snapshot["current_preset_id"])
                            emit(snapshot)
                            continue
                    if "hf" in command:
                        snapshot["hf_request_id"] = command.get("hf_request_id")
                        mode = command["hf"]
                        khz = command.get("frequency_khz", 0)
                        if (valid_receiver_command(mode, khz, snapshot["firmware"])
                                and snapshot["hf"] is not None and hf_request is None
                                and not (ptt_id or releasing_ptt_id or ptt_active or pending_keys
                                         or release_at or snapshot["preset_busy"]
                                         or snapshot["spectrum"]["active"] or snapshot["spectrum"].get("preparing")
                                         or snapshot["channel_scan"]["active"])):
                            snapshot["hf_error"] = None
                            send_hf(HF_MODES.index(mode) + 1, khz, command.get("preset_id"))
                        else:
                            snapshot["hf_error"] = "busy"
                        emit(snapshot)
                        continue
                    if ptt:
                        session_id = command.get("id")
                        if hf_blocks_radio() and ptt != "stop":
                            if ptt == "prepare":
                                snapshot["ptt_failed"] = session_id
                                emit(snapshot)
                            continue
                        if (ptt == "prepare" and isinstance(session_id, str)
                                and ptt_id is None and not snapshot["preset_busy"]
                                and not snapshot["spectrum"]["active"]):
                            prepare_ptt(session_id)
                        elif session_id and session_id == ptt_id:
                            if ptt == "stop":
                                release_ptt()
                            elif (ptt == "start" and snapshot.get("ptt_ready") == ptt_id
                                  or ptt == "keepalive" and ptt_active):
                                ptt_active = True
                                ptt_last_seen = time.monotonic()
                                os.write(fd, frame(0x0801, PTT.to_bytes(2, "little")))
                        elif ptt == "stop" and session_id and not ptt_id and not releasing_ptt_id:
                            snapshot["ptt_released"] = session_id
                            emit(snapshot)
                        continue
                    if hf_blocks_radio() and not command.get("refresh"):
                        continue
                    selection = preset_selection(command) if "preset_mhz" in command else None
                    if snapshot["channel_scan"]["active"]:
                        preparing = after_scan_setup is not None
                        if command.get("channel_scan_stop"):
                            stop_channel_scan("stopped")
                        elif selection:
                            stop_channel_scan("stopped", found=None if preparing else selection[2])
                        else:
                            continue
                        if preparing:
                            after_scan_setup = None
                            snapshot["spectrum"]["preparing"] = False
                            if selection:
                                after_scan_setup = lambda selection=selection: begin_preset(*selection)
                            continue
                        snapshot["preset_busy"] = False
                    if command.get("scan") == "stop" and snapshot["spectrum"].get("preparing"):
                        after_scan_setup = None
                        snapshot["spectrum"]["preparing"] = False
                        restore_sql = True
                        emit(snapshot)
                        continue
                    if snapshot["preset_busy"]:
                        continue
                    if command.get("channel_scan") and not ptt_active:
                        keep_scan_open = bool(command.get("keep_squelch_open"))
                        scan_queue.extend(command["channel_scan"])
                        previous_spectrum = snapshot["spectrum"].copy()
                        snapshot["channel_scan"] = {"active": True, "run": command["run"],
                                                    "checked": 0, "total": len(scan_queue), "unread": 0}
                        prepare_scan(advance_channel_scan)
                        continue
                    if isinstance(command, dict) and command.get("scan") == "start":
                        center = command.get("center_mhz")
                        span = command.get("span_mhz")
                        bins = command.get("bins", 25)
                        if (isinstance(center, (int, float)) and not isinstance(center, bool)
                                and isinstance(span, (int, float)) and not isinstance(span, bool)
                                and 50 <= center - span / 2 and center + span / 2 <= 600
                                and span in (0.25, 0.5, 1.0, 2.0)
                                and isinstance(bins, int) and not isinstance(bins, bool)
                                and 3 <= bins <= 767 and bins % 2 == 1):
                            mid = round(center * 100000)
                            step = round(span * 100000 / (bins - 1))
                            payload = (mid.to_bytes(4, "little") + step.to_bytes(4, "little")
                                       + bins.to_bytes(2, "little"))
                            if not ptt_active:
                                prepare_scan(lambda center=center, span=span, bins=bins, step=step,
                                                    payload=payload: start_spectrum(center, span, bins, step, payload))
                    elif isinstance(command, dict) and command.get("scan") == "stop":
                        if snapshot["spectrum"]["active"]:
                            os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                            snapshot["spectrum"]["active"] = False
                            restore_sql = True
                            snapshot["preset_busy"] = bool(saved_sql)
                            sweep.clear()
                            buf.clear()
                            next_poll = time.monotonic() + 0.2
                            emit(snapshot)
                    elif selection:
                        begin_preset(*selection)
                    elif isinstance(command, dict) and "tune_mhz" in command:
                        frequency = command["tune_mhz"]
                        if (not ptt_active
                                and isinstance(frequency, (int, float)) and not isinstance(frequency, bool)
                                and 50 <= frequency <= 600):
                            restore_sql = True
                            snapshot["preset_busy"] = bool(saved_sql)
                            tune_frequency(round(frequency * 100000) / 100000)
                            screen_action = (time.monotonic() + SCREEN_REDRAW_DELAY, True)
                    elif isinstance(command, dict) and "modulation" in command:
                        modulation = command["modulation"]
                        if (modulation in ("FM", "AM", "USB") and not ptt_active
                                and not snapshot["spectrum"]["active"]
                                and len(pending_keys) == 0 and release_at is None):
                            queue_modulation(modulation)
                    elif (key in KEYS and len(pending_keys) < 32 and not ptt_active
                          and not snapshot["spectrum"]["active"]):
                        snapshot["current_preset_id"] = None
                        snapshot["resume_after_preset_id"] = None
                        snapshot["modulation_applied"] = None
                        pending_keys.append(key)
                    elif (isinstance(command, dict) and command.get("refresh")
                          and not snapshot["spectrum"]["active"]):
                        screen_action = (time.monotonic(), False)
            if settings_read:
                address, deadline, on_read = settings_read
                if address in settings_replies or time.monotonic() >= deadline:
                    settings_read = None
                    on_read(settings_replies.pop(address, None))
            if scan_target:
                spectrum = snapshot["spectrum"]
                now = time.monotonic()
                if now >= scan_ready and spectrum["seq"] != scan_sequence and len(spectrum["levels"]) == 3:
                    scan_sequence = spectrum["seq"]
                    left, center, right = spectrum["levels"]
                    scan_samples.append(center - max(left, right))
                    if len(scan_samples) >= 3:
                        if median(scan_samples) >= 8:
                            preset_id, frequency, modulation = scan_target
                            stop_channel_scan("found", found=preset_id)
                            preset_tune = (now, frequency, modulation, preset_id, True)
                        else:
                            advance_channel_scan()
                elif now >= scan_deadline:
                    os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                    spectrum["active"] = False
                    buf.clear()
                    if scan_retried:
                        snapshot["channel_scan"]["unread"] += 1
                        advance_channel_scan()
                    else:
                        advance_channel_scan(retry=True)
            if preset_tune and time.monotonic() >= preset_tune[0]:
                _, frequency, modulation, preset_id, resume = preset_tune
                preset_tune = None
                tune_frequency(frequency, preset_id, resume)
                if modulation == snapshot["modulation_applied"] == "FM":
                    screen_action = (time.monotonic() + SCREEN_REDRAW_DELAY, True)
                else:
                    preset_modulation = (time.monotonic() + 0.3, modulation)
            if preset_modulation and time.monotonic() >= preset_modulation[0]:
                _, modulation = preset_modulation
                preset_modulation = None
                queue_modulation(modulation)
            if release_at and time.monotonic() >= release_at:
                os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                release_at = None
                next_key_at = time.monotonic() + (0.10 if snapshot["preset_busy"] else 0.05)
                if not pending_keys:
                    screen_action = (time.monotonic() + SCREEN_REDRAW_DELAY, True)
                    if pending_modulation is not None:
                        snapshot["modulation_applied"] = pending_modulation
                        pending_modulation = None
            if ptt_id and time.monotonic() - ptt_last_seen > (1.5 if ptt_active else 7):
                release_ptt()
            now = time.monotonic()
            if screen_reply_deadline is not None and now >= screen_reply_deadline:
                if screen_action is None and screen_retry_frame is not None:
                    screen_action = (now, False)
                screen_reply_deadline = screen_retry_frame = None
                if buf[:1] == b"\xef":
                    buf.clear()
            # A full frame occupies the UART for about 270 ms. Keep screen
            # requests out of key sequences and wait for any frame in flight.
            if (not ptt_active and release_at is None and screen_reply_deadline is None
                    and pending_keys and now >= next_key_at):
                key = pending_keys.popleft()
                os.write(fd, frame(0x0801, KEYS[key].to_bytes(2, "little")))
                release_at = now + (0.65 if key == "BAND" else 0.12 if snapshot["preset_busy"] else 0.08)
            if (not pending_keys and release_at is None and settings_read is None
                    and preset_tune is None and preset_modulation is None):
                if after_scan_setup is not None:
                    start_scan = after_scan_setup
                    after_scan_setup = None
                    snapshot["spectrum"]["preparing"] = False
                    start_scan()
                if restore_modulation is not None and snapshot["online"]:
                    modulation = restore_modulation
                    restore_modulation = None
                    modulation_restoring = modulation
                    queue_modulation(modulation)
                elif modulation_restoring is not None:
                    modulation_restoring = None
                if releasing_ptt_id and not pending_keys and restore_modulation is None:
                    snapshot["ptt_released"] = releasing_ptt_id
                    releasing_ptt_id = None
                    emit(snapshot)
                if (ptt_id and previous_modulation and not pending_keys
                        and snapshot.get("ptt_ready") != ptt_id):
                    snapshot["ptt_ready"] = ptt_id
                    emit(snapshot)
                if (restore_sql and not pending_keys and preset_tune is None and snapshot["online"]
                        and not snapshot["spectrum"]["active"] and not snapshot["channel_scan"]["active"]):
                    restore_sql = False
                    if saved_sql:
                        queue_squelch(saved_sql)
                        snapshot["preset_busy"] = True
                        sql_restoring = True
                        emit(snapshot)
                    else:
                        saved_sql = None
                        snapshot["scan_sql_previous"] = None
                elif sql_restoring and not pending_keys:
                    saved_sql = None
                    snapshot["scan_sql_previous"] = None
                    sql_restoring = False
                if (snapshot["preset_busy"] and not ptt_id and not pending_keys
                        and preset_tune is None and not snapshot["channel_scan"]["active"]
                        and restore_modulation is None and not restore_sql):
                    snapshot["preset_busy"] = False
                    emit(snapshot)
            if (not snapshot["hf_pending"] and not snapshot["preset_busy"] and not snapshot["spectrum"]["active"]
                    and not pending_keys and release_at is None and screen_reply_deadline is None):
                if screen_action and now >= screen_action[0]:
                    request_screen(now, retry_if_unchanged=screen_action[1])
                    screen_action = None
                elif screen_action is None and now >= next_poll:
                    request_screen(now)
            if os.getenv("RADIO_PROTOCOL") == "auto" and not qdnh_host and not ptt_id:
                # The adapter can stay attached across a radio reboot.
                if (not snapshot["online"] and now-connected_at > 6) or (snapshot["firmware"] or "").startswith("TA1JS"):
                    return
            if snapshot["last_seen"] and time.time() - snapshot["last_seen"] > 20 and snapshot["online"]:
                snapshot["online"] = False
                snapshot["modulation_applied"] = None
                emit(snapshot)
        except (OSError, ConnectionError):
            os.close(fd)
            if os.getenv("RADIO_PROTOCOL") == "auto" and not qdnh_host:
                return
            fd = None
            snapshot["online"] = False
            snapshot["transport_connected"] = False
            snapshot["device"] = None
            snapshot["current_preset_id"] = None
            snapshot["resume_after_preset_id"] = None
            snapshot["screen_b64"] = None
            snapshot["hf"] = None
            snapshot["hf_pending"] = False
            snapshot["hf_error"] = None
            end_hf_scan()
            snapshot["hf_request_id"] = None
            hf_request = None
            hf_replies.clear()
            snapshot["modulation_applied"] = None
            pending_keys.clear()
            release_at = None
            ptt_active = False
            releasing_ptt_id = None
            ptt_id = snapshot["ptt_ready"] = snapshot["ptt_failed"] = None
            restore_modulation = previous_modulation or modulation_restoring or restore_modulation
            previous_modulation = modulation_restoring = None
            after_scan_setup = None
            settings_read = None
            settings_replies.clear()
            keep_scan_open = sql_restoring = False
            restore_sql = saved_sql is not None
            preset_tune = preset_modulation = pending_modulation = None
            screen_reply_deadline = screen_retry_frame = screen_action = None
            if snapshot["channel_scan"]["active"]:
                snapshot["channel_scan"].update(active=False, result="error")
            scan_queue.clear()
            scan_target = None
            if previous_spectrum is not None:
                snapshot["spectrum"] = previous_spectrum
                previous_spectrum = None
            snapshot["preset_busy"] = restore_sql or restore_modulation is not None
            snapshot["spectrum"]["preparing"] = False
            snapshot["spectrum"]["active"] = False
            emit(snapshot)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "auto")
