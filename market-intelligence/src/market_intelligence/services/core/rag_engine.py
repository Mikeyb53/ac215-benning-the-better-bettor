"""Vertex AI RAG Engine integration using the current Agent Platform SDK."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import agentplatform
from google.api_core.exceptions import NotFound
from google.genai import types as genai_types


@dataclass(frozen=True, slots=True)
class RetrievedContext:
    text: str
    source_uri: str | None
    source_display_name: str | None
    distance: float | None


class RagEngine:
    def __init__(
        self,
        *,
        project_id: str,
        region: str,
        client: Any | None = None,
    ) -> None:
        self.client = client or agentplatform.Client(
            project=project_id,
            location=region,
        )

    def import_text(
        self,
        *,
        corpus_name: str,
        gcs_uri: str,
    ) -> str:
        existing_name = self._find_file(corpus_name, gcs_uri)
        if existing_name:
            return existing_name
        result = self.client.rag.import_files(
            name=corpus_name,
            import_config=agentplatform.types.ImportRagFilesConfig(
                gcs_source=genai_types.GcsSource(uris=[gcs_uri]),
                rag_file_chunking_config=agentplatform.types.RagFileChunkingConfig(
                    fixed_length_chunking=(
                        agentplatform.types.RagFileChunkingConfigFixedLengthChunking(
                            chunk_size=512,
                            chunk_overlap=100,
                        )
                    )
                ),
                max_embedding_requests_per_min=1000,
            ),
        )
        imported = result.imported_rag_files_count or 0
        failures = result.failed_rag_files_count or 0
        skipped = result.skipped_rag_files_count or 0
        if failures or imported + skipped != 1:
            raise RuntimeError(
                "RAG Engine did not import exactly one source file "
                f"(imported={imported}, failed={failures}, skipped={skipped})."
            )
        existing_name = self._find_file(corpus_name, gcs_uri)
        if existing_name:
            return existing_name
        raise RuntimeError("RAG Engine reported an import but did not list its resource.")

    def _find_file(self, corpus_name: str, gcs_uri: str) -> str | None:
        page_token = None
        while True:
            page = self.client.rag.list_files(
                name=corpus_name,
                config=agentplatform.types.ListRagFilesConfig(
                    page_size=100,
                    page_token=page_token,
                ),
            )
            for rag_file in page.rag_files or []:
                uris = rag_file.gcs_source.uris if rag_file.gcs_source else []
                if gcs_uri in (uris or []):
                    if not rag_file.name:
                        raise RuntimeError(
                            "RAG Engine returned a matching source without a resource name."
                        )
                    return rag_file.name
            page_token = page.next_page_token
            if not page_token:
                break
        return None

    def find_file(self, corpus_name: str, gcs_uri: str) -> str | None:
        """Recover the external resource after an interrupted import."""
        return self._find_file(corpus_name, gcs_uri)

    def retrieve(
        self,
        *,
        corpus_name: str,
        query: str,
        top_k: int = 5,
        file_ids: list[str] | None = None,
    ) -> list[RetrievedContext]:
        if not query.strip():
            raise ValueError("The RAG query must not be empty.")
        if not 1 <= top_k <= 20:
            raise ValueError("top_k must be between 1 and 20.")
        if file_ids is not None and not file_ids:
            raise ValueError("A file-restricted query must select at least one file.")
        response = self.client.rag.retrieve_contexts(
            vertex_rag_store=genai_types.VertexRagStore(
                rag_resources=[
                    genai_types.VertexRagStoreRagResource(
                        rag_corpus=corpus_name,
                        rag_file_ids=file_ids,
                    )
                ],
            ),
            query=agentplatform.types.RagQuery(
                text=query,
                similarity_top_k=top_k,
            ),
        )
        contexts = response.contexts.contexts if response.contexts else []
        return [
            RetrievedContext(
                text=context.text or "",
                source_uri=context.source_uri,
                source_display_name=context.source_display_name,
                distance=context.distance,
            )
            for context in contexts
            if context.text and context.text.strip()
        ]

    def delete_file(self, file_resource_name: str) -> None:
        if not file_resource_name.strip():
            raise ValueError("A RAG file resource name must not be empty.")
        try:
            self.client.rag.delete_file(name=file_resource_name)
        except NotFound:
            return


def create_managed_knn_corpus(
    *,
    project_id: str,
    region: str,
    display_name: str,
    client: Any | None = None,
) -> str:
    """Provision a corpus backed by RAG Engine's managed KNN vector database."""
    rag_client = client or agentplatform.Client(project=project_id, location=region)
    corpus = rag_client.rag.create_corpus(
        rag_corpus=agentplatform.types.RagCorpus(
            display_name=display_name,
            rag_vector_db_config=agentplatform.types.RagVectorDbConfig(
                rag_managed_db=(
                    agentplatform.types.RagVectorDbConfigRagManagedDb(
                        knn=(
                            agentplatform.types.RagVectorDbConfigRagManagedDbKNN()
                        )
                    )
                )
            ),
        )
    )
    if not corpus.name:
        raise RuntimeError("RAG Engine created a corpus without a resource name.")
    return corpus.name
