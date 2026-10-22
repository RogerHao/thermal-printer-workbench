# Linux / Jetson adapter milestone

This branch adds an isolated Linux transport for Paperang P2 and standard
640-dot Poooli L2. It starts from
`7994d55f822000f226b98b15dfe7da465301122c`. The macOS release remains a separate
milestone. Neither printer was near the Jetson during this work; no Linux
printer discovery, connection, feed or physical print has been accepted.

## Integration boundary

The Linux build installs ignored `.local/bin/bluetooth-bridge` and
`bluetooth-scan` launchers implementing the existing subprocess JSONL contract.
The original `Transport`, web API, job owner, renderer, protocol encoders,
font resolver, quality defaults, package dependencies, lockfiles and release CI
are unchanged. The original platform-neutral LZO C source is compiled against a
separately installed system LZO library.

The bridge reads the BlueZ **Device1.Name**, never the locally editable Alias,
and rejects unsupported model branches before opening a socket. Metadata comes
from bounded `busctl` calls. Cached names do not establish current availability
or authenticate a physical device; the existing protocol handshake and
model/name checks still apply. An unknown device must first be discovered during
an exclusive test window. No pairing, trust, power, network or service settings
are changed by these adapters.

The managed Python 3.13 build on the inspected target lacks Bluetooth address
support in `_socket`, although the kernel supports RFCOMM. A small native C
helper creates, binds and connects the Linux `AF_BLUETOOTH` / `BTPROTO_RFCOMM`
socket, then passes its descriptor through a private Unix socket with
`SCM_RIGHTS`, with an explicit receiver acknowledgement before the helper closes
its descriptor copy. Python 3.13 owns subsequent byte I/O through its standard library;
no protocol/rendering code runs under the older system Python. The helper exits
after handing off the descriptor and receives a parent-death signal if its
owning bridge is killed while connecting.

The socket is bound to the selected local controller. The workbench still
requests channel 1.
Connection is attempted once, with a 20-second deadline. A write is acknowledged
only after every byte has been handed to the socket, within eight seconds.
Partial writes continue only with the unsent suffix; a failed or uncertain
write terminates the bridge without reconnecting or replaying. Kernel write
acceptance is transport evidence, not paper output.

The Linux bridge has a per-target lock shared across clones for the current
Unix user. It does not arbitrate other users, other hosts or vendor apps. The
scanner runs one bounded Classic BR/EDR inquiry owned by one `bluetoothctl`
client, then reads supported cached device names. The native launcher gives
that client a parent-death signal, including when the web API kills an overdue
scanner. It requires confirmation that
its inquiry started; cached results are not a presence check. Its D-Bus discovery
session is released when that client exits. The existing shared web API does not
surface scanner stderr/errors; inspect the standalone scanner's JSONL and exit
code when troubleshooting. Changing that shared API behavior requires review.

## Environment and build

Required: Linux with Classic Bluetooth/BlueZ, `bluetoothctl`, `busctl`, a compiler,
BlueZ development headers, LZO headers/library, uv and a managed Python 3.13.
Development checks also use
Node/npm. Do not replace the board's system Python or borrow the telephone
runtime's virtualenv. On Ubuntu, the relevant packages are `bluez`,
`libbluetooth-dev`, `liblzo2-dev`,
`fonts-noto-cjk`, `build-essential` and `fontconfig`. Review missing packages before
installing them; the scripts never run sudo or apt automatically.

Noto CJK fonts are separately installed, licensed by their package under the
SIL Open Font License; no font files are included here. The launcher supplies
`WORKBENCH_FONT_SANS` / `WORKBENCH_FONT_SERIF` defaults for Ubuntu. Override both
with legally usable installed font files if needed. The common resolver and
macOS font behavior remain unchanged.

In a dedicated clone on the target:

```sh
export PATH="$HOME/.local/bin:$PATH"
uv python install 3.13
scripts/jetson/build
scripts/jetson/check
scripts/jetson/printer-web
```

`build` creates a fresh project `.venv`, installs the frozen dependencies and
builds local helpers. It does not access Bluetooth. When development headers
are unpacked under ignored `.local/` instead of installed system-wide, supply
`LZO_CFLAGS` and `LZO_LIBS`, for example:

```sh
export LZO_CFLAGS="-I$PWD/.local/lzo/sysroot/usr/include"
export LZO_LIBS="-l:liblzo2.so.2"
export BLUEZ_CFLAGS="-I$PWD/.local/lzo/sysroot/usr/include"
scripts/jetson/build
```

The launcher uses ignored `.local/jetson-workbench` by default. Set
`WORKBENCH_DATA_DIR` explicitly for a different private directory. Permissions
for newly created service data are restricted with `umask 077`.
If exactly one controller exists, it is selected without assuming its index.
With multiple controllers, set `WORKBENCH_BLUEZ_ADAPTER=hciN` explicitly.

The web service binds only to `127.0.0.1:8767`. From the workstation, use the
already configured SSH target and forward port 8767:

```sh
ssh -N -L 8767:127.0.0.1:8767 <configured-ssh-target>
```

Open `http://127.0.0.1:8767`. A running UI and offline preview do not constitute
printer acceptance. No persistent systemd service is installed by this milestone;
stop the foreground server when the maintenance session ends.

## Publisher receipt seam

Publisher's newspaper remains on its existing CUPS path. The additive receipt
seam is `scripts/jetson/receipt-client.py`: Python 3.10+ standard library, run in
a subprocess by the telephone program without importing the workbench or sharing
its Python environment. It calls only the local port 8767 API. The workbench
owns the printer, rendering, frozen preview, durable request IDs and recovery.

The client is available for integration; the running Publisher and its call
events are unchanged. Receipt content, template design, trigger timing and the
application's receipt ledger are deferred. A rendered newspaper PDF is never
redirected into the thermal printer.

```sh
python3 scripts/jetson/receipt-client.py state
python3 scripts/jetson/receipt-client.py prepare receipt.png --model l2
# Inspect the returned /api/previews/<id> image before submitting it.
python3 scripts/jetson/receipt-client.py submit \
  --request-id <persisted-uuid> --preview-id <preview-uuid> \
  --model l2 --address <selected-device-address>
```

`prepare` never sends device bytes. It uses the existing image pipeline: native
width, thresholding, existing margins and light L2 enhancement. The returned
preview is the output contract, not the unprocessed input PNG. Use `--no-enhance`
only for already processed art when intentionally preparing a new preview.
The endpoint enforces its existing size/height limits. The target must first be
selected explicitly in the workbench; this client cannot silently change it.

Before submitting, the future Publisher caller must persist one UUID and the
preview/model/address binding for that receipt attempt. Submission returns a
job receipt, which may still be queued/running. Read `state` for progress. Exit
zero means a local API response was received; it never means that paper printed.
L2 ends at `sent` with `physical_result=not_observed`. P2 protocol completion also
does not substitute for physical inspection.

After a timeout, reconcile using **the same submission arguments and UUID**.
The API returns the saved receipt without resending, including after restart.
Never generate a new UUID as an automatic retry. Interrupted/cancelled/failed
jobs require inspection and a deliberate new attempt. The client never retries
HTTP calls or print writes. There is no automatic fallback to CUPS or another
thermal printer. The local API is not a network printer service.

## Acceptance record and remaining gates

Read-only target inspection on 2026-10-21 observed:

| Layer    | Observation                                                              | Limit                                                                 |
| -------- | ------------------------------------------------------------------------ | --------------------------------------------------------------------- |
| Board    | Jetson Orin Nano Engineering Reference Developer Kit Super; aarch64      | Not the original Jetson Nano                                          |
| OS       | Ubuntu 22.04.5 LTS; kernel 5.15.148-tegra                                | Applies to this inspected target                                      |
| Python   | System 3.10.12; managed 3.13.11 installed separately                     | System interpreter unchanged                                          |
| BlueZ    | 5.64; controller powered with BR/EDR and LE support                      | No inquiry/pair/connect performed                                     |
| RFCOMM   | Native helper handed an unconnected RFCOMM socket to managed Python 3.13 | No device connection; managed Python lacks Bluetooth address support  |
| LZO/font | Runtime LZO present; Noto CJK fonts installed                            | LZO and BlueZ development headers unpacked into ignored local storage |

Offline test coverage includes native C descriptor passing, an unconnected
RFCOMM socket probe under managed Python, real JSONL subprocess I/O over a synthetic Unix
socket, partial-write backpressure and disconnect, write timeout without replay,
invalid commands, controller selection, name/profile rejection, per-target lock
release, scanner lifecycle and the receipt client's real API prepare/submit/
restart reconciliation with synthetic printer sessions. Existing protocol,
cancellation, final-feed and recovery regressions remain in the full suite.

Hardware acceptance remains open for **both** models:

- Confirm an exclusive test window and release the printer from the Mac and app.
- Discover the remote name and verify the supported P2/standard L2 branch.
- Check status, then short feed and a bounded black/white raster.
- Print text and image via the web UI, inspect the paper and final feed.
- Exercise paper-out, cover-open, power-off/disconnect, cancellation and restart;
  verify no automatic reprint and require deliberate recovery.
- Record the tested commit, raster dimensions and physical confirmation.

Do not enable automatic telephone receipt printing or merge this transport into
the release until the relevant review and physical gates have passed.

References: [Python socket address contract](https://docs.python.org/3.13/library/socket.html#socket-families),
[BlueZ Device1 metadata](https://bluez.readthedocs.io/en/latest/device-api/),
[existing architecture](architecture.md), [handoff](jetson-handoff.md),
[validation boundaries](validation.md).

## Persistent local service

After building and checking a clean Linux commit, `scripts/jetson/install-service`
freezes its code, helpers, interpreter and packages into `/opt/thermal-printer`.
It requires the Publisher's existing `memomate` service account. No runtime
files come from an operator home directory; the unit enables `ProtectHome`.
Private state belongs to `/var/lib/thermal-printer`, and HTTP binds only to
`127.0.0.1:8767`. Provision the already verified `devices.json` there with owner
`memomate` and mode `0600` before starting the service. Never commit that file.

`thermal-printer.service` starts at boot and restarts on failure. It disables
P2 automatic power-off with verified readback and runs serialized 30-second
status maintenance; see [the protocol notes](protocols/p2.md). Maintenance has
bounded logs and never feeds paper. Printing always uses the same owner and
reservation. Turning an already powered-off printer back on is outside the
Bluetooth service's capabilities.

Publisher's outbox uses `GET /api/jobs/{request_uuid}` for durable reconciliation,
including jobs no longer visible in recent history. A request has a durable
`physical_write_started` marker, flushed before the first possible image write.
Only an explicit false marker permits a new attempt after a failed/interrupted
connection. Unknown or possibly partial output is held without automatic replay.
Service shutdown is recorded as an interruption, distinct from an operator cancel.
An unfinished preparation directory with no durable result is safe to resume
under the original UUID because no worker could have started.

Normal operation requires no browser, SSH forwarding or operator session.
Before rolling back, stop the Publisher outbox consumer, select the previous
thermal release, restart this service, then restart the consumer. Keep private
state and request results across release changes.
