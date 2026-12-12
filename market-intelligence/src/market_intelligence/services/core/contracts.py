"""Core analyst and worker request schemas and repository contracts."""

from __future__ import annotations

from datetime import date
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from market_intelligence.services.core.processor import (
    ProcessingResult,
)
from market_intelligence.services.core.repository import Submission


class SubmissionRepository(Protocol):
    def submit_url(
        self,
        *,
        canonical_url: str,
        content_storage_policy: str,
        submitted_by: str,
        request_id: str,
    ) -> Submission: ...

    def submit_url_correction(
        self,
        *,
        document_id: str,
        canonical_url: str,
        content_storage_policy: str,
        submitted_by: str,
        request_id: str,
    ) -> Submission: ...

    def submit_upload(
        self,
        *,
        upload,
        submitted_by: str,
        request_id: str,
    ) -> Submission: ...

    def mark_enqueue_failure(self, document_id: str) -> None: ...

    def get_submission_status(self, document_id: str) -> dict[str, object] | None: ...

    def reset_failed_submission(self, document_id: str) -> bool: ...


class TaskEnqueuer(Protocol):
    def enqueue(self, document_id: str) -> str: ...


class DocumentProcessor(Protocol):
    def process(self, document_id: str) -> ProcessingResult | None: ...


class AnalystRepository(Protocol):
    def list_submissions(
        self, *, processing_status: str | None, limit: int, offset: int
    ) -> list[dict[str, object]]: ...

    def get_report_detail(self, document_id: str) -> dict[str, object] | None: ...

    def list_injury_signals(self, **filters) -> list[dict[str, object]]: ...

    def review_injury_signal(self, **values) -> dict[str, object]: ...

    def create_source_evaluation(self, **values) -> str: ...

    def get_source_evaluation(self, evaluation_id: str) -> dict[str, object] | None: ...

    def list_source_evaluations(
        self, *, limit: int, offset: int
    ) -> list[dict[str, object]]: ...

    def decide_source_evaluation(self, **values) -> bool: ...


class ProcessingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str


class FeedSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feed_url: str
    authorized: bool = False


MAX_FEED_ITEMS = 25


class URLSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_url: str
    content_storage_policy: str

    @field_validator("content_storage_policy")
    @classmethod
    def validate_storage_policy(cls, value: str) -> str:
        if value not in {"full_text_permitted", "excerpt_only"}:
            raise ValueError(
                "URL submissions require full_text_permitted or excerpt_only."
            )
        return value


class SignalReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_status: Literal["approved", "rejected", "pending"]


class QuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str


class SourceEvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_name: str
    documentation_urls: list[str]
    use_case: str = ""


class SourceDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["investigate", "pilot", "reject", "defer"]
    rationale: str


class GameReplayRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    game_id: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^\S+$"
    )
    start_date: date | None = None
    end_date: date | None = None
    team: str | None = None
    bookmaker: str | None = None
    market: Literal["moneyline", "spread"] | None = None

    @field_validator("team", "bookmaker")
    @classmethod
    def normalize_filter(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value or len(value) > 100:
            raise ValueError("Filter values must contain 1 to 100 characters.")
        return value

    @field_validator("end_date")
    @classmethod
    def validate_end_date(cls, value: date | None) -> date | None:
        if value == date.max:
            raise ValueError("end_date is out of range.")
        return value


class GameReplayTickRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capture_limit: int | None = Field(default=None, ge=1, le=500, strict=True)
