# SPDX-License-Identifier: GPL-3.0-or-later
"""Publisher's prepare/submit seam against the real local API, without a radio."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from urllib.error import URLError
from urllib.request import Request

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from thermal_printer import jobs as job_module
from thermal_printer import web
from thermal_printer.devices import Devices
from thermal_printer.jobs import Jobs
from thermal_printer.render import raster

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "receipt_client", ROOT / "scripts/jetson/receipt-client.py"
)
assert spec and spec.loader
receipt_client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(receipt_client)
TARGET = {"name": "Poooli_L2-TEST", "address": "12:34:56:78:9A:BC"}


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    previews = tmp_path / "previews"
    previews.mkdir()
    monkeypatch.setattr(web, "jobs", Jobs(tmp_path / "jobs"))
    monkeypatch.setattr(web, "devices", Devices(tmp_path))
    monkeypatch.setattr(web, "PREVIEWS", previews)
    with TestClient(web.app) as client:

        def request(request: Request, timeout: float) -> io.BytesIO:
            assert request.full_url.startswith("http://127.0.0.1:8767/")
            assert timeout == 15
            result = client.request(
                request.get_method(),
                request.full_url.removeprefix(receipt_client.BASE),
                content=request.data,
                headers=dict(request.header_items()),
            )
            if result.status_code >= 400:
                raise URLError(result.text)
            return io.BytesIO(result.content)

        monkeypatch.setattr(receipt_client, "urlopen", request)
        yield client


def test_publisher_preview_submit_reconcile_and_restart_without_reprint(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    writes: list[bytes] = []

    class Session:
        frames_sent = 0

        def info(self) -> dict[str, Any]:
            return {"battery": 50}

        def print_raster(self, data: bytes, *args: Any) -> None:
            writes.append(data)

    @contextmanager
    def fake_open(*args: Any) -> Iterator[Session]:
        yield Session()

    monkeypatch.setattr(job_module, "open_l2", fake_open)
    assert (
        client.post(
            "/api/device", json=TARGET, headers={"X-P2-Client": "local"}
        ).status_code
        == 200
    )
    image = tmp_path / "source.png"
    source = Image.new("1", (640, 32), 1)
    source.putpixel((10, 10), 0)
    source.save(image)
    preview = receipt_client.prepare(image, "l2", True)
    assert writes == [] and preview["width"] == 640
    assert preview["height"] == 64 and preview["enhancement"] == "light"
    frozen = (web.PREVIEWS / f"{preview['id']}.png").read_bytes()
    key = str(uuid.uuid4())
    args = [
        "receipt-client",
        "submit",
        "--request-id",
        key,
        "--preview-id",
        preview["id"],
        "--model",
        "l2",
        "--address",
        TARGET["address"],
    ]
    monkeypatch.setattr(sys, "argv", args)
    assert receipt_client.main() == 0
    assert json.loads(capsys.readouterr().out)["id"] == key
    assert web.jobs.thread is not None
    web.jobs.thread.join(3)
    original = web.jobs.history[-1]
    assert original["state"] == "sent"
    assert original["physical_result"] == "not_observed"
    assert len(writes) == 1
    with Image.open(io.BytesIO(frozen)) as pixels:
        assert writes[0] == raster(pixels, 640)
    assert receipt_client.main() == 0
    assert json.loads(capsys.readouterr().out)["state"] == "sent"
    root = web.jobs.root
    web.jobs.shutdown()
    monkeypatch.setattr(web, "jobs", Jobs(root))
    assert receipt_client.main() == 0
    assert json.loads(capsys.readouterr().out)["id"] == key
    assert len(writes) == 1


def test_uncertain_http_submission_is_attempted_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    attempts = []

    def timeout(*args: Any, **kwargs: Any) -> None:
        attempts.append(args)
        raise URLError("injected uncertain response")

    monkeypatch.setattr(receipt_client, "urlopen", timeout)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "receipt-client",
            "submit",
            "--request-id",
            str(uuid.uuid4()),
            "--preview-id",
            str(uuid.uuid4()),
            "--model",
            "l2",
            "--address",
            TARGET["address"],
        ],
    )
    assert receipt_client.main() == 1
    assert len(attempts) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "URLError"


def test_wrong_target_or_missing_image_cannot_send(
    client: TestClient, tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="must exist"):
        receipt_client.prepare(tmp_path / "missing.png", "p2", True)
    assert receipt_client.call("/api/state")["target"] == {}
