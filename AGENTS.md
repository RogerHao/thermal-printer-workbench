# Project instructions

- Write project-owned documentation, comments, UI labels and messages in English.
  Preserve upstream license notices verbatim. Unicode fixtures may exercise CJK text.
- v0.1.0 supports the verified macOS Classic RFCOMM paths for Paperang P2 and
  standard 640-dot Poooli L2. Linux/Jetson work belongs on a separate branch and clone.
- Keep credentials, device identifiers, hostnames, user paths, original images,
  captures and research conversations out of Git, including commit metadata.
- Preserve GPL-3.0-or-later notices and third-party attribution.
- Preserve preview-to-raster identity, model/target checks, cancellation boundaries,
  durable request IDs and the rule that interrupted physical writes are never replayed.
- Never describe L2 status success as proof of print completion.
- Run `scripts/check` before proposing a merge. Record physical tests separately
  from unit tests and simulated transport results.
- Use small commits. Discuss a split before a source file exceeds 500 lines.
- Use branches named `codex/<scope>`. Do not rewrite shared history.
- Changing repository visibility or publishing a release requires explicit owner approval.
- Coordinate exclusive printer access before hardware tests. Locks in one checkout
  do not protect another checkout or host. See `docs/jetson-handoff.md`.
