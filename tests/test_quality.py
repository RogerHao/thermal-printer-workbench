# SPDX-License-Identifier: GPL-3.0-or-later
import io
from threading import Event
from typing import cast

import pytest
from PIL import Image, ImageDraw

from thermal_printer.p2 import P2Session
from thermal_printer.render import ImageOptions, monochrome, photo_image
from thermal_printer.transport import Transport


def test_native_preserves_exact_one_pixel_lines_and_pre_dithered_dots() -> None:
    source = Image.new("1", (576, 96), 1)
    draw = ImageDraw.Draw(source)
    draw.rectangle((7, 7, 568, 88), outline=0)
    draw.line((23, 16, 550, 71), fill=0)
    for x in range(20, 550, 2):
        source.putpixel((x, 80), 0)
    data = io.BytesIO()
    source.save(data, format="PNG")
    result = photo_image(data.getvalue(), ImageOptions(scale="native"))
    assert result.size == (576, 128)
    assert result.crop((0, 16, 576, 112)).tobytes() == source.tobytes()
    oversized = io.BytesIO()
    Image.new("L", (577, 20), 255).save(oversized, format="PNG")
    with pytest.raises(ValueError, match="576"):
        photo_image(oversized.getvalue(), ImageOptions(scale="native"))


def test_clustered_gray_has_correct_endpoints_monotonic_area_and_repeatability() -> (
    None
):
    options = ImageOptions(mode="clustered", contrast=1.0)
    previous = 256
    for value in range(256):
        source = Image.new("L", (16, 16), value)
        mono = monochrome(source, options)
        count = mono.histogram()[0]
        assert count <= previous
        previous = count
        assert mono.crop((0, 0, 4, 4)).tobytes() == mono.crop((4, 4, 8, 8)).tobytes()
        if value == 0:
            assert count == 256
        elif value == 255:
            assert count == 0
        elif value == 128:
            assert count == 128


class RecordingLink:
    def __init__(self) -> None:
        self.rx = bytearray()
        self.writes: list[bytes] = []

    def send(self, data: bytes) -> None:
        self.writes.append(data)

    def collect(self, seconds: float) -> None:
        pass


class RecordingSession(P2Session):
    def __init__(self, link: RecordingLink):
        super().__init__(cast(Transport, link))
        self.idle_checks = 0
        self.feeds = 0

    def info(self) -> dict[str, object]:
        return {"idle": True}

    def wait_idle(self, timeout: float = 25) -> None:
        self.idle_checks += 1

    def feed(self, lines: int = 280) -> None:
        self.feeds += 1


def test_density_changes_only_between_frames_with_one_final_feed() -> None:
    link = RecordingLink()
    session = RecordingSession(link)
    session.print_raster(
        bytes(72 * 18), 75, Event(), lambda a, b: None, density_steps={12: 95}
    )
    assert [(f[1], f[5]) for f in link.writes] == [
        (0x19, 75),
        (0, 0),
        (0, 0),
        (0x19, 95),
        (0, 0),
    ]
    assert [f[2] for f in link.writes if f[1] == 0] == [0, 1, 2]
    assert session.feeds == 1 and session.idle_checks == 1
    for steps in ({1: 95}, {0: 95}, {18: 95}, {6: 255}):
        empty = RecordingLink()
        with pytest.raises(ValueError, match="6-row"):
            RecordingSession(empty).print_raster(
                bytes(72 * 18), 75, Event(), lambda a, b: None, density_steps=steps
            )
        assert empty.writes == []
