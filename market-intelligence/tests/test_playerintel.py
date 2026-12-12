from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call

from fastapi.testclient import TestClient
import pytest

from market_intelligence.api import create_app
from market_intelligence.services.playerintel.policy import FEED_URL, MAX_ITEMS, source_url, warnings_for
from market_intelligence.services.playerintel.ingestion import ingest_feed, ingestion_lock, main
from market_intelligence.shared.public_sources import FeedItem, PublicSourceError
from test_api import make_settings
from test_injury_extraction import REPORT, sample_signal


def model(signals=None):
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text=json.dumps({"signals": [sample_signal()] if signals is None else signals}),
    )
    return client


def feed():
    return [FeedItem("https://collegefootballnews.com/injury", "Injury report", REPORT)]


def repository():
    store = Mock()
    store.claim.return_value = ("article", "token")
    return store


def test_ingestion_approves_grounded_claims_including_low_confidence_without_core_pipeline():
    store = repository()
    client = model([sample_signal(confidence="low")])
    fetch = Mock(return_value=feed())
    result = ingest_feed(store, client=client, model_name="test", fetcher=fetch)
    assert result == {"seen": 1, "processed": 1, "skipped": 0, "failed": 0, "signals": 1}
    fetch.assert_called_once_with(FEED_URL)
    signal = store.complete.call_args.args[2][0]
    assert signal.confidence.value == "low"
    assert signal.evidence_quote in REPORT
    store.fail.assert_not_called()


def test_unchanged_or_claimed_article_does_not_call_model():
    store = repository()
    store.claim.return_value = None
    client = model()
    result = ingest_feed(store, client=client, model_name="test", fetcher=lambda _: feed())
    assert result["skipped"] == 1
    client.models.generate_content.assert_not_called()
    store.complete.assert_not_called()


@pytest.mark.parametrize("link", [
    "https://evil.example/collegefootballnews.com/story", "http://collegefootballnews.com/story",
    "https://collegefootballnews.com.evil.example/story", "https://localhost/",
    "https://collegefootballnews.com/story?api_key=secret",
])
def test_ingestion_rejects_unsafe_or_off_source_links(link):
    store, client = repository(), model()
    result = ingest_feed(store, client=client, model_name="test", fetcher=lambda _: [
        FeedItem(link, "Offsite", REPORT),
    ])
    assert result["failed"] == 1
    store.claim.assert_not_called()
    client.models.generate_content.assert_not_called()


def test_feed_failure_and_oversize_are_explicit_and_never_partially_consume():
    store = repository()
    with pytest.raises(PublicSourceError, match="100 entries"):
        ingest_feed(store, client=model(), model_name="test", fetcher=lambda _: feed() * (MAX_ITEMS + 1))
    store.claim.assert_not_called()

    def broken(_):
        raise PublicSourceError("Feed unavailable")

    with pytest.raises(PublicSourceError, match="Feed unavailable"):
        ingest_feed(store, client=model(), model_name="test", fetcher=broken)
    with pytest.raises(RuntimeError, match="GEMINI_MODEL"):
        ingest_feed(store, client=model(), model_name="", fetcher=lambda _: feed())


@pytest.mark.parametrize("response", [
    [sample_signal(evidence_quote="fabricated quote")],
    [sample_signal(status_normalized="invented")],
    [sample_signal(game_link_status="matched")],
])
def test_invalid_extraction_is_recorded_not_autoapproved(response):
    store = repository()
    result = ingest_feed(store, client=model(response), model_name="test", fetcher=lambda _: feed())
    assert result["failed"] == 1
    store.fail.assert_called_once_with("article", "token", "extraction_failed")
    store.complete.assert_not_called()


def test_processing_errors_do_not_hide_partial_failure_and_remaining_items_continue(caplog):
    store = repository()
    client = model()
    client.models.generate_content.side_effect = [
        RuntimeError("PRIVATE model response or token"), SimpleNamespace(text='{"signals": []}'),
    ]
    result = ingest_feed(store, client=client, model_name="test", fetcher=lambda _: feed() * 2)
    assert result["failed"] == 1 and result["processed"] == 1 and result["signals"] == 0
    assert "PRIVATE" not in caplog.text
    store.fail.assert_called_once_with("article", "token", "processing_failed")


def test_source_normalization_and_warning_labels():
    assert source_url("https://www.collegefootballnews.com/a?utm_source=x") == "https://www.collegefootballnews.com/a"
    warnings = warnings_for({
        "confidence": "low", "claim_state": "unclear", "game_link_status": "unresolved",
        "conflict": True, "observed_at": datetime.now(timezone.utc) - timedelta(days=8),
    })
    assert set(warnings) == {
        "automatically_approved", "publication_time_unverified", "low_confidence",
        "unconfirmed_report", "unresolved_game", "conflicting_reports", "stale_report",
    }


def test_playerintel_is_public_bounded_and_isolated_from_other_workloads():
    store = Mock()
    store.list_injuries.return_value = [{"player_name": "A"}, {"player_name": "B"}]
    settings = replace(make_settings(), oauth_client_id="", team_allowlist=frozenset(),
                       playerintel_frontend_url="http://localhost:3000/playerintel")
    with TestClient(create_app(
        service="playerintel", settings=settings, playerintel_repository=store,
    )) as client:
        page = client.get("/playerintel", follow_redirects=False)
        assert page.status_code == 307
        assert page.headers["location"] == "http://localhost:3000/playerintel"
        response = client.get("/api/v1/playerintel/injuries?player=Alex&team=Harvard&status=out&limit=1&offset=2")
        assert response.status_code == 200
        assert response.headers["x-mi-service"] == "playerintel"
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["items"] == [{"player_name": "A"}]
        assert response.json()["has_more"] is True
        assert response.json()["source"] == FEED_URL
        store.list_injuries.assert_called_once_with(player="Alex", team="Harvard", status="out", limit=2, offset=2)
        for query in ("limit=101", "offset=10001", "status=invalid", "player=", "limit=0"):
            assert client.get("/api/v1/playerintel/injuries?" + query).status_code == 422
        for path in ("/tasks/process", "/tasks/game-replay/tick", "/api/v1/reports/feeds"):
            assert client.post(path, json={}).status_code == 404
        assert client.get("/api/v1/subscribers/me").status_code == 404
        assert client.app.state.processor is client.app.state.task_enqueuer is None


@pytest.mark.parametrize("target", [None, "/playerintel", "javascript:alert(1)", "https://user:password@example.com/playerintel", "http://[invalid"])
def test_legacy_page_requires_an_explicit_frontend_location(target, caplog):
    settings = replace(make_settings(), playerintel_frontend_url=target)
    with TestClient(create_app(service="playerintel", settings=settings, playerintel_repository=Mock())) as client:
        response = client.get("/playerintel", follow_redirects=False)
    assert response.status_code == 503
    assert "PLAYERINTEL_FRONTEND_URL" in response.json()["detail"]
    assert "frontend redirect" in caplog.text

def test_public_listing_database_error_is_explicit_sanitized_and_not_empty_success():
    store = Mock()
    store.list_injuries.side_effect = RuntimeError("PRIVATE DSN")
    with TestClient(create_app(
        service="playerintel", settings=make_settings(), playerintel_repository=store,
    )) as client:
        response = client.get("/api/v1/playerintel/injuries")
        assert response.status_code == 503
        assert "PRIVATE" not in response.text


def test_public_service_startup_does_not_create_ai_clients_or_require_oauth(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Public reader must not initialize cloud processing clients")

    for name in ("create_gemini_client", "CloudTaskQueue", "RagEngine", "ContentStorage"):
        monkeypatch.setattr("market_intelligence.api." + name, forbidden)
    with TestClient(create_app(
        service="playerintel", settings=replace(make_settings(), oauth_client_id=""),
    )) as client:
        assert client.get("/health").status_code == 200


def test_cli_permission_confirmation_precedes_any_cloud_call(monkeypatch):
    monkeypatch.setattr("sys.argv", ["playerintel", "ingest"])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2


@pytest.mark.parametrize("fail_inside", [False, True])
def test_ingestion_lock_releases_on_success_or_error(fail_inside):
    database = MagicMock()
    connection = database.connection.return_value.__enter__.return_value
    cursor = connection.cursor.return_value
    cursor.fetchone.return_value = (True,)
    try:
        with ingestion_lock(database):
            if fail_inside:
                raise ValueError("processing failed")
    except ValueError:
        assert fail_inside
    assert cursor.execute.call_args_list == [
        call("SELECT pg_try_advisory_lock(215013)"),
        call("SELECT pg_advisory_unlock(215013)"),
    ]
    assert connection.rollback.call_count == 2
    database.connection.return_value.__exit__.assert_called_once()


def test_ingestion_lock_rejects_overlap_without_unlocking():
    database = MagicMock()
    connection = database.connection.return_value.__enter__.return_value
    cursor = connection.cursor.return_value
    cursor.fetchone.return_value = (False,)
    with pytest.raises(RuntimeError, match="already running"):
        with ingestion_lock(database):
            pytest.fail("overlapping ingestion must not start")
    cursor.execute.assert_called_once_with("SELECT pg_try_advisory_lock(215013)")
    database.connection.return_value.__exit__.assert_called_once()
