# vector_db

Runs the official Qdrant vector database, pinned to `qdrant/qdrant:v1.12.4`.

- **No Python code**, so this service has no `pyproject.toml` or `uv.lock`.
  Its only dependency is the pinned Docker image.
- **Client compatibility:** the orchestrator uses `qdrant-client==1.12.1` (same 1.12.x series).
- **Contents:** one collection (name set by `COLLECTION` in `src/orchestrator/app/config.py`)
  holding (1) season stats documents written by the ETL pipeline and
  (2) betting-guidance documents (`type=betting_guidance`).
- **Embeddings:** computed in the orchestrator with fastembed (`BAAI/bge-small-en-v1.5`);
  Qdrant only stores and searches the vectors.
- **Access:** the orchestrator reaches it over the Docker network at `http://vector-db:6333`.
