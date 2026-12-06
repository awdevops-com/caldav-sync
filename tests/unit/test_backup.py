"""Unit tests for scripts/backup.py: the files it writes, when it runs, and
that a failed or old backup never leaves a misleading folder behind."""
import datetime
import os
import stat
import unittest

from support import CalDAVTestCase, event_ics, run_main  # must come first: it sets up sys.path

import backup  # noqa: E402

UTC = datetime.timezone.utc
NOW = datetime.datetime(2027, 1, 2, 3, 4, 5, tzinfo=UTC)


def run_backup(args, now=NOW):
    return run_main(_Main(now), args)


class _Main:
    """Lets run_main call backup.main with a fixed clock."""

    def __init__(self, now):
        self.now = now

    def main(self):
        backup.main(now=self.now)


class MergeTests(unittest.TestCase):
    def test_events_are_merged_into_one_calendar_with_each_time_zone_once(self):
        text, count = backup.merge([event_ics("u1", "One"), event_ics("u2", "Two")])
        self.assertEqual(count, 2)
        self.assertTrue(text.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertTrue(text.endswith("END:VCALENDAR\r\n"))
        self.assertEqual(text.count("BEGIN:VCALENDAR"), 1)
        self.assertEqual(text.count("BEGIN:VTIMEZONE"), 1)
        self.assertEqual(text.count("BEGIN:VEVENT"), 2)
        self.assertIn("SUMMARY:One", text)
        self.assertIn("SUMMARY:Two", text)

    def test_nested_components_and_folded_lines_are_kept_intact(self):
        text, _ = backup.merge([event_ics("u1", "One")])
        self.assertIn("BEGIN:STANDARD\r\n", text)
        self.assertIn("END:STANDARD\r\n", text)
        self.assertIn("folded\r\n  onto a second line", text)

    def test_source_calendar_headers_are_replaced(self):
        text, _ = backup.merge([event_ics("u1", "One")])
        self.assertNotIn("PRODID:-//fake//EN", text)
        self.assertEqual(text.count("VERSION:2.0"), 1)

    def test_an_empty_calendar_still_gives_a_valid_file(self):
        text, count = backup.merge([])
        self.assertEqual(count, 0)
        self.assertEqual(text, "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//caldav-sync//backup//EN\r\nEND:VCALENDAR\r\n")


class BackupRunTests(CalDAVTestCase):
    def folders(self):
        return sorted(os.listdir(self.backup_dir))

    def test_backup_writes_one_file_per_calendar_and_account(self):
        code, out, err = run_backup([])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.folders(), ["20270102T030405Z"])
        folder = os.path.join(self.backup_dir, "20270102T030405Z")
        self.assertEqual(sorted(os.listdir(folder)), ["work-fastmail.ics", "work-icloud.ics"])
        with open(os.path.join(folder, "work-icloud.ics"), newline="") as f:
            text = f.read()
        self.assertIn("SUMMARY:Event A", text)
        self.assertIn("SUMMARY:Event B", text)
        self.assertIn("4 events in 2 calendar files", out)

    def test_backup_files_are_private(self):
        run_backup([])
        folder = os.path.join(self.backup_dir, "20270102T030405Z")
        self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)
        for name in os.listdir(folder):
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(folder, name)).st_mode), 0o600)

    def test_if_due_skips_when_the_newest_backup_is_recent(self):
        run_backup([])
        code, out, _ = run_backup(["--if-due"], now=NOW + datetime.timedelta(hours=23))
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertEqual(len(self.folders()), 1)

    def test_if_due_runs_once_the_interval_has_passed(self):
        run_backup([])
        run_backup(["--if-due"], now=NOW + datetime.timedelta(hours=24))
        self.assertEqual(len(self.folders()), 2)

    def test_if_due_does_nothing_when_backups_are_disabled(self):
        self.write_config(backup={"enabled": False})
        code, _, _ = run_backup(["--if-due"])
        self.assertEqual(code, 0)
        self.assertEqual(self.folders(), [])

    def test_only_the_newest_backups_are_kept(self):
        self.write_config(backup={"keep": 2})
        for hours in range(4):
            run_backup([], now=NOW + datetime.timedelta(hours=hours))
        self.assertEqual(self.folders(), ["20270102T050405Z", "20270102T060405Z"])

    def test_unrelated_files_in_the_backup_folder_are_left_alone(self):
        self.write_config(backup={"keep": 1})
        notes = os.path.join(self.backup_dir, "my-notes.txt")
        with open(notes, "w") as f:
            f.write("keep me")
        run_backup([])
        run_backup([], now=NOW + datetime.timedelta(hours=1))
        self.assertTrue(os.path.exists(notes))

    def test_backs_up_from_a_server_that_needs_well_known(self):
        self.server.root_not_found = True
        code, out, err = run_backup([])
        self.assertEqual(code, 0, err)
        self.assertIn("4 events in 2 calendar files", out)

    def test_a_failed_backup_leaves_no_folder_and_exits_1(self):
        self.server.report_fails = True
        code, _, err = run_backup([])
        self.assertEqual(code, 1)
        self.assertIn("backup failed", err)
        self.assertEqual(self.folders(), [])

    def test_a_failed_backup_keeps_the_older_backups(self):
        run_backup([])
        self.server.report_fails = True
        run_backup([], now=NOW + datetime.timedelta(days=1))
        self.assertEqual(self.folders(), ["20270102T030405Z"])

    def test_wrong_password_is_reported(self):
        self.write_credentials(password="wrong")
        code, _, err = run_backup([])
        self.assertEqual(code, 1)
        self.assertIn("HTTP 401", err)

    def test_placeholder_calendar_ids_are_reported(self):
        self.write_config(calendars=[{"name": "work", "fastmail": "REPLACE-a", "icloud": "REPLACE-b"}])
        code, _, err = run_backup([])
        self.assertEqual(code, 1)
        self.assertIn("REPLACE", err)

    def test_unknown_arguments_show_usage(self):
        code, _, err = run_backup(["--now"])
        self.assertEqual(code, 1)
        self.assertIn("Usage", err)


if __name__ == "__main__":
    unittest.main()
