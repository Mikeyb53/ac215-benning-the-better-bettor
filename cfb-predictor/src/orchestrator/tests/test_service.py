import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException

os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

import app.main as main


class OrchestratorServiceTests(unittest.IsolatedAsyncioTestCase):
    def test_health(self):
        self.assertEqual(main.health(), {"status": "ok"})

    async def test_predict_runs_refresh_and_returns_analysis(self):
        response = SimpleNamespace(content=[SimpleNamespace(type="text", text="Matchup analysis")])
        with (
            patch.object(main.clients, "etl_ingest", new_callable=AsyncMock, return_value=[{"id": "doc"}]) as ingest,
            patch.object(main.clients, "regression_predict", new_callable=AsyncMock, return_value={"home_score": 28, "away_score": 21, "plot_png_base64": "plot"}),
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

        self.assertEqual(result["predicted_score"], {"Ohio State": 28, "Michigan": 21})
        self.assertEqual(result["narrative"], "Matchup analysis")
        self.assertEqual(result["plot_png_base64"], "plot")
        ingest.assert_awaited_once_with(["Ohio State", "Michigan"], 2026)
        prompt = create.await_args.kwargs["messages"][0]["content"]
        self.assertIn("- A model edge is not a guarantee.", prompt)
        self.assertIn("- [2026-10-29] QB update (https://x.com/qb): QB is probable.", prompt)
        self.assertIn("RECENT NEWS - Michigan\n- (no recent news retrieved)", prompt)
        self.assertEqual(result["news"]["Ohio State"][0]["title"], "QB update")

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


if __name__ == "__main__":
    unittest.main()