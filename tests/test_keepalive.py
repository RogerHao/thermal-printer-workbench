# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, cast

import pytest

from thermal_printer import keepalive as module
from thermal_printer.devices import Devices
from thermal_printer.jobs import Jobs
from thermal_printer.keepalive import Keepalive
from thermal_printer.p2 import P2Session
from thermal_printer.p2_power import apply_auto_off
from thermal_printer.protocol import paperang_replies


class Session:
    protocol = 2

    def __init__(self, replies: list[bytes]):
        self.replies = replies
        self.frames: list[bytes] = []
        self.link = self

    def exchange(self, command: int, expected: int) -> bytes:
        assert (command, expected) == (0x1F, 0x20)
        return self.replies.pop(0)

    def send(self, frame: bytes) -> None:
        self.frames.append(frame)

    def receive(self, seconds: float) -> None:
        pass


def test_never_auto_off_is_read_back_and_already_set_is_not_rewritten() -> None:
    session = Session([b"\x2c\x01", b"\0\0"])
    assert apply_auto_off(cast(P2Session, session), 0) == 0
    frame = paperang_replies(bytearray(session.frames[0]))[0]
    assert frame.command == 0x1E and frame.payload == b"\0\0" and frame.crc_ok
    already_set = Session([b"\0\0"])
    assert apply_auto_off(cast(P2Session, already_set), 0) == 0
    assert already_set.frames == []


def test_auto_off_unconfirmed_and_malformed_replies_stop() -> None:
    for replies in ([b"\x2c\x01", b"\x2c\x01"], [b"\0"]):
        with pytest.raises(ValueError):
            apply_auto_off(cast(P2Session, Session(replies)), 0)
    with pytest.raises(ValueError):
        apply_auto_off(cast(P2Session, Session([])), -1)


def test_keepalive_shares_job_reservation_and_never_feeds_or_prints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = Jobs(tmp_path / "jobs")
    devices = Devices(tmp_path)
    devices.register({"name": "Paperang_P2", "address": "synthetic-target"})
    opened = []

    class StatusSession:
        def info(self) -> dict[str, Any]:
            assert jobs.active and jobs.active["maintenance"] is True
            with pytest.raises(ValueError, match="processing"):
                jobs.submit("11111111-1111-4111-8111-111111111111", "check", "target")
            return {"idle": True, "auto_off_seconds": 0}

    @contextmanager
    def open_session(address: str, output: Path) -> Iterator[StatusSession]:
        opened.append(address)
        yield StatusSession()

    monkeypatch.setattr(module, "open_p2", open_session)
    maintenance = Keepalive(jobs, devices, 30)
    assert maintenance.run_once()
    assert opened == ["synthetic-target"]
    assert jobs.active is None and jobs.history == []
    assert jobs.keepalive_status["auto_off_seconds"] == 0
    assert jobs.keepalive_status["available"] is True
    assert (tmp_path / "keepalive/status.json").exists()
    jobs.active = {"id": "physical-print"}
    assert not maintenance.run_once()
    assert len(opened) == 1
    jobs.active = None
    jobs.shutdown()


def test_keepalive_connection_failure_releases_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = Jobs(tmp_path / "jobs")
    devices = Devices(tmp_path)
    devices.register({"name": "Paperang_P2", "address": "synthetic-target"})

    @contextmanager
    def unavailable(address: str, output: Path) -> Iterator[Any]:
        raise ConnectionError("printer powered off")
        yield  # pragma: no cover

    monkeypatch.setattr(module, "open_p2", unavailable)
    assert Keepalive(jobs, devices, 30).run_once()
    assert jobs.active is None
    assert jobs.keepalive_status["available"] is False
    jobs.shutdown()
