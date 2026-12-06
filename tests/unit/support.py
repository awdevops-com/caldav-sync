"""Shared helpers for the unit tests: a fake CalDAV server and a way to run a
script's main() with arguments and capture its output."""
import base64
import io
import os
import shutil
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from xml.sax.saxutils import escape

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

USER = "u@example.com"
PASSWORD = "p"


def event_ics(uid, summary):
    """A one-event calendar, as a CalDAV server returns it, with a time zone."""
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//fake//EN\r\n"
        "BEGIN:VTIMEZONE\r\nTZID:Europe/London\r\n"
        "BEGIN:STANDARD\r\nDTSTART:19701025T020000\r\nTZOFFSETFROM:+0100\r\nTZOFFSETTO:+0000\r\nEND:STANDARD\r\n"
        "END:VTIMEZONE\r\n"
        f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTART;TZID=Europe/London:20270101T090000\r\n"
        f"SUMMARY:{summary}\r\nDESCRIPTION:a long line that the server has folded\r\n  onto a second line\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n"
    )


def parent_of(path):
    return path.rstrip("/").rsplit("/", 1)[0] + "/"


class FakeCalDAV:
    """A tiny CalDAV server: PROPFIND, REPORT and DELETE, Basic auth, an optional
    redirect from '/' (like iCloud's per-account hosts). POSTs are recorded in
    `pings`, standing in for a monitoring service.

    Tree:  /cal/work/ (VEVENT calendar) with events a.ics, b.ics and a
    sub-collection sub/;  /cal/reminders/ (VTODO calendar);  /cal/inbox/
    (a collection that is not a calendar).
    """

    def __init__(self):
        self.nodes = {
            "/": {"principal": "/principal/"},
            "/r/": {"principal": "/principal/"},
            "/principal/": {"home": "/cal/"},
            "/cal/": {"collection": True},
            "/cal/inbox/": {"collection": True},
            "/cal/work/": {"collection": True, "calendar": True, "name": "Work", "comps": ["VEVENT"]},
            "/cal/work/sub/": {"collection": True},
            "/cal/work/a.ics": {"item": True, "data": event_ics("uid-a", "Event A")},
            "/cal/work/b.ics": {"item": True, "data": event_ics("uid-b", "Event B")},
            "/cal/reminders/": {"collection": True, "calendar": True, "name": "Reminders", "comps": ["VTODO"]},
        }
        self.redirect_root = False
        # When True, the requested collection is reported without its trailing
        # slash, as some servers do. The client must not treat it as an event.
        self.bare_self_href = False
        self.forbidden = set()
        self.deleted = []
        self.pings = []           # (path, body) of every POST
        # Like Fastmail: no CalDAV answer at "/" (404); /.well-known/caldav
        # redirects to where the principal can be found.
        self.root_not_found = False
        self.report_fails = False  # REPORT answers 500, to test failed backups
        self.base_url = None
        self._server = None

    def multistatus(self, paths, requested=None):
        parts = [
            '<?xml version="1.0" encoding="utf-8"?>'
            '<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
        ]
        for path in paths:
            node = self.nodes[path]
            href = path
            if self.bare_self_href and path == requested:
                href = path.rstrip("/")
            rtype = ""
            if node.get("collection"):
                rtype += "<d:collection/>"
            if node.get("calendar"):
                rtype += "<c:calendar/>"
            props = f"<d:resourcetype>{rtype}</d:resourcetype>"
            if "name" in node:
                props += f"<d:displayname>{escape(node['name'])}</d:displayname>"
            if "comps" in node:
                comps = "".join(f'<c:comp name="{c}"/>' for c in node["comps"])
                props += f"<c:supported-calendar-component-set>{comps}</c:supported-calendar-component-set>"
            if "principal" in node:
                props += f"<d:current-user-principal><d:href>{node['principal']}</d:href></d:current-user-principal>"
            if "home" in node:
                props += f"<c:calendar-home-set><d:href>{node['home']}</d:href></c:calendar-home-set>"
            parts.append(
                f"<d:response><d:href>{escape(href)}</d:href><d:propstat>"
                f"<d:prop>{props}</d:prop><d:status>HTTP/1.1 200 OK</d:status>"
                "</d:propstat></d:response>"
            )
        parts.append("</d:multistatus>")
        return "".join(parts).encode()

    def start(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _auth_ok(self):
                expected = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
                return self.headers.get("Authorization") == expected

            def _drain(self):
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)

            def _reply(self, code, body=b"", headers=None):
                self.send_response(code)
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_PROPFIND(self):
                self._drain()
                if not self._auth_ok():
                    return self._reply(401, headers={"WWW-Authenticate": 'Basic realm="fake"'})
                path = self.path.split("?")[0]
                if path == "/" and fake.redirect_root:
                    return self._reply(301, headers={"Location": "/r/"})
                if fake.root_not_found:
                    if path == "/":
                        return self._reply(404)
                    if path == "/.well-known/caldav":
                        return self._reply(301, headers={"Location": "/r/"})
                if path not in fake.nodes:
                    return self._reply(404)
                paths = [path]
                if self.headers.get("Depth", "0") == "1":
                    paths += [p for p in fake.nodes if parent_of(p) == path and p != path]
                self._reply(207, fake.multistatus(paths, requested=path), {"Content-Type": "application/xml"})

            def do_REPORT(self):
                self._drain()
                if not self._auth_ok():
                    return self._reply(401)
                if fake.report_fails:
                    return self._reply(500)
                path = self.path.split("?")[0]
                if path not in fake.nodes:
                    return self._reply(404)
                parts = ['<?xml version="1.0" encoding="utf-8"?>'
                         '<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">']
                for child, node in fake.nodes.items():
                    if parent_of(child) == path and "data" in node:
                        parts.append(
                            f"<d:response><d:href>{escape(child)}</d:href><d:propstat><d:prop>"
                            f'<d:getetag>"1"</d:getetag><c:calendar-data>{escape(node["data"])}</c:calendar-data>'
                            "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
                        )
                parts.append("</d:multistatus>")
                self._reply(207, "".join(parts).encode(), {"Content-Type": "application/xml"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length).decode() if length else ""
                fake.pings.append((self.path, body))
                self._reply(404 if self.path.startswith("/missing") else 200)

            def do_DELETE(self):
                self._drain()
                if not self._auth_ok():
                    return self._reply(401)
                path = self.path
                if path in fake.forbidden:
                    return self._reply(403)
                if path not in fake.nodes:
                    return self._reply(404)
                del fake.nodes[path]
                fake.deleted.append(path)
                self._reply(204)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}/"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def stop(self):
        self._server.shutdown()
        self._server.server_close()


def run_main(module, argv):
    """Run module.main() with argv. Returns (exit_code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(sys, "argv", ["prog"] + argv), redirect_stdout(out), redirect_stderr(err):
        try:
            module.main()
            code = 0
        except SystemExit as exc:
            if isinstance(exc.code, int):
                code = exc.code
            else:
                code = 0 if exc.code is None else 1
                if exc.code is not None:
                    err.write(str(exc.code) + "\n")
    return code, out.getvalue(), err.getvalue()


class CalDAVTestCase(unittest.TestCase):
    """Starts a fake server and writes settings files that point at it.

    Each test gets its own config.yaml and credentials.yaml in a temporary
    folder, and the scripts are pointed at them through the environment.
    """

    def setUp(self):
        self.server = FakeCalDAV()
        self.server.start()
        self.addCleanup(self.server.stop)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.config_file = os.path.join(self.tmp, "config.yaml")
        self.credentials_file = os.path.join(self.tmp, "credentials.yaml")
        self.status_dir = os.path.join(self.tmp, "status")  # absent: no sync has run
        self.backup_dir = os.path.join(self.tmp, "backups")
        os.mkdir(self.backup_dir)
        env = mock.patch.dict(os.environ, {
            "CALDAV_CONFIG_FILE": self.config_file,
            "CALDAV_CREDENTIALS_FILE": self.credentials_file,
            "CALDAV_STATUS_DIR": self.status_dir,
            "CALDAV_BACKUP_DIR": self.backup_dir,
            "CALDAV_ALLOW_HTTP": "1",  # the fake server is plain http
        })
        env.start()
        self.addCleanup(env.stop)
        self.write_config()
        self.write_credentials()

    def write_config(self, url=None, calendars=None, **sections):
        """Write config.yaml. By default both accounts point at the fake server.
        Extra keyword arguments become top-level sections, e.g. backup={...}."""
        url = url or self.server.base_url
        calendars = calendars if calendars is not None else [
            {"name": "work", "fastmail": "work", "icloud": "work"},
        ]
        config = {
            "accounts": {"fastmail": {"url": url}, "icloud": {"url": url}},
            "calendars": calendars,
            "sync": {"conflict_resolution": "fastmail"},
        }
        config.update(sections)
        with open(self.config_file, "w") as f:
            yaml.safe_dump(config, f)

    def write_credentials(self, password=PASSWORD):
        creds = {
            "fastmail": {"username": USER, "app_password": password},
            "icloud": {"username": USER, "app_password": password},
        }
        with open(self.credentials_file, "w") as f:
            yaml.safe_dump(creds, f)
