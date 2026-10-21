# Usage and troubleshooting

## Runtime requirements

- macOS with Bluetooth Classic support. Physical acceptance is limited to Apple
  silicon; Intel Homebrew paths are detected but Intel hardware is not yet accepted.
- Xcode Command Line Tools, uv, LZO headers/library and installed fonts.
- Python 3.13, selected by the launcher and `.python-version`.
- A supported printer within Bluetooth range, loaded with suitable thermal paper.

`scripts/doctor` checks the OS, compilers, uv, LZO and font availability without
scanning or connecting. It cannot prove Bluetooth permission, adapter health or
paper output. Run it before requesting support. Remove any personal details from
additional logs before sharing them.

## Configuration

| Variable               | Purpose                              | Default                         |
| ---------------------- | ------------------------------------ | ------------------------------- |
| `PRINTER_PORT`         | Loopback HTTP port                   | `8766`                          |
| `WORKBENCH_DATA_DIR`   | Device selections, previews and jobs | `.local/workbench`              |
| `WORKBENCH_FONT_SANS`  | Installed sans TTF/OTF/TTC file      | macOS STHeiti Medium            |
| `WORKBENCH_FONT_SERIF` | Installed serif TTF/OTF/TTC file     | macOS Songti                    |
| `LZO_PREFIX`           | LZO installation prefix              | Detected by `brew --prefix lzo` |

The older `P2_WORKBENCH_DIR` variable remains a fallback for compatibility.
Use absolute font paths; select fonts containing the glyphs you intend to print.
No fonts are redistributed. Font overrides must be set for both diagnosis and launch.

```sh
PRINTER_PORT=8767 WORKBENCH_DATA_DIR="$PWD/.local/demo" scripts/printer-web
```

Each data directory has a process lock. This is not a lock across computers or
independent checkouts. Run only one hardware controller for a given printer.
The launcher rebuilds helpers when their source or build script changes. After
changing LZO or Xcode, run `scripts/build-bluetooth` explicitly.

## Rendering and quality

Text supports English and CJK when the selected system font contains the glyphs.
Image modes are dithered photo, experimental clustered photo and thresholded line
art. Fit mode leaves 16-dot side margins. Native mode preserves pixels and rejects
images wider than the selected printer; switching from a 640-dot L2 image to P2
requires fitting or cropping.

| Parameter               | P2                         | L2                                    |
| ----------------------- | -------------------------- | ------------------------------------- |
| Density                 | 95                         | 95                                    |
| Text / line enhancement | None                       | Light 2×2 expansion toward right/down |
| Photo enhancement       | None                       | None                                  |
| Raster block            | 6 rows                     | 16 LZO-compressed rows                |
| Speed setting           | Existing protocol behavior | 30                                    |
| Artificial block delay  | Existing P2 pacing         | 0 ms, with native backpressure        |
| Automatic final feed    | 280 protocol units         | 144 protocol units                    |
| Manual short feed       | 144 protocol units         | 72 protocol units                     |

The feed values are protocol units, not calibrated millimeters. Density 95 and
light L2 enhancement improved text/line continuity in physical comparisons.
Stronger dilation blurred small CJK text and is not a workbench option. Photos
are never dilated. Existing defaults do not promise uniform photographic grayscale.

## Status and recovery

- P2 completes after a feed reply and an idle reply. L2 has no verified completion
  acknowledgement; a normal status response means **sent; inspect the paper**.
- Stopping a job prevents subsequent blocks and automatic feed where possible.
  Already buffered data may still print. A connection/query may finish its bounded
  wait before cancellation takes effect.
- L2 can delay status replies during longer prints. The automatic final-feed path
  waits up to 30 seconds per status reply without resending image or feed data.
  Stop remains active during that wait. A 1200-row sparse print has physical
  acceptance; the 4096-row software limit is not a tested continuous-print rating.
- Failed or interrupted jobs are not retried automatically. Inspect the paper,
  restore power/paper/cover conditions and check the connection before deciding
  whether a manual retry is appropriate.
- Refreshing the page preserves text drafts; uploaded images must be selected again.
- A startup error saying a service owns the data directory means another process
  is already running. Use that page or stop that process normally.
- If scanning finds nothing, verify Bluetooth permission, enable Bluetooth, close
  the vendor app and move the printer closer. Rebooting L2 resolved one observed
  connection timeout. Do not assume every timeout requires pairing deletion.
- If `doctor` passes but linking fails, rerun `brew install lzo` or verify that
  `LZO_PREFIX` contains a library built for the current architecture.

## Local storage

See [privacy](privacy.md). Stop the service before removing its data directory.
Clearing server history does not clear the browser's locally stored text draft.
