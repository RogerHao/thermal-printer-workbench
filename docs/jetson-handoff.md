# Jetson development handoff

This is a separate platform milestone. Do not merge Linux support into the
macOS v0.1.0 release preparation until both changes have been reviewed independently.

## Copyable task prompt

Implement a Linux/Jetson transport for Thermal Printer Workbench. Use the repository
URL and base commit supplied by the maintainer. Read `AGENTS.md`, `README.md`,
`docs/architecture.md`, both protocol documents and `docs/validation.md` first.

Create a **separate clone** in a new directory and a branch named
`codex/jetson-transport`. Pin the supplied base commit before editing. Do not use
or modify the release-preparation checkout. Do not copy its `.local/` data,
virtualenv, compiled helpers, printer addresses or original captures. Use a new
virtualenv, ignored local configuration and `WORKBENCH_DATA_DIR`; use port 8767
or an SSH tunnel to a distinct remote port. Do not change repository visibility,
publish releases, push to main or rewrite another branch.

Verify the actual board, OS, Python, BlueZ version, adapter and Classic RFCOMM
support through the user's configured remote connection. The intended target is
a Jetson Orin Nano; do not assume the original Jetson Nano has the same environment.
Do not assume a hostname, credentials, adapter index, channel or printer address.
Do not change unrelated running services, network/proxy configuration or Bluetooth
pairings without a concrete need within this task.

Scope and ownership:

- Own new `src/linux/` transport/discovery helpers, `scripts/jetson/` deployment
  scripts, Linux-specific tests and `docs/jetson.md` on your branch.
- Reuse `protocol.py`, `p2.py`, `l2.py`, `l2_quality.py` and frozen preview rendering.
  Preserve density 95, P2 width 576, L2 width 640, L2 speed 30, zero artificial
  block delay, light 2×2 text/line-art enhancement and existing feed defaults.
- Implement the subprocess JSONL contract described in `architecture.md`, or
  propose the smallest adapter selection seam. Shared seams in `transport.py`,
  `web.py`, `fonts.py` and launch scripts require explicit review before merging.
- Do not independently reformat or restructure shared modules, replace the UI,
  change licenses, rename the package or rewrite the release README/CI/lockfiles.
  Keep any necessary dependency change isolated and explain it in the PR.
- Use separately installed LZO and a legally usable CJK font. The project currently
  requires Python 3.13; do not silently use the board's older system Python or
  overwrite it. Verify a managed interpreter/venv is viable.
- Keep the web service bound to loopback; use SSH port forwarding for remote UI
  tests. A LAN service with authentication is outside this port's initial scope.

Hardware coordination:

- A printer can be owned by only one host/controller at a time. Separate clones
  and data directories do not coordinate radio ownership.
- Begin with offline protocol/adapter tests. Before scanning, connecting, feeding
  or printing, obtain an explicit testing window from the user and confirm the
  Mac workbench/vendor app has released the intended printer.
- Do not stop another task's service or seize its connection. Never send test
  prints while ownership is unclear. Release your connection when the window ends.
- Keep addresses, hostname/IP, serials and raw captures in ignored local storage.
  Commit only synthetic fixtures and sanitized observations.

Acceptance:

1. Discover the real names and verify the correct P2/standard L2 branch.
2. Check status, perform a short feed, then print a bounded black/white test.
3. Verify text and image through the web UI, including final feed, with physical
   user confirmation. A successful socket write is not physical acceptance.
4. Test disconnect, cancellation and restart without automatic reprinting.
5. Keep existing macOS behavior and all regression tests passing.
6. Open a draft PR with base/HEAD commits, build steps, sanitized device evidence,
   tests and remaining limitations. Do not merge or deploy persistent services
   until the reviewed integration plan calls for it.

Report code-level, protocol-level and physical acceptance separately. L2's normal
status response must continue to mean "sent; inspect paper", not confirmed idle.
