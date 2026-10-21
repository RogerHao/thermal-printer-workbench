# SPDX-License-Identifier: GPL-3.0-or-later
"""Render the exact pixels used by both the preview and the printer."""

from __future__ import annotations

import io
import re
from typing import Literal

from PIL import (
    Image,
    ImageDraw,
    ImageEnhance,
    ImageFont,
    ImageOps,
    UnidentifiedImageError,
)
from pydantic import BaseModel, ConfigDict, Field

from .fonts import font_path

WIDTH = 576
MAX_HEIGHT = 4096
MAX_UPLOAD = 20 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 20_000_000


class TextOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=8000)
    size: Literal[24, 32, 40] = 32
    font: Literal["sans", "serif"] = "sans"
    align: Literal["left", "center"] = "left"


class ImageOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["dither", "clustered", "threshold"] = "dither"
    scale: Literal["fit", "native"] = "fit"
    contrast: float = Field(default=1.15, ge=0.5, le=2)
    threshold: int = Field(default=150, ge=40, le=220)
    rotate: Literal[0, 90, 180, 270] = 0


def monochrome(gray: Image.Image, options: ImageOptions) -> Image.Image:
    """Quantize once; clustered dots are a testable alternative to error diffusion."""
    gray = ImageEnhance.Contrast(gray.convert("L")).enhance(options.contrast)
    if options.mode == "dither":
        return gray.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    if options.mode == "threshold":
        return gray.point(
            lambda pixel: 255 if pixel >= options.threshold else 0
        ).convert("1")
    # Black grows out from the center of each 4x4 cell. Seventeen area levels;
    # no claim that this physical printer reproduces those levels linearly.
    ranks = ((12, 5, 6, 13), (4, 0, 1, 7), (11, 3, 2, 8), (15, 10, 9, 14))
    pixels = gray.tobytes()
    mono = bytearray(len(pixels))
    for offset, value in enumerate(pixels):
        y, x = divmod(offset, gray.width)
        threshold = (ranks[y % 4][x % 4] + 0.5) * 255 / 16
        mono[offset] = 0 if 255 - value > threshold else 255
    return Image.frombytes("L", gray.size, bytes(mono)).convert(
        "1", dither=Image.Dither.NONE
    )


def text_image(options: TextOptions, width: int = WIDTH) -> Image.Image:
    text = options.text.strip()
    if not text:
        raise ValueError("Enter some text first")
    font = ImageFont.truetype(str(font_path(options.font)), options.size)
    margin = 28
    available = width - 2 * margin
    lines: list[str] = []
    for paragraph in text.splitlines():
        current = ""
        for token in re.findall(r"[\x21-\x7e]+|[^\x21-\x7e]", paragraph):
            if font.getlength(current + token) <= available:
                current += token
                continue
            if current:
                lines.append(current.rstrip())
                current = ""
            for char in token:
                if font.getlength(current + char) > available:
                    lines.append(current)
                    current = ""
                current += char
        lines.append(current.rstrip())
    line_height = round(options.size * 1.5)
    height = 2 * margin + max(1, len(lines)) * line_height
    if height > MAX_HEIGHT:
        raise ValueError("Text is too long; split it or reduce the font size")
    image = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(lines):
        x = margin if options.align == "left" else (width - font.getlength(line)) / 2
        draw.text(
            (x, margin + index * line_height), line, fill=0, font=font, anchor="lt"
        )
    return image.point(lambda pixel: 255 if pixel >= 160 else 0).convert("1")


def photo_image(data: bytes, options: ImageOptions, width: int = WIDTH) -> Image.Image:
    if not data or len(data) > MAX_UPLOAD:
        raise ValueError("Images must not exceed 20 MB")
    try:
        with Image.open(io.BytesIO(data)) as original:
            if original.format not in {"PNG", "JPEG", "WEBP"}:
                raise ValueError("Use a JPG, PNG or WebP image")
            if original.width * original.height > 20_000_000:
                raise ValueError("Image has too many pixels; resize it first")
            image = ImageOps.exif_transpose(original).convert("RGBA")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ValueError("Cannot read image; use JPG, PNG or WebP") from error
    image = image.rotate(-options.rotate, expand=True)
    base = Image.new("RGBA", image.size, "white")
    base.alpha_composite(image)
    gray = base.convert("L")
    inner_width = width - 32 if options.scale == "fit" else gray.width
    if inner_width > width:
        raise ValueError(
            f"Native mode supports up to {width} pixels; fit to width or crop first"
        )
    height = max(1, round(gray.height * inner_width / gray.width))
    if height + 32 > MAX_HEIGHT:
        raise ValueError("Image is too tall; crop or split it")
    if gray.size != (inner_width, height):
        gray = gray.resize((inner_width, height), Image.Resampling.LANCZOS)
    mono = monochrome(gray, options)
    result = Image.new("1", (width, height + 32), 1)
    result.paste(mono, ((width - inner_width) // 2, 16))
    return result


def raster(image: Image.Image, width: int = WIDTH) -> bytes:
    if image.mode != "1" or image.width != width or not 1 <= image.height <= MAX_HEIGHT:
        raise ValueError("Invalid preview dimensions; generate a new preview")
    # Pillow 1-bit bytes use white=1; printer raster uses black=1.
    return bytes(value ^ 255 for value in image.tobytes())
