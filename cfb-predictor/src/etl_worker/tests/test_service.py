import unittest
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd
import requests
from fastapi import HTTPException

os.environ.setdefault("CFBD_API_KEY", "test-key")

import main


class EtlServiceTests(unittest.TestCase):
    def test_cfbd_timeout_stops_ingestion_before_merge(self):
        with (
            patch.object(main.etl.requests, "get", side_effect=requests.Timeout("slow")),
            patch.object(main.etl.pd, "merge") as merge,
        ):
            with self.assertRaisesRegex(RuntimeError, "Table 1.*timed out"):
                main.etl.scrape_me_some_data(2026)
        merge.assert_not_called()

    def test_cfbd_fetch_errors_are_not_returned_as_empty_tables(self):
        fetchers = (
            main.etl.get_season_advanced_stats_api,
            main.etl.get_historical_game_data_api,
            main.etl.get_ppa_game_data_api,
        )
        for fetch in fetchers:
            with self.subTest(fetch=fetch.__name__):
                with patch.object(main.etl.requests, "get") as get:
                    get.return_value.status_code = 403
                    with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
                        fetch(2026)

    def test_health(self):
        self.assertEqual(main.health(), {"status": "ok"})

    def test_ingest_returns_versioned_documents(self):
        frame = pd.DataFrame({"Team": ["Ohio State"], "points": [35]})
        documents = [{"id": "summary", "metadata": {}}]
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.jsonl"
            latest = Path(temp_dir) / "data_version.json"
            with (
                patch.object(main.etl, "scrape_me_some_data", return_value=frame),
                patch.object(main, "build_documents", return_value=(documents, [])),
                patch.object(main, "MANIFEST_PATH", str(manifest)),
                patch.object(main, "LATEST_PATH", str(latest)),
            ):
                result = main.ingest(main.IngestRequest(teams=["Ohio State"], season=2026))
            self.assertTrue(manifest.exists())
            self.assertTrue(latest.exists())

        self.assertEqual(result["rows"], 1)
        self.assertEqual(result["documents"][0]["metadata"]["data_version"], result["data_version"]["id"])

    def test_ingest_rejects_empty_scrape(self):
        with patch.object(main.etl, "scrape_me_some_data", return_value=pd.DataFrame()):
            with self.assertRaises(HTTPException) as raised:
                main.ingest(main.IngestRequest(teams=["Ohio State"]))
        self.assertEqual(raised.exception.status_code, 502)

    def test_ingest_maps_scrape_failure_to_bad_gateway(self):
        with patch.object(main.etl, "scrape_me_some_data", side_effect=RuntimeError("offline")):
            with self.assertRaises(HTTPException) as raised:
                main.ingest(main.IngestRequest(teams=["Ohio State"]))
        self.assertEqual(raised.exception.status_code, 502)

    def test_ingest_rejects_unknown_teams(self):
        frame = pd.DataFrame({"Team": ["Ohio State"]})
        with (
            patch.object(main.etl, "scrape_me_some_data", return_value=frame),
            patch.object(main, "build_documents", return_value=([], ["Unknown U"])),
        ):
            with self.assertRaises(HTTPException) as raised:
                main.ingest(main.IngestRequest(teams=["Unknown U"]))
        self.assertEqual(raised.exception.status_code, 404)

    def test_odds_maps_missing_lines_to_not_found(self):
        with patch.object(main, "fetch_odds", return_value=None):
            with self.assertRaises(HTTPException) as raised:
                main.odds(home="Ohio State", away="Michigan", season=2026)
        self.assertEqual(raised.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()