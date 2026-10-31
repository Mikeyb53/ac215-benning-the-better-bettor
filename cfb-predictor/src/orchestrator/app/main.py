import logging
from pathlib import Path
from anthropic import AsyncAnthropic
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
import httpx
import asyncio

from . import clients, config, news, vectorstore
from .betting import analyze, guidance_topics
from .betting_guidance import ingest_guidance
from .prompt import SYSTEM, build_prompt

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("orchestrator")
app = FastAPI(title="CFB Predictor Orchestrator")
llm = AsyncAnthropic()  # reads ANTHROPIC_API_KEY from env


@app.get("/", include_in_schema=False)
def ui():
    return FileResponse(STATIC_DIR / "index.html")

@app.get("/health")
def health():
    return {"status": "ok"}


STATIC_DIR = Path(__file__).parent / "static"

class PredictRequest(BaseModel):
    home_team: str
    away_team: str
    season: int = 2026
    refresh: bool = False   # re-run ETL before predicting


@app.post("/predict")
async def predict(req: PredictRequest):
    h, a, s = req.home_team, req.away_team, req.season
    try:
        if req.refresh:
            docs = await clients.etl_ingest([h, a], s)
            n = await asyncio.to_thread(vectorstore.upsert_documents, docs)
            # n = vectorstore.upsert_documents(docs)
            ingest_guidance()
            log.info("ingested %d documents", n)

        pred = await clients.regression_predict(h, a, s)
        odds = await clients.etl_odds(h, a, s)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Upstream service error: {e}")

    analysis = analyze(h, a, pred, odds)
    topics = guidance_topics(analysis)
    guidance = vectorstore.get_guidance(topics)
    q = "offense defense scoring efficiency recent form strength of schedule"
    home_ctx = await asyncio.to_thread(vectorstore.search_team, h, s, q)
    # home_ctx = vectorstore.search_team(h, s, q)
    away_ctx = vectorstore.search_team(a, s, q)
    home_news, away_news = await asyncio.gather(news.team_news(h), news.team_news(a))
    prompt = build_prompt(h, a, s, pred, odds, analysis, home_ctx, away_ctx, guidance, home_news, away_news)

    msg = await llm.messages.create(
        model=config.ANTHROPIC_MODEL,
        max_tokens=4000,
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    narrative = "".join(b.text for b in msg.content if b.type == "text")
    return {
        "predicted_score": {h: pred["home_score"], a: pred["away_score"]},
        "odds": odds,
        "betting_analysis": analysis,
        "narrative": narrative,
        "coach_topics": topics, 
        "news": {h: home_news, a: away_news},
        "plot_png_base64": pred.get("plot_png_base64"),
    }
