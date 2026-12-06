#!/usr/bin/env python3
"""List the CalDAV calendars on an account, with the IDs vdirsyncer needs.

Usage (inside the container):
    list-calendars fastmail|icloud

Reads the server URL and credentials for that account from the settings files.
Prints one line per calendar: display name, supported components, and the
ID (last URL segment) to put in `calendars:` in config/config.yaml.
"""
import base64
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from settings import ACCOUNTS, SettingsError, load_config, load_credentials

DAV = "{DAV:}"
CALDAV = "{urn:ietf:params:xml:ns:caldav}"

PROPFIND_BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
    "<d:prop>{}</d:prop></d:propfind>"
)


WELL_KNOWN = "/.well-known/caldav"


class DavError(Exception):
    """A CalDAV request failed. The message says what to check. `status` is the
    HTTP status code, or None when the request got no HTTP answer."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class KeepMethodOnRedirect(urllib.request.HTTPRedirectHandler):
    """urllib refuses to follow redirects for non-GET methods. iCloud redirects
    to a per-account host, so re-send the same request, with auth, to it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return urllib.request.Request(
            newurl, data=req.data, method=req.get_method(), headers=dict(req.headers)
        )


def dav_request(url, auth, method, body, depth):
    """Send a WebDAV request. Returns (parsed XML, final URL). Raises DavError."""
    req = urllib.request.Request(
        url,
        data=body.encode(),
        method=method,
        headers={"Authorization": auth, "Depth": depth, "Content-Type": "application/xml; charset=utf-8"},
    )
    opener = urllib.request.build_opener(KeepMethodOnRedirect)
    try:
        with opener.open(req, timeout=60) as resp:
            return ET.fromstring(resp.read()), resp.geturl()
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise DavError(f"{url}: HTTP {err.code}. Check the username and app password.", err.code)
        raise DavError(f"{url}: HTTP {err.code}. Check the URL or calendar ID.", err.code)
    except urllib.error.URLError as err:
        raise DavError(f"Cannot reach {url}: {err.reason}. Check the server URL and your network.")
    except ET.ParseError as err:
        raise DavError(f"{url}: the server sent a reply that is not valid XML ({err}).")


def propfind(url, auth, props, depth):
    return dav_request(url, auth, "PROPFIND", PROPFIND_BODY.format(props), depth)


def find_href(root, tag, what):
    href = root.findtext(f".//{tag}/{DAV}href")
    if not href:
        raise DavError(f"Server did not return {what}. Check the server URL.")
    return href.strip()


def auth_header(username, password):
    return "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()


def find_principal(server, auth):
    """Return the URL of the user's principal.

    Asks the configured URL first. Some servers, Fastmail among them, don't
    answer CalDAV at their root, so then fall back to the standard discovery
    address /.well-known/caldav (RFC 6764), as vdirsyncer itself does."""
    try:
        root, url = propfind(server, auth, "<d:current-user-principal/>", "0")
        return urllib.parse.urljoin(url, find_href(root, DAV + "current-user-principal", "a principal"))
    except DavError as first:
        if first.status in (401, 403):
            raise  # a wrong password stays wrong at any address
        well_known = urllib.parse.urljoin(server, WELL_KNOWN)
        try:
            root, url = propfind(well_known, auth, "<d:current-user-principal/>", "0")
            return urllib.parse.urljoin(url, find_href(root, DAV + "current-user-principal", "a principal"))
        except DavError as second:
            if second.status in (401, 403):
                raise
            raise DavError(f"{first} {WELL_KNOWN} did not work either ({second}).", first.status)


def find_calendar_home(server, auth):
    """Return the URL of the account's calendar home (the folder holding calendars)."""
    # Find the user's principal, then the calendar home beneath it.
    principal = find_principal(server, auth)
    root, url = propfind(principal, auth, "<c:calendar-home-set/>", "0")
    return urllib.parse.urljoin(
        url, find_href(root, CALDAV + "calendar-home-set", "a calendar home")
    )


def calendar_url(home, cal_id):
    """URL of the calendar with this ID (the last URL segment list-calendars prints)."""
    base = home if home.endswith("/") else home + "/"
    return urllib.parse.urljoin(base, urllib.parse.quote(cal_id) + "/")


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ACCOUNTS:
        sys.exit(__doc__)
    try:
        config = load_config()
        username, password = load_credentials()[sys.argv[1]]
    except SettingsError as err:
        sys.exit(f"{err.problem}. Fix: {err.fix}")
    try:
        list_calendars(config.urls[sys.argv[1]], auth_header(username, password))
    except DavError as err:
        sys.exit(str(err))


def list_calendars(server, auth):
    home = find_calendar_home(server, auth)

    # List everything in the calendar home.
    root, _ = propfind(
        home,
        auth,
        "<d:displayname/><d:resourcetype/><c:supported-calendar-component-set/>",
        "1",
    )
    print("NAME\tCOMPONENTS\tID")
    for response in root.findall(DAV + "response"):
        href = response.findtext(DAV + "href", default="")
        props = next(
            (
                p.find(DAV + "prop")
                for p in response.findall(DAV + "propstat")
                if " 200 " in (p.findtext(DAV + "status") or "")
            ),
            None,
        )
        if props is None or props.find(f"{DAV}resourcetype/{CALDAV}calendar") is None:
            continue  # skip inboxes, outboxes and other non-calendar collections
        name = props.findtext(DAV + "displayname") or "(unnamed)"
        comps = ",".join(
            c.get("name", "")
            for c in props.findall(f"{CALDAV}supported-calendar-component-set/{CALDAV}comp")
        )
        cid = urllib.parse.unquote(href.rstrip("/").rsplit("/", 1)[-1])
        print(f"{name}\t{comps or '-'}\t{cid}")


if __name__ == "__main__":
    main()
