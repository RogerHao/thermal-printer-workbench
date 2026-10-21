#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate one controlled comparison sheet; print only with explicit --print.

Run with PYTHONPATH=src uv run --python 3.13 python scripts/p2-quality-test.py.
Stop p2-web before --print; its ownership lock protects the same physical device.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from threading import Event

from PIL import Image, ImageDraw, ImageFont

from thermal_printer.devices import Devices
from thermal_printer.fonts import font_path
from thermal_printer.p2 import FEED_LINES, open_p2
from thermal_printer.render import WIDTH, ImageOptions, monochrome, raster

ROOT = Path(__file__).resolve().parents[1]
PANEL_HEIGHT = 480  # Whole six-row frames; changes never split an image frame.
DENSITIES = (75, 95)


def comparison() -> Image.Image:
    sheet = Image.new("1", (WIDTH, PANEL_HEIGHT * len(DENSITIES)), 1)
    title_font = ImageFont.truetype(str(font_path("sans")), 28)
    font = ImageFont.truetype(str(font_path("sans")), 21)
    gray = Image.new("L", (248, 140), 255)
    for y in range(140):
        for x in range(248):
            if y < 64:
                gray.putpixel((x, y), round(x / 247 * 255))
            elif y >= 80:
                gray.putpixel((x, y), round(min(4, x * 5 // 248) * 255 / 4))
    for index, density in enumerate(DENSITIES):
        panel = Image.new("1", (WIDTH, PANEL_HEIGHT), 1)
        draw = ImageDraw.Draw(panel)
        letter = chr(ord("A") + index)
        draw.text((24, 12), f"{letter} / P2 density {density}", font=title_font, fill=0)
        draw.text((24, 52), "Native 1:1 / Same pattern", font=font, fill=0)
        for thickness in (1, 2, 3):
            y = 91 + (thickness - 1) * 22
            draw.text((24, y - 6), f"{thickness}-dot line", font=font, fill=0)
            draw.rectangle((154, y, 548, y + thickness - 1), fill=0)
            x = 28 + (thickness - 1) * 172
            draw.rectangle((x, 160, x + 148, 208), outline=0, width=thickness)
        draw.text((28, 224), "Left: original", font=font, fill=0)
        draw.text((300, 224), "Right: clustered", font=font, fill=0)
        for x, mode in ((28, "dither"), (300, "clustered")):
            options = ImageOptions.model_validate({"mode": mode, "contrast": 1.0})
            panel.paste(monochrome(gray, options), (x, 260))
        draw.text((24, 418), "Black / Dark / Mid / Light / White", font=font, fill=0)
        draw.text(
            (24, 449), "Compare line continuity and tone texture", font=font, fill=0
        )
        sheet.paste(panel, (0, index * PANEL_HEIGHT))
    return sheet


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / ".local/quality/p2")
    parser.add_argument("--print", action="store_true", dest="print_sheet")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    image = comparison()
    preview = args.output / "comparison.png"
    image.save(preview)
    plan = {
        "width": image.width,
        "height": image.height,
        "preview_sha256": hashlib.sha256(preview.read_bytes()).hexdigest(),
        "density": DENSITIES[0],
        "density_steps": {PANEL_HEIGHT: DENSITIES[1]},
        "final_feed": FEED_LINES,
        "contrast": 1.0,
        "scale": "native; no resize of the final sheet",
        "frame_interval_seconds": 0.05,
        "note": "Wait for idle before changing density; feed only at the end.",
    }
    (args.output / "plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n"
    )
    print(f"Comparison preview: {preview}", flush=True)
    if not args.print_sheet:
        return
    local = Path(os.environ.get("WORKBENCH_DATA_DIR", ROOT / ".local/workbench"))
    (local / "jobs").mkdir(parents=True, exist_ok=True)
    with (local / "jobs/.owner.lock").open("a") as owner:
        try:
            fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise SystemExit(
                "Stop the local print service before this comparison"
            ) from error
        target = Devices(local).targets.get("p2")
        if not target:
            raise SystemExit("Select a P2 in the workbench before this comparison")
        run_id = str(uuid.uuid4())
        folder = ROOT / ".local/p2-quality-comparison" / run_id
        folder.mkdir(parents=True)
        image.save(folder / "preview.png")
        receipt: dict[str, object] = {
            "id": run_id,
            "plan": plan,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "physical_result": "not_observed",
            "state": "running",
        }
        session = None
        try:
            with open_p2(target["address"], folder) as session:
                receipt["before"] = session.info()
                session.print_raster(
                    raster(image),
                    DENSITIES[0],
                    Event(),
                    lambda sent, total: None,
                    density_steps={PANEL_HEIGHT: DENSITIES[1]},
                )
                receipt.update(state="done", confirmed_idle=True, after=session.info())
        except Exception as error:
            receipt.update(state="failed", error=f"{type(error).__name__}: {error}")
            raise
        finally:
            receipt["frames_sent"] = session.frames_sent if session else 0
            receipt["completed_at"] = datetime.now(timezone.utc).isoformat()
            (folder / "result.json").write_text(
                json.dumps(receipt, ensure_ascii=False, indent=2) + "\n"
            )
            print(json.dumps({"folder": str(folder), **receipt}, ensure_ascii=False))


if __name__ == "__main__":
    main()
