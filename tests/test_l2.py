# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
from typing import cast

import pytest
from PIL import Image

from thermal_printer.l2 import (
    INFORMATION_QUERY,
    STATUS_QUERY,
    L2Error,
    L2Session,
    compress_frames,
    parse_status,
)
from thermal_printer.l2_quality import strengthen_lines
from thermal_printer.p2 import PrintCancelled
from thermal_printer.protocol import POOOLI_HANDSHAKE, poooli_xor
from thermal_printer.transport import Transport

# Received from this L2 after reboot; keep unknown fields uninterpreted.
STATUS = bytes.fromhex("0000010f100e4b00026400001900454e44")


class FakeLink:
    def __init__(self) -> None:
        self.rx = bytearray()
        self.pending: list[bytes] = []
        self.writes: list[bytes] = []
        self.name = "Poooli_L2-TEST"
        self.handshake = b"OK"
        self.flags = 0
        self.fail_on_image = False
        self.waits: list[float] = []

    def connect(self) -> str:
        return self.name

    def collect(self, seconds: float) -> None:
        self.waits.append(seconds)
        if self.pending:
            self.rx.extend(self.pending.pop(0))

    def send(self, data: bytes) -> None:
        self.writes.append(data)
        plain = poooli_xor(data)
        if data == POOOLI_HANDSHAKE:
            self.pending = [self.handshake[:1], self.handshake[1:]]
        elif plain == STATUS_QUERY:
            packet = bytes([self.flags]) + STATUS[1:]
            self.pending = [packet[:2], packet[2:8], packet[8:]]
        elif plain == INFORMATION_QUERY:
            packet = bytearray(143)
            packet[88:94] = bytes([1, 0, 12, 0, 0, 0])
            packet[-3:] = b"END"
            self.pending = [bytes(packet[:80]), bytes(packet[80:])]
        elif plain.startswith(bytes.fromhex("1d763030")) and self.fail_on_image:
            raise ConnectionError("Dropped after a possibly partial image write")


def session(link: FakeLink) -> L2Session:
    return L2Session(cast(Transport, link), "Poooli_L2-TEST")


def test_captured_status_and_malformed_packet() -> None:
    status = parse_status(STATUS)
    assert status.flags == 0 and status.battery == 15
    status.require_ready()
    for bad in (STATUS[:-1], STATUS + b"OK", STATUS[:-3] + b"BAD"):
        with pytest.raises(L2Error):
            parse_status(bad)
    for flag in (1, 2, 4, 8, 16, 32, 64, 128):
        with pytest.raises(L2Error):
            parse_status(bytes([flag]) + STATUS[1:]).require_ready()


def test_name_and_authentication_guard() -> None:
    link = FakeLink()
    link.name = "Paperang_P2"
    with pytest.raises(L2Error):
        session(link).connect()
    assert link.writes == []
    link.name = "Poooli_L2-TEST"
    link.handshake = b"NG"
    with pytest.raises(L2Error):
        session(link).connect()
    assert link.writes == [POOOLI_HANDSHAKE]
    with pytest.raises(L2Error):
        session(FakeLink()).send(STATUS_QUERY)


def test_fragmented_replies_and_observed_feed_bytes() -> None:
    link = FakeLink()
    printer = session(link)
    printer.connect()
    assert printer.status().battery == 15
    assert printer.information() == {"firmware": "1.0.12", "board": "0.00.00"}
    printer.configure(75)
    printer.feed(72)
    assert link.writes[-1] == bytes.fromhex("16160c450d")
    assert printer.feed_sent


def test_fault_prevents_motor_commands() -> None:
    link = FakeLink()
    printer = session(link)
    printer.connect()
    link.flags = 16
    with pytest.raises(L2Error):
        printer.feed()
    assert not printer.feed_sent
    assert link.writes == [POOOLI_HANDSHAKE, poooli_xor(STATUS_QUERY)]


def test_speed_command_and_bounds_from_official_apk() -> None:
    link = FakeLink()
    printer = session(link)
    printer.connect()
    printer.configure(95, speed=15)
    assert poooli_xor(bytes.fromhex("1d736574730f")) in link.writes
    assert poooli_xor(bytes.fromhex("1d736574635f")) in link.writes
    count = len(link.writes)
    for bad in (0, 31):
        with pytest.raises(ValueError):
            printer.configure(speed=bad)
    assert len(link.writes) == count


def test_lzo_remainder_and_no_replay_after_partial_write() -> None:
    compressor = Path(__file__).resolve().parents[1] / ".local/bin/lzo-compress"
    if not compressor.exists():
        pytest.skip("Build the local LZO helper first")
    raster = bytes(80 * 17)
    frames = compress_frames(raster, compressor)
    assert [int.from_bytes(poooli_xor(f)[6:8], "little") for f in frames] == [16, 1]
    link = FakeLink()
    printer = session(link)
    printer.connect()
    link.fail_on_image = True
    with pytest.raises(ConnectionError):
        printer.print_raster(raster, compressor)
    assert link.writes == [POOOLI_HANDSHAKE, poooli_xor(STATUS_QUERY), frames[0]]
    assert printer.frames_sent == 0 and not printer.feed_sent


def test_unverified_branch_and_oversized_raster_rejected() -> None:
    with pytest.raises(ValueError):
        L2Session(cast(Transport, FakeLink()), "L2-1234")
    for bad in (b"", bytes(81), bytes(80 * 4097)):
        with pytest.raises(ValueError):
            compress_frames(bad, Path("must-not-run"))


def test_pacing_changes_waits_without_changing_frames() -> None:
    compressor = Path(__file__).resolve().parents[1] / ".local/bin/lzo-compress"
    if not compressor.exists():
        pytest.skip("Build the local LZO helper first")
    captured = []
    for interval in (0.1, 0.0):
        link = FakeLink()
        printer = session(link)
        printer.connect()
        link.waits.clear()
        printer.print_raster(bytes(80 * 17), compressor, frame_interval=interval)
        captured.append(link.writes)
        assert link.waits.count(interval) == 2
        assert link.waits[-1] == 2
    assert captured[0] == captured[1]
    link = FakeLink()
    for bad in (-0.1, 1.0, float("nan")):
        with pytest.raises(ValueError):
            session(link).print_raster(b"", compressor, frame_interval=bad)
    assert link.writes == []


def test_line_enhancement_preserves_scale_and_does_not_wrap_edges() -> None:
    source = Image.new("1", (640, 16), 1)
    source.putpixel((100, 4), 0)
    source.putpixel((639, 8), 0)
    light = strengthen_lines(source)
    strong = strengthen_lines(source, "strong")
    assert light.size == strong.size == source.size
    assert (
        light.crop((99, 3, 103, 7)).tobytes() != strong.crop((99, 3, 103, 7)).tobytes()
    )
    assert sum(pixel == 0 for pixel in light.convert("L").tobytes()) == 6
    assert sum(pixel == 0 for pixel in strong.convert("L").tobytes()) == 15
    assert all(light.getpixel((0, y)) != 0 for y in range(16))
    assert source.getpixel((101, 4)) != 0


def test_cancel_between_l2_blocks_stops_without_replay() -> None:
    compressor = Path(__file__).resolve().parents[1] / ".local/bin/lzo-compress"
    if not compressor.exists():
        pytest.skip("Build the local LZO helper first")
    link = FakeLink()
    printer = session(link)
    printer.connect()

    def check_cancel() -> None:
        if printer.frames_sent:
            raise PrintCancelled("stop after first block")

    with pytest.raises(PrintCancelled):
        printer.print_raster(bytes(80 * 32), compressor, check_cancel=check_cancel)
    assert printer.frames_sent == 1 and not printer.feed_sent
    assert (
        len(
            [
                w
                for w in link.writes
                if poooli_xor(w).startswith(bytes.fromhex("1d763030"))
            ]
        )
        == 1
    )
