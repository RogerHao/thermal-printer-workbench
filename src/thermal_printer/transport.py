# SPDX-License-Identifier: GPL-3.0-or-later
"""Owned, bounded subprocess transport. Writes are never automatically replayed."""

from __future__ import annotations

import json
import os
import selectors
import subprocess
import time
from pathlib import Path
from typing import Callable, TextIO, cast

Event = dict[str, object]


class Transport:
    def __init__(
        self,
        executable: Path,
        address: str,
        log: TextIO,
        errors: TextIO,
        channel: int | None = None,
    ):
        self.log = log
        command = [str(executable), address]
        if channel is not None:
            command.extend(["--channel", str(channel)])
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=errors,
        )
        assert self.process.stdin is not None and self.process.stdout is not None
        self.input = self.process.stdin
        self.output = self.process.stdout
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.output, selectors.EVENT_READ)
        self.buffer = bytearray()
        self.rx = bytearray()
        self.sequence = 0
        self.name = ""

    def event(self, timeout: float) -> Event:
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not self.selector.select(remaining):
                raise TimeoutError("No Bluetooth event before deadline")
            chunk = os.read(self.output.fileno(), 65536)
            if not chunk:
                raise ConnectionError(f"Bluetooth bridge exited: {self.process.poll()}")
            self.buffer.extend(chunk)
        line, _, tail = self.buffer.partition(b"\n")
        self.buffer = bytearray(tail)
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError("Invalid bridge event")
        event = cast(Event, value)
        self.log.write(json.dumps(event, ensure_ascii=False) + "\n")
        self.log.flush()
        if event.get("event") == "rx":
            self.rx.extend(bytes.fromhex(str(event["hex"])))
        if event.get("event") == "error":
            raise ConnectionError(str(event))
        return event

    def wait_for(self, predicate: Callable[[Event], bool], timeout: float) -> Event:
        deadline = time.monotonic() + timeout
        while True:
            event = self.event(max(0, deadline - time.monotonic()))
            if predicate(event):
                return event

    def connect(self) -> str:
        event = self.wait_for(lambda e: e.get("event") == "ready", 35)
        self.name = str(event["name"])
        return self.name

    def send(self, data: bytes) -> None:
        self.sequence += 1
        request = {"op": "write", "id": self.sequence, "hex": data.hex()}
        self.input.write(json.dumps(request).encode() + b"\n")
        self.input.flush()
        self.wait_for(
            lambda e: e.get("event") == "tx" and e.get("id") == self.sequence, 10
        )

    def collect(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                self.event(deadline - time.monotonic())
            except TimeoutError:
                break

    def close(self) -> None:
        if self.process.poll() is None:
            try:
                self.input.write(b'{"op":"close"}\n')
                self.input.flush()
                self.process.wait(timeout=3)
            except (BrokenPipeError, subprocess.TimeoutExpired):
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
        self.selector.close()
        self.input.close()
        self.output.close()
