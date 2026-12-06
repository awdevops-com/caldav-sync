#!/usr/bin/env python3
"""Turn config/config.yaml and config/credentials.yaml into a vdirsyncer config.

Usage: render_config.py OUTPUT_PATH

vdirsyncer only reads its own INI-style format, so the container writes one at
startup. The output contains the app passwords, so it is created with mode 600
and lives in the container's tmpfs (/tmp): it is never on the host and is gone
when the container stops.

On a settings problem, prints "CONFIGURATION ERROR" and a "fix:" line to stderr
and exits 78.
"""
import json
import os
import sys

from settings import (
    ACCOUNTS,
    DEFAULT_STATUS_DIR,
    SettingsError,
    check_calendars,
    load_config,
    load_credentials,
    status_dir,
)

CONFLICT_RULE = {"fastmail": "a wins", "icloud": "b wins"}


def render(urls, creds, pairs, conflict, metadata=True, status_path=DEFAULT_STATUS_DIR):
    """Return the vdirsyncer config text. Pure function: no files are read."""
    lines = ["[general]", f"status_path = {json.dumps(status_path.rstrip('/') + '/')}", ""]
    for account in ACCOUNTS:
        username, password = creds[account]
        lines += [
            f"[storage {account}]",
            'type = "caldav"',
            f"url = {json.dumps(urls[account])}",
            f"username = {json.dumps(username)}",
            f"password = {json.dumps(password)}",
            'item_types = ["VEVENT"]',
            "",
        ]
    collections = [[name, fastmail_id, icloud_id] for name, fastmail_id, icloud_id in pairs]
    lines += [
        "[pair calendars]",
        'a = "fastmail"',
        'b = "icloud"',
        # One line, as vdirsyncer's parser needs.
        f"collections = {json.dumps(collections)}",
    ]
    if metadata:
        # Also sync each calendar's name and colour (sync.metadata in config.yaml).
        lines.append('metadata = ["displayname", "color"]')
    lines += [f"conflict_resolution = {json.dumps(CONFLICT_RULE[conflict])}", ""]
    return "\n".join(lines)


def write_private(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        config = load_config()
        creds = load_credentials()
        pairs = check_calendars(config.calendars)
    except SettingsError as err:
        print(f"CONFIGURATION ERROR: {err.problem}", file=sys.stderr)
        print(f"  fix: {err.fix}", file=sys.stderr)
        sys.exit(78)
    text = render(config.urls, creds, pairs, config.conflict, config.metadata, status_dir())
    write_private(sys.argv[1], text)


if __name__ == "__main__":
    main()
