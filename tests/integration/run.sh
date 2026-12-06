#!/bin/bash
# Integration tests. Runs the real image against a local CalDAV server
# (Radicale) in Docker. No real account is contacted.
#
# Usage:  tests/integration/run.sh
# Needs Docker running. Takes a few minutes the first time (it installs Radicale).
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
RUN="it$$"
NET="caldav-$RUN-net"
SERVER="caldav-$RUN-radicale"
LOOP="caldav-$RUN-loop"
BLOCKED="caldav-$RUN-blocked"
DATA="caldav-$RUN-data"
IMAGE="caldav-sync:local"
WORK="$(mktemp -d)"
PASS=0
FAIL=0
APP_RC=0
APP_OUT=""

cleanup() {
  docker rm -f "$SERVER" "$LOOP" "$BLOCKED" >/dev/null 2>&1
  docker volume rm "$DATA" >/dev/null 2>&1
  docker network rm "$NET" >/dev/null 2>&1
  # Backups are private to the container's user (uid 10001). On Linux the host
  # user can't delete them, so empty the work folder from a root container first.
  docker run --rm --user 0 --entrypoint sh -v "$WORK:/w" "$IMAGE" -c 'rm -rf /w/* /w/.[!.]*' >/dev/null 2>&1
  rm -rf "$WORK"
}

# as_owner FILE: print a file written by the container, reading it as the
# container's user. Backup files are mode 600 for uid 10001, so on Linux the
# host user can't read them directly (Docker Desktop on macOS hides this).
# Mount the file's own folder: $WORK itself is mode 700 for the host user
# (mktemp -d), so uid 10001 could not pass through it.
as_owner() {
  docker run --rm --entrypoint cat -v "$(dirname "$1"):/d:ro" "$IMAGE" "/d/$(basename "$1")" 2>&1
}
trap cleanup EXIT

ok()  { PASS=$((PASS + 1)); echo "  ok    $1"; }
bad() {
  FAIL=$((FAIL + 1))
  echo "  FAIL  $1"
  if [ -n "${2:-}" ]; then printf '%s\n' "$2" | tail -12 | sed 's/^/        /'; fi
}
expect_eq() { # NAME EXPECTED ACTUAL
  if [ "$2" = "$3" ]; then ok "$1"; else bad "$1" "expected: $2"$'\n'"actual:   $3"; fi
}
expect_in() { # NAME NEEDLE HAYSTACK
  case "$3" in *"$2"*) ok "$1" ;; *) bad "$1" "wanted: $2"$'\n'"got: $3" ;; esac
}
step() { # NAME COMMAND...  (passes if the command exits 0)
  local name="$1"; shift
  local out
  if out=$("$@" 2>&1); then ok "$name"; else bad "$name" "$out"; fi
}

# client COMMAND...: edit calendars on the test server (see caldav_client.py)
client() {
  docker run --rm --network "$NET" -v "$HERE/caldav_client.py:/c.py:ro" \
    python:3.12-slim python3 -I /c.py "$@"
}

# app CONFIG_DIR ARGS...: run the real image; sets APP_RC and APP_OUT.
# CONFIG_DIR holds config.yaml and credentials.yaml, as config/ does in the project.
# The test server is plain http, so CALDAV_ALLOW_HTTP=1 (never set in real use).
app() {
  local config="$1"; shift
  APP_OUT=$(docker run --rm --network "$NET" -e CALDAV_ALLOW_HTTP=1 \
    -v "$config:/config:ro" -v "$WORK/backups:/backups" \
    -v "$WORK/logs:/logs" -v "$DATA:/data" "$IMAGE" "$@" 2>&1)
  APP_RC=$?
}

# One sync cycle, the way the container runs it: render the config, discover, sync.
sync_now() {
  app "$WORK/config" sh -c \
    'python3 /app/render_config.py /tmp/v.config && vdirsyncer --config /tmp/v.config discover >/dev/null && vdirsyncer --config /tmp/v.config sync'
}

echo "Building the image"
docker build -q -t "$IMAGE" "$ROOT" >/dev/null || { echo "image build failed"; exit 1; }

echo "Starting the local CalDAV server"
docker network create "$NET" >/dev/null || { echo "cannot create network"; exit 1; }
docker run -d --name "$SERVER" --network "$NET" --network-alias radicale \
  -v "$HERE/radicale/config:/etc/radicale/config:ro" \
  -v "$HERE/radicale/users:/etc/radicale/users:ro" \
  python:3.12-slim \
  sh -c 'pip install -q radicale && exec radicale --config /etc/radicale/config' >/dev/null
for _ in $(seq 1 90); do
  docker logs "$SERVER" 2>&1 | grep -q "Radicale server ready" && break
  sleep 2
done
docker logs "$SERVER" 2>&1 | grep -q "Radicale server ready" \
  || { echo "CalDAV test server did not start"; docker logs "$SERVER" 2>&1 | tail -20; exit 1; }

echo "Preparing test config, credentials and calendars"
mkdir -p "$WORK/config" "$WORK/logs" "$WORK/backups"
chmod 777 "$WORK/logs" "$WORK/backups"   # the container's user (uid 10001) writes here
# test_config FASTMAIL_ID ICLOUD_ID: a complete config.yaml for the test server.
# It is written here, not copied from config/config.yaml, so the tests never
# depend on your own calendar pairs or settings. Pings land in the server's log.
test_config() {
  cat <<CONFIG
accounts:
  fastmail:
    url: http://radicale:5232/
  icloud:
    url: http://radicale:5232/
calendars:
  - name: work
    fastmail: '$1'
    icloud: '$2'
sync:
  interval_seconds: 3
  conflict_resolution: fastmail
  metadata: true
backup:
  enabled: true
  interval_hours: 24
  keep: 14
monitoring:
  ping_url: 'http://radicale:5232/hc/it-check'
CONFIG
}
test_config work work > "$WORK/config/config.yaml"
cat > "$WORK/config/credentials.yaml" <<'CREDS'
fastmail:
  username: fm@example.com
  app_password: 'fmpass'
icloud:
  username: ic@example.com
  app_password: 'icpass'
CREDS
chmod 644 "$WORK/config/credentials.yaml"
step "create Fastmail 'work' calendar" client mkcal fm fmpass work
step "create iCloud 'work' calendar"   client mkcal ic icpass work
step "seed: Fastmail-only event"       client put fm fmpass work uid-a "Fastmail only A"
step "seed: iCloud-only event"         client put ic icpass work uid-b "iCloud only B"

echo "Startup checks"
mkdir -p "$WORK/nocreds"
cp "$WORK/config/config.yaml" "$WORK/nocreds/config.yaml"   # no credentials.yaml here
app "$WORK/nocreds"
expect_eq "missing credentials stop the container with exit 78" 78 "$APP_RC"
expect_in "missing credentials: message says the file is missing" "credentials file not found" "$APP_OUT"
expect_in "startup error is also written to logs/sync.log" "CONFIGURATION ERROR" "$(cat "$WORK/logs/sync.log")"

mkdir -p "$WORK/badconfig"
test_config REPLACE-fastmail-id REPLACE-icloud-id > "$WORK/badconfig/config.yaml"
cp "$WORK/config/credentials.yaml" "$WORK/badconfig/credentials.yaml"
app "$WORK/badconfig"
expect_eq "placeholder config stops the container with exit 78" 78 "$APP_RC"
expect_in "placeholder config: message names the placeholder" "REPLACE placeholders" "$APP_OUT"

out=$(docker run --rm -v "$WORK/config:/config:ro" -v "$WORK/logs:/logs" "$IMAGE" 2>&1); rc=$?
expect_eq "an http:// server URL stops the container with exit 78" 78 "$rc"
expect_in "http:// refusal explains why" "would send the app password unencrypted" "$out"

# Same calendars, but a wrong Fastmail password. Rendering succeeds; the login is checked by the sync.
mkdir -p "$WORK/badcreds"
cp "$WORK/config/config.yaml" "$WORK/badcreds/config.yaml"
cat > "$WORK/badcreds/credentials.yaml" <<'CREDS'
fastmail:
  username: fm@example.com
  app_password: 'wrong'
icloud:
  username: ic@example.com
  app_password: 'icpass'
CREDS
app "$WORK/badcreds" sh -c 'python3 /app/render_config.py /tmp/v.config'
expect_eq "a wrong password still renders the config (login is checked by sync)" 0 "$APP_RC"

echo "Calendar discovery (list-calendars)"
app "$WORK/config" list-calendars fastmail
expect_eq "lister succeeds with the right password" 0 "$APP_RC"
expect_in "lister shows the work calendar with its ID" $'work\tVEVENT\twork' "$APP_OUT"
app "$WORK/badcreds" list-calendars fastmail
expect_eq "lister refuses a wrong password" 1 "$APP_RC"
expect_in "lister explains the wrong password" "HTTP 401" "$APP_OUT"

echo "Two-way sync"
sync_now
expect_eq "first sync succeeds" 0 "$APP_RC"
expect_eq "Fastmail has both events after the first sync" \
  $'Fastmail only A\niCloud only B' "$(client show fm fmpass work)"
expect_eq "iCloud has both events after the first sync" \
  $'Fastmail only A\niCloud only B' "$(client show ic icpass work)"

step "edit an event on iCloud" client edit ic icpass work uid-a "Edited on iCloud"
sync_now
expect_eq "iCloud edit reaches Fastmail" \
  $'Edited on iCloud\niCloud only B' "$(client show fm fmpass work)"

step "delete an event on Fastmail" client rm fm fmpass work uid-b
sync_now
expect_eq "Fastmail delete reaches iCloud" "Edited on iCloud" "$(client show ic icpass work)"

step "edit an event on Fastmail" client edit fm fmpass work uid-a "Fastmail wins"
step "edit the same event on iCloud" client edit ic icpass work uid-a "iCloud loses"
sync_now
expect_eq "conflict: Fastmail wins on Fastmail" "Fastmail wins" "$(client show fm fmpass work)"
expect_eq "conflict: Fastmail wins on iCloud" "Fastmail wins" "$(client show ic icpass work)"

echo "Clearing a calendar (clear-calendar)"
step "create scratch calendar on iCloud" client mkcal ic icpass scratch
step "add two events to scratch" client put ic icpass scratch s1 "Scratch one"
step "add second event to scratch" client put ic icpass scratch s2 "Scratch two"
app "$WORK/config" clear-calendar icloud scratch
expect_eq "dry run exits 0" 0 "$APP_RC"
expect_in "dry run counts the events" "2 event(s)" "$APP_OUT"
expect_eq "dry run deletes nothing" $'Scratch one\nScratch two' "$(client show ic icpass scratch)"
app "$WORK/config" clear-calendar icloud scratch --yes
expect_eq "clear --yes is refused once a sync has run" 1 "$APP_RC"
expect_in "the refusal explains the deletes would propagate" "a sync has already run" "$APP_OUT"
expect_eq "the refused clear deletes nothing" $'Scratch one\nScratch two' "$(client show ic icpass scratch)"
app "$WORK/config" clear-calendar fastmail work --yes --force
expect_eq "clearing a Fastmail calendar needs --allow-fastmail" 1 "$APP_RC"
expect_eq "the refused Fastmail clear deletes nothing" "Fastmail wins" "$(client show fm fmpass work)"
app "$WORK/config" clear-calendar icloud scratch --yes --force
expect_eq "clear --yes --force exits 0" 0 "$APP_RC"
expect_in "clear --yes --force reports both deleted" "Deleted 2 of 2." "$APP_OUT"
expect_eq "scratch calendar is now empty" "" "$(client show ic icpass scratch)"
expect_eq "the synced calendar is untouched by the clear" "Fastmail wins" "$(client show ic icpass work)"

echo "Continuous sync loop"
# SYNC_INTERVAL_SECONDS is set on purpose: it is no longer used, so the loop
# must still run at the 3 s interval from config.yaml, and say so.
docker run -d --name "$LOOP" --network "$NET" -e CALDAV_ALLOW_HTTP=1 \
  -e SYNC_INTERVAL_SECONDS=900 -e LOG_MAX_BYTES=300 \
  -v "$WORK/config:/config:ro" -v "$WORK/backups:/backups" \
  -v "$WORK/logs:/logs" -v "$DATA:/data" "$IMAGE" >/dev/null
sleep 15
loop_out=$(docker logs "$LOOP" 2>&1)
cycles=$(printf '%s\n' "$loop_out" | grep -c " sync ok" || true)
if [ "$cycles" -ge 2 ]; then ok "loop runs repeated syncs ($cycles in 15 s at a 3 s interval)"; else bad "loop runs repeated syncs" "$loop_out"; fi
expect_in "the old SYNC_INTERVAL_SECONDS is ignored, with a warning" "SYNC_INTERVAL_SECONDS is no longer used" "$loop_out"
expect_eq "the healthcheck sees the interval from config.yaml" 3 "$(docker exec "$LOOP" cat /tmp/sync-interval 2>&1)"
expect_in "loop backs up before its first sync" "backup written:" "$loop_out"
backups=$(printf '%s\n' "$loop_out" | grep -c "backup written:" || true)
expect_eq "loop backs up once per interval, not every cycle" 1 "$backups"
first=$(ls "$WORK/backups" | head -1)
expect_in "the backup holds the Fastmail calendar" "SUMMARY:Fastmail wins" "$(as_owner "$WORK/backups/$first/work-fastmail.ics")"
expect_in "the backup holds the iCloud calendar" "SUMMARY:Fastmail wins" "$(as_owner "$WORK/backups/$first/work-icloud.ics")"
expect_in "successful syncs ping the monitoring URL" "/hc/it-check" "$(docker logs "$SERVER" 2>&1)"
if docker exec "$LOOP" /app/healthcheck.sh >/dev/null 2>&1; then ok "healthcheck passes while syncs succeed"; else bad "healthcheck passes while syncs succeed" "$(docker exec "$LOOP" /app/healthcheck.sh 2>&1)"; fi
if [ -f "$WORK/logs/sync.log.1" ]; then ok "sync.log rotates past LOG_MAX_BYTES"; else bad "sync.log rotates past LOG_MAX_BYTES" "$(ls -l "$WORK/logs")"; fi
if [ ! -e "$WORK/logs/sync.log.4" ]; then ok "at most three rotated logs are kept"; else bad "at most three rotated logs are kept" "$(ls "$WORK/logs")"; fi
docker rm -f "$LOOP" >/dev/null 2>&1

echo "A failed backup blocks the sync"
step "add an event on Fastmail" client put fm fmpass work uid-c "Added while backups are broken"
mkdir -p "$WORK/robackups"   # empty, so a backup is due; mounted read-only, so it fails
docker run -d --name "$BLOCKED" --network "$NET" -e CALDAV_ALLOW_HTTP=1 \
  -v "$WORK/config:/config:ro" -v "$WORK/robackups:/backups:ro" \
  -v "$WORK/logs:/logs" -v "$DATA:/data" "$IMAGE" >/dev/null
sleep 10
blocked_out=$(docker logs "$BLOCKED" 2>&1)
docker rm -f "$BLOCKED" >/dev/null 2>&1
expect_in "the backup failure is logged" "backup failed: cannot write to /backups" "$blocked_out"
expect_in "the sync is skipped" "sync skipped: the backup failed" "$blocked_out"
if printf '%s\n' "$blocked_out" | grep -q " sync ok"; then bad "no sync runs while the backup fails" "$blocked_out"; else ok "no sync runs while the backup fails"; fi
expect_eq "the new Fastmail event did not reach iCloud" "Fastmail wins" "$(client show ic icpass work)"
expect_in "a failure ping is sent" "/hc/it-check/fail" "$(docker logs "$SERVER" 2>&1)"
sync_now
expect_eq "once backups work again, the sync catches up" $'Added while backups are broken\nFastmail wins' "$(client show ic icpass work)"

out=$(docker run --rm --entrypoint /app/healthcheck.sh "$IMAGE" 2>&1); rc=$?
expect_eq "healthcheck fails before any sync has succeeded" 1 "$rc"
expect_in "healthcheck says why" "no successful sync yet" "$out"

echo "Backup on demand (backup)"
sleep 1   # backup folders are named by the second
app "$WORK/config" backup
expect_eq "backup exits 0" 0 "$APP_RC"
expect_in "backup reports what it saved" "events in 2 calendar files" "$APP_OUT"
expect_eq "a second backup folder now exists" 2 "$(ls "$WORK/backups" | wc -l | tr -d ' ')"

echo "Container hardening"
uid=$(docker run --rm --entrypoint id "$IMAGE" -u)
expect_eq "container runs as uid 10001" 10001 "$uid"
ro=$(docker run --rm --read-only --entrypoint sh "$IMAGE" -c 'touch /etc/x 2>/dev/null && echo writable || echo read-only')
expect_eq "root filesystem refuses writes when read-only" "read-only" "$ro"

echo
echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
