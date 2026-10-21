#!/usr/bin/env -S uv run --python 3.13
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read L2 status, feed once, or print a small labelled test card. No replay."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from thermal_printer.fonts import font_path  # noqa: E402
from thermal_printer.l2 import (  # noqa: E402
    DEFAULT_DENSITY,
    DEFAULT_FRAME_INTERVAL,
    WIDTH,
    L2Session,
)
from thermal_printer.l2_quality import strengthen_lines  # noqa: E402
from thermal_printer.protocol import pbm  # noqa: E402
from thermal_printer.transport import Transport  # noqa: E402


def test_card(density: int) -> Image.Image:
    image = Image.new("1", (WIDTH, 240), 1)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(font_path("sans")), 32)
    draw.rectangle((8, 8, 631, 231), outline=0, width=2)
    draw.text((28, 25), "L2 print test / 640 dots", fill=0, font=font, anchor="lt")
    draw.text((28, 70), "Text / English / 0123456789", fill=0, font=font, anchor="lt")
    for index in range(24):
        x = 28 + index * 24
        draw.rectangle((x, 116, x + 7, 139), fill=0)
    for index in range(3):
        y = 154 + index * 10
        draw.line((28, y, 612, y), fill=0, width=index + 1)
    draw.text(
        (28, 192),
        f"End / Border / Density {density}",
        fill=0,
        font=font,
        anchor="lt",
    )
    return image


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--address", required=True)
    parser.add_argument("--expect-name", required=True)
    parser.add_argument("--channel", required=True, type=int, choices=range(1, 31))
    parser.add_argument(
        "--action", choices=["status", "feed", "print"], default="status"
    )
    parser.add_argument(
        "--density", type=int, choices=[55, 75, 95], default=DEFAULT_DENSITY
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--line-mode",
        choices=["light", "original"],
        default="light",
        help="Light enhancement by default; original preserves the raster",
    )
    args = parser.parse_args()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output = args.output or ROOT / "captures/l2-test" / timestamp
    output.mkdir(parents=True, exist_ok=False)
    result: dict[str, object] = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "expected_name": args.expect_name,
        "action": args.action,
        "physical_result": "not_observed",
        "capture_type": "application TX/RX; not HCI",
        "image_sent": False,
        "feed_sent": False,
    }
    exit_code = 1
    (ROOT / ".local").mkdir(exist_ok=True)
    with (
        (ROOT / ".local/l2-session.lock").open("a") as lock,
        (output / "transport.jsonl").open("w") as log,
        (output / "bridge.stderr").open("w") as errors,
    ):
        link: Transport | None = None
        session: L2Session | None = None
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            link = Transport(
                ROOT / ".local/bin/bluetooth-bridge",
                args.address,
                log,
                errors,
                args.channel,
            )
            session = L2Session(link, args.expect_name)
            session.connect()
            result["handshake_passed"] = True
            result["status_before"] = session.status().as_dict()
            result["information"] = session.information()
            if args.action != "status":
                session.configure(args.density)
                result.update(
                    density=args.density,
                    speed=30,
                    paper_type=0,
                    frame_interval_seconds=DEFAULT_FRAME_INTERVAL,
                )
                distance = 72
                if args.action == "print":
                    image = test_card(args.density)
                    if args.line_mode == "light":
                        image = strengthen_lines(image)
                    image.save(output / "test.png")
                    raster = bytes(value ^ 255 for value in image.tobytes())
                    (output / "test.pbm").write_bytes(pbm(WIDTH, raster))
                    result.update(
                        width=WIDTH,
                        height=image.height,
                        raster_sha256=hashlib.sha256(raster).hexdigest(),
                        line_enhancement=args.line_mode,
                    )
                    result["image"] = session.print_raster(
                        raster, ROOT / ".local/bin/lzo-compress"
                    )
                    result["image_sent"] = True
                    distance = 144
                session.feed(distance)
                result["feed_distance"] = distance
                after = session.status()
                result["status_after"] = after.as_dict()
                after.require_ready()
            exit_code = 0
        except Exception as error:
            result["error"] = f"{type(error).__name__}: {error}"
        finally:
            if session:
                result.update(
                    frames_sent=session.frames_sent, feed_sent=session.feed_sent
                )
            if link:
                link.close()
    result["completed_at"] = datetime.now(timezone.utc).isoformat()
    (output / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps({"output": str(output), **result}, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
