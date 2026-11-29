"""/predict/stream and /ask: the analysis and follow-up answers as server-sent events."""
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

import app.main as main


class FakeStream:
    """Stands in for `llm.messages.stream(...)`: yields text pieces, then a final message."""

    def __init__(self, pieces, fail_after=None):
        self.pieces, self.fail_after, self.kwargs = pieces, fail_after, None

    def __call__(self, **kwargs):
        self.kwargs = kwargs
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    @property
    async def text_stream(self):
        for i, piece in enumerate(self.pieces):
            if self.fail_after is not None and i == self.fail_after:
                raise RuntimeError("connection dropped")
            yield piece

    async def get_final_message(self):
        return SimpleNamespace(usage=SimpleNamespace(input_tokens=1200, output_tokens=300))


async def read_events(response) -> list[tuple[str, dict]]:
    """Parses a StreamingResponse body into (event, data) pairs."""
    body = "".join([chunk async for chunk in response.body_iterator])
    events = []
    for block in body.strip().split("\n\n"):
        name, data = block.split("\n")
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


def matchup_patches():
    return (
        patch.object(main.clients, "regression_predict", new_callable=AsyncMock, return_value={
            "home_score": 27.4, "away_score": 24.1, "home_range_50": [21, 33], "away_range_50": [18, 30]}),
        patch.object(main.clients, "etl_odds", new_callable=AsyncMock, return_value={
            "home_spread": -3.5, "home_moneyline": -165, "away_moneyline": 140}),
        patch.object(main.vectorstore, "get_guidance", return_value=["Expected value explained."]),
        patch.object(main.vectorstore, "search_team", return_value=["team stats"]),
        patch.object(main.news, "team_news", new_callable=AsyncMock, return_value=[]),
    )


class PredictStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_sends_the_numbers_first_then_the_analysis_as_it_is_written(self):
        fake = FakeStream(["**Prediction", " narrative**", " Ohio State by 3."])
        p1, p2, p3, p4, p5 = matchup_patches()
        with p1, p2, p3, p4, p5, patch.object(main.llm.messages, "stream", fake), \
                patch.object(main.cloud_logging, "event") as event:
            response = await main.predict_stream(main.PredictRequest(home_team="Ohio State", away_team="Michigan"))
            events = await read_events(response)

        self.assertEqual(response.media_type, "text/event-stream")
        self.assertEqual(response.headers["x-accel-buffering"], "no")
        self.assertEqual([name for name, _ in events], ["matchup", "delta", "delta", "delta", "done"])
        matchup = events[0][1]
        half = main.config.HOME_FIELD_PTS / 2     # the shown scores carry home field
        self.assertEqual(matchup["predicted_score"], {"Ohio State": round(27.4 + half, 1), "Michigan": round(24.1 - half, 1)})
        self.assertEqual(matchup["predicted_range_50"], {"Ohio State": [21 + half, 33 + half], "Michigan": [18 - half, 30 - half]})
        self.assertIn("Matchup: Michigan at Ohio State", matchup["context"])
        self.assertEqual("".join(d["text"] for name, d in events if name == "delta"),
                         "**Prediction narrative** Ohio State by 3.")
        self.assertEqual(fake.kwargs["system"], main.SYSTEM)
        self.assertEqual(fake.kwargs["messages"], [{"role": "user", "content": matchup["context"]}])
        llm_calls = [c for c in event.call_args_list if c.args[1] == "llm_call"]
        self.assertEqual(len(llm_calls), 1)
        self.assertEqual(llm_calls[0].kwargs["output_tokens"], 300)

    async def test_an_unknown_team_is_an_ordinary_404_before_anything_streams(self):
        request = httpx.Request("POST", "http://regression/predict")
        not_found = httpx.HTTPStatusError("404", request=request, response=httpx.Response(
            404, request=request, json={"detail": "No stats for Ohio Stat"}))
        with patch.object(main.clients, "regression_predict", new_callable=AsyncMock, side_effect=not_found), \
                patch.object(main.clients, "etl_odds", new_callable=AsyncMock):
            with self.assertRaises(HTTPException) as caught:
                await main.predict_stream(main.PredictRequest(home_team="Ohio Stat", away_team="Michigan"))
        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(caught.exception.detail, "No stats for Ohio Stat")

    async def test_an_llm_failure_part_way_arrives_as_an_error_event(self):
        p1, p2, p3, p4, p5 = matchup_patches()
        with p1, p2, p3, p4, p5, patch.object(main.llm.messages, "stream", FakeStream(["Ohio", " State"], fail_after=1)), \
                patch.object(main.cloud_logging, "event") as event:
            response = await main.predict_stream(main.PredictRequest(home_team="Ohio State", away_team="Michigan"))
            events = await read_events(response)
        self.assertEqual([name for name, _ in events], ["matchup", "delta", "error"])
        self.assertIn("Try again", events[-1][1]["message"])
        self.assertIn("llm_failed", [c.args[1] for c in event.call_args_list])


class AskTests(unittest.IsolatedAsyncioTestCase):
    async def test_answers_with_the_game_context_and_the_conversation_so_far(self):
        fake = FakeStream(["The model", " likes Ohio State's offense."])
        req = main.AskRequest(
            context="Matchup: Michigan at Ohio State",
            history=[{"role": "assistant", "content": "The analysis."},
                     {"role": "user", "content": "Is it close?"},
                     {"role": "assistant", "content": "Yes, within a field goal."}],
            question="Why is the model higher than the market?")
        with patch.object(main.llm.messages, "stream", fake), patch.object(main.cloud_logging, "event"):
            events = await read_events(await main.ask(req))

        self.assertEqual([name for name, _ in events], ["delta", "delta", "done"])
        self.assertEqual(fake.kwargs["system"], main.ASK_SYSTEM)
        self.assertEqual(fake.kwargs["max_tokens"], 600)
        self.assertEqual([m["role"] for m in fake.kwargs["messages"]],
                         ["user", "assistant", "user", "assistant", "user"])
        self.assertEqual(fake.kwargs["messages"][0]["content"], "Matchup: Michigan at Ohio State")
        self.assertEqual(fake.kwargs["messages"][-1]["content"], "Why is the model higher than the market?")

    def test_the_history_must_start_with_the_analysis_and_alternate(self):
        for history in ([{"role": "user", "content": "hi"}],
                        [{"role": "assistant", "content": "a"}, {"role": "assistant", "content": "b"}],
                        []):
            with self.subTest(history=history), self.assertRaises(ValidationError):
                main.AskRequest(context="c", history=history, question="q")

    def test_questions_are_kept_short(self):
        with self.assertRaises(ValidationError):
            main.AskRequest(context="c", history=[{"role": "assistant", "content": "a"}], question="x" * 501)


if __name__ == "__main__":
    unittest.main()
