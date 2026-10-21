# SPDX-License-Identifier: GPL-3.0-or-later
"""BlueZ metadata through the system bus; never pair or connect implicitly."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

ADDRESS = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")
ADAPTER = re.compile(r"hci[0-9]+")


def address(value: str) -> str:
    normalized = value.replace("-", ":").upper()
    if not ADDRESS.fullmatch(normalized):
        raise ValueError("Invalid Bluetooth address")
    return normalized


def property_value(path: str, interface: str, name: str) -> object:
    result = subprocess.run(
        [
            "busctl",
            "--system",
            "--json=short",
            "get-property",
            "org.bluez",
            path,
            f"org.bluez.{interface}1",
            name,
        ],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if result.returncode:
        raise ConnectionError(f"BlueZ {interface}.{name} unavailable")
    data = json.loads(result.stdout)
    if not isinstance(data, dict) or "data" not in data:
        raise ValueError("Invalid busctl property response")
    return data["data"]


def object_paths() -> list[str]:
    result = subprocess.run(
        ["busctl", "--system", "--list", "tree", "org.bluez"],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    return result.stdout.splitlines()


def controller() -> tuple[str, str]:
    paths = object_paths()
    configured = os.environ.get("WORKBENCH_BLUEZ_ADAPTER")
    if configured and not ADAPTER.fullmatch(configured):
        raise ValueError("WORKBENCH_BLUEZ_ADAPTER must be an hci index")
    adapters = [p for p in paths if re.fullmatch(r"/org/bluez/hci[0-9]+", p)]
    if configured:
        adapters = [p for p in adapters if p == f"/org/bluez/{configured}"]
    if len(adapters) != 1:
        raise ValueError("Select exactly one adapter with WORKBENCH_BLUEZ_ADAPTER")
    path = adapters[0]
    if property_value(path, "Adapter", "Powered") is not True:
        raise ConnectionError("Bluetooth adapter is off; enable it explicitly")
    return path, address(str(property_value(path, "Adapter", "Address")))


def observed_name(adapter_path: str, target: str) -> str:
    path = f"{adapter_path}/dev_{address(target).replace(':', '_')}"
    # Name is read-only remote metadata. Alias is locally editable and unsafe
    # for selecting a protocol branch.
    value = property_value(path, "Device", "Name")
    if not isinstance(value, str) or not value:
        raise ValueError("No observed remote name; scan during an exclusive window")
    return value


@contextmanager
def own_target(target: str) -> Iterator[None]:
    # A host/user-wide lock also covers separate clones. It cannot arbitrate
    # another host or a vendor application, so human radio ownership is required.
    base = Path(os.environ.get("XDG_RUNTIME_DIR", tempfile.gettempdir()))
    root = base / f"thermal-printer-{os.getuid()}"
    root.mkdir(mode=0o700, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid():
        raise ValueError("Unsafe printer lock directory")
    digest = hashlib.sha256(address(target).encode()).hexdigest()
    fd = os.open(root / digest, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ConnectionError(
                "This user already owns the printer on this host"
            ) from error
        yield
