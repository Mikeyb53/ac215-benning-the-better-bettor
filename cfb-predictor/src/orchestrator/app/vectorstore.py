"""Thin wrapper around Qdrant. Embeddings are computed in-process by fastembed.
On Cloud Run there is no Qdrant server: QDRANT_URL is empty, the collection lives in memory
in this process, and a snapshot in the plans store carries it across restarts."""
import uuid
from qdrant_client import QdrantClient, models
from . import config, storage

client = QdrantClient(url=config.QDRANT_URL) if config.QDRANT_URL else QdrantClient(":memory:")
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
    if not config.QDRANT_URL:
        save_snapshot()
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


def save_snapshot():
    """Write every point, vectors included, so a restart doesn't have to re-embed them."""
    points, offset = [], None
    while True:
        batch, offset = client.scroll(config.COLLECTION, limit=1000, offset=offset,
                                      with_payload=True, with_vectors=True)
        points += [{"id": p.id, "vector": p.vector, "payload": p.payload} for p in batch]
        if offset is None:
            break
    storage.write_json(config.VECTOR_SNAPSHOT, {"points": points}, overwrite=True)


def load_snapshot() -> int:
    """Refill the embedded collection at startup. Without a snapshot it starts empty and the
    first refresh=true fills it, the same as a new Qdrant server."""
    snapshot = storage.read_json(config.VECTOR_SNAPSHOT)
    if not snapshot or not snapshot["points"]:
        return 0
    client.create_collection(config.COLLECTION, vectors_config=client.get_fastembed_vector_params())
    client.upsert(config.COLLECTION, points=[models.PointStruct(**p) for p in snapshot["points"]])
    return len(snapshot["points"])
