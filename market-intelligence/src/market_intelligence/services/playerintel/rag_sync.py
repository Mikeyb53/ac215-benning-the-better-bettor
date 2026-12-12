"""Retryable synchronization of bounded structured evidence, never full feed articles."""

import json
import logging

from market_intelligence.services.playerintel.policy import source_url

logger = logging.getLogger(__name__)


def evidence_text(item):
    return json.dumps(
        {
            "player": item["player_name"],
            "team": item["team_name"],
            "reported_status": item["status_normalized"],
            "claim": item["claim_state"],
            "confidence": item["confidence"],
            "observed_at": item["observed_at"].isoformat(),
            "game_date": str(item["affected_game_date"])
            if item["affected_game_date"]
            else None,
            "evidence": item["evidence_quote"],
            "source_url": source_url(item["source_url"]),
            "notice": "Automatically approved source claim, not verified medical facts or a confirmed game assignment.",
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def sync_evidence(repository, *, storage, rag, corpus_name, limit=100):
    result = {"indexed": 0, "removed": 0, "failed": 0}
    for item in repository.obsolete(corpus_name, limit):
        try:
            name = item["rag_file_name"] or rag.find_file(
                item["corpus_name"], item["source_uri"]
            )
            if name:
                rag.delete_file(name)
            # URI is written before any import; interrupted imports can be found on retry.
            bucket, object_name = item["source_uri"].removeprefix("gs://").split("/", 1)
            storage.delete_staged_text(bucket_name=bucket, object_name=object_name)
            repository.forget(item["signal_id"])
            result["removed"] += 1
        except Exception:
            logger.warning("PlayerIntel obsolete RAG evidence cleanup failed")
            result["failed"] += 1
    for item in repository.pending(corpus_name, limit):
        try:
            text = evidence_text(item)
            # Stable, immutable per-signal content and object path make interrupted imports retryable.
            document_id = f"playerintel/{item['signal_id']}"
            uri = storage.text_uri(document_id=document_id, version=1, text=text)
            repository.stage(item["signal_id"], corpus_name, uri)
            stored = storage.put_text(document_id=document_id, version=1, text=text)
            if stored.uri != uri:
                raise RuntimeError("The PlayerIntel staged object URI changed.")
            name = rag.import_text(corpus_name=corpus_name, gcs_uri=stored.uri)
            repository.indexed(item["signal_id"], stored.uri, name)
            result["indexed"] += 1
        except Exception:
            logger.warning("PlayerIntel RAG evidence synchronization failed")
            result["failed"] += 1
    result["pending"] = len(repository.pending(corpus_name, 1)) + len(
        repository.obsolete(corpus_name, 1)
    )
    return result
