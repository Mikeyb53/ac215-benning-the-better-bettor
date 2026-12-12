"""Scheduled, opt-in ingestion of source-scoped Playerintel feed reports."""

from __future__ import annotations

import hashlib
import json
import logging
from contextlib import closing, contextmanager, nullcontext

from market_intelligence.services.playerintel.policy import (
    FEED_URL,
    MAX_ITEMS,
    source_url,
)
from market_intelligence.services.playerintel.repository import PlayerintelRepository
from market_intelligence.shared.config import Settings
from market_intelligence.shared.database import Database
from market_intelligence.shared.gemini_client import create_gemini_client
from market_intelligence.shared.injury_extraction import (
    ExtractionError,
    extract_injury_signals,
)
from market_intelligence.shared.public_sources import (
    PublicSourceError,
    fetch_public_feed,
)

logger = logging.getLogger(__name__)


@contextmanager
def ingestion_lock(database):
    with database.connection() as connection:
        with closing(connection.cursor()) as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(215013)")
            acquired = cursor.fetchone()[0]
        connection.rollback()
        if not acquired:
            raise RuntimeError("Another PlayerIntel ingestion is already running.")
        try:
            yield
        finally:
            with closing(connection.cursor()) as cursor:
                cursor.execute("SELECT pg_advisory_unlock(215013)")
            connection.rollback()


def ingest_feed(
    repository: PlayerintelRepository,
    *,
    client,
    model_name: str,
    fetcher=fetch_public_feed,
):
    if not model_name:
        raise RuntimeError("GEMINI_MODEL must be configured for Playerintel ingestion.")
    items = fetcher(FEED_URL)
    if len(items) > MAX_ITEMS:
        raise PublicSourceError(
            "Feed exceeds 100 entries; ingestion requires an explicit backlog policy."
        )
    result = {
        "seen": len(items),
        "processed": 0,
        "skipped": 0,
        "failed": 0,
        "signals": 0,
    }
    for item in items:
        try:
            url = source_url(item.link)
        except PublicSourceError:
            logger.warning("Playerintel rejected an off-source or unsafe article link")
            result["failed"] += 1
            continue
        digest = hashlib.sha256((item.title + "\n" + item.text).encode()).hexdigest()
        claim = repository.claim(url=url, title=item.title, digest=digest)
        if claim is None:
            result["skipped"] += 1
            continue
        article_id, token = claim
        try:
            signals = extract_injury_signals(
                item.text, client=client, model_name=model_name
            )
            if len(signals) > 100:
                raise ExtractionError(
                    "Article exceeds the bounded injury signal limit."
                )
            repository.complete(article_id, token, signals)
        except Exception as error:
            # Do not expose source content, model output, SQL or credential errors.
            code = (
                "extraction_failed"
                if isinstance(error, ExtractionError)
                else "processing_failed"
            )
            logger.warning(
                "Playerintel article processing failed: %s (%s)", article_id, code
            )
            repository.fail(article_id, token, code)
            result["failed"] += 1
            continue
        result["processed"] += 1
        result["signals"] += len(signals)
    return result


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["ingest", "sync-rag"])
    parser.add_argument("--confirm-feed-permission", action="store_true")
    args = parser.parse_args()
    if not args.confirm_feed_permission:
        parser.error(
            "Confirm permission to process this feed with --confirm-feed-permission."
        )
    settings = Settings.from_env()
    settings.validate_database()
    if args.command == "ingest" and not settings.gemini_model:
        parser.error("GEMINI_MODEL must be configured.")
    database = Database(settings)
    try:
        with ingestion_lock(database) if args.command == "ingest" else nullcontext():
            result = {"failed": 0}
            if settings.playerintel_rag_corpus or args.command == "sync-rag":
                from market_intelligence.services.core.content_storage import ContentStorage
                from market_intelligence.services.core.rag_engine import RagEngine
                from market_intelligence.services.playerintel.askmike import rag_scope
                from market_intelligence.services.playerintel.rag_repository import PlayerintelRagRepository
                from market_intelligence.services.playerintel.rag_sync import sync_evidence

                project, region = rag_scope(settings)
                if not settings.playerintel_rag_bucket:
                    raise ValueError("PLAYERINTEL_RAG_BUCKET is required for RAG synchronization.")
            if args.command == "ingest":
                with create_gemini_client(settings) as client:
                    result = ingest_feed(
                        PlayerintelRepository(database),
                        client=client,
                        model_name=settings.gemini_model,
                    )
            if settings.playerintel_rag_corpus or args.command == "sync-rag":
                registry = PlayerintelRagRepository(database)
                with registry.sync_lock():
                    sync = sync_evidence(
                        registry, storage=ContentStorage(settings.playerintel_rag_bucket),
                        rag=RagEngine(project_id=project, region=region),
                        corpus_name=settings.playerintel_rag_corpus,
                    )
                result["rag"] = sync
                result["failed"] += sync["failed"] + (1 if sync["pending"] else 0)
            print(json.dumps(result))
            if result["failed"]:
                raise SystemExit(1)
    except Exception as error:
        logger.error(
            "Playerintel ingestion failed (%s); check feed, database and AI configuration.",
            type(error).__name__,
        )
        raise SystemExit(1) from None
    finally:
        database.close()


if __name__ == "__main__":
    main()
