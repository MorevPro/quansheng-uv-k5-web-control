#!/usr/bin/env python3
"""Read the F4HWN v4.3 LCD over the K5Viewer UART protocol."""

import base64
import os
import select
import sys
import time

from dock_bridge import emit, serial_open, usb_serial_ports


HEADER = b"\xaa\x55"
KEEPALIVE = b"\x55\xaa\x00\x00"
KEEPALIVE_INTERVAL = 0.2
FRAME_TIMEOUT = 5
SCREEN_SIZE = 1024
BLOCK_SIZE = 8
BLOCK_COUNT = SCREEN_SIZE // BLOCK_SIZE
DELTA_SIZE = BLOCK_SIZE + 1


class K5ViewerScreen:
    def __init__(self):
        self.buffer = bytearray()
        self.pixels = bytearray(SCREEN_SIZE)

    def update(self, data):
        self.buffer.extend(data)
        received = False
        while len(self.buffer) >= 5:
            start = self.buffer.find(HEADER)
            if start < 0:
                del self.buffer[:-1]
                break
            del self.buffer[:start]
            if len(self.buffer) < 5:
                break
            kind = self.buffer[2]
            length = int.from_bytes(self.buffer[3:5], "big")
            full = kind == 1 and length == SCREEN_SIZE
            delta = kind == 2 and 0 < length <= BLOCK_COUNT * DELTA_SIZE and length % DELTA_SIZE == 0
            if not (full or delta):
                del self.buffer[0]
                continue
            end = 5 + length
            if len(self.buffer) <= end:
                break
            if self.buffer[end] != 0x0A:
                del self.buffer[0]
                continue
            payload = self.buffer[5:end]
            del self.buffer[:end + 1]
            if full:
                self.pixels[:] = payload
            else:
                blocks = payload[::DELTA_SIZE]
                if any(block >= BLOCK_COUNT for block in blocks):
                    continue
                for index, block in enumerate(blocks):
                    source = index * DELTA_SIZE + 1
                    target = block * BLOCK_SIZE
                    self.pixels[target:target + BLOCK_SIZE] = payload[source:source + BLOCK_SIZE]
            received = True
        return received

    def lcd_pages(self):
        # K5Viewer stores eight horizontal pixels in each byte. The web
        # display uses controller pages with eight vertical pixels per byte.
        pages = bytearray(SCREEN_SIZE)
        for page in range(8):
            for row in range(8):
                offset = (page * 8 + row) * 16
                for column, value in enumerate(self.pixels[offset:offset + 16]):
                    for bit in range(8):
                        pages[page * 128 + column * 8 + bit] |= ((value >> bit) & 1) << row
        return base64.b64encode(pages).decode("ascii")


def stream_screen(fd, snapshot):
    screen = K5ViewerScreen()
    last_frame = time.monotonic()
    next_ping = last_frame

    while True:
        now = time.monotonic()
        if now >= last_frame + FRAME_TIMEOUT:
            raise TimeoutError("K5Viewer LCD timed out")
        if now >= next_ping:
            os.write(fd, KEEPALIVE)
            next_ping = now + KEEPALIVE_INTERVAL

        ready = select.select([fd, 0], [], [], max(0, next_ping - time.monotonic()))[0]
        if 0 in ready and not os.read(0, 4096):
            return
        if fd not in ready:
            continue
        chunk = os.read(fd, 4096)
        if not chunk:
            raise ConnectionError("Serial disconnected")
        if screen.update(chunk):
            last_frame = time.monotonic()
            frame = screen.lcd_pages()
            seen = int(time.time())
            if (not snapshot["online"] or frame != snapshot["screen_b64"]
                    or seen - snapshot["last_seen"] >= 2):
                snapshot.update(online=True, screen_b64=frame, last_seen=seen)
                emit(snapshot)


def main(path):
    snapshot = {"online": False, "transport_connected": False, "multiple_serial_ports": False,
                "device": None, "screen_b64": None, "last_seen": None}
    while True:
        candidates = usb_serial_ports() if path == "auto" else [path]
        snapshot["multiple_serial_ports"] = len(candidates) > 1
        if len(candidates) == 1:
            fd = None
            try:
                fd = serial_open(candidates[0])
                snapshot.update(transport_connected=True, device=candidates[0])
                emit(snapshot)
                stream_screen(fd, snapshot)
                return
            except TimeoutError:
                snapshot.update(online=False, screen_b64=None, last_seen=None)
            except OSError:
                snapshot.update(online=False, transport_connected=False, device=None,
                                screen_b64=None, last_seen=None)
            finally:
                if fd is not None:
                    os.close(fd)
        else:
            snapshot.update(transport_connected=False, device=None)
        emit(snapshot)
        ready = select.select([0], [], [], 2)[0]
        if ready and not os.read(0, 4096):
            return


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "auto")
