# caldav-sync

[![License](https://img.shields.io/badge/License-BSD_3--Clause-blue.svg)](https://opensource.org/licenses/BSD-3-Clause)
[![tests](https://github.com/awdevopscom/caldav-sync/actions/workflows/tests.yml/badge.svg)](https://github.com/awdevopscom/caldav-sync/actions/workflows/tests.yml)

Keeps named calendars in a Fastmail account two-way in sync with named
calendars in an iCloud account, using [vdirsyncer](https://github.com/pimutils/vdirsyncer)
in a Docker container. It backs up every synced calendar before syncing, and
can alert you when the sync stops working.

The image is published on [Docker Hub](https://hub.docker.com/r/awdevopscom/caldav-sync).

Not affiliated with or endorsed by Fastmail or Apple. Fastmail and iCloud are
trademarks of their respective owners.

## How it's set up

- **`config/credentials.yaml`**: the usernames and app passwords for both
  accounts. This is the only file with credentials in it.
- **`config/config.yaml`**: the server URLs, the calendar pairs, and the sync,
  backup and monitoring options. It has no credentials.
- Both files are gitignored, so your passwords, calendar IDs and monitoring URL
  are never committed. The repository holds `config/example.credentials.yaml`
  and `config/example.config.yaml` instead: the same layout with placeholder
  values. You copy them and fill in your own (Setup, step 4).
- Fastmail and iCloud each issue **app-specific passwords** for CalDAV. They
  don't expire on a timer, so nothing needs re-authorising. They're revoked
  only when you revoke them, or (for iCloud) when your Apple ID password changes.
- Server URLs must use `https://`, so the passwords are never sent unencrypted.
- The container turns the two YAML files into vdirsyncer's format when it starts.
  That file contains the passwords, so it's written to the container's temporary
  memory (`/tmp`), never to the host, and disappears when the container stops.
- The container runs as an unprivileged user with a read-only root filesystem,
  no Linux capabilities, and `no-new-privileges`. The base image and every
  Python package are pinned, so a rebuild installs exactly the same software.

## Setup

1. **Get the project files.** Clone the repository, or download it as a ZIP from
   GitHub, and open the folder:
   ```sh
   git clone https://github.com/awdevopscom/caldav-sync.git
   cd caldav-sync
   ```

2. **Get the image.** Most people should use the published image:
   - **From Docker Hub (recommended):** the image is
     [`awdevopscom/caldav-sync`](https://hub.docker.com/r/awdevopscom/caldav-sync).
     Tell Compose to use the Hub file, then download the image:
     ```sh
     echo "COMPOSE_FILE=docker-compose.hub.yml" > .env
     docker compose pull
     ```
     The `.env` file is read by every `docker compose` command in this folder, so
     the rest of this guide needs no extra flags. To update later, run
     `docker compose pull` and then `docker compose up -d`.
   - **Build from source (for developers):** skip the `.env` file and run
     `docker compose build`. The `unit-tests` service in `docker-compose.yml`
     builds the same way.

3. **Create the app passwords**
   - Fastmail: Settings → Privacy & Security → Integrations → *New app password*, with CalDAV access.
   - iCloud: appleid.apple.com → Sign-In and Security → App-Specific Passwords.
     (Menu labels move occasionally, so search the provider's help if they've changed.)

4. **Copy the two example files** and fill in your credentials:
   ```sh
   cp config/example.config.yaml config/config.yaml
   cp config/example.credentials.yaml config/credentials.yaml
   chmod 600 config/credentials.yaml
   ```
   Edit `config/credentials.yaml` and replace every value, including the
   `REPLACE-` part. It needs this layout:
   ```yaml
   fastmail:
     username: 'you@fastmail.com'
     app_password: 'fastmail-app-password-here'
   icloud:
     username: 'you@icloud.com'
     app_password: 'icloud-app-password-here'
   ```
   Keep each password in single quotes, as above. Without quotes, YAML can read
   a password made only of digits as a number and reject it. Leave
   `config/config.yaml` as it is for now: its calendar IDs come in step 6. The
   container refuses to start while either file still has a `REPLACE-` value.
   Docker creates the `logs/` and `backups/` folders on first start, but not
   these two files.

   On Linux, the container user (uid 10001) can't read a `600` file you own.
   Either run `sudo chown 10001 config/credentials.yaml` and keep `600`, or use
   `chmod 644`. On macOS with Docker Desktop, `600` works as shown.

5. **Find the calendar IDs.** Run the lister once for each account:
   ```sh
   docker compose run --rm sync list-calendars fastmail
   docker compose run --rm sync list-calendars icloud
   ```
   Each line shows `NAME`, `COMPONENTS` and `ID`. vdirsyncer pairs calendars
   by ID, not by name, so copy the IDs from the two outputs. A calendar only
   appears if it exists on that account, so create any missing iCloud calendars
   in the Calendar app first. The lister works even before the IDs are filled in.

6. **Map the calendars** in `config/config.yaml`. Add one entry for each pair:
   ```yaml
   calendars:
     - name: work
       fastmail: 'the Fastmail ID for Work'
       icloud: 'the iCloud ID for Work'
     - name: home
       fastmail: 'the Fastmail ID for Home'
       icloud: 'the iCloud ID for Home'
   ```
   The name is a label made of letters, digits, `-` and `_`. Each name, and each
   calendar ID, can appear only once. Quote the IDs.

   **Pick the names carefully:** vdirsyncer uses the name to remember a pair's
   sync state. Renaming a pair later makes the next sync treat it as a new pair
   and compare both calendars from scratch.

7. **Optional: set up alerts** (see [Monitoring](#monitoring)).

8. **Start it:**
   ```sh
   docker compose up -d
   docker compose logs -f sync
   ```
   The first run does a full sync, so expect it to take a while on a large calendar.

## Making Fastmail the source for the first sync

A normal first sync merges both calendars. To make Fastmail the source of truth,
empty the iCloud calendar first, then run the sync. The calendar keeps its ID.

1. **Back up both sides**: `docker compose run --rm sync backup` (see [Backups](#backups)).
2. **Dry run** to see how many events would be deleted:
   ```sh
   docker compose run --rm sync clear-calendar icloud <iCloud ID>
   ```
3. **Delete them**, by adding `--yes` to the same command. This cannot be undone.
4. **Start the sync**: `docker compose up -d`. The first run copies Fastmail's events to iCloud.

`clear-calendar` protects you in two ways:

- **It refuses once a sync has run.** vdirsyncer remembers what it synced last
  time, so deleting events on one side after a sync would also delete them from
  the other side at the next sync. To start over, run `docker compose down -v`
  first (this forgets the sync state) and then clear. If you really want the
  deletes to propagate, add `--force`.
- **It refuses Fastmail calendars** unless you add `--allow-fastmail`, because
  Fastmail is the source of truth.

## Backups

Before a sync, the container backs up every paired calendar on both accounts to
`backups/`, at most once every `backup.interval_hours` (default 24). Each backup
is a folder named by its UTC time, holding one file per calendar:

```
backups/20270102T030405Z/work-fastmail.ics
backups/20270102T030405Z/work-icloud.ics
```

- **Restore:** import the `.ics` file in the Calendar app (File → Import) or in
  Fastmail (Calendar settings → Import). Importing adds the events from the
  backup; it doesn't delete events added since.
- **Backups are private** to the container's user (uid 10001): folders are `700`
  and files `600`. On macOS, Docker Desktop shows them as yours, so you can open
  them directly. On Linux, copy one out with sudo first, e.g.
  `sudo cp -r backups/<time> ~/restore && sudo chown -R "$USER" ~/restore`.
- **Back up now:** `docker compose run --rm sync backup`.
- **Settings** in `config/config.yaml`: `backup.enabled`, `backup.interval_hours`,
  and `backup.keep` (how many backups to keep; default 14).
- **A failed backup blocks the sync.** When a backup is due and fails, that
  cycle's sync is skipped, logged as `sync skipped: the backup failed`, and
  reported to your monitor if you set one up. Both are retried at the next
  interval, so no sync runs without a recent backup. If you turn backups off
  (`backup.enabled: false`), syncs never wait for one.
- A backup folder is only created once every calendar was saved, so any folder
  you see is complete.
- The backups hold your events and are gitignored. On Linux, if the container
  can't write to `backups/`, run `sudo chown -R 10001 backups`.

## Monitoring

**Health status.** `docker compose ps` shows the container as `healthy` while
syncs succeed, and `unhealthy` once no sync has succeeded for two sync intervals
plus ten minutes. The first hour is allowed for the first sync.

**Alerts.** A failing sync only shows in the logs, so you may not notice it. To be
alerted, create a check at [healthchecks.io](https://healthchecks.io) (or a
compatible service) with a period matching your sync interval, then set its ping
URL in `config/config.yaml`:

```yaml
monitoring:
  ping_url: 'https://hc-ping.com/your-check-uuid'
```

After each successful sync the container pings that URL. After a failed or
skipped one it pings `<url>/fail` with the error. The service alerts you on a
failure, or when the pings stop. Anyone who has the URL can send pings that hide
a real failure. That's one reason `config/config.yaml` is gitignored. A ping that fails is logged as a warning and never stops the sync.

## Troubleshooting

The container checks its settings when it starts and reports any problem in its
logs. Nothing is checked before `docker compose up`.

- **Logs:** `docker compose logs sync`, or the file `logs/sync.log`. The log file
  is kept in the project folder, so it survives container rebuilds.
- **Status:** `docker compose ps`. A container that keeps restarting has a
  configuration problem. Its exit code 78 means a configuration error.
- **`CONFIGURATION ERROR` with a `fix:` line:** the message says what's wrong and
  what to do. For example, `credentials.yaml` is missing, a password is empty or
  a number, a URL uses `http://`, a calendar is paired twice, or `config.yaml`
  still has `REPLACE-` placeholders. After fixing it, run `docker compose restart sync`.
- **`sync skipped: the backup failed`:** the line before it says why. Usually
  the container can't write to `backups/` (on Linux: `sudo chown -R 10001 backups`),
  or a provider can't be reached.
- **`sync failed` with `Unknown error occurred for calendars/<name>: Not Found`:**
  iCloud refused to save an event, and mislabels the refusal as 404. The known
  case is a timed event with no end time: Fastmail stores events whose end equals
  their start without a `DTEND`, and iCloud rejects those. Give the event a real
  end time in Fastmail (or delete it), and the next sync succeeds. To find the
  event, run the sync for that pair with debug output and look at the `PUT`
  just before the 404:
  `docker compose run --rm --no-deps --entrypoint sh sync -c 'python3 /app/render_config.py /tmp/v && vdirsyncer -vdebug --config /tmp/v sync calendars/<name>'`.
- **`sync failed`:** the provider rejected the login or can't be reached. Check
  the username and app password in `credentials.yaml`, and check that the
  provider is up. The sync retries automatically at every interval
  (`sync.interval_seconds`).

Docker's restart policy backs off between restarts, so a fix may take up to a
few minutes to take effect. `docker compose restart sync` applies it at once.

## Day-to-day

- Sync interval: `sync.interval_seconds` in `config/config.yaml` (default 900,
  15 minutes). Run `docker compose restart sync` after changing it.
- Force a sync now: `docker compose restart sync`.
- Logs don't grow without limit: `logs/sync.log` rotates at 5 MB, keeping three
  old files (`sync.log.1` to `sync.log.3`), and Docker keeps at most 30 MB of its own.
- Sync state lives in the `caldav-data` volume. Deleting it (`docker compose down -v`)
  makes the next run treat both sides as new, so do that only deliberately.

## Changing settings

- **Add or change a calendar pair, the sync interval, the conflict rule, or the backup or monitoring options:**
  edit `config/config.yaml`, then run `docker compose restart sync`.
- **Stop syncing calendar names and colours:** set `sync.metadata: false`. By
  default each pair's name and colour are synced too, so the winning side (see
  Conflicts below) sets them on the other.
- **Rotate a password:** edit `config/credentials.yaml`, then run
  `docker compose restart sync`. Then revoke the old app password at the provider.

## Updating the software

Everything installed in the image is pinned, so updates are deliberate:

- **Python packages:** edit the versions in `requirements.in`, then regenerate the
  hash-locked `requirements.txt`:
  ```sh
  docker run --rm -v "$PWD:/w" -w /w python:3.12-slim sh -c \
    'pip install -q pip-tools && pip-compile -q --generate-hashes --strip-extras --no-header --output-file=requirements.txt requirements.in'
  ```
- **Base image:** run `docker pull python:3.12-slim`, then copy the new digest from
  `docker image inspect python:3.12-slim --format '{{index .RepoDigests 0}}'`
  into the `FROM` line of the `Dockerfile`.

Then run both test suites and `docker compose up -d --build`.

## Running the tests

There are two suites. Run both before you change the code or the settings. Both
also run on every pull request and on every push to `main`, through GitHub Actions
(`.github/workflows/tests.yml`).

- **Unit tests** (a minute; nothing to install on your computer):
  ```sh
  docker compose build
  docker compose run --rm unit-tests
  ```
  Or without Docker, with Python 3.9+ and PyYAML: `python3 -m unittest discover -s tests/unit -v`.

  They cover the YAML validation and the generated sync config; the calendar
  lister, `clear-calendar` (including the cases that could delete the wrong
  things, and its two guards), backups and monitoring pings against a fake
  CalDAV server; and the project files (names agree across the code, README and
  compose file, everything is pinned, and the container is hardened).

- **Integration tests** (needs Docker running; a few minutes):
  ```sh
  tests/integration/run.sh
  ```
  They build the real image and run it against a local CalDAV server (Radicale)
  inside Docker. They check the startup failures, the lister, two-way sync
  (adds, edits, deletes, and the Fastmail-wins conflict rule), `clear-calendar`
  and its guards, backups, monitoring pings, the healthcheck, the continuous
  loop, and the container's user and read-only root filesystem. No real account
  is contacted, and the test server, network and volume are removed afterwards.

## Releasing a version

Releases are made by hand from the Actions tab: open **release**, choose **Run
workflow**, and type the version (for example `1.2.0`). The workflow checks the
version and, for a final release, that it runs from `main`. It then runs both
test suites, tags the commit as `v1.2.0`, and pushes the image to Docker Hub as
`<image>:1.2.0` and `<image>:latest`. A prerelease such as `1.2.0-rc.1` may run
from any branch, so a build can be tested before it reaches `main`. It is pushed
with its own tag only, so `latest` stays on the last full release.

One-time setup, in the repository's Settings, under Secrets and variables → Actions:

- Secret `DOCKERHUB_USERNAME`: your Docker Hub username.
- Secret `DOCKERHUB_TOKEN`: a Docker Hub access token with read and write access
  (create one under Account settings → Personal access tokens). Not your password.
- Variable `DOCKERHUB_IMAGE`: the image name, for example `yourname/caldav-sync`.

A prerelease is mutable: running the workflow again with the same version (for
example `1.2.0-rc.1`) moves its tag to the new commit and replaces its image. A
final release is never replaced, so the workflow refuses a version whose tag
already exists. If a final release fails after its tag is pushed, delete the tag
(`git push --delete origin v1.2.0`) and run it again with the same version.

## Things to know

- **Two-way sync with deletes.** Deleting an event on either side deletes it on
  the other at the next sync. If a sync fails, nothing is lost, but a deletion
  that did succeed will propagate. The first sync is the riskiest: check the
  calendars afterwards. The backups are your undo.
- **Conflicts.** If an event is edited on both sides between syncs, Fastmail
  wins (`sync.conflict_resolution: fastmail`). Set it to `icloud` if you'd
  rather iCloud win.
- **Only events are synced.** iCloud Reminders are excluded.
- **Tested against real accounts and a local test server.** The automated
  tests run against a local CalDAV server (see
  [Running the tests](#running-the-tests)). The service has also been run against
  real Fastmail and iCloud accounts, which is how the Fastmail and iCloud
  quirks in [Troubleshooting](#troubleshooting) were found. Providers change
  their servers, so after any setup change check the first `list-calendars`
  output and the first sync against what you see in each app.

## Credits

The syncing itself is done by [vdirsyncer](https://github.com/pimutils/vdirsyncer)
([documentation](https://vdirsyncer.pimutils.org/)), by Markus Unterwaditzer
and contributors, part of the [pimutils](https://github.com/pimutils) project.
It compares both calendars against its saved sync state and copies, updates or
deletes events in each direction.

This project wraps it for Fastmail and iCloud. It adds:

- the hardened Docker container and the sync loop;
- the YAML settings, which the container converts to vdirsyncer's own format;
- `list-calendars`, `clear-calendar` and the backups;
- the healthcheck and the monitoring pings;
- the test suites.

vdirsyncer is distributed under the
[BSD 3-clause licence](https://github.com/pimutils/vdirsyncer/blob/main/LICENSE).
The image installs version 0.20.0 from PyPI, unmodified, and its licence file
is included with the installed package. Problems with the syncing itself belong
in [vdirsyncer's issue tracker](https://github.com/pimutils/vdirsyncer/issues).
Problems with the container, the settings or the extra commands belong in this
repository.

## Licence

BSD 3-clause, the same licence as vdirsyncer. See [LICENSE](LICENSE).
