"""Container smoke fixtures; never packaged in or enabled by the production app."""

import os
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID

from market_intelligence.api import create_app
from market_intelligence.shared.config import Settings


class Accounts:
    def login(self, principal):
        if principal.subject != "subscriber":
            return None
        return {"subscriber_id": "smoke-subscriber", "session_expires_at": int(time.time()) + 3600}


class Games:
    def list_upcoming(self, **kwargs):
        return [{
            "game_id": "fixture-game", "home_team": "Fixture Team", "away_team": "Other Team",
            "commence_time": datetime.now(timezone.utc) + timedelta(days=1), "game_status": "scheduled",
        }]


class Chat:
    def answer_game(self, game, question, history):
        return {
            "answer": "Fixture Player is reported questionable [1].",
            "insufficient_evidence": False,
            "notice": "Synthetic source claim, not verified medical facts.",
            "citations": [{
                "document_id": "fixture-injury", "player_name": "Fixture Player",
                "team_name": "Fixture Team", "title": "Synthetic injury report",
                "source_url": "https://collegefootballnews.com/fixture",
                "supporting_excerpt": "Fixture Player is questionable",
                "warnings": ["automatically_approved", "low_confidence", "unresolved_game"],
            }],
        }

    def consume_budget(self, subscriber_key):
        return True


class Plans:
    def preview(self, body, creator):
        return {"preview_id": str(UUID(int=1)), "created_by": creator}

    def plans(self, creator, limit, offset, **kwargs):
        return {"items": [], "total": 0}


class Reports:
    def list_injury_signals(self, **kwargs):
        return []

class Players:
    def list_injuries(self, **kwargs):
        return [{
            "signal_id": "fixture-injury", "player_name": "Fixture Player",
            "team_name": "Fixture Team", "status_normalized": "questionable",
            "claim_state": "reported", "confidence": "low", "game_link_status": "unresolved",
            "affected_game_date": None, "evidence_quote": "Fixture Player is questionable",
            "observed_at": "2026-12-10T12:00:00Z", "approval": "automatic",
            "approval_policy": "cfb-feed-auto-v1", "conflict": False,
            "warnings": ["automatically_approved", "low_confidence", "unresolved_game"],
            "title": "Synthetic injury report", "source_url": "https://collegefootballnews.com/fixture",
        }]


def create_fixture_app():
    settings = Settings(
        project_id="fixture", region="", gemini_model="",
        rag_corpus_resource_name="", content_bucket="",
        team_allowlist=frozenset({"staff@example.com"}), oauth_client_id="fixture-client",
        cloud_sql_instance=None, database_name=None, database_user=None,
        database_url="postgresql://unused", tasks_location=None, tasks_queue=None,
        task_target_url=None, task_oidc_audience=None, task_service_account=None,
        playerintel_frontend_url="http://localhost:3000/playerintel",
    )

    def verify(token, audience):
        if token not in {"subscriber", "staff", "unapproved"} or audience != "fixture-client":
            raise ValueError("Invalid fixture token")
        return {
            "sub": token, "email": f"{token}@example.com", "email_verified": True,
            "exp": int(time.time()) + 3600,
        }

    return create_app(
        service=os.environ["MI_SERVICE"], settings=settings,
        repository=Reports(), task_enqueuer=object(),
        subscriber_repository=Accounts(), gameday_repository=Games(),
        gameplan_repository=Plans(), token_verifier=verify,
        playerintel_repository=Players(),
        askmike_service=Chat(), playerintel_rag_repository=Chat(),
    )
