# python:3.12-alpine, pinned by digest so a rebuild always starts from the same
# image. Alpine has about half the packages of the Debian slim image, so there
# is less to patch. To update it: docker pull python:3.12-alpine, then copy the
# new digest from `docker image inspect python:3.12-alpine --format '{{index .RepoDigests 0}}'`.
FROM python:3.12-alpine@sha256:f78d4aeebc7903c6a445e7480e2d765dc0f67e6d235564e66f1f556172e60612

# Every package, including vdirsyncer's own dependencies, is pinned with hashes
# in requirements.txt, so a rebuild never silently changes sync behaviour.
# To update: edit requirements.in, then regenerate requirements.txt (see README).
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt && rm /tmp/requirements.txt

# Unprivileged user (not "sync": that name already exists in Debian).
# /data is a named volume and inherits this ownership.
RUN adduser -D -u 10001 -H -s /sbin/nologin caldav \
 && mkdir -p /app /config /data /logs /backups \
 && chown caldav:caldav /data /logs /backups

COPY scripts/settings.py scripts/render_config.py scripts/list_calendars.py \
     scripts/clear_calendar.py scripts/backup.py scripts/notify.py /app/
COPY --chmod=0755 entrypoint.sh /usr/local/bin/entrypoint.sh
COPY --chmod=0755 healthcheck.sh /app/healthcheck.sh

# Read-only root filesystem: keep any cache writes out of the image.
ENV XDG_CACHE_HOME=/tmp

# "unhealthy" in `docker compose ps` when no sync has succeeded recently.
# The start period gives a large first sync time to finish.
HEALTHCHECK --interval=5m --timeout=10s --start-period=1h --retries=1 \
  CMD ["/app/healthcheck.sh"]

USER caldav
WORKDIR /data
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
