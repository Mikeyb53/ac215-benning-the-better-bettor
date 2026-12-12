from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import patch

from market_intelligence.shared.config import Settings
from market_intelligence.services.core.content_storage import StoredText
from market_intelligence.shared.injury_extraction import (
    ClaimState,
    Confidence,
    GameLinkStatus,
    InjurySignalDraft,
    InjuryStatus,
)
from market_intelligence.services.core.processor import (
    ProcessingService,
    RetryableProcessingError,
    TerminalProcessingError,
)
from market_intelligence.shared.public_sources import (
    PublicArticle,
    PublicSourceError,
    RetryableSourceError,
)
from market_intelligence.services.core.repository import ProcessingInput


class FakeRepository:
    def __init__(self, policy: str) -> None:
        self.processing_input = ProcessingInput(
            document_id="2d4dcb68-545f-4b59-a571-0f6d06f49f38",
            logical_document_id="a7e2f860-48e7-4c3c-b9ab-8f8eae7d343f",
            version=1,
            source_url="https://example.com/report",
            content_storage_policy=policy,
            attempt_id="9892a54d-155a-4ef3-b3ef-a8817637af3e",
        )
        self.completed = None
        self.failures = []

    def claim_for_processing(self, document_id: str):
        return self.processing_input

    def find_duplicate_content(self, document_id: str, content_sha256: str):
        return None

    def complete_processing(self, **values):
        self.completed = values
        return "indexed" if values["rag_file_resource_name"] else "review_required"

    def record_processing_failure(self, **values):
        self.failures.append(values)


class FakeStorage:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def put_text(self, *, document_id: str, version: int, text: str):
        self.texts.append(text)
        return StoredText(
            bucket="bucket",
            object_name="market-intel/report.txt",
            generation=18,
            sha256="a" * 64,
        )


class FakeRag:
    def __init__(self) -> None:
        self.uris: list[str] = []
        self.deleted_files: list[str] = []

    def import_text(self, *, corpus_name: str, gcs_uri: str):
        self.uris.append(gcs_uri)
        return "projects/test/locations/test/ragCorpora/c/ragFiles/f"

    def delete_file(self, file_resource_name: str):
        self.deleted_files.append(file_resource_name)


def make_settings() -> Settings:
    return Settings(
        project_id="test-project",
        region="us-central1",
        gemini_model="test-model",
        rag_corpus_resource_name="projects/test/locations/test/ragCorpora/c",
        content_bucket="test-bucket",
        team_allowlist=frozenset({"analyst@example.com"}),
        oauth_client_id="client",
        cloud_sql_instance=None,
        database_name="market-intel",
        database_user=None,
        database_url="postgresql://test",
        tasks_location="us-central1",
        tasks_queue="news",
        task_target_url="https://service.example/tasks/process",
        task_oidc_audience="https://service.example",
        task_service_account="tasks@example.iam.gserviceaccount.com",
    )


def sample_signal() -> InjurySignalDraft:
    return InjurySignalDraft(
        player_name="Quarterback A",
        team_name="Example State",
        affected_game_date=date(2026, 9, 1),
        status_normalized=InjuryStatus.QUESTIONABLE,
        status_source_text="is questionable",
        claim_state=ClaimState.REPORTED,
        confidence=Confidence.HIGH,
        confidence_rationale="The article states a specific status.",
        evidence_quote="Quarterback A is questionable.",
        game_link_status=GameLinkStatus.UNRESOLVED,
    )


class ProcessingServiceTests(unittest.TestCase):
    def make_processor(self, policy: str):
        self.repository = FakeRepository(policy)
        self.storage = FakeStorage()
        self.rag = FakeRag()
        return ProcessingService(
            settings=make_settings(),
            repository=self.repository,
            content_storage=self.storage,
            rag_engine=self.rag,
            gemini_client=object(),
        )

    def test_full_text_policy_stores_and_indexes_report(self):
        processor = self.make_processor("full_text_permitted")
        article = PublicArticle(
            final_url="https://example.com/report",
            title="Team report",
            text="Quarterback A is questionable.",
            content_type="text/html",
        )
        with (
            patch("market_intelligence.services.core.processor.fetch_public_article", return_value=article),
            patch(
                "market_intelligence.services.core.processor.extract_injury_signals",
                return_value=[sample_signal()],
            ),
        ):
            result = processor.process(self.repository.processing_input.document_id)

        self.assertEqual(result.processing_status, "indexed")
        self.assertEqual(self.storage.texts, [article.text])
        self.assertEqual(self.repository.completed["extracted_text"], article.text)
        self.assertIsNone(self.repository.completed["permitted_excerpt"])
        self.assertEqual(len(self.repository.completed["signals"]), 1)

    def test_excerpt_policy_indexes_only_verbatim_evidence(self):
        processor = self.make_processor("excerpt_only")
        article = PublicArticle(
            final_url="https://example.com/report",
            title="Team report",
            text="Full report with unrelated details. Quarterback A is questionable.",
            content_type="text/html",
        )
        with (
            patch("market_intelligence.services.core.processor.fetch_public_article", return_value=article),
            patch(
                "market_intelligence.services.core.processor.extract_injury_signals",
                return_value=[sample_signal()],
            ),
        ):
            result = processor.process(self.repository.processing_input.document_id)

        self.assertEqual(result.processing_status, "indexed")
        self.assertEqual(
            self.storage.texts,
            ["is questionable\n\nQuarterback A is questionable."],
        )
        self.assertIsNone(self.repository.completed["extracted_text"])
        self.assertEqual(
            self.repository.completed["permitted_excerpt"],
            self.storage.texts[0],
        )

    def test_excerpt_policy_without_extractable_signals_requires_review(self):
        processor = self.make_processor("excerpt_only")
        article = PublicArticle(
            final_url="https://example.com/report",
            title="Team report",
            text="The team practiced today.",
            content_type="text/html",
        )
        with (
            patch("market_intelligence.services.core.processor.fetch_public_article", return_value=article),
            patch(
                "market_intelligence.services.core.processor.extract_injury_signals",
                return_value=[],
            ),
        ):
            result = processor.process(self.repository.processing_input.document_id)

        self.assertEqual(result.processing_status, "review_required")
        self.assertEqual(self.storage.texts, [])
        self.assertEqual(self.repository.completed["permitted_excerpt"], "")
        self.assertIsNone(self.repository.completed["rag_file_resource_name"])

    def test_successful_correction_removes_previous_rag_revision(self):
        processor = self.make_processor("full_text_permitted")
        self.repository.processing_input = ProcessingInput(
            document_id="2d4dcb68-545f-4b59-a571-0f6d06f49f38",
            logical_document_id="a7e2f860-48e7-4c3c-b9ab-8f8eae7d343f",
            version=2,
            source_url="https://example.com/corrected",
            content_storage_policy="full_text_permitted",
            attempt_id="9892a54d-155a-4ef3-b3ef-a8817637af3e",
            previous_rag_file_resource_name="projects/test/ragFiles/old",
        )
        article = PublicArticle(
            final_url="https://example.com/corrected",
            title="Corrected team report",
            text="Quarterback A is questionable.",
            content_type="text/html",
        )
        with (
            patch("market_intelligence.services.core.processor.fetch_public_article", return_value=article),
            patch(
                "market_intelligence.services.core.processor.extract_injury_signals",
                return_value=[sample_signal()],
            ),
        ):
            processor.process(self.repository.processing_input.document_id)

        self.assertEqual(
            self.rag.deleted_files,
            ["projects/test/ragFiles/old"],
        )

    def test_transient_source_failure_is_recorded_for_retry(self):
        processor = self.make_processor("full_text_permitted")
        with patch(
            "market_intelligence.services.core.processor.fetch_public_article",
            side_effect=RetryableSourceError("DNS temporary failure"),
        ):
            with self.assertRaises(RetryableProcessingError):
                processor.process(self.repository.processing_input.document_id)

        self.assertTrue(self.repository.failures[0]["retryable"])

    def test_policy_source_failure_is_terminal(self):
        processor = self.make_processor("full_text_permitted")
        with patch(
            "market_intelligence.services.core.processor.fetch_public_article",
            side_effect=PublicSourceError("unsupported content type"),
        ):
            with self.assertRaises(TerminalProcessingError):
                processor.process(self.repository.processing_input.document_id)

        self.assertFalse(self.repository.failures[0]["retryable"])

    def test_model_dependency_failure_is_recorded_for_retry(self):
        processor = self.make_processor("full_text_permitted")
        article = PublicArticle(
            final_url="https://example.com/report",
            title=None,
            text="Quarterback A is questionable.",
            content_type="text/plain",
        )
        with (
            patch("market_intelligence.services.core.processor.fetch_public_article", return_value=article),
            patch(
                "market_intelligence.services.core.processor.extract_injury_signals",
                side_effect=RuntimeError("temporary model error"),
            ),
        ):
            with self.assertRaises(RetryableProcessingError):
                processor.process(self.repository.processing_input.document_id)

        self.assertTrue(self.repository.failures[0]["retryable"])


if __name__ == "__main__":
    unittest.main()
