# SPDX-License-Identifier: GPL-3.0-or-later
"""Receive native socket descriptors even when Python lacks Bluetooth support."""

from __future__ import annotations

import os
import socket
import subprocess
from pathlib import Path

HELPER = Path(__file__).resolve().parents[2] / ".local/bin/rfcomm-connect"
CONNECT_SECONDS = 23


def receive_socket(command: list[str]) -> socket.socket:
    descriptors: list[int] = []
    receiver, sender = socket.socketpair()
    with receiver, sender:
        receiver.settimeout(CONNECT_SECONDS)
        with subprocess.Popen(
            [*command, str(sender.fileno())],
            pass_fds=(sender.fileno(),),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        ) as process:
            sender.close()
            try:
                data, descriptors, flags, _ = socket.recv_fds(receiver, 1, 2)
                valid = (
                    data == b"R"
                    and len(descriptors) == 1
                    and not flags & (socket.MSG_CTRUNC | socket.MSG_TRUNC)
                )
                if valid:
                    # The sender must retain its descriptor until receipt is
                    # acknowledged, as in CPython multiprocessing.reduction.
                    receiver.sendall(b"A")
                process.wait(timeout=2)
                if process.returncode != 0 or not valid:
                    assert process.stderr is not None
                    detail = process.stderr.read(512).decode(errors="replace").strip()
                    raise ConnectionError(
                        f"Native RFCOMM handoff failed; no retry. {detail}"
                    )
                link = socket.socket(fileno=descriptors[0])
                descriptors.clear()  # Ownership has moved into the socket object.
                try:
                    link.setblocking(False)
                except OSError:
                    link.close()
                    raise
                return link
            finally:
                for descriptor in descriptors:
                    os.close(descriptor)
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


def connect_socket(local: str, target: str, channel: int) -> socket.socket:
    return receive_socket([str(HELPER), local, target, str(channel)])
