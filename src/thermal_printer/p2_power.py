# SPDX-License-Identifier: GPL-3.0-or-later
"""P2 automatic power-off policy, verified against the vendor's protocol-02 app."""

from __future__ import annotations

import struct
from typing import TYPE_CHECKING

from .protocol import paperang_frame

if TYPE_CHECKING:
    from .p2 import P2Session


def read_auto_off(session: P2Session) -> int:
    reply = session.exchange(0x1F, 0x20)
    if len(reply) != 2:
        raise ValueError("Invalid P2 automatic power-off reply")
    return int.from_bytes(reply, "little")


def apply_auto_off(session: P2Session, seconds: int) -> int:
    # Vendor BaseDeviceInfo.getDevPowerDownTimeStr maps zero to "Never".
    if not 0 <= seconds <= 65535:
        raise ValueError("P2 automatic power-off must be 0-65535 seconds")
    current = read_auto_off(session)
    if current != seconds:
        session.link.send(
            paperang_frame(0x1E, struct.pack("<H", seconds), protocol=session.protocol)
        )
        session.receive(0.1)
        current = read_auto_off(session)
    if current != seconds:
        raise ValueError("P2 did not confirm the automatic power-off setting")
    return current
