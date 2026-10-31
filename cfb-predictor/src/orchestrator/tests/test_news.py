import json
import unittest
from unittest.mock import patch

import httpx

from app import news

REAL_CLIENT = httpx.AsyncClient


def client_with(handler):
    """Patch target for news.httpx.AsyncClient that routes requests to `handler`."""
    return lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw)


class TeamNewsTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_api_key_skips_lookup(self):
        def handler(request):
            raise AssertionError("Exa should not be called without an API key")

        with patch.object(news.config, "EXA_API_KEY", None), \
             patch.object(news.httpx, "AsyncClient", client_with(handler)):
            self.assertEqual(await news.team_news("Ohio State"), [])

    async def test_parses_results_newest_first(self):
        seen = {}

        def handler(request):
            seen["key"] = request.headers["x-api-key"]
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"results": [
                {"title": "Old", "url": "https://a.com/1", "publishedDate": "2026-10-25T10:00:00.000Z",
                 "highlights": ["Starting QB listed as questionable."]},
                {"title": "New", "url": "https://b.com/2", "publishedDate": "2026-10-29T08:00:00.000Z",
                 "highlights": ["Left tackle out for the season. ", "Backup to start."]},
                {"title": "No highlights", "url": "https://c.com/3", "publishedDate": "2026-10-28"},
            ]})

        with patch.object(news.config, "EXA_API_KEY", "test-exa"), \
             patch.object(news.httpx, "AsyncClient", client_with(handler)):
            items = await news.team_news("Ohio State")

        self.assertEqual(seen["key"], "test-exa")
        self.assertEqual(seen["body"]["category"], "news")
        self.assertIn("Ohio State", seen["body"]["query"])
        self.assertIn("startPublishedDate", seen["body"])
        self.assertEqual(items, [
            {"date": "2026-10-29", "title": "New", "url": "https://b.com/2",
             "snippet": "Left tackle out for the season. Backup to start."},
            {"date": "2026-10-25", "title": "Old", "url": "https://a.com/1",
             "snippet": "Starting QB listed as questionable."},
        ])

    async def test_http_error_returns_empty(self):
        with patch.object(news.config, "EXA_API_KEY", "test-exa"), \
             patch.object(news.httpx, "AsyncClient", client_with(lambda r: httpx.Response(401))):
            self.assertEqual(await news.team_news("Ohio State"), [])


if __name__ == "__main__":
    unittest.main()
