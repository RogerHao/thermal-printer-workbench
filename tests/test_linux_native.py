# SPDX-License-Identifier: GPL-3.0-or-later
"""Native descriptor handoff and socket creation; never connect to a printer."""

from __future__ import annotations

import os
import socket
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/linux"))
import native  # noqa: E402


def test_descriptor_handoff_does_not_require_bluetooth_python(tmp_path: Path) -> None:
    # Keep the peer alive and retain the sender descriptor until the receiver
    # acknowledges handoff. Darwin requires this synchronization; see CPython's
    # multiprocessing.reduction.sendfds/recvfds implementation.
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(5)
        helper = tmp_path / "handoff.py"
        helper.write_text(
            "import socket, sys\n"
            "with socket.socket(fileno=int(sys.argv[1])) as control:\n"
            f"    with socket.create_connection({server.getsockname()!r}) as peer:\n"
            "        socket.send_fds(control, [b'R'], [peer.fileno()])\n"
            "        assert control.recv(1) == b'A'\n"
        )

        def echo() -> None:
            connection, _ = server.accept()
            with connection:
                connection.settimeout(5)
                while data := connection.recv(32):
                    connection.sendall(data)

        peer = threading.Thread(target=echo, daemon=True)
        peer.start()
        try:
            with native.receive_socket([sys.executable, str(helper)]) as link:
                assert not link.getblocking()
                link.settimeout(3)
                link.sendall(b"synthetic")
                received = bytearray()
                while len(received) < len(b"synthetic"):
                    data = link.recv(32)
                    assert data
                    received.extend(data)
                assert received == b"synthetic"
        finally:
            peer.join(timeout=6)
        assert not peer.is_alive()


def test_native_failure_is_not_retried(tmp_path: Path) -> None:
    marker = tmp_path / "attempts"
    helper = tmp_path / "failed.py"
    helper.write_text(
        "import pathlib, sys\n"
        f"with pathlib.Path({str(marker)!r}).open('a') as output:\n"
        "    output.write('attempt\\n')\n"
        "sys.exit(1)\n"
    )
    with pytest.raises(ConnectionError, match="no retry"):
        native.receive_socket([sys.executable, str(helper)])
    assert marker.read_text() == "attempt\n"


@pytest.mark.skipif(
    os.environ.get("REQUIRE_NATIVE_RFCOMM") != "1",
    reason="requires separately compiled Linux RFCOMM helper",
)
def test_compiled_native_handoff_and_unconnected_rfcomm_probe() -> None:
    assert native.HELPER.is_file()
    with native.receive_socket([str(native.HELPER), "--self-test"]) as link:
        assert link.recv(32) == b"synthetic"
    # Neither creating nor adopting an unconnected socket talks to a target.
    # This catches managed CPython builds without AF_BLUETOOTH support.
    with native.receive_socket([str(native.HELPER), "--probe"]) as link:
        assert link.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) == socket.SOCK_STREAM
