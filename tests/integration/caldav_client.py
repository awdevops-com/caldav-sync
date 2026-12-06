#!/usr/bin/env python3
"""Test helper for the integration tests: edits calendars on the local
Radicale test server. Standard library only; runs inside a python:3.12 container.

  mkcal USER PASSWORD CALENDAR
  put USER PASSWORD CALENDAR UID SUMMARY
  edit USER PASSWORD CALENDAR UID SUMMARY
  rm USER PASSWORD CALENDAR UID
  show USER PASSWORD CALENDAR        # prints the SUMMARY of every event, sorted

Exits non-zero if the server rejects a request.
"""
import base64
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

BASE = "http://radicale:5232"
DAV = "{DAV:}"
PROPFIND_BODY = (
    b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:getetag/></d:prop></d:propfind>'
)
MKCALENDAR_BODY = (
    '<?xml version="1.0"?><C:mkcalendar xmlns:C="urn:ietf:params:xml:ns:caldav" xmlns="DAV:">'
    "<set><prop><resourcetype><collection/><C:calendar/></resourcetype>"
    "<displayname>{name}</displayname>"
    '<C:supported-calendar-component-set><C:comp name="VEVENT"/></C:supported-calendar-component-set>'
    "</prop></set></C:mkcalendar>"
)


def request(method, path, user, password, body=None, content_type=None, depth=None):
    req = urllib.request.Request(BASE + path, data=body, method=method)
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    req.add_header("Authorization", "Basic " + token)
    if content_type:
        req.add_header("Content-Type", content_type)
    if depth is not None:
        req.add_header("Depth", depth)
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def must(status, what):
    if not 200 <= status < 300:
        sys.exit(f"{what}: server returned HTTP {status}")


def ics(uid, summary):
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//test//EN\r\n"
        "BEGIN:VEVENT\r\n"
        f"UID:{uid}\r\nDTSTAMP:20260101T000000Z\r\n"
        "DTSTART:20270103T100000Z\r\nDTEND:20270103T110000Z\r\n"
        f"SUMMARY:{summary}\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n"
    ).encode()


def events(user, password, calendar):
    """Yield (href, text) for every event in a calendar."""
    status, body = request("PROPFIND", f"/{user}/{calendar}/", user, password, PROPFIND_BODY, "application/xml", "1")
    must(status, "list calendar")
    for response in ET.fromstring(body).findall(DAV + "response"):
        href = response.findtext(DAV + "href") or ""
        if href.endswith("/"):
            continue
        status, text = request("GET", href, user, password)
        must(status, f"read {href}")
        yield href, text.decode()


def find(user, password, calendar, uid):
    for href, text in events(user, password, calendar):
        if f"UID:{uid}" in [line.strip() for line in text.splitlines()]:
            return href
    sys.exit(f"no event with UID {uid} in {calendar}")


def summary_of(text):
    for line in text.splitlines():
        if line.startswith("SUMMARY:"):
            return line[len("SUMMARY:"):]
    return ""


# The short names the tests use, and the logins they map to on the test server
# (radicale/users). The sync's config.yaml requires email-style usernames.
LOGINS = {"fm": "fm@example.com", "ic": "ic@example.com"}


def main(argv):
    command, user, password, calendar = argv[0], LOGINS[argv[1]], argv[2], argv[3]
    if command == "mkcal":
        status, _ = request("MKCALENDAR", f"/{user}/{calendar}/", user, password,
                            MKCALENDAR_BODY.format(name=calendar).encode(), "application/xml")
        must(status, "create calendar")
    elif command == "put":
        uid, summary = argv[4], argv[5]
        status, _ = request("PUT", f"/{user}/{calendar}/{uid}.ics", user, password,
                            ics(uid, summary), "text/calendar")
        must(status, "create event")
    elif command == "edit":
        uid, summary = argv[4], argv[5]
        href = find(user, password, calendar, uid)
        status, _ = request("PUT", href, user, password, ics(uid, summary), "text/calendar")
        must(status, "edit event")
    elif command == "rm":
        href = find(user, password, calendar, argv[4])
        status, _ = request("DELETE", href, user, password)
        must(status, "delete event")
    elif command == "show":
        for _, text in sorted(events(user, password, calendar), key=lambda e: summary_of(e[1])):
            print(summary_of(text))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
