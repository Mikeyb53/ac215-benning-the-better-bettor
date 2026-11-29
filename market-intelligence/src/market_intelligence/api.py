"""Authenticated API for submitting public injury and availability reports."""

from __future__ import annotations

import hashlib
import logging
import math
import os
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from typing import Protocol

from fastapi import Depends, FastAPI, Header, HTTPException, Path as PathParam, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from market_intelligence.auth import (
    Principal,
    TokenVerifier,
    require_task_invoker,
    require_team_member,
    verify_google_id_token,
)
from market_intelligence.config import Settings
from market_intelligence.content_storage import ContentStorage
from market_intelligence.database import Database
from market_intelligence.pipeline_observability import (
    PipelineObservabilityRepository,
    PipelineRepository,
    PipelineRunResponse,
    PipelineRunsResponse,
    PipelineSummaryResponse,
)
from market_intelligence.deletion import (
    DeletionConflict,
    DeletionFailure,
    DeletionService,
    ReportNotFound,
)
from market_intelligence.gemini_client import create_gemini_client
from market_intelligence.gameday import (
    GamedayRepository,
    GamedaySqlRepository,
    build_gameday,
)
from market_intelligence.game_replay import (
    GameReplayRepository,
    capture_tick,
)
from market_intelligence.public_sources import (
    PublicSourceError,
    RetryableSourceError,
    canonicalize_public_url,
    fetch_public_feed,
)
from market_intelligence.repository import NewsRepository, Submission
from market_intelligence.repository import RetryNotAllowedError
from market_intelligence.repository import SignalReviewNotFoundError
from market_intelligence.processor import (
    ProcessingResult,
    ProcessingService,
    RetryableProcessingError,
    TerminalProcessingError,
)
from market_intelligence.rag_engine import RagEngine
from market_intelligence.task_queue import CloudTaskQueue
from market_intelligence.upload_parser import normalize_upload_name, validate_upload_type
from market_intelligence.qa import QuestionAnsweringService
from market_intelligence.source_evaluation import SourceEvaluationService
from market_intelligence.subscribers import SubscriberRepository, SubscriberStore, install_subscriber_routes, require_subscriber

logger = logging.getLogger(__name__)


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

    game_id: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^\S+$")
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


def create_app(
    *,
    settings: Settings | None = None,
    repository: SubmissionRepository | None = None,
    task_enqueuer: TaskEnqueuer | None = None,
    processor: DocumentProcessor | None = None,
    deletion_service: DeletionService | None = None,
    qa_service: QuestionAnsweringService | None = None,
    source_evaluator: SourceEvaluationService | None = None,
    content_storage: ContentStorage | None = None,
    pipeline_repository: PipelineRepository | None = None,
    gameday_repository: GamedayRepository | None = None,
    game_replay_repository: GameReplayRepository | None = None,
    gameplan_repository=None,
    betting_agent_repository=None,
    subscriber_repository: SubscriberStore | None = None,
    token_verifier: TokenVerifier = verify_google_id_token,
) -> FastAPI:
    runtime_settings = settings or Settings.from_env()
    create_cloud_processor = repository is None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        try:
            if app.state.repository is None:
                runtime_settings.validate_submission()
                database = Database(runtime_settings)
                app.state.database = database
                app.state.repository = NewsRepository(database)
            if app.state.task_enqueuer is None:
                app.state.task_enqueuer = CloudTaskQueue(runtime_settings)
            if app.state.processor is None and create_cloud_processor:
                runtime_settings.validate_processing()
                storage = app.state.content_storage or ContentStorage(
                    runtime_settings.content_bucket
                )
                rag_project, rag_region = _rag_scope(
                    runtime_settings.rag_corpus_resource_name
                )
                rag_engine = RagEngine(project_id=rag_project, region=rag_region)
                gemini_client = create_gemini_client(runtime_settings)
                app.state.processor = ProcessingService(
                    settings=runtime_settings,
                    repository=app.state.repository,
                    content_storage=storage,
                    rag_engine=rag_engine,
                    gemini_client=gemini_client,
                )
                app.state.content_storage = storage
                app.state.qa_service = QuestionAnsweringService(
                    rag_engine=rag_engine,
                    repository=app.state.repository,
                    gemini_client=gemini_client,
                    model_name=runtime_settings.gemini_model,
                    corpus_name=runtime_settings.rag_corpus_resource_name,
                )
                app.state.source_evaluator = SourceEvaluationService(
                    repository=app.state.repository,
                    gemini_client=gemini_client,
                    model_name=runtime_settings.gemini_model,
                )
                if app.state.deletion_service is None:
                    app.state.deletion_service = DeletionService(
                        repository=app.state.repository,
                        content_storage=storage,
                        rag_engine=rag_engine,
                    )
            yield
        finally:
            database: Database | None = app.state.database
            if database is not None:
                database.close()
            gameday_database: Database | None = app.state.gameday_database
            if gameday_database is not None and gameday_database is not database:
                gameday_database.close()

    app = FastAPI(
        title="Better Bettor Market Intelligence",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = runtime_settings
    app.state.token_verifier = token_verifier
    app.state.repository = repository
    app.state.task_enqueuer = task_enqueuer
    app.state.processor = processor
    app.state.deletion_service = deletion_service
    app.state.qa_service = qa_service
    app.state.source_evaluator = source_evaluator
    app.state.content_storage = content_storage
    app.state.database = None
    app.state.gameday_database = None
    app.state.pipeline_repository = pipeline_repository
    app.state.gameday_repository = gameday_repository
    app.state.game_replay_repository = game_replay_repository
    app.state.gameplan_repository = gameplan_repository
    app.state.betting_agent_repository = betting_agent_repository
    app.state.subscriber_repository = subscriber_repository

    def subscriber_store():
        if app.state.subscriber_repository is None:
            database = app.state.database
            if database is None:
                database = Database(runtime_settings)
                app.state.database = database
            app.state.subscriber_repository = SubscriberRepository(database)
        return app.state.subscriber_repository

    install_subscriber_routes(app, subscriber_store)

    from market_intelligence.gameplan import GameplanRepository, install_routes
    from market_intelligence.betting_agent import (
        BettingAgentRepository, install_routes as install_betting_agent_routes,
    )

    def gameplan_store():
        if app.state.gameplan_repository is None:
            app.state.gameplan_repository = GameplanRepository(replay_store().database)
        return app.state.gameplan_repository

    install_routes(app, gameplan_store)
    install_routes(
        app, gameplan_store, prefix="/api/v1/subscribers/gameplan", authorize=require_subscriber,
    )

    def betting_agent_store():
        if app.state.betting_agent_repository is None:
            database = app.state.database
            if database is None:
                database = Database(runtime_settings)
                app.state.database = database
            app.state.betting_agent_repository = BettingAgentRepository(database)
        return app.state.betting_agent_repository

    install_betting_agent_routes(app, betting_agent_store, gameplan_store)

    @app.middleware("http")
    async def private_pipeline_responses(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(
            ("/api/v1/subscribers/", "/api/v1/pipelines/", "/api/v1/gameday/", "/api/v1/gamereplay/",
             "/api/v1/gameplan/", "/api/v1/betting-agent/")
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    def pipeline_store() -> PipelineRepository:
        if app.state.pipeline_repository is None:
            database = app.state.database
            if database is None:
                database = Database(runtime_settings)
                app.state.database = database
            app.state.pipeline_repository = PipelineObservabilityRepository(database)
        return app.state.pipeline_repository

    def pipeline_read(operation):
        try:
            return operation(pipeline_store())
        except Exception:
            # Driver exceptions may contain credentials, DSNs or SQL; do not
            # log their text or return it to clients.
            logger.warning("Pipeline observability read unavailable")
            raise HTTPException(
                status_code=503, detail="Pipeline monitoring is temporarily unavailable."
            ) from None

    def gameday_store() -> GamedayRepository:
        if app.state.gameday_repository is None:
            separate_identity = bool(
                runtime_settings.gameday_database_user
                or runtime_settings.gameday_database_url
            )
            if separate_identity:
                database = app.state.gameday_database
                if database is None:
                    database = Database(replace(
                        runtime_settings,
                        database_user=(
                            runtime_settings.gameday_database_user
                            or runtime_settings.database_user
                        ),
                        database_url=runtime_settings.gameday_database_url,
                    ))
                    app.state.gameday_database = database
            else:
                database = app.state.database
                if database is None:
                    database = Database(runtime_settings)
                    app.state.database = database
            app.state.gameday_repository = GamedaySqlRepository(database)
        return app.state.gameday_repository

    def gameday_read(operation):
        try:
            return operation(gameday_store())
        except HTTPException:
            raise
        except Exception:
            logger.warning("Gameday read unavailable")
            raise HTTPException(
                status_code=503,
                detail="Gameday intelligence is temporarily unavailable.",
            ) from None

    def replay_store() -> GameReplayRepository:
        if app.state.game_replay_repository is None:
            database = app.state.database
            if database is None:
                database = Database(runtime_settings)
                app.state.database = database
            app.state.game_replay_repository = GameReplayRepository(database)
        return app.state.game_replay_repository

    def replay_read(operation):
        try:
            return operation(replay_store())
        except HTTPException:
            raise
        except Exception:
            logger.warning("Game replay read unavailable")
            raise HTTPException(
                status_code=503,
                detail="Game replay is temporarily unavailable.",
            ) from None

    @app.get("/api/v1/gamereplay/games")
    def game_replay_games(
        start_date: date | None = None,
        end_date: date | None = None,
        team: str | None = Query(default=None, min_length=1, max_length=100),
        bookmaker: str | None = Query(default=None, min_length=1, max_length=50),
        market: Literal["moneyline", "spread"] | None = None,
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=10000),
        principal: Principal = Depends(require_team_member),
    ):
        del principal
        if start_date and end_date and start_date > end_date:
            raise HTTPException(status_code=422, detail="start_date must not follow end_date.")
        def list_games(store):
            items = store.game_list(
                start_date=start_date, end_date=end_date, team=team,
                bookmaker=bookmaker, market=market, limit=limit + 1, offset=offset,
            )
            return {"items": items[:limit], "has_more": len(items) > limit}

        return replay_read(lambda store: {
            **list_games(store),
            "limit": limit,
            "offset": offset,
        })

    @app.get("/api/v1/gamereplay/games/{game_id}")
    def game_replay_game(
        game_id: str,
        principal: Principal = Depends(require_team_member),
    ):
        del principal
        if not 1 <= len(game_id) <= 64:
            raise HTTPException(status_code=422, detail="game_id must contain 1 to 64 characters.")
        result = replay_read(lambda store: store.game_detail(game_id))
        if result is None:
            raise HTTPException(status_code=404, detail="Game replay game not found.")
        return result

    @app.get("/api/v1/gamereplay/runs")
    def game_replay_runs(
        limit: int = Query(default=25, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=10000),
        status_filter: Literal["queued", "running", "completed", "failed"] | None = Query(
            default=None, alias="status"
        ),
        principal: Principal = Depends(require_team_member),
    ):
        del principal
        def list_runs(store):
            items = store.list_runs(limit=limit + 1, offset=offset, status=status_filter)
            return {"items": items[:limit], "has_more": len(items) > limit}

        return replay_read(lambda store: {
            **list_runs(store),
            "limit": limit,
            "offset": offset,
        })

    @app.get("/api/v1/gamereplay/runs/{run_id}")
    def game_replay_run(
        run_id: uuid.UUID,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0, le=1000000),
        principal: Principal = Depends(require_team_member),
    ):
        del principal
        result = replay_read(
            lambda store: store.run_detail(str(run_id), limit=limit, offset=offset)
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Game replay run not found.")
        return result

    @app.get("/api/v1/gamereplay/runs/{run_id}/training-snapshots/{training_snapshot_id}")
    def game_replay_training_snapshot(
        run_id: uuid.UUID,
        training_snapshot_id: int = PathParam(ge=1),
        principal: Principal = Depends(require_team_member),
    ):
        del principal
        result = replay_read(
            lambda store: store.training_snapshot(str(run_id), training_snapshot_id)
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Game replay training snapshot not found.")
        return result

    @app.post("/api/v1/gamereplay/runs/{run_id}/retry", status_code=status.HTTP_202_ACCEPTED)
    def retry_game_replay_run(
        run_id: uuid.UUID,
        principal: Principal = Depends(require_team_member),
    ):
        del principal
        queued = replay_read(lambda store: store.retry_run(str(run_id)))
        if not queued:
            raise HTTPException(
                status_code=409,
                detail="Only a failed replay run can be retried.",
            )
        return {"run_id": str(run_id), "status": "queued"}

    @app.post("/api/v1/gamereplay/runs", status_code=status.HTTP_202_ACCEPTED)
    def create_game_replay_run(
        payload: GameReplayRunRequest,
        principal: Principal = Depends(require_team_member),
    ):
        if payload.start_date and payload.end_date and payload.start_date > payload.end_date:
            raise HTTPException(status_code=422, detail="start_date must not follow end_date.")
        if payload.game_id is not None:
            game = replay_read(lambda store: store.game_detail(payload.game_id))
            if game is None:
                raise HTTPException(status_code=404, detail="Game replay game not found.")
        try:
            run_id = replay_store().create_run(
                created_by=principal.subject,
                start_date=payload.start_date,
                end_date=payload.end_date,
                team=payload.team,
                bookmaker=payload.bookmaker,
                market=payload.market,
                game_id=payload.game_id,
            )
        except Exception:
            logger.warning("Game replay job creation failed")
            raise HTTPException(
                status_code=503,
                detail="Game replay job could not be queued; no run was created.",
            ) from None
        return {"run_id": run_id, "status": "queued", "mode": "recorded_then_reconstructed"}

    @app.post("/tasks/game-replay/tick")
    def game_replay_tick(
        payload: GameReplayTickRequest = GameReplayTickRequest(),
        principal: Principal = Depends(require_task_invoker),
    ):
        del principal
        capture_limit = payload.capture_limit or runtime_settings.game_replay_capture_limit
        try:
            store = replay_store()
            captured = capture_tick(
                store,
                gameday_store(),
                limit=capture_limit,
                final_window=timedelta(
                    minutes=runtime_settings.game_replay_final_window_minutes
                ),
            )
            claimed_count = store.run_worker(max_runs=runtime_settings.game_replay_worker_runs)
            return {"captured_games": len(captured), "queued_runs_processed": claimed_count}
        except Exception:
            logger.warning("Game replay scheduled tick failed")
            raise HTTPException(
                status_code=503,
                detail="Game replay tick failed; eligible captures and queued jobs remain retriable.",
            ) from None

    @app.get("/api/v1/gameday/games")
    def gameday_games(
        limit: int = Query(default=50, ge=1, le=100),
        principal: Principal = Depends(require_team_member),
    ):
        as_of = datetime.now(timezone.utc)
        items = gameday_read(lambda store: store.list_upcoming(as_of=as_of, limit=limit))
        return {"as_of": as_of, "items": items, "limit": limit}

    @app.get("/api/v1/gameday/games/{game_id}")
    def gameday_game(
        game_id: str,
        budget: float = Query(default=100.0, ge=0.01, le=100000),
        principal: Principal = Depends(require_team_member),
    ):
        if not 1 <= len(game_id) <= 64:
            raise HTTPException(status_code=422, detail="game_id must contain 1 to 64 characters.")
        if not math.isfinite(budget):
            raise HTTPException(status_code=422, detail="budget must be finite and positive.")
        as_of = datetime.now(timezone.utc)

        def load(store: GamedayRepository):
            raw = store.load_game(game_id, as_of=as_of)
            if raw is None:
                raise HTTPException(status_code=404, detail="Eligible game not found.")
            return build_gameday(raw, as_of=as_of, budget=budget)

        return gameday_read(load)

    @app.get("/api/v1/subscribers/gameday/games")
    def subscriber_gameday_games(
        limit: int = Query(default=50, ge=1, le=100),
        principal: Principal = Depends(require_subscriber),
    ):
        return gameday_games(limit=limit, principal=principal)

    @app.get("/api/v1/subscribers/gameday/games/{game_id}/odds-history")
    def subscriber_odds_history(
        game_id: str,
        limit: int = Query(default=200, ge=1, le=500),
        offset: int = Query(default=0, ge=0, le=100000),
        as_of: datetime | None = None,
        principal: Principal = Depends(require_subscriber),
    ):
        del principal
        if not 1 <= len(game_id) <= 64:
            raise HTTPException(status_code=422, detail="game_id must contain 1 to 64 characters.")
        now = datetime.now(timezone.utc)
        if as_of is not None and (as_of.tzinfo is None or as_of > now):
            raise HTTPException(status_code=422, detail="as_of must be timezone-aware and not in the future.")
        cutoff = as_of or now
        rows = gameday_read(lambda store: store.quote_history(
            game_id, as_of=cutoff, now=now, limit=limit + 1, offset=offset,
        ))
        if rows is None:
            raise HTTPException(status_code=404, detail="Eligible game not found.")
        return {
            "as_of": cutoff, "items": rows[:limit],
            "next_offset": offset + limit if len(rows) > limit and offset + limit <= 100000 else None,
            "truncated": len(rows) > limit and offset + limit > 100000,
        }

    @app.get("/api/v1/subscribers/gameday/games/{game_id}")
    def subscriber_gameday_game(
        game_id: str,
        budget: float = Query(default=100.0, ge=0.01, le=100000),
        principal: Principal = Depends(require_subscriber),
    ):
        return gameday_game(game_id=game_id, budget=budget, principal=principal)

    @app.get("/api/v1/pipelines/summary", response_model=PipelineSummaryResponse)
    def pipeline_summary(
        principal: Principal = Depends(require_team_member),
    ):
        return pipeline_read(lambda store: PipelineSummaryResponse.model_validate(store.summary()))

    @app.get("/api/v1/pipelines/runs", response_model=PipelineRunsResponse)
    def pipeline_runs(
        pipeline: Literal["odds", "scores"] | None = None,
        status: Literal["running", "succeeded", "skipped", "failed"] | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        limit: int = Query(default=25, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=10000),
        principal: Principal = Depends(require_team_member),
    ):
        if start_date and end_date and start_date > end_date:
            raise HTTPException(status_code=422, detail="start_date must not follow end_date.")
        if end_date == date.max:
            raise HTTPException(status_code=422, detail="end_date is out of range.")
        return pipeline_read(lambda store: PipelineRunsResponse.model_validate(store.list_runs(
            pipeline=pipeline, status=status, start_date=start_date,
            end_date=end_date, limit=limit, offset=offset,
        )))

    @app.get("/api/v1/pipelines/runs/{run_id}", response_model=PipelineRunResponse)
    def pipeline_run(
        run_id: uuid.UUID,
        principal: Principal = Depends(require_team_member),
    ):
        def read_run(store: PipelineRepository):
            value = store.get_run(str(run_id))
            return PipelineRunResponse.model_validate(value) if value is not None else None

        result = pipeline_read(read_run)
        if result is None:
            raise HTTPException(status_code=404, detail="Pipeline run not found.")
        return result

    @app.get("/", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(
            Path(__file__).parent / "static" / "index.html",
            media_type="text/html",
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/v1/config")
    def public_config() -> dict[str, str]:
        if not runtime_settings.oauth_client_id:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The analyst sign-in client is not configured.",
            )
        return {"oauth_client_id": runtime_settings.oauth_client_id}

    @app.post("/api/v1/reports/urls", status_code=status.HTTP_202_ACCEPTED)
    def submit_url(
        payload: URLSubmission,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        try:
            canonical_url = canonicalize_public_url(payload.source_url)
        except PublicSourceError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error),
            ) from error

        active_repository: SubmissionRepository | None = app.state.repository
        active_task_enqueuer: TaskEnqueuer | None = app.state.task_enqueuer
        if active_repository is None or active_task_enqueuer is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The submission service is not initialized.",
            )
        request_id = str(uuid.uuid4())
        submission = active_repository.submit_url(
            canonical_url=canonical_url,
            content_storage_policy=payload.content_storage_policy,
            submitted_by=principal.email,
            request_id=request_id,
        )
        task_name = None
        if not submission.duplicate:
            try:
                task_name = active_task_enqueuer.enqueue(submission.document_id)
            except Exception as error:
                active_repository.mark_enqueue_failure(submission.document_id)
                logger.exception(
                    "Could not schedule processing for document %s",
                    submission.document_id,
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=(
                        "The report was recorded, but processing could not be "
                        "scheduled. Its status is failed and may be retried."
                    ),
                ) from error
        return {
            "document_id": submission.document_id,
            "processing_status": submission.processing_status,
            "duplicate": submission.duplicate,
            "task_name": task_name,
            "request_id": request_id,
        }

    @app.post(
        "/api/v1/reports/{document_id}/corrections",
        status_code=status.HTTP_202_ACCEPTED,
    )
    def correct_report(
        document_id: str,
        payload: URLSubmission,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        try:
            parsed_id = str(uuid.UUID(document_id))
            canonical_url = canonicalize_public_url(payload.source_url)
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error) if isinstance(error, PublicSourceError) else "document_id must be a UUID.",
            ) from error
        active_repository: SubmissionRepository | None = app.state.repository
        active_task_enqueuer: TaskEnqueuer | None = app.state.task_enqueuer
        if active_repository is None or active_task_enqueuer is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The submission service is not initialized.",
            )
        try:
            submission = active_repository.submit_url_correction(
                document_id=parsed_id,
                canonical_url=canonical_url,
                content_storage_policy=payload.content_storage_policy,
                submitted_by=principal.email,
                request_id=str(uuid.uuid4()),
            )
        except RetryNotAllowedError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(error),
            ) from error
        try:
            task_name = active_task_enqueuer.enqueue(submission.document_id)
        except Exception as error:
            active_repository.mark_enqueue_failure(submission.document_id)
            logger.exception(
                "Could not schedule processing for report correction %s",
                submission.document_id,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The correction was recorded but could not be scheduled.",
            ) from error
        return {
            "document_id": submission.document_id,
            "processing_status": submission.processing_status,
            "duplicate": False,
            "task_name": task_name,
            "corrects_document_id": parsed_id,
        }

    @app.post("/api/v1/reports/uploads", status_code=status.HTTP_202_ACCEPTED)
    async def submit_upload(
        request: Request,
        filename: str = Query(min_length=1, max_length=255),
        authorized: bool = Query(default=False),
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        if not authorized:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Confirm that you are authorized to submit this file.",
            )
        try:
            safe_name = normalize_upload_name(filename)
            content_type = validate_upload_type(
                safe_name,
                request.headers.get("content-type", ""),
            )
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=str(error),
            ) from error

        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                declared_size = int(content_length)
            except ValueError as error:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Content-Length must be a valid integer.",
                ) from error
            if declared_size > runtime_settings.max_upload_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="The uploaded file exceeds the configured size limit.",
                )

        chunks: list[bytes] = []
        total_size = 0
        async for chunk in request.stream():
            total_size += len(chunk)
            if total_size > runtime_settings.max_upload_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="The uploaded file exceeds the configured size limit.",
                )
            chunks.append(chunk)
        data = b"".join(chunks)
        if not data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The uploaded file must not be empty.",
            )
        if content_type == "application/pdf" and not data.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="The uploaded PDF file has an invalid header.",
            )
        if content_type == "text/plain" and b"\x00" in data:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Text uploads must contain UTF-8 text, not binary data.",
            )
        active_repository: SubmissionRepository | None = app.state.repository
        active_task_enqueuer: TaskEnqueuer | None = app.state.task_enqueuer
        if active_repository is None or active_task_enqueuer is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The submission service is not initialized.",
            )

        active_content_storage: ContentStorage | None = app.state.content_storage
        if active_content_storage is None:
            active_content_storage = ContentStorage(runtime_settings.content_bucket)
            app.state.content_storage = active_content_storage
        pending_document_id = str(uuid.uuid4())
        stored_upload = active_content_storage.put_upload(
            document_id=pending_document_id,
            file_name=safe_name,
            content_type=content_type,
            data=data,
        )
        try:
            submission = active_repository.submit_upload(
                upload=stored_upload,
                submitted_by=principal.email,
                request_id=str(uuid.uuid4()),
            )
        except Exception as error:
            try:
                active_content_storage.delete_text(
                    bucket_name=stored_upload.bucket,
                    object_name=stored_upload.object_name,
                    generation=stored_upload.generation,
                )
            except Exception as cleanup_error:
                logger.exception(
                    "Could not clean up an unregistered upload object %s",
                    stored_upload.object_name,
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="The upload was stored but could not be registered or cleaned up.",
                ) from cleanup_error
            logger.exception("Could not register uploaded report")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The uploaded report could not be registered.",
            ) from error

        if submission.duplicate:
            active_content_storage.delete_text(
                bucket_name=stored_upload.bucket,
                object_name=stored_upload.object_name,
                generation=stored_upload.generation,
            )
            return {
                "document_id": submission.document_id,
                "processing_status": submission.processing_status,
                "duplicate": True,
                "task_name": None,
            }
        try:
            task_name = active_task_enqueuer.enqueue(submission.document_id)
        except Exception as error:
            active_repository.mark_enqueue_failure(submission.document_id)
            logger.exception(
                "Could not schedule processing for uploaded document %s",
                submission.document_id,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "The report was recorded, but processing could not be scheduled. "
                    "Its status is failed and may be retried."
                ),
            ) from error
        return {
            "document_id": submission.document_id,
            "processing_status": submission.processing_status,
            "duplicate": False,
            "task_name": task_name,
        }

    @app.post("/api/v1/reports/feeds", status_code=status.HTTP_202_ACCEPTED)
    def submit_feed(
        body: FeedSubmission,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        if not body.authorized:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Confirm that you are authorized to ingest this feed.",
            )
        active_repository: SubmissionRepository | None = app.state.repository
        active_task_enqueuer: TaskEnqueuer | None = app.state.task_enqueuer
        if active_repository is None or active_task_enqueuer is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The submission service is not initialized.",
            )
        try:
            items = fetch_public_feed(body.feed_url)
        except RetryableSourceError as error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(error),
            ) from error
        except PublicSourceError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error),
            ) from error

        active_content_storage: ContentStorage | None = app.state.content_storage
        if active_content_storage is None:
            active_content_storage = ContentStorage(runtime_settings.content_bucket)
            app.state.content_storage = active_content_storage

        results: list[dict[str, object]] = []
        counts = {"ingested": 0, "duplicates": 0, "failed": 0}
        for item in items[:MAX_FEED_ITEMS]:
            text = f"{item.title}\n{item.link}\n\n{item.text}".strip()
            data = text.encode("utf-8")
            if not data or b"\x00" in data:
                counts["failed"] += 1
                results.append({"link": item.link, "outcome": "failed"})
                continue
            digest = hashlib.sha256(item.link.encode("utf-8")).hexdigest()[:16]
            stored = None
            registered = False
            try:
                stored = active_content_storage.put_upload(
                    document_id=str(uuid.uuid4()),
                    file_name=f"feed-{digest}.txt",
                    content_type="text/plain",
                    data=data,
                )
                submission = active_repository.submit_upload(
                    upload=stored,
                    submitted_by=principal.email,
                    request_id=str(uuid.uuid4()),
                )
                if submission.duplicate:
                    active_content_storage.delete_text(
                        bucket_name=stored.bucket,
                        object_name=stored.object_name,
                        generation=stored.generation,
                    )
                    counts["duplicates"] += 1
                    results.append({"link": item.link, "outcome": "duplicate"})
                    continue
                registered = True
                try:
                    active_task_enqueuer.enqueue(submission.document_id)
                except Exception:
                    active_repository.mark_enqueue_failure(submission.document_id)
                    raise
                counts["ingested"] += 1
                results.append(
                    {
                        "link": item.link,
                        "outcome": "ingested",
                        "document_id": submission.document_id,
                    }
                )
            except Exception:
                logger.exception("Could not ingest feed item %s", item.link)
                if stored is not None and not registered:
                    try:
                        active_content_storage.delete_text(
                            bucket_name=stored.bucket,
                            object_name=stored.object_name,
                            generation=stored.generation,
                        )
                    except Exception:
                        logger.exception("Feed item cleanup failed")
                counts["failed"] += 1
                results.append({"link": item.link, "outcome": "failed"})
        return {
            **counts,
            "skipped": max(len(items) - MAX_FEED_ITEMS, 0),
            "items": results,
        }

    @app.get("/api/v1/reports/{document_id}")
    def get_report_status(
        document_id: str,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        del principal
        try:
            parsed_id = str(uuid.UUID(document_id))
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="document_id must be a UUID.",
            ) from error
        active_repository: SubmissionRepository | None = app.state.repository
        if active_repository is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The submission service is not initialized.",
            )
        result = active_repository.get_submission_status(parsed_id)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The report was not found.",
            )
        return result

    @app.get("/api/v1/reports")
    def list_reports(
        processing_status: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        del principal
        active_repository: AnalystRepository | None = app.state.repository
        if active_repository is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The report service is not initialized.",
            )
        if processing_status not in {
            None,
            "queued",
            "processing",
            "indexed",
            "review_required",
            "deleting",
            "failed",
            "duplicate",
        }:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="processing_status is not supported.",
            )
        return {
            "items": active_repository.list_submissions(
                processing_status=processing_status,
                limit=limit,
                offset=offset,
            ),
            "limit": limit,
            "offset": offset,
        }

    @app.get("/api/v1/reports/{document_id}/detail")
    def get_report_detail(
        document_id: str,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        del principal
        try:
            parsed_id = str(uuid.UUID(document_id))
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="document_id must be a UUID.",
            ) from error
        active_repository: AnalystRepository | None = app.state.repository
        if active_repository is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The report service is not initialized.",
            )
        result = active_repository.get_report_detail(parsed_id)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The report was not found.",
            )
        return result

    @app.get("/api/v1/signals")
    def list_signals(
        player: str | None = Query(default=None, max_length=160),
        team: str | None = Query(default=None, max_length=120),
        game_id: str | None = Query(default=None, max_length=64),
        start_date: date | None = None,
        end_date: date | None = None,
        signal_status: str | None = Query(default=None, alias="status"),
        review_status: Literal["all", "pending", "approved", "rejected"] = "all",
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        del principal
        if start_date and end_date and start_date > end_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="start_date must be on or before end_date.",
            )
        if signal_status not in {
            None,
            "out",
            "doubtful",
            "questionable",
            "probable",
            "available",
            "unknown",
        }:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="status is not supported.",
            )
        active_repository: AnalystRepository | None = app.state.repository
        if active_repository is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The signal service is not initialized.",
            )
        return {
            "items": active_repository.list_injury_signals(
                player=player,
                team=team,
                game_id=game_id,
                start_date=start_date.isoformat() if start_date else None,
                end_date=end_date.isoformat() if end_date else None,
                status=signal_status,
                review_status=review_status,
                limit=limit,
                offset=offset,
            ),
            "limit": limit,
            "offset": offset,
        }

    @app.post("/api/v1/signals/{signal_id}/review")
    def review_signal(
        signal_id: str,
        payload: SignalReviewRequest,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        try:
            parsed_id = str(uuid.UUID(signal_id))
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="signal_id must be a UUID.",
            ) from error
        active_repository: AnalystRepository | None = app.state.repository
        if active_repository is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The signal service is not initialized.",
            )
        try:
            return active_repository.review_injury_signal(
                signal_id=parsed_id,
                review_status=payload.review_status,
                actor_subject=principal.subject,
                request_id=str(uuid.uuid4()),
            )
        except SignalReviewNotFoundError as error:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The signal was not found.",
            ) from error

    @app.post("/api/v1/questions")
    def ask_question(
        payload: QuestionRequest,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        del principal
        active_qa_service: QuestionAnsweringService | None = app.state.qa_service
        if active_qa_service is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The evidence question-answering service is not initialized.",
            )
        try:
            return active_qa_service.answer(payload.question)
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error),
            ) from error
        except Exception as error:
            logger.exception("Evidence question-answering failed")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The evidence question could not be answered right now.",
            ) from error

    @app.post("/api/v1/source-evaluations", status_code=status.HTTP_201_CREATED)
    def evaluate_source(
        payload: SourceEvaluationRequest,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        active_evaluator: SourceEvaluationService | None = app.state.source_evaluator
        if active_evaluator is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The source-evaluation service is not initialized.",
            )
        try:
            return active_evaluator.evaluate(
                provider_name=payload.provider_name,
                documentation_urls=payload.documentation_urls,
                use_case=payload.use_case,
                submitted_by=principal.email,
            )
        except PublicSourceError as error:
            status_code = (
                status.HTTP_503_SERVICE_UNAVAILABLE
                if isinstance(error, RetryableSourceError)
                else status.HTTP_422_UNPROCESSABLE_CONTENT
            )
            raise HTTPException(status_code=status_code, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error),
            ) from error
        except Exception as error:
            logger.exception("Source evaluation failed")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The source evaluation could not be completed right now.",
            ) from error

    @app.get("/api/v1/source-evaluations")
    def list_source_evaluations(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        del principal
        active_repository: AnalystRepository | None = app.state.repository
        if active_repository is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The source-evaluation service is not initialized.",
            )
        return {
            "items": active_repository.list_source_evaluations(
                limit=limit,
                offset=offset,
            ),
            "limit": limit,
            "offset": offset,
        }

    @app.get("/api/v1/source-evaluations/{evaluation_id}")
    def get_source_evaluation(
        evaluation_id: str,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        del principal
        try:
            parsed_id = str(uuid.UUID(evaluation_id))
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="evaluation_id must be a UUID.",
            ) from error
        active_repository: AnalystRepository | None = app.state.repository
        if active_repository is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The source-evaluation service is not initialized.",
            )
        result = active_repository.get_source_evaluation(parsed_id)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The source evaluation was not found.",
            )
        return result

    @app.post("/api/v1/source-evaluations/{evaluation_id}/decision")
    def decide_source_evaluation(
        evaluation_id: str,
        payload: SourceDecisionRequest,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        try:
            parsed_id = str(uuid.UUID(evaluation_id))
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="evaluation_id must be a UUID.",
            ) from error
        active_repository: AnalystRepository | None = app.state.repository
        if active_repository is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The source-evaluation service is not initialized.",
            )
        if len(payload.rationale) > 2000:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="rationale must not exceed 2000 characters.",
            )
        updated = active_repository.decide_source_evaluation(
            evaluation_id=parsed_id,
            decision=payload.decision,
            actor_subject=principal.subject,
            rationale=payload.rationale.strip(),
        )
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The source evaluation was not found.",
            )
        return {
            "evaluation_id": parsed_id,
            "human_decision": payload.decision,
            "human_decision_by": principal.subject,
            "human_decision_rationale": payload.rationale.strip(),
        }

    @app.post("/api/v1/reports/{document_id}/retry", status_code=status.HTTP_202_ACCEPTED)
    def retry_report(
        document_id: str,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, object]:
        del principal
        try:
            parsed_id = str(uuid.UUID(document_id))
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="document_id must be a UUID.",
            ) from error
        active_repository: SubmissionRepository | None = app.state.repository
        active_task_enqueuer: TaskEnqueuer | None = app.state.task_enqueuer
        if active_repository is None or active_task_enqueuer is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The submission service is not initialized.",
            )
        try:
            was_reset = active_repository.reset_failed_submission(parsed_id)
        except RetryNotAllowedError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(error),
            ) from error
        if not was_reset:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The failed report was not found.",
            )
        try:
            task_name = active_task_enqueuer.enqueue(parsed_id)
        except Exception as error:
            active_repository.mark_enqueue_failure(parsed_id)
            logger.exception("Could not reschedule report processing for %s", parsed_id)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The report retry was recorded but could not be scheduled.",
            ) from error
        return {
            "document_id": parsed_id,
            "processing_status": "queued",
            "task_name": task_name,
        }

    @app.post("/tasks/process")
    def process_task(
        payload: ProcessingRequest,
        principal: Principal = Depends(require_task_invoker),
        retry_count: int = Header(default=0, alias="X-CloudTasks-TaskRetryCount"),
    ) -> dict[str, object]:
        del principal
        try:
            max_attempts = max(1, int(os.environ.get("TASK_MAX_ATTEMPTS", "5")))
        except ValueError:
            max_attempts = 5
        final_attempt = retry_count >= max_attempts - 1
        active_processor: DocumentProcessor | None = app.state.processor
        if active_processor is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The report-processing worker is not initialized.",
            )
        try:
            result = active_processor.process(
                payload.document_id, final_attempt=final_attempt
            )
        except RetryableProcessingError as error:
            logger.exception(
                "Transient report processing failure for %s",
                payload.document_id,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Processing failed temporarily; Cloud Tasks will retry.",
            ) from error
        except TerminalProcessingError as error:
            logger.warning(
                "Terminal report processing failure for %s: %s",
                payload.document_id,
                error,
            )
            return {
                "document_id": payload.document_id,
                "processing_status": "failed",
            }
        if result is None:
            return {
                "document_id": payload.document_id,
                "processing_status": "not_claimed",
            }
        return {
            "document_id": result.document_id,
            "processing_status": result.processing_status,
            "signal_count": result.signal_count,
        }

    @app.delete("/api/v1/reports/{document_id}")
    def delete_report(
        document_id: str,
        principal: Principal = Depends(require_team_member),
    ) -> dict[str, str]:
        try:
            parsed_id = str(uuid.UUID(document_id))
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="document_id must be a UUID.",
            ) from error
        active_deletion_service: DeletionService | None = app.state.deletion_service
        if active_deletion_service is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The report-deletion service is not initialized.",
            )
        try:
            active_deletion_service.delete(
                document_id=parsed_id,
                actor_subject=principal.subject,
                request_id=str(uuid.uuid4()),
            )
        except ReportNotFound as error:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The report was not found.",
            ) from error
        except DeletionConflict as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(error),
            ) from error
        except DeletionFailure as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(error),
            ) from error
        return {"document_id": parsed_id, "processing_status": "deleted"}

    return app


def _rag_scope(corpus_name: str) -> tuple[str, str]:
    """Return (project, location) from a corpus resource name.

    The numeric project number avoids a Resource Manager lookup in the SDK.
    """
    parts = corpus_name.split("/")
    if len(parts) < 6 or parts[0] != "projects" or parts[2] != "locations":
        raise ValueError(f"Invalid RAG corpus resource name: {corpus_name}")
    return parts[1], parts[3]
