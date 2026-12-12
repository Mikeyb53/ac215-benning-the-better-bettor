import datetime as dt
import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException

os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

import app.main as main
from app import betting, config, portfolio, storage, tracking


class OrchestratorServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_subscribers_can_read_weeks_but_cannot_refresh(self):
        slate = {"season": 2026, "week": 21, "games": [], "opportunities": [], "skipped": []}
        windows = {"season": 2026, "windows": []}
        with (patch.object(main.config, "ACCESS_CODE", "example-code"),
              patch.object(main, "require_approved_subscriber", new_callable=AsyncMock) as approve,
              patch.object(main.clients, "etl_slate", new_callable=AsyncMock, return_value=slate),
              patch.object(main.clients, "regression_predict_batch", new_callable=AsyncMock,
                           return_value={"predictions": [], "skipped": []}),
              patch.object(main.clients, "etl_refresh", new_callable=AsyncMock, return_value={"documents": []}),
              patch.object(main.vectorstore, "upsert_documents", return_value=0),
              patch.object(main, "ingest_guidance"),
              patch.object(main.clients, "etl_week_windows", new_callable=AsyncMock, return_value=windows)):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                headers = {"Authorization": "Bearer subscriber"}
                self.assertEqual((await client.get("/week-windows", headers=headers)).status_code, 200)
                self.assertEqual((await client.post("/week", headers=headers, json={"week": 21})).status_code, 200)
                self.assertEqual((await client.post("/week", headers=headers, json={"refresh": True})).status_code, 401)
                self.assertEqual((await client.post("/week", json={"week": 21})).status_code, 401)
                self.assertEqual((await client.post("/week", headers={"X-Access-Code": "example-code"},
                                                    json={"refresh": True})).status_code, 200)
            self.assertEqual(approve.await_count, 2)

    async def test_subscriber_credentials_are_verified_even_without_a_staff_code(self):
        windows = {"season": 2026, "windows": []}
        with (patch.object(main.config, "ACCESS_CODE", ""),
              patch.object(main, "require_approved_subscriber", new_callable=AsyncMock) as approve,
              patch.object(main.clients, "etl_week_windows", new_callable=AsyncMock, return_value=windows)):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                self.assertEqual((await client.get("/week-windows", headers={"Authorization": "Bearer subscriber"})).status_code, 200)
                self.assertEqual((await client.get("/week-windows")).status_code, 200)
            self.assertEqual(approve.await_count, 1)

    async def test_week_windows_proxies_calendar_and_reports_upstream_errors(self):
        data = {"season": 2026, "windows": [{"week": 21, "start": "2026-12-12T08:00:00Z",
                                             "end": "2026-12-19T08:00:00Z"}]}
        with (patch.object(main.config, "ACCESS_CODE", "example-code"),
              patch.object(main.clients, "etl_week_windows", new_callable=AsyncMock, return_value=data) as fetch):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                self.assertEqual((await client.get("/week-windows", params={"season": 2026})).status_code, 401)
                response = await client.get("/week-windows", params={"season": 2026}, headers={"X-Access-Code": "example-code"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), data)
                self.assertEqual((await client.get("/week-windows", params={"season": 1900},
                                                   headers={"X-Access-Code": "example-code"})).status_code, 422)
            fetch.assert_awaited_once_with(2026)
        with patch.object(main.clients, "etl_week_windows", new_callable=AsyncMock,
                          side_effect=httpx.ConnectError("offline")):
            with self.assertRaises(HTTPException) as error:
                await main.week_windows(2026)
            self.assertEqual(error.exception.status_code, 502)

    def test_health(self):
        self.assertEqual(main.health(), {"status": "ok"})

    async def test_team_colors_proxies_the_catalog_and_reports_failure(self):
        data = {"season": 2026, "teams": {"Ohio State": ["#ba0c2f", "#ffffff"]}}
        with patch.object(main.clients, "etl_team_colors", new_callable=AsyncMock, return_value=data) as fetch:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                response = await client.get("/team-colors", params={"season": 2026})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), data)
                self.assertEqual((await client.get("/team-colors", params={"season": 1900})).status_code, 422)
            fetch.assert_awaited_once_with(2026)
        with patch.object(main.clients, "etl_team_colors", new_callable=AsyncMock, side_effect=httpx.ConnectError("offline")):
            with self.assertRaises(HTTPException) as error:
                await main.team_colors(2026)
            self.assertEqual(error.exception.status_code, 502)

    async def test_predict_runs_vector_store_calls_off_the_event_loop(self):
        on_loop_thread = []     # the test's event loop runs on the main thread

        def record(result):
            def call(*args):
                on_loop_thread.append(threading.current_thread() is threading.main_thread())
                return result
            return call

        response = SimpleNamespace(content=[SimpleNamespace(type="text", text="ok")])
        with (
            patch.object(main.clients, "etl_ingest", new_callable=AsyncMock, return_value=[]),
            patch.object(main.clients, "regression_predict", new_callable=AsyncMock,
                         return_value={"home_score": 28, "away_score": 21}),
            patch.object(main.clients, "etl_odds", new_callable=AsyncMock, return_value={
                "home_spread": -3.5, "home_moneyline": None, "away_moneyline": None}),
            patch.object(main.vectorstore, "upsert_documents", record(0)),
            patch.object(main, "ingest_guidance", record(0)),
            patch.object(main.vectorstore, "get_guidance", record([])),
            patch.object(main.vectorstore, "search_team", record([])),
            patch.object(main.news, "team_news", new_callable=AsyncMock, return_value=[]),
            patch.object(main.llm.messages, "create", new_callable=AsyncMock, return_value=response),
        ):
            await main.predict(main.PredictRequest(home_team="Ohio State", away_team="Michigan", refresh=True))
        # upsert, guidance ingest, guidance lookup, two team searches
        self.assertEqual(on_loop_thread, [False] * 5)

    async def test_predict_runs_refresh_and_returns_analysis(self):
        response = SimpleNamespace(content=[SimpleNamespace(type="text", text="Matchup analysis")])
        with (
            patch.object(main.clients, "etl_ingest", new_callable=AsyncMock, return_value=[{"id": "doc"}]) as ingest,
            patch.object(main.clients, "regression_predict", new_callable=AsyncMock, return_value={"home_score": 28, "away_score": 21}),
            patch.object(main.clients, "etl_odds", new_callable=AsyncMock, return_value={
                "home_spread": -7,
                "home_moneyline": -300,
                "away_moneyline": 250,
                "provider": "test",
                "as_of": "2026-10-19",
            }),
            patch.object(main.vectorstore, "upsert_documents", return_value=1),
            patch.object(main, "ingest_guidance"),
            patch.object(main, "analyze", return_value={"edge": 2}),
            patch.object(main, "guidance_topics", return_value=["model_edge"]),
            patch.object(main.vectorstore, "get_guidance", return_value=["A model edge is not a guarantee."]),
            patch.object(main.vectorstore, "search_team", return_value=[{"text": "team stats"}]),
            patch.object(main.news, "team_news", new_callable=AsyncMock, side_effect=[
                [{"date": "2026-10-29", "title": "QB update", "url": "https://x.com/qb", "snippet": "QB is probable."}],
                [],
            ]),
            patch.object(main.llm.messages, "create", new_callable=AsyncMock, return_value=response) as create,
        ):
            result = await main.predict(main.PredictRequest(
                home_team="Ohio State", away_team="Michigan", season=2026, refresh=True,
            ))

        half = config.HOME_FIELD_PTS / 2      # shown scores carry home field, so they match the margin
        self.assertEqual(result["predicted_score"], {"Ohio State": 28 + half, "Michigan": 21 - half})
        self.assertEqual(result["narrative"], "Matchup analysis")
        self.assertIn(f"Ohio State {28 + half:.1f} - Michigan {21 - half:.1f} (home field included",
                      create.await_args.kwargs["messages"][0]["content"])
        self.assertNotIn("plot_png_base64", result)
        ingest.assert_awaited_once_with(["Ohio State", "Michigan"], 2026)
        prompt = create.await_args.kwargs["messages"][0]["content"]
        self.assertIn("- A model edge is not a guarantee.", prompt)
        self.assertIn("- [2026-10-29] QB update (https://x.com/qb): QB is probable.", prompt)
        self.assertIn("RECENT NEWS - Michigan\n- (no recent news retrieved)", prompt)
        self.assertEqual(result["news"]["Ohio State"][0]["title"], "QB update")

    async def test_predict_passes_upstream_404_through_with_its_message(self):
        request = httpx.Request("GET", "http://etl-worker:8001/odds")
        message = "No betting lines found for Michigan at Ohio St in 2026"
        not_found = httpx.HTTPStatusError(
            "404", request=request, response=httpx.Response(404, json={"detail": message}, request=request))
        with (
            patch.object(main.clients, "regression_predict", new_callable=AsyncMock,
                         return_value={"home_score": 28, "away_score": 21}),
            patch.object(main.clients, "etl_odds", new_callable=AsyncMock, side_effect=not_found),
            patch.object(main.cloud_logging, "event") as event,
        ):
            with self.assertRaises(HTTPException) as raised:
                await main.predict(main.PredictRequest(home_team="Ohio St", away_team="Michigan"))
        self.assertEqual((raised.exception.status_code, raised.exception.detail), (404, message))
        event.assert_not_called()      # a typo is not an outage, so no upstream_error alert

    def test_upstream_sign_in_failure_stays_bad_gateway(self):
        request = httpx.Request("POST", "https://bettor-etl.run.app/slate")
        forbidden = httpx.HTTPStatusError(
            "403", request=request, response=httpx.Response(403, text="Forbidden", request=request))
        self.assertEqual(main._upstream_error(forbidden).status_code, 502)

    async def test_predict_maps_upstream_http_error_to_bad_gateway(self):
        request = httpx.Request("POST", "http://regression-service:8002/predict")
        with patch.object(
            main.clients,
            "regression_predict",
            new_callable=AsyncMock,
            side_effect=httpx.ConnectError("offline", request=request),
        ):
            with self.assertRaises(HTTPException) as raised:
                await main.predict(main.PredictRequest(home_team="Ohio State", away_team="Michigan"))
        self.assertEqual(raised.exception.status_code, 502)

    async def test_predict_adds_no_home_field_points_at_a_neutral_site(self):
        response = SimpleNamespace(content=[SimpleNamespace(type="text", text="ok")])
        margins = {}
        for neutral in (True, False):
            with (
                patch.object(main.clients, "regression_predict", new_callable=AsyncMock,
                             return_value={"home_score": 28, "away_score": 21}),
                patch.object(main.clients, "etl_odds", new_callable=AsyncMock, return_value={
                    "home_spread": -2.5, "home_moneyline": -135, "away_moneyline": 115, "neutral_site": neutral}),
                patch.object(main.vectorstore, "get_guidance", return_value=[]),
                patch.object(main.vectorstore, "search_team", return_value=[]),
                patch.object(main.news, "team_news", new_callable=AsyncMock, return_value=[]),
                patch.object(main.llm.messages, "create", new_callable=AsyncMock, return_value=response),
            ):
                result = await main.predict(main.PredictRequest(home_team="Army", away_team="Navy"))
            margins[neutral] = result["betting_analysis"]["predicted_margin_home"]
            self.assertEqual(result["predicted_score"]["Army"] - result["predicted_score"]["Navy"], margins[neutral])
        self.assertEqual(margins, {True: 7, False: 7 + config.HOME_FIELD_PTS})

    async def test_week_predicts_and_analyzes_every_slate_game(self):
        slate = {"season": 2026, "week": 9, "games": [
            {"game_id": 1, "home_team": "Ohio State", "away_team": "Michigan",
             "odds": {"home_spread": -3.5, "home_moneyline": -170, "away_moneyline": 145}},
            {"game_id": 2, "home_team": "Texas", "away_team": "Rice", "odds": None},
            {"game_id": 3, "home_team": "Navy", "away_team": "New Team", "odds": None},
        ]}
        batch = {
            "predictions": [
                {"home_team": "Ohio State", "away_team": "Michigan", "home_score": 28, "away_score": 21,
                 "home_range_50": [24, 31], "away_range_50": [17, 25]},
                {"home_team": "Texas", "away_team": "Rice", "home_score": 42, "away_score": 10,
                 "home_range_50": [38, 46], "away_range_50": [7, 14]},
            ],
            "skipped": [{"home_team": "Navy", "away_team": "New Team", "reason": "No stats"}],
        }
        with (
            patch.object(main.clients, "etl_refresh", new_callable=AsyncMock) as refresh,
            patch.object(main.clients, "etl_slate", new_callable=AsyncMock, return_value=slate) as get_slate,
            patch.object(main.clients, "regression_predict_batch", new_callable=AsyncMock, return_value=batch),
        ):
            result = await main.predict_week(main.WeekRequest())

        refresh.assert_not_awaited()
        get_slate.assert_awaited_once_with(2026, None)
        self.assertEqual(result["week"], 9)
        self.assertEqual([g["game_id"] for g in result["games"]], [1, 2])
        self.assertEqual(result["games"][0]["betting_analysis"]["spread"]["pick"], "Ohio State")
        half = config.HOME_FIELD_PTS / 2
        self.assertEqual(result["games"][0]["predicted_score"], {"Ohio State": 28 + half, "Michigan": 21 - half})
        self.assertEqual(result["games"][0]["predicted_range_50"],
                         {"Ohio State": [24 + half, 31 + half], "Michigan": [17 - half, 25 - half]})
        self.assertIsNone(result["games"][1]["betting_analysis"])
        self.assertEqual(len(result["skipped"]), 1)
        self.assertEqual([(o["game_id"], o["market"], o["pick"]) for o in result["opportunities"]],
                         [(1, "spread", "Ohio State")])

    async def test_week_refresh_reloads_the_stats_and_the_vector_store_from_one_scrape(self):
        on_loop_thread = []
        docs = [{"id": "2026:Ohio State:summary", "text": "stats", "metadata": {"team": "Ohio State"}}]

        def record(result):
            def call(*args):
                on_loop_thread.append(threading.current_thread() is threading.main_thread())
                return result
            return call

        with (
            patch.object(main.clients, "etl_refresh", new_callable=AsyncMock,
                         return_value={"rows": 4, "data_version": {"id": "v"}, "documents": docs}) as refresh,
            patch.object(main.clients, "etl_slate", new_callable=AsyncMock,
                         return_value={"season": 2026, "week": 9, "games": []}),
            patch.object(main.clients, "regression_predict_batch", new_callable=AsyncMock,
                         return_value={"predictions": [], "skipped": []}),
            patch.object(main.vectorstore, "upsert_documents", side_effect=record(1)) as upsert,
            patch.object(main, "ingest_guidance", side_effect=record(None)) as guidance,
        ):
            result = await main.predict_week(main.WeekRequest(refresh=True))

        refresh.assert_awaited_once_with(2026, documents=True)
        upsert.assert_called_once_with(docs)
        guidance.assert_called_once_with()
        self.assertEqual(on_loop_thread, [False, False])     # embedding runs off the event loop
        self.assertEqual(result["games"], [])


class BettingTests(unittest.TestCase):
    pred = {"home_score": 28, "away_score": 21}
    odds = {"home_spread": -3.5, "home_moneyline": -170, "away_moneyline": 145}

    def game(self, game_id, analysis, **extra):
        return {"game_id": game_id, "home_team": "H", "away_team": "A", "betting_analysis": analysis, **extra}

    def test_analyze_adds_home_field_except_at_neutral_sites(self):
        self.assertEqual(betting.analyze("H", "A", self.pred, self.odds)["margin_sd"], config.MARGIN_SD)
        home = betting.analyze("H", "A", self.pred, self.odds)
        neutral = betting.analyze("H", "A", self.pred, self.odds, neutral_site=True)
        self.assertEqual(home["predicted_margin_home"], 7 + config.HOME_FIELD_PTS)
        self.assertEqual(neutral["predicted_margin_home"], 7)

    def test_shown_scores_split_home_field_and_keep_the_total(self):
        shown = betting.shown_scores("H", "A", {**self.pred, "home_range_50": [24, 31], "away_range_50": None})
        h, a = shown["predicted_score"]["H"], shown["predicted_score"]["A"]
        self.assertEqual(h - a, betting.analyze("H", "A", self.pred, self.odds)["predicted_margin_home"])
        self.assertEqual(h + a, 49)
        self.assertIsNone(shown["predicted_range_50"]["A"])
        neutral = betting.shown_scores("H", "A", self.pred, neutral_site=True)
        self.assertEqual(neutral["predicted_score"], {"H": 28, "A": 21})

    def test_best_bet_skips_moneylines_beyond_price_limit(self):
        analysis = betting.analyze("H", "A", {"home_score": 20, "away_score": 21},
                                   {"home_spread": 14.0, "home_moneyline": 900, "away_moneyline": -1500})
        self.assertEqual(betting.best_bet(analysis)["market"], "spread")

    def test_rank_drops_low_ev_and_sorts_caution_games_last(self):
        modest = betting.analyze("H", "A", self.pred, self.odds)                       # 6.5-pt edge
        huge = betting.analyze("H", "A", {"home_score": 45, "away_score": 10}, self.odds)  # 34.5-pt edge
        none = betting.analyze("H", "A", {"home_score": 21, "away_score": 21},
                               {"home_spread": -3.0, "home_moneyline": None, "away_moneyline": None})
        ranked = betting.rank_opportunities([
            self.game(1, huge), self.game(2, none), self.game(3, modest),
            self.game(4, modest, completed=True), self.game(5, None),
        ])
        self.assertEqual([(b["game_id"], b["rank"], b["caution"]) for b in ranked], [(3, 1, False), (1, 2, True)])


class PortfolioTests(unittest.TestCase):
    def opp(self, game_id, win_prob, price=-110, caution=False):
        ev = betting.expected_value(win_prob, price)
        return {"game_id": game_id, "rank": game_id, "win_prob": win_prob, "price": price,
                "expected_value_per_$1": ev, "caution": caution}

    def test_full_kelly(self):
        # 55% at -110: (0.909 * 0.55 - 0.45) / 0.909 = 5.5% of bankroll
        self.assertAlmostEqual(portfolio.full_kelly(0.55, -110), 0.055, places=3)
        self.assertEqual(portfolio.full_kelly(0.40, -110), 0.0)

    def test_allocate_caps_each_bet_and_skips_caution_games(self):
        plan = portfolio.allocate([self.opp(1, 0.70), self.opp(2, 0.55), self.opp(3, 0.70, caution=True)],
                                  bankroll=1000, max_total_pct=1.0)
        stakes = {b["game_id"]: b["stake"] for b in plan["bets"]}
        self.assertEqual(stakes, {1: 30, 2: 13})     # 1 hits the 3% cap; 2 is a quarter of 5.5% ($13.75, rounded down)
        self.assertEqual(plan["total_staked"], 43)

    def test_allocate_scales_down_to_the_weekly_cap(self):
        plan = portfolio.allocate([self.opp(i, 0.70) for i in range(1, 11)], bankroll=1000)
        self.assertEqual(plan["kelly_total_pct"], 0.3)
        self.assertEqual(plan["total_staked"], 150)
        self.assertTrue(0 <= plan["prob_losing_week"] <= 1)

    def test_stakes_never_round_past_the_caps(self):
        one = portfolio.allocate([self.opp(1, 0.70)], bankroll=1017)              # 3% cap = $30.51
        self.assertEqual(one["bets"][0]["stake"], 30)
        week = portfolio.allocate([self.opp(i, 0.70) for i in range(1, 11)], bankroll=1035)  # 15% = $155.25
        self.assertLessEqual(week["total_staked"], 155.25)

    def test_allocate_endpoint_passes_settings_through(self):
        req = main.AllocateRequest(bankroll=500, opportunities=[self.opp(1, 0.60)], kelly_multiplier=0.5)
        plan = main.allocate(req)
        self.assertEqual(plan["settings"]["kelly_multiplier"], 0.5)
        self.assertEqual(plan["bets"][0]["stake"], 15)   # half Kelly is 8%, capped at 3% of $500


def _analysis(margin, home_spread, pick, pick_line):
    return {"predicted_margin_home": margin, "spread": {"home_spread": home_spread, "pick": pick, "pick_line": pick_line}}


WEEK = {"season": 2026, "week": 9, "games": [
    {"game_id": 1, "home_team": "H1", "away_team": "A1", "start_date": "2026-10-31T16:00:00.000Z",
     "betting_analysis": _analysis(10.0, -3.5, "H1", -3.5)},
    {"game_id": 2, "home_team": "H2", "away_team": "A2", "start_date": "2026-10-31T19:00:00.000Z",
     "betting_analysis": _analysis(-2.0, 1.5, "A2", -1.5)},
    {"game_id": 3, "home_team": "H3", "away_team": "A3", "start_date": "2026-10-27T23:00:00.000Z",
     "betting_analysis": _analysis(3.0, -7.0, "A3", 7.0)},
]}
ALLOCATION = {"bankroll": 1000, "settings": {"kelly_multiplier": 0.25}, "bets": [
    {"game_id": 1, "market": "spread", "pick": "H1", "line": -3.5, "price": -110, "stake": 30},
    {"game_id": 2, "market": "moneyline", "pick": "A2", "line": None, "price": 150, "stake": 20},
    {"game_id": 3, "market": "spread", "pick": "A3", "line": 7.0, "price": -110, "stake": 10},
]}
LOCK_TIME = dt.datetime(2026, 10, 29, tzinfo=dt.timezone.utc)   # Thursday: game 3 (Tuesday) has started


def _final(game_id, home, away, home_points, away_points, odds):
    return {"game_id": game_id, "home_team": home, "away_team": away, "completed": True,
            "home_points": home_points, "away_points": away_points, "odds": odds}


FINAL = [
    _final(1, "H1", "A1", 31, 24, {"home_spread": -5.0}),                          # H1 -3.5 covers; closed -5
    _final(2, "H2", "A2", 20, 17, {"home_spread": -1.5, "home_moneyline": -125, "away_moneyline": 105}),
]


class StorageTests(unittest.TestCase):
    def test_local_store_is_write_once_unless_overwriting(self):
        with TemporaryDirectory() as d:
            store = storage.LocalStore(d)
            store.write("weeks/2026/week-09/plan.json", b"1", "application/json")
            with self.assertRaises(FileExistsError):
                store.write("weeks/2026/week-09/plan.json", b"2", "application/json")
            store.write("weeks/2026/week-09/results.json", b"3", "application/json", overwrite=True)
            store.write("weeks/2026/week-09/results.json", b"4", "application/json", overwrite=True)
            self.assertEqual(store.read("weeks/2026/week-09/plan.json"), b"1")
            self.assertEqual(store.read("weeks/2026/week-09/results.json"), b"4")
            self.assertIsNone(store.read("weeks/2026/week-10/plan.json"))
            self.assertEqual(store.list("weeks/2026/"),
                             ["weeks/2026/week-09/plan.json", "weeks/2026/week-09/results.json"])


class TrackingTests(unittest.TestCase):
    def test_build_plan_drops_games_that_already_kicked_off(self):
        plan = tracking.build_plan(WEEK, ALLOCATION, LOCK_TIME, None)
        self.assertEqual([b["game_id"] for b in plan["bets"]], [1, 2])
        self.assertEqual([g["game_id"] for g in plan["games"]], [1, 2])
        self.assertEqual((plan["excluded_started"], plan["total_staked"]), ([3], 50))
        self.assertEqual(plan["model_settings"]["HOME_FIELD_PTS"], config.HOME_FIELD_PTS)

    def test_grade_scores_bets_closing_line_and_model(self):
        plan = tracking.build_plan(WEEK, ALLOCATION, LOCK_TIME, None)
        results = tracking.grade(plan, FINAL, LOCK_TIME)
        spread, ml = results["bets"]
        self.assertEqual((spread["result"], spread["profit"], spread["closing_line_value"]), ("win", 27.27, 1.5))
        self.assertEqual((ml["result"], ml["profit"]), ("loss", -20))
        self.assertAlmostEqual(ml["closing_line_value"], round(betting.implied_prob(105) - betting.implied_prob(150), 3))
        self.assertEqual(results["record"], {"win": 1, "loss": 1, "push": 0, "pending": 0})
        self.assertEqual((results["staked"], results["profit"], results["roi"]), (50, 7.27, 0.145))
        self.assertTrue(results["complete"])
        # game 1: model +10, line +3.5, actual +7 (errors 3 and 3.5); game 2: model -2, line -1.5, actual +3 (5 and 4.5)
        self.assertEqual(results["model"], {"games": 2, "model_mae": 4.0, "market_mae": 4.0, "ats_win_pct": 0.5})

    def test_grade_leaves_unfinished_games_pending(self):
        plan = tracking.build_plan(WEEK, ALLOCATION, LOCK_TIME, None)
        results = tracking.grade(plan, FINAL[:1], LOCK_TIME)
        self.assertEqual(results["bets"][1]["result"], "pending")
        self.assertFalse(results["complete"])
        self.assertEqual(results["staked"], 30)

    def test_spread_push(self):
        game = _final(1, "H1", "A1", 24, 21, None)
        self.assertEqual(tracking._result("spread", "A1", 3.0, game), "push")


class LockAndGradeEndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dir = TemporaryDirectory()
        patcher = patch.object(storage, "_store", storage.LocalStore(self.dir.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.dir.cleanup)
        week = {**WEEK, "games": [{**g, "start_date": "2099-01-01T00:00:00.000Z"} for g in WEEK["games"]]}
        self.lock_request = main.LockRequest(week=week, allocation=ALLOCATION)

    def test_lock_rejects_a_malformed_week_without_writing_anything(self):
        bad_weeks = [
            {**self.lock_request.week, "season": "../../escaped"},   # would become the storage path
            {**self.lock_request.week, "week": "9"},
            {**self.lock_request.week, "week": True},
            {k: v for k, v in self.lock_request.week.items() if k != "games"},
        ]
        with patch.object(main, "_data_version", return_value=None):
            for week in bad_weeks:
                with self.assertRaises(HTTPException) as raised:
                    main.lock_plan(main.LockRequest(week=week, allocation=ALLOCATION))
                self.assertEqual(raised.exception.status_code, 422, week.get("season"))
            with self.assertRaises(HTTPException) as raised:
                main.lock_plan(main.LockRequest(week=self.lock_request.week, allocation={}))
            self.assertEqual(raised.exception.status_code, 422)
        self.assertEqual(storage.list_paths(""), [])
        self.assertFalse((Path(self.dir.name).parent / "escaped").exists())

    async def test_lock_once_then_grade(self):
        with patch.object(main, "_data_version", return_value=None):
            locked = main.lock_plan(self.lock_request)
            self.assertEqual((locked["path"], locked["bets"]), ("weeks/2026/week-09/plan.json", 3))
            with self.assertRaises(HTTPException) as raised:
                main.lock_plan(self.lock_request)
        self.assertEqual(raised.exception.status_code, 409)

        before = main.performance(2026)
        self.assertEqual(before["weeks"], [{"week": 9, "graded": False, "bets": 3, "total_staked": 60}])

        final = {"season": 2026, "week": 9, "games": FINAL + [_final(3, "H3", "A3", 30, 27, None)]}
        with patch.object(main.clients, "etl_slate", new_callable=AsyncMock, return_value=final) as slate:
            summary = await main.grade_weeks(main.GradeRequest())
            await main.grade_weeks(main.GradeRequest())     # complete weeks aren't fetched again
        slate.assert_awaited_once_with(2026, 9)
        self.assertEqual(summary["weeks"][0]["record"], {"win": 2, "loss": 1, "push": 0, "pending": 0})
        self.assertEqual(summary["totals"]["profit"], 16.36)

    async def test_grade_maps_storage_failures_to_bad_gateway(self):
        with patch.object(storage, "list_paths", side_effect=RuntimeError("bucket unreachable")):
            with self.assertRaises(HTTPException) as raised:
                await main.grade_weeks(main.GradeRequest())
        self.assertEqual(raised.exception.status_code, 502)
        self.assertIn("bucket unreachable", raised.exception.detail)

    async def test_grade_reads_and_writes_plans_off_the_event_loop(self):
        with patch.object(main, "_data_version", return_value=None):
            main.lock_plan(self.lock_request)
        threads = []
        real = {name: getattr(storage, name) for name in ("list_paths", "read_json", "write_json")}

        def spy(name):
            def call(*args, **kwargs):
                threads.append(threading.current_thread() is threading.main_thread())
                return real[name](*args, **kwargs)
            return call

        final = {"season": 2026, "week": 9, "games": FINAL + [_final(3, "H3", "A3", 30, 27, None)]}
        with (
            patch.object(main.clients, "etl_slate", new_callable=AsyncMock, return_value=final),
            patch.multiple(storage, **{name: spy(name) for name in real}),
        ):
            await main.grade_weeks(main.GradeRequest())
        self.assertTrue(threads)
        self.assertNotIn(True, threads)     # no storage call ran on the event loop's thread


if __name__ == "__main__":
    unittest.main()
