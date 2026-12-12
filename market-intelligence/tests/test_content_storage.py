from __future__ import annotations

import unittest
from unittest.mock import Mock

from market_intelligence.services.core.content_storage import ContentStorage


class ContentStorageTests(unittest.TestCase):
    def test_stages_text_with_content_hash_and_object_generation(self):
        blob = Mock()
        blob.generation = 17
        bucket = Mock()
        bucket.blob.return_value = blob
        client = Mock()
        client.bucket.return_value = bucket
        storage = ContentStorage("market-intel-bucket", client=client)

        saved = storage.put_text(
            document_id="document-1",
            version=2,
            text="Quarterback status is questionable.",
        )

        self.assertEqual(saved.bucket, "market-intel-bucket")
        self.assertEqual(saved.generation, 17)
        self.assertTrue(saved.uri.startswith("gs://market-intel-bucket/"))
        self.assertIn(saved.sha256, saved.object_name)
        blob.upload_from_string.assert_called_once()
        self.assertEqual(blob.metadata, {"sha256": saved.sha256})
        self.assertEqual(
            blob.upload_from_string.call_args.kwargs["if_generation_match"],
            0,
        )

    def test_delete_is_generation_guarded(self):
        client = Mock()
        storage = ContentStorage("market-intel-bucket", client=client)

        storage.delete_text(
            bucket_name="market-intel-bucket",
            object_name="market-intel/report.txt",
            generation=17,
        )

        client.bucket.return_value.blob.return_value.delete.assert_called_once_with(
            if_generation_match=17
        )

    def test_stages_upload_with_content_hash_metadata(self):
        blob = Mock()
        blob.generation = 23
        blob.size = 12
        bucket = Mock()
        bucket.blob.return_value = blob
        client = Mock()
        client.bucket.return_value = bucket
        storage = ContentStorage("market-intel-bucket", client=client)

        saved = storage.put_upload(
            document_id="document-1",
            file_name="../injury-report.txt",
            content_type="text/plain",
            data=b"status report",
        )

        self.assertEqual(saved.file_name, "injury-report.txt")
        self.assertEqual(saved.generation, 23)
        self.assertEqual(blob.metadata, {"sha256": saved.sha256})
        self.assertTrue(saved.object_name.startswith("market-intel/uploads/"))


if __name__ == "__main__":
    unittest.main()
