# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded BR/EDR inquiry; cached names are not proof of current reachability."""

from __future__ import annotations

import json
import re
import signal
import subprocess
import tempfile
import time

from bluez import address, controller, object_paths, observed_name
from native import HELPER

from thermal_printer.devices import model_for


def discover(seconds: float = 12, *, target: str | None = None) -> list[dict[str, str]]:
    selected = address(target) if target else None
    path, local = controller()
    # Keep one bluetoothctl D-Bus client alive for the entire inquiry. Exiting
    # releases this client's discovery session, including on parent termination.
    with (
        tempfile.TemporaryFile(mode="w+t") as transcript,
        subprocess.Popen(
            [str(HELPER), "--inquiry"],
            stdin=subprocess.PIPE,
            stdout=transcript,
            stderr=subprocess.DEVNULL,
            text=True,
        ) as process,
    ):
        assert process.stdin is not None
        try:
            process.stdin.write(f"select {local}\nscan bredr\n")
            process.stdin.flush()
            try:
                process.wait(timeout=seconds)
                raise ConnectionError("BlueZ inquiry client exited early")
            except subprocess.TimeoutExpired:
                pass
            process.stdin.write("scan off\nquit\n")
            process.stdin.flush()
            process.wait(timeout=3)
            if process.returncode:
                raise ConnectionError("BlueZ inquiry failed")
            transcript.seek(0)
            if "Discovery started" not in transcript.read():
                raise ConnectionError("BlueZ did not confirm this inquiry started")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
    devices = []
    deadline = time.monotonic() + 20
    for candidate in object_paths():
        if time.monotonic() >= deadline:
            break
        if not re.fullmatch(
            re.escape(path) + r"/dev_(?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2}", candidate
        ):
            continue
        target = candidate.rsplit("/dev_", 1)[1].replace("_", ":")
        if selected is not None and address(target) != selected:
            continue
        try:
            name = observed_name(path, target)
            model_for(name)
        except (ValueError, ConnectionError):
            continue
        devices.append({"event": "classic_found", "address": target, "name": name})
    return devices


def main() -> int:
    # Unwind on graceful termination. The native parent-death signal also
    # covers the web API's SIGKILL of an overdue scanner.
    def interrupted(number: int, _frame: object) -> None:
        raise SystemExit(128 + number)

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        for event in discover():
            print(json.dumps(event), flush=True)
        print(json.dumps({"event": "scan_done"}), flush=True)
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({"event": "error", "message": str(error)}), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
