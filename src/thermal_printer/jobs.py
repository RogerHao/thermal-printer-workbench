# SPDX-License-Identifier: GPL-3.0-or-later
"""One physical job at a time; durable receipts make request retries idempotent."""

from __future__ import annotations

import fcntl
import json
import os
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image

from .devices import PROFILES, Model
from .l2_workbench import open_l2
from .p2 import DEFAULT_DENSITY, PrintCancelled, open_p2
from .render import raster


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_json(path: Path, value: dict[str, Any]) -> None:
    temp = path.with_suffix(".tmp")
    with temp.open("w") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)
    sync_directory(path.parent)


def sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class Jobs:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.owner_file = (root / ".owner.lock").open("a")
        try:
            fcntl.flock(self.owner_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            self.owner_file.close()
            raise RuntimeError(
                "A print service already owns this directory; use its existing page"
            ) from error
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.shutting_down = False
        self.active: dict[str, Any] | None = None
        self.device: dict[str, Any] = {}
        self.keepalive_status: dict[str, Any] = {}
        self.device_statuses: dict[str, dict[str, Any]] = {}
        self.thread: threading.Thread | None = None
        self.history: list[dict[str, Any]] = []
        for path in sorted(root.glob("*/result.json"), key=lambda p: p.stat().st_mtime):
            job = json.loads(path.read_text())
            if job["state"] in {"running", "queued"}:
                job.update(
                    state="interrupted",
                    message="Run interrupted; inspect the paper before retrying",
                )
                save_json(path, job)
            self.history.append(job)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return deepcopy(
                {
                    "active": self.active,
                    "keepalive": self.keepalive_status,
                    "device": self.device,
                    "history": list(reversed(self.history[-12:])),
                }
            )

    def _save(self, job: dict[str, Any]) -> None:
        save_json(self.root / job["id"] / "result.json", job)

    def submit(
        self,
        request_id: str,
        kind: str,
        address: str,
        preview: Path | None = None,
        title: str = "",
        density: int = DEFAULT_DENSITY,
        *,
        model: Model = "p2",
        name: str = "Paperang_P2",
        enhancement: str = "none",
    ) -> dict[str, Any]:
        request_id = str(uuid.UUID(request_id))
        with self.lock:
            previous = self.root / request_id / "result.json"
            if previous.exists():
                return json.loads(previous.read_text())  # type: ignore[no-any-return]
            if self.active is not None:
                raise ValueError("Printer is processing a job; wait or stop it first")
            job: dict[str, Any] = {
                "id": request_id,
                "kind": kind,
                "title": title,
                "state": "queued",
                "message": f"Connecting to {PROFILES[model]['label']}",
                "model": model,
                "device_name": name,
                "enhancement": enhancement,
                "progress": 0,
                "created_at": now(),
                "frames_sent": 0,
                "physical_result": "not_observed",
                "physical_write_started": False,
            }
            folder = self.root / request_id
            # A crash before result.json exists cannot have started the worker.
            # Reuse that preparation directory with the same request ID.
            folder.mkdir(exist_ok=True)
            sync_directory(self.root)
            if preview:
                (folder / "preview.png").write_bytes(preview.read_bytes())
                job["density"] = density
            self.active = job
            self.history.append(job)
            self.cancel.clear()
            self._save(job)
            self.thread = threading.Thread(
                target=self._run, args=(job, address, density), daemon=True
            )
            self.thread.start()
            return dict(job)

    def stop(self) -> bool:
        with self.lock:
            if not self.active:
                return False
            self.cancel.set()
            self.active["message"] = "Stopping; buffered content may still print"
            return True

    def _update(self, job: dict[str, Any], **values: Any) -> None:
        with self.lock:
            job.update(values)

    def _run(self, job: dict[str, Any], address: str, density: int) -> None:
        session = None
        folder = self.root / job["id"]
        try:
            self._update(job, state="running")
            model = job["model"]
            label = PROFILES[model]["label"]
            connection = (
                open_p2(address, folder)
                if model == "p2"
                else open_l2(address, job["device_name"], folder)
            )
            with connection as session:
                info = session.info()
                with self.lock:
                    self.device = {
                        **info,
                        "checked_at": now(),
                        "available": True,
                        "model": model,
                        "address": address,
                    }
                    self.device_statuses[address] = dict(self.device)
                if self.cancel.is_set():
                    raise PrintCancelled("Stopped before sending print data")
                if job["kind"] == "print":
                    with Image.open(folder / "preview.png") as image:
                        data = raster(image, PROFILES[model]["width"])

                    def progress(sent: int, total: int) -> None:
                        self._update(
                            job,
                            progress=round(sent / total * 90),
                            frames_sent=sent,
                            message=(
                                "Sending image"
                                if sent < total
                                else "Image sent; feeding paper"
                            ),
                        )

                    # Persist the uncertainty boundary BEFORE any image bytes.
                    # Only failures before this boundary are safe to resubmit.
                    with self.lock:
                        job["physical_write_started"] = True
                        self._save(job)
                    session.print_raster(data, density, self.cancel, progress)
                    self._update(job, confirmed_idle=model == "p2")
                elif job["kind"] == "feed":
                    self._update(job, message="Feeding paper")
                    if model == "p2" and not info["idle"]:
                        raise ValueError("Printer is busy; wait before feeding paper")
                    session.feed(144 if model == "p2" else 72)
                    self._update(job, confirmed_idle=model == "p2")
                self._update(
                    job,
                    state=(
                        "sent" if model == "l2" and job["kind"] != "check" else "done"
                    ),
                    progress=100,
                    message={
                        "print": (
                            "Device finished; remove the print"
                            if model == "p2"
                            else "L2 image and feed sent; inspect the paper"
                        ),
                        "feed": (
                            "Feed complete"
                            if model == "p2"
                            else "L2 feed sent; inspect the paper"
                        ),
                        "check": (
                            f"{label} status normal"
                            if info.get("idle", True)
                            else f"{label} is busy; wait before printing"
                        ),
                    }[job["kind"]],
                )
        except PrintCancelled as error:
            self._update(
                job,
                state="interrupted" if self.shutting_down else "cancelled",
                message=str(error),
            )
        except Exception as error:
            message = str(error)
            if isinstance(error, (ConnectionError, TimeoutError)):
                message = (
                    "Bluetooth disconnected or timed out. "
                    "Check printer power and connection. "
                    "This job will not be reprinted automatically."
                )
            self._update(
                job,
                state="failed",
                message=message,
                technical_error=f"{type(error).__name__}: {error}",
            )
            with self.lock:
                self.device = {
                    "model": job["model"],
                    "address": address,
                    "available": False,
                    "message": message,
                }
                self.device_statuses[address] = dict(self.device)
        finally:
            with self.lock:
                if session:
                    job["frames_sent"] = session.frames_sent
                job["completed_at"] = now()
                self._save(job)
                self.active = None

    def shutdown(self) -> None:
        with self.lock:
            self.shutting_down = True
            self.cancel.set()
        if self.thread:
            self.thread.join(timeout=5)
        if not self.thread or not self.thread.is_alive():
            self.owner_file.close()
