"""Thin wrapper around Qdrant. Embeddings are computed in-process by fastembed."""
import uuid
from qdrant_client import QdrantClient, models
from . import config

client = QdrantClient(url=config.QDRANT_URL)
client.set_model(config.EMBEDDING_MODEL)

def upsert_documents(docs: list[dict]) -> int:
    """docs: [{"id": str, "text": str, "metadata": {"team":..., "season":..., "week":..., "type":...}}]"""
    if not docs:
        return 0
    client.add(
        collection_name=config.COLLECTION,
        documents=[d["text"] for d in docs],
        metadata=[d.get("metadata", {}) for d in docs],
        # deterministic ids -> re-ingesting the same doc overwrites instead of duplicating
        ids=[str(uuid.uuid5(uuid.NAMESPACE_URL, d["id"])) for d in docs],
    )
    return len(docs)


def search_team(team: str, season: int, query: str, limit: int = 8) -> list[str]:
    flt = models.Filter(
        must=[
            models.FieldCondition(key="team", match=models.MatchValue(value=team)),
            models.FieldCondition(key="season", match=models.MatchValue(value=season)),
        ]
    )
    try:
        hits = client.query(
            collection_name=config.COLLECTION,
            query_text=query,
            query_filter=flt,
            limit=limit,
        )
    except Exception:  # collection doesn't exist yet
        return []
    return [h.document for h in hits]


def get_guidance(topics: list[str]) -> list[str]:
    flt = models.Filter(
        must=[
            models.FieldCondition(key="type", match=models.MatchValue(value="betting_guidance")),
            models.FieldCondition(key="topic", match=models.MatchAny(any=topics)),
        ]
    )
    try:
        records, _ = client.scroll(
            collection_name=config.COLLECTION,
            scroll_filter=flt,
            limit=len(topics),
            with_payload=True,
        )
    except Exception as e:
        print(f"Guidance lookup failed: {e}")
        return []
    by_topic = {r.payload["topic"]: r.payload["document"] for r in records}
    return [by_topic[t] for t in topics if t in by_topic]
