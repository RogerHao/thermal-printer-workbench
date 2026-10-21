# Contributing

Read [AGENTS.md](AGENTS.md) and [architecture](docs/architecture.md). Keep code,
comments, documentation, UI messages, issues and pull requests in English.
Preserve third-party notices verbatim. CJK rendering fixtures are intentional.

Use Python 3.13 through uv and Node.js 22 or newer for checks. No Node runtime is
required for the application itself. Run `scripts/check` on macOS before proposing
a change; CI builds the native helpers and requires the LZO tests to run.

Use a dedicated clone or worktree and a scoped branch. Do not edit another task's
checkout. Coordinate exclusive physical printer access; directory locks do not
arbitrate across hosts. Use synthetic data for tests and screenshots.

Keep changes small. A pull request should state the problem, changed behavior,
automated checks and any physical evidence. Do not label mocked writes or status
replies as paper acceptance. New models/platforms need their own support-matrix
entry and hardware evidence before being advertised as supported.

Contributions are made under GPL-3.0-or-later. Identify borrowed code and retain
compatible upstream license notices. Do not submit vendor APKs, extracted vendor
implementation files, credentials, device IDs or unredacted captures.

For bugs, include the profile, firmware if available, generic OS/architecture,
installation method, steps, expected/actual behavior and sanitized doctor output.
