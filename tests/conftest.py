# SPDX-License-Identifier: GPL-3.0-or-later
"""Never let importing the web app reconcile real, in-flight hardware receipts."""

import os
from tempfile import TemporaryDirectory

test_workbench = TemporaryDirectory(prefix="p2-test-workbench-")
os.environ["WORKBENCH_DATA_DIR"] = test_workbench.name
os.environ["P2_WORKBENCH_DIR"] = test_workbench.name


def pytest_sessionstart() -> None:
    if os.environ.get("REQUIRE_LZO") == "1":
        from pathlib import Path

        import pytest

        helper = Path(__file__).resolve().parents[1] / ".local/bin/lzo-compress"
        if not helper.is_file():
            raise pytest.UsageError(
                "Required LZO helper is missing; run scripts/build-bluetooth"
            )
