# Privacy and repository hygiene

The application processes content locally. It has no telemetry, cloud upload or
account requirement. Initial dependency installation requires network access.

Runtime data is sensitive: `.local/workbench` stores device addresses/names,
preview images, titles, job snapshots and raw transport logs. The browser stores
a text draft in local storage. CLI output goes under ignored `captures/` or
`.local/` directories. Retention is currently manual; stopping the service and
removing the chosen data directory removes server-side history. Clear the site's
browser storage separately to remove drafts.

The public source tree is a curated snapshot. It excludes original photographs,
personal paths, local device configuration, raw captures, research conversations,
APK files, extracted vendor code and upstream checkout contents. Its Git history
starts with that snapshot rather than importing private research commits.

Before committing or sharing a bug report:

- Use synthetic device names/addresses and generic sample content.
- Do not attach `.local/`, browser storage, `captures/`, original photos or raw logs.
- Redact device suffixes, serials, hostnames, home paths, tokens and account data.
- Preserve upstream authors' license notices; those are attribution, not local data.
- Run `uv run python scripts/check-release.py` after staging intended files.
- Review screenshots, Git author metadata and the complete release diff manually.

The automated check is a bounded heuristic, not a guarantee that arbitrary secrets
or identifying content can be detected. `.gitignore` does not remove files already
committed, and deleting a file does not remove it from earlier commits.
