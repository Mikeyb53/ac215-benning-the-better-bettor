"""Where locked weekly plans and their results live: the GCS bucket named by GCS_BUCKET,
or a local folder (a Docker volume) when no bucket is configured, so development and
tests work without cloud credentials. Paths look like "weeks/2026/week-09/plan.json"."""
import json
from pathlib import Path

from . import config


class LocalStore:
    def __init__(self, root: str):
        self.root = Path(root)

    def write(self, path: str, data: bytes, content_type: str, overwrite: bool = False):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "wb" if overwrite else "xb") as f:     # "x" raises FileExistsError
            f.write(data)

    def read(self, path: str) -> bytes | None:
        p = self.root / path
        return p.read_bytes() if p.is_file() else None

    def list(self, prefix: str) -> list[str]:
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.glob(prefix + "**/*") if p.is_file())


class GCSStore:
    def __init__(self, bucket: str):
        from google.cloud import storage     # only imported when a bucket is configured
        self.bucket = storage.Client().bucket(bucket)

    def write(self, path: str, data: bytes, content_type: str, overwrite: bool = False):
        from google.api_core.exceptions import PreconditionFailed
        try:
            # generation 0 means "only if no object exists yet": GCS enforces write-once for us
            self.bucket.blob(path).upload_from_string(
                data, content_type=content_type, if_generation_match=None if overwrite else 0)
        except PreconditionFailed:
            raise FileExistsError(path)

    def read(self, path: str) -> bytes | None:
        from google.api_core.exceptions import NotFound
        try:
            return self.bucket.blob(path).download_as_bytes()
        except NotFound:
            return None

    def list(self, prefix: str) -> list[str]:
        return sorted(b.name for b in self.bucket.list_blobs(prefix=prefix))


_store = None


def get_store():
    global _store
    if _store is None:
        _store = GCSStore(config.GCS_BUCKET) if config.GCS_BUCKET else LocalStore(config.PLANS_DIR)
    return _store


def write_json(path: str, obj: dict, overwrite: bool = False):
    get_store().write(path, json.dumps(obj, indent=2).encode(), "application/json", overwrite)


def read_json(path: str) -> dict | None:
    data = get_store().read(path)
    return None if data is None else json.loads(data)


def write_file(path: str, local_path: str, content_type: str, overwrite: bool = False):
    get_store().write(path, Path(local_path).read_bytes(), content_type, overwrite)


def list_paths(prefix: str) -> list[str]:
    return get_store().list(prefix)
