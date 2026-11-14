# SPDX-License-Identifier: GPL-3.0-or-later
"""Serialized, non-printing maintenance inside the sole printer service."""

from __future__ import annotations

import logging
import threading
import uuid
from typing import Any

from .devices import Devices
from .jobs import Jobs, now, save_json
from .p2 import open_p2

LOGGER = logging.getLogger(__name__)


class Keepalive:
    def __init__(self, jobs: Jobs, devices: Devices, seconds: float):
        if not 10 <= seconds <= 300:
            raise ValueError("Keepalive interval must be 10-300 seconds")
        self.jobs, self.devices, self.seconds = jobs, devices, seconds
        self.stopped = threading.Event()
        self.thread = threading.Thread(
            target=self.run, name="p2-keepalive", daemon=True
        )
        self.output = jobs.root.parent / "keepalive"
        self.output.mkdir(exist_ok=True)

    def run_once(self) -> bool:
        with self.jobs.lock:
            target = self.devices.target()
            if (
                self.jobs.active is not None
                or self.jobs.shutting_down
                or self.devices.model != "p2"
                or not target
            ):
                return False
            # The same reservation used by physical jobs prevents overlap.
            active: dict[str, Any] = {
                "id": str(uuid.uuid4()),
                "kind": "check",
                "model": "p2",
                "title": "Keep printer awake",
                "state": "running",
                "progress": 0,
                "message": "Checking printer availability",
                "frames_sent": 0,
                "created_at": now(),
                "maintenance": True,
            }
            self.jobs.active = active
            self.jobs.cancel.clear()
        status: dict[str, Any] = {"checked_at": now(), "available": False}
        try:
            with open_p2(target["address"], self.output) as session:
                status.update(session.info(), available=True)
        except Exception as error:
            status["error"] = f"{type(error).__name__}: {error}"
            LOGGER.warning("P2 keepalive unavailable: %s", status["error"])
        finally:
            with self.jobs.lock:
                self.jobs.keepalive_status = status
                save_json(self.output / "status.json", status)
                self.jobs.active = None
        return True

    def run(self) -> None:
        while not self.stopped.is_set():
            self.run_once()
            self.stopped.wait(self.seconds)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stopped.set()
        self.thread.join(timeout=5)
