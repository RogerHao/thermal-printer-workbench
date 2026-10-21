#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Publisher integration seam: prepare, inspect, then submit an existing preview.

Uses only Python 3.10+ standard library so the telephone runtime can remain in
its own interpreter. No content template, device selection or automatic retry.
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

MAX_UPLOAD = 20 * 1024 * 1024
BASE = "http://127.0.0.1:8767"


def call(
    path: str, data: bytes | None = None, content_type: str = "application/json"
) -> dict[str, Any]:
    request = Request(
        BASE + path,
        data=data,
        headers={"X-P2-Client": "local", "Content-Type": content_type},
    )
    # Never retry an uncertain physical submission. Reconcile with the SAME
    # request ID; the workbench's persisted receipt prevents a second write.
    with urlopen(request, timeout=15) as response:
        result: Any = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("Invalid workbench response")
    return result


def prepare(path: Path, model: str, enhance: bool) -> dict[str, Any]:
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_UPLOAD:
        raise ValueError("Image must exist and be at most 20 MB")
    boundary = uuid.uuid4().hex
    options = json.dumps(
        {"model": model, "scale": "native", "mode": "threshold", "enhance": enhance}
    )
    data = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="options"\r\n\r\n'
            f"{options}\r\n--{boundary}\r\nContent-Disposition: form-data; "
            'name="file"; filename="receipt.png"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode()
        + path.read_bytes()
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return call("/api/preview/image", data, f"multipart/form-data; boundary={boundary}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("state")
    preview = commands.add_parser("prepare")
    preview.add_argument("image", type=Path)
    preview.add_argument("--model", choices=("p2", "l2"), required=True)
    preview.add_argument("--no-enhance", action="store_true")
    submit = commands.add_parser("submit")
    submit.add_argument("--request-id", type=uuid.UUID, required=True)
    submit.add_argument("--preview-id", type=uuid.UUID, required=True)
    submit.add_argument("--model", choices=("p2", "l2"), required=True)
    submit.add_argument("--address", required=True)
    args = parser.parse_args()
    try:
        if args.command == "state":
            result = call("/api/state")
        elif args.command == "prepare":
            result = prepare(args.image, args.model, not args.no_enhance)
        else:
            result = call(
                "/api/jobs",
                json.dumps(
                    {
                        "kind": "print",
                        "request_id": str(args.request_id),
                        "preview_id": str(args.preview_id),
                        "model": args.model,
                        "address": args.address,
                        "density": 95,
                    }
                ).encode(),
            )
        print(json.dumps(result))
        return 0
    except (OSError, ValueError, URLError) as error:
        print(json.dumps({"error": type(error).__name__, "message": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
