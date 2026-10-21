#!/usr/bin/env -S uv run --python 3.13
# SPDX-License-Identifier: GPL-3.0-or-later
# /// script
# requires-python = ">=3.13"
# dependencies = []
# ///
"""Handshake, then optionally print exactly one small black/white pattern."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from thermal_printer.protocol import (  # noqa: E402
    POOOLI_HANDSHAKE,
    STANDARD_KEY,
    identify,
    paperang_frame,
    paperang_image,
    paperang_replies,
    pbm,
    poooli_frame,
    poooli_xor,
    test_raster,
)
from thermal_printer.transport import Transport  # noqa: E402


def handshake(link: Transport, family: str) -> int:
    if family == "poooli":
        link.send(POOOLI_HANDSHAKE)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if b"OK" in link.rx:
                link.rx.clear()
                return 0
            if b"NG" in link.rx:
                raise RuntimeError("L2 requested alternate authentication; stopping")
            link.collect(0.2)
        raise TimeoutError("No L2 OK handshake; nothing printed")
    link.send(paperang_frame(0x18, struct.pack("<I", STANDARD_KEY)))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        for reply in paperang_replies(link.rx):
            if reply.command == 0x18:
                if not reply.crc_ok:
                    raise ValueError(
                        "CRC registration reply failed integrity validation"
                    )
                selected = int.from_bytes(reply.payload, "little")
                if selected not in {0, 1}:
                    raise ValueError(f"Unexpected negotiated protocol: {selected}")
                return 2 if selected == 0 else 7
        link.collect(0.2)
    raise TimeoutError("No Paperang CRC registration reply; nothing printed")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--address", required=True)
    parser.add_argument("--expect-name", required=True)
    parser.add_argument(
        "--channel",
        type=int,
        choices=range(1, 31),
        help="Previously verified RFCOMM channel; must appear in SDP",
    )
    parser.add_argument(
        "--print",
        dest="print_image",
        action="store_true",
        help="Send one 96-row test image and feed once",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = args.output or ROOT / "captures" / "native-test" / timestamp
    output.mkdir(parents=True, exist_ok=False)
    expected = identify(args.expect_name)
    result: dict[str, object] = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "expected_name": args.expect_name,
        "branch": expected.branch,
        "width": expected.width,
        "handshake_passed": False,
        "image_sent": False,
        "feed_sent": False,
        "physical_result": "not_observed",
        "capture_type": "application TX/RX JSONL; not HCI capture",
    }
    status = 1
    with (
        (output / "transport.jsonl").open("w") as log,
        (output / "bridge.stderr").open("w") as errors,
    ):
        link = Transport(
            ROOT / ".local/bin/bluetooth-bridge",
            args.address,
            log,
            errors,
            args.channel,
        )
        try:
            name = link.connect()
            result["actual_name"] = name
            if name != args.expect_name:
                raise ValueError(f"Target identity mismatch: {name!r}")
            protocol = handshake(link, expected.family)
            result.update(handshake_passed=True, protocol=protocol)
            print(
                json.dumps({"name": name, "handshake": "passed", "protocol": protocol}),
                flush=True,
            )
            if args.print_image:
                raster = test_raster(expected.width)
                image = pbm(expected.width, raster)
                (output / "test.pbm").write_bytes(image)
                result["test_pbm_sha256"] = hashlib.sha256(image).hexdigest()
                frames: list[bytes] = []
                if expected.family == "paperang":
                    frames = paperang_image(raster, protocol)
                    feed = paperang_frame(
                        0x1A, struct.pack("<H", 72), protocol=protocol
                    )
                else:
                    # Official L2 connection defaults: speed 30, continuous paper.
                    link.send(poooli_xor(bytes.fromhex("1d736574731e")))
                    link.send(poooli_xor(bytes.fromhex("1d7365747000")))
                    stride = expected.width // 8
                    block_size = stride * 16
                    for start in range(0, len(raster), block_size):
                        block = raster[start : start + block_size]
                        compressed = subprocess.run(
                            [str(ROOT / ".local/bin/lzo-compress")],
                            input=block,
                            capture_output=True,
                            check=True,
                            timeout=5,
                        ).stdout
                        frames.append(
                            poooli_frame(
                                expected.width, len(block) // stride, compressed
                            )
                        )
                    feed = poooli_xor(bytes.fromhex("1b1b014800"))
                for frame in frames:
                    link.send(frame)
                    link.collect(0.05)
                result.update(
                    image_sent=True,
                    image_frames=len(frames),
                    image_wire_bytes=sum(map(len, frames)),
                )
                link.collect(0.5)
                link.send(feed)
                result["feed_sent"] = True
                link.collect(3)
                if expected.family == "paperang":
                    result["replies"] = [
                        {
                            "command": r.command,
                            "payload": r.payload.hex(),
                            "crc_ok": r.crc_ok,
                        }
                        for r in paperang_replies(link.rx)
                    ]
            status = 0
        except Exception as error:
            result["error"] = f"{type(error).__name__}: {error}"
        finally:
            link.close()
    result["completed_at"] = datetime.now(timezone.utc).isoformat()
    (output / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps({"output": str(output), **result}, ensure_ascii=False), flush=True)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
