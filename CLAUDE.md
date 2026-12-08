# CLAUDE.md

Guidance for working on this repo. User-facing setup and operation are in
README.md; don't duplicate them here.

## What this is

A Docker service that keeps paired Fastmail and iCloud CalDAV calendars in
two-way sync with vdirsyncer. Fastmail is the source of truth: it wins
conflicts, and the first sync starts from an emptied iCloud calendar.

## Layout

- `config/config.yaml`: URLs, calendar pairs, sync/backup/monitoring options. Gitignored: it holds the user's calendar IDs and monitoring URL.
- `config/credentials.yaml`: usernames and app passwords. Gitignored (`config/credentials.*`); never create, read aloud, or commit a real one.
- `config/example.config.yaml`, `config/example.credentials.yaml`: the committed templates, placeholders only. Change them whenever a setting is added or renamed; `test_project_config.py` loads both.
- `scripts/settings.py`: loads and validates both YAML files. All validation lives here; errors are `SettingsError(problem, fix)`.
- `scripts/render_config.py`: writes vdirsyncer's INI config to `/tmp` (tmpfs) at startup. Exit 78 = configuration error.
- `scripts/list_calendars.py`: CalDAV helpers (`dav_request`, `find_calendar_home`, `calendar_url`, `DavError`) shared by the other scripts.
- `scripts/clear_calendar.py`, `backup.py`, `notify.py`: the `clear-calendar`, `backup` and monitoring-ping commands.
- `entrypoint.sh`: command routing and the sync loop (backup, discover, sync, health stamp, ping). `healthcheck.sh`: Docker HEALTHCHECK.

## Rules that protect user data

Deletes propagate both ways, so these are deliberate. Don't weaken them without being asked:

- `clear-calendar` refuses once sync state exists in `/data/status` (needs `--force`), and refuses Fastmail calendars (needs `--allow-fastmail`).
- A due backup that fails skips that cycle's sync (`continue` in the loop).
- Backups are written to `.partial-<time>` and renamed only when complete; pruning only touches folders named by timestamp.
- Server and ping URLs must be `https://`. `CALDAV_ALLOW_HTTP=1` exists for the test servers only.
- The container runs as uid 10001 with a read-only root filesystem, no capabilities, and `no-new-privileges`.

## Testing

Run both suites after any change; CI (`.github/workflows/tests.yml`) runs them on every pull request and on every push to `main`.

- Unit (fast, fake CalDAV server in `tests/unit/support.py`): `docker compose run --rm unit-tests`, or on the host `python3 -m unittest discover -s tests/unit` (needs PyYAML; host Python is 3.9, so avoid newer syntax in tests).
- Integration (Docker, Radicale, a few minutes): `tests/integration/run.sh`. Must leave no containers, networks or volumes behind.
- Tests must never read the user's `config/config.yaml` or `config/credentials.yaml`: those hold real pairs and passwords and change as the user sets up. Tests write their own settings (`write_config` in `support.py`, `test_config` in `run.sh`).
- `tests/unit/test_project_config.py` checks that names agree across code, README, compose and Dockerfile. When you add a script, setting or command, update it and the README together.
- Add a test with every behaviour change. For guards, check the test fails when the guard is removed.

## Traps we've hit

- **Linux file ownership only shows in CI.** Docker Desktop on macOS maps bind-mount ownership to the host user, so permission bugs pass locally. Container-written files belong to uid 10001 on Linux. In tests, mount the exact subfolder a container needs, never a private parent (`mktemp -d` is mode 700). Reproduce locally with `setpriv --reuid 10001` inside a container before pushing.
- vdirsyncer reads config values with `json.loads`, so render them with `json.dumps`. `collections` must stay on one line.
- **Fastmail answers 404 at its server root.** CalDAV discovery must fall back to `/.well-known/caldav` (RFC 6764), as vdirsyncer does; `find_principal` in `list_calendars.py` does this. iCloud and the test servers answer at the root, so only a real Fastmail account shows the problem.
- **iCloud rejects a timed VEVENT with no `DTEND`/`DURATION`, and answers 404**, even though the resource exists (its own copy rewrites fine). Fastmail stores zero-length events (end = start) without `DTEND`, so these fail on every sync. Found 2026-12-06 by changing one property at a time on a single event; the fix so far is giving the event a real end time in Fastmail. If it recurs often, consider normalising items before they are written to iCloud.
- vdirsyncer pairs calendars by URL ID, not display name. A pair's `name` keys its sync state: renaming it resyncs from scratch.
- Debian already has a user called `sync`; the container user is `caldav`.
- YAML reads all-digit passwords as numbers; settings reject them with a quoting hint.
- `py_compile` writes next to the source; compile into a temp folder (the source is read-only in `unit-tests`).

## Dependencies

The base image is pinned by digest and every package is hash-locked in `requirements.txt` (generated from `requirements.in`). README "Updating the software" has the exact commands. Never add an unpinned dependency.

## Working style

- The first real sync ran on 2026-12-06 (two pairs, `personal` and `family`). Report against real accounts only what was actually checked on them.
- Auto mode blocks repeated experimental writes to the user's live calendars, even with their go-ahead. Put such a diagnostic in a script and have the user run it with `!`.
- Never contact real providers from tests; use the fake server or Radicale.
