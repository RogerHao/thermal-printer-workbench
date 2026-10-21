# Jetson software validation — 2026-10-21

Base: `7994d55f822000f226b98b15dfe7da465301122c`.
Validated code: `400d53a9e6f9941b8453abf05d62153bbc5d8c1e`.
Source tree: `237d9ad8f88948a0ee6a669b795537e34cddf5fe`.
Later documentation and test-fixture commits leave the production adapter code
unchanged.

The target and dependency observations are recorded in [jetson.md](jetson.md).
No printer was within reach. There was no scan, pairing, device connection,
protocol handshake, feed or physical print.

## Automated checks

| Environment                            | Command                                                           | Result                                                                                                         |
| -------------------------------------- | ----------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| macOS, project Python 3.13.11          | `scripts/check`                                                   | 57 passed, one Linux native test skipped; mypy, Ruff, Black, JS syntax, Prettier and tracked-file audit passed |
| macOS                                  | `uv run --frozen mypy src/linux scripts/jetson/receipt-client.py` | Passed, strict typing                                                                                          |
| Jetson aarch64, managed Python 3.13.11 | `scripts/jetson/check` with private header paths                  | 58 passed, no skips; both C helpers built with warnings as errors; all type/style/JS/privacy gates passed      |

Both complete suites required the compiled LZO encoder. The Jetson suite also
required the compiled native helper. Its offline checks covered Unix descriptor
handoff and creation/adoption of an **unconnected** RFCOMM socket under managed
Python, without depending on Python's missing Bluetooth address support. These
are kernel/interpreter checks, not a Bluetooth link test.

One upstream Starlette/httpx deprecation warning remains in the existing frozen
dependency set. No dependency, lockfile or CI changes were made.

The GitHub macOS runner exposed a descriptor sender-close race. Handoff now
requires an explicit receiver acknowledgement before the helper closes its copy,
following the [CPython multiprocessing implementation](https://github.com/python/cpython/blob/3.13/Lib/multiprocessing/reduction.py).
The synthetic fixture also keeps a loopback peer alive through send/receive.
No CI configuration was changed.

The receipt client was exercised against the actual ASGI API with synthetic
printer sessions: preparing did not print, submitted bytes matched the saved
preview, a repeated UUID did not print twice, and restarting the job owner then
reconciling the same UUID still produced exactly one synthetic write. A simulated
uncertain HTTP response was attempted once. Existing tests also cover interrupted
jobs, cancellation and protocol-specific final feed behavior.

## Target loopback smoke check

A foreground server was started temporarily with a new ignored data directory.
The socket listener was observed at `127.0.0.1:8767`; it was stopped in cleanup.
No persistent service was added or activated.

| Check                                    | Observed result                                                                          |
| ---------------------------------------- | ---------------------------------------------------------------------------------------- |
| Managed Python + native descriptor probe | Linux socket family 31, stream type 1; created, handed off and closed without connecting |
| Fresh `/api/state`                       | No target, active job or history                                                         |
| P2 English/CJK serif text preview        | One-bit PNG, 576 × 104                                                                   |
| L2 English/CJK serif text preview        | One-bit PNG, 640 × 104                                                                   |
| Publisher client, synthetic L2 image     | Prepared a 640 × 64 preview with existing light enhancement                              |
| Final `/api/state`                       | No target or device jobs created                                                         |
| Cleanup                                  | Foreground server stopped                                                                |

The ordinary newspaper CUPS path and running telephone/Publisher code were not
modified. This milestone provides the opt-in receipt client seam, not a call-event
trigger or receipt design. The original release-preparation checkout was not
edited. Device addresses, controller identifiers, hostnames, user paths, local
logs and original media are excluded from this record and Git.

## Open acceptance

Transport over a real Bluetooth link and physical paper output remain entirely
unaccepted on Linux for both P2 and standard L2. Use the coordinated checklist in
[jetson.md](jetson.md#acceptance-record-and-remaining-gates). In particular, L2
status must continue to mean sent/inspect paper, never confirmed print completion.

Review this as a draft platform port. Do not merge, install a persistent service
or enable automatic telephone receipts until the relevant review and hardware
gates have passed.
