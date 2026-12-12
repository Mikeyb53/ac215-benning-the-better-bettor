from __future__ import annotations

import json
import unittest
from types import SimpleNamespace

from market_intelligence.services.core.qa import QuestionAnsweringService
from market_intelligence.services.core.rag_engine import RetrievedContext


class FakeRag:
    def __init__(self, contexts):
        self.contexts = contexts

    def retrieve(self, **_values):
        return self.contexts


class FakeRepository:
    def get_citation_metadata(self, source_uri):
        if source_uri != "gs://bucket/report.txt":
            return None
        return {
            "document_id": "report-id",
            "document_version": 2,
            "title": "Team report",
            "source_url": "https://example.com/report",
            "published_at": None,
            "observed_at": "2026-08-01T12:00:00+00:00",
        }


class FakeGemini:
    def __init__(self, response):
        self.response = response
        self.request = None
        self.models = self

    def generate_content(self, **values):
        self.request = values
        return SimpleNamespace(text=json.dumps(self.response))


class QuestionAnsweringTests(unittest.TestCase):
    def make_service(self, response, *, source_uri="gs://bucket/report.txt"):
        context = RetrievedContext(
            text="Quarterback A was listed as questionable on Monday.",
            source_uri=source_uri,
            source_display_name="report.txt",
            distance=0.1,
        )
        model = FakeGemini(response)
        service = QuestionAnsweringService(
            rag_engine=FakeRag([context]),
            repository=FakeRepository(),
            gemini_client=model,
            model_name="test-model",
            corpus_name="test-corpus",
        )
        return service, model

    def test_returns_only_verbatim_verified_citations(self):
        service, model = self.make_service(
            {
                "answer": "Quarterback A was listed as questionable. [1]",
                "insufficient_evidence": False,
                "citations": [
                    {"index": 1, "quote": "listed as questionable"},
                    {"index": 1, "quote": "not in the report"},
                    {"index": 9, "quote": "Quarterback A"},
                ],
            }
        )

        result = service.answer("What status was reported?")

        self.assertFalse(result["insufficient_evidence"])
        self.assertEqual(len(result["citations"]), 1)
        self.assertEqual(
            result["citations"][0]["supporting_excerpt"],
            "listed as questionable",
        )
        self.assertIn("only the report evidence", model.request["contents"])

    def test_invalid_or_uncited_model_answer_fails_closed(self):
        service, _ = self.make_service(
            {
                "answer": "The player is out.",
                "insufficient_evidence": False,
                "citations": [{"index": 1, "quote": "The player is out."}],
            }
        )

        result = service.answer("What is the status?")

        self.assertTrue(result["insufficient_evidence"])
        self.assertEqual(result["citations"], [])

    def test_unresolvable_rag_sources_are_not_sent_to_model(self):
        service, model = self.make_service(
            {
                "answer": "unsupported",
                "insufficient_evidence": False,
                "citations": [],
            },
            source_uri="https://unrecognized.example/report",
        )

        result = service.answer("What is the status?")

        self.assertTrue(result["insufficient_evidence"])
        self.assertIsNone(model.request)

    def test_question_size_and_empty_input_are_rejected(self):
        service, _ = self.make_service({})

        with self.assertRaises(ValueError):
            service.answer("  ")
        with self.assertRaises(ValueError):
            service.answer("x" * 1001)
