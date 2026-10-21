# SPDX-License-Identifier: GPL-3.0-or-later
"""Installation failures must be actionable before hardware is touched."""

import subprocess
from pathlib import Path

import pytest

from thermal_printer.fonts import font_path


def test_custom_font_and_missing_font(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    custom = tmp_path / "custom font.ttf"
    custom.touch()
    monkeypatch.setenv("WORKBENCH_FONT_SANS", str(custom))
    assert font_path("sans") == custom
    custom.unlink()
    with pytest.raises(ValueError, match="WORKBENCH_FONT_SANS"):
        font_path("sans")


def test_doctor_rejects_unsupported_os_before_probing(tmp_path: Path) -> None:
    uname = tmp_path / "uname"
    uname.write_text("#!/bin/sh\nprintf 'Linux\\n'\n")
    uname.chmod(0o755)
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["/bin/sh", str(root / "scripts/doctor")],
        env={"PATH": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "requires macOS" in result.stderr
    assert "uv" not in result.stderr
