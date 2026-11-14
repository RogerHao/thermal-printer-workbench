# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline Linux adapter checks. These tests must never access a Bluetooth radio."""

from __future__ import annotations

import io
import json
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/linux"))

import bluez  # noqa: E402
import bridge  # noqa: E402
import scan  # noqa: E402

from thermal_printer.transport import Transport  # noqa: E402

TARGET = "12:34:56:78:9A:BC"


def test_controller_selection_and_remote_name_not_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("WORKBENCH_BLUEZ_ADAPTER", raising=False)
    monkeypatch.setattr(bluez, "object_paths", lambda: ["/org/bluez/hci3"])
    calls = []

    def prop(path: str, interface: str, name: str) -> object:
        calls.append((path, interface, name))
        return {"Powered": True, "Address": TARGET, "Name": "Paperang_P2"}[name]

    monkeypatch.setattr(bluez, "property_value", prop)
    assert bluez.controller() == ("/org/bluez/hci3", TARGET)
    assert bluez.observed_name("/org/bluez/hci3", TARGET) == "Paperang_P2"
    assert calls[-1] == ("/org/bluez/hci3/dev_12_34_56_78_9A_BC", "Device", "Name")
    monkeypatch.setattr(
        bluez, "object_paths", lambda: ["/org/bluez/hci0", "/org/bluez/hci3"]
    )
    with pytest.raises(ValueError, match="exactly one"):
        bluez.controller()
    monkeypatch.setenv("WORKBENCH_BLUEZ_ADAPTER", "hci3")
    assert bluez.controller()[0] == "/org/bluez/hci3"
    monkeypatch.setenv("WORKBENCH_BLUEZ_ADAPTER", "hci3; power on")
    with pytest.raises(ValueError, match="hci index"):
        bluez.controller()


def test_cached_name_and_power_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WORKBENCH_BLUEZ_ADAPTER", raising=False)
    monkeypatch.setattr(bluez, "object_paths", lambda: ["/org/bluez/hci0"])
    monkeypatch.setattr(bluez, "property_value", lambda *args: False)
    with pytest.raises(ConnectionError, match="adapter is off"):
        bluez.controller()
    with pytest.raises(ValueError, match="observed remote name"):
        bluez.observed_name("/org/bluez/hci0", TARGET)
    for name in ("Paperang_P2S", "Poooli_L2 Pro-TEST", "HPRT-L2"):
        with pytest.raises(ValueError):
            bridge.supported(name)
    bridge.supported("Paperang_P2")
    bridge.supported("Poooli_L2-TEST")


def test_same_host_lock_releases_after_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    with bluez.own_target(TARGET):
        with pytest.raises(ConnectionError, match="already owns"):
            with bluez.own_target(TARGET):
                pytest.fail("second owner acquired the same printer")
        with bluez.own_target("12:34:56:78:9A:BD"):
            pass
    with bluez.own_target(TARGET):
        pass


def test_property_uses_bounded_system_bus_call(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, '{"type":"s","data":"name"}')

    monkeypatch.setattr(bluez.subprocess, "run", run)
    assert bluez.property_value("/object", "Device", "Name") == "name"
    assert calls[0][0][-3:] == ["/object", "org.bluez.Device1", "Name"]
    assert calls[0][1]["timeout"] == 5


def test_expired_bluez_object_refreshes_only_selected_target_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    def expired(*args: Any) -> str:
        raise ConnectionError("BlueZ Device.Name unavailable")

    def discover(seconds: float, *, target: str) -> list[dict[str, str]]:
        calls.append((seconds, target))
        return [{"address": target, "name": "Paperang_P2"}]

    monkeypatch.setattr(bridge, "observed_name", expired)
    monkeypatch.setattr(scan, "discover", discover)
    assert bridge.resolve_name("/org/bluez/hci3", TARGET) == "Paperang_P2"
    assert calls == [(8, TARGET)]


def test_missing_target_cannot_use_another_printers_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def expired(*args: Any) -> str:
        raise ConnectionError("expired")

    monkeypatch.setattr(bridge, "observed_name", expired)
    monkeypatch.setattr(
        scan,
        "discover",
        lambda *a, **k: [{"address": "12:34:56:78:9A:BD", "name": "Paperang_P2"}],
    )
    with pytest.raises(ValueError, match="not rediscovered"):
        bridge.resolve_name("/org/bluez/hci3", TARGET)


def test_cached_name_does_not_start_inquiry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge, "observed_name", lambda *a: "Paperang_P2")
    monkeypatch.setattr(
        scan, "discover", lambda *a, **k: pytest.fail("unexpected inquiry")
    )
    assert bridge.resolve_name("/org/bluez/hci3", TARGET) == "Paperang_P2"


@pytest.mark.parametrize(
    "value",
    [
        [],
        {},
        {"op": "write", "id": True, "hex": "00"},
        {"op": "write", "id": 1, "hex": "0"},
        {"op": "write", "id": 1, "hex": "00 00"},
        {"op": "write", "id": 1, "hex": "00" * (bridge.MAX_WRITE + 1)},
    ],
)
def test_invalid_command_never_sends(value: object) -> None:
    class NoWrites:
        def send(self, _: bytes) -> int:
            pytest.fail("invalid input reached the socket")

    with pytest.raises(ValueError):
        bridge.command(json.dumps(value).encode(), NoWrites(), lambda _: None)


def test_partial_write_failure_never_acknowledges_or_replays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []
    events = []

    class PartialSocket:
        def send(self, payload: bytes) -> int:
            calls.append(payload)
            if len(calls) == 1:
                return 2
            raise ConnectionResetError("injected disconnect")

    monkeypatch.setattr(bridge.select, "select", lambda r, w, e, t: ([], w, []))
    with pytest.raises(ConnectionResetError):
        bridge.send_frame(PartialSocket(), b"abcdef", 9, events.append)
    assert calls == [b"abcdef", b"cdef"]
    assert events == [{"event": "write_failed", "id": 9, "bytes_sent": 2}]


def test_successful_partial_writes_ack_only_after_full_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = []
    sent = bytearray()

    class PartialSocket:
        def send(self, payload: bytes) -> int:
            assert events == []
            sent.extend(payload[:2])
            return min(2, len(payload))

    monkeypatch.setattr(bridge.select, "select", lambda r, w, e, t: ([], w, []))
    bridge.send_frame(PartialSocket(), b"abcdef", 4, events.append)
    assert sent == b"abcdef"
    assert events == [{"event": "tx", "id": 4, "bytes": 6}]


def test_write_deadline_has_no_tx_or_reconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge.select, "select", lambda *args: ([], [], []))
    events = []
    with pytest.raises(TimeoutError):
        bridge.send_frame(object(), b"abc", 8, events.append)
    assert events == [{"event": "write_failed", "id": 8, "bytes_sent": 0}]


def test_real_jsonl_transport_over_synthetic_socket(tmp_path: Path) -> None:
    # Exercise the actual relay in a child process and the unmodified Transport,
    # substituting a Unix stream for the unavailable physical RFCOMM peer.
    # macOS pytest roots can exceed the Unix-domain address length limit.
    temporary = tempfile.TemporaryDirectory(prefix="rfcomm-", dir="/tmp")
    path = Path(temporary.name) / "peer.sock"
    helper = tmp_path / "helper"
    helper.write_text(
        f"#!{sys.executable}\n"
        "import socket, sys\n"
        f"sys.path.insert(0, {str(ROOT / 'src/linux')!r})\n"
        "from bridge import relay, emit\n"
        "with socket.socket(socket.AF_UNIX) as link:\n"
        f"    link.connect({str(path)!r})\n"
        "    link.setblocking(False)\n"
        "    emit({'event':'ready','name':'Paperang_P2'})\n"
        "    relay(link)\n"
    )
    helper.chmod(0o755)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        server.listen(1)
        received = bytearray()

        def peer() -> None:
            conn, _ = server.accept()
            with conn:
                while data := conn.recv(4096):
                    received.extend(data)
                    conn.sendall(data)

        worker = threading.Thread(target=peer, daemon=True)
        worker.start()
        with (tmp_path / "errors").open("w") as errors:
            link = Transport(helper, TARGET, io.StringIO(), errors, 1)
            try:
                assert link.connect() == "Paperang_P2"
                payload = bytes(range(256)) * 16
                link.send(payload)
                while len(link.rx) < len(payload):
                    link.event(3)
                assert bytes(link.rx) == payload
                assert received == payload
            finally:
                link.close()
        worker.join(timeout=3)
        assert not worker.is_alive()
    temporary.cleanup()


def test_scanner_filters_cached_unsupported_names_and_releases_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    process_calls = []

    class Inquiry:
        returncode = None
        stdin = io.StringIO()

        def __enter__(self) -> Inquiry:
            return self

        def __exit__(self, *args: Any) -> None:
            pass

        def wait(self, timeout: float) -> None:
            process_calls.append(timeout)
            if len(process_calls) == 1:
                raise subprocess.TimeoutExpired("bluetoothctl", timeout)
            self.returncode = 0

        def poll(self) -> int | None:
            return self.returncode

    inquiry = Inquiry()
    monkeypatch.setattr(scan, "controller", lambda: ("/org/bluez/hci3", TARGET))

    def popen(*args: Any, **kwargs: Any) -> Inquiry:
        kwargs["stdout"].write("Discovery started\n")
        return inquiry

    monkeypatch.setattr(scan.subprocess, "Popen", popen)
    monkeypatch.setattr(
        scan,
        "object_paths",
        lambda: ["/org/bluez/hci3/dev_12_34_56_78_9A_BC", "/org/bluez/hci0"],
    )
    monkeypatch.setattr(scan, "observed_name", lambda *a: "Paperang_P2")
    assert scan.discover(0.01) == [
        {"event": "classic_found", "address": TARGET, "name": "Paperang_P2"}
    ]
    assert inquiry.stdin.getvalue() == f"select {TARGET}\nscan bredr\nscan off\nquit\n"
    assert inquiry.returncode == 0


def test_scanner_terminates_client_on_interruption(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class InterruptedInquiry:
        returncode = None
        stdin = io.StringIO()
        terminated = False

        def __enter__(self) -> InterruptedInquiry:
            return self

        def __exit__(self, *args: Any) -> None:
            pass

        def wait(self, timeout: float) -> None:
            if not self.terminated:
                raise KeyboardInterrupt
            self.returncode = -15

        def poll(self) -> int | None:
            return self.returncode

        def terminate(self) -> None:
            self.terminated = True

    process = InterruptedInquiry()
    monkeypatch.setattr(scan, "controller", lambda: ("/org/bluez/hci3", TARGET))
    monkeypatch.setattr(scan.subprocess, "Popen", lambda *a, **k: process)
    with pytest.raises(KeyboardInterrupt):
        scan.discover()
    assert process.terminated and process.returncode == -15
