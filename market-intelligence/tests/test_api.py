from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from market_intelligence.api import create_app
from market_intelligence.shared.config import Settings
from market_intelligence.services.core.processor import (
    ProcessingResult,
    RetryableProcessingError,
    TerminalProcessingError,
)
from market_intelligence.services.core.repository import Submission
from market_intelligence.services.core.content_storage import StoredUpload


class FakeRepository:
    def __init__(self, *, duplicate: bool = False) -> None:
        self.duplicate = duplicate
        self.submissions: list[dict[str, str]] = []
        self.enqueue_failures: list[str] = []
        self.retries: list[str] = []

    def submit_url(self, **values) -> Submission:
        self.submissions.append(values)
        return Submission(
            document_id="2d4dcb68-545f-4b59-a571-0f6d06f49f38",
            processing_status="queued",
            duplicate=self.duplicate,
        )

    def submit_url_correction(self, **values) -> Submission:
        self.correction = values
        return Submission(
            document_id="3d4dcb68-545f-4b59-a571-0f6d06f49f39",
            processing_status="queued",
            duplicate=False,
        )

    def submit_upload(self, **values) -> Submission:
        self.upload = values
        return Submission(
            document_id="4d4dcb68-545f-4b59-a571-0f6d06f49f40",
            processing_status="queued",
            duplicate=False,
        )

    def mark_enqueue_failure(self, document_id: str) -> None:
        self.enqueue_failures.append(document_id)

    def get_submission_status(self, document_id: str):
        return {
            "document_id": document_id,
            "processing_status": "queued",
        }

    def reset_failed_submission(self, document_id: str) -> bool:
        self.retries.append(document_id)
        return True

    def list_submissions(self, **_values):
        return [{"document_id": "report-id", "processing_status": "indexed"}]

    def get_report_detail(self, document_id: str):
        return {"document_id": document_id, "signals": []}

    def list_injury_signals(self, **values):
        self.signal_filters = values
        return [{"signal_id": "signal-id", "review_status": "pending"}]

    def review_injury_signal(self, **values):
        self.signal_review = values
        return {
            "signal_id": values["signal_id"],
            "review_status": values["review_status"],
        }

    def list_source_evaluations(self, **_values):
        return [{"evaluation_id": "evaluation-id"}]

    def get_source_evaluation(self, evaluation_id: str):
        return {"evaluation_id": evaluation_id}

    def decide_source_evaluation(self, **values):
        self.source_decision = values
        return True


class FakeTaskEnqueuer:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.documents: list[str] = []

    def enqueue(self, document_id: str) -> str:
        self.documents.append(document_id)
        if self.fail:
            raise RuntimeError("simulated queue failure")
        return "projects/test/locations/test/queues/news/tasks/123"


class FakeProcessor:
    def __init__(self) -> None:
        self.document_ids: list[str] = []
        self.error: Exception | None = None
        self.final_attempts: list[bool] = []

    def process(self, document_id: str, *, final_attempt: bool = False):
        self.document_ids.append(document_id)
        self.final_attempts.append(final_attempt)
        if self.error:
            raise self.error
        return ProcessingResult(
            document_id=document_id,
            processing_status="indexed",
            signal_count=1,
        )


class FakeQuestionAnswering:
    def answer(self, question: str):
        return {
            "answer": f"Answer to {question}",
            "insufficient_evidence": False,
            "citations": [],
        }


class FakeSourceEvaluator:
    def evaluate(self, **values):
        self.values = values
        return {"evaluation_id": "evaluation-id", "recommendation": "investigate"}


class FakeContentStorage:
    def __init__(self):
        self.uploads = []
        self.deleted = []

    def put_upload(self, **values):
        self.uploads.append(values)
        return StoredUpload(
            bucket="test-bucket",
            object_name="market-intel/uploads/object/report.txt",
            generation=12,
            sha256="a" * 64,
            size=len(values["data"]),
            content_type=values["content_type"],
            file_name=values["file_name"],
        )

    def delete_text(self, **values):
        self.deleted.append(values)


def make_settings() -> Settings:
    return Settings(
        project_id="test-project",
        region="us-central1",
        gemini_model="test-model",
        rag_corpus_resource_name=(
            "projects/test/locations/us-central1/ragCorpora/test"
        ),
        content_bucket="test-bucket",
        team_allowlist=frozenset({"analyst@example.com"}),
        oauth_client_id="test-client",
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


class SubmissionApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repository = FakeRepository()
        self.queue = FakeTaskEnqueuer()
        self.processor = FakeProcessor()
        self.qa = FakeQuestionAnswering()
        self.source_evaluator = FakeSourceEvaluator()
        self.content_storage = FakeContentStorage()
        self.app = create_app(
            settings=make_settings(),
            repository=self.repository,
            task_enqueuer=self.queue,
            processor=self.processor,
            qa_service=self.qa,
            source_evaluator=self.source_evaluator,
            content_storage=self.content_storage,
            token_verifier=self.verify_token,
        )
        self.client = TestClient(self.app)

    @staticmethod
    def verify_token(token: str, audience: str):
        if audience not in {"test-client", "https://service.example"} or token == "invalid":
            raise ValueError("Invalid token")
        if token == "task-token":
            return {
                "email": "tasks@example.iam.gserviceaccount.com",
                "email_verified": True,
                "sub": "task-invoker",
            }
        if token == "not-allowlisted":
            return {
                "email": "outsider@example.com",
                "email_verified": True,
                "sub": "outsider",
            }
        return {
            "email": "Analyst@example.com",
            "email_verified": True,
            "sub": "analyst-subject",
        }

    def test_health_is_public(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_queue_single_replay_game_validates_and_forwards_exact_id(self):
        class ReplayStore:
            def __init__(self):
                self.requests = []

            def game_detail(self, game_id):
                return {"game": {"game_id": "canonical"}} if game_id == "source-id" else None

            def create_run(self, **kwargs):
                self.requests.append(kwargs)
                return "selected-run"

            def training_snapshot(self, run_id, training_snapshot_id):
                return {
                    "run_id": run_id,
                    "training_snapshot_id": training_snapshot_id,
                    "training_data_snapshot": [],
                }

        store = ReplayStore()
        self.app.state.game_replay_repository = store
        headers = {"Authorization": "Bearer analyst-token"}
        response = self.client.post(
            "/api/v1/gamereplay/runs", headers=headers,
            json={"game_id": "source-id", "market": "spread"},
        )
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["mode"], "recorded_then_reconstructed")
        self.assertEqual(store.requests[0]["game_id"], "source-id")
        self.assertEqual(store.requests[0]["market"], "spread")
        snapshot = self.client.get(
            "/api/v1/gamereplay/runs/00000000-0000-0000-0000-000000000001/training-snapshots/1",
            headers=headers,
        )
        self.assertEqual(snapshot.status_code, 200, snapshot.text)
        self.assertEqual(snapshot.json()["training_data_snapshot"], [])
        for invalid in ("", " ", "two games", "x" * 65):
            response = self.client.post(
                "/api/v1/gamereplay/runs", headers=headers, json={"game_id": invalid},
            )
            self.assertEqual(response.status_code, 422, response.text)
        response = self.client.post(
            "/api/v1/gamereplay/runs", headers=headers, json={"game_id": "missing"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(len(store.requests), 1)

    def test_game_replay_reads_and_run_creation_require_team_authentication(self):
        requests = [
            self.client.get("/api/v1/gamereplay/games"),
            self.client.get("/api/v1/gamereplay/games/game-1"),
            self.client.post("/api/v1/gamereplay/runs", json={}),
        ]
        self.assertTrue(all(response.status_code == 401 for response in requests))
        denied = self.client.get(
            "/api/v1/gamereplay/games",
            headers={"Authorization": "Bearer not-allowlisted"},
        )
        self.assertEqual(denied.status_code, 403)

    def test_analyst_dashboard_and_public_sign_in_config(self):
        dashboard = self.client.get("/")
        config = self.client.get("/api/v1/config")

        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("Market Intelligence", dashboard.text)
        self.assertEqual(config.json(), {"oauth_client_id": "test-client"})

    def test_url_submission_requires_authentication(self):
        response = self.client.post(
            "/api/v1/reports/urls",
            json={
                "source_url": "https://example.com/report",
                "content_storage_policy": "full_text_permitted",
            },
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.repository.submissions, [])

    def test_non_allowlisted_user_is_forbidden(self):
        response = self.client.post(
            "/api/v1/reports/urls",
            headers={"Authorization": "Bearer not-allowlisted"},
            json={
                "source_url": "https://example.com/report",
                "content_storage_policy": "full_text_permitted",
            },
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.repository.submissions, [])

    def test_submission_is_normalized_recorded_and_queued(self):
        response = self.client.post(
            "/api/v1/reports/urls",
            headers={"Authorization": "Bearer valid"},
            json={
                "source_url": "HTTPS://Example.COM/report?utm_source=team",
                "content_storage_policy": "full_text_permitted",
            },
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(
            self.repository.submissions[0]["canonical_url"],
            "https://example.com/report",
        )
        self.assertEqual(
            self.repository.submissions[0]["submitted_by"],
            "analyst@example.com",
        )
        self.assertEqual(len(self.queue.documents), 1)
        self.assertEqual(
            response.json()["task_name"],
            "projects/test/locations/test/queues/news/tasks/123",
        )

    def test_duplicate_submission_does_not_enqueue_duplicate_work(self):
        self.repository.duplicate = True

        response = self.client.post(
            "/api/v1/reports/urls",
            headers={"Authorization": "Bearer valid"},
            json={
                "source_url": "https://example.com/report",
                "content_storage_policy": "excerpt_only",
            },
        )

        self.assertEqual(response.status_code, 202)
        self.assertTrue(response.json()["duplicate"])
        self.assertEqual(self.queue.documents, [])

    def test_unsafe_url_is_rejected_before_database_access(self):
        response = self.client.post(
            "/api/v1/reports/urls",
            headers={"Authorization": "Bearer valid"},
            json={
                "source_url": "http://127.0.0.1/admin",
                "content_storage_policy": "full_text_permitted",
            },
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.repository.submissions, [])

    def test_analyst_routes_filter_and_review_signals(self):
        headers = {"Authorization": "Bearer analyst-token"}
        response = self.client.get(
            "/api/v1/signals?player=Quarterback&review_status=pending",
            headers=headers,
        )
        review = self.client.post(
            "/api/v1/signals/2d4dcb68-545f-4b59-a571-0f6d06f49f38/review",
            headers=headers,
            json={"review_status": "approved"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.repository.signal_filters["player"],
            "Quarterback",
        )
        self.assertEqual(review.status_code, 200)
        self.assertEqual(self.repository.signal_review["actor_subject"], "analyst-subject")

    def test_correction_creates_and_queues_a_new_report_revision(self):
        response = self.client.post(
            "/api/v1/reports/2d4dcb68-545f-4b59-a571-0f6d06f49f38/corrections",
            headers={"Authorization": "Bearer analyst-token"},
            json={
                "source_url": "https://example.com/corrected-report",
                "content_storage_policy": "excerpt_only",
            },
        )

        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(
            self.repository.correction["canonical_url"],
            "https://example.com/corrected-report",
        )
        self.assertEqual(
            self.repository.correction["content_storage_policy"],
            "excerpt_only",
        )
        self.assertEqual(len(self.queue.documents), 1)

    def test_authorized_upload_is_staged_registered_and_queued(self):
        response = self.client.post(
            "/api/v1/reports/uploads?filename=week-1.txt&authorized=true",
            headers={
                "Authorization": "Bearer analyst-token",
                "Content-Type": "text/plain",
            },
            content=b"Quarterback A is questionable.",
        )

        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(self.content_storage.uploads[0]["file_name"], "week-1.txt")
        self.assertEqual(
            self.repository.upload["submitted_by"],
            "analyst@example.com",
        )
        self.assertEqual(len(self.queue.documents), 1)

    def test_upload_requires_explicit_authorization_attestation(self):
        response = self.client.post(
            "/api/v1/reports/uploads?filename=week-1.txt",
            headers={
                "Authorization": "Bearer analyst-token",
                "Content-Type": "text/plain",
            },
            content=b"Quarterback A is questionable.",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.content_storage.uploads, [])

    def test_question_and_source_evaluation_routes_are_authenticated(self):
        headers = {"Authorization": "Bearer analyst-token"}
        question = self.client.post(
            "/api/v1/questions",
            headers=headers,
            json={"question": "What status was reported?"},
        )
        evaluation = self.client.post(
            "/api/v1/source-evaluations",
            headers=headers,
            json={
                "provider_name": "Example",
                "documentation_urls": ["https://example.com/docs"],
                "use_case": "NCAAF injury updates",
            },
        )
        unauthenticated = self.client.post(
            "/api/v1/questions",
            json={"question": "What status was reported?"},
        )

        self.assertEqual(question.status_code, 200, question.text)
        self.assertIn("Answer to", question.json()["answer"])
        self.assertEqual(evaluation.status_code, 201, evaluation.text)
        self.assertEqual(
            self.source_evaluator.values["submitted_by"],
            "analyst@example.com",
        )
        self.assertEqual(unauthenticated.status_code, 401)

    def test_queue_failure_is_visible_and_document_marked_failed(self):
        self.queue.fail = True

        response = self.client.post(
            "/api/v1/reports/urls",
            headers={"Authorization": "Bearer valid"},
            json={
                "source_url": "https://example.com/report",
                "content_storage_policy": "full_text_permitted",
            },
        )

        self.assertEqual(response.status_code, 503)
        self.assertIn("status is failed", response.json()["detail"])
        self.assertEqual(self.repository.enqueue_failures, [self.queue.documents[0]])

    def test_retry_resets_failed_submission_and_queues_work(self):
        document_id = "2d4dcb68-545f-4b59-a571-0f6d06f49f38"

        response = self.client.post(
            f"/api/v1/reports/{document_id}/retry",
            headers={"Authorization": "Bearer analyst-token"},
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["processing_status"], "queued")
        self.assertEqual(self.repository.retries, [document_id])
        self.assertEqual(self.queue.documents, [document_id])

    def test_task_worker_requires_cloud_tasks_identity(self):
        response = self.client.post(
            "/tasks/process",
            json={"document_id": "2d4dcb68-545f-4b59-a571-0f6d06f49f38"},
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.processor.document_ids, [])

    def test_task_worker_processes_with_expected_service_identity(self):
        response = self.client.post(
            "/tasks/process",
            headers={"Authorization": "Bearer task-token"},
            json={"document_id": "2d4dcb68-545f-4b59-a571-0f6d06f49f38"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["processing_status"], "indexed")
        self.assertEqual(
            self.processor.document_ids,
            ["2d4dcb68-545f-4b59-a571-0f6d06f49f38"],
        )

    def test_worker_retryable_failure_returns_503_to_cloud_tasks(self):
        self.processor.error = RetryableProcessingError("temporary")

        response = self.client.post(
            "/tasks/process",
            headers={"Authorization": "Bearer task-token"},
            json={"document_id": "2d4dcb68-545f-4b59-a571-0f6d06f49f38"},
        )

        self.assertEqual(response.status_code, 503)

    def test_worker_passes_final_attempt_from_retry_count_header(self):
        for count, expected in (("0", False), ("4", True)):
            response = self.client.post(
                "/tasks/process",
                headers={
                    "Authorization": "Bearer task-token",
                    "X-CloudTasks-TaskRetryCount": count,
                },
                json={"document_id": "2d4dcb68-545f-4b59-a571-0f6d06f49f38"},
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.processor.final_attempts[-1], expected)

    def test_worker_terminal_failure_is_acknowledged_without_retry(self):
        self.processor.error = TerminalProcessingError("unsupported source")

        response = self.client.post(
            "/tasks/process",
            headers={"Authorization": "Bearer task-token"},
            json={"document_id": "2d4dcb68-545f-4b59-a571-0f6d06f49f38"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["processing_status"], "failed")


class FeedApiTests(SubmissionApiTests):
    def _post(self, items=None, error=None, authorized=True):
        from unittest.mock import patch

        kwargs = {"side_effect": error} if error else {"return_value": items}
        with patch("market_intelligence.services.core.routes.fetch_public_feed", **kwargs):
            return self.client.post(
                "/api/v1/reports/feeds",
                json={"feed_url": "https://example.com/feed", "authorized": authorized},
                headers={                "Authorization": "Bearer valid"},
            )

    def test_feed_items_are_ingested_and_queued(self):
        from market_intelligence.shared.public_sources import FeedItem

        response = self._post([FeedItem("https://e.com/a", "A", "body a")])
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["ingested"], 1)
        self.assertEqual(len(self.queue.documents), 1)

    def test_feed_requires_authorization_flag(self):
        self.assertEqual(self._post([], authorized=False).status_code, 400)

    def test_feed_caps_items(self):
        from market_intelligence.shared.public_sources import FeedItem

        items = [FeedItem(f"https://e.com/{i}", "t", "b") for i in range(30)]
        body = self._post(items).json()
        self.assertEqual(body["ingested"], 25)
        self.assertEqual(body["skipped"], 5)

    def test_feed_duplicate_deletes_stored_object(self):
        from market_intelligence.shared.public_sources import FeedItem

        def dup(**values):
            return Submission(
                document_id="4d4dcb68-545f-4b59-a571-0f6d06f49f40",
                processing_status="queued",
                duplicate=True,
            )

        self.repository.submit_upload = dup
        body = self._post([FeedItem("https://e.com/a", "A", "b")]).json()
        self.assertEqual(body["duplicates"], 1)
        self.assertEqual(len(self.content_storage.deleted), 1)

    def test_feed_enqueue_failure_keeps_stored_object(self):
        from market_intelligence.shared.public_sources import FeedItem

        self.queue.fail = True
        body = self._post([FeedItem("https://e.com/a", "A", "b")]).json()
        self.assertEqual(body["failed"], 1)
        self.assertTrue(self.repository.enqueue_failures)
        self.assertEqual(self.content_storage.deleted, [])

    def test_feed_fetch_errors_are_mapped(self):
        from market_intelligence.shared.public_sources import (
            PublicSourceError,
            RetryableSourceError,
        )

        self.assertEqual(self._post(error=RetryableSourceError("x")).status_code, 502)
        self.assertEqual(self._post(error=PublicSourceError("x")).status_code, 422)


if __name__ == "__main__":
    unittest.main()
