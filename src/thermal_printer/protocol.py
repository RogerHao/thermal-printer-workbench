# SPDX-License-Identifier: GPL-3.0-or-later
"""Frames derived from the pinned vendor APKs; no hardware I/O here."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

STANDARD_KEY = 0x35769521
POOOLI_HANDSHAKE = bytes.fromhex("1b1c736574206d6d0508")


@dataclass(frozen=True)
class Model:
    branch: str
    width: int
    family: str


def identify(name: str) -> Model:
    if name in {"Paperang_P2", "Paperang_P2S"}:
        return Model(name.removeprefix("Paperang_"), 576, "paperang")
    if name.startswith("Poooli_L2 Pro"):
        raise ValueError("L2 Pro needs its own verified configuration")
    if name.startswith("Poooli_L2"):
        return Model("PoooliL2", 640, "poooli")
    if name.startswith("L2-") or name == "HPRT Poooli L2":
        return Model("HprtL2", 576, "poooli")
    raise ValueError(f"Unrecognized printer name: {name!r}")


def test_raster(width: int, height: int = 96) -> bytes:
    """Sparse black/white frame, 8-dot ruler and diagonal; black bits are 1."""
    if width not in {576, 640} or not 24 <= height <= 192:
        raise ValueError("Test image bounds exceeded")
    stride = width // 8
    data = bytearray(stride * height)
    for y in range(height):
        for x in range(width):
            border = (y in {1, height - 2} and 1 <= x < width - 1) or (
                x in {1, width - 2} and 1 <= y < height - 1
            )
            ruler = 8 <= y < 16 and x % 8 == 0
            diagonal = 24 <= y < height - 8 and x in {y, width - 1 - y}
            bars = 24 <= y < 32 and 24 <= x < 88 and (x // 8) % 2 == 0
            if border or ruler or diagonal or bars:
                data[y * stride + x // 8] |= 0x80 >> (x % 8)
    return bytes(data)


def pbm(width: int, raster: bytes) -> bytes:
    stride = width // 8
    if len(raster) % stride:
        raise ValueError("Incomplete raster row")
    return f"P4\n{width} {len(raster) // stride}\n".encode() + raster


def paperang_frame(
    command: int, payload: bytes, index: int = 0, protocol: int = 2
) -> bytes:
    if protocol not in {2, 7} or not 0 <= command <= 255 or len(payload) > 65535:
        raise ValueError("Invalid frame")
    seed = STANDARD_KEY if command == 0x18 else 0
    crc = struct.pack("<I", zlib.crc32(payload, seed))
    if protocol == 2:
        return (
            bytes([2, command, index & 255])
            + struct.pack("<H", len(payload))
            + payload
            + crc
            + b"\x03"
        )
    header = (
        bytes([7, command, index & 255, 72]) + struct.pack("<H", len(payload)) + crc
    )
    return header + bytes([sum(header) & 255]) + payload


def paperang_image(raster: bytes, protocol: int) -> list[bytes]:
    if protocol not in {2, 7} or len(raster) % 72:
        raise ValueError("Expected P2 raster and negotiated protocol")
    rows = [raster[i : i + 72] for i in range(0, len(raster), 72)]
    if protocol == 7:
        rows = [bytes([(sum(row) + 0x55) & 255]) + row for row in rows]
    return [
        paperang_frame(0, b"".join(rows[i : i + 6]), i // 6, protocol)
        for i in range(0, len(rows), 6)
    ]


@dataclass(frozen=True)
class Reply:
    protocol: int
    command: int
    payload: bytes
    crc_ok: bool


def paperang_replies(buffer: bytearray, crc_seed: int = 0) -> list[Reply]:
    """Reassemble fragmented/coalesced RFCOMM frames, preserving an incomplete tail."""
    replies = []
    while buffer:
        protocol = buffer[0]
        if protocol not in {2, 7}:
            del buffer[0]
            continue
        minimum = 5 if protocol == 2 else 11
        if len(buffer) < minimum:
            break
        length = int.from_bytes(buffer[3:5] if protocol == 2 else buffer[4:6], "little")
        total = length + (10 if protocol == 2 else 11)
        if len(buffer) < total:
            break
        if protocol == 2 and buffer[total - 1] != 3:
            raise ValueError("Invalid 02 response tail")
        if protocol == 7 and sum(buffer[:10]) & 255 != buffer[10]:
            raise ValueError("Invalid 07 response header checksum")
        command = buffer[1]
        payload = bytes(buffer[5 : 5 + length] if protocol == 2 else buffer[11:total])
        crc = int.from_bytes(
            buffer[5 + length : 9 + length] if protocol == 2 else buffer[6:10], "little"
        )
        # RX uses the registered session seed, including command 18. Captured
        # P2 reply 0218000100008def02d203 has CRC32(00, seed=0)=d202ef8d.
        replies.append(
            Reply(protocol, command, payload, zlib.crc32(payload, crc_seed) == crc)
        )
        del buffer[:total]
    return replies


def poooli_frame(width: int, rows: int, compressed: bytes) -> bytes:
    if width not in {576, 640} or not 1 <= rows <= 16 or not compressed:
        raise ValueError("Invalid L2 image block")
    plain = (
        b"\x1d\x76\x30\x30"
        + struct.pack("<HHI", width // 8, rows, len(compressed))
        + compressed
    )
    return poooli_xor(plain)


def poooli_xor(data: bytes) -> bytes:
    return bytes(value ^ 0x0D for value in data)
