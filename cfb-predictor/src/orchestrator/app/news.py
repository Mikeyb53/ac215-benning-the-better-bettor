"""Recent team news via the Exa search API (https://docs.exa.ai/reference/search).
  POST /search {"query", "category": "news", "startPublishedDate", "contents": {"highlights"}}
    -> {"results": [{"title", "url", "publishedDate", "highlights": [str]}]}
Optional: with no EXA_API_KEY, or if Exa is unreachable, the prediction runs without news.
"""
import datetime as dt
import logging

import httpx
from . import config

log = logging.getLogger("orchestrator.news")
EXA_URL = "https://api.exa.ai/search"
TIMEOUT = httpx.Timeout(15.0)
HIGHLIGHT_QUERY = "injuries, suspensions, starting quarterback status, coaching changes, weather"


async def team_news(team: str, num_results: int = 3) -> list[dict]:
    """Return recent news for one team, newest first: [{"date", "title", "url", "snippet"}]."""
    if not config.EXA_API_KEY:
        return []
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=config.EXA_NEWS_DAYS)
    body = {
        "query": f"{team} college football injury and roster news",
        "type": "auto",
        "category": "news",
        "numResults": num_results,
        "startPublishedDate": since.isoformat(timespec="seconds"),
        "contents": {"highlights": {"query": f"{team} {HIGHLIGHT_QUERY}", "maxCharacters": 400}},
    }
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as c:
            r = await c.post(EXA_URL, json=body, headers={"x-api-key": config.EXA_API_KEY})
            r.raise_for_status()
            results = r.json().get("results", [])
    except (httpx.HTTPError, ValueError) as e:
        log.warning("Exa news lookup failed for %s: %s", team, e)
        return []

    results.sort(key=lambda x: x.get("publishedDate") or "", reverse=True)
    items = []
    for res in results:
        snippet = " ".join(h.strip() for h in res.get("highlights") or [] if h.strip())
        if not snippet:
            continue
        items.append({
            "date": (res.get("publishedDate") or "undated")[:10],
            "title": res.get("title") or "Untitled",
            "url": res.get("url"),
            "snippet": snippet,
        })
    return items
