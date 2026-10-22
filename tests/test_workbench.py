# SPDX-License-Identifier: GPL-3.0-or-later
import io
import json
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, cast

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from thermal_printer import jobs as job_module
from thermal_printer import web
from thermal_printer.jobs import Jobs
from thermal_printer.p2 import P2Session, PrintCancelled, status_errors
from thermal_printer.render import (
    ImageOptions,
    TextOptions,
    photo_image,
    raster,
    text_image,
)
from thermal_printer.transport import Transport


def test_paper_conditions_include_cover_precedence_and_unknown_bits() -> None:
    assert status_errors(0) == []
    assert status_errors(8) == []  # Low battery warning, not almost-power-off.
    assert "Out of paper" in status_errors(1)[0]
    assert len(status_errors(17)) == 1 and "Paper cover" in status_errors(17)[0]
    assert len(status_errors(2 | 4 | 32)) == 3
    assert "Unknown" in status_errors(64)[0]


def test_preview_pixels_round_trip_to_printer_raster() -> None:
    image = text_image(
        TextOptions(
            text="\u4e2d\u6587\u6d4b\u8bd5 / Hello 123\n\u7b2c\u4e8c\u884c",
            font="serif",
        )
    )
    data = raster(image)
    assert len(data) == 72 * image.height
    assert any(data) and data[:72] == bytes(72)
    restored = Image.frombytes("1", image.size, bytes(value ^ 255 for value in data))
    assert restored.tobytes() == image.tobytes()
    with pytest.raises(ValueError):
        text_image(TextOptions(text=" \n "))
    with pytest.raises(ValueError):
        text_image(TextOptions(text="\u957f" * 8000, size=40))


def test_transparency_rotation_and_invalid_image() -> None:
    source = Image.new("RGBA", (40, 80), (0, 0, 0, 0))
    stream = io.BytesIO()
    source.save(stream, format="PNG")
    result = photo_image(stream.getvalue(), ImageOptions(rotate=90))
    assert result.size == (576, 304)
    assert not any(raster(result))  # Transparent pixels become white, not black.
    with pytest.raises(ValueError):
        photo_image(b"not an image", ImageOptions())


class BrokenLink:
    def __init__(self, break_on: int = 999):
        self.rx = bytearray()
        self.writes: list[bytes] = []
        self.images = 0
        self.break_on = break_on

    def send(self, data: bytes) -> None:
        self.writes.append(data)
        if data[1] == 0:
            self.images += 1
            if self.images == self.break_on:
                raise ConnectionError("injected disconnect")

    def collect(self, seconds: float) -> None:
        pass


class ReadySession(P2Session):
    def info(self) -> dict[str, object]:
        return {"idle": True}


def test_cancel_stops_before_next_frame_and_does_not_feed() -> None:
    link = BrokenLink()
    session = ReadySession(cast(Transport, link))
    cancel = threading.Event()
    with pytest.raises(PrintCancelled):
        session.print_raster(
            bytes(72 * 18), 75, cancel, lambda sent, total: cancel.set()
        )
    assert link.images == 1 and session.frames_sent == 1
    assert all(frame[1] != 0x1A for frame in link.writes)


def test_disconnect_never_replays_partial_image() -> None:
    link = BrokenLink(break_on=2)
    session = ReadySession(cast(Transport, link))
    with pytest.raises(ConnectionError):
        session.print_raster(bytes(72 * 18), 75, threading.Event(), lambda a, b: None)
    assert link.images == 2 and session.frames_sent == 1
    assert all(frame[1] != 0x1A for frame in link.writes)


def test_jobs_are_single_flight_and_requests_are_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()
    entered = threading.Event()

    class Session:
        frames_sent = 0

        def info(self) -> dict[str, Any]:
            entered.set()
            release.wait(2)
            return {"idle": True, "battery": 90}

    @contextmanager
    def fake_open(address: str, output: Path) -> Iterator[Session]:
        yield Session()

    monkeypatch.setattr(job_module, "open_p2", fake_open)
    manager = Jobs(tmp_path)
    key = str(uuid.uuid4())
    manager.submit(key, "check", "address")
    assert entered.wait(1)
    assert manager.submit(key, "check", "address")["id"] == key
    with pytest.raises(ValueError, match="processing"):
        manager.submit(str(uuid.uuid4()), "check", "address")
    release.set()
    assert manager.thread
    manager.thread.join(2)
    assert manager.snapshot()["history"][0]["state"] == "done"
    assert len(manager.snapshot()["history"]) == 1


def test_restart_marks_incomplete_job_without_retry(tmp_path: Path) -> None:
    key = str(uuid.uuid4())
    path = tmp_path / key
    path.mkdir()
    (path / "result.json").write_text(json.dumps({"id": key, "state": "running"}))
    manager = Jobs(tmp_path)
    assert manager.snapshot()["history"][0]["state"] == "interrupted"
    assert manager.active is None and manager.thread is None


def test_second_service_cannot_reconcile_an_active_directory(tmp_path: Path) -> None:
    manager = Jobs(tmp_path)
    with pytest.raises(RuntimeError, match="already owns"):
        Jobs(tmp_path)
    manager.shutdown()
    replacement = Jobs(tmp_path)
    replacement.shutdown()


def test_api_input_validation_and_cross_origin_write_blocking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(web, "PREVIEWS", tmp_path)
    client = TestClient(web.app)
    url = "/api/preview/text"
    assert client.post(url, json={"text": "hello"}).status_code == 403
    headers = {"X-P2-Client": "local"}
    assert (
        client.post(
            url,
            json={"text": "x"},
            headers={**headers, "Origin": "https://elsewhere.example"},
        ).status_code
        == 403
    )
    assert (
        client.post(url, json={"text": "x", "size": 1000}, headers=headers).status_code
        == 422
    )
    response = client.post(
        url, json={"text": "\u672c\u5730\u9884\u89c8"}, headers=headers
    )
    assert response.status_code == 200
    assert client.get(response.json()["url"]).headers["content-type"] == "image/png"
    assert client.get("/api/previews/not-a-uuid").status_code == 422
    assert (
        client.post(
            "/api/preview/image",
            files={"file": ("bad.png", b"invalid", "image/png")},
            headers=headers,
        ).status_code
        == 400
    )


def test_physical_boundary_is_durable_before_first_image_byte(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = Jobs(tmp_path / "jobs")
    key = str(uuid.uuid4())
    image = tmp_path / "receipt.png"
    Image.new("1", (576, 6), 1).save(image)

    class Session:
        frames_sent = 0

        def info(self) -> dict[str, Any]:
            return {"idle": True}

        def print_raster(self, *args: Any) -> None:
            durable = json.loads((manager.root / key / "result.json").read_text())
            assert durable["physical_write_started"] is True
            raise ConnectionError("partial first image frame")

    @contextmanager
    def fake_open(address: str, output: Path) -> Iterator[Session]:
        yield Session()

    monkeypatch.setattr(job_module, "open_p2", fake_open)
    manager.submit(key, "print", "address", image)
    assert manager.thread
    manager.thread.join(3)
    result = json.loads((manager.root / key / "result.json").read_text())
    assert result["state"] == "failed" and result["physical_write_started"] is True
    manager.shutdown()


def test_restart_recovers_interrupted_jobs_older_than_history_window(
    tmp_path: Path,
) -> None:
    keys = [str(uuid.uuid4()) for _ in range(25)]
    for key in keys:
        folder = tmp_path / key
        folder.mkdir()
        (folder / "result.json").write_text(json.dumps({"id": key, "state": "queued"}))
    manager = Jobs(tmp_path)
    assert all(
        json.loads((tmp_path / key / "result.json").read_text())["state"]
        == "interrupted"
        for key in keys
    )
    manager.shutdown()


def test_same_request_recovers_preparation_directory_without_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = str(uuid.uuid4())
    (tmp_path / key).mkdir()

    @contextmanager
    def failed_connect(address: str, output: Path) -> Iterator[Any]:
        raise ConnectionError("not connected")
        yield  # pragma: no cover

    monkeypatch.setattr(job_module, "open_p2", failed_connect)
    manager = Jobs(tmp_path)
    manager.submit(key, "check", "address")
    assert manager.thread
    manager.thread.join(3)
    result = manager.submit(key, "check", "address")
    assert result["state"] == "failed"
    assert result["physical_write_started"] is False
    manager.shutdown()


def test_service_shutdown_before_image_is_recoverable_not_operator_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, release = threading.Event(), threading.Event()

    class Session:
        frames_sent = 0

        def info(self) -> dict[str, Any]:
            entered.set()
            release.wait(2)
            return {"idle": True}

    @contextmanager
    def fake_open(address: str, output: Path) -> Iterator[Session]:
        yield Session()

    monkeypatch.setattr(job_module, "open_p2", fake_open)
    manager = Jobs(tmp_path)
    key = str(uuid.uuid4())
    manager.submit(key, "check", "address")
    assert entered.wait(1)
    release_timer = threading.Timer(0.05, release.set)
    release_timer.start()
    manager.shutdown()
    release_timer.join()
    result = json.loads((tmp_path / key / "result.json").read_text())
    assert result["state"] == "interrupted"
    assert result["physical_write_started"] is False
