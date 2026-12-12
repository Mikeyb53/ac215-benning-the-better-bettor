"""Cloud Storage helpers for content staged for RAG Engine."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import PurePath

from google.api_core.exceptions import NotFound, PreconditionFailed
from google.cloud import storage


@dataclass(frozen=True, slots=True)
class StoredText:
    bucket: str
    object_name: str
    generation: int
    sha256: str

    @property
    def uri(self) -> str:
        return f"gs://{self.bucket}/{self.object_name}"


@dataclass(frozen=True, slots=True)
class StoredUpload:
    bucket: str
    object_name: str
    generation: int
    sha256: str
    size: int
    content_type: str
    file_name: str


class ContentStorage:
    def __init__(self, bucket_name: str, client: storage.Client | None = None) -> None:
        if not bucket_name.strip():
            raise ValueError("A Cloud Storage bucket name must be configured.")
        self.client = client or storage.Client()
        self.bucket_name = bucket_name
        self.bucket = self.client.bucket(bucket_name)

    def text_uri(self, *, document_id: str, version: int, text: str) -> str:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return f"gs://{self.bucket_name}/market-intel/{document_id}/v{version}/{digest}.txt"

    def put_text(self, *, document_id: str, version: int, text: str) -> StoredText:
        if not text.strip():
            raise ValueError("RAG source text must not be empty.")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        object_name = self.text_uri(document_id=document_id, version=version, text=text).split("/", 3)[3]
        blob = self.bucket.blob(object_name)
        blob.metadata = {"sha256": digest}
        try:
            blob.upload_from_string(
                text,
                content_type="text/plain; charset=utf-8",
                if_generation_match=0,
            )
        except PreconditionFailed:
            blob.reload()
            if not blob.metadata or blob.metadata.get("sha256") != digest:
                raise RuntimeError(
                    "An existing staged content object failed the SHA-256 check."
                )
        if blob.generation is None:
            blob.reload()
        if blob.generation is None:
            raise RuntimeError("Cloud Storage did not return an object generation.")
        return StoredText(
            bucket=self.bucket_name,
            object_name=object_name,
            generation=int(blob.generation),
            sha256=digest,
        )

    def put_upload(
        self,
        *,
        document_id: str,
        file_name: str,
        content_type: str,
        data: bytes,
    ) -> StoredUpload:
        if not data:
            raise ValueError("An uploaded file must not be empty.")
        safe_file_name = PurePath(file_name.replace("\\", "/")).name
        if not safe_file_name:
            raise ValueError("The uploaded file must have a name.")
        digest = hashlib.sha256(data).hexdigest()
        object_name = f"market-intel/uploads/{document_id}/{digest}/{safe_file_name}"
        blob = self.bucket.blob(object_name)
        blob.metadata = {"sha256": digest}
        try:
            blob.upload_from_string(
                data,
                content_type=content_type,
                if_generation_match=0,
            )
        except PreconditionFailed:
            blob.reload()
            if not blob.metadata or blob.metadata.get("sha256") != digest:
                raise RuntimeError(
                    "An existing upload object failed the SHA-256 check."
                )
        if blob.generation is None or blob.size is None:
            blob.reload()
        if blob.generation is None or blob.size is None:
            raise RuntimeError("Cloud Storage did not return upload metadata.")
        return StoredUpload(
            bucket=self.bucket_name,
            object_name=object_name,
            generation=int(blob.generation),
            sha256=digest,
            size=int(blob.size),
            content_type=content_type,
            file_name=safe_file_name,
        )

    def read_upload(
        self,
        *,
        bucket_name: str,
        object_name: str,
        generation: int,
        max_bytes: int,
    ) -> bytes:
        blob = self.client.bucket(bucket_name).blob(object_name, generation=generation)
        blob.reload()
        if blob.size is None or int(blob.size) > max_bytes:
            raise ValueError("The stored upload exceeds the configured size limit.")
        if int(blob.generation or 0) != generation:
            raise RuntimeError("The upload generation changed after submission.")
        return blob.download_as_bytes(if_generation_match=generation)

    def delete_text(self, *, bucket_name: str, object_name: str, generation: int) -> None:
        try:
            self.client.bucket(bucket_name).blob(object_name).delete(
                if_generation_match=generation
            )
        except NotFound:
            return

    def delete_staged_text(self, *, bucket_name: str, object_name: str) -> None:
        """Delete a registry-owned immutable PlayerIntel object using its current generation."""
        if bucket_name != self.bucket_name or not object_name.startswith("market-intel/playerintel/"):
            raise ValueError("Only PlayerIntel staging objects may be cleaned up.")
        blob = self.bucket.blob(object_name)
        try:
            blob.reload()
        except NotFound:
            return
        if blob.generation is None:
            raise RuntimeError("Cloud Storage did not return the staging generation.")
        self.delete_text(bucket_name=bucket_name, object_name=object_name, generation=int(blob.generation))
