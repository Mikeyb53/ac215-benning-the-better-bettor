import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import numpy as np
import pandas as pd

import prepare
from test_train import REAL_DATA, team_games

GAMES = [
    {"id": 1, "season": 2025, "week": 4, "startDate": "2025-09-20T16:00:00.000Z", "completed": True,
     "homeTeam": "Team 1", "awayTeam": "Team 2", "neutralSite": False, "homePoints": 31, "awayPoints": 24,
     "homeClassification": "fbs", "awayClassification": "fbs"},
    {"id": 2, "season": 2025, "week": 4, "startDate": "2025-09-20T19:00:00.000Z", "completed": True,
     "homeTeam": "Team 3", "awayTeam": "Montana State", "neutralSite": False, "homePoints": 45, "awayPoints": 10,
     "homeClassification": "fbs", "awayClassification": "fcs"},
    {"id": 3, "season": 2025, "week": 5, "startDate": "2025-09-27T16:00:00.000Z", "completed": True,
     "homeTeam": "Team 4", "awayTeam": "Team 5", "neutralSite": True, "homePoints": 17, "awayPoints": 20,
     "homeClassification": "fbs", "awayClassification": "fbs"},
    {"id": 4, "season": 2025, "week": 6, "completed": False, "homeTeam": "Team 6", "awayTeam": "Team 7",
     "homeClassification": "fbs", "awayClassification": "fbs"},
]
LINES = [
    {"id": 1, "lines": [
        {"provider": "Bovada", "spread": -6.5, "homeMoneyline": -250, "awayMoneyline": 200},
        {"provider": "DraftKings", "spread": -7.0, "homeMoneyline": -275, "awayMoneyline": 220},
        {"provider": "FanDuel", "spread": -7.5, "homeMoneyline": None, "awayMoneyline": None}]},
    {"id": 3, "lines": [{"provider": "ESPN Bet", "spread": 2.5, "homeMoneyline": None, "awayMoneyline": None}]},
]


def fake_get(path, **params):
    return {"/games": GAMES, "/lines": LINES}[path]


class ValidateTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(prepare, "N_FEATURES", 3)    # the small stand-in has 3 features
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_drops_rows_without_a_score_and_reports(self):
        df = team_games()
        df.loc[0, "points_scored"] = np.nan
        clean, report = prepare.validate(df, 2025)
        self.assertEqual(len(clean), len(df) - 1)
        self.assertEqual(report["rows_without_score_dropped"], 1)
        self.assertEqual(report["rows_by_season"], {"2023": 39, "2024": 40, "2025": 40})

    def test_stops_on_problems_training_cant_survive(self):
        df = team_games()
        cases = {
            "missing column": df.drop(columns="Week"),
            "wrong feature count": df.drop(columns="Offense Plays"),
            "duplicate rows": pd.concat([df, df.iloc[:1]]),
            "no backtest season": df[df["Season"] < 2025],
            "nothing to train on": df[df["Season"] == 2025],
        }
        for name, bad in cases.items():
            with self.subTest(name), self.assertRaises(SystemExit):
                prepare.validate(bad, 2025)

    @unittest.skipUnless(REAL_DATA.exists(), "needs cfb-predictor/training/complete_df.csv")
    def test_real_training_data_passes(self):
        with mock.patch.object(prepare, "N_FEATURES", 68):
            _, report = prepare.validate(pd.read_csv(REAL_DATA), 2025)
        self.assertEqual(report["features"], 68)


class MergeRecentTests(unittest.TestCase):
    def test_adds_new_rows_and_keeps_the_recent_copy_of_a_rescraped_game(self):
        base = team_games(seasons=(2024, 2025))
        recent = team_games(seasons=(2026,), seed=1)
        recent["GameId"] += 1000
        rescraped = base.iloc[[0]].assign(points_scored=99.0)
        merged, report = prepare.merge_recent(base, pd.concat([recent, rescraped]))
        self.assertEqual(len(merged), len(base) + len(recent))
        self.assertEqual(report, {"rows_added": len(recent), "rows_replaced": 1, "seasons": [2024, 2026]})
        first = merged[(merged["GameId"] == base.loc[0, "GameId"]) & (merged["Team"] == base.loc[0, "Team"])]
        self.assertEqual(first["points_scored"].tolist(), [99.0])

    def test_refuses_a_file_with_different_columns(self):
        base = team_games()
        with self.assertRaises(SystemExit):
            prepare.merge_recent(base, base.drop(columns="Offense Plays"))


class FetchGamesTests(unittest.TestCase):
    def test_keeps_completed_fbs_games_with_the_apps_line_choice(self):
        with mock.patch.object(prepare, "_get", fake_get):
            games = prepare.fetch_games(2025)
        self.assertEqual(games["game_id"].tolist(), [1, 3])           # no FCS opponent, no unplayed game
        first = games.iloc[0]
        self.assertEqual((first["provider"], first["home_spread"], first["home_moneyline"]), ("DraftKings", -7.0, -275))
        self.assertTrue(games.iloc[1]["neutral_site"])
        self.assertTrue(pd.isna(games.iloc[1]["home_moneyline"]))

    def test_matches_the_etl_workers_line_choice(self):
        etl = Path(__file__).resolve().parents[2] / "etl_worker" / "odds.py"
        if not etl.exists():
            self.skipTest("needs the etl_worker source next to this folder")
        self.assertIn('PREFERRED = ["DraftKings", "FanDuel"]', etl.read_text())


class MainTests(unittest.TestCase):
    def test_writes_cleaned_data_games_and_report(self):
        with TemporaryDirectory() as d, mock.patch.object(prepare, "_get", fake_get), \
                mock.patch.object(prepare, "N_FEATURES", 3), mock.patch.dict(os.environ, {"CFBD_API_KEY": "test"}):
            d = Path(d)
            df = team_games()
            df.to_csv(d / "stats.csv", index=False)
            report = prepare.main(["--team-games-uri", str(d / "stats.csv"), "--output-dir", str(d / "out")])
            self.assertEqual(sorted(p.name for p in (d / "out").iterdir()),
                             ["data_report.json", "games.csv", "team_games.csv"])
            self.assertEqual(report["backtest_games"]["games"], 2)
            self.assertEqual(report["backtest_games"]["teams_without_stats"], [])
            self.assertEqual(json.loads((d / "out" / "data_report.json").read_text()), report)

    def test_reports_teams_whose_names_dont_match_the_stats(self):
        games = pd.DataFrame({"home_team": ["Team 1"], "away_team": ["Hawai'i"], "week": [4], "provider": ["DraftKings"],
                              "home_spread": [-3.0], "home_moneyline": [-150], "away_moneyline": [130]})
        report = prepare.games_report(games, team_games(), 2025)
        self.assertEqual(report["teams_without_stats"], ["Hawai'i"])

    def test_needs_a_cfbd_key(self):
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(SystemExit):
            prepare.main(["--team-games-uri", "unused.csv"])


if __name__ == "__main__":
    unittest.main()
