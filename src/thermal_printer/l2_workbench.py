# SPDX-License-Identifier: GPL-3.0-or-later
"""L2 web adapter; status replies are not a print-completion acknowledgement."""

from __future__ import annotations

import fcntl
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Event
from typing import Callable, Iterator

from .l2 import POST_PRINT_STATUS_TIMEOUT, QUERY_TIMEOUT, L2Session
from .p2 import PrintCancelled
from .transport import Transport

ROOT = Path(__file__).resolve().parents[2]


class L2Printer:
    def __init__(self, session: L2Session):
        self.session = session

    @property
    def frames_sent(self) -> int:
        return self.session.frames_sent

    def info(self) -> dict[str, object]:
        status = self.session.status()
        status.require_ready()
        return {**status.as_dict(), **self.session.information()}

    def feed(
        self,
        distance: int = 72,
        *,
        status_timeout: float = QUERY_TIMEOUT,
        check_cancel: Callable[[], None] | None = None,
    ) -> None:
        self.session.feed(
            distance, status_timeout=status_timeout, check_cancel=check_cancel
        )
        self.session.status(
            timeout=status_timeout, check_cancel=check_cancel
        ).require_ready()

    def print_raster(
        self,
        raster: bytes,
        density: int,
        cancel: Event,
        progress: Callable[[int, int], None],
    ) -> None:
        def check_cancel() -> None:
            if cancel.is_set():
                raise PrintCancelled(
                    "Sending stopped; buffered content may still print"
                )

        check_cancel()
        self.session.configure(density, speed=30)
        self.session.print_raster(
            raster,
            ROOT / ".local/bin/lzo-compress",
            check_cancel=check_cancel,
            progress=progress,
        )
        check_cancel()
        self.feed(
            144,
            status_timeout=POST_PRINT_STATUS_TIMEOUT,
            check_cancel=check_cancel,
        )


@contextmanager
def open_l2(address: str, name: str, output: Path) -> Iterator[L2Printer]:
    output.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        lock = stack.enter_context((ROOT / ".local/l2-session.lock").open("a"))
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError(
                "L2 is in use by another local test; retry later"
            ) from error
        log = stack.enter_context((output / "transport.jsonl").open("w"))
        errors = stack.enter_context((output / "bridge.stderr").open("w"))
        link = Transport(ROOT / ".local/bin/bluetooth-bridge", address, log, errors, 1)
        stack.callback(link.close)
        session = L2Session(link, name)
        session.connect()
        yield L2Printer(session)
