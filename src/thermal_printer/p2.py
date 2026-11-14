# SPDX-License-Identifier: GPL-3.0-or-later
"""P2 sessions with state checks, bounded writes and no automatic replay."""

from __future__ import annotations

import os
import struct
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Event
from typing import Callable, Final, Iterator

from .protocol import (
    STANDARD_KEY,
    Reply,
    paperang_frame,
    paperang_image,
    paperang_replies,
)
from .transport import Transport

ROOT = Path(__file__).resolve().parents[2]
# CommUtil.getFeedLineByDevType: P2 returns 280 (DEX const/16 #0x118).
FEED_LINES = 280
# Physical comparisons favored density 95 for fine-line continuity.
DEFAULT_DENSITY: Final = 95
STATUS_INTERVAL_FRAMES = 48


class PrinterError(RuntimeError):
    pass


class PrintCancelled(PrinterError):
    pass


def status_errors(value: int) -> list[str]:
    flags = [
        (2, "Print head is too hot; wait for it to cool"),
        (4, "Print head is too cold"),
        (16, "Paper cover is open"),
        (32, "Battery is low; charge the printer"),
    ]
    errors = [message for bit, message in flags if value & bit]
    if value & 1 and not value & 16:
        errors.append("Out of paper; load thermal paper")
    if value & ~0x3F:
        errors.append(f"Unknown device status {value:02X}; check the printer")
    return errors


class P2Session:
    def __init__(self, link: Transport):
        self.link = link
        self.protocol = 2
        self.pending: dict[int, Reply] = {}
        self.frames_sent = 0
        self.auto_off_seconds: int | None = None

    def receive(self, seconds: float) -> None:
        self.link.collect(seconds)
        for reply in paperang_replies(self.link.rx):
            if not reply.crc_ok:
                raise PrinterError("Reply checksum failed; sending stopped")
            self.pending[reply.command] = reply

    def exchange(
        self, command: int, expected: int, payload: bytes = b"\x01", timeout: float = 4
    ) -> bytes:
        self.receive(0.01)
        self.pending.pop(expected, None)
        self.link.send(paperang_frame(command, payload, protocol=self.protocol))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.receive(0.05)
            if expected in self.pending:
                return self.pending.pop(expected).payload
        raise PrinterError("Printer reply timed out; check power and Bluetooth")

    def connect(self) -> None:
        if self.link.connect() != "Paperang_P2":
            raise PrinterError(
                "Target is not a supported Paperang_P2; no print data sent"
            )
        selected = self.exchange(0x18, 0x18, struct.pack("<I", STANDARD_KEY))
        if selected not in {b"\0", b"\1"}:
            raise PrinterError("Printer returned an unknown protocol")
        self.protocol = 2 if selected == b"\0" else 7

    def check_status(self) -> int:
        value = int.from_bytes(self.exchange(0x0C, 0x0D), "little")
        errors = status_errors(value)
        if errors:
            raise PrinterError("; ".join(errors))
        return value

    def info(self) -> dict[str, object]:
        value = self.check_status()
        battery = int.from_bytes(self.exchange(0x10, 0x11), "little")
        idle = self.exchange(0x36, 0x37) == b"\1"
        return {
            "battery": battery if 0 <= battery <= 100 else None,
            "idle": idle,
            "status": value,
            "protocol": self.protocol,
            "auto_off_seconds": self.auto_off_seconds,
        }

    def wait_idle(self, timeout: float = 25) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.exchange(0x36, 0x37) == b"\1":
                self.check_status()
                return
            self.check_status()
            time.sleep(0.4)
        raise PrinterError(
            "Data sent, but idle is not confirmed; inspect the paper before retrying"
        )

    def feed(self, lines: int = FEED_LINES) -> None:
        if not 1 <= lines <= 400:
            raise ValueError("Feed distance must be 1-400 rows")
        self.check_status()
        reply = self.exchange(0x1A, 0x1A, struct.pack("<H", lines), timeout=8)
        if reply != b"\0":
            raise PrinterError("Unexpected feed reply; check the paper compartment")
        self.wait_idle()

    def print_raster(
        self,
        raster: bytes,
        density: int,
        cancel: Event,
        progress: Callable[[int, int], None],
        *,
        density_steps: dict[int, int] | None = None,
    ) -> None:
        if not raster or len(raster) % 72 or len(raster) > 72 * 4096:
            raise ValueError("Invalid print dimensions")
        if density not in {55, 75, 95}:
            raise ValueError("Unsupported print density")
        steps = dict(density_steps or {})
        if any(
            row <= 0 or row >= len(raster) // 72 or row % 6 or value not in {55, 75, 95}
            for row, value in steps.items()
        ):
            raise ValueError("Density changes must fall on internal 6-row boundaries")
        info = self.info()
        if not info["idle"]:
            raise PrinterError("Printer is busy; wait before printing")
        if cancel.is_set():
            raise PrintCancelled("Stopped before sending image data")
        self.link.send(paperang_frame(0x19, bytes([density]), protocol=self.protocol))
        self.receive(0.1)
        frames = paperang_image(raster, self.protocol)
        for index, frame in enumerate(frames):
            if cancel.is_set():
                raise PrintCancelled(
                    "Sending stopped; printed content cannot be recalled"
                )
            if index and index % STATUS_INTERVAL_FRAMES == 0:
                self.check_status()
            if index * 6 in steps:
                # Diagnostic sheets change only at a complete frame boundary.
                # Wait for the previous segment before changing head energy.
                self.wait_idle()
                self.link.send(
                    paperang_frame(
                        0x19, bytes([steps[index * 6]]), protocol=self.protocol
                    )
                )
                self.receive(0.1)
                if cancel.is_set():
                    raise PrintCancelled("Stopped before the next density segment")
            self.link.send(frame)
            self.frames_sent += 1
            progress(index + 1, len(frames))
            self.receive(0.05)
            status = self.pending.get(0x0D)
            if status and status_errors(int.from_bytes(status.payload, "little")):
                raise PrinterError(
                    "; ".join(status_errors(int.from_bytes(status.payload, "little")))
                )
        if cancel.is_set():
            raise PrintCancelled("Image sent; automatic feed cancelled")
        self.receive(0.5)
        self.feed()


@contextmanager
def open_p2(address: str, output: Path) -> Iterator[P2Session]:
    output.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        log = stack.enter_context((output / "transport.jsonl").open("w"))
        errors = stack.enter_context((output / "bridge.stderr").open("w"))
        link = Transport(ROOT / ".local/bin/bluetooth-bridge", address, log, errors, 1)
        stack.callback(link.close)
        session = P2Session(link)
        session.connect()
        policy = os.environ.get("WORKBENCH_P2_AUTO_OFF_SECONDS")
        if policy is not None:
            from .p2_power import apply_auto_off

            session.auto_off_seconds = apply_auto_off(session, int(policy))
        yield session
