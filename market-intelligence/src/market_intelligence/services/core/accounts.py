"""Core-owned subscriber signup and account HTTP routes."""

import logging

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict

from market_intelligence.shared.subscribers import (
    SubscriberPrincipal,
    verified_google_user,
)

logger = logging.getLogger(__name__)


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paper_only_acknowledged: bool


def install_subscriber_routes(app: FastAPI, store) -> None:
    app.state.subscriber_store = store

    def run(operation):
        try:
            result = operation(store())
        except Exception:
            logger.warning("Subscriber account operation failed")
            raise HTTPException(
                503, "Subscriber accounts are temporarily unavailable."
            ) from None
        if result is None:
            raise HTTPException(
                403, "Subscriber access is not approved or the account is unavailable."
            )
        return result

    def display_name(principal: SubscriberPrincipal) -> str:
        name, separator, domain = principal.email.rpartition("@")
        if not separator or not name or not domain or "@" in name:
            raise HTTPException(401, "The token does not contain a valid Google account email.")
        return name

    @app.post("/api/v1/subscribers/signup")
    def signup(
        body: SignupRequest,
        principal: SubscriberPrincipal = Depends(verified_google_user),
    ):
        if not body.paper_only_acknowledged:
            raise HTTPException(422, "Paper-only acknowledgement is required.")
        name = display_name(principal)
        return {**run(lambda repository: repository.signup(principal)),
                "display_name": name, "session_expires_at": principal.expires_at}

    @app.get("/api/v1/subscribers/me")
    def me(principal: SubscriberPrincipal = Depends(verified_google_user)):
        name = display_name(principal)
        return {**run(lambda repository: repository.login(principal)),
                "display_name": name, "session_expires_at": principal.expires_at}
