"""Retrieval demo: one complete query -> retrieved-context flow against Qdrant.

Run from the cfb-predictor folder
(stack up, data already loaded with a /predict request using refresh=true):

    docker compose exec -T orchestrator python -m app.retrieval_demo \
        --team "Ohio State" --season 2026

Optional extras:
    --query "passing offense and turnovers"     # custom question
    --limit 3                                   # how many chunks to retrieve
    --guidance model_edge vig                   # also fetch betting-guidance topics
    --json                                      # machine-readable output
"""
import argparse
import json

from qdrant_client import models

from . import config, vectorstore

DEFAULT_QUERY = "offense defense scoring efficiency recent form strength of schedule"


def embed_preview(text: str) -> dict:
    """Embed the query with the same model Qdrant uses, just to show what a vector looks like."""
    try:
        from fastembed import TextEmbedding

        vec = list(TextEmbedding(config.EMBEDDING_MODEL).embed([text]))[0]
        return {
            "dimensions": len(vec),
            "first_5_values": [round(float(x), 4) for x in vec[:5]],
        }
    except Exception as e:  # preview only, never block the demo
        return {"error": str(e)}


def collection_size():
    try:
        return vectorstore.client.get_collection(config.COLLECTION).points_count
    except Exception:
        return None


def run(team: str, season: int, query: str, limit: int, guidance_topics) -> dict:
    flt = models.Filter(
        must=[
            models.FieldCondition(key="team", match=models.MatchValue(value=team)),
            models.FieldCondition(key="season", match=models.MatchValue(value=season)),
        ]
    )
    error = None
    try:
        hits = vectorstore.client.query(
            collection_name=config.COLLECTION,
            query_text=query,
            query_filter=flt,
            limit=limit,
        )
    except Exception as e:
        hits, error = [], str(e)

    docs = [h.document for h in hits]
    result = {
        "input": {"query": query, "filter": {"team": team, "season": season}, "top_k": limit},
        "database": {
            "collection": config.COLLECTION,
            "points_stored": collection_size(),
            "embedding_model": config.EMBEDDING_MODEL,
        },
        "query_embedding": embed_preview(query),
        "retrieved": [
            {
                "rank": i,
                "score": round(float(h.score), 4),
                "metadata": h.metadata,
                "text": h.document,
            }
            for i, h in enumerate(hits, start=1)
        ],
        "prompt_context": "\n".join(f"- {d}" for d in docs) or "- (no stats retrieved)",
        "matches_predict_pipeline": docs == vectorstore.search_team(team, season, query, limit),
    }
    if error:
        result["error"] = error

    if guidance_topics:
        getter = getattr(vectorstore, "get_guidance", None)
        result["guidance"] = {
            "topics_requested": guidance_topics,
            "retrieved": getter(guidance_topics) if getter else [],
        }
    return result


def print_report(r: dict) -> None:
    short = lambda s, n=400: s if len(s) <= n else s[:n] + " ..."
    print("=== RETRIEVAL DEMO ===")
    print("\nINPUT")
    print(f"  query:  {r['input']['query']}")
    print(f"  filter: team={r['input']['filter']['team']}, season={r['input']['filter']['season']}")
    print(f"  top-k:  {r['input']['top_k']}")
    print("\nVECTOR DATABASE")
    print(f"  collection:      {r['database']['collection']}")
    print(f"  points stored:   {r['database']['points_stored']}")
    print(f"  embedding model: {r['database']['embedding_model']}")
    print("\nQUERY EMBEDDING")
    print(f"  {r['query_embedding']}")
    print(f"\nOUTPUT: RETRIEVED CONTEXT ({len(r['retrieved'])} chunks)")
    for item in r["retrieved"]:
        print(f"  [{item['rank']}] score={item['score']}  metadata={item['metadata']}")
        print(f"      {short(item['text'])}")
    if not r["retrieved"]:
        print("  (nothing retrieved: check the data was loaded and the team spelling matches)")
    print("\nCONTEXT AS INSERTED INTO THE LLM PROMPT")
    print(short(r["prompt_context"], 1200))
    print(f"\nCHECK: identical to what /predict retrieves via search_team(): {r['matches_predict_pipeline']}")
    if "error" in r:
        print(f"ERROR: {r['error']}")
    if "guidance" in r:
        g = r["guidance"]
        print(f"\nBETTING GUIDANCE (topics: {', '.join(g['topics_requested'])})")
        for doc in g["retrieved"]:
            print(f"  - {short(doc, 200)}")
        if not g["retrieved"]:
            print("  (none retrieved: guidance docs not loaded, or get_guidance() not defined)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Show one complete retrieval flow against Qdrant.")
    ap.add_argument("--team", required=True)
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--query", default=DEFAULT_QUERY)
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--guidance", nargs="*", default=None, help="betting-guidance topics to fetch too")
    ap.add_argument("--json", action="store_true", help="print JSON instead of the readable report")
    args = ap.parse_args()

    out = run(args.team, args.season, args.query, args.limit, args.guidance)
    print(json.dumps(out, indent=2) if args.json else "", end="\n" if args.json else "")
    if not args.json:
        print_report(out)
        