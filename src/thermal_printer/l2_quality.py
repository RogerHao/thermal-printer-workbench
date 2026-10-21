# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional native-pixel treatment for L2 text and line drawings."""

from typing import Literal

from PIL import Image, ImageChops, ImageFilter

from .l2 import MAX_PRINT_ROWS, WIDTH


def strengthen_lines(
    image: Image.Image, strength: Literal["light", "strong"] = "light"
) -> Image.Image:
    """Light grows a 1-dot stroke to 2; strong grows it to 3, at native scale.

    Intended for text/line art, not photos or already dithered gray patterns.
    Fine white holes can close, so callers must preview the processed image.
    """
    if (
        image.mode != "1"
        or image.width != WIDTH
        or not 1 <= image.height <= MAX_PRINT_ROWS
    ):
        raise ValueError(
            "Line enhancement requires a 640-dot monochrome raster with 1-4096 rows"
        )
    gray = image.convert("L")
    if strength == "strong":
        return gray.filter(ImageFilter.MinFilter(3)).convert("1")
    if strength != "light":
        raise ValueError("Unsupported line enhancement level")
    result = gray.copy()
    # Shift into a white canvas rather than using wraparound ImageChops.offset.
    for x, y in ((1, 0), (0, 1), (1, 1)):
        shifted = Image.new("L", gray.size, 255)
        shifted.paste(gray, (x, y))
        result = ImageChops.darker(result, shifted)
    return result.convert("1")
