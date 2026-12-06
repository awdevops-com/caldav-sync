#!/bin/sh
# Docker HEALTHCHECK. Healthy if a sync succeeded recently: within two sync
# intervals plus ten minutes, so one slow or failed cycle is tolerated but a
# sync that keeps failing shows as "unhealthy" in `docker compose ps`.
# The sync loop writes the time of the last successful sync to $STAMP.
STAMP="${HEALTH_STAMP_FILE:-/tmp/last-sync-ok}"
# The sync loop saves sync.interval_seconds from config.yaml here at startup.
INTERVAL=$(cat "${SYNC_INTERVAL_FILE:-/tmp/sync-interval}" 2>/dev/null)
case "$INTERVAL" in
  ''|*[!0-9]*) INTERVAL=900 ;;  # not written yet: assume the default
esac
LIMIT=$((INTERVAL * 2 + 600))

if [ ! -f "$STAMP" ]; then
  echo "no successful sync yet"
  exit 1
fi
age=$(( $(date +%s) - $(cat "$STAMP") ))
if [ "$age" -gt "$LIMIT" ]; then
  echo "last successful sync was ${age}s ago (limit ${LIMIT}s)"
  exit 1
fi
echo "last successful sync ${age}s ago"
