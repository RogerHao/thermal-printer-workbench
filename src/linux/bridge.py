# SPDX-License-Identifier: GPL-3.0-or-later
"""Linux RFCOMM implementation of the unchanged subprocess JSONL contract."""

from __future__ import annotations

import argparse
import json
import os
import select
import selectors
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

from bluez import address, controller, observed_name, own_target
from native import connect_socket

MAX_WRITE = 65535
MAX_LINE = MAX_WRITE * 2 + 256
WRITE_SECONDS = 8
NAME_REFRESH_SECONDS = 8


def emit(event: dict[str, object]) -> None:
    print(json.dumps(event), flush=True)


def supported(name: str) -> None:
    # Import the shared selector without importing the web service/job owner.
    from thermal_printer.devices import model_for

    model_for(name)


def resolve_name(adapter_path: str, target: str) -> str:
    try:
        return observed_name(adapter_path, target)
    except ConnectionError:
        # BlueZ removes disconnected, unpaired Device1 objects after discovery.
        # Refresh metadata once BEFORE connecting or handing any bytes to a
        # printer. Never reuse a locally editable alias or replay a failed job.
        from scan import discover

        for found in discover(NAME_REFRESH_SECONDS, target=target):
            if address(found["address"]) == address(target):
                return found["name"]
        raise ValueError("Printer not rediscovered; check power and proximity")


def send_frame(
    link: socket.socket,
    payload: bytes,
    identifier: int,
    output: Callable[[dict[str, object]], None],
) -> None:
    sent = 0
    deadline = time.monotonic() + WRITE_SECONDS
    try:
        while sent < len(payload):
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([], [link], [], remaining)[1]:
                raise TimeoutError("RFCOMM write timed out")
            try:
                count = link.send(payload[sent:])
            except BlockingIOError:
                continue
            if count <= 0:
                raise ConnectionError("RFCOMM socket closed during write")
            sent += count
    except OSError:
        output({"event": "write_failed", "id": identifier, "bytes_sent": sent})
        raise
    output({"event": "tx", "id": identifier, "bytes": sent})


def command(
    line: bytes,
    link: socket.socket,
    output: Callable[[dict[str, object]], None],
) -> bool:
    value: Any = json.loads(line)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON command object")
    if value.get("op") == "close":
        return False
    identifier, hex_data = value.get("id"), value.get("hex")
    if (
        value.get("op") != "write"
        or type(identifier) is not int
        or identifier < 1
        or not isinstance(hex_data, str)
        or len(hex_data) > MAX_WRITE * 2
        or not hex_data
        or len(hex_data) % 2
        or any(c not in "0123456789abcdefABCDEF" for c in hex_data)
    ):
        raise ValueError("Invalid bounded write command")
    send_frame(link, bytes.fromhex(hex_data), identifier, output)
    return True


def relay(link: socket.socket) -> None:
    buffer = bytearray()
    with selectors.DefaultSelector() as poll:
        poll.register(sys.stdin, selectors.EVENT_READ, "stdin")
        poll.register(link, selectors.EVENT_READ, "socket")
        while True:
            for key, _ in poll.select():
                if key.data == "socket":
                    try:
                        data = link.recv(MAX_WRITE)
                    except BlockingIOError:
                        continue
                    if not data:
                        raise ConnectionError("RFCOMM peer disconnected; no replay")
                    emit({"event": "rx", "hex": data.hex()})
                    continue
                data = os.read(sys.stdin.fileno(), 8192)
                if not data:
                    return
                buffer.extend(data)
                while b"\n" in buffer:
                    line, _, rest = buffer.partition(b"\n")
                    buffer = bytearray(rest)
                    if len(line) > MAX_LINE:
                        raise ValueError("Command line is too long")
                    if not command(bytes(line), link, emit):
                        return
                if len(buffer) > MAX_LINE:
                    raise ValueError("Command line is too long")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address", type=address)
    parser.add_argument("--channel", type=int, choices=range(1, 31), default=1)
    args = parser.parse_args()
    try:
        adapter_path, local = controller()
        with own_target(args.address):
            name = resolve_name(adapter_path, args.address)
            supported(name)
            # Managed Python need not include Bluetooth address parsing.
            with connect_socket(local, args.address, args.channel) as link:
                emit({"event": "ready", "name": name, "channel": args.channel})
                relay(link)
        emit({"event": "closed"})
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        emit({"event": "error", "message": f"{type(error).__name__}: {error}"})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
