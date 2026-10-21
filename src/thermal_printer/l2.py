# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded tests for the Poooli_L2 branch, pinned to the official 3.9.4 APK."""

from __future__ import annotations

import struct
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from .protocol import POOOLI_HANDSHAKE, identify, poooli_frame, poooli_xor
from .transport import Transport

WIDTH = 640
STRIDE = WIDTH // 8
BLOCK_ROWS = 16
MAX_TEST_ROWS = 512
MAX_PRINT_ROWS = 4096
# Physical comparisons favored density 95; some gaps remain.
DEFAULT_DENSITY = 95
# Same-sheet comparisons favored removing the artificial inter-block pause.
DEFAULT_FRAME_INTERVAL = 0.0
QUERY_TIMEOUT = 4.0
# Long images can keep firmware busy beyond the ordinary query deadline.
POST_PRINT_STATUS_TIMEOUT = 30.0
STATUS_QUERY = bytes.fromhex("1b1273")
INFORMATION_QUERY = bytes.fromhex("1b1264")
SPEED_COMMAND = bytes.fromhex("1d73657473")
CONTINUOUS_PAPER_COMMAND = bytes.fromhex("1d7365747000")
DENSITY_COMMAND = bytes.fromhex("1d73657463")
FEED_COMMAND = bytes.fromhex("1b1b01")


class L2Error(RuntimeError):
    pass


@dataclass(frozen=True)
class L2Status:
    flags: int
    battery: int | None
    raw_hex: str

    def require_ready(self) -> None:
        # PrinterStatusListener.status2StrIds: every nonzero flag is reported.
        messages = {
            1: "Paper status error",
            2: "Temperature too high",
            4: "Temperature too low",
            8: "Device requests charging",
            16: "Paper cover is open",
            32: "Battery error",
        }
        errors = [message for bit, message in messages.items() if self.flags & bit]
        if self.flags & ~0x3F:
            errors.append(f"Unknown status {self.flags:02X}")
        if errors:
            raise L2Error("; ".join(errors))

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def parse_status(data: bytes) -> L2Status:
    # Length comes from the APK; END is observed on firmware 1.0.12.
    if len(data) != 17 or not data.endswith(b"END"):
        raise L2Error("Unexpected L2 status format; sending stopped")
    battery = data[3] if data[3] <= 100 else None
    return L2Status(data[0], battery, data.hex())


def compress_frames(
    raster: bytes, compressor: Path, check_cancel: Callable[[], None] | None = None
) -> list[bytes]:
    if not raster or len(raster) % STRIDE or len(raster) > STRIDE * MAX_PRINT_ROWS:
        raise ValueError("L2 images must be 640 dots wide with 1-4096 rows")
    frames = []
    block_size = STRIDE * BLOCK_ROWS
    for offset in range(0, len(raster), block_size):
        if check_cancel:
            check_cancel()
        block = raster[offset : offset + block_size]
        compressed = subprocess.run(
            [str(compressor)],
            input=block,
            capture_output=True,
            check=True,
            timeout=5,
        ).stdout
        # The native helper decompresses and compares before returning bytes.
        frames.append(poooli_frame(WIDTH, len(block) // STRIDE, compressed))
    return frames


class L2Session:
    def __init__(self, link: Transport, expected_name: str):
        if identify(expected_name).branch != "PoooliL2":
            raise ValueError("This entry point supports standard Poooli_L2 models only")
        self.link = link
        self.expected_name = expected_name
        self.frames_sent = 0
        self.feed_sent = False
        self.authenticated = False

    def connect(self) -> None:
        if self.link.connect() != self.expected_name:
            raise L2Error("Bluetooth name mismatch; no handshake or print data sent")
        self.link.rx.clear()
        self.link.send(POOOLI_HANDSHAKE)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.link.collect(0.1)
            if b"NG" in self.link.rx:
                raise L2Error(
                    "Device requested an unsupported authentication method; stopped"
                )
            if bytes(self.link.rx) == b"OK":
                self.link.rx.clear()
                self.authenticated = True
                return
        raise L2Error("Incomplete L2 OK handshake reply")

    def send(self, plain: bytes) -> None:
        if not self.authenticated:
            raise L2Error("L2 handshake is not complete")
        self.link.send(poooli_xor(plain))

    def query(
        self,
        command: bytes,
        length: int,
        *,
        timeout: float = QUERY_TIMEOUT,
        check_cancel: Callable[[], None] | None = None,
    ) -> bytes:
        if not 0 < timeout <= POST_PRINT_STATUS_TIMEOUT:
            raise ValueError("L2 query timeout must be positive and at most 30 seconds")
        if check_cancel:
            check_cancel()
        # Drain prior unsolicited replies, then collect a complete response.
        self.link.collect(0.05)
        self.link.rx.clear()
        if check_cancel:
            check_cancel()
        self.send(command)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if check_cancel:
                check_cancel()
            self.link.collect(0.05)
            if len(self.link.rx) >= length:
                data = bytes(self.link.rx)
                self.link.rx.clear()
                if len(data) != length or not data.endswith(b"END"):
                    raise L2Error("Unexpected L2 reply length or end marker")
                return data
        raise L2Error("L2 query timed out; no automatic retry")

    def status(
        self,
        *,
        timeout: float = QUERY_TIMEOUT,
        check_cancel: Callable[[], None] | None = None,
    ) -> L2Status:
        return parse_status(
            self.query(STATUS_QUERY, 17, timeout=timeout, check_cancel=check_cancel)
        )

    def information(self) -> dict[str, str]:
        data = self.query(INFORMATION_QUERY, 143)
        # BlPrinter parser offsets. Other bytes can contain hardware identifiers.
        return {
            "firmware": ".".join(str(value) for value in data[88:91]),
            "board": f"{data[91]}.{data[92]:02}.{data[93]:02}",
        }

    def configure(self, density: int = DEFAULT_DENSITY, *, speed: int = 30) -> None:
        if density not in {55, 75, 95}:
            raise ValueError("L2 density must be 55, 75 or 95")
        if not 1 <= speed <= 30:
            raise ValueError("L2 speed must be 1-30")
        self.status().require_ready()
        for command in (
            SPEED_COMMAND + bytes([speed]),
            CONTINUOUS_PAPER_COMMAND,
            DENSITY_COMMAND + bytes([density]),
        ):
            self.send(command)
            self.link.collect(0.3)

    def feed(
        self,
        distance: int = 72,
        *,
        status_timeout: float = QUERY_TIMEOUT,
        check_cancel: Callable[[], None] | None = None,
    ) -> None:
        if not 1 <= distance <= 240:
            raise ValueError("L2 test feed distance must be 1-240")
        self.status(timeout=status_timeout, check_cancel=check_cancel).require_ready()
        if check_cancel:
            check_cancel()
        self.send(FEED_COMMAND + struct.pack("<H", distance))
        self.feed_sent = True
        self.link.collect(3)

    def print_raster(
        self,
        raster: bytes,
        compressor: Path,
        *,
        frame_interval: float = DEFAULT_FRAME_INTERVAL,
        check_cancel: Callable[[], None] | None = None,
        progress: Callable[[int, int], None] | None = None,
    ) -> dict[str, int]:
        if not 0 <= frame_interval <= 0.5:
            raise ValueError("L2 frame interval must be 0-0.5 seconds")
        frames = compress_frames(raster, compressor, check_cancel)
        self.status().require_ready()
        for frame in frames:
            if check_cancel:
                check_cancel()
            if not self.authenticated:
                raise L2Error("L2 handshake is not complete")
            self.link.send(frame)
            self.frames_sent += 1
            if progress:
                progress(self.frames_sent, len(frames))
            # send() still waits for native write completion/backpressure at 0.
            self.link.collect(frame_interval)
        self.link.collect(2)
        return {"frames": len(frames), "wire_bytes": sum(map(len, frames))}
