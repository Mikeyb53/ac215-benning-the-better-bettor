"""Authenticated API for submitting public injury and availability reports."""

from __future__ import annotations

import hashlib
import logging
import os
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi import Path as PathParam
from fastapi.responses import FileResponse

from market_intelligence.domain.game_replay import (
    GameReplayRepository,
    capture_tick,
)
from market_intelligence.services.core.content_storage import ContentStorage
from market_intelligence.services.core.contracts import (
    MAX_FEED_ITEMS,
    AnalystRepository,
    DocumentProcessor,
    FeedSubmission,
    GameReplayRunRequest,
    GameReplayTickRequest,
    ProcessingRequest,
    QuestionRequest,
    SignalReviewRequest,
    SourceDecisionRequest,
    SourceEvaluationRequest,
    SubmissionRepository,
    TaskEnqueuer,
    URLSubmission,
)
from market_intelligence.services.core.deletion import (
    DeletionConflict,
    DeletionFailure,
    DeletionService,
    ReportNotFound,
)
from market_intelligence.services.core.pipeline_observability import (
    PipelineObservabilityRepository,
    PipelineRepository,
    PipelineRunResponse,
    PipelineRunsResponse,
    PipelineSummaryResponse,
)
from market_intelligence.services.core.processor import (
    RetryableProcessingError,
    TerminalProcessingError,
)
from market_intelligence.services.core.qa import QuestionAnsweringService
from market_intelligence.services.core.repository import (
    RetryNotAllowedError,
    SignalReviewNotFoundError,
)
from market_intelligence.services.core.source_evaluation import SourceEvaluationService
from market_intelligence.services.core.upload_parser import (
    normalize_upload_name,
    validate_upload_type,
)
from market_intelligence.shared.auth import (
    Principal,
    require_task_invoker,
    require_team_member,
)
from market_intelligence.shared.database import Database
from market_intelligence.shared.public_sources import (
    PublicSourceError,
    RetryableSourceError,
    canonicalize_public_url,
    fetch_public_feed,
)

logger = logging.getLogger(__name__)


def install_routes(app, *, settings, gameday_store):
    runtime_settings = settings
    core = APIRouter()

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
                status_code=503,
                detail="Pipeline monitoring is temporarily unavailable.",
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

    @core.get("/api/v1/gamereplay/games")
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
            raise HTTPException(
                status_code=422, detail="start_date must not follow end_date."
            )

        def list_games(store):
            items = store.game_list(
                start_date=start_date,
                end_date=end_date,
                team=team,
                bookmaker=bookmaker,
                market=market,
                limit=limit + 1,
                offset=offset,
            )
            return {"items": items[:limit], "has_more": len(items) > limit}

        return replay_read(
            lambda store: {
                **list_games(store),
                "limit": limit,
                "offset": offset,
            }
        )

    @core.get("/api/v1/gamereplay/games/{game_id}")
    def game_replay_game(
        game_id: str,
        principal: Principal = Depends(require_team_member),
    ):
        del principal
        if not 1 <= len(game_id) <= 64:
            raise HTTPException(
                status_code=422, detail="game_id must contain 1 to 64 characters."
            )
        result = replay_read(lambda store: store.game_detail(game_id))
        if result is None:
            raise HTTPException(status_code=404, detail="Game replay game not found.")
        return result

    @core.get("/api/v1/gamereplay/runs")
    def game_replay_runs(
        limit: int = Query(default=25, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=10000),
        status_filter: Literal["queued", "running", "completed", "failed"]
        | None = Query(default=None, alias="status"),
        principal: Principal = Depends(require_team_member),
    ):
        del principal

        def list_runs(store):
            items = store.list_runs(
                limit=limit + 1, offset=offset, status=status_filter
            )
            return {"items": items[:limit], "has_more": len(items) > limit}

        return replay_read(
            lambda store: {
                **list_runs(store),
                "limit": limit,
                "offset": offset,
            }
        )

    @core.get("/api/v1/gamereplay/runs/{run_id}")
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

    @core.get(
        "/api/v1/gamereplay/runs/{run_id}/training-snapshots/{training_snapshot_id}"
    )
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
            raise HTTPException(
                status_code=404, detail="Game replay training snapshot not found."
            )
        return result

    @core.post(
        "/api/v1/gamereplay/runs/{run_id}/retry", status_code=status.HTTP_202_ACCEPTED
    )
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

    @core.post("/api/v1/gamereplay/runs", status_code=status.HTTP_202_ACCEPTED)
    def create_game_replay_run(
        payload: GameReplayRunRequest,
        principal: Principal = Depends(require_team_member),
    ):
        if (
            payload.start_date
            and payload.end_date
            and payload.start_date > payload.end_date
        ):
            raise HTTPException(
                status_code=422, detail="start_date must not follow end_date."
            )
        if payload.game_id is not None:
            game = replay_read(lambda store: store.game_detail(payload.game_id))
            if game is None:
                raise HTTPException(
                    status_code=404, detail="Game replay game not found."
                )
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
        return {
            "run_id": run_id,
            "status": "queued",
            "mode": "recorded_then_reconstructed",
        }

    @core.post("/tasks/game-replay/tick")
    def game_replay_tick(
        payload: GameReplayTickRequest = GameReplayTickRequest(),  # noqa: B008 - preserve FastAPI's request default
        principal: Principal = Depends(require_task_invoker),
    ):
        del principal
        capture_limit = (
            payload.capture_limit or runtime_settings.game_replay_capture_limit
        )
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
            claimed_count = store.run_worker(
                max_runs=runtime_settings.game_replay_worker_runs
            )
            return {
                "captured_games": len(captured),
                "queued_runs_processed": claimed_count,
            }
        except Exception:
            logger.warning("Game replay scheduled tick failed")
            raise HTTPException(
                status_code=503,
                detail="Game replay tick failed; eligible captures and queued jobs remain retriable.",
            ) from None

    @core.get("/api/v1/pipelines/summary", response_model=PipelineSummaryResponse)
    def pipeline_summary(
        principal: Principal = Depends(require_team_member),
    ):
        return pipeline_read(
            lambda store: PipelineSummaryResponse.model_validate(store.summary())
        )

    @core.get("/api/v1/pipelines/runs", response_model=PipelineRunsResponse)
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
            raise HTTPException(
                status_code=422, detail="start_date must not follow end_date."
            )
        if end_date == date.max:
            raise HTTPException(status_code=422, detail="end_date is out of range.")
        return pipeline_read(
            lambda store: PipelineRunsResponse.model_validate(
                store.list_runs(
                    pipeline=pipeline,
                    status=status,
                    start_date=start_date,
                    end_date=end_date,
                    limit=limit,
                    offset=offset,
                )
            )
        )

    @core.get("/api/v1/pipelines/runs/{run_id}", response_model=PipelineRunResponse)
    def pipeline_run(
        run_id: uuid.UUID,
        principal: Principal = Depends(require_team_member),
    ):
        def read_run(store: PipelineRepository):
            value = store.get_run(str(run_id))
            return (
                PipelineRunResponse.model_validate(value) if value is not None else None
            )

        result = pipeline_read(read_run)
        if result is None:
            raise HTTPException(status_code=404, detail="Pipeline run not found.")
        return result

    @core.get("/", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(
            Path(__file__).parent / "static" / "index.html",
            media_type="text/html",
        )

    @core.post("/api/v1/reports/urls", status_code=status.HTTP_202_ACCEPTED)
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

    @core.post(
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
                detail=str(error)
                if isinstance(error, PublicSourceError)
                else "document_id must be a UUID.",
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

    @core.post("/api/v1/reports/uploads", status_code=status.HTTP_202_ACCEPTED)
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

    @core.post("/api/v1/reports/feeds", status_code=status.HTTP_202_ACCEPTED)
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

    @core.get("/api/v1/reports/{document_id}")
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

    @core.get("/api/v1/reports")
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

    @core.get("/api/v1/reports/{document_id}/detail")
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

    @core.get("/api/v1/signals")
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

    @core.post("/api/v1/signals/{signal_id}/review")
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

    @core.post("/api/v1/questions")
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

    @core.post("/api/v1/source-evaluations", status_code=status.HTTP_201_CREATED)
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

    @core.get("/api/v1/source-evaluations")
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

    @core.get("/api/v1/source-evaluations/{evaluation_id}")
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

    @core.post("/api/v1/source-evaluations/{evaluation_id}/decision")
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

    @core.post(
        "/api/v1/reports/{document_id}/retry", status_code=status.HTTP_202_ACCEPTED
    )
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

    @core.post("/tasks/process")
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

    @core.delete("/api/v1/reports/{document_id}")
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

    app.include_router(core)
