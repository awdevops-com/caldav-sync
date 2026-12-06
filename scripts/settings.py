"""Loads the two YAML files that drive the sync.

  config/config.yaml        accounts (server URLs), calendar pairs, sync, backup and monitoring options
  config/credentials.yaml   usernames and app passwords for both accounts

Paths can be overridden with CALDAV_CONFIG_FILE and CALDAV_CREDENTIALS_FILE
(the tests use this). Requires PyYAML.

Server and monitoring URLs must use https://, so app passwords are never sent
unencrypted. CALDAV_ALLOW_HTTP=1 lifts that, for the local test servers only.
"""
import os
import re
import sys
from dataclasses import dataclass, field

import yaml

DEFAULT_CONFIG_PATH = "/config/config.yaml"
DEFAULT_CREDENTIALS_PATH = "/config/credentials.yaml"
DEFAULT_INTERVAL_SECONDS = 900  # sync.interval_seconds: 15 minutes
ACCOUNTS = ("fastmail", "icloud")
CONFLICT_CHOICES = ("fastmail", "icloud")
# vdirsyncer keeps its sync state here (see render_config.py). Its presence
# means at least one sync has run.
DEFAULT_STATUS_DIR = "/data/status"
# A pair's name is vdirsyncer's key for that pair's sync state, and part of
# the backup file names, so keep it to safe characters.
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class SettingsError(Exception):
    """A problem with the settings. `fix` says what the user should do."""

    def __init__(self, problem, fix):
        super().__init__(problem)
        self.problem = problem
        self.fix = fix


@dataclass
class BackupSettings:
    enabled: bool = True
    interval_hours: int = 24
    keep: int = 14


@dataclass
class Config:
    urls: dict
    calendars: list
    conflict: str = "fastmail"
    metadata: bool = True
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS
    backup: BackupSettings = field(default_factory=BackupSettings)
    ping_url: str = None  # monitoring.ping_url, or None when not set


def status_dir():
    return os.environ.get("CALDAV_STATUS_DIR", DEFAULT_STATUS_DIR)


def http_allowed():
    return os.environ.get("CALDAV_ALLOW_HTTP") == "1"


def check_url(url, where):
    """Require an https:// URL (or http:// when CALDAV_ALLOW_HTTP=1)."""
    if not isinstance(url, str) or not url.strip():
        raise SettingsError(f"{where} is missing", f"set {where}")
    url = url.strip()
    if url.startswith("https://"):
        return url
    if url.startswith("http://"):
        if http_allowed():
            return url
        raise SettingsError(
            f"{where} uses http://, which would send the app password unencrypted",
            "use the https:// address",
        )
    raise SettingsError(f"{where} is not a web address", f"set {where} to an https:// address")


def _read_yaml(path, what, fix):
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except FileNotFoundError:
        raise SettingsError(f"{what} not found at {path}", fix)
    except yaml.YAMLError as err:
        raise SettingsError(f"{what} is not valid YAML ({path}): {err}", "fix the syntax, then retry")
    if not isinstance(data, dict):
        raise SettingsError(f"{what} must be a mapping of settings", fix)
    return data


def _text(value):
    return isinstance(value, str) and value.strip() != ""


def _credentials_data():
    fix = "copy config/example.credentials.yaml to config/credentials.yaml and fill it in (README, Setup, step 2)"
    return _read_yaml(os.environ.get("CALDAV_CREDENTIALS_FILE", DEFAULT_CREDENTIALS_PATH), "credentials file", fix)


def load_credentials():
    """Return {account: (username, app_password)} for both accounts."""
    data = _credentials_data()
    result = {}
    for account in ACCOUNTS:
        entry = data.get(account)
        if not isinstance(entry, dict):
            raise SettingsError(f"credentials file has no '{account}' section", f"add a '{account}:' section with username and app_password")
        for key in ("username", "app_password"):
            value = entry.get(key)
            if value is None or (isinstance(value, str) and not value.strip()):
                raise SettingsError(
                    f"'{account}.{key}' is missing or empty in the credentials file",
                    f"set {account}.{key}; put the value in single quotes if it contains special characters",
                )
            if not isinstance(value, str):
                # YAML reads an all-digit value as a number and drops any leading zeros.
                raise SettingsError(f"'{account}.{key}' must be text, not a number", "put the value in single quotes")
            if "REPLACE" in value:
                raise SettingsError(f"'{account}.{key}' still has a REPLACE placeholder", f"put the real {key} in place of the placeholder")
        username = entry["username"].strip()
        if "@" not in username:
            raise SettingsError(f"'{account}.username' is not an email address", "use the full address, e.g. you@example.com")
        result[account] = (username, entry["app_password"].strip())
    return result


def _bool(section, key, default, where):
    value = section.get(key, default)
    if not isinstance(value, bool):
        raise SettingsError(f"{where}.{key} must be true or false", f"set {where}.{key} to true or false")
    return value


def _positive_int(section, key, default, where):
    value = section.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SettingsError(f"{where}.{key} must be a whole number of 1 or more", f"set {where}.{key}, e.g. {default}")
    return value


def _mapping(data, key):
    section = data.get(key)
    if section is None:
        return {}
    if not isinstance(section, dict):
        raise SettingsError(f"'{key}' must be a mapping", f"fix the {key} section of config/config.yaml")
    return section


def load_config():
    """Return a Config. Calendars are not checked here, so the lister still
    works before the IDs have been filled in: use check_calendars for that."""
    fix = "copy config/example.config.yaml to config/config.yaml (README, Setup, step 2)"
    data = _read_yaml(os.environ.get("CALDAV_CONFIG_FILE", DEFAULT_CONFIG_PATH), "config file", fix)
    accounts = data.get("accounts")
    if not isinstance(accounts, dict):
        raise SettingsError("config file has no 'accounts' section", "add accounts: with fastmail and icloud urls")
    urls = {}
    for account in ACCOUNTS:
        section = accounts.get(account)
        url = section.get("url") if isinstance(section, dict) else None
        urls[account] = check_url(url, f"accounts.{account}.url")

    calendars = data.get("calendars")
    if calendars is None:
        calendars = []

    sync = _mapping(data, "sync")
    conflict = sync.get("conflict_resolution", "fastmail")
    if conflict not in CONFLICT_CHOICES:
        raise SettingsError(f"sync.conflict_resolution must be one of {', '.join(CONFLICT_CHOICES)}", "set it to fastmail or icloud")
    metadata = _bool(sync, "metadata", True, "sync")
    interval_seconds = _positive_int(sync, "interval_seconds", DEFAULT_INTERVAL_SECONDS, "sync")

    backup_section = _mapping(data, "backup")
    backup = BackupSettings(
        enabled=_bool(backup_section, "enabled", True, "backup"),
        interval_hours=_positive_int(backup_section, "interval_hours", 24, "backup"),
        keep=_positive_int(backup_section, "keep", 14, "backup"),
    )
    ping_url = _mapping(data, "monitoring").get("ping_url")
    if ping_url is None or (isinstance(ping_url, str) and not ping_url.strip()):
        ping_url = None
    else:
        ping_url = check_url(ping_url, "monitoring.ping_url").rstrip("/")
    return Config(urls=urls, calendars=calendars, conflict=conflict, metadata=metadata,
                  interval_seconds=interval_seconds, backup=backup, ping_url=ping_url)


def check_calendars(calendars):
    """Return [(name, fastmail_id, icloud_id)]. Raises SettingsError if the pairs
    are incomplete, still have placeholders, or repeat a name or calendar."""
    fix = "run list-calendars fastmail and list-calendars icloud, then fill in the IDs (README, Setup step 4)"
    if not isinstance(calendars, list) or not calendars:
        raise SettingsError("config file lists no calendars", "add at least one entry under calendars:")
    pairs = []
    for index, entry in enumerate(calendars, start=1):
        if not isinstance(entry, dict):
            raise SettingsError(f"calendar entry {index} is not a mapping", fix)
        values = [entry.get("name"), entry.get("fastmail"), entry.get("icloud")]
        for key, value in zip(("name", "fastmail", "icloud"), values):
            if not _text(value):
                raise SettingsError(f"calendar entry {index} has no '{key}'", fix)
        if any("REPLACE" in str(v) for v in values):
            raise SettingsError(f"calendar entry {index} still has REPLACE placeholders", fix)
        name, fastmail_id, icloud_id = (str(v).strip() for v in values)
        if not NAME_PATTERN.match(name):
            raise SettingsError(
                f"calendar entry {index} has name '{name}', which has characters that are not allowed",
                "use letters, digits, - and _ only, e.g. work or family-events",
            )
        pairs.append((name, fastmail_id, icloud_id))

    for position, label in ((0, "name"), (1, "Fastmail ID"), (2, "iCloud ID")):
        seen = set()
        for pair in pairs:
            if pair[position] in seen:
                raise SettingsError(
                    f"the {label} '{pair[position]}' is used by more than one calendar entry",
                    "give each pair its own name, and pair each calendar only once",
                )
            seen.add(pair[position])
    return pairs


def main():
    """`settings.py sync-interval` prints sync.interval_seconds, for the
    entrypoint's sync loop. Exits 78 with a fix on a settings problem."""
    if sys.argv[1:] != ["sync-interval"]:
        sys.exit("Usage: settings.py sync-interval")
    try:
        print(load_config().interval_seconds)
    except SettingsError as err:
        print(f"CONFIGURATION ERROR: {err.problem}", file=sys.stderr)
        print(f"  fix: {err.fix}", file=sys.stderr)
        sys.exit(78)


if __name__ == "__main__":
    main()
