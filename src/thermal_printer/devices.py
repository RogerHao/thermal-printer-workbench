# SPDX-License-Identifier: GPL-3.0-or-later
"""Verified profiles and local device selection."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from .protocol import identify

Model = Literal["p2", "l2"]
PROFILES: dict[str, dict[str, Any]] = {
    "p2": {"label": "Paperang P2", "width": 576, "density": 95, "enhance": False},
    "l2": {"label": "Poooli L2", "width": 640, "density": 95, "enhance": True},
}


def model_for(name: str) -> Model:
    if name == "Paperang_P2":
        return "p2"
    if identify(name).branch == "PoooliL2":
        return "l2"
    raise ValueError("Only Paperang_P2 and standard Poooli_L2 models are supported")


class Devices:
    def __init__(self, root: Path):
        self.path = root / "devices.json"
        self.model: Model = "p2"
        self.targets: dict[str, dict[str, str]] = {}
        if self.path.exists():
            data = json.loads(self.path.read_text())
            self.model = data["model"]
            self.targets = data["targets"]
        elif (root / "device.json").exists():
            target = json.loads((root / "device.json").read_text())
            self.targets[model_for(target["name"])] = target

    def save(self) -> None:
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.snapshot(), ensure_ascii=False, indent=2))
        temp.replace(self.path)

    def target(self) -> dict[str, str]:
        return dict(self.targets.get(self.model, {}))

    def snapshot(self) -> dict[str, Any]:
        return {"model": self.model, "targets": self.targets, "target": self.target()}

    def select(self, model: Model) -> None:
        self.model = model
        self.save()

    def register(self, target: dict[str, str]) -> None:
        self.model = model_for(target["name"])
        self.targets[self.model] = target
        self.save()
