#!/usr/bin/env -S uv run --python 3.13
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare L2 density, host pacing or speed on one sheet with identical pixels."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from thermal_printer.fonts import font_path  # noqa: E402
from thermal_printer.l2 import WIDTH, L2Session  # noqa: E402
from thermal_printer.l2_quality import strengthen_lines  # noqa: E402
from thermal_printer.protocol import pbm  # noqa: E402
from thermal_printer.transport import Transport  # noqa: E402

PANEL_HEIGHT = 256  # Whole 16-row blocks.
BODY_TOP = 48
ComparisonMode = Literal["density", "pacing", "speed", "stroke", "stroke-light"]


def conditions(mode: ComparisonMode) -> tuple[tuple[int, float, int], ...]:
    if mode == "density":
        return ((75, 0.1, 30), (95, 0.1, 30))
    if mode == "pacing":
        return ((95, 0.1, 30), (95, 0.0, 30))
    if mode == "speed":
        return ((95, 0.0, 30), (95, 0.0, 15))
    return ((95, 0.0, 30), (95, 0.0, 30))


def comparison(mode: ComparisonMode = "density") -> Image.Image:
    body = Image.new("1", (WIDTH, PANEL_HEIGHT), 1)
    draw = ImageDraw.Draw(body)
    font = ImageFont.truetype(str(font_path("sans")), 28)
    small = ImageFont.truetype(str(font_path("sans")), 21)
    body_font = (
        ImageFont.truetype(str(font_path("sans")), 32)
        if mode in {"stroke", "stroke-light"}
        else font
    )
    footer_font = (
        ImageFont.truetype(str(font_path("sans")), 26)
        if mode in {"stroke", "stroke-light"}
        else small
    )
    draw.text(
        (24, 48),
        "Stroke test / English / 0123456789",
        font=body_font,
        fill=0,
        anchor="lt",
    )
    for thickness in (1, 2, 3):
        y = 90 + (thickness - 1) * 20
        draw.text((24, y - 4), str(thickness), font=small, fill=0, anchor="lt")
        draw.rectangle((64, y, 584, y + thickness - 1), fill=0)
        x = 24 + (thickness - 1) * 192
        draw.rectangle((x, 150, x + 168, 204), outline=0, width=thickness)
    draw.text(
        (24, 221), "Lines / Frames: 1, 2, 3 dots", font=footer_font, fill=0, anchor="lt"
    )
    # Continuous vertical lines cross every compressed block in the test body.
    for thickness in (1, 2, 3):
        x = 600 + (thickness - 1) * 12
        draw.rectangle((x, BODY_TOP, x + thickness - 1, 245), fill=0)
    sheet = Image.new("1", (WIDTH, PANEL_HEIGHT * len(conditions(mode))), 1)
    for index, (density, interval, speed) in enumerate(conditions(mode)):
        strength: Literal["light", "strong"] = "strong" if mode == "stroke" else "light"
        panel = (
            strengthen_lines(body, strength)
            if mode in {"stroke", "stroke-light"} and index == 1
            else body.copy()
        )
        title = f"{chr(65 + index)} / L2 density {density}"
        if mode == "pacing":
            title += f" / delay {round(interval * 1000)} ms"
        elif mode == "speed":
            title += f" / speed {speed}"
        elif mode == "stroke":
            title += " / original strokes" if index == 0 else " / strong enhancement"
        elif mode == "stroke-light":
            title += " / original strokes" if index == 0 else " / Light enhancement"
        ImageDraw.Draw(panel).text((24, 8), title, font=font, fill=0, anchor="lt")
        sheet.paste(panel, (0, index * PANEL_HEIGHT))
    return sheet


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", action="store_true", dest="print_sheet")
    parser.add_argument(
        "--compare",
        choices=["density", "pacing", "speed", "stroke", "stroke-light"],
        default="density",
    )
    parser.add_argument("--address")
    parser.add_argument("--expect-name")
    parser.add_argument("--channel", type=int, choices=range(1, 31))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.print_sheet and not (args.address and args.expect_name and args.channel):
        parser.error("Printing requires --address, --expect-name and --channel")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output = args.output or ROOT / ".local/l2-quality-comparison" / timestamp
    output.mkdir(parents=True, exist_ok=False)
    image = comparison(args.compare)
    image.save(output / "comparison.png")
    raster = bytes(value ^ 255 for value in image.tobytes())
    (output / "comparison.pbm").write_bytes(pbm(WIDTH, raster))
    plan = {
        "width": WIDTH,
        "height": image.height,
        "panel_height": PANEL_HEIGHT,
        "compare": args.compare,
        "conditions": [
            {"density": density, "frame_interval_seconds": interval, "speed": speed}
            for density, interval, speed in conditions(args.compare)
        ],
        "paper_type": 0,
        "block_rows": 16,
        "post_panel_wait_seconds": 2,
        "feed_distance": 144,
        "raster_sha256": hashlib.sha256(raster).hexdigest(),
        "line_enhancement": (
            args.compare if args.compare.startswith("stroke") else "none"
        ),
        "note": "Fixed panel order; feed once. Stroke mode changes only B body pixels.",
    }
    (output / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    print(f"Comparison preview: {output / 'comparison.png'}", flush=True)
    if not args.print_sheet:
        return 0
    receipt: dict[str, object] = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "physical_result": "not_observed",
        "state": "running",
        "plan": plan,
    }
    panels: list[dict[str, object]] = []
    receipt["panels"] = panels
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
            receipt["before"] = session.status().as_dict()
            receipt["information"] = session.information()
            for index, (density, interval, speed) in enumerate(
                conditions(args.compare)
            ):
                session.configure(density, speed=speed)
                start = index * PANEL_HEIGHT * WIDTH // 8
                end = start + PANEL_HEIGHT * WIDTH // 8
                sent = session.print_raster(
                    raster[start:end],
                    ROOT / ".local/bin/lzo-compress",
                    frame_interval=interval,
                )
                panels.append(
                    {
                        "density": density,
                        "frame_interval_seconds": interval,
                        "speed": speed,
                        **sent,
                    }
                )
                print(f"Panel {chr(65 + index)} / density {density} sent", flush=True)
            session.feed(144)
            after = session.status()
            receipt["after"] = after.as_dict()
            after.require_ready()
            receipt["state"] = "sent"
            exit_code = 0
        except Exception as error:
            receipt.update(state="failed", error=f"{type(error).__name__}: {error}")
        finally:
            if session:
                receipt.update(
                    frames_sent=session.frames_sent, feed_sent=session.feed_sent
                )
            if link:
                link.close()
    receipt["completed_at"] = datetime.now(timezone.utc).isoformat()
    (output / "result.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps({"output": str(output), **receipt}, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
