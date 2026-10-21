# Architecture and extension boundaries

The repository separates rendering, protocol bytes and transport so platform
ports can reuse the validated printer logic.

| Module                                   | Responsibility                                                                   |
| ---------------------------------------- | -------------------------------------------------------------------------------- |
| `web/`                                   | English browser UI; no build step or cloud dependencies                          |
| `render.py`, `fonts.py`, `l2_quality.py` | Text layout, image conversion, font lookup and optional light stroke enhancement |
| `web.py`, `devices.py`                   | Loopback API, profile selection, target-bound requests and previews              |
| `jobs.py`                                | Single active job, frozen image, cancellation, persisted request ID and history  |
| `protocol.py`, `p2.py`, `l2.py`          | Raster packing, framing, handshake, queries and model-specific sequencing        |
| `transport.py`                           | Bounded JSONL subprocess I/O and write completion tracking                       |
| `src/macos/`                             | Native discovery/RFCOMM bridge and LZO helper                                    |

## Transport contract

The bridge is started with a device address and optional `--channel`. It emits
one JSON object per line: `ready` (including the observed device name), `rx`
(hex bytes), `tx` (the matching write ID), `error` or connection lifecycle events.
Python writes `{"op":"write","id":1,"hex":"..."}` and waits for the matching
`tx` event. `{"op":"close"}` closes the owned connection. Refer to
`transport.py` and `BluetoothBridge.swift` for the exact current fields.

`Transport` provides `connect`, `send`, `collect`, `close` and an RX byte buffer.
A Linux port may implement the same behavior behind a separate adapter. Native
write completion is transport evidence, not physical print completion. Do not
add automatic replay of partially written packets or jobs.

The current web scanner consumes the native scanner's JSONL `name` and `address`
events. BLE observations do not imply BLE printing support. Standard L2 and P2
printing use Classic RFCOMM channel 1 after model/name checks.

## Safety invariants

1. Preview metadata binds the image to the printer profile and width.
2. Requests include the selected model/address; stale selections are rejected.
3. The job copies the preview before sending; subsequent editing cannot alter it.
4. One process owns each data directory, and one job is active at a time.
5. A persisted request ID returns the existing receipt instead of resending.
6. Restart marks unfinished jobs interrupted and never replays them.
7. Physical acceptance and transport status are separate evidence layers.

These are local safeguards, not cross-host device arbitration or authentication.
The API binds to `127.0.0.1`, checks Host/Origin and a local client header. Do not
expose it directly on a LAN or public network.
