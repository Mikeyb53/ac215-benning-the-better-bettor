"""Asynchronous public-report processing and persistence orchestration."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Protocol

from market_intelligence.shared.config import Settings
from market_intelligence.services.core.content_storage import ContentStorage
from market_intelligence.shared.injury_extraction import (
    ExtractionError,
    extract_injury_signals,
)
from market_intelligence.shared.public_sources import (
    PublicArticle,
    PublicSourceError,
    RetryableSourceError,
    fetch_public_article,
)
from market_intelligence.services.core.rag_engine import RagEngine
from market_intelligence.services.core.repository import ProcessingInput
from market_intelligence.services.core.upload_parser import extract_upload_text

logger = logging.getLogger(__name__)


class ProcessingRepository(Protocol):
    def claim_for_processing(self, document_id: str) -> ProcessingInput | None: ...

    def find_duplicate_content(
        self, document_id: str, content_sha256: str
    ) -> str | None: ...

    def complete_duplicate_processing(
        self,
        *,
        processing_input: ProcessingInput,
        article: PublicArticle,
        content_sha256: str,
        duplicate_of_document_id: str,
    ) -> None: ...

    def complete_processing(self, **values) -> str: ...

    def record_processing_failure(self, **values) -> None: ...


class RetryableProcessingError(RuntimeError):
    """An infrastructure failure that Cloud Tasks should retry."""


class TerminalProcessingError(RuntimeError):
    """An input or extraction failure that should be reviewed, not retried."""


@dataclass(frozen=True, slots=True)
class ProcessingResult:
    document_id: str
    processing_status: str
    signal_count: int


class ProcessingService:
    def __init__(
        self,
        *,
        settings: Settings,
        repository: ProcessingRepository,
        content_storage: ContentStorage,
        rag_engine: RagEngine,
        gemini_client,
    ) -> None:
        settings.validate_processing()
        self.settings = settings
        self.repository = repository
        self.content_storage = content_storage
        self.rag_engine = rag_engine
        self.gemini_client = gemini_client

    def process(
        self, document_id: str, *, final_attempt: bool = False
    ) -> ProcessingResult | None:
        processing_input = self.repository.claim_for_processing(document_id)
        if processing_input is None:
            return None
        try:
            if processing_input.source_kind == "url":
                article = fetch_public_article(processing_input.source_url)
            elif processing_input.source_kind == "upload":
                try:
                    if (
                        processing_input.source_gcs_bucket is None
                        or processing_input.source_gcs_object_name is None
                        or processing_input.source_gcs_generation is None
                        or processing_input.source_file_name is None
                        or processing_input.source_content_type is None
                    ):
                        raise TerminalProcessingError(
                            "The uploaded report is missing required source metadata."
                        )
                    uploaded_bytes = self.content_storage.read_upload(
                        bucket_name=processing_input.source_gcs_bucket,
                        object_name=processing_input.source_gcs_object_name,
                        generation=processing_input.source_gcs_generation,
                        max_bytes=self.settings.max_upload_bytes,
                    )
                    extracted_upload = extract_upload_text(
                        uploaded_bytes,
                        file_name=processing_input.source_file_name,
                        content_type=processing_input.source_content_type,
                        max_pages=self.settings.max_pdf_pages,
                    )
                except (ValueError, RuntimeError) as error:
                    raise TerminalProcessingError(
                        "The uploaded report could not be safely extracted."
                    ) from error
                article = PublicArticle(
                    final_url=processing_input.source_url,
                    title=processing_input.source_file_name,
                    text=extracted_upload,
                    content_type=processing_input.source_content_type,
                )
            else:
                raise TerminalProcessingError("The report source type is unsupported.")
            try:
                signals = extract_injury_signals(
                    article.text,
                    client=self.gemini_client,
                    model_name=self.settings.gemini_model,
                )
            except ExtractionError as error:
                raise TerminalProcessingError(
                    "The source could not be converted into grounded injury signals."
                ) from error

            permitted_excerpt = None
            if processing_input.content_storage_policy == "full_text_permitted":
                rag_text = article.text
                extracted_text = article.text
            elif processing_input.content_storage_policy == "excerpt_only":
                permitted_excerpt = _compose_evidence_excerpt(
                    signals,
                    max_chars=self.settings.excerpt_max_chars,
                )
                rag_text = permitted_excerpt or ""
                extracted_text = None
            elif processing_input.content_storage_policy == "user_authorized_upload":
                rag_text = article.text
                extracted_text = article.text
            else:
                raise TerminalProcessingError(
                    "The report has an unsupported content-storage policy."
                )

            stored = None
            rag_file_resource_name = None
            if rag_text:
                stored = self.content_storage.put_text(
                    document_id=processing_input.document_id,
                    version=processing_input.version,
                    text=rag_text,
                )
                try:
                    rag_file_resource_name = self.rag_engine.import_text(
                        corpus_name=self.settings.rag_corpus_resource_name,
                        gcs_uri=stored.uri,
                    )
                except Exception as error:
                    raise RetryableProcessingError(
                        "The source text could not be indexed in RAG Engine."
                    ) from error

            previous_rag_file = (
                processing_input.previous_rag_file_resource_name
            )
            if previous_rag_file and previous_rag_file != rag_file_resource_name:
                try:
                    self.rag_engine.delete_file(previous_rag_file)
                except Exception as error:
                    raise RetryableProcessingError(
                        "The previous report revision could not be removed from RAG Engine."
                    ) from error

            digest = hashlib.sha256(article.text.encode("utf-8")).hexdigest()
            duplicate_of = self.repository.find_duplicate_content(
                processing_input.document_id,
                digest,
            )
            if duplicate_of is not None:
                self.repository.complete_duplicate_processing(
                    processing_input=processing_input,
                    article=article,
                    content_sha256=digest,
                    duplicate_of_document_id=duplicate_of,
                )
                return ProcessingResult(
                    document_id=document_id,
                    processing_status="duplicate",
                    signal_count=0,
                )

            processing_status = self.repository.complete_processing(
                processing_input=processing_input,
                article=article,
                signals=signals,
                content_sha256=digest,
                gcs_bucket=stored.bucket if stored else None,
                gcs_object_name=stored.object_name if stored else None,
                gcs_generation=stored.generation if stored else None,
                rag_corpus_resource_name=(
                    self.settings.rag_corpus_resource_name
                    if rag_file_resource_name
                    else None
                ),
                rag_file_resource_name=rag_file_resource_name,
                extracted_text=extracted_text,
                permitted_excerpt=permitted_excerpt,
            )
            return ProcessingResult(
                document_id=document_id,
                processing_status=processing_status,
                signal_count=len(signals),
            )
        except RetryableSourceError as error:
            failure = RetryableProcessingError(
                "The public source request failed temporarily."
            )
            record_failure(
                self.repository,
                processing_input,
                failure,
                retryable=not final_attempt,
            )
            if final_attempt:
                raise TerminalProcessingError(
                    f"Processing failed after the maximum number of attempts: {failure}"
                ) from error
            raise failure from error
        except PublicSourceError as error:
            failure = TerminalProcessingError(str(error))
            record_failure(
                self.repository,
                processing_input,
                failure,
                retryable=False,
            )
            raise failure from error
        except RetryableProcessingError as error:
            record_failure(
                self.repository,
                processing_input,
                error,
                retryable=not final_attempt,
            )
            if final_attempt:
                raise TerminalProcessingError(
                    f"Processing failed after the maximum number of attempts: {error}"
                ) from error
            raise
        except TerminalProcessingError as error:
            record_failure(
                self.repository,
                processing_input,
                error,
                retryable=False,
            )
            raise
        except Exception as error:
            failure = RetryableProcessingError(
                "An external dependency failed while processing the report."
            )
            record_failure(
                self.repository,
                processing_input,
                failure,
                retryable=not final_attempt,
            )
            if final_attempt:
                raise TerminalProcessingError(
                    f"Processing failed after the maximum number of attempts: {failure}"
                ) from error
            raise failure from error


def record_failure(
    repository: ProcessingRepository,
    processing_input: ProcessingInput,
    error: Exception,
    *,
    retryable: bool,
) -> None:
    if retryable:
        error_code = "PROCESSING_RETRYABLE_FAILURE"
        summary = "Processing failed temporarily; the task will be retried."
    else:
        error_code = "PROCESSING_TERMINAL_FAILURE"
        summary = str(error)[:500]
    repository.record_processing_failure(
        processing_input=processing_input,
        error_code=error_code,
        error_summary=summary,
        retryable=retryable,
    )
    logger.warning(
        "Report processing failed",
        extra={
            "document_id": processing_input.document_id,
            "attempt_id": processing_input.attempt_id,
            "error_code": error_code,
            "retryable": retryable,
        },
        exc_info=retryable,
    )


def _compose_evidence_excerpt(signals, *, max_chars: int) -> str:
    excerpts: list[str] = []
    for signal in signals:
        for quote in (signal.status_source_text, signal.evidence_quote):
            if quote in excerpts:
                continue
            candidate = "\n\n".join([*excerpts, quote])
            if len(candidate) <= max_chars:
                excerpts.append(quote)
    return "\n\n".join(excerpts)
