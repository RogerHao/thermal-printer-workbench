# SPDX-License-Identifier: GPL-3.0-or-later
import struct
import subprocess
from pathlib import Path

import pytest

from thermal_printer import protocol as p


def test_model_branch_is_exact() -> None:
    assert p.identify("Paperang_P2").width == 576
    assert p.identify("Poooli_L2-TEST").width == 640
    assert p.identify("L2-1234").width == 576
    with pytest.raises(ValueError):
        p.identify("Poooli_L2 Pro")
    with pytest.raises(ValueError):
        p.identify("P2ZS")


def test_black_white_bit_order_and_white_margin() -> None:
    image = p.test_raster(576)
    assert len(image) == 72 * 96
    assert image[:72] == bytes(72)
    assert image[72] == 0x7F and image[143] == 0xFE
    assert image[8 * 72] == 0xC0  # x=0 ruler and x=1 frame
    assert image[-72:] == bytes(72)


def test_protocol02_known_crc_vector() -> None:
    # Standard CRC32 known-answer vector, independent of our parser.
    frame = p.paperang_frame(0, b"123456789")
    assert frame == bytes.fromhex("0200000900") + b"123456789" + bytes.fromhex(
        "2639f4cb03"
    )


def test_stream_fragmentation_and_concatenation() -> None:
    # Actual P2 registration response; RX and TX command 18 use different seeds.
    a = bytes.fromhex("0218000100008def02d203")
    b = p.paperang_frame(0x0D, b"\x01", protocol=7)
    stream = bytearray(a[:6])
    assert p.paperang_replies(stream) == []
    stream.extend(a[6:] + b)
    replies = p.paperang_replies(stream)
    assert [(r.command, r.payload, r.crc_ok) for r in replies] == [
        (0x18, b"\0", True),
        (0x0D, b"\x01", True),
    ]
    assert stream == b""
    broken = bytearray(a)
    broken[-2] ^= 1
    assert not p.paperang_replies(broken)[0].crc_ok


def test_seven_rows_cross_protocol_block_boundary() -> None:
    # Six rows plus a remainder, with only first pixel in each row black.
    raster = (b"\x80" + bytes(71)) * 7
    frames = p.paperang_image(raster, 7)
    assert list(map(len, frames)) == [449, 84]
    assert frames[0][3] == 72
    assert frames[0][11:13] == b"\xd5\x80"
    assert frames[1][2] == 1
    replies = p.paperang_replies(bytearray(b"".join(frames)))
    assert all(r.crc_ok for r in replies)


def test_poooli_xor_covers_header_length_and_body() -> None:
    encoded = p.poooli_frame(640, 16, b"\x00\xff")
    assert encoded[:4] == bytes.fromhex("107b3d3d")
    plain = p.poooli_xor(encoded)
    assert (
        plain
        == bytes.fromhex("1d763030") + struct.pack("<HHI", 80, 16, 2) + b"\x00\xff"
    )


def test_lzo_real_library_round_trip_guard() -> None:
    helper = Path(__file__).resolve().parents[1] / ".local/bin/lzo-compress"
    if not helper.exists():
        pytest.skip("Build the local LZO helper first")
    result = subprocess.run(
        [str(helper)], input=bytes(1280), capture_output=True, check=True, timeout=5
    )
    assert (
        0 < len(result.stdout) < 1280
    )  # C helper independently decompresses and compares.
    oversized = subprocess.run(
        [str(helper)], input=bytes(8193), capture_output=True, timeout=5
    )
    assert oversized.returncode != 0 and oversized.stdout == b""
