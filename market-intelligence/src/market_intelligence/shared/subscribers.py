"""Shared Google subscriber identity, authorization and account storage."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from market_intelligence.shared.auth import Principal
from market_intelligence.shared.database import Database

logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


class SubscriberStore(Protocol):
    def signup(self, principal: Principal) -> dict | None: ...
    def login(self, principal: Principal) -> dict | None: ...


class SubscriberRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def login(self, principal: Principal) -> dict | None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """SELECT a.subscriber_id, a.created_at
                       FROM market_intel.subscriber_accounts a
                       JOIN market_intel.subscriber_invitations i ON i.email = a.invitation_email
                       WHERE a.google_subject = %s AND i.active IS TRUE""",
                    (principal.subject,),
                )
                row = cursor.fetchone()
                return {"subscriber_id": str(row[0]), "created_at": row[1]} if row else None
            finally:
                connection.rollback()
                cursor.close()

    def signup(self, principal: Principal) -> dict | None:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """SELECT email FROM market_intel.subscriber_invitations
                       WHERE email = %s AND active IS TRUE""",
                    (principal.email,),
                )
                if cursor.fetchone() is None:
                    return None
                cursor.execute(
                    """INSERT INTO market_intel.subscriber_accounts
                       (subscriber_id, google_subject, invitation_email)
                       VALUES (%s, %s, %s)
                       ON CONFLICT DO NOTHING""",
                    (str(uuid4()), principal.subject, principal.email),
                )
                cursor.execute(
                    """SELECT a.subscriber_id, a.created_at
                       FROM market_intel.subscriber_accounts a
                       JOIN market_intel.subscriber_invitations i ON i.email = a.invitation_email
                       WHERE a.google_subject = %s AND i.active IS TRUE""",
                    (principal.subject,),
                )
                row = cursor.fetchone()
                connection.commit()
                return {"subscriber_id": str(row[0]), "created_at": row[1]} if row else None
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()


@dataclass(frozen=True, slots=True)
class SubscriberPrincipal(Principal):
    expires_at: int


async def verified_google_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> SubscriberPrincipal:
    if credentials is None:
        raise HTTPException(401, "A Google ID token is required.", headers={"WWW-Authenticate": "Bearer"})
    settings = request.app.state.settings
    if not settings.oauth_client_id:
        raise HTTPException(503, "Google sign-in is not configured.")
    try:
        claims = request.app.state.token_verifier(credentials.credentials, settings.oauth_client_id)
    except ValueError as error:
        raise HTTPException(401, "The Google ID token is invalid or expired.") from error
    email, subject, expires = claims.get("email"), claims.get("sub"), claims.get("exp")
    if (
        not isinstance(email, str) or not email.strip()
        or not isinstance(subject, str) or not subject.strip()
        or claims.get("email_verified") is not True
        or isinstance(expires, bool) or not isinstance(expires, int) or expires <= time.time()
    ):
        raise HTTPException(401, "The token does not contain a verified Google account.")
    return SubscriberPrincipal(subject=subject, email=email.strip().lower(), expires_at=expires)


def require_subscriber(
    request: Request,
    principal: SubscriberPrincipal = Depends(verified_google_user),
) -> Principal:
    try:
        account = request.app.state.subscriber_store().login(principal)
    except Exception:
        logger.warning("Subscriber authorization lookup failed")
        raise HTTPException(503, "Subscriber accounts are temporarily unavailable.") from None
    if account is None:
        raise HTTPException(403, "Subscriber access is not approved or the account is unavailable.")
    # A separate stable namespace keeps subscriber plans distinct from staff email-owned plans.
    return Principal(subject=principal.subject, email=f"subscriber:{account['subscriber_id']}")

