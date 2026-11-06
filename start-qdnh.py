#!/usr/bin/env python3
"""Run QDNH in serial-only mode with a private config and blocking stdin."""

import os
from pathlib import Path
import signal
import subprocess
import sys


def main():
    device = Path(os.environ["SERIAL_DEVICE"]).resolve(strict=True)
    if not device.name.startswith("tty"):
        raise ValueError("SERIAL_DEVICE must resolve to a tty")
    password = os.environ["CONTROL_PASSWORD"]
    if not password or "\n" in password or "\r" in password or not password.isascii():
        raise ValueError("CONTROL_PASSWORD must be nonempty single-line ASCII")
    base_port = int(os.environ.get("QDNH_BASE_PORT", "18822"))
    if not 1024 <= base_port < 65500:
        raise ValueError("invalid QDNH_BASE_PORT")

    subprocess.run(["/usr/bin/stty", "-F", str(device), "38400", "raw", "-echo"], check=True)
    config = Path("/var/lib/qdnh/default.conf")
    os.umask(0o077)
    config.write_text("\n".join((
        "AudioInput", "Disabled", "AudioOutput", "Disabled",
        "ComPort", device.name, "NetworkPort", str(base_port),
        "Password", password, "LatencyMils", "100",
        "Language", "en", "Mode", "serial", "",
    )))
    config.chmod(0o600)

    child = subprocess.Popen(
        ["/opt/qdnh/dotnet/dotnet", "/opt/qdnh/app/QDNH.dll", "-C", "default"],
        cwd="/var/lib/qdnh", stdin=subprocess.PIPE,
    )

    def stop(_signum, _frame):
        child.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    return child.wait()


if __name__ == "__main__":
    sys.exit(main())
