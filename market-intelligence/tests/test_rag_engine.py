from __future__ import annotations

import unittest

import agentplatform
from google.genai import types as genai_types

from market_intelligence.services.core.rag_engine import RagEngine, create_managed_knn_corpus


class FakeRagApi:
    def __init__(self, *, existing_file: bool = False) -> None:
        self.import_calls = []
        self.retrieve_calls = []
        self.deleted_files = []
        self.existing_file = existing_file
        self.created_corpus = None

    def import_files(self, **kwargs):
        self.import_calls.append(kwargs)
        return agentplatform.types.ImportRagFilesResponse(
            imported_rag_files_count=1
        )

    def list_files(self, **kwargs):
        if not self.existing_file and not self.import_calls:
            return agentplatform.types.ListRagFilesResponse(rag_files=[])
        return agentplatform.types.ListRagFilesResponse(
            rag_files=[
                agentplatform.types.RagFile(
                    name="projects/test/locations/test/ragCorpora/corpus/ragFiles/file",
                    gcs_source=genai_types.GcsSource(
                        uris=["gs://bucket/market-intel/report.txt"]
                    ),
                )
            ]
        )

    def retrieve_contexts(self, **kwargs):
        self.retrieve_calls.append(kwargs)
        return agentplatform.types.RetrieveContextsResponse(
            contexts=agentplatform.types.RagContexts(
                contexts=[
                    agentplatform.types.RagContextsContext(
                        text="Quarterback listed as questionable.",
                        source_uri="gs://bucket/market-intel/report.txt",
                        source_display_name="report.txt",
                        distance=0.12,
                    )
                ]
            )
        )

    def delete_file(self, **kwargs):
        self.deleted_files.append(kwargs["name"])

    def create_corpus(self, **kwargs):
        self.created_corpus = kwargs["rag_corpus"]
        return agentplatform.types.RagCorpus(
            name="projects/test/locations/test/ragCorpora/new-corpus"
        )


class RagEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeRagApi()
        self.engine = RagEngine(
            project_id="test-project",
            region="us-central1",
            client=type("Client", (), {"rag": self.api})(),
        )

    def test_imports_file_with_fixed_chunking_and_returns_resource_name(self):
        name = self.engine.import_text(
            corpus_name="projects/test/locations/test/ragCorpora/corpus",
            gcs_uri="gs://bucket/market-intel/report.txt",
        )

        self.assertEqual(name, "projects/test/locations/test/ragCorpora/corpus/ragFiles/file")
        config = self.api.import_calls[0]["import_config"]
        self.assertEqual(config.gcs_source.uris, ["gs://bucket/market-intel/report.txt"])
        self.assertEqual(config.rag_file_chunking_config.fixed_length_chunking.chunk_size, 512)
        self.assertEqual(config.rag_file_chunking_config.fixed_length_chunking.chunk_overlap, 100)

    def test_import_retry_reuses_existing_file_without_reimport(self):
        self.api.existing_file = True

        name = self.engine.import_text(
            corpus_name="projects/test/locations/test/ragCorpora/corpus",
            gcs_uri="gs://bucket/market-intel/report.txt",
        )

        self.assertTrue(name.endswith("/ragFiles/file"))
        self.assertEqual(self.api.import_calls, [])

    def test_retrieval_returns_explicit_source_contexts(self):
        contexts = self.engine.retrieve(
            corpus_name="projects/test/locations/test/ragCorpora/corpus",
            query="Which quarterback is questionable?",
            top_k=3,
        )

        self.assertEqual(len(contexts), 1)
        self.assertIn("questionable", contexts[0].text)
        self.assertEqual(contexts[0].source_uri, "gs://bucket/market-intel/report.txt")
        request = self.api.retrieve_calls[0]
        self.assertEqual(request["query"].text, "Which quarterback is questionable?")
        self.assertEqual(request["query"].similarity_top_k, 3)

    def test_retrieval_validates_query_and_top_k(self):
        with self.assertRaises(ValueError):
            self.engine.retrieve(
                corpus_name="corpus",
                query="   ",
            )
        with self.assertRaises(ValueError):
            self.engine.retrieve(
                corpus_name="corpus",
                query="report",
                top_k=21,
            )

    def test_selected_file_ids_are_sent_to_vertex(self):
        self.engine.retrieve(corpus_name="corpus", query="injuries", file_ids=["one", "two"])
        resource = self.api.retrieve_calls[0]["vertex_rag_store"].rag_resources[0]
        self.assertEqual(resource.rag_file_ids, ["one", "two"])
        with self.assertRaises(ValueError):
            self.engine.retrieve(corpus_name="corpus", query="injuries", file_ids=[])

    def test_file_deletion_uses_full_rag_resource_name(self):
        self.engine.delete_file("projects/test/locations/test/ragCorpora/c/ragFiles/f")

        self.assertEqual(
            self.api.deleted_files,
            ["projects/test/locations/test/ragCorpora/c/ragFiles/f"],
        )

    def test_managed_knn_corpus_configuration_is_explicit(self):
        resource_name = create_managed_knn_corpus(
            project_id="test-project",
            region="us-central1",
            display_name="market-intelligence-test",
            client=type("Client", (), {"rag": self.api})(),
        )

        self.assertIn("ragCorpora/new-corpus", resource_name)
        config = self.api.created_corpus.rag_vector_db_config.rag_managed_db
        self.assertIsNotNone(config.knn)
        self.assertIsNone(config.ann)


if __name__ == "__main__":
    unittest.main()


def test_rag_scope_parses_corpus_name():
    from market_intelligence.api import _rag_scope

    name = "projects/473303516748/locations/us-west1/ragCorpora/1"
    assert _rag_scope(name) == ("473303516748", "us-west1")
