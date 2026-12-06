"""Unit tests for scripts/list_calendars.py."""
import base64
import os
import unittest

from support import CalDAVTestCase, run_main  # must come first: it sets up sys.path

import list_calendars  # noqa: E402


class ListCalendarsTests(CalDAVTestCase):
    def lister(self, account="fastmail"):
        return run_main(list_calendars, [account])

    def test_lists_only_calendars_with_their_components_and_ids(self):
        code, out, err = self.lister()
        self.assertEqual(code, 0, err)
        self.assertEqual(
            out.splitlines(),
            [
                "NAME\tCOMPONENTS\tID",
                "Work\tVEVENT\twork",
                "Reminders\tVTODO\treminders",
            ],
        )

    def test_works_before_the_calendar_ids_are_filled_in(self):
        # Discovering IDs is the point of this tool, so it must not refuse to run
        # because config.yaml still has placeholders.
        self.write_config(calendars=[{"name": "work", "fastmail": "REPLACE-a", "icloud": "REPLACE-b"}])
        code, _, err = self.lister()
        self.assertEqual(code, 0, err)

    def test_follows_a_redirect_and_keeps_the_credentials(self):
        self.server.redirect_root = True
        code, out, err = self.lister()
        self.assertEqual(code, 0, err)
        self.assertIn("Work\tVEVENT\twork", out.splitlines())

    def test_falls_back_to_well_known_when_the_root_is_not_found(self):
        # Fastmail answers 404 at "/" and redirects /.well-known/caldav.
        self.server.root_not_found = True
        code, out, err = self.lister()
        self.assertEqual(code, 0, err)
        self.assertIn("Work\tVEVENT\twork", out.splitlines())

    def test_wrong_password_is_reported_without_trying_well_known(self):
        self.server.root_not_found = False
        self.write_credentials(password="wrong")
        code, _, err = self.lister()
        self.assertEqual(code, 1)
        self.assertIn("Check the username and app password", err)
        self.assertNotIn("well-known", err)

    def test_both_addresses_failing_names_both(self):
        self.write_config(url=self.server.base_url + "nowhere/")
        self.server.root_not_found = True
        self.server.nodes.pop("/r/")  # well-known now leads nowhere either
        code, _, err = self.lister()
        self.assertEqual(code, 1)
        self.assertIn("HTTP 404", err)
        self.assertIn("/.well-known/caldav did not work either", err)

    def test_wrong_password_gives_an_auth_message(self):
        self.write_credentials(password="wrong")
        code, _, err = self.lister()
        self.assertEqual(code, 1)
        self.assertIn("Check the username and app password", err)

    def test_missing_credentials_file_is_reported_with_the_fix(self):
        os.remove(self.credentials_file)
        code, _, err = self.lister()
        self.assertEqual(code, 1)
        self.assertIn("credentials file not found", err)
        self.assertIn("README", err)

    def test_unreachable_server_is_reported_without_a_traceback(self):
        self.write_config(url="http://127.0.0.1:1/")
        code, _, err = self.lister()
        self.assertEqual(code, 1)
        self.assertIn("Cannot reach", err)
        self.assertNotIn("Traceback", err)

    def test_unknown_account_name_is_refused(self):
        code, _, err = self.lister(account="gmail")
        self.assertEqual(code, 1)
        self.assertIn("list-calendars", err)

    def test_auth_header_is_basic_auth_of_user_and_password(self):
        expected = "Basic " + base64.b64encode(b"u:p").decode()
        self.assertEqual(list_calendars.auth_header("u", "p"), expected)


if __name__ == "__main__":
    unittest.main()
