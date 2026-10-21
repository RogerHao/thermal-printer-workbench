# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve fonts without coupling rendering to a developer's home directory."""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_FONTS = {
    "sans": Path("/System/Library/Fonts/STHeiti Medium.ttc"),
    "serif": Path("/System/Library/Fonts/Supplemental/Songti.ttc"),
}


def font_path(style: str) -> Path:
    variable = f"WORKBENCH_FONT_{style.upper()}"
    path = Path(os.environ.get(variable, str(DEFAULT_FONTS[style]))).expanduser()
    if not path.is_file():
        raise ValueError(
            f"Missing {style} font; set {variable} to an installed font file"
        )
    return path
