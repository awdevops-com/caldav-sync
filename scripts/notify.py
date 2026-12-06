#!/usr/bin/env python3
"""Tell an external monitor how the last sync went.

Usage (the sync loop runs this after every sync):
    notify.py ok|fail [MESSAGE]

If config/config.yaml has monitoring.ping_url, this POSTs to it after a
successful sync, and to ping_url + "/fail" after a failed one, with MESSAGE as
the body. That is the convention of healthchecks.io and compatible services:
they alert you when the pings stop or a failure arrives.

Without a ping URL it does nothing. It never fails the sync: problems are
printed as warnings and the exit code is always 0.
"""
import sys
import urllib.error
import urllib.request

from settings import SettingsError, load_config


def ping(url, message, timeout=10):
    req = urllib.request.Request(
        url, data=message.encode("utf-8", "replace")[:10000], method="POST",
        headers={"Content-Type": "text/plain; charset=utf-8", "User-Agent": "caldav-sync"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            return None
    except urllib.error.HTTPError as err:
        return f"HTTP {err.code}"
    except (urllib.error.URLError, OSError) as err:
        return str(getattr(err, "reason", err))


def main():
    args = sys.argv[1:]
    if not args or args[0] not in ("ok", "fail"):
        sys.exit(__doc__)
    message = " ".join(args[1:])
    try:
        url = load_config().ping_url
    except SettingsError as err:
        print(f"warning: monitoring ping skipped: {err.problem}", file=sys.stderr)
        return
    if not url:
        return
    target = url if args[0] == "ok" else url + "/fail"
    error = ping(target, message)
    if error:
        print(f"warning: monitoring ping failed ({error})", file=sys.stderr)


if __name__ == "__main__":
    main()
