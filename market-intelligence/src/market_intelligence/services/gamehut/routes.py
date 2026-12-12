"""Gamehut saved-plan history, detail and results HTTP routes."""

from __future__ import annotations

from datetime import datetime
from functools import partial
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from market_intelligence.domain.plans import run_operation
from market_intelligence.shared.auth import Principal, require_team_member


def install_routes(
    app, store, *, prefix="/api/v1/gameplan", authorize=require_team_member
):
    router = APIRouter()
    call = partial(run_operation, store)

    @router.get(f"{prefix}/plans")
    def plans(
        limit: int = Query(25, ge=1, le=100),
        offset: int = Query(0, ge=0),
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        name: str | None = Query(None, max_length=120),
        team: str | None = Query(None, max_length=100),
        principal: Principal = Depends(authorize),
    ):
        for value in (created_from, created_to):
            if value is not None and value.utcoffset() is None:
                raise HTTPException(422, "Created timestamps require a timezone.")
        if created_from and created_to and created_from > created_to:
            raise HTTPException(422, "created_from must precede created_to.")
        return call(
            lambda s: s.plans(
                principal.email,
                limit,
                offset,
                created_from=created_from,
                created_to=created_to,
                name=name,
                team=team.strip() if team else None,
            )
        )

    @router.get(f"{prefix}/plans/{{plan_id}}")
    def detail(plan_id: UUID, principal: Principal = Depends(authorize)):
        return call(lambda s: s.detail(plan_id, principal.email))

    @router.get(f"{prefix}/plans/{{plan_id}}/results")
    def results(plan_id: UUID, principal: Principal = Depends(authorize)):
        return call(lambda s: s.detail(plan_id, principal.email, results=True))

    app.include_router(router)
