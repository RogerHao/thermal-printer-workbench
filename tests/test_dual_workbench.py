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
from thermal_printer.devices import Devices, model_for
from thermal_printer.jobs import Jobs
from thermal_printer.l2 import L2Session
from thermal_printer.l2_workbench import L2Printer
from thermal_printer.p2 import PrintCancelled
from thermal_printer.render import ImageOptions, photo_image, raster

HEADERS = {"X-P2-Client": "local"}
TARGETS = {
    "p2": {"name": "Paperang_P2", "address": "11-22-33-44-55-66"},
    "l2": {"name": "Poooli_L2-TEST", "address": "11-22-33-44-55-77"},
}


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    manager = Jobs(tmp_path / "jobs")
    previews = tmp_path / "previews"
    previews.mkdir()
    monkeypatch.setattr(web, "jobs", manager)
    monkeypatch.setattr(web, "devices", Devices(tmp_path))
    monkeypatch.setattr(web, "PREVIEWS", previews)
    with TestClient(web.app) as result:
        yield result


def test_saved_targets_and_legacy_migration(tmp_path: Path) -> None:
    (tmp_path / "device.json").write_text(json.dumps(TARGETS["p2"]))
    devices = Devices(tmp_path)
    assert devices.target() == TARGETS["p2"]
    devices.register(TARGETS["l2"])
    restored = Devices(tmp_path)
    assert restored.model == "l2"
    restored.select("p2")
    assert restored.target() == TARGETS["p2"]
    for name in ("Poooli_L2 Pro-1234", "L2-1234", "Paperang_P2S"):
        with pytest.raises(ValueError):
            model_for(name)


def test_switch_clears_status_and_rejects_stale_preview_or_target(
    client: TestClient,
) -> None:
    client.post("/api/device", json=TARGETS["p2"], headers=HEADERS)
    preview = client.post(
        "/api/preview/text",
        json={"text": "\u6587\u5b57", "model": "p2"},
        headers=HEADERS,
    ).json()
    web.jobs.device = {"model": "p2", **TARGETS["p2"], "battery": 90, "available": True}
    assert client.get("/api/state").json()["device"]["battery"] == 90
    client.post("/api/device", json=TARGETS["l2"], headers=HEADERS)
    assert client.get("/api/state").json()["device"] == {}
    base = {
        "request_id": str(uuid.uuid4()),
        "kind": "print",
        "preview_id": preview["id"],
        "model": "l2",
        "address": TARGETS["l2"]["address"],
    }
    result = client.post("/api/jobs", json=base, headers=HEADERS)
    assert result.status_code == 409 and "another model" in result.text
    base.update(model="p2", address=TARGETS["p2"]["address"])
    result = client.post("/api/jobs", json=base, headers=HEADERS)
    assert result.status_code == 409 and "target changed" in result.text
    assert web.jobs.thread is None
    web.jobs.active = {"state": "running"}
    assert (
        client.post("/api/selection", json={"model": "p2"}, headers=HEADERS).status_code
        == 409
    )


def test_l2_preview_light_text_and_lineart_but_never_photos(client: TestClient) -> None:
    result = client.post(
        "/api/preview/text",
        json={"text": "\u8f7b\u5ea6\u589e\u5f3a\nEnglish", "model": "l2"},
        headers=HEADERS,
    ).json()
    assert result["width"] == 640 and result["enhancement"] == "light"
    stream = io.BytesIO()
    source = Image.new("L", (640, 520), 128)
    source.save(stream, format="PNG")
    for mode in ("dither", "clustered", "threshold"):
        options = {"model": "l2", "scale": "native", "mode": mode, "enhance": True}
        response = client.post(
            "/api/preview/image",
            data={"options": json.dumps(options)},
            files={"file": ("gray.png", stream.getvalue(), "image/png")},
            headers=HEADERS,
        )
        assert response.status_code == 200
        meta = response.json()
        assert (meta["width"], meta["height"]) == (640, 552)
        assert meta["enhancement"] == ("light" if mode == "threshold" else "none")
        if mode != "threshold":
            with Image.open(io.BytesIO(client.get(meta["url"]).content)) as actual:
                expected = photo_image(
                    stream.getvalue(), ImageOptions(mode=mode, scale="native"), 640
                )
                assert actual.tobytes() == expected.tobytes()
                assert len(raster(actual, 640)) == 80 * 552
    # A wide native source is acceptable on L2 and rejected on P2.
    with pytest.raises(ValueError, match="576"):
        photo_image(stream.getvalue(), ImageOptions(scale="native"))


def test_l2_job_dispatch_frozen_pixels_and_sent_not_idle(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[Any] = []

    class Session:
        frames_sent = 0

        def info(self) -> dict[str, Any]:
            return {"battery": 47, "flags": 0}

        def print_raster(
            self, data: bytes, density: int, cancel: Any, progress: Any
        ) -> None:
            captured.extend((data, density))
            self.frames_sent = 1
            progress(1, 1)

    @contextmanager
    def fake_open(address: str, name: str, output: Path) -> Iterator[Session]:
        captured.extend((address, name))
        yield Session()

    monkeypatch.setattr(job_module, "open_l2", fake_open)
    client.post("/api/device", json=TARGETS["l2"], headers=HEADERS)
    meta = client.post(
        "/api/preview/text",
        json={"model": "l2", "text": "\u7f51\u9875\u6253\u5370"},
        headers=HEADERS,
    ).json()
    key = str(uuid.uuid4())
    request = {
        "request_id": key,
        "kind": "print",
        "model": "l2",
        "address": TARGETS["l2"]["address"],
        "preview_id": meta["id"],
    }
    assert client.post("/api/jobs", json=request, headers=HEADERS).status_code == 200
    assert web.jobs.thread
    web.jobs.thread.join(2)
    job = web.jobs.snapshot()["history"][0]
    assert job["state"] == "sent" and not job["confirmed_idle"]
    assert job["enhancement"] == "light" and job["density"] == 95
    assert captured[:2] == [TARGETS["l2"]["address"], TARGETS["l2"]["name"]]
    with Image.open(web.PREVIEWS / f"{meta['id']}.png") as image:
        assert captured[2] == raster(image, 640)
    client.post("/api/selection", json={"model": "p2"}, headers=HEADERS)
    assert client.get("/api/state").json()["device"] == {}
    client.post("/api/selection", json={"model": "l2"}, headers=HEADERS)
    assert client.get("/api/state").json()["device"]["battery"] == 47
    client.post("/api/selection", json={"model": "p2"}, headers=HEADERS)
    assert client.post("/api/jobs", json=request, headers=HEADERS).json()["id"] == key
    assert len(web.jobs.history) == 1


def test_l2_cancel_after_image_never_feeds() -> None:
    cancel = threading.Event()

    class Session:
        fed = False

        def configure(self, density: int, *, speed: int) -> None:
            assert (density, speed) == (95, 30)

        def print_raster(self, *args: Any, **kwargs: Any) -> None:
            cancel.set()

        def feed(self, distance: int) -> None:
            self.fed = True

    session = Session()
    printer = L2Printer(cast(L2Session, session))
    with pytest.raises(PrintCancelled):
        printer.print_raster(bytes(80 * 16), 95, cancel, lambda a, b: None)
    assert not session.fed
