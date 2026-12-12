"""Coordinated removal of document content and RAG references."""

from __future__ import annotations

import logging
from typing import Protocol

from market_intelligence.services.core.content_storage import ContentStorage
from market_intelligence.services.core.rag_engine import RagEngine
from market_intelligence.services.core.repository import DeletionInProgressError

logger = logging.getLogger(__name__)


class DeletionRepository(Protocol):
    def begin_deletion(self, **values): ...

    def complete_deletion(self, *, document_id: str, deletion_id: str) -> None: ...

    def fail_deletion(self, *, deletion_id: str, error_code: str) -> None: ...


class ReportNotFound(LookupError):
    pass


class DeletionConflict(RuntimeError):
    pass


class DeletionFailure(RuntimeError):
    pass


class DeletionService:
    def __init__(
        self,
        *,
        repository: DeletionRepository,
        content_storage: ContentStorage,
        rag_engine: RagEngine,
    ) -> None:
        self.repository = repository
        self.content_storage = content_storage
        self.rag_engine = rag_engine

    def delete(
        self,
        *,
        document_id: str,
        actor_subject: str,
        request_id: str,
    ) -> None:
        try:
            artifacts = self.repository.begin_deletion(
                document_id=document_id,
                actor_subject=actor_subject,
                request_id=request_id,
            )
        except DeletionInProgressError as error:
            raise DeletionConflict(str(error)) from error
        if artifacts is None:
            raise ReportNotFound(document_id)

        deletion_id = artifacts["deletion_id"]
        try:
            rag_file_name = artifacts["rag_file_resource_name"]
            if rag_file_name:
                self.rag_engine.delete_file(rag_file_name)
            bucket = artifacts["gcs_bucket"]
            object_name = artifacts["gcs_object_name"]
            generation = artifacts["gcs_generation"]
            if bucket and object_name:
                if generation is None:
                    raise RuntimeError(
                        "The stored content is missing its generation number."
                    )
                self.content_storage.delete_text(
                    bucket_name=bucket,
                    object_name=object_name,
                    generation=int(generation),
                )
            source_bucket = artifacts["source_gcs_bucket"]
            source_object_name = artifacts["source_gcs_object_name"]
            source_generation = artifacts["source_gcs_generation"]
            if source_bucket and source_object_name:
                if source_generation is None:
                    raise RuntimeError(
                        "The uploaded source is missing its generation number."
                    )
                self.content_storage.delete_text(
                    bucket_name=source_bucket,
                    object_name=source_object_name,
                    generation=int(source_generation),
                )
            self.repository.complete_deletion(
                document_id=document_id,
                deletion_id=deletion_id,
            )
        except Exception as error:
            self.repository.fail_deletion(
                deletion_id=deletion_id,
                error_code="CONTENT_DELETION_FAILED",
            )
            logger.exception("Content deletion failed for %s", document_id)
            raise DeletionFailure(
                "Content could not be removed from every configured store; retry deletion."
            ) from error
