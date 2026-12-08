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
from statistics import median
import sys
import termios
import time

XOR = bytes.fromhex("16 6c 14 e6 2e 91 0d 40 21 35 d5 40 13 03 e9 80")
KEYS = {**{str(n): n for n in range(10)},
        "MENU": 10, "UP": 11, "DOWN": 12, "EXIT": 13,
        "SCAN": 14, "FN": 15, "SIDE1": 18, "SIDE2": 17}
PTT = 16
RELEASE = 19
SCREEN_POLL_INTERVAL = 2.0
SCREEN_REDRAW_DELAY = 0.06
SCREEN_REPLY_TIMEOUT = 0.75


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

    def stop_channel_scan(result, found=None):
        nonlocal scan_target, next_poll, previous_spectrum
        status = snapshot["channel_scan"]
        status.update(active=False, result=result, found=found)
        scan_queue.clear()
        scan_target = None
        if previous_spectrum is not None:
            snapshot["spectrum"] = previous_spectrum
            previous_spectrum = None
        snapshot["spectrum"]["active"] = bool(found)
        if not found:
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
                             "MENU", str(("FM", "AM", "USB").index(modulation)),
                             "MENU", "EXIT", "EXIT"))
        snapshot["modulation_requested"] = modulation
        snapshot["modulation_applied"] = None
        snapshot["preset_busy"] = True
        pending_modulation = modulation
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
                buf.clear()
                # QuanshengDock performs this harmless wake/redraw key cycle
                # before requesting the screen (Comms.OpenPortLoop).
                os.write(fd, frame(0x0801, (13).to_bytes(2, "little")))
                time.sleep(0.05)
                os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                os.write(fd, frame(0x0514, bytes.fromhex("6a 39 57 64")))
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
                changed, screen_received = parse_buffer(buf, snapshot, sweep)
                if screen_received:
                    if screen_action is None and screen_retry_frame == (snapshot["screen_b64"],):
                        screen_action = (time.monotonic() + SCREEN_REDRAW_DELAY, False)
                    screen_reply_deadline = screen_retry_frame = None
                if screen_received or (changed and time.monotonic() - last_emit > 0.15):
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
                    if not isinstance(command, dict):
                        continue
                    if snapshot["channel_scan"]["active"]:
                        if command.get("channel_scan_stop"):
                            stop_channel_scan("stopped")
                        elif "preset_mhz" in command:
                            stop_channel_scan("stopped", found=command.get("preset_id"))
                        else:
                            continue
                        snapshot["preset_busy"] = False
                    if snapshot["preset_busy"]:
                        continue
                    if command.get("channel_scan") and not ptt_active:
                        pending_keys.clear()
                        if release_at is not None:
                            os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                            release_at = None
                            snapshot["spectrum"]["active"] = False
                        scan_queue.extend(command["channel_scan"])
                        previous_spectrum = snapshot["spectrum"].copy()
                        snapshot["channel_scan"] = {"active": True, "run": command["run"],
                                                    "checked": 0, "total": len(scan_queue), "unread": 0}
                        snapshot["preset_busy"] = True
                        advance_channel_scan()
                        continue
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
                    elif isinstance(command, dict) and "preset_mhz" in command:
                        frequency, modulation = command["preset_mhz"], command.get("modulation")
                        if (not ptt_active and isinstance(frequency, (int, float))
                                and not isinstance(frequency, bool) and 18 <= frequency <= 600
                                and modulation in ("FM", "AM", "USB")):
                            pending_keys.clear()
                            if release_at is not None:
                                os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
                                release_at = None
                            snapshot["preset_busy"] = True
                            if not snapshot["spectrum"]["active"]:
                                # A zero-density tune is only handled inside the Dock scan loop.
                                payload = round(frequency * 100000).to_bytes(4, "little") + bytes(4) + b"\x01\x00"
                                os.write(fd, frame(0x0808, payload))
                            preset_tune = (time.monotonic() + 0.15, frequency, modulation, command.get("preset_id"), False)
                            emit(snapshot)
                    elif isinstance(command, dict) and "tune_mhz" in command:
                        frequency = command["tune_mhz"]
                        if (not ptt_active
                                and isinstance(frequency, (int, float)) and not isinstance(frequency, bool)
                                and 50 <= frequency <= 600):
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
            if ptt_active and time.monotonic() - ptt_last_seen > 1.5:
                ptt_active = False
                os.write(fd, frame(0x0801, RELEASE.to_bytes(2, "little")))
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
                release_at = now + (0.12 if snapshot["preset_busy"] else 0.08)
            if (snapshot["preset_busy"] and preset_tune is None and preset_modulation is None
                    and not pending_keys and release_at is None and not snapshot["channel_scan"]["active"]):
                snapshot["preset_busy"] = False
                emit(snapshot)
            if (not snapshot["preset_busy"] and not snapshot["spectrum"]["active"]
                    and not pending_keys and release_at is None and screen_reply_deadline is None):
                if screen_action and now >= screen_action[0]:
                    request_screen(now, retry_if_unchanged=screen_action[1])
                    screen_action = None
                elif screen_action is None and now >= next_poll:
                    request_screen(now)
            if snapshot["last_seen"] and time.time() - snapshot["last_seen"] > 20 and snapshot["online"]:
                snapshot["online"] = False
                snapshot["modulation_applied"] = None
                emit(snapshot)
        except (OSError, ConnectionError):
            os.close(fd)
            fd = None
            snapshot["online"] = False
            snapshot["transport_connected"] = False
            snapshot["device"] = None
            snapshot["current_preset_id"] = None
            snapshot["resume_after_preset_id"] = None
            snapshot["screen_b64"] = None
            snapshot["modulation_applied"] = None
            pending_keys.clear()
            release_at = None
            ptt_active = False
            preset_tune = preset_modulation = pending_modulation = None
            screen_reply_deadline = screen_retry_frame = screen_action = None
            if snapshot["channel_scan"]["active"]:
                snapshot["channel_scan"].update(active=False, result="error")
            scan_queue.clear()
            scan_target = None
            if previous_spectrum is not None:
                snapshot["spectrum"] = previous_spectrum
                previous_spectrum = None
            snapshot["preset_busy"] = False
            snapshot["spectrum"]["active"] = False
            emit(snapshot)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "auto")
