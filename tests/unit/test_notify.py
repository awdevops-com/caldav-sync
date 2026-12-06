"""Unit tests for scripts/notify.py: the monitoring pings sent after each sync."""
import unittest

from support import CalDAVTestCase, run_main  # must come first: it sets up sys.path

import notify  # noqa: E402


class NotifyTests(CalDAVTestCase):
    def set_ping_url(self, url):
        self.write_config(monitoring={"ping_url": url})

    def ping_url(self, path="hc/abc"):
        return self.server.base_url + path

    def test_success_pings_the_url(self):
        self.set_ping_url(self.ping_url())
        code, _, err = run_main(notify, ["ok", "sync ok"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.server.pings, [("/hc/abc", "sync ok")])

    def test_failure_pings_the_fail_url_with_the_message(self):
        self.set_ping_url(self.ping_url())
        run_main(notify, ["fail", "sync failed: HTTP 401"])
        self.assertEqual(self.server.pings, [("/hc/abc/fail", "sync failed: HTTP 401")])

    def test_a_trailing_slash_on_the_url_does_not_double_up(self):
        self.set_ping_url(self.ping_url("hc/abc/"))
        run_main(notify, ["fail"])
        self.assertEqual(self.server.pings[0][0], "/hc/abc/fail")

    def test_no_ping_url_means_nothing_is_sent(self):
        code, out, err = run_main(notify, ["ok"])
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertEqual(self.server.pings, [])

    def test_a_rejected_ping_is_a_warning_not_a_failure(self):
        self.set_ping_url(self.ping_url("missing/abc"))
        code, _, err = run_main(notify, ["ok"])
        self.assertEqual(code, 0)
        self.assertIn("warning: monitoring ping failed (HTTP 404)", err)

    def test_an_unreachable_monitor_is_a_warning_not_a_failure(self):
        self.set_ping_url("http://127.0.0.1:9/hc")
        code, _, err = run_main(notify, ["ok"])
        self.assertEqual(code, 0)
        self.assertIn("warning: monitoring ping failed", err)

    def test_a_bad_status_word_shows_usage(self):
        code, _, err = run_main(notify, ["maybe"])
        self.assertEqual(code, 1)
        self.assertIn("Usage", err)


if __name__ == "__main__":
    unittest.main()
