# Validation and release gates

## Existing physical evidence

The original implementation was tested on one Paperang_P2 device and one standard
640-dot Poooli L2 with firmware 1.0.12. Their addresses, unique name suffixes,
operator identity, workstation details and original media are intentionally omitted.

| Scenario                       | Observation                                                              | Limit                                                                         |
| ------------------------------ | ------------------------------------------------------------------------ | ----------------------------------------------------------------------------- |
| P2 web text and image          | Readable, complete output; final line exposed; visible grayscale changes | Mottling remained                                                             |
| P2 density comparison          | 95 improved fine-line continuity over 75                                 | Does not eliminate all gaps                                                   |
| L2 short feed                  | Paper moved                                                              | Distance not calibrated in millimeters                                        |
| L2 density/pacing              | 95 and continuous writes improved continuity                             | Some raw one-dot gaps remained; power conditions affected earlier comparisons |
| L2 light enhancement           | Reduced gaps with acceptable text clarity                                | Stronger enhancement blurred text                                             |
| L2 web text and line-art image | Both clear and complete; final lines exposed                             | Does not establish photo quality                                              |

These are summarized observations, not a claim that this release candidate has
been freshly accepted on every supported environment. No private raw evidence is
included in the public source tree.

The [release-candidate acceptance report](acceptance/v0.1.0-macos.md) records
fresh-clone checks, actual paper/cover/power faults, recovery, 1200-row prints and
Stop/restart observations against the initial and fixed runtime commits. It also
documents the L2 final-feed timeout discovered and fixed during acceptance.

## Automated checks

`scripts/check` runs the full suite with a compiled LZO helper required. Tests
cover framing/reassembly, model selection, rendering, LZO remainder blocks,
partial-write failures without replay, cancellation, idempotent requests, preview
binding, local request guards and restart behavior. Mocked tests do not prove
Bluetooth radio or physical fault behavior. CI never accesses a printer.

## Before public v0.1.0 publication

- [x] Install and build from a fresh clone on the existing macOS host without copying runtime state.
- [ ] Verify installation and first Bluetooth permission flow on another Mac/user environment.
- [x] Smoke-test candidate text/image output and final feed on P2 and L2.
- [x] Exercise paper-out, cover-open, power-off/disconnect and manual recovery.
- [x] Stop a job and restart the service; verify that no extra print is replayed.
- [x] Exercise a representative longer print and document the tested size (1200 rows).
- [x] Review source/history, licenses, links, English UI and privacy exclusions.
- [x] Verify CI on the acceptance PR head; recheck the exact publication commit before release.
- [ ] Obtain explicit approval before making the repository public or publishing a tag/release.

Record hardware acceptance against a commit and fixture dimensions, separately
from protocol replies. If a gate is not exercised, keep it visibly open. Do not
claim that the 4096-row software limit has physical thermal-stability acceptance.
