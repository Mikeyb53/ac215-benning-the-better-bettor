from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from market_intelligence.shared.public_sources import PublicArticle
from market_intelligence.services.core.source_evaluation import (
    CATEGORIES,
    SourceEvaluationService,
)


class FakeRepository:
    def __init__(self):
        self.values = None

    def create_source_evaluation(self, **values):
        self.values = values
        return "evaluation-id"


class FakeGemini:
    def __init__(self, response):
        self.response = response
        self.models = self

    def generate_content(self, **_values):
        return SimpleNamespace(text=json.dumps(self.response))


def evaluation_response():
    categories = {
        category: {
            "rating": "unknown",
            "summary": "Not documented.",
            "citations": [],
        }
        for category in CATEGORIES
    }
    categories["ncaaf_coverage"] = {
        "rating": "strong",
        "summary": "The provider documents college football coverage.",
        "citations": [
            {"document_index": 1, "quote": "Coverage includes college football."}
        ],
    }
    categories["data_quality"] = {
        "rating": "strong",
        "summary": "Claimed quality with a fabricated citation.",
        "citations": [{"document_index": 1, "quote": "fabricated claim"}],
    }
    return {
        "categories": categories,
        "unknowns": ["No pricing page was submitted."],
        "recommendation": "investigate",
        "confidence": "medium",
    }


class SourceEvaluationTests(unittest.TestCase):
    @patch("market_intelligence.services.core.source_evaluation.fetch_public_article")
    @patch("market_intelligence.services.core.source_evaluation.canonicalize_public_url")
    def test_evaluation_cites_only_exact_document_quotes(
        self,
        canonicalize,
        fetch,
    ):
        canonicalize.side_effect = lambda value: value.strip()
        fetch.return_value = PublicArticle(
            final_url="https://provider.example/docs",
            title="Coverage",
            text="Coverage includes college football.",
            content_type="text/plain",
        )
        repository = FakeRepository()
        service = SourceEvaluationService(
            repository=repository,
            gemini_client=FakeGemini(evaluation_response()),
            model_name="test-model",
        )

        result = service.evaluate(
            provider_name="Example Data",
            documentation_urls=["https://provider.example/docs"],
            use_case="NCAAF availability reports",
            submitted_by="analyst@example.com",
        )

        self.assertEqual(result["evaluation_id"], "evaluation-id")
        self.assertEqual(result["category_ratings"]["ncaaf_coverage"]["rating"], "strong")
        self.assertEqual(result["category_ratings"]["data_quality"]["rating"], "unknown")
        self.assertEqual(len(result["evidence_citations"]), 1)
        self.assertEqual(repository.values["recommendation"], "investigate")

    def test_evaluation_bounds_input(self):
        service = SourceEvaluationService(
            repository=FakeRepository(),
            gemini_client=FakeGemini(evaluation_response()),
            model_name="test-model",
        )
        with self.assertRaises(ValueError):
            service.evaluate(
                provider_name="",
                documentation_urls=["https://provider.example/docs"],
                use_case="",
                submitted_by="analyst",
            )
        with self.assertRaises(ValueError):
            service.evaluate(
                provider_name="Provider",
                documentation_urls=[],
                use_case="",
                submitted_by="analyst",
            )

    @patch("market_intelligence.services.core.source_evaluation.fetch_public_article")
    @patch("market_intelligence.services.core.source_evaluation.canonicalize_public_url")
    def test_rejects_citations_outside_the_text_sent_to_model(
        self,
        canonicalize,
        fetch,
    ):
        canonicalize.side_effect = lambda value: value.strip()
        fetch.return_value = PublicArticle(
            final_url="https://provider.example/docs",
            title="Coverage",
            text=f"{'x' * 20_000} Coverage includes college football.",
            content_type="text/plain",
        )
        service = SourceEvaluationService(
            repository=FakeRepository(),
            gemini_client=FakeGemini(evaluation_response()),
            model_name="test-model",
        )

        result = service.evaluate(
            provider_name="Example Data",
            documentation_urls=["https://provider.example/docs"],
            use_case="NCAAF availability reports",
            submitted_by="analyst@example.com",
        )

        self.assertEqual(
            result["category_ratings"]["ncaaf_coverage"]["rating"],
            "unknown",
        )
        self.assertEqual(result["evidence_citations"], [])
