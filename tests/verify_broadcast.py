import base64
import collections
import http.client
import json
import os
import pty
import runpy
import select
import socket
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path.cwd()
bridge = runpy.run_path(str(root / "dock_bridge.py"))
auth = "Basic " + base64.b64encode(b"operator:local-test-password").decode()
headers = {"Authorization": auth, "X-SDR-Control": "1", "Content-Type": "application/json"}


def test(legacy, wfm=False, diagnostic=False):
    master, slave = pty.openpty()
    channel = os.ttyname(slave)
    port_socket = socket.socket()
    port_socket.bind(("127.0.0.1", 0))
    port = port_socket.getsockname()[1]
    port_socket.close()
    mode, frequency = 0, 0
    received = collections.deque()
    lcd = bytes((0x99 if i < 128 else (i ^ (i // 128))) & 255 for i in range(1024))
    stopped = threading.Event()

    def send_reply(payload):
        cipher = bytes(value ^ bridge["XOR"][i % 16] for i, value in enumerate(payload))
        os.write(master, b"\xab\xcd" + struct.pack("<H", len(cipher)) + cipher + b"\xff\xff\xdc\xba")

    def serial():
        nonlocal mode, frequency
        buffer = bytearray()
        while not stopped.is_set():
            if not select.select([master], [], [], 0.1)[0]:
                continue
            buffer.extend(os.read(master, 8192))
            while len(buffer) >= 4:
                if buffer[:2] != b"\xab\xcd":
                    del buffer[0]
                    continue
                length = int.from_bytes(buffer[2:4], "little")
                if len(buffer) < length + 8:
                    break
                encoded = buffer[4:4+length]
                del buffer[:length+8]
                data = bytes(value ^ bridge["XOR"][i % 16] for i, value in enumerate(encoded))
                command = int.from_bytes(data[:2], "little")
                received.append((command, data[4:]))
                if command == 0x0514:
                    send_reply(b"\x15\x05\x10\x00" + (b"EGZUMER0_32_21q\0" if legacy else b"EGZUMER0_32_21y\0" if diagnostic else b"EGZUMER0_32_21w\0" if wfm else b"EGZUMER0_32_21h\0"))
                elif command == 0x0803:
                    os.write(master, b"\xef" + lcd)
                elif command == 0x0880 and not legacy:
                    operation, _, khz, sequence = struct.unpack("<BBHH", data[4:])
                    if operation == 6:
                        time.sleep(0.012)
                        send_reply(b"\x80\x09\x06\x00" + struct.pack("<BBHH", 5, khz % 100, khz, sequence))
                        continue
                    if operation:
                        time.sleep(0.22)
                        mode, frequency = operation - 1, khz
                    send_reply(b"\x80\x09\x06\x00" + struct.pack("<BBHH", mode, 0, frequency, sequence))

    running = threading.Thread(target=serial)
    running.start()

    def request(method, path, body=None, request_headers=headers):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            connection.request(method, "/api/radio" + path, json.dumps(body) if body is not None else None, request_headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def until(check):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            try:
                status, raw = request("GET", "")
                snapshot = json.loads(raw)
                if status == 200 and check(snapshot):
                    return snapshot
            except OSError:
                pass
            time.sleep(0.05)
        raise AssertionError("State not reached")

    with tempfile.TemporaryDirectory() as state:
        if not wfm:
            saved = [{"id":"local","name":"local","frequency_mhz":145.1,"mode":"FM"},
                     {"id":"catalog-lw-153","name":"my name","mode":"AM","frequency_mhz":0.153,"receiver":"Si4732"}]
            Path(state,"frequencies.json").write_text(json.dumps(saved if legacy else {"presets":saved}))
        process = subprocess.Popen(
            ["node", "--import", "./tests/mock-audio.mjs", "audio-server.mjs"],
            env={**os.environ, "CONTROL_PASSWORD": "local-test-password", "USER_PASSWORD": "local-user-password",
                 "SERIAL_DEVICE": channel, "STATE_DIRECTORY": state, "PORT": str(port), "TX_ENABLED": "1", "TX_ALSA_DEVICE": "default"},
            stdout=subprocess.DEVNULL,
        )
        try:
            initial = until(lambda data: data["online"] and data["screen_b64"] and not data["hf_pending"])
            assert base64.b64decode(initial["screen_b64"]) == lcd
            assert initial["tx_enabled"]
            if not wfm:
                migrated = json.loads(Path(state,"frequencies.json").read_text())
                assert migrated["broadcastEdition"] == "B26"
                assert migrated["presets"][0] == saved[0]
                assert migrated["presets"][1]["name"] == "my name"
            if legacy:
                assert initial["hf"] is None
                assert request("POST", "/hf", {"mode": "AM", "frequency_khz": 1000})[0] == 409
                assert request("POST", "/key", {"key": "MENU"})[0] == 202
                time.sleep(0.5)
                assert any(command == 0x0801 and payload[0] == 10 for command, payload in received)
                print("Legacy Dock: LCD, key and TX availability preserved")
                return

            assert initial['wfm_supported'] == wfm
            for khz in [63990, 87654, 108010]:
                assert request("POST", "/hf", {"mode": "WFM", "frequency_khz": khz})[0] == 400
            catalog = json.loads(request("GET", "/presets")[1])
            assert len({p["id"] for p in catalog}) == len(catalog)
            assert len([p for p in catalog if p.get("region") == "cn"]) == 40
            for mhz, mode, expected in [(0.149, "AM", 400), (0.150, "AM", 200), (0.1525, "AM", 400),
                                        (1.600, "FM", 400), (1.600, "AM", 200), (7.111, "LSB", 200),
                                        (28.123, "USB", 200), (64.01, "WFM", 200), (107.895, "WFM", 400)]:
                status, raw = request("POST", "/presets", {"action":"add", "name":"demo", "mode":mode, "frequency_mhz":mhz})
                assert status == expected, (mhz, status, raw[:90])
                if status == 200:
                    assert json.loads(raw)[-1]["receiver"] == "Si4732"
            if not wfm:
                assert request("POST", "/hf", {"mode":"WFM", "frequency_khz":87500})[0] == 409
                assert request("POST", "/presets/select", {"id":"catalog-fm-98"})[0] == 409
            else:
                assert request("POST", "/presets/select", {"id":"catalog-fm-98"})[0] == 202
                until(lambda d: d["hf"]["mode"] == "WFM" and d["hf"]["frequency_khz"] == 98000)
                assert any(c==0x0880 and p[:4]==struct.pack("<BBH",5,0,9800) for c,p in received)
                assert request("POST", "/tx/start")[0] == 409
            assert initial["hf"] == {"mode": "off", "frequency_khz": 0}
            assert request("POST", "/hf", {"mode": "USB", "frequency_khz": 30001})[0] == 400
            user_headers = {**headers, "Authorization": "Basic " + base64.b64encode(b"user:local-user-password").decode()}
            assert request("POST", "/hf", {"mode": "AM", "frequency_khz": 1000}, user_headers)[0] == 403
            for hf_mode, khz in [("AM", 1000), ("USB", 14250), ("LSB", 7100)]:
                assert request("POST", "/hf", {"mode": hf_mode, "frequency_khz": khz})[0] == 202
                assert request("POST", "/tx/start")[0] == 409
                state = until(lambda data: data["hf"]["mode"] == hf_mode and not data["hf_pending"])
                assert state["hf"]["frequency_khz"] == khz and not state["tx_enabled"]
                assert base64.b64decode(state["screen_b64"]) == lcd
                assert request("POST", "/key", {"key": "MENU"})[0] == 409
                assert request("POST", "/tx/start")[0] == 409

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=os.environ.get("CHROME_PATH"),
                    args=["--no-sandbox"],
                )
                page = browser.new_page(extra_http_headers={"Authorization": auth})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{port}/operator")
                page.wait_for_function("radioSnapshot?.hf?.mode === 'LSB'")
                page.wait_for_function("document.querySelector('#lcd canvas') !== null")
                assert page.locator("#ptt").is_disabled()
                page.wait_for_selector("button[data-preset]")
                for lang in ("en", "de", "fr", "es", "zh", "ru"):
                    page.locator("#language").select_option(lang)
                    assert page.locator("#station-search").get_attribute("placeholder")
                    assert not page.locator("#hf-form, .preset-description").count()
                page.locator("#station-region").select_option("cn")
                assert page.locator("button[data-preset]").count() == 40
                page.locator("#station-search").fill("5990")
                assert page.locator("button[data-preset]").count() == 1
                assert page.evaluate("slotActive(['23:00','24:00','ежедн.'], new Date('2026-12-16T23:59:00Z'))")
                assert not page.evaluate("slotActive(['23:00','24:00','ежедн.'], new Date('2027-03-28T23:59:00Z'))")
                page.locator("#station-search").fill("")
                page.locator("#station-now").check()
                assert page.evaluate("visiblePresets.every(p => p.slots?.some(slot => slotActive(slot, new Date())))")
                page.locator("#station-now").uncheck()
                page.locator("#station-region").select_option("")
                page.locator("#preset-section").select_option("lw")
                page.locator("#preset-row-catalog-lw-153").click()
                until(lambda d: d["hf"]["frequency_khz"] == 153 and not d["hf_pending"])
                page.locator("#preset-section").select_option("broadcast-fm")
                page.locator("#preset-row-catalog-fm-98").click()
                if wfm:
                    until(lambda d: d["hf"]["frequency_khz"] == 98000 and not d["hf_pending"])
                else:
                    assert '0.32.21x' in page.locator("#preset-status").inner_text()
                page.wait_for_function("audioBand && !radioSnapshot.hf_pending")
                if wfm:
                    page.locator('[data-key="UP"]').click()
                    until(lambda d: d["hf"]["frequency_khz"] == 98010)
                    for key in ["7", "1", "0", "0", "MENU"]:
                        page.locator(f'[data-key="{key}"]').click()
                    until(lambda d: d["hf"] == {"frequency_khz":7100, "mode":"AM"})
                    page.locator('[data-mode="LSB"]').click()
                    until(lambda d: d["hf"]["mode"] == "LSB")
                    assert page.locator("#ptt").is_disabled()
                    page.wait_for_function("audioBand === '7100 LSB'")
                    # Inject a tone into the analyser only, never into the sound output.
                    page.evaluate("""() => {
                      window.tone = audioContext.createOscillator();
                      tone.frequency.value = 1000;
                      tone.connect(analyser);
                      tone.start();
                      receivePlaying = true;
                    }""")
                    page.wait_for_function("""() => wfCtx.getImageData(194, 0, 12, 1).data
                        .some((v,i) => i % 4 === 0 && v > 150)""", timeout=3500)
                    page.evaluate("tone.stop()")
                if diagnostic:
                    page.locator("#scan-start").click()
                    state = until(lambda d: d["spectrum"].get("hf") and d["spectrum"]["seq"] >= 2)
                    spec = state["spectrum"]
                    assert spec["levels"] == [x % 100 for x in range(7088,7113)], spec
                    assert not state["tx_enabled"]
                    page.locator("#scan-stop").click()
                    until(lambda d: not d["spectrum"]["active"] and not d["hf_pending"])
                    assert frequency == 7100
                    page.locator("#scan-start").click()
                    page.wait_for_function("radioSnapshot.spectrum.hf && radioSnapshot.spectrum.seq >= 1")
                    page.locator("#waterfall").scroll_into_view_if_needed()
                    plot = page.locator("#waterfall").bounding_box()
                    page.mouse.click(plot["x"] + plot["width"] * .75, plot["y"] + 2)
                    until(lambda d: d["hf"]["frequency_khz"] == 7106 and not d["hf_pending"])
                    send_reply(b"\x80\x09\x06\x00" + struct.pack("<BBHH", 1, 0, 900, 0))
                    until(lambda d: d["hf"] == {"mode":"AM", "frequency_khz":900})
                    assert request("POST", "/tx/start")[0] == 409
                for width in (1440, 768, 390):
                    page.set_viewport_size({"width": width, "height": 1000})
                    size = page.locator("#lcd canvas").bounding_box()
                    assert abs(size["width"] / size["height"] - 2) < 0.015, size
                    lcd_box = page.locator("#lcd").bounding_box()
                    assert abs(size["height"] - lcd_box["height"]) < 1 and size["x"] >= 0
                    if width > 620:
                        plot = page.locator(".plotbox").bounding_box()
                        assert abs(plot["height"] - size["height"]) < 1 and abs(plot["y"] - size["y"]) < 1
                    assert size["x"] + size["width"] <= width + 1
                    assert page.locator("#lcd canvas").evaluate("c => c.width === 128 && c.height === 64")
                page.locator("#preset-add").click()
                page.locator("#preset-name").fill("New LW")
                page.locator("#preset-frequency").fill("0.171")
                page.locator("#preset-mode").select_option("AM")
                page.locator("#preset-form button[type=submit]").click()
                page.wait_for_selector("#preset-dialog", state="hidden")
                assert json.loads(request("GET", "/presets")[1])[-1]["section"] == "lw"
                page.locator("#preset-section").select_option("")
                page.locator("#preset-row-ham-qrs-28055").click()
                until(lambda data: data["hf"]["frequency_khz"] == 28055 and not data["hf_pending"])
                page.locator("#preset-row-midland-14410000" if wfm else "#preset-row-local").click()
                until(lambda data: data["hf"]["mode"] == "off" and not data["hf_pending"] and data["tx_enabled"] and not data["preset_busy"] and data["current_preset_id"])
                band = page.locator('button[data-key="1"]')
                band.wait_for()
                received.clear()
                band.click(delay=520)
                time.sleep(1.7)
                assert [payload[0] for command,payload in received if command==0x0801] == [1,19], list(received)
                assert not errors, errors
                browser.close()

            assert not any(command == 0x0801 and payload[0] == 16 for command, payload in received)
            print("WFM" if wfm else "0.32.21h", "WebSDR: operator ACL, AM/USB/LSB, PTT gating while changing and receiving, VHF return, LCD at 1440/768/390 px")
        finally:
            process.terminate()
            process.wait(timeout=5)
            stopped.set()
            running.join(timeout=2)
            os.close(slave)
            os.close(master)


test(False, True, True)
test(False, True)
test(False)
test(True)
