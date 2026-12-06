#!/usr/bin/env python3
"""Headless bridge for nicsure's Quansheng Dock UART protocol.

Reads JSON commands on stdin and writes JSON snapshots on stdout.  The radio
firmware is EGZUMER0_32_21q. PTT is gated by the web server and a watchdog.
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
import sys
import termios
import time

XOR = bytes.fromhex("16 6c 14 e6 2e 91 0d 40 21 35 d5 40 13 03 e9 80")
KEYS = {**{str(n): n for n in range(10)},
        "MENU": 10, "UP": 11, "DOWN": 12, "EXIT": 13,
        "SCAN": 14, "FN": 15, "SIDE1": 18, "SIDE2": 17}
PTT = 16
RELEASE = 19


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


def parse_buffer(buf, snapshot, sweep=None):
    changed = False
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
        elif len(buf) >= 2 and buf[0:2] == b"\xab\xcd":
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
    return changed


def usb_serial_ports():
    return glob("/dev/ttyUSB[0-9]*") + glob("/dev/ttyACM[0-9]*")


def main(path):
    qdnh_host = os.environ.get("QDNH_HOST")
    qdnh_port = int(os.environ.get("QDNH_PORT", "18823"))
    qdnh_password = os.environ.get("CONTROL_PASSWORD", "")
    auto_detect = path == "auto" and not qdnh_host
    snapshot = {"online": False, "transport_connected": False, "multiple_serial_ports": False,
                "device": None, "firmware": None, "mode": None,
                "battery_v": None, "signal": None, "cursor": None, "screen": {},
                "screen_b64": None, "last_seen": None,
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
    last_emit = 0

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
                buf.clear()
                # QuanshengDock performs this harmless wake/redraw key cycle
                # before requesting the screen (Comms.OpenPortLoop).
                os.write(fd, frame(0x0801, (13).to_bytes(2, "little")))
                time.sleep(0.05)
                os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                os.write(fd, frame(0x0514, bytes.fromhex("6a 39 57 64")))
                os.write(fd, frame(0x0803))
                next_poll = time.monotonic() + 2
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
            readable, _, _ = select.select([fd, 0], [], [], 0.1)
            if fd in readable:
                chunk = os.read(fd, 4096)
                if not chunk:
                    raise ConnectionError("QDNH disconnected")
                buf.extend(chunk)
                if parse_buffer(buf, snapshot, sweep) and time.monotonic() - last_emit > 0.15:
                    emit(snapshot)
                    last_emit = time.monotonic()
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
                    if ptt == "start" and not snapshot["spectrum"]["active"]:
                        pending_keys.clear()
                        if release_at is not None:
                            os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                            release_at = None
                        ptt_active = True
                        ptt_last_seen = time.monotonic()
                        os.write(fd, frame(0x0801, PTT.to_bytes(2, "little")))
                        continue
                    if ptt == "keepalive" and ptt_active:
                        ptt_last_seen = time.monotonic()
                        os.write(fd, frame(0x0801, PTT.to_bytes(2, "little")))
                        continue
                    if ptt == "stop" and ptt_active:
                        ptt_active = False
                        os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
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
                            if release_at is not None:
                                os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                                release_at = None
                            if ptt_active:
                                os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                                ptt_active = False
                            scan_command = 0x0809 if snapshot["spectrum"]["active"] else 0x0808
                            pending_keys.clear()
                            sweep.clear()
                            buf.clear()
                            snapshot["spectrum"]["run_id"] += 1
                            snapshot["spectrum"].update(active=True, center_mhz=center,
                                                        span_mhz=step * (bins - 1) / 100000,
                                                        requested_span_mhz=span, bins=bins, levels=[],
                                                        updated_at=None)
                            os.write(fd, frame(scan_command, payload))
                            emit(snapshot)
                    elif isinstance(command, dict) and command.get("scan") == "stop":
                        if snapshot["spectrum"]["active"]:
                            os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                            snapshot["spectrum"]["active"] = False
                            sweep.clear()
                            buf.clear()
                            next_poll = time.monotonic() + 0.2
                            emit(snapshot)
                    elif isinstance(command, dict) and "tune_mhz" in command:
                        frequency = command["tune_mhz"]
                        if (not ptt_active
                                and isinstance(frequency, (int, float)) and not isinstance(frequency, bool)
                                and 50 <= frequency <= 600):
                            frequency = round(frequency * 100000) / 100000
                            payload = (round(frequency * 100000).to_bytes(4, "little")
                                       + (0).to_bytes(4, "little") + (0).to_bytes(2, "little"))
                            os.write(fd, frame(0x0809, payload))
                            snapshot["spectrum"]["active"] = False
                            snapshot["tuned_mhz"] = frequency
                            sweep.clear()
                            buf.clear()
                            next_poll = time.monotonic() + 0.2
                            emit(snapshot)
                    elif isinstance(command, dict) and "modulation" in command:
                        modulation = command["modulation"]
                        if (modulation in ("FM", "AM", "USB") and not ptt_active
                                and not snapshot["spectrum"]["active"]
                                and len(pending_keys) == 0 and release_at is None):
                            # Firmware menu item 13 is Demodu. Numeric submenu values
                            # 0/1/2 select FM/AM/USB on the installed Dock firmware.
                            pending_keys.extend(("EXIT", "EXIT", "MENU", "1", "3",
                                                 "MENU", str(("FM", "AM", "USB").index(modulation)),
                                                 "MENU", "EXIT"))
                            snapshot["modulation_requested"] = modulation
                            emit(snapshot)
                    elif (key in KEYS and len(pending_keys) < 32 and not ptt_active
                          and not snapshot["spectrum"]["active"]):
                        pending_keys.append(key)
                    elif (isinstance(command, dict) and command.get("refresh")
                          and not snapshot["spectrum"]["active"]):
                        os.write(fd, frame(0x0803))
            if release_at and time.monotonic() >= release_at:
                os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                release_at = None
                os.write(fd, frame(0x0803))
                next_key_at = time.monotonic() + 0.05
            if ptt_active and time.monotonic() - ptt_last_seen > 1.5:
                ptt_active = False
                os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
            if not ptt_active and release_at is None and pending_keys and time.monotonic() >= next_key_at:
                key = pending_keys.popleft()
                os.write(fd, frame(0x0801, KEYS[key].to_bytes(2, "little")))
                release_at = time.monotonic() + 0.08
            if not snapshot["spectrum"]["active"] and time.monotonic() >= next_poll:
                os.write(fd, frame(0x0803))
                next_poll = time.monotonic() + 2
            if snapshot["last_seen"] and time.time() - snapshot["last_seen"] > 20 and snapshot["online"]:
                snapshot["online"] = False
                emit(snapshot)
        except (OSError, ConnectionError):
            os.close(fd)
            fd = None
            snapshot["online"] = False
            snapshot["transport_connected"] = False
            snapshot["device"] = None
            snapshot["screen_b64"] = None
            pending_keys.clear()
            release_at = None
            ptt_active = False
            snapshot["spectrum"]["active"] = False
            emit(snapshot)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "auto")
