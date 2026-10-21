# Thermal Printer Workbench

A local web workbench for printing text and images on **Paperang P2** and
**standard Poooli L2** printers over macOS Bluetooth Classic RFCOMM.

Write text or upload an image, inspect the exact monochrome raster, then print.
Switching printers regenerates the preview at the correct width. Processing and
job history stay on your computer. Printing does not require an AI service,
REA, a vendor app, an account or an internet connection after installation.

**v0.1.0 release candidate — not yet published.** This is a source-based macOS
application. Linux/Jetson, Windows, BLE printing and other model variants are not
supported in this release.

![English workbench with a synthetic L2 preview](docs/assets/workbench.jpg)

## Quick start

Install [Homebrew](https://brew.sh/) if needed, then:

```sh
xcode-select --install
brew install uv lzo

git clone <repository-url> thermal-printer-workbench
cd thermal-printer-workbench
scripts/doctor
scripts/printer-web
```

Skip `xcode-select --install` if Command Line Tools are already installed.
The launcher builds the Swift/C helpers and installs locked Python 3.13 runtime
packages through uv. Node.js is needed only for development checks.
Open **http://127.0.0.1:8766**. Stop the service with Ctrl+C.

1. Turn on the printer, load paper, close the cover and disconnect other apps.
2. Allow Bluetooth access for the terminal/app that launched the workbench in
   **System Settings → Privacy & Security → Bluetooth**.
3. Open **Printer settings**, scan, select the device and click **Check connection**.
   A scan takes about 40 seconds. A fresh installation has no saved devices.
4. Enter text or choose a JPG, PNG or WebP image. Check the preview, then print.
5. Inspect the paper. L2 reports **sent**, not a verified print-completion event.

See [usage and troubleshooting](docs/usage.md) for fonts, alternate ports,
quality settings, cancellation and recovery.

## Supported scope

| Profile     | Verified Bluetooth branch                      | Width    | Default quality                                                                      |
| ----------- | ---------------------------------------------- | -------- | ------------------------------------------------------------------------------------ |
| Paperang P2 | Exact name `Paperang_P2`                       | 576 dots | Density 95; original strokes                                                         |
| Poooli L2   | Standard `Poooli_L2-*`; tested firmware 1.0.12 | 640 dots | Density 95; speed 30; no artificial block delay; light enhancement for text/line art |

Both profiles have release-candidate physical text/image, 1200-row final-feed,
paper/cover/power recovery and Stop/restart acceptance; see the
[candidate acceptance report](docs/acceptance/v0.1.0-macos.md).
These observations are limited to the tested devices;
model names alone do not establish compatibility with other hardware revisions.
P2S, L2 Pro and the 576-dot HPRT L2 branch are not supported.

- Preview and printing share the same frozen one-bit image.
- Supports text layout, image rotation, fit/native sizing, dithering and thresholding.
- One active device job; target checks, cancellation and durable request IDs.
- Interrupted jobs are never automatically replayed after a restart.
- Images: 20 MB / 20 million pixels; raster: at most 4096 rows.
- Fine-line gaps and mottled grayscale are not fully solved. The row limit is a
  software guard, not a hardware-tested maximum continuous print length.

See [validation and release gates](docs/validation.md) for what is verified and
what remains open. The server binds to loopback only and is not a multi-user or
network printing service.

## How it works

```mermaid
flowchart LR
  A[Browser: text or image] --> B[Python: layout and monochrome rendering]
  B --> C[Frozen preview]
  C --> D[Model-specific protocol encoder]
  D --> E[Swift RFCOMM bridge]
  E --> F[P2 or L2 printer]
  F --> G[Status and job history]
  G --> A
```

L2 additionally uses a small C helper linked against LZO to compress and verify
raster blocks. P2 uses CRC-framed raster blocks. See [architecture](docs/architecture.md)
and the [P2](docs/protocols/p2.md) / [L2](docs/protocols/l2.md) protocol notes.

## Development

```sh
brew install node
scripts/check
```

The check command builds native helpers, installs locked dependencies, runs all
Python tests with LZO required, checks typing/formatting and audits tracked files.
It does not connect to a printer. See [CONTRIBUTING.md](CONTRIBUTING.md).

- [Research method and reproducibility](docs/research.md)
- [Reference revisions](references/manifest.json)
- [Privacy and local data](docs/privacy.md)
- [Isolated Jetson development handoff](docs/jetson-handoff.md)

## License

Project-owned code and documentation: **GPL-3.0-or-later**. See [LICENSE](LICENSE)
and [third-party notices](THIRD_PARTY_NOTICES.md). LZO and other dependencies retain
their own licenses. Vendor APKs, firmware, extracted vendor code, system fonts and
compiled dependencies are not included. Printer names identify compatibility only.
