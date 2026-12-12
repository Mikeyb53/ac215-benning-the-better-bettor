"""Runtime configuration for local and Cloud Run execution."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Settings:
    project_id: str
    region: str
    gemini_model: str
    rag_corpus_resource_name: str
    content_bucket: str
    team_allowlist: frozenset[str]
    oauth_client_id: str
    cloud_sql_instance: str | None
    database_name: str | None
    database_user: str | None
    database_url: str | None
    tasks_location: str | None
    tasks_queue: str | None
    task_target_url: str | None
    task_oidc_audience: str | None
    task_service_account: str | None
    gameday_database_user: str | None = None
    gameday_database_url: str | None = None
    game_replay_final_window_minutes: int = 10
    game_replay_capture_limit: int = 100
    game_replay_worker_runs: int = 2
    max_upload_bytes: int = 10 * 1024 * 1024
    max_pdf_pages: int = 50
    excerpt_max_chars: int = 1200
    playerintel_frontend_url: str | None = None
    playerintel_rag_corpus: str | None = None
    playerintel_rag_bucket: str | None = None

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            project_id=os.getenv("GOOGLE_CLOUD_PROJECT", "").strip(),
            region=os.getenv("GOOGLE_CLOUD_REGION", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "").strip(),
            rag_corpus_resource_name=os.getenv(
                "RAG_CORPUS_RESOURCE_NAME", ""
            ).strip(),
            content_bucket=os.getenv("CONTENT_BUCKET", "").strip(),
            team_allowlist=frozenset(
                email.strip().lower()
                for email in os.getenv("TEAM_ALLOWLIST", "").split(",")
                if email.strip()
            ),
            oauth_client_id=os.getenv("OAUTH_CLIENT_ID", "").strip(),
            cloud_sql_instance=_optional_env("CLOUD_SQL_INSTANCE"),
            database_name=_optional_env("DATABASE_NAME"),
            database_user=_optional_env("DATABASE_USER"),
            database_url=_optional_env("DATABASE_URL"),
            tasks_location=_optional_env("TASKS_LOCATION"),
            tasks_queue=_optional_env("TASKS_QUEUE"),
            task_target_url=_optional_env("TASK_TARGET_URL"),
            task_oidc_audience=_optional_env("TASK_OIDC_AUDIENCE"),
            task_service_account=_optional_env("TASK_SERVICE_ACCOUNT"),
            gameday_database_user=_optional_env("GAMEDAY_DATABASE_USER"),
            gameday_database_url=_optional_env("GAMEDAY_DATABASE_URL"),
            game_replay_final_window_minutes=_positive_int_env(
                "GAME_REPLAY_FINAL_WINDOW_MINUTES", 10
            ),
            game_replay_capture_limit=_positive_int_env(
                "GAME_REPLAY_CAPTURE_LIMIT", 25
            ),
            game_replay_worker_runs=_positive_int_env(
                "GAME_REPLAY_WORKER_RUNS", 2
            ),
            max_upload_bytes=_positive_int_env("MAX_UPLOAD_BYTES", 10 * 1024 * 1024),
            max_pdf_pages=_positive_int_env("MAX_PDF_PAGES", 50),
            excerpt_max_chars=_positive_int_env("EXCERPT_MAX_CHARS", 1200),
            playerintel_frontend_url=_optional_env("PLAYERINTEL_FRONTEND_URL"),
            playerintel_rag_corpus=_optional_env("PLAYERINTEL_RAG_CORPUS"),
            playerintel_rag_bucket=_optional_env("PLAYERINTEL_RAG_BUCKET"),
        )

    def validate_submission(self) -> None:
        required = {
            "OAUTH_CLIENT_ID": self.oauth_client_id,
            "TEAM_ALLOWLIST": ",".join(self.team_allowlist),
            "CLOUD_SQL_INSTANCE or DATABASE_URL": (
                self.cloud_sql_instance or self.database_url
            ),
            "DATABASE_NAME": self.database_name,
            "GOOGLE_CLOUD_PROJECT": self.project_id,
            "TASKS_LOCATION": self.tasks_location,
            "TASKS_QUEUE": self.tasks_queue,
            "TASK_TARGET_URL": self.task_target_url,
            "TASK_OIDC_AUDIENCE": self.task_oidc_audience,
            "TASK_SERVICE_ACCOUNT": self.task_service_account,
        }
        if not self.database_url:
            required["DATABASE_USER"] = self.database_user
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise RuntimeError(
                "Missing required market-intelligence configuration: "
                + ", ".join(missing)
            )

    def validate_processing(self) -> None:
        missing = [
            name
            for name, value in {
                "GOOGLE_CLOUD_PROJECT": self.project_id,
                "GOOGLE_CLOUD_REGION": self.region,
                "GEMINI_MODEL": self.gemini_model,
                "RAG_CORPUS_RESOURCE_NAME": self.rag_corpus_resource_name,
                "CONTENT_BUCKET": self.content_bucket,
            }.items()
            if not value
        ]
        if missing:
            raise RuntimeError(
                "Missing required market-intelligence processing configuration: "
                + ", ".join(missing)
            )

    def validate_interactive(self) -> None:
        self.validate_database(require_oauth=True)

    def validate_database(self, *, require_oauth: bool = False) -> None:
        required: dict[str, str | None] = {}
        if require_oauth:
            required["OAUTH_CLIENT_ID"] = self.oauth_client_id
        if not self.database_url:
            required.update({
                "CLOUD_SQL_INSTANCE": self.cloud_sql_instance,
                "DATABASE_NAME": self.database_name,
                "DATABASE_USER": self.database_user,
            })
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise RuntimeError(
                "Missing required market-intelligence interactive configuration: "
                + ", ".join(missing)
            )


def _optional_env(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    return value or None


def _positive_int_env(name: str, default: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        value = int(raw_value)
    except ValueError as error:
        raise RuntimeError(f"{name} must be a positive integer.") from error
    if value <= 0:
        raise RuntimeError(f"{name} must be a positive integer.")
    return value
