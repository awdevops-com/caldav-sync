"""Unit tests for scripts/clear_calendar.py. These cover the destructive path, so
they check exactly which resources get deleted."""
import os
import unittest

from support import CalDAVTestCase, run_main  # must come first: it sets up sys.path

import clear_calendar  # noqa: E402


class ClearCalendarTests(CalDAVTestCase):
    def clear(self, cal_id="work", extra=(), account="icloud"):
        return run_main(clear_calendar, [account, cal_id, *extra])

    def record_a_sync(self):
        """Leave vdirsyncer-style sync state behind, as after a real sync."""
        folder = os.path.join(self.status_dir, "calendars")
        os.makedirs(folder)
        with open(os.path.join(folder, "work.items"), "w") as f:
            f.write("{}")

    def test_dry_run_counts_events_and_deletes_nothing(self):
        code, out, _ = self.clear()
        self.assertEqual(code, 0)
        self.assertIn("2 event(s)", out)
        self.assertIn("Dry run", out)
        self.assertEqual(self.server.deleted, [])

    def test_yes_deletes_every_event_but_keeps_the_calendar_and_sub_collections(self):
        code, out, err = self.clear(extra=["--yes"])
        self.assertEqual(code, 0, err)
        self.assertIn("Deleted 2 of 2.", out)
        self.assertEqual(self.server.deleted, ["/cal/work/a.ics", "/cal/work/b.ics"])
        self.assertIn("/cal/work/", self.server.nodes)
        self.assertIn("/cal/work/sub/", self.server.nodes)

    def test_calendar_is_never_deleted_even_if_server_omits_its_trailing_slash(self):
        # Without the own-path guard, the calendar would look like an event and
        # the whole calendar would be deleted.
        self.server.bare_self_href = True
        code, _, err = self.clear(extra=["--yes"])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.server.deleted, ["/cal/work/a.ics", "/cal/work/b.ics"])
        self.assertIn("/cal/work/", self.server.nodes)

    def test_unknown_calendar_id_is_rejected_before_anything_is_deleted(self):
        code, _, err = self.clear(cal_id="nope", extra=["--yes"])
        self.assertEqual(code, 1)
        self.assertIn("Check the URL or calendar ID", err)
        self.assertEqual(self.server.deleted, [])

    def test_a_failed_delete_is_reported_and_the_rest_still_run(self):
        self.server.forbidden.add("/cal/work/b.ics")
        code, out, err = self.clear(extra=["--yes"])
        self.assertEqual(code, 1)
        self.assertIn("FAILED HTTP 403", err)
        self.assertIn("Deleted 1 of 2.", out)
        self.assertEqual(self.server.deleted, ["/cal/work/a.ics"])

    def test_wrong_password_deletes_nothing(self):
        self.write_credentials(password="wrong")
        code, _, err = self.clear(extra=["--yes"])
        self.assertEqual(code, 1)
        self.assertIn("Check the username and app password", err)
        self.assertEqual(self.server.deleted, [])

    def test_unknown_account_name_is_refused_before_anything_is_contacted(self):
        code, _, err = self.clear(account="gmail", extra=["--yes"])
        self.assertEqual(code, 1)
        self.assertIn("clear-calendar", err)
        self.assertEqual(self.server.deleted, [])

    def test_clears_a_calendar_on_a_server_that_needs_well_known(self):
        self.server.root_not_found = True
        code, out, err = self.clear(extra=["--yes"])
        self.assertEqual(code, 0, err)
        self.assertIn("Deleted 2 of 2.", out)

    def test_fastmail_is_refused_without_allow_fastmail(self):
        code, _, err = self.clear(account="fastmail", extra=["--yes"])
        self.assertEqual(code, 1)
        self.assertIn("--allow-fastmail", err)
        self.assertEqual(self.server.deleted, [])

    def test_fastmail_can_be_cleared_with_allow_fastmail(self):
        code, out, err = self.clear(account="fastmail", extra=["--yes", "--allow-fastmail"])
        self.assertEqual(code, 0, err)
        self.assertIn("Deleted 2 of 2.", out)

    def test_delete_is_refused_once_a_sync_has_run(self):
        self.record_a_sync()
        code, _, err = self.clear(extra=["--yes"])
        self.assertEqual(code, 1)
        self.assertIn("a sync has already run", err)
        self.assertIn("docker compose down -v", err)
        self.assertEqual(self.server.deleted, [])

    def test_dry_run_still_works_once_a_sync_has_run(self):
        self.record_a_sync()
        code, out, _ = self.clear()
        self.assertEqual(code, 0)
        self.assertIn("2 event(s)", out)

    def test_force_deletes_even_once_a_sync_has_run(self):
        self.record_a_sync()
        code, out, err = self.clear(extra=["--yes", "--force"])
        self.assertEqual(code, 0, err)
        self.assertIn("Deleted 2 of 2.", out)

    def test_an_empty_status_folder_does_not_count_as_a_sync(self):
        os.makedirs(os.path.join(self.status_dir, "calendars"))
        code, _, err = self.clear(extra=["--yes"])
        self.assertEqual(code, 0, err)

    def test_calendar_ids_are_url_quoted(self):
        self.assertEqual(
            clear_calendar.calendar_url("https://h/1/calendars/", "a b"),
            "https://h/1/calendars/a%20b/",
        )
        self.assertEqual(
            clear_calendar.calendar_url("https://h/1/calendars", "work"),
            "https://h/1/calendars/work/",
        )


if __name__ == "__main__":
    unittest.main()
