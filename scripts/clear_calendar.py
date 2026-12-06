#!/usr/bin/env python3
"""Delete every event in ONE CalDAV calendar. This cannot be undone.

Usage (inside the container):
    clear-calendar icloud CALENDAR_ID [--yes] [--force]
    clear-calendar fastmail CALENDAR_ID [--yes] [--force] --allow-fastmail

The account's server URL and credentials come from the settings files.
CALENDAR_ID is the ID printed by list-calendars. Without --yes the script only
counts the events and exits. The calendar itself is kept, so its ID in
config/config.yaml stays valid.

Run this BEFORE the first sync, or after `docker compose down -v`.
vdirsyncer remembers what it synced last time: if events are deleted on one
side after a sync, the next sync deletes them from the other side too. So once
sync state exists, the script refuses to delete unless --force is given.

Fastmail is the source of truth, so clearing a Fastmail calendar also needs
--allow-fastmail.
"""
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

from list_calendars import CALDAV, DAV, DavError, auth_header, calendar_url, find_calendar_home, propfind
from settings import ACCOUNTS, SettingsError, load_config, load_credentials, status_dir

FLAGS = ("--yes", "--force", "--allow-fastmail")


def sync_has_run():
    """True if vdirsyncer has saved sync state, i.e. at least one sync ran."""
    for _, _, files in os.walk(status_dir()):
        if files:
            return True
    return False


def assert_is_calendar(url, auth):
    root, _ = propfind(url, auth, "<d:resourcetype/>", "0")
    if root.find(f".//{DAV}resourcetype/{CALDAV}calendar") is None:
        raise DavError(f"{url} is not a calendar. Check the ID with list-calendars.")


def list_events(url, auth):
    """Return the URLs of the event resources in a calendar.

    Child collections end in "/" and the calendar itself is the first response,
    so anything else is an event.
    """
    root, final = propfind(url, auth, "<d:resourcetype/>", "1")
    own_path = urllib.parse.urlsplit(final).path.rstrip("/")
    events = []
    for response in root.findall(DAV + "response"):
        href = (response.findtext(DAV + "href") or "").strip()
        if not href or href.endswith("/"):
            continue
        if urllib.parse.urlsplit(href).path.rstrip("/") == own_path:
            continue
        events.append(urllib.parse.urljoin(final, href))
    return events


def delete(url, auth):
    req = urllib.request.Request(url, method="DELETE", headers={"Authorization": auth})
    try:
        with urllib.request.urlopen(req, timeout=30):
            return None
    except urllib.error.HTTPError as err:
        return f"HTTP {err.code}"
    except urllib.error.URLError as err:
        return f"cannot reach server: {err.reason}"


def main():
    args = sys.argv[1:]
    flags = {a for a in args if a in FLAGS}
    args = [a for a in args if a not in FLAGS]
    if len(args) != 2 or args[0] not in ACCOUNTS:
        sys.exit(__doc__)
    account, cal_id = args
    confirm = "--yes" in flags

    if account == "fastmail" and "--allow-fastmail" not in flags:
        sys.exit(
            "Refusing to clear a Fastmail calendar: Fastmail is the source of truth.\n"
            "If you really mean it, add --allow-fastmail."
        )
    if confirm and sync_has_run() and "--force" not in flags:
        sys.exit(
            "Refusing to delete: a sync has already run, so deleting these events would\n"
            "also delete them from the other side at the next sync.\n"
            "To start over instead, run `docker compose down -v` first (this forgets the\n"
            "sync state). To delete anyway and let the deletes propagate, add --force."
        )

    try:
        config = load_config()
        username, password = load_credentials()[account]
    except SettingsError as err:
        sys.exit(f"{err.problem}. Fix: {err.fix}")
    auth = auth_header(username, password)

    try:
        url = calendar_url(find_calendar_home(config.urls[account], auth), cal_id)
        assert_is_calendar(url, auth)
        events = list_events(url, auth)
    except DavError as err:
        sys.exit(str(err))

    print(f"{len(events)} event(s) in calendar '{cal_id}'.")
    if not confirm:
        print("Dry run: nothing deleted. Re-run with --yes to delete them all.")
        return

    failures = []
    for event_url in events:
        error = delete(event_url, auth)
        if error:
            failures.append((event_url, error))
    print(f"Deleted {len(events) - len(failures)} of {len(events)}.")
    for event_url, error in failures:
        print(f"FAILED {error}: {event_url}", file=sys.stderr)
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
