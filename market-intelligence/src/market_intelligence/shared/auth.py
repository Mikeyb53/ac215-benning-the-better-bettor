"""Google ID-token verification and team allowlist enforcement."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token

from market_intelligence.shared.config import Settings

_bearer = HTTPBearer(auto_error=False)
TokenVerifier = Callable[[str, str], dict[str, Any]]


@dataclass(frozen=True, slots=True)
class Principal:
    subject: str
    email: str


def verify_google_id_token(token: str, audience: str) -> dict[str, Any]:
    return id_token.verify_oauth2_token(
        token,
        GoogleAuthRequest(),
        audience=audience,
    )


async def require_team_member(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    settings: Settings = request.app.state.settings
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A Google ID token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    verifier: TokenVerifier = request.app.state.token_verifier
    try:
        claims = verifier(credentials.credentials, settings.oauth_client_id)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The Google ID token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error

    email = claims.get("email")
    subject = claims.get("sub")
    if (
        not isinstance(email, str)
        or not isinstance(subject, str)
        or claims.get("email_verified") is not True
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The token does not contain a verified Google account.",
        )
    normalized_email = email.strip().lower()
    if normalized_email not in settings.team_allowlist:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This Google account is not on the project team allowlist.",
        )
    return Principal(subject=subject, email=normalized_email)


async def require_task_invoker(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    settings: Settings = request.app.state.settings
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A Cloud Tasks OIDC token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not settings.task_service_account or not settings.task_oidc_audience:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The Cloud Tasks identity is not configured.",
        )
    verifier: TokenVerifier = request.app.state.token_verifier
    try:
        claims = verifier(credentials.credentials, settings.task_oidc_audience)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The Cloud Tasks OIDC token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    email = claims.get("email")
    subject = claims.get("sub")
    if (
        not isinstance(email, str)
        or not isinstance(subject, str)
        or claims.get("email_verified") is not True
        or email.strip().lower() != settings.task_service_account.lower()
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The caller is not the configured Cloud Tasks service identity.",
        )
    return Principal(subject=subject, email=email.strip().lower())
