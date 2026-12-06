#!/usr/bin/env python3
"""Back up every paired calendar, on both accounts, to .ics files.

Usage (inside the container):
    backup            write a backup now (`docker compose run --rm sync backup`)
    backup --if-due   write one only if the newest is older than backup.interval_hours
                      (the sync loop runs this before every sync)

Each backup is a folder named by its UTC time under /backups (the backups/
folder on the host), holding one file per calendar, e.g. work-fastmail.ics.
Each file is a normal calendar file: import it in the Calendar app or in
Fastmail to restore events. Only the newest backup.keep folders are kept.

A backup is written to a hidden folder first and renamed only once every
calendar has been saved, so a folder without a leading dot is always complete.
"""
import datetime
import os
import shutil
import sys
import urllib.parse

from list_calendars import CALDAV, DAV, DavError, auth_header, calendar_url, dav_request, find_calendar_home
from settings import ACCOUNTS, SettingsError, check_calendars, load_config, load_credentials

DEFAULT_BACKUP_DIR = "/backups"
STAMP_FORMAT = "%Y%m%dT%H%M%SZ"

# Ask for every event's data in one request, rather than one GET per event.
REPORT_BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
    "<d:prop><d:getetag/><c:calendar-data/></d:prop>"
    '<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT"/></c:comp-filter></c:filter>'
    "</c:calendar-query>"
)

# Calendar-level properties: replaced by the merged file's own header.
HEADER_PROPERTIES = ("VERSION:", "PRODID:", "CALSCALE:", "METHOD:")


def backup_dir():
    return os.environ.get("CALDAV_BACKUP_DIR", DEFAULT_BACKUP_DIR)


def fetch_events(url, auth):
    """Return the iCalendar text of every event resource in the calendar at url."""
    root, _ = dav_request(url, auth, "REPORT", REPORT_BODY, "1")
    texts = []
    for response in root.findall(DAV + "response"):
        data = response.findtext(f".//{CALDAV}calendar-data")
        if data and data.strip():
            texts.append(data)
    return texts


def components(ics_text):
    """Yield each top-level component (VEVENT, VTIMEZONE, ...) of one
    VCALENDAR as a list of its raw lines. Folded lines are kept as they are."""
    depth = 0
    current = None
    for line in ics_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("BEGIN:"):
            depth += 1
            if depth == 2:
                current = []
        if current is not None:
            current.append(line)
        if upper.startswith("END:"):
            if depth == 2 and current is not None:
                yield current
                current = None
            depth -= 1


def merge(ics_texts):
    """Merge several single-event calendars into one calendar file.

    Time zone definitions are shared by many events, so each TZID is kept once.
    Returns (text, number of VEVENT components)."""
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//caldav-sync//backup//EN"]
    seen_timezones = set()
    events = 0
    for text in ics_texts:
        for comp in components(text):
            kind = comp[0].split(":", 1)[1].strip().upper()
            if kind == "VTIMEZONE":
                tzid = next((l.split(":", 1)[1].strip() for l in comp if l.upper().startswith("TZID")), None)
                if tzid in seen_timezones:
                    continue
                seen_timezones.add(tzid)
            if kind == "VEVENT":
                events += 1
            out.extend(comp)
    out.append("END:VCALENDAR")
    return "\r\n".join(out) + "\r\n", events


def complete_backups(root):
    """Names of finished backup folders, oldest first. Folder names are UTC
    timestamps, so sorting by name sorts by time."""
    if not os.path.isdir(root):
        return []
    names = []
    for name in os.listdir(root):
        if name.startswith("."):
            continue
        try:
            datetime.datetime.strptime(name, STAMP_FORMAT)
        except ValueError:
            continue
        if os.path.isdir(os.path.join(root, name)):
            names.append(name)
    return sorted(names)


def is_due(root, interval_hours, now):
    names = complete_backups(root)
    if not names:
        return True
    newest = datetime.datetime.strptime(names[-1], STAMP_FORMAT).replace(tzinfo=datetime.timezone.utc)
    return now - newest >= datetime.timedelta(hours=interval_hours)


def prune(root, keep):
    """Delete all but the newest `keep` backups, and any unfinished ones."""
    for name in complete_backups(root)[:-keep]:
        shutil.rmtree(os.path.join(root, name), ignore_errors=True)
    for name in os.listdir(root):
        if name.startswith(".partial-"):
            shutil.rmtree(os.path.join(root, name), ignore_errors=True)


def write_backup(root, config, creds, pairs, now):
    """Write one backup folder. Returns (folder path, total events). Raises DavError."""
    stamp = now.strftime(STAMP_FORMAT)
    partial = os.path.join(root, f".partial-{stamp}")
    final = os.path.join(root, stamp)
    os.makedirs(partial, mode=0o700, exist_ok=True)
    total = 0
    try:
        for account in ACCOUNTS:
            username, password = creds[account]
            auth = auth_header(username, password)
            home = find_calendar_home(config.urls[account], auth)
            for name, fastmail_id, icloud_id in pairs:
                cal_id = fastmail_id if account == "fastmail" else icloud_id
                text, count = merge(fetch_events(calendar_url(home, cal_id), auth))
                path = os.path.join(partial, f"{name}-{account}.ics")
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
                total += count
        os.rename(partial, final)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return final, total


def main(now=None):
    args = sys.argv[1:]
    if args not in ([], ["--if-due"]):
        sys.exit(__doc__)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    try:
        config = load_config()
        creds = load_credentials()
        pairs = check_calendars(config.calendars)
    except SettingsError as err:
        sys.exit(f"backup failed: {err.problem}. Fix: {err.fix}")

    root = backup_dir()
    if args == ["--if-due"]:
        if not config.backup.enabled:
            return
        if not is_due(root, config.backup.interval_hours, now):
            return
    if not os.path.isdir(root) or not os.access(root, os.W_OK):
        sys.exit(f"backup failed: cannot write to {root} (the backups/ folder on the host). "
                 "On Linux, run 'sudo chown -R 10001 backups' in the project folder.")
    try:
        folder, total = write_backup(root, config, creds, pairs, now)
    except (DavError, OSError) as err:
        sys.exit(f"backup failed: {err}")
    prune(root, config.backup.keep)
    print(f"backup written: {os.path.basename(folder)} ({total} events in {len(pairs) * len(ACCOUNTS)} calendar files)")


if __name__ == "__main__":
    main()
