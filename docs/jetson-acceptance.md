# Jetson service and Publisher receipt acceptance

This records protocol and service evidence from the authorized deployment window.
It does not replace physical paper inspection or mechanical switch acceptance.
Device identities, original captures and operator paths remain private.

Installed immutable code revisions:

- Thermal service: `9368fd34f52836492583fcf9cb91ad37328fde42`.
- Publisher runtime: `f1f385be75667e24dc8a82ce92439429d390658c`.

The device runs the service as the Publisher's unprivileged account with
`ProtectHome=yes`. Python, packages, native helpers and code are in the installed
release. The HTTP endpoint is loopback-only. Systemd owns startup, process recovery
and persistent state; there is no Mac browser, SSH forwarding, home-directory
runtime or Hao Lab dependency.

## Verified

- Linux full check: 69 tests passed, strict type checks, native helper tests,
  formatting and tracked-source audit passed. macOS regression: 68 passed and one
  Linux-native skip. The existing macOS GitHub checks passed.
- Publisher full runtime suite: 1,116 passed, 59 platform/dependency skips.
- A detached systemd acceptance instantiated the installed Publisher handset
  composition and injected a hang-up. Repeated events and repeated sessions
  produced one durable receipt per session.
- The first receipt encountered unavailable Bluetooth before any image bytes.
  Its durable queue retried only proven pre-write failures, then the actual P2
  completed 98 image frames, final feed and idle acknowledgement.
- A second session through the final installed Publisher/runtime completed once
  with 98 image frames, final feed and idle acknowledgement.
- P2 automatic power-off readback returned zero (Never). Subsequent fresh
  maintenance sessions returned normal status, idle and 92 percent battery.
- A detached 135-second idle check sampled four fresh maintenance results, all
  available, idle and auto-off zero; it sent no image or feed commands.
- A detached stop/start restored the thermal service without creating another
  receipt for an already completed session. Telephone, office, thermal service
  and outbox consumer remained active; telephone stayed idle/on-hook. The
  telephone, consumer and thermal service were enabled for boot startup.

The earlier physical window separately confirmed the short feed, readable
English/CJK text and complete labeled B2 image. No new visual receipt inspection
was requested in this deployment window. The placeholder's completion above is
an actual printer acknowledgement, not a new statement about its visual design.

## Boundaries

The acceptance's hook event is injected and its audio adapter is a mock. It does
not actuate the mechanical switch. The existing physical GPIO owner remains the
normal telephone runtime; global synthetic controls were not enabled.

Automatic-power-off configuration and readback are verified. A powered-off radio
cannot be switched on by periodic Bluetooth requests. The installed 30-second
maintenance checks share the physical job reservation, keep bounded logs, and
send neither image nor feed commands. Long-duration unattended operation remains
a continuing property of the installation, not an indefinite test claim.

Existing CUPS newspaper output is unchanged. L2 physical acceptance remains a
separate device milestone.
