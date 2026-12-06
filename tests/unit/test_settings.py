"""Unit tests for the YAML settings: validation (scripts/settings.py) and the
vdirsyncer config generated from them (scripts/render_config.py)."""
import os
import stat
import tempfile
import unittest
from unittest import mock

import yaml

from support import CalDAVTestCase, run_main  # must come first: it sets up sys.path

import render_config  # noqa: E402
import settings  # noqa: E402

GOOD_CALENDARS = [{"name": "work", "fastmail": "111", "icloud": "222"}]


class LoadCredentialsTests(CalDAVTestCase):
    def write_raw_credentials(self, text):
        with open(self.credentials_file, "w") as f:
            f.write(text)

    def test_valid_credentials_are_loaded_for_both_accounts(self):
        creds = settings.load_credentials()
        self.assertEqual(creds["fastmail"], ("u@example.com", "p"))
        self.assertEqual(creds["icloud"], ("u@example.com", "p"))

    def test_missing_app_password_is_named(self):
        self.write_raw_credentials("fastmail:\n  username: a@b.com\nicloud:\n  username: a@b.com\n  app_password: x\n")
        with self.assertRaises(settings.SettingsError) as ctx:
            settings.load_credentials()
        self.assertIn("fastmail.app_password", ctx.exception.problem)

    def test_username_must_be_an_email_address(self):
        self.write_credentials()
        self.write_raw_credentials(
            "fastmail: {username: notanemail, app_password: x}\n"
            "icloud: {username: a@b.com, app_password: x}\n"
        )
        with self.assertRaises(settings.SettingsError) as ctx:
            settings.load_credentials()
        self.assertIn("not an email address", ctx.exception.problem)

    def test_numeric_password_is_refused_with_a_quoting_hint(self):
        self.write_raw_credentials(
            "fastmail: {username: a@b.com, app_password: 123456}\n"
            "icloud: {username: a@b.com, app_password: x}\n"
        )
        with self.assertRaises(settings.SettingsError) as ctx:
            settings.load_credentials()
        self.assertIn("must be text", ctx.exception.problem)
        self.assertIn("quotes", ctx.exception.fix)

    def test_placeholder_password_is_refused(self):
        self.write_raw_credentials(
            "fastmail: {username: a@b.com, app_password: REPLACE-me}\n"
            "icloud: {username: a@b.com, app_password: x}\n"
        )
        with self.assertRaises(settings.SettingsError) as ctx:
            settings.load_credentials()
        self.assertIn("REPLACE", ctx.exception.problem)

    def test_invalid_yaml_is_reported_not_crashed_on(self):
        self.write_raw_credentials("fastmail: [unclosed\n")
        with self.assertRaises(settings.SettingsError) as ctx:
            settings.load_credentials()
        self.assertIn("not valid YAML", ctx.exception.problem)


class LoadConfigTests(CalDAVTestCase):
    def test_urls_and_conflict_rule_are_read(self):
        config = settings.load_config()
        self.assertEqual(config.urls["fastmail"], self.server.base_url)
        self.assertEqual(config.conflict, "fastmail")

    def test_defaults_sync_metadata_and_back_up_daily(self):
        config = settings.load_config()
        self.assertTrue(config.metadata)
        self.assertEqual((config.backup.enabled, config.backup.interval_hours, config.backup.keep), (True, 24, 14))

    def test_metadata_and_backup_settings_are_read(self):
        self.write_config(sync={"conflict_resolution": "icloud", "metadata": False},
                          backup={"enabled": False, "interval_hours": 6, "keep": 3})
        config = settings.load_config()
        self.assertEqual(config.conflict, "icloud")
        self.assertFalse(config.metadata)
        self.assertEqual((config.backup.enabled, config.backup.interval_hours, config.backup.keep), (False, 6, 3))

    def test_metadata_must_be_true_or_false(self):
        self.write_config(sync={"metadata": "yes please"})
        with self.assertRaises(settings.SettingsError) as ctx:
            settings.load_config()
        self.assertIn("sync.metadata", ctx.exception.problem)

    def test_backup_numbers_must_be_positive_whole_numbers(self):
        for bad in (0, -1, "daily", 1.5, True):
            self.write_config(backup={"keep": bad})
            with self.assertRaises(settings.SettingsError, msg=repr(bad)):
                settings.load_config()

    def test_http_is_refused_outside_tests(self):
        with mock.patch.dict(os.environ, {"CALDAV_ALLOW_HTTP": ""}):
            with self.assertRaises(settings.SettingsError) as ctx:
                settings.load_config()
        self.assertIn("unencrypted", ctx.exception.problem)

    def test_https_is_accepted(self):
        self.write_config(url="https://caldav.example.com/")
        with mock.patch.dict(os.environ, {"CALDAV_ALLOW_HTTP": ""}):
            self.assertEqual(settings.load_config().urls["icloud"], "https://caldav.example.com/")

    def test_bad_conflict_rule_is_refused(self):
        with open(self.config_file, "w") as f:
            yaml.safe_dump({"accounts": {"fastmail": {"url": "https://x/"}, "icloud": {"url": "https://y/"}},
                            "sync": {"conflict_resolution": "both"}}, f)
        with self.assertRaises(settings.SettingsError) as ctx:
            settings.load_config()
        self.assertIn("conflict_resolution", ctx.exception.problem)

    def test_url_must_be_a_web_address(self):
        self.write_config(url="caldav.fastmail.com")
        with self.assertRaises(settings.SettingsError):
            settings.load_config()


class PingUrlTests(CalDAVTestCase):
    def test_no_monitoring_section_means_no_url(self):
        self.assertIsNone(settings.load_config().ping_url)

    def test_an_empty_ping_url_means_no_url(self):
        self.write_config(monitoring={"ping_url": None})
        self.assertIsNone(settings.load_config().ping_url)

    def test_ping_url_is_read_from_the_config_file_without_a_trailing_slash(self):
        self.write_config(monitoring={"ping_url": "https://hc-ping.com/abc/"})
        self.assertEqual(settings.load_config().ping_url, "https://hc-ping.com/abc")

    def test_http_ping_url_is_refused_outside_tests(self):
        self.write_config(url="https://caldav.example.com/", monitoring={"ping_url": "http://hc-ping.com/abc"})
        with mock.patch.dict(os.environ, {"CALDAV_ALLOW_HTTP": ""}):
            with self.assertRaises(settings.SettingsError) as ctx:
                settings.load_config()
        self.assertIn("monitoring.ping_url", ctx.exception.problem)


class SyncIntervalTests(CalDAVTestCase):
    def test_default_is_fifteen_minutes(self):
        self.assertEqual(settings.load_config().interval_seconds, 900)

    def test_a_custom_interval_is_used(self):
        self.write_config(sync={"conflict_resolution": "fastmail", "interval_seconds": 300})
        self.assertEqual(settings.load_config().interval_seconds, 300)

    def test_invalid_intervals_are_refused(self):
        for bad in (0, -60, "15m", 1.5, True):
            with self.subTest(interval=bad):
                self.write_config(sync={"interval_seconds": bad})
                with self.assertRaises(settings.SettingsError) as raised:
                    settings.load_config()
                self.assertIn("sync.interval_seconds", raised.exception.problem)

    def test_sync_interval_command_prints_the_interval(self):
        self.write_config(sync={"interval_seconds": 120})
        code, out, err = run_main(settings, ["sync-interval"])
        self.assertEqual((code, out), (0, "120\n"), err)

    def test_sync_interval_command_reports_a_bad_value_with_the_fix(self):
        self.write_config(sync={"interval_seconds": "soon"})
        code, out, err = run_main(settings, ["sync-interval"])
        self.assertEqual(code, 78)
        self.assertEqual(out, "")
        self.assertIn("CONFIGURATION ERROR: sync.interval_seconds", err)
        self.assertIn("fix:", err)

    def test_sync_interval_command_refuses_other_arguments(self):
        code, _, err = run_main(settings, ["interval"])
        self.assertEqual(code, 1)
        self.assertIn("Usage", err)


class CheckCalendarsTests(unittest.TestCase):
    def test_complete_pairs_are_returned(self):
        self.assertEqual(settings.check_calendars(GOOD_CALENDARS), [("work", "111", "222")])

    def test_no_calendars_is_refused(self):
        with self.assertRaises(settings.SettingsError):
            settings.check_calendars([])

    def test_missing_icloud_id_is_named(self):
        with self.assertRaises(settings.SettingsError) as ctx:
            settings.check_calendars([{"name": "work", "fastmail": "111"}])
        self.assertIn("'icloud'", ctx.exception.problem)

    def test_placeholder_ids_are_refused(self):
        with self.assertRaises(settings.SettingsError) as ctx:
            settings.check_calendars([{"name": "work", "fastmail": "REPLACE-a", "icloud": "222"}])
        self.assertIn("REPLACE", ctx.exception.problem)

    def test_a_repeated_name_is_refused(self):
        with self.assertRaises(settings.SettingsError) as ctx:
            settings.check_calendars(GOOD_CALENDARS + [{"name": "work", "fastmail": "333", "icloud": "444"}])
        self.assertIn("'work' is used by more than one", ctx.exception.problem)

    def test_a_calendar_paired_twice_is_refused(self):
        for twice in ({"name": "home", "fastmail": "111", "icloud": "444"},
                      {"name": "home", "fastmail": "333", "icloud": "222"}):
            with self.assertRaises(settings.SettingsError, msg=twice):
                settings.check_calendars(GOOD_CALENDARS + [twice])

    def test_names_with_unsafe_characters_are_refused(self):
        for name in ("my work", "a/b", "../x", "-x"):
            with self.assertRaises(settings.SettingsError, msg=name):
                settings.check_calendars([{"name": name, "fastmail": "1", "icloud": "2"}])

    def test_names_with_dashes_and_underscores_are_fine(self):
        pairs = settings.check_calendars([{"name": "family-events_2", "fastmail": "1", "icloud": "2"}])
        self.assertEqual(pairs[0][0], "family-events_2")


class RenderTests(unittest.TestCase):
    URLS = {"fastmail": "https://caldav.fastmail.com/", "icloud": "https://caldav.icloud.com/"}
    CREDS = {"fastmail": ("me@fastmail.com", "fm-pass"), "icloud": ("me@icloud.com", "ic-pass")}
    PAIRS = [("work", "111", "222"), ("home", "333", "444")]

    def render(self, conflict="fastmail", metadata=True):
        return render_config.render(self.URLS, self.CREDS, self.PAIRS, conflict, metadata)

    def test_metadata_sync_follows_the_setting(self):
        self.assertIn('metadata = ["displayname", "color"]', self.render(metadata=True))
        self.assertNotIn("metadata", self.render(metadata=False))

    def test_status_path_is_where_clear_calendar_looks_for_sync_state(self):
        self.assertIn(f'status_path = "{settings.DEFAULT_STATUS_DIR}/"', self.render())

    def test_both_storages_carry_their_url_and_credentials(self):
        text = self.render()
        self.assertIn('[storage fastmail]', text)
        self.assertIn('url = "https://caldav.fastmail.com/"', text)
        self.assertIn('username = "me@fastmail.com"', text)
        self.assertIn('password = "fm-pass"', text)
        self.assertIn('password = "ic-pass"', text)

    def test_collections_are_one_line_with_every_pair(self):
        lines = [l for l in self.render().splitlines() if l.startswith("collections")]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].count("["), lines[0].count("]"))
        self.assertIn('["work", "111", "222"]', lines[0])
        self.assertIn('["home", "333", "444"]', lines[0])

    def test_only_events_are_synced(self):
        self.assertEqual(self.render().count('item_types = ["VEVENT"]'), 2)

    def test_conflict_rule_follows_the_setting(self):
        self.assertIn('conflict_resolution = "a wins"', self.render("fastmail"))
        self.assertIn('conflict_resolution = "b wins"', self.render("icloud"))

    def test_no_one_off_seed_settings_are_rendered(self):
        text = self.render()
        self.assertNotIn("read_only", text)
        self.assertNotIn("partial_sync", text)

    def test_render_writes_a_private_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "vdirsyncer.config")
            render_config.write_private(path, self.render())
            mode = stat.S_IMODE(os.stat(path).st_mode)
            self.assertEqual(mode, 0o600)
            with open(path) as f:
                self.assertIn("fm-pass", f.read())


class RenderMainTests(CalDAVTestCase):
    def test_valid_settings_produce_a_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out.config")
            code, _, err = run_main(render_config, [out])
            self.assertEqual(code, 0, err)
            self.assertTrue(os.path.exists(out))

    def test_settings_problem_exits_78_with_a_fix(self):
        self.write_config(calendars=[{"name": "work", "fastmail": "REPLACE-a", "icloud": "REPLACE-b"}])
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out.config")
            code, _, err = run_main(render_config, [out])
            self.assertEqual(code, 78)
            self.assertIn("CONFIGURATION ERROR", err)
            self.assertIn("fix:", err)
            self.assertFalse(os.path.exists(out), "no config must be written when settings are bad")

    def test_bad_ping_url_is_reported_at_startup(self):
        self.write_config(monitoring={"ping_url": "not a url"})
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = run_main(render_config, [os.path.join(tmp, "out.config")])
            self.assertEqual(code, 78)
            self.assertIn("monitoring.ping_url", err)

    def test_missing_credentials_exits_78(self):
        os.remove(self.credentials_file)
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = run_main(render_config, [os.path.join(tmp, "out.config")])
            self.assertEqual(code, 78)
            self.assertIn("credentials file not found", err)


if __name__ == "__main__":
    unittest.main()
