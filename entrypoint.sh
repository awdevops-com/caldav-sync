#!/bin/bash
# Container entrypoint.
#   list-calendars ...   run the calendar lister (see README)
#   clear-calendar ...   delete every event in one calendar (see README)
#   backup               back up every paired calendar now (see README)
#   <any other command>  run it as-is (for debugging)
#   no arguments         check the settings, render the sync config, then sync on a loop
# Sync output goes to `docker compose logs sync` and to logs/sync.log.
set -euo pipefail

LOG=/logs/sync.log
LOG_MAX_BYTES="${LOG_MAX_BYTES:-5000000}"  # rotate sync.log past this size
LOG_KEEP=3                                 # keep sync.log.1 .. sync.log.3
# Rendered vdirsyncer config. It holds the app passwords, so it lives in the
# container's tmpfs (/tmp): never on the host, and gone when the container stops.
RENDERED=/tmp/vdirsyncer.config
# Time of the last successful sync, read by the Docker healthcheck.
STAMP="${HEALTH_STAMP_FILE:-/tmp/last-sync-ok}"
# sync.interval_seconds from config.yaml, saved here for the healthcheck.
INTERVAL_FILE="${SYNC_INTERVAL_FILE:-/tmp/sync-interval}"

case "${1:-}" in
  list-calendars) shift; exec python3 /app/list_calendars.py "$@" ;;
  clear-calendar) shift; exec python3 /app/clear_calendar.py "$@" ;;
  backup)         shift; exec python3 /app/backup.py "$@" ;;
esac

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

if ! touch "$LOG" 2>/dev/null; then
  echo "CONFIGURATION ERROR: cannot write $LOG (the logs/ folder on the host)." >&2
  echo "  fix: on Linux, run 'sudo chown -R 10001 logs' in the project folder, then restart." >&2
  exit 78
fi

# Writes a timestamped line to docker logs and to the log file.
say() {
  echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"
}

# Keeps logs/sync.log from growing without limit: past LOG_MAX_BYTES it becomes
# sync.log.1, and older files shift up to sync.log.$LOG_KEEP.
rotate_log() {
  local size
  size=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
  if [ "$size" -gt "$LOG_MAX_BYTES" ]; then
    for i in $(seq $((LOG_KEEP - 1)) -1 1); do
      [ -f "$LOG.$i" ] && mv -f "$LOG.$i" "$LOG.$((i + 1))"
    done
    mv -f "$LOG" "$LOG.1"
    : > "$LOG"
  fi
}

# Settings check. render_config.py prints "CONFIGURATION ERROR" and a "fix:" line
# and exits 78 on a problem. The restart policy then retries with increasing
# delays, so fixing the file and running `docker compose restart sync` is enough.
if ! problems=$(python3 /app/render_config.py "$RENDERED" 2>&1); then
  printf '%s\n' "$problems" | while IFS= read -r line; do say "$line"; done
  exit 78
fi

# The sync interval (sync.interval_seconds in config.yaml, default 900).
if ! INTERVAL=$(python3 /app/settings.py sync-interval 2>&1); then
  printf '%s\n' "$INTERVAL" | while IFS= read -r line; do say "$line"; done
  exit 78
fi
printf '%s\n' "$INTERVAL" > "$INTERVAL_FILE"
if [ -n "${SYNC_INTERVAL_SECONDS:-}" ]; then
  say "warning: SYNC_INTERVAL_SECONDS is no longer used; set sync.interval_seconds in config/config.yaml instead (now ${INTERVAL}s)"
fi

while true; do
  rotate_log

  # Back up first, so a bad sync can be undone from the backup taken before it.
  # If a backup is due and fails, this cycle's sync is skipped: no sync runs
  # without a recent backup. The backup is retried at the next cycle.
  if ! out=$(python3 /app/backup.py --if-due 2>&1); then
    say "$out"
    say "sync skipped: the backup failed, retrying in ${INTERVAL}s"
    python3 /app/notify.py fail "sync skipped, $out" 2>&1 | tee -a "$LOG" || true
    sleep "$INTERVAL"
    continue
  elif [ -n "$out" ]; then
    say "$out"
  fi

  # Discovery is idempotent and cheap. Running it every cycle means a provider
  # outage or bad password is logged and retried, rather than crashing the
  # container. Its output is only shown when it fails.
  if ! out=$(vdirsyncer --config "$RENDERED" discover 2>&1); then
    printf '%s\n' "$out" | tee -a "$LOG"
    say "sync failed (discovery), retrying in ${INTERVAL}s"
    python3 /app/notify.py fail "discovery failed: $(printf '%s' "$out" | tail -5)" 2>&1 | tee -a "$LOG" || true
  elif out=$(vdirsyncer --config "$RENDERED" sync 2>&1); then
    [ -n "$out" ] && printf '%s\n' "$out" | tee -a "$LOG"
    date +%s > "$STAMP"
    say "sync ok"
    python3 /app/notify.py ok "sync ok" 2>&1 | tee -a "$LOG" || true
  else
    printf '%s\n' "$out" | tee -a "$LOG"
    say "sync failed, retrying in ${INTERVAL}s"
    python3 /app/notify.py fail "sync failed: $(printf '%s' "$out" | tail -5)" 2>&1 | tee -a "$LOG" || true
  fi
  sleep "$INTERVAL"
done
