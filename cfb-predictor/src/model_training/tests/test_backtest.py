import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

import backtest
import train

ORCHESTRATOR = Path(__file__).resolve().parents[2] / "orchestrator"


def season_of_games(seasons=(2024, 2025), teams=10, weeks=8, seed=0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Team-game stats (two rows per game, as in complete_df.csv) plus the matching games
    with lines, for a small league where every team plays once a week."""
    rng = np.random.default_rng(seed)
    strength = rng.normal(0, 0.15, teams)
    stats, games, game_id = [], [], 0
    for season in seasons:
        for week in range(1, weeks + 1):
            order = rng.permutation(teams)
            for h, a in zip(order[::2], order[1::2]):
                points = {}
                for team, opp in ((h, a), (a, h)):
                    ppa = strength[team] - strength[opp] / 2 + rng.normal(0, 0.1)
                    success = 0.45 + ppa / 4 + rng.normal(0, 0.03)
                    points[team] = 24 + 40 * ppa + 30 * (success - 0.45) + rng.normal(0, 3)
                    stats.append({"GameId": game_id, "Season": season, "SeasonType": "regular", "Week": week,
                                  "Team": f"Team {team}", "Opponent": f"Team {opp}", "Offense Ppa": ppa,
                                  "Offense SuccessRate": success, "points_scored": points[team]})
                margin = points[h] - points[a]
                games.append({"game_id": game_id, "season": season, "week": week,
                              "home_team": f"Team {h}", "away_team": f"Team {a}", "neutral_site": False,
                              "home_points": round(points[h]), "away_points": round(points[a]),
                              "home_spread": -round(margin + rng.normal(0, 6)) - 0.5,
                              "home_moneyline": -150.0, "away_moneyline": 130.0})
                game_id += 1
    return pd.DataFrame(stats), pd.DataFrame(games)


class BettingMathTests(unittest.TestCase):
    game = {"raw_margin": 10.0, "neutral_site": False, "home_spread": -7.0,
            "home_moneyline": -300.0, "away_moneyline": 240.0}

    def test_grading_spread_moneyline_and_push(self):
        g = {"actual_margin": 7, "home_spread": -7.0}
        self.assertEqual(backtest.grade(g, {"market": "spread", "side": "home", "price": -110}), 0.0)
        g = {"actual_margin": 3, "home_spread": -7.0}
        self.assertEqual(backtest.grade(g, {"market": "spread", "side": "home", "price": -110}), -1.0)
        self.assertAlmostEqual(backtest.grade(g, {"market": "spread", "side": "away", "price": -110}), 100 / 110)
        self.assertEqual(backtest.grade(g, {"market": "moneyline", "side": "away", "price": 240}), -1.0)
        self.assertAlmostEqual(backtest.grade(g, {"market": "moneyline", "side": "home", "price": -300}), 1 / 3)

    def test_trusting_only_the_market_never_bets(self):
        s = {**backtest.CURRENT, "model_weight": 0.0}
        self.assertIsNone(backtest.best_bet(self.game, s))

    def test_moneylines_beyond_the_price_limit_are_skipped(self):
        game = {**self.game, "raw_margin": -20.0, "home_spread": -1.0, "home_moneyline": -120.0,
                "away_moneyline": 400.0}
        bet = backtest.best_bet(game, backtest.CURRENT)
        self.assertEqual(bet["market"], "spread")
        self.assertTrue(bet["caution"])

    @unittest.skipUnless(ORCHESTRATOR.exists(), "needs the orchestrator source next to this folder")
    def test_matches_the_apps_settings_and_betting_math(self):
        sys.path.insert(0, str(ORCHESTRATOR))
        try:
            from app import betting, config
        finally:
            sys.path.remove(str(ORCHESTRATOR))
        self.assertEqual(backtest.CURRENT, {"home_field_pts": config.HOME_FIELD_PTS,
                                            "margin_sd": config.MARGIN_SD, "model_weight": config.MODEL_WEIGHT})
        self.assertEqual((backtest.SPREAD_PRICE, backtest.MIN_EV, backtest.ML_PRICE_LIMIT, backtest.CAUTION_EDGE_PTS),
                         (config.SPREAD_PRICE, betting.MIN_EV, betting.ML_PRICE_LIMIT, betting.CAUTION_EDGE_PTS))
        for margin, spread, hm, am in [(10, -7, -300, 240), (-4, -3, -150, 130), (2, 6.5, 200, -240), (1, -1, -120, 100)]:
            pred = {"home_score": 30.0 + margin, "away_score": 30.0}
            odds = {"home_spread": spread, "home_moneyline": hm, "away_moneyline": am}
            app_bet = betting.best_bet(betting.analyze("H", "A", pred, odds))
            mine = backtest.best_bet({"raw_margin": float(margin), "neutral_site": False, "home_spread": spread,
                                      "home_moneyline": hm, "away_moneyline": am}, backtest.CURRENT)
            if app_bet["expected_value_per_$1"] < backtest.MIN_EV:
                self.assertIsNone(mine)
                continue
            self.assertEqual((mine["market"], {"H": "home", "A": "away"}[app_bet["pick"]]), (app_bet["market"], mine["side"]))
            self.assertAlmostEqual(mine["ev"], app_bet["expected_value_per_$1"], places=3)


class CalibrationTests(unittest.TestCase):
    def test_recovers_home_field_and_margin_spread(self):
        rng = np.random.default_rng(1)
        n = 4000
        raw = rng.normal(0, 10, n)
        actual = raw + 3.0 + rng.normal(0, 14, n)
        games = pd.DataFrame({"raw_margin": raw, "actual_margin": actual, "neutral_site": False,
                              "home_moneyline": np.nan, "away_moneyline": np.nan})
        games.loc[:5, ["home_moneyline", "away_moneyline"]] = [-110.0, -110.0]
        settings, _ = backtest.calibrate(games)
        self.assertAlmostEqual(settings["home_field_pts"], 3.0, delta=0.6)
        self.assertAlmostEqual(settings["margin_sd"], 14.0, delta=0.6)

    def test_prefers_the_model_when_the_market_knows_nothing(self):
        rng = np.random.default_rng(2)
        n = 2000
        raw = rng.normal(0, 12, n)
        actual = raw + rng.normal(0, 5, n)
        games = pd.DataFrame({"raw_margin": raw, "actual_margin": actual, "neutral_site": True,
                              "home_moneyline": -110.0, "away_moneyline": -110.0})
        settings, _ = backtest.calibrate(games)
        self.assertEqual(settings["model_weight"], 1.0)


class SamplingTests(unittest.TestCase):
    def test_samples_stay_in_range_and_repeat_with_the_seed(self):
        stats, _ = season_of_games()
        history = stats[stats["Season"] == 2025]
        cols = ["Offense Ppa", "Offense SuccessRate"]
        a = backtest.sample_inputs(history, "Team 1", "Team 2", cols, np.random.default_rng(5), 200)
        b = backtest.sample_inputs(history, "Team 1", "Team 2", cols, np.random.default_rng(5), 200)
        pd.testing.assert_frame_equal(a, b)
        self.assertEqual(a.shape, (200, 2))
        for c in cols:
            self.assertTrue(a[c].between(history[c].min(), history[c].max()).all())
        self.assertIsNone(backtest.sample_inputs(history.iloc[:0], "Team 1", "Team 2", cols,
                                                 np.random.default_rng(5), 10))

    def test_only_earlier_weeks_are_used(self):
        stats, _ = season_of_games()
        before = backtest.games_before(stats, 2025, 4)
        self.assertEqual(sorted(before["Week"].unique()), [1, 2, 3])
        self.assertEqual(set(before["Season"]), {2025})


class BacktestRunTests(unittest.TestCase):
    def test_end_to_end_writes_calibration_and_report(self):
        stats, games = season_of_games()
        with TemporaryDirectory() as d:
            d = Path(d)
            stats.to_csv(d / "stats.csv", index=False)
            games.to_csv(d / "games.csv", index=False)
            train.main(["--data-uri", str(d / "stats.csv"), "--output-dir", str(d / "model"),
                        "--test-season", "2025", "--n-estimators", "20", "--wandb-mode", "disabled"])
            args = ["--team-games-uri", str(d / "stats.csv"), "--games-uri", str(d / "games.csv"),
                    "--model-dir", str(d / "model"), "--output-dir", str(d / "out"), "--n-samples", "100",
                    "--wandb-mode", "disabled"]
            report = backtest.main(args)
            again = backtest.main(args)

            calibration = json.loads((d / "out" / "calibration.json").read_text())
            self.assertEqual(set(calibration) >= {"home_field_pts", "margin_sd", "model_weight"}, True)
            self.assertEqual(report["games"]["first_week"], 4)        # weeks 1-3: fewer than 3 earlier games
            self.assertEqual(report["games"]["predicted"], 5 * 5)     # 5 games a week, weeks 4-8
            self.assertEqual(report["calibration"], again["calibration"])   # same seed, same result
            per_game = pd.read_csv(d / "out" / "backtest_games.csv")
            self.assertEqual(len(per_game), 25)

    def test_refuses_a_model_that_trained_on_the_replayed_season(self):
        stats, games = season_of_games()
        with TemporaryDirectory() as d:
            d = Path(d)
            stats.to_csv(d / "stats.csv", index=False)
            games.to_csv(d / "games.csv", index=False)
            train.main(["--data-uri", str(d / "stats.csv"), "--output-dir", str(d / "model"),
                        "--split", "random", "--n-estimators", "5", "--wandb-mode", "disabled"])
            with self.assertRaises(SystemExit):
                backtest.main(["--team-games-uri", str(d / "stats.csv"), "--games-uri", str(d / "games.csv"),
                               "--model-dir", str(d / "model"), "--output-dir", str(d / "out"),
                               "--wandb-mode", "disabled"])


if __name__ == "__main__":
    unittest.main()
