import datetime as dt
import json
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
import odds
from documents import build_documents


def season_frame() -> pd.DataFrame:
    """A tiny complete_df: two Ohio State games (Michigan, then Rice), one row per team per game."""
    rows = [
        # GameId, Week, Team, Opponent, points_scored, Offense Ppa, Offense SuccessRate
        (1, 1, "Ohio State", "Michigan", 30, 0.30, 0.50),
        (1, 1, "Michigan", "Ohio State", 20, 0.10, 0.40),
        (2, 2, "Ohio State", "Rice", 40, 0.50, 0.60),
        (2, 2, "Rice", "Ohio State", 10, -0.10, 0.30),
    ]
    frame = pd.DataFrame(rows, columns=["GameId", "Week", "Team", "Opponent", "points_scored",
                                        "Offense Ppa", "Offense SuccessRate"])
    frame["Season"] = 2026
    return frame


class DocumentTests(unittest.TestCase):
    def test_builds_a_season_summary_with_ranks_and_the_recent_games(self):
        docs, unknown = build_documents(season_frame(), ["Ohio State"], 2026)
        self.assertEqual(unknown, {})
        self.assertEqual([d["id"] for d in docs], ["2026:Ohio State:summary", "2026:Ohio State:game:1",
                                                   "2026:Ohio State:game:2"])
        summary = docs[0]["text"]
        self.assertIn("2026 season-to-date for Ohio State (2 games played)", summary)
        self.assertIn("points scored per game 35.0 (rank 1 of 3)", summary)
        self.assertIn("points allowed per game 15.0", summary)          # 20 and 10, from the opponents' rows
        self.assertIn("offensive success rate 55.0%", summary)
        self.assertEqual(docs[2]["text"].split(". ")[0], "Week 2, Ohio State vs Rice: scored 40, allowed 10")
        self.assertEqual(docs[2]["metadata"], {"team": "Ohio State", "season": 2026, "week": 2, "type": "game"})

    def test_suggests_close_matches_for_unknown_teams_and_handles_an_empty_season(self):
        docs, unknown = build_documents(season_frame(), ["Ohio St"], 2026)
        self.assertEqual((docs, unknown), ([], {"Ohio St": ["Ohio State"]}))
        self.assertEqual(build_documents(season_frame(), ["Rice"], 2025), ([], {"Rice": []}))


class EtlServiceTests(unittest.TestCase):
    def test_week_windows_match_regular_and_postseason_slate_boundaries(self):
        calendar = [
            {"seasonType": "regular", "week": 15, "startDate": "2026-12-05T08:00:00Z",
             "endDate": "2026-12-12T07:59:59Z"},
            {"seasonType": "postseason", "startDate": "2026-12-12T08:00:00Z",
             "endDate": "2026-12-26T07:59:59Z"},
        ]
        with patch.object(odds, "_get", return_value=calendar):
            windows = odds.week_windows(2026)
            self.assertEqual([item["week"] for item in windows], [15, 21, 22])
            self.assertEqual(windows[1]["start"], "2026-12-12T08:00:00+00:00")
            self.assertEqual(windows[1]["end"], windows[2]["start"])
            self.assertEqual(odds.postseason_window(2026, 22)[0].isoformat(), windows[2]["start"])
        with patch.object(main, "week_windows", side_effect=ValueError("invalid calendar")):
            with self.assertRaises(HTTPException) as error:
                main.calendar_windows(2026)
            self.assertEqual(error.exception.status_code, 502)

    def test_cfbd_timeout_stops_ingestion_before_merge(self):
        with (
            patch.object(main.etl.requests, "get", side_effect=requests.Timeout("slow")),
            patch("cfbd.time.sleep"),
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

    def test_refresh_can_return_documents_for_every_team_from_the_same_scrape(self):
        with TemporaryDirectory() as temp_dir:
            with (
                patch.object(main.etl, "scrape_me_some_data", return_value=season_frame()) as scrape,
                patch.object(main, "MANIFEST_PATH", str(Path(temp_dir) / "manifest.jsonl")),
                patch.object(main, "LATEST_PATH", str(Path(temp_dir) / "data_version.json")),
            ):
                plain = main.refresh(main.RefreshRequest(season=2026))
                full = main.refresh(main.RefreshRequest(season=2026, documents=True))
        self.assertNotIn("documents", plain)
        self.assertEqual(scrape.call_count, 2)          # one scrape per call, documents or not
        summaries = sorted(d["metadata"]["team"] for d in full["documents"] if d["metadata"]["type"] == "season_summary")
        self.assertEqual(summaries, ["Michigan", "Ohio State", "Rice"])
        self.assertTrue(all(d["metadata"]["data_version"] == full["data_version"]["id"] for d in full["documents"]))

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
        with TemporaryDirectory() as temp_dir:
            latest = Path(temp_dir) / "data_version.json"
            latest.write_text(json.dumps({"id": "cfbd-2026-oldhash"}))
            with (
                patch.object(main.etl, "scrape_me_some_data", return_value=frame),
                patch.object(main, "build_documents", return_value=([], ["Unknown U"])),
                patch.object(main, "MANIFEST_PATH", str(Path(temp_dir) / "manifest.jsonl")),
                patch.object(main, "LATEST_PATH", str(latest)),
            ):
                with self.assertRaises(HTTPException) as raised:
                    main.ingest(main.IngestRequest(teams=["Unknown U"]))
            # The scrape already rewrote complete_df.csv, so its version must be recorded too
            self.assertNotEqual(json.loads(latest.read_text())["id"], "cfbd-2026-oldhash")
        self.assertEqual(raised.exception.status_code, 404)

    def test_odds_maps_missing_lines_to_not_found(self):
        with patch.object(main, "fetch_odds", return_value=None):
            with self.assertRaises(HTTPException) as raised:
                main.odds(home="Ohio State", away="Michigan", season=2026)
        self.assertEqual(raised.exception.status_code, 404)

    def test_slate_defaults_to_upcoming_week(self):
        games = [{"game_id": 1, "home_team": "Ohio State", "away_team": "Michigan", "odds": None}]
        with (
            patch.object(main, "current_week", return_value=9),
            patch.object(main, "fetch_slate", return_value=games) as fetch,
        ):
            result = main.slate(season=2026)
        fetch.assert_called_once_with(2026, 9)
        self.assertEqual(result, {"season": 2026, "week": 9, "games": games})

    def test_slate_moves_on_once_every_game_of_the_week_has_kicked_off(self):
        # one game final, one under way (started in the past); next week's game is in the future
        played = [{"game_id": 1, "completed": True, "start_date": "2026-11-14T17:00:00.000Z"},
                  {"game_id": 2, "completed": False, "start_date": "2026-11-15T18:00:00.000Z"}]
        upcoming = [{"game_id": 3, "completed": False, "start_date": "2099-11-21T17:00:00.000Z"}]
        with (
            patch.object(main, "current_week", return_value=11),
            patch.object(main, "fetch_slate", side_effect=[played, upcoming]) as fetch,
        ):
            result = main.slate(season=2026)
        self.assertEqual([c.args for c in fetch.call_args_list], [(2026, 11), (2026, 12)])
        self.assertEqual(result, {"season": 2026, "week": 12, "games": upcoming})

    def test_slate_keeps_the_week_when_the_next_has_no_games(self):
        played = [{"game_id": 1, "completed": True, "start_date": "2026-11-28T17:00:00.000Z"}]
        with (
            patch.object(main, "current_week", return_value=14),
            patch.object(main, "fetch_slate", side_effect=[played, [], []]) as fetch,
        ):
            result = main.slate(season=2026)
        self.assertEqual(result["week"], 14)
        # no week 15, so it tried the first postseason week too
        self.assertEqual([c.args for c in fetch.call_args_list], [(2026, 14), (2026, 15), (2026, 21)])

    def test_slate_moves_from_the_last_regular_week_to_the_bowls(self):
        played = [{"game_id": 1, "completed": True, "start_date": "2026-12-12T20:00:00.000Z"}]
        bowls = [{"game_id": 2, "completed": False, "start_date": "2099-12-15T22:30:00.000Z"}]
        with (
            patch.object(main, "current_week", return_value=15),
            patch.object(main, "fetch_slate", side_effect=[played, [], bowls]),
        ):
            result = main.slate(season=2026)
        self.assertEqual(result, {"season": 2026, "week": 21, "games": bowls})

    def test_slate_moves_between_postseason_weeks(self):
        played = [{"game_id": 1, "completed": True, "start_date": "2026-12-18T19:30:00.000Z"}]
        upcoming = [{"game_id": 2, "completed": False, "start_date": "2099-12-19T17:00:00.000Z"}]
        with (
            patch.object(main, "current_week", return_value=21),
            patch.object(main, "fetch_slate", side_effect=[played, upcoming]) as fetch,
        ):
            result = main.slate(season=2026)
        self.assertEqual([c.args for c in fetch.call_args_list], [(2026, 21), (2026, 22)])
        self.assertEqual(result["week"], 22)

    def test_slate_never_moves_an_explicit_week(self):
        played = [{"game_id": 1, "completed": True, "start_date": "2026-11-14T17:00:00.000Z"}]
        with patch.object(main, "fetch_slate", return_value=played) as fetch:
            result = main.slate(season=2026, week=11)
        fetch.assert_called_once_with(2026, 11)
        self.assertEqual(result["week"], 11)

    def test_slate_maps_cfbd_failure_to_bad_gateway(self):
        with patch.object(main, "fetch_slate", side_effect=RuntimeError("offline")):
            with self.assertRaises(HTTPException) as raised:
                main.slate(season=2026, week=9)
        self.assertEqual(raised.exception.status_code, 502)


class SlateTests(unittest.TestCase):
    def setUp(self):
        odds._team_colors.clear()       # the per-season cache

    def test_team_colors_are_fetched_once_and_checked(self):
        teams = [
            {"school": "Ohio State", "color": "#BA0C2F", "alternateColor": "#a7b1b7"},
            {"school": "Rice", "color": "#00205b", "alternateColor": None},       # no alternate: use primary
            {"school": "Navy", "color": "navy", "alternateColor": "#c5b783"},     # not a hex color: skipped
        ]
        with patch.object(odds, "_get", return_value=teams) as get:
            first = odds.team_colors(2026)
            second = odds.team_colors(2026)
        get.assert_called_once_with("/teams/fbs", year=2026)
        self.assertIs(first, second)
        self.assertEqual(first, {"Ohio State": ["#ba0c2f", "#a7b1b7"], "Rice": ["#00205b", "#00205b"]})

    def test_catalog_returns_colors_and_surfaces_upstream_failure(self):
        with patch.object(odds, "_get", return_value=[{"school": "Ohio State", "color": "#BA0C2F", "alternateColor": "#FFFFFF"}]):
            self.assertEqual(main.colors(2026), {"season": 2026, "teams": {"Ohio State": ["#ba0c2f", "#ffffff"]}})
        odds._team_colors.clear()
        with patch.object(odds, "_get", side_effect=RuntimeError("offline")):
            with self.assertRaises(HTTPException) as error:
                main.colors(2026)
            self.assertEqual(error.exception.status_code, 502)
        with patch.object(odds, "_get", return_value=[]):
            with self.assertRaises(HTTPException) as error:
                main.colors(2026)
            self.assertEqual(error.exception.status_code, 502)
        self.assertNotIn(2026, odds._team_colors)

    def test_a_failed_color_lookup_does_not_fail_the_slate_and_is_retried(self):
        games = [{"id": 1, "homeTeam": "Ohio State", "awayTeam": "Michigan",
                  "homeClassification": "fbs", "awayClassification": "fbs"}]
        with patch.object(odds, "_get", side_effect=[games, [], RuntimeError("CFBD down")]):
            slate = odds.fetch_slate(2026, 12)
        self.assertEqual((slate[0]["home_colors"], slate[0]["away_colors"]), (None, None))
        with patch.object(odds, "_get", return_value=[{"school": "Ohio State", "color": "#ba0c2f"}]):
            self.assertEqual(odds.team_colors(2026), {"Ohio State": ["#ba0c2f", "#ba0c2f"]})

    def test_current_week_is_first_unfinished_regular_week(self):
        calendar = [
            {"week": 9, "seasonType": "regular", "endDate": "2026-11-02T07:59:00.000Z"},
            {"week": 8, "seasonType": "regular", "endDate": "2026-10-26T06:59:00.000Z"},
            {"week": 1, "seasonType": "postseason", "endDate": "2027-01-20T07:59:00.000Z"},
        ]
        now = dt.datetime(2026, 10, 27, tzinfo=dt.timezone.utc)
        with patch.object(odds, "_get", return_value=calendar):
            self.assertEqual(odds.current_week(2026, now), 9)

    def test_current_week_moves_into_postseason_windows_after_the_regular_season(self):
        calendar = [
            {"week": 15, "seasonType": "regular", "endDate": "2026-12-12T07:59:00.000Z"},
            {"week": 1, "seasonType": "postseason", "startDate": "2026-12-12T08:00:00.000Z",
             "endDate": "2027-01-28T07:59:00.000Z"},
        ]
        cases = [
            (dt.datetime(2026, 12, 12, 9, tzinfo=dt.timezone.utc), 21),     # first day of the bowls
            (dt.datetime(2026, 12, 19, 7, tzinfo=dt.timezone.utc), 21),     # last hour of the first window
            (dt.datetime(2026, 12, 19, 9, tzinfo=dt.timezone.utc), 22),
            (dt.datetime(2027, 1, 10, tzinfo=dt.timezone.utc), 25),
            (dt.datetime(2027, 2, 1, tzinfo=dt.timezone.utc), None),        # season over
        ]
        for now, expected in cases:
            with patch.object(odds, "_get", return_value=calendar):
                self.assertEqual(odds.current_week(2026, now), expected, now)

    def test_fetch_slate_serves_postseason_games_by_window(self):
        calendar = [{"week": 1, "seasonType": "postseason", "startDate": "2026-12-12T08:00:00.000Z",
                     "endDate": "2027-01-28T07:59:00.000Z"}]
        fbs = {"homeClassification": "fbs", "awayClassification": "fbs"}
        games = [
            {"id": 1, "homeTeam": "Tulsa", "awayTeam": "Kennesaw State", "startDate": "2026-12-15T22:30:00.000Z",
             "neutralSite": True, **fbs},
            {"id": 2, "homeTeam": "Texas", "awayTeam": "Boise State", "startDate": "2026-12-19T20:30:00.000Z", **fbs},
            {"id": 3, "homeTeam": "TBD", "awayTeam": "TBD", "startDate": None, **fbs},
        ]
        lines = [{"id": 2, "lines": [{"provider": "DraftKings", "spread": -14.5}]}]
        with patch.object(odds, "_get", side_effect=[calendar, games, lines, []]) as get:
            slate = odds.fetch_slate(2026, 22)
        self.assertEqual([g["game_id"] for g in slate], [2])
        self.assertEqual(slate[0]["odds"]["home_spread"], -14.5)
        self.assertEqual(get.call_args_list[1].kwargs, {"year": 2026, "seasonType": "postseason", "classification": "fbs"})
        with patch.object(odds, "_get", side_effect=[calendar, games, [], []]):
            first = odds.fetch_slate(2026, 21)
        self.assertEqual([(g["game_id"], g["neutral_site"]) for g in first], [(1, True)])

    def test_fetch_slate_has_no_postseason_before_cfbd_lists_it(self):
        with patch.object(odds, "_get", return_value=[{"week": 1, "seasonType": "regular"}]):
            self.assertEqual(odds.fetch_slate(2026, 21), [])

    def test_fetch_odds_takes_the_latest_meeting_across_the_season(self):
        lines = [
            {"id": 9, "homeTeam": "Texas", "awayTeam": "Georgia", "startDate": "2027-01-01T21:00:00.000Z",
             "lines": [{"provider": "DraftKings", "spread": 1.5}]},
            {"id": 5, "homeTeam": "Texas", "awayTeam": "Georgia", "startDate": "2026-10-17T19:30:00.000Z",
             "lines": [{"provider": "DraftKings", "spread": -3.0}]},
        ]
        with patch.object(odds, "_get", side_effect=[lines, [{"id": 9, "neutralSite": True}]]) as get:
            result = odds.fetch_odds("Texas", "Georgia", 2026)
        self.assertEqual(get.call_args_list[0].kwargs, {"year": 2026, "team": "Texas", "seasonType": "both"})
        self.assertEqual((result["game_id"], result["home_spread"]), (9, 1.5))

    def test_all_kicked_off_counts_final_and_started_games(self):
        now = dt.datetime(2026, 11, 15, 19, tzinfo=dt.timezone.utc)
        final = {"completed": True, "start_date": "2026-11-14T17:00:00.000Z"}
        live = {"completed": False, "start_date": "2026-11-15T18:00:00.000Z"}
        later = {"completed": False, "start_date": "2026-11-15T23:30:00.000Z"}
        no_time = {"completed": False, "start_date": None}
        self.assertTrue(odds.all_kicked_off([final, live], now))
        self.assertFalse(odds.all_kicked_off([final, later], now))
        self.assertFalse(odds.all_kicked_off([final, no_time], now))
        self.assertFalse(odds.all_kicked_off([], now))

    def test_fetch_slate_keeps_fbs_matchups_and_attaches_lines(self):
        games = [
            {"id": 1, "homeTeam": "Ohio State", "awayTeam": "Michigan",
             "homeClassification": "fbs", "awayClassification": "fbs",
             "completed": True, "homePoints": 27, "awayPoints": 24},
            {"id": 2, "homeTeam": "Texas", "awayTeam": "Idaho State",
             "homeClassification": "fbs", "awayClassification": "fcs"},
            {"id": 3, "homeTeam": "Rice", "awayTeam": "Navy",
             "homeClassification": "fbs", "awayClassification": "fbs"},
        ]
        lines = [{"id": 1, "lines": [
            {"provider": "Bovada", "spread": -3.0},
            {"provider": "DraftKings", "spread": -3.5, "homeMoneyline": -170, "awayMoneyline": 145},
        ]}]
        teams = [{"school": "Ohio State", "color": "#ba0c2f", "alternateColor": "#a7b1b7"},
                 {"school": "Michigan", "color": "#00274c", "alternateColor": "#ffcb05"}]
        with patch.object(odds, "_get", side_effect=[games, lines, teams]):
            slate = odds.fetch_slate(2026, 9)
        self.assertEqual([g["game_id"] for g in slate], [1, 3])
        self.assertEqual(slate[0]["home_colors"], ["#ba0c2f", "#a7b1b7"])
        self.assertEqual(slate[0]["away_colors"], ["#00274c", "#ffcb05"])
        self.assertIsNone(slate[1]["home_colors"])      # Rice isn't in the color list
        self.assertEqual(slate[0]["odds"]["provider"], "DraftKings")
        self.assertIsNone(slate[1]["odds"])
        self.assertEqual((slate[0]["home_points"], slate[0]["away_points"]), (27, 24))
        self.assertIsNone(slate[1]["home_points"])

    def test_fetch_odds_says_whether_the_game_is_at_a_neutral_site(self):
        lines = [{"id": 7, "homeTeam": "Army", "awayTeam": "Navy",
                  "lines": [{"provider": "DraftKings", "spread": -2.5, "homeMoneyline": -135, "awayMoneyline": 115}]}]
        for neutral in (True, False):
            with patch.object(odds, "_get", side_effect=[lines, [{"id": 7, "neutralSite": neutral}]]) as get:
                result = odds.fetch_odds("Army", "Navy", 2026)
            self.assertIs(result["neutral_site"], neutral)
            self.assertEqual(get.call_args.args, ("/games",))
            self.assertEqual(get.call_args.kwargs, {"year": 2026, "id": 7})


class AtomicWriteTests(unittest.TestCase):
    def test_a_failed_write_leaves_the_old_file_whole(self):
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "complete_df.csv"
            path.write_text("old,complete\n")

            def crash_halfway(tmp):
                Path(tmp).write_text("new,parti")
                raise OSError("disk full")

            with self.assertRaises(OSError):
                main.etl.write_atomic(str(path), crash_halfway)
            self.assertEqual(path.read_text(), "old,complete\n")
            self.assertEqual(sorted(p.name for p in Path(temp_dir).iterdir()), ["complete_df.csv"])

            main.etl.write_atomic(str(path), lambda tmp: Path(tmp).write_text("new,complete\n"))
            self.assertEqual(path.read_text(), "new,complete\n")
            self.assertEqual(sorted(p.name for p in Path(temp_dir).iterdir()), ["complete_df.csv"])


if __name__ == "__main__":
    unittest.main()
