# SPDX-License-Identifier: GPL-3.0-or-later
"""Loopback-only P2/L2 workbench API and static UI."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .devices import PROFILES, Devices, Model, model_for
from .jobs import Jobs, save_json
from .keepalive import Keepalive
from .l2_quality import strengthen_lines
from .p2 import DEFAULT_DENSITY
from .render import MAX_UPLOAD, ImageOptions, TextOptions, photo_image, text_image

ROOT = Path(__file__).resolve().parents[2]
LOCAL = Path(
    os.environ.get(
        "WORKBENCH_DATA_DIR",
        os.environ.get("P2_WORKBENCH_DIR", ROOT / ".local/workbench"),
    )
)
PREVIEWS = LOCAL / "previews"
PREVIEWS.mkdir(parents=True, exist_ok=True)
jobs = Jobs(LOCAL / "jobs")
devices = Devices(LOCAL)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    seconds = float(os.environ.get("WORKBENCH_KEEPALIVE_SECONDS", "0"))
    keepalive = Keepalive(jobs, devices, seconds) if seconds else None
    if keepalive:
        keepalive.start()
    try:
        yield
    finally:
        if keepalive:
            keepalive.stop()
        jobs.shutdown()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
)


@app.middleware("http")
async def local_only(request: Request, call_next: Any) -> Response:
    if request.method not in {"GET", "HEAD"}:
        origin = request.headers.get("origin")
        expected = f"{request.url.scheme}://{request.headers.get('host', '')}"
        if request.headers.get("x-p2-client") != "local" or (
            origin and origin != expected
        ):
            return JSONResponse(
                {"detail": "Use the local workbench page"}, status_code=403
            )
        try:
            content_length = int(request.headers.get("content-length", "0"))
        except ValueError:
            return JSONResponse({"detail": "Invalid request length"}, status_code=400)
        if content_length > MAX_UPLOAD + 65536:
            return JSONResponse({"detail": "Upload is too large"}, status_code=413)
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob:; style-src 'self'; "
        "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
    )
    return response


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    address: str = Field(pattern=r"^(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")
    name: str = "Paperang_P2"

    @field_validator("name")
    @classmethod
    def supported_name(cls, value: str) -> str:
        model_for(value)
        return value


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Model


class TextPreview(TextOptions):
    model: Model = "p2"
    enhance: bool = True


class ImagePreview(ImageOptions):
    model: Model = "p2"
    enhance: bool = True


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: uuid.UUID
    kind: Literal["check", "feed", "print"]
    preview_id: uuid.UUID | None = None
    density: Literal[55, 75, 95] = DEFAULT_DENSITY
    model: Model
    address: str


def store_preview(
    image: Image.Image, title: str, model: Model, enhance: bool
) -> dict[str, Any]:
    if enhance:
        image = strengthen_lines(image)
    key = str(uuid.uuid4())
    image.save(PREVIEWS / f"{key}.png")
    value = {
        "id": key,
        "url": f"/api/previews/{key}",
        "title": title[:80],
        "width": image.width,
        "height": image.height,
        "model": model,
        "enhancement": "light" if enhance else "none",
    }
    save_json(PREVIEWS / f"{key}.json", value)
    return value


@app.get("/api/state")
def state() -> dict[str, Any]:
    with jobs.lock:
        snapshot = jobs.snapshot()
        cached = jobs.device_statuses.get(
            devices.target().get("address", ""), snapshot["device"]
        )
        snapshot["device"] = dict(cached)
        if (
            cached.get("address") != devices.target().get("address")
            or cached.get("model") != devices.model
        ):
            snapshot["device"] = {}
        return {**snapshot, **devices.snapshot(), "profiles": PROFILES}


def require_switchable() -> None:
    if jobs.active or scan_lock.locked():
        raise HTTPException(409, "Cannot switch devices during a job or scan")


@app.post("/api/selection")
def select_device(selection: Selection) -> dict[str, Any]:
    with jobs.lock:
        require_switchable()
        devices.select(selection.model)
        return devices.snapshot()


@app.post("/api/device")
def set_device(target: Target) -> dict[str, Any]:
    with jobs.lock:
        require_switchable()
        devices.register(target.model_dump())
        return devices.snapshot()


scan_lock = asyncio.Lock()


@app.post("/api/scan")
async def scan() -> dict[str, Any]:
    if scan_lock.locked():
        raise HTTPException(409, "A job is in progress; scan later")
    async with scan_lock:
        with jobs.lock:
            if jobs.active:
                raise HTTPException(409, "A job is in progress; scan later")
        process = await asyncio.create_subprocess_exec(
            str(ROOT / ".local/bin/bluetooth-scan"),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            output, _ = await asyncio.wait_for(process.communicate(), timeout=50)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            process.kill()
            await process.wait()
            raise
        targets = {}
        for line in output.splitlines():
            event = json.loads(line)
            try:
                model_for(event.get("name", ""))
            except ValueError:
                continue
            if "address" in event:
                targets[event["address"]] = {
                    "name": event["name"],
                    "address": event["address"],
                }
        return {"devices": list(targets.values())}


@app.post("/api/preview/text")
def preview_text(options: TextPreview) -> dict[str, Any]:
    try:
        return store_preview(
            text_image(options, PROFILES[options.model]["width"]),
            options.text.strip().splitlines()[0],
            options.model,
            options.model == "l2" and options.enhance,
        )
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.post("/api/preview/image")
async def preview_image(
    file: UploadFile = File(...), options: str = Form("{}")
) -> dict[str, Any]:
    data = await file.read(MAX_UPLOAD + 1)
    await file.close()
    try:
        parsed = ImagePreview.model_validate_json(options)
        return store_preview(
            photo_image(data, parsed, PROFILES[parsed.model]["width"]),
            file.filename or "Image",
            parsed.model,
            parsed.model == "l2" and parsed.enhance and parsed.mode == "threshold",
        )
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.get("/api/previews/{key}")
def preview_file(key: uuid.UUID) -> FileResponse:
    path = PREVIEWS / f"{key}.png"
    if not path.exists():
        raise HTTPException(404, "Preview no longer exists; generate a new preview")
    return FileResponse(path, media_type="image/png")


@app.post("/api/jobs")
def submit(request: JobRequest) -> dict[str, Any]:
    with jobs.lock:
        return submit_locked(request)


@app.get("/api/jobs/{key}")
def job_result(key: uuid.UUID) -> dict[str, Any]:
    """Reconcile a durable request even after it leaves the recent history."""
    with jobs.lock:
        if jobs.active is not None and jobs.active["id"] == str(key):
            return dict(jobs.active)
        path = jobs.root / str(key) / "result.json"
        if not path.exists():
            raise HTTPException(404, "Unknown print request")
        return json.loads(path.read_text())  # type: ignore[no-any-return]


def submit_locked(request: JobRequest) -> dict[str, Any]:
    previous = jobs.root / str(request.request_id) / "result.json"
    if previous.exists():
        return json.loads(previous.read_text())  # type: ignore[no-any-return]
    if scan_lock.locked():
        raise HTTPException(409, "Device scan is in progress; wait for it to finish")
    target = devices.target()
    if not target:
        raise HTTPException(400, "Scan and select this printer first")
    if request.model != devices.model or request.address != target["address"]:
        raise HTTPException(
            409, "Print target changed; check the selected device and preview"
        )
    path = None
    enhancement = "none"
    title = "Check connection" if request.kind == "check" else "Short feed"
    if request.kind == "print":
        if request.preview_id is None:
            raise HTTPException(400, "Generate a preview first")
        path = PREVIEWS / f"{request.preview_id}.png"
        if not path.exists():
            raise HTTPException(404, "Preview no longer exists; generate a new preview")
        metadata = json.loads(path.with_suffix(".json").read_text())
        if metadata.get("model", "p2") != devices.model:
            raise HTTPException(
                409, "Preview belongs to another model; generate a new preview"
            )
        with Image.open(path) as image:
            if image.width != PROFILES[devices.model]["width"]:
                raise HTTPException(
                    409, "Preview width mismatch; generate a new preview"
                )
        title = metadata["title"]
        enhancement = metadata.get("enhancement", "none")
    try:
        return jobs.submit(
            str(request.request_id),
            request.kind,
            target["address"],
            path,
            title,
            request.density,
            model=devices.model,
            name=target["name"],
            enhancement=enhancement,
        )
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@app.post("/api/cancel")
def cancel() -> dict[str, bool]:
    return {"stopping": jobs.stop()}


@app.get("/api/jobs/{key}/preview")
def job_preview(key: uuid.UUID) -> FileResponse:
    path = LOCAL / "jobs" / str(key) / "preview.png"
    if not path.exists():
        raise HTTPException(404, "This job has no print image")
    return FileResponse(path, media_type="image/png")


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="workbench")
