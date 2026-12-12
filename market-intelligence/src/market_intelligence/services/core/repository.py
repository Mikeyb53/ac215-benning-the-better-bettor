"""Persistence operations for submitted injury-news documents."""

from __future__ import annotations

import json
import hashlib
import uuid
from dataclasses import dataclass
from typing import Any

from market_intelligence.shared.database import Database
from market_intelligence.shared.injury_extraction import InjurySignalDraft
from market_intelligence.shared.public_sources import PublicArticle


@dataclass(frozen=True, slots=True)
class Submission:
    document_id: str
    processing_status: str
    duplicate: bool


@dataclass(frozen=True, slots=True)
class ProcessingInput:
    document_id: str
    logical_document_id: str
    version: int
    source_url: str
    content_storage_policy: str
    attempt_id: str
    source_kind: str = "url"
    source_gcs_bucket: str | None = None
    source_gcs_object_name: str | None = None
    source_gcs_generation: int | None = None
    source_file_name: str | None = None
    source_content_type: str | None = None
    previous_rag_file_resource_name: str | None = None


class DeletionInProgressError(RuntimeError):
    pass


class RetryNotAllowedError(RuntimeError):
    pass


class SignalReviewNotFoundError(LookupError):
    pass


class NewsRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def submit_url(
        self,
        *,
        canonical_url: str,
        content_storage_policy: str,
        submitted_by: str,
        request_id: str,
    ) -> Submission:
        logical_document_id = str(uuid.uuid4())
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    INSERT INTO market_intel.news_documents (
                        logical_document_id,
                        version,
                        source_kind,
                        canonical_url,
                        source_url,
                        submitted_by,
                        content_storage_policy,
                        processing_status
                    )
                    VALUES (%s, 1, 'url', %s, %s, %s, %s, 'queued')
                    ON CONFLICT DO NOTHING
                    RETURNING document_id, processing_status
                    """,
                    (
                        logical_document_id,
                        canonical_url,
                        canonical_url,
                        submitted_by,
                        content_storage_policy,
                    ),
                )
                inserted = cursor.fetchone()
                duplicate = inserted is None
                if inserted is None:
                    cursor.execute(
                        """
                        SELECT document_id, processing_status
                        FROM market_intel.news_documents
                        WHERE canonical_url = %s
                          AND is_current
                          AND deleted_at IS NULL
                        """,
                        (canonical_url,),
                    )
                    existing = cursor.fetchone()
                    if existing is None:
                        raise RuntimeError(
                            "A URL submission conflicted with a non-URL document "
                            "constraint; no matching current URL was found."
                        )
                    document_id, processing_status = existing
                else:
                    document_id, processing_status = inserted

                cursor.execute(
                    """
                    INSERT INTO market_intel.submission_events (
                        document_id,
                        submitted_by,
                        duplicate_match,
                        request_id
                    )
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        document_id,
                        submitted_by,
                        "canonical_url" if duplicate else None,
                        request_id,
                    ),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()
        return Submission(
            document_id=str(document_id),
            processing_status=str(processing_status),
            duplicate=duplicate,
        )

    def submit_url_correction(
        self,
        *,
        document_id: str,
        canonical_url: str,
        content_storage_policy: str,
        submitted_by: str,
        request_id: str,
    ) -> Submission:
        if content_storage_policy not in {"full_text_permitted", "excerpt_only"}:
            raise ValueError("URL corrections require an allowed content policy.")
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT logical_document_id, version
                    FROM market_intel.news_documents
                    WHERE document_id = %s::uuid
                      AND is_current
                      AND deleted_at IS NULL
                      AND processing_status IN ('indexed', 'review_required')
                    FOR UPDATE
                    """,
                    (document_id,),
                )
                current = cursor.fetchone()
                if current is None:
                    raise RetryNotAllowedError(
                        "Only an active, processed report can be corrected."
                    )
                logical_document_id, current_version = current
                cursor.execute(
                    """
                    SELECT processing_status
                    FROM market_intel.news_documents
                    WHERE logical_document_id = %s::uuid
                      AND version > %s
                      AND deleted_at IS NULL
                      AND processing_status IN ('queued', 'processing', 'deleting')
                    LIMIT 1
                    """,
                    (logical_document_id, current_version),
                )
                if cursor.fetchone() is not None:
                    raise RetryNotAllowedError(
                        "A correction for this report is already being processed."
                    )
                cursor.execute(
                    """
                    SELECT COALESCE(MAX(version), 0) + 1
                    FROM market_intel.news_documents
                    WHERE logical_document_id = %s::uuid
                      AND deleted_at IS NULL
                    """,
                    (logical_document_id,),
                )
                next_version = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO market_intel.news_documents (
                        logical_document_id, version, is_current, source_kind,
                        canonical_url, source_url, submitted_by,
                        content_storage_policy, processing_status
                    )
                    VALUES (%s::uuid, %s, FALSE, 'url', %s, %s, %s, %s, 'queued')
                    RETURNING document_id, processing_status
                    """,
                    (
                        logical_document_id,
                        next_version,
                        canonical_url,
                        canonical_url,
                        submitted_by,
                        content_storage_policy,
                    ),
                )
                revision = cursor.fetchone()
                if revision is None:
                    raise RuntimeError("The report correction was not created.")
                new_document_id, processing_status = revision
                cursor.execute(
                    """
                    INSERT INTO market_intel.submission_events (
                        document_id, submitted_by, request_id
                    )
                    VALUES (%s::uuid, %s, %s)
                    """,
                    (new_document_id, submitted_by, request_id),
                )
                connection.commit()
                return Submission(
                    document_id=str(new_document_id),
                    processing_status=str(processing_status),
                    duplicate=False,
                )
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    def submit_upload(
        self,
        *,
        upload: Any,
        submitted_by: str,
        request_id: str,
    ) -> Submission:
        logical_document_id = str(uuid.uuid4())
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT document_id, processing_status
                    FROM market_intel.news_documents
                    WHERE content_sha256 = %s
                      AND is_current
                      AND deleted_at IS NULL
                    """,
                    (upload.sha256,),
                )
                existing = cursor.fetchone()
                duplicate = existing is not None
                if duplicate:
                    document_id, processing_status = existing
                else:
                    cursor.execute(
                        """
                        INSERT INTO market_intel.news_documents (
                            logical_document_id, version, source_kind,
                            source_file_name, source_content_type,
                            source_gcs_bucket, source_gcs_object_name,
                            source_gcs_generation, content_sha256, source_url,
                            submitted_by, content_storage_policy, processing_status
                        )
                        VALUES (
                            %s::uuid, 1, 'upload', %s, %s, %s, %s, %s, %s,
                            %s, %s, 'user_authorized_upload', 'queued'
                        )
                        RETURNING document_id, processing_status
                        """,
                        (
                            logical_document_id,
                            upload.file_name,
                            upload.content_type,
                            upload.bucket,
                            upload.object_name,
                            upload.generation,
                            upload.sha256,
                            f"upload://{upload.file_name}",
                            submitted_by,
                        ),
                    )
                    document_id, processing_status = cursor.fetchone()
                cursor.execute(
                    """
                    INSERT INTO market_intel.submission_events (
                        document_id, submitted_by, duplicate_match, request_id
                    )
                    VALUES (%s::uuid, %s, %s, %s)
                    """,
                    (
                        document_id,
                        submitted_by,
                        "content_sha256" if duplicate else None,
                        request_id,
                    ),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()
        return Submission(
            document_id=str(document_id),
            processing_status=str(processing_status),
            duplicate=duplicate,
        )

    def mark_enqueue_failure(self, document_id: str) -> None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    UPDATE market_intel.news_documents
                    SET processing_status = 'failed',
                        processing_error_code = 'TASK_ENQUEUE_FAILED',
                        processing_error_summary = 'The processing task could not be scheduled.',
                        updated_at = now()
                    WHERE document_id = %s::uuid
                      AND processing_status = 'queued'
                    """,
                    (document_id,),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    def find_duplicate_content(
        self,
        document_id: str,
        content_sha256: str,
    ) -> str | None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT document_id
                    FROM market_intel.news_documents
                    WHERE content_sha256 = %s
                      AND document_id <> %s::uuid
                      AND is_current
                      AND deleted_at IS NULL
                      AND processing_status IN ('indexed', 'review_required')
                    ORDER BY observed_at DESC NULLS LAST
                    LIMIT 1
                    """,
                    (content_sha256, document_id),
                )
                row = cursor.fetchone()
                return str(row[0]) if row else None
            finally:
                cursor.close()

    def complete_duplicate_processing(
        self,
        *,
        processing_input: ProcessingInput,
        article: PublicArticle,
        content_sha256: str,
        duplicate_of_document_id: str,
    ) -> None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    UPDATE market_intel.news_documents
                    SET source_url = %s,
                        title = %s,
                        publisher = COALESCE(publisher, %s),
                        observed_at = now(),
                        duplicate_of_document_id = %s::uuid,
                        content_sha256 = NULL,
                        processing_status = 'duplicate',
                        processing_error_code = 'DUPLICATE_CONTENT',
                        processing_error_summary = 'This report matches an existing current report.',
                        updated_at = now()
                    WHERE document_id = %s::uuid
                      AND processing_status = 'processing'
                      AND deleted_at IS NULL
                    """,
                    (
                        article.final_url,
                        article.title,
                        _publisher_from_url(article.final_url),
                        duplicate_of_document_id,
                        processing_input.document_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise RuntimeError(
                        "The duplicate report left processing state before completion."
                    )
                cursor.execute(
                    """
                    UPDATE market_intel.processing_attempts
                    SET outcome = 'succeeded',
                        completed_at = now(),
                        safe_error_code = 'DUPLICATE_CONTENT'
                    WHERE attempt_id = %s::uuid
                      AND outcome = 'running'
                    """,
                    (processing_input.attempt_id,),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    def reset_failed_submission(self, document_id: str) -> bool:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT processing_status, source_kind
                    FROM market_intel.news_documents
                    WHERE document_id = %s::uuid
                      AND deleted_at IS NULL
                    FOR UPDATE
                    """,
                    (document_id,),
                )
                row = cursor.fetchone()
                if row is None:
                    connection.commit()
                    return False
                if row[0] != "failed" or row[1] not in {"url", "upload"}:
                    raise RetryNotAllowedError(
                    "Only failed URL or authorized-upload reports can be retried."
                    )
                cursor.execute(
                    """
                    UPDATE market_intel.news_documents
                    SET processing_status = 'queued',
                        processing_error_code = NULL,
                        processing_error_summary = NULL,
                        updated_at = now()
                    WHERE document_id = %s::uuid
                    """,
                    (document_id,),
                )
                connection.commit()
                return True
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    def claim_for_processing(self, document_id: str) -> ProcessingInput | None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT document_id, logical_document_id, version, source_kind,
                           source_url, content_storage_policy, processing_status,
                           source_gcs_bucket, source_gcs_object_name,
                           source_gcs_generation, source_file_name, source_content_type,
                           (SELECT previous.rag_file_resource_name
                            FROM market_intel.news_documents previous
                            WHERE previous.logical_document_id = d.logical_document_id
                              AND previous.is_current
                              AND previous.document_id <> d.document_id
                              AND previous.deleted_at IS NULL
                            LIMIT 1)
                    FROM market_intel.news_documents d
                    WHERE d.document_id = %s::uuid
                      AND d.deleted_at IS NULL
                    FOR UPDATE
                    """,
                    (document_id,),
                )
                row = cursor.fetchone()
                if row is None:
                    connection.commit()
                    return None
                (
                    stored_id,
                    logical_document_id,
                    version,
                    source_kind,
                    source_url,
                    policy,
                    processing_status,
                    source_gcs_bucket,
                    source_gcs_object_name,
                    source_gcs_generation,
                    source_file_name,
                    source_content_type,
                    previous_rag_file_resource_name,
                ) = row
                if processing_status in {
                    "indexed",
                    "review_required",
                    "duplicate",
                    "deleting",
                    "deleted",
                }:
                    connection.commit()
                    return None
                if processing_status == "processing":
                    cursor.execute(
                        """
                        SELECT updated_at > now() - interval '20 minutes'
                        FROM market_intel.news_documents
                        WHERE document_id = %s::uuid
                        """,
                        (document_id,),
                    )
                    lease_active = cursor.fetchone()[0]
                    if lease_active:
                        connection.commit()
                        return None
                if processing_status not in {"queued", "processing"}:
                    connection.commit()
                    return None
                if source_kind == "url" and not source_url:
                    raise RuntimeError(
                        "The URL report is missing its source URL."
                    )
                if source_kind == "upload" and not all(
                    (
                        source_gcs_bucket,
                        source_gcs_object_name,
                        source_gcs_generation,
                        source_file_name,
                        source_content_type,
                    )
                ):
                    raise RuntimeError("The upload report is missing its source object.")
                cursor.execute(
                    """
                    UPDATE market_intel.processing_attempts
                    SET outcome = 'retryable_failure',
                        completed_at = now(),
                        safe_error_code = 'WORKER_RECLAIMED'
                    WHERE document_id = %s::uuid
                      AND outcome = 'running'
                    """,
                    (document_id,),
                )
                cursor.execute(
                    """
                    SELECT COALESCE(MAX(attempt_number), 0) + 1
                    FROM market_intel.processing_attempts
                    WHERE document_id = %s::uuid
                    """,
                    (document_id,),
                )
                attempt_number = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO market_intel.processing_attempts (
                        document_id, request_id, attempt_number, outcome
                    )
                    VALUES (%s::uuid, %s, %s, 'running')
                    RETURNING attempt_id
                    """,
                    (stored_id, str(uuid.uuid4()), attempt_number),
                )
                attempt_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    UPDATE market_intel.news_documents
                    SET processing_status = 'processing',
                        processing_error_code = NULL,
                        processing_error_summary = NULL,
                        updated_at = now()
                    WHERE document_id = %s::uuid
                    """,
                    (stored_id,),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()
        return ProcessingInput(
            document_id=str(stored_id),
            logical_document_id=str(logical_document_id),
            version=int(version),
            source_url=str(source_url),
            content_storage_policy=str(policy),
            attempt_id=str(attempt_id),
            source_kind=str(source_kind),
            source_gcs_bucket=source_gcs_bucket,
            source_gcs_object_name=source_gcs_object_name,
            source_gcs_generation=source_gcs_generation,
            source_file_name=source_file_name,
            source_content_type=source_content_type,
            previous_rag_file_resource_name=previous_rag_file_resource_name,
        )

    def complete_processing(
        self,
        *,
        processing_input: ProcessingInput,
        article: PublicArticle,
        signals: list[InjurySignalDraft],
        content_sha256: str,
        gcs_bucket: str | None,
        gcs_object_name: str | None,
        gcs_generation: int | None,
        rag_corpus_resource_name: str | None,
        rag_file_resource_name: str | None,
        extracted_text: str | None,
        permitted_excerpt: str | None,
    ) -> str:
        requires_review = any(
            signal.confidence.value == "low"
            or signal.game_link_status.value == "unresolved"
            for signal in signals
        )
        processing_status = (
            "indexed"
            if rag_file_resource_name and not requires_review
            else "review_required"
        )
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                for signal in signals:
                    cursor.execute(
                        """
                        INSERT INTO market_intel.injury_signals (
                            signal_id,
                            document_id,
                            document_version,
                            player_name,
                            team_name,
                            game_link_status,
                            affected_game_date,
                            status_normalized,
                            status_source_text,
                            claim_state,
                            confidence,
                            confidence_rationale,
                            evidence_quote,
                            evidence_chunk_id,
                            report_published_at,
                            observed_at,
                            extraction_version,
                            review_status
                        )
                        VALUES (
                            %s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, NULL, now(), 'gemini-injury-v1',
                            'pending'
                        )
                        """,
                        (
                            str(
                                uuid.uuid5(
                                    uuid.NAMESPACE_URL,
                                    (
                                        f"{processing_input.document_id}:"
                                        f"{processing_input.version}:gemini-injury-v1:"
                                        f"{signal.evidence_quote}:"
                                        f"{signal.status_source_text}"
                                    ),
                                )
                            ),
                            processing_input.document_id,
                            processing_input.version,
                            signal.player_name,
                            signal.team_name,
                            signal.game_link_status.value,
                            signal.affected_game_date,
                            signal.status_normalized.value,
                            signal.status_source_text,
                            signal.claim_state.value,
                            signal.confidence.value,
                            signal.confidence_rationale,
                            signal.evidence_quote,
                            hashlib.sha256(
                                f"{content_sha256}:{signal.evidence_quote}".encode(
                                    "utf-8"
                                )
                            ).hexdigest()[:32],
                        ),
                    )
                cursor.execute(
                    """
                    UPDATE market_intel.news_documents
                    SET source_url = %s,
                        title = %s,
                        publisher = COALESCE(publisher, %s),
                        observed_at = now(),
                        content_sha256 = %s,
                        extracted_text = %s,
                        permitted_excerpt = %s,
                        gcs_bucket = %s,
                        gcs_object_name = %s,
                        gcs_generation = %s,
                        rag_corpus_resource_name = %s,
                        rag_file_resource_name = %s,
                        processing_status = %s,
                        processing_error_code = NULL,
                        processing_error_summary = NULL,
                        updated_at = now()
                    WHERE document_id = %s::uuid
                      AND processing_status = 'processing'
                      AND deleted_at IS NULL
                    """,
                    (
                        article.final_url,
                        article.title,
                        _publisher_from_url(article.final_url),
                        content_sha256,
                        extracted_text,
                        permitted_excerpt,
                        gcs_bucket,
                        gcs_object_name,
                        gcs_generation,
                        rag_corpus_resource_name,
                        rag_file_resource_name,
                        processing_status,
                        processing_input.document_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise RuntimeError(
                        "The document left processing state before completion."
                    )
                cursor.execute(
                    """
                    UPDATE market_intel.news_documents
                    SET is_current = FALSE
                    WHERE logical_document_id = %s::uuid
                      AND document_id <> %s::uuid
                      AND is_current
                      AND deleted_at IS NULL
                    """,
                    (
                        processing_input.logical_document_id,
                        processing_input.document_id,
                    ),
                )
                cursor.execute(
                    """
                    UPDATE market_intel.news_documents
                    SET is_current = TRUE
                    WHERE document_id = %s::uuid
                      AND deleted_at IS NULL
                    """,
                    (processing_input.document_id,),
                )
                cursor.execute(
                    """
                    UPDATE market_intel.processing_attempts
                    SET outcome = 'succeeded',
                        completed_at = now()
                    WHERE attempt_id = %s::uuid
                      AND outcome = 'running'
                    """,
                    (processing_input.attempt_id,),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()
        return processing_status

    def record_processing_failure(
        self,
        *,
        processing_input: ProcessingInput,
        error_code: str,
        error_summary: str,
        retryable: bool,
    ) -> None:
        status = "queued" if retryable else "failed"
        outcome = "retryable_failure" if retryable else "terminal_failure"
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    UPDATE market_intel.processing_attempts
                    SET outcome = %s,
                        completed_at = now(),
                        safe_error_code = %s
                    WHERE attempt_id = %s::uuid
                      AND outcome = 'running'
                    """,
                    (outcome, error_code, processing_input.attempt_id),
                )
                cursor.execute(
                    """
                    UPDATE market_intel.news_documents
                    SET processing_status = %s,
                        processing_error_code = %s,
                        processing_error_summary = %s,
                        updated_at = now()
                    WHERE document_id = %s::uuid
                      AND deleted_at IS NULL
                      AND processing_status = 'processing'
                    """,
                    (
                        status,
                        error_code,
                        error_summary,
                        processing_input.document_id,
                    ),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    def get_deletion_artifacts(self, document_id: str) -> dict[str, Any] | None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT document_id, gcs_bucket, gcs_object_name,
                           gcs_generation, source_gcs_bucket,
                           source_gcs_object_name, source_gcs_generation,
                           rag_file_resource_name,
                           processing_status
                    FROM market_intel.news_documents
                    WHERE document_id = %s::uuid
                      AND deleted_at IS NULL
                    """,
                    (document_id,),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return {
                    "document_id": str(row[0]),
                    "gcs_bucket": row[1],
                    "gcs_object_name": row[2],
                    "gcs_generation": row[3],
                    "source_gcs_bucket": row[4],
                    "source_gcs_object_name": row[5],
                    "source_gcs_generation": row[6],
                    "rag_file_resource_name": row[7],
                    "processing_status": row[8],
                }
            finally:
                cursor.close()

    def begin_deletion(
        self, *, document_id: str, actor_subject: str, request_id: str
    ) -> dict[str, Any] | None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT gcs_bucket, gcs_object_name, gcs_generation,
                           source_gcs_bucket, source_gcs_object_name,
                           source_gcs_generation,
                           rag_file_resource_name, processing_status
                    FROM market_intel.news_documents
                    WHERE document_id = %s::uuid
                      AND deleted_at IS NULL
                    FOR UPDATE
                    """,
                    (document_id,),
                )
                row = cursor.fetchone()
                if row is None:
                    connection.commit()
                    return None
                if row[7] == "processing":
                    raise DeletionInProgressError(
                        "The report cannot be deleted while it is processing."
                    )
                cursor.execute(
                    """
                    UPDATE market_intel.news_documents
                    SET processing_status = 'deleting', updated_at = now()
                    WHERE document_id = %s::uuid
                    """,
                    (document_id,),
                )
                cursor.execute(
                    """
                    INSERT INTO market_intel.deletion_audit (
                        document_id, request_id, actor_subject, outcome
                    )
                    VALUES (%s::uuid, %s, %s, 'requested')
                    RETURNING deletion_id
                    """,
                    (document_id, request_id, actor_subject),
                )
                deletion_id = cursor.fetchone()[0]
                connection.commit()
                return {
                    "document_id": document_id,
                    "gcs_bucket": row[0],
                    "gcs_object_name": row[1],
                    "gcs_generation": row[2],
                    "source_gcs_bucket": row[3],
                    "source_gcs_object_name": row[4],
                    "source_gcs_generation": row[5],
                    "rag_file_resource_name": row[6],
                    "deletion_id": str(deletion_id),
                }
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    def complete_deletion(self, *, document_id: str, deletion_id: str) -> None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "DELETE FROM market_intel.injury_signals WHERE document_id = %s::uuid",
                    (document_id,),
                )
                cursor.execute(
                    """
                    UPDATE market_intel.news_documents
                    SET source_url = NULL,
                        canonical_url = NULL,
                        submitted_by = NULL,
                        publisher = NULL,
                        title = NULL,
                        published_at = NULL,
                        content_sha256 = NULL,
                        extracted_text = NULL,
                        permitted_excerpt = NULL,
                        gcs_bucket = NULL,
                        gcs_object_name = NULL,
                        gcs_generation = NULL,
                        source_file_name = NULL,
                        source_content_type = NULL,
                        source_gcs_bucket = NULL,
                        source_gcs_object_name = NULL,
                        source_gcs_generation = NULL,
                        duplicate_of_document_id = NULL,
                        rag_corpus_resource_name = NULL,
                        rag_file_resource_name = NULL,
                        processing_error_code = NULL,
                        processing_error_summary = NULL,
                        processing_status = 'deleted',
                        deleted_at = now(),
                        updated_at = now()
                    WHERE document_id = %s::uuid
                      AND processing_status = 'deleting'
                    """,
                    (document_id,),
                )
                if cursor.rowcount != 1:
                    raise RuntimeError("The report is not in the deleting state.")
                cursor.execute(
                    """
                    UPDATE market_intel.submission_events
                    SET submitted_by = NULL
                    WHERE document_id = %s::uuid
                    """,
                    (document_id,),
                )
                cursor.execute(
                    """
                    UPDATE market_intel.deletion_audit
                    SET outcome = 'completed', completed_at = now()
                    WHERE deletion_id = %s::uuid
                    """,
                    (deletion_id,),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    def fail_deletion(self, *, deletion_id: str, error_code: str) -> None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    UPDATE market_intel.deletion_audit
                    SET outcome = 'failed',
                        completed_at = now(),
                        safe_error_code = %s
                    WHERE deletion_id = %s::uuid
                    """,
                    (error_code, deletion_id),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    def get_submission_status(self, document_id: str) -> dict[str, Any] | None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT document_id, processing_status, processing_error_code,
                           processing_error_summary, submitted_at, updated_at,
                           duplicate_of_document_id
                    FROM market_intel.news_documents
                    WHERE document_id = %s::uuid
                      AND deleted_at IS NULL
                    """,
                    (document_id,),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return {
                    "document_id": str(row[0]),
                    "processing_status": row[1],
                    "duplicate_of_document_id": (
                        str(row[6]) if row[6] is not None else None
                    ),
                    "processing_error_code": row[2],
                    "processing_error_summary": row[3],
                    "submitted_at": row[4].isoformat(),
                    "updated_at": row[5].isoformat(),
                }
            finally:
                cursor.close()

    def list_submissions(
        self,
        *,
        processing_status: str | None,
        limit: int,
        offset: int,
    ) -> list[dict[str, Any]]:
        status_clause = ""
        parameters: list[Any] = []
        if processing_status:
            status_clause = "AND processing_status = %s"
            parameters.append(processing_status)
        parameters.extend((limit, offset))
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    f"""
                    SELECT document_id, logical_document_id, version, source_kind,
                           source_url, title, publisher, submitted_at, observed_at,
                           processing_status, processing_error_code,
                           duplicate_of_document_id,
                           (SELECT count(*) FROM market_intel.injury_signals s
                            WHERE s.document_id = d.document_id) AS signal_count
                    FROM market_intel.news_documents d
                    WHERE deleted_at IS NULL
                      {status_clause}
                    ORDER BY submitted_at DESC, document_id
                    LIMIT %s OFFSET %s
                    """,
                    tuple(parameters),
                )
                return [
                    {
                        "document_id": str(row[0]),
                        "logical_document_id": str(row[1]),
                        "version": row[2],
                        "source_kind": row[3],
                        "source_url": row[4],
                        "title": row[5],
                        "publisher": row[6],
                        "submitted_at": _iso(row[7]),
                        "observed_at": _iso(row[8]),
                        "processing_status": row[9],
                        "processing_error_code": row[10],
                        "duplicate_of_document_id": (
                            str(row[11]) if row[11] is not None else None
                        ),
                        "signal_count": row[12],
                    }
                    for row in cursor.fetchall()
                ]
            finally:
                cursor.close()

    def get_report_detail(self, document_id: str) -> dict[str, Any] | None:
        status = self.get_submission_status(document_id)
        if status is None:
            return None
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT logical_document_id, version, source_kind, source_url,
                           title, publisher, published_at, observed_at,
                           content_storage_policy, content_sha256,
                           rag_corpus_resource_name
                    FROM market_intel.news_documents
                    WHERE document_id = %s::uuid
                      AND deleted_at IS NULL
                    """,
                    (document_id,),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                cursor.execute(
                    """
                    SELECT signal_id, player_name, team_name, game_id,
                           game_link_status, affected_game_date,
                           status_normalized, status_source_text, claim_state,
                           confidence, confidence_rationale, evidence_quote,
                           evidence_chunk_id, observed_at, review_status,
                           reviewed_by, reviewed_at
                    FROM market_intel.injury_signals
                    WHERE document_id = %s::uuid
                    ORDER BY observed_at DESC, signal_id
                    """,
                    (document_id,),
                )
                signals = [_signal_row(row) for row in cursor.fetchall()]
                return {
                    **status,
                    "logical_document_id": str(row[0]),
                    "version": row[1],
                    "source_kind": row[2],
                    "source_url": row[3],
                    "title": row[4],
                    "publisher": row[5],
                    "published_at": _iso(row[6]),
                    "observed_at": _iso(row[7]),
                    "content_storage_policy": row[8],
                    "content_sha256": row[9],
                    "rag_corpus_resource_name": row[10],
                    "signals": signals,
                }
            finally:
                cursor.close()

    def list_injury_signals(
        self,
        *,
        player: str | None,
        team: str | None,
        game_id: str | None,
        start_date: str | None,
        end_date: str | None,
        status: str | None,
        review_status: str,
        limit: int,
        offset: int,
    ) -> list[dict[str, Any]]:
        clauses = ["d.deleted_at IS NULL", "d.is_current"]
        parameters: list[Any] = []
        if player:
            clauses.append("s.player_name ILIKE %s")
            parameters.append(f"%{player}%")
        if team:
            clauses.append("s.team_name ILIKE %s")
            parameters.append(f"%{team}%")
        if game_id:
            clauses.append("s.game_id = %s")
            parameters.append(game_id)
        if start_date:
            clauses.append("s.affected_game_date >= %s::date")
            parameters.append(start_date)
        if end_date:
            clauses.append("s.affected_game_date <= %s::date")
            parameters.append(end_date)
        if status:
            clauses.append("s.status_normalized = %s")
            parameters.append(status)
        if review_status != "all":
            clauses.append("s.review_status = %s")
            parameters.append(review_status)
        else:
            clauses.append(
                """
                (
                    s.review_status <> 'pending'
                    OR (
                        s.confidence <> 'low'
                        AND s.game_link_status <> 'unresolved'
                    )
                )
                """
            )
        parameters.extend((limit, offset))
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    f"""
                    SELECT s.signal_id, s.player_name, s.team_name, s.game_id,
                           s.game_link_status, s.affected_game_date,
                           s.status_normalized, s.status_source_text,
                           s.claim_state, s.confidence, s.confidence_rationale,
                           s.evidence_quote, s.evidence_chunk_id, s.observed_at,
                           s.review_status, s.reviewed_by, s.reviewed_at,
                           s.document_id, s.document_version, d.title,
                           d.source_url, d.published_at, d.processing_status,
                           (
                               s.status_normalized <> 'unknown'
                               AND EXISTS (
                                   SELECT 1
                                   FROM market_intel.injury_signals other
                                   JOIN market_intel.news_documents other_doc
                                     ON other_doc.document_id = other.document_id
                                   WHERE other.signal_id <> s.signal_id
                                     AND other_doc.is_current
                                     AND other_doc.deleted_at IS NULL
                                     AND lower(btrim(other.player_name)) =
                                         lower(btrim(s.player_name))
                                     AND COALESCE(lower(btrim(other.team_name)), '') =
                                         COALESCE(lower(btrim(s.team_name)), '')
                                     AND other.status_normalized <> 'unknown'
                                     AND other.status_normalized <> s.status_normalized
                                     AND (
                                         (
                                             s.game_id IS NOT NULL
                                             AND other.game_id = s.game_id
                                         )
                                         OR (
                                             s.game_id IS NULL
                                             AND other.game_id IS NULL
                                             AND s.affected_game_date IS NOT NULL
                                             AND other.affected_game_date =
                                                 s.affected_game_date
                                         )
                                     )
                               )
                           ) AS has_conflict
                    FROM market_intel.injury_signals s
                    JOIN market_intel.news_documents d
                      ON d.document_id = s.document_id
                    WHERE {" AND ".join(clauses)}
                    ORDER BY s.observed_at DESC, s.signal_id
                    LIMIT %s OFFSET %s
                    """,
                    tuple(parameters),
                )
                return [
                    {
                        **_signal_row(row[:17]),
                        "document_id": str(row[17]),
                        "document_version": row[18],
                        "title": row[19],
                        "source_url": row[20],
                        "report_published_at": _iso(row[21]),
                        "processing_status": row[22],
                        "conflict": bool(row[23]),
                    }
                    for row in cursor.fetchall()
                ]
            finally:
                cursor.close()

    def review_injury_signal(
        self,
        *,
        signal_id: str,
        review_status: str,
        actor_subject: str,
        request_id: str,
    ) -> dict[str, Any]:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT review_status
                    FROM market_intel.injury_signals
                    WHERE signal_id = %s::uuid
                      AND EXISTS (
                          SELECT 1 FROM market_intel.news_documents d
                          WHERE d.document_id = injury_signals.document_id
                            AND d.deleted_at IS NULL
                      )
                    FOR UPDATE
                    """,
                    (signal_id,),
                )
                row = cursor.fetchone()
                if row is None:
                    raise SignalReviewNotFoundError(signal_id)
                old_status = row[0]
                cursor.execute(
                    """
                    UPDATE market_intel.injury_signals
                    SET review_status = %s,
                        reviewed_by = CASE WHEN %s = 'pending' THEN NULL ELSE %s END,
                        reviewed_at = CASE WHEN %s = 'pending' THEN NULL ELSE now() END
                    WHERE signal_id = %s::uuid
                    """,
                    (
                        review_status,
                        review_status,
                        actor_subject,
                        review_status,
                        signal_id,
                    ),
                )
                cursor.execute(
                    """
                    INSERT INTO market_intel.signal_review_events (
                        signal_id, actor_subject, previous_status, new_status,
                        request_id
                    )
                    VALUES (%s::uuid, %s, %s, %s, %s)
                    """,
                    (signal_id, actor_subject, old_status, review_status, request_id),
                )
                connection.commit()
                return {
                    "signal_id": signal_id,
                    "review_status": review_status,
                    "reviewed_by": actor_subject,
                }
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    def get_citation_metadata(self, source_uri: str) -> dict[str, Any] | None:
        if not source_uri.startswith("gs://"):
            return None
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT document_id, version, title, source_url,
                           published_at, observed_at, gcs_bucket, gcs_object_name,
                           processing_status
                    FROM market_intel.news_documents
                    WHERE concat('gs://', gcs_bucket, '/', gcs_object_name) = %s
                      AND deleted_at IS NULL
                      AND is_current
                    """,
                    (source_uri,),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return {
                    "document_id": str(row[0]),
                    "document_version": row[1],
                    "title": row[2],
                    "source_url": row[3],
                    "published_at": _iso(row[4]),
                    "observed_at": _iso(row[5]),
                    "source_uri": source_uri,
                    "processing_status": row[8],
                }
            finally:
                cursor.close()

    def create_source_evaluation(
        self,
        *,
        provider_name: str,
        documentation_urls: list[str],
        submitted_by: str,
        category_ratings: dict[str, Any],
        evidence_citations: list[dict[str, Any]],
        unknowns: list[str],
        recommendation: str,
        confidence: str,
    ) -> str:
        evaluation_id = str(uuid.uuid4())
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    INSERT INTO market_intel.source_evaluations (
                        evaluation_id, provider_name, documentation_urls,
                        submitted_by, rubric_version, category_ratings,
                        evidence_citations, unknowns, recommendation, confidence
                    )
                    VALUES (
                        %s::uuid, %s, %s::jsonb, %s, 'ncaaf-source-v1',
                        %s::jsonb, %s::jsonb, %s::jsonb, %s, %s
                    )
                    """,
                    (
                        evaluation_id,
                        provider_name,
                        json.dumps(documentation_urls),
                        submitted_by,
                        json.dumps(category_ratings),
                        json.dumps(evidence_citations),
                        json.dumps(unknowns),
                        recommendation,
                        confidence,
                    ),
                )
                connection.commit()
                return evaluation_id
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    def get_source_evaluation(self, evaluation_id: str) -> dict[str, Any] | None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT evaluation_id, provider_name, documentation_urls,
                           submitted_by, submitted_at, rubric_version,
                           category_ratings, evidence_citations, unknowns,
                           recommendation, confidence, human_decision,
                           human_decision_by, human_decision_at,
                           human_decision_rationale
                    FROM market_intel.source_evaluations
                    WHERE evaluation_id = %s::uuid
                    """,
                    (evaluation_id,),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return {
                    "evaluation_id": str(row[0]),
                    "provider_name": row[1],
                    "documentation_urls": _json_value(row[2]),
                    "submitted_by": row[3],
                    "submitted_at": _iso(row[4]),
                    "rubric_version": row[5],
                    "category_ratings": _json_value(row[6]),
                    "evidence_citations": _json_value(row[7]),
                    "unknowns": _json_value(row[8]),
                    "recommendation": row[9],
                    "confidence": row[10],
                    "human_decision": row[11],
                    "human_decision_by": row[12],
                    "human_decision_at": _iso(row[13]),
                    "human_decision_rationale": row[14],
                }
            finally:
                cursor.close()

    def list_source_evaluations(
        self,
        *,
        limit: int,
        offset: int,
    ) -> list[dict[str, Any]]:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    SELECT evaluation_id, provider_name, documentation_urls,
                           submitted_by, submitted_at, rubric_version,
                           recommendation, confidence, human_decision,
                           human_decision_by, human_decision_at
                    FROM market_intel.source_evaluations
                    ORDER BY submitted_at DESC, evaluation_id
                    LIMIT %s OFFSET %s
                    """,
                    (limit, offset),
                )
                return [
                    {
                        "evaluation_id": str(row[0]),
                        "provider_name": row[1],
                        "documentation_urls": _json_value(row[2]),
                        "submitted_by": row[3],
                        "submitted_at": _iso(row[4]),
                        "rubric_version": row[5],
                        "recommendation": row[6],
                        "confidence": row[7],
                        "human_decision": row[8],
                        "human_decision_by": row[9],
                        "human_decision_at": _iso(row[10]),
                    }
                    for row in cursor.fetchall()
                ]
            finally:
                cursor.close()

    def decide_source_evaluation(
        self,
        *,
        evaluation_id: str,
        decision: str,
        actor_subject: str,
        rationale: str,
    ) -> bool:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """
                    UPDATE market_intel.source_evaluations
                    SET human_decision = %s,
                        human_decision_by = %s,
                        human_decision_at = now(),
                        human_decision_rationale = %s
                    WHERE evaluation_id = %s::uuid
                    """,
                    (decision, actor_subject, rationale, evaluation_id),
                )
                connection.commit()
                return cursor.rowcount == 1
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()


def _publisher_from_url(value: str) -> str:
    from urllib.parse import urlsplit

    return urlsplit(value).hostname or "unknown"


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _json_value(value: Any) -> Any:
    if isinstance(value, str):
        return json.loads(value)
    return value


def _signal_row(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "signal_id": str(row[0]),
        "player_name": row[1],
        "team_name": row[2],
        "game_id": row[3],
        "game_link_status": row[4],
        "affected_game_date": _iso(row[5]),
        "status_normalized": row[6],
        "status_source_text": row[7],
        "claim_state": row[8],
        "confidence": row[9],
        "confidence_rationale": row[10],
        "evidence_quote": row[11],
        "evidence_chunk_id": row[12],
        "observed_at": _iso(row[13]),
        "review_status": row[14],
        "reviewed_by": row[15],
        "reviewed_at": _iso(row[16]),
    }
