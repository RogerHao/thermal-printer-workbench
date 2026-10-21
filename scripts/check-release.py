#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Audit tracked text, local Markdown links and selected privacy hazards."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "personal home path": re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+/"),
    "credential marker": re.compile(r"(?:ghp_|github_pat_|sk-proj-)[A-Za-z0-9_-]{20,}"),
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "research conversation": re.compile(
        r"https://(?:grok\.com|chatgpt\.com)/(?:c|share)/[\w-]+"
    ),
    "unique printer suffix": re.compile(r"Poooli_L2-(?!TEST|XXXX)[0-9A-Fa-f]{4}\b"),
}
FORBIDDEN_ROOTS = {".local", ".tools", ".venv", "captures", "apks", "node_modules"}
FORBIDDEN_SUFFIXES = {
    ".apk",
    ".xapk",
    ".heic",
    ".pcap",
    ".pcapng",
    ".btsnoop",
    ".dylib",
    ".so",
}
LINK = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def problems(path: Path, text: str) -> list[str]:
    result = []
    for label, pattern in PATTERNS.items():
        if pattern.search(text):
            result.append(f"{path}: {label}")
    if "LICENSES" not in path.parts and re.search(r"[\u3400-\u9fff]", text):
        result.append(f"{path}: non-English CJK text outside upstream notices")
    if path.suffix == ".md":
        for match in LINK.finditer(text):
            target = match.group(1).split("#", 1)[0]
            if not target or "://" in target or target.startswith("mailto:"):
                continue
            resolved = (ROOT / path.parent / target).resolve()
            if not resolved.is_relative_to(ROOT) or not resolved.exists():
                result.append(f"{path}: missing or external local link: {target}")
    return result


def main() -> int:
    names = (
        subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        .decode()
        .split("\0")
    )
    errors = []
    for name in filter(None, names):
        path = Path(name)
        if (
            path.parts[0] in FORBIDDEN_ROOTS
            or path.suffix.lower() in FORBIDDEN_SUFFIXES
        ):
            errors.append(
                f"{path}: private data or binary dependency must not be tracked"
            )
            continue
        try:
            text = (ROOT / path).read_text(encoding="utf-8")
        except UnicodeError:
            continue
        errors.extend(problems(path, text))
    for error in errors:
        print(error)
    print(
        f"Tracked-file audit: {len(errors)} issue(s). "
        "Review media and commit metadata separately."
    )
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
