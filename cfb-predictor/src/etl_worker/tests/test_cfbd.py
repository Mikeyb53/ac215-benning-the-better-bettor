import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import requests

os.environ.setdefault("CFBD_API_KEY", "test-key")

import cfbd
import etl
import odds


def response(status: int):
    return SimpleNamespace(status_code=status)


@patch.object(cfbd.time, "sleep")
class CfbdGetTests(unittest.TestCase):
    def test_a_timeout_is_retried_and_the_retry_succeeds(self, sleep):
        with patch.object(cfbd.requests, "get", side_effect=[requests.exceptions.ReadTimeout("slow"), response(200)]) as get:
            self.assertEqual(cfbd.cfbd_get("u", {}, {}).status_code, 200)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(get.call_args.kwargs["timeout"], cfbd.CFBD_TIMEOUT)

    def test_server_errors_are_retried_but_client_errors_are_not(self, sleep):
        with patch.object(cfbd.requests, "get", side_effect=[response(503), response(200)]) as get:
            self.assertEqual(cfbd.cfbd_get("u", {}, {}).status_code, 200)
        self.assertEqual(get.call_count, 2)
        with patch.object(cfbd.requests, "get", return_value=response(401)) as get:
            self.assertEqual(cfbd.cfbd_get("u", {}, {}).status_code, 401)   # a bad key won't fix itself
        self.assertEqual(get.call_count, 1)

    def test_gives_up_after_the_last_attempt(self, sleep):
        with patch.object(cfbd.requests, "get", side_effect=requests.exceptions.ReadTimeout("slow")) as get:
            with self.assertRaises(requests.exceptions.ReadTimeout):
                cfbd.cfbd_get("u", {}, {})
        self.assertEqual(get.call_count, cfbd.CFBD_ATTEMPTS)
        with patch.object(cfbd.requests, "get", return_value=response(503)):
            self.assertEqual(cfbd.cfbd_get("u", {}, {}).status_code, 503)


class RetryLoggingTests(unittest.TestCase):
    @patch.object(cfbd.time, "sleep")
    def test_each_retry_is_logged_as_a_cfbd_retry_event(self, sleep):
        with patch.object(cfbd.requests, "get", side_effect=[response(503), response(200)]), \
                self.assertLogs("etl_worker", "WARNING") as logs:
            cfbd.cfbd_get("u", {}, {})
        self.assertEqual(logs.records[0].fields, {"event": "cfbd_retry", "url": "u", "attempt": 1,
                                                  "problem": "status code 503"})


class OddsTests(unittest.TestCase):
    @patch.object(cfbd.time, "sleep")
    def test_slate_lookups_retry_a_slow_cfbd_too(self, sleep):
        ok = SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: [{"id": 1}])
        with patch.object(cfbd.requests, "get", side_effect=[requests.exceptions.ReadTimeout("slow"), ok]) as get:
            self.assertEqual(odds._get("/games", year=2026, week=9), [{"id": 1}])
        self.assertEqual(get.call_args.kwargs["params"], {"year": 2026, "week": 9})


class ScrapeTests(unittest.TestCase):
    def test_a_failed_download_stops_with_a_clear_reason(self):
        table = pd.DataFrame({"GameId": [1], "Team": ["A"]})
        with patch.object(etl, "get_season_advanced_stats_api", return_value=pd.DataFrame()), \
                patch.object(etl, "get_historical_game_data_api", return_value=table), \
                patch.object(etl, "get_ppa_game_data_api", return_value=table):
            with self.assertRaisesRegex(RuntimeError, "advanced game stats download failed"):
                etl.scrape_me_some_data(2026)


if __name__ == "__main__":
    unittest.main()
