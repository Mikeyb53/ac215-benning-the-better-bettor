"""Gameplan preview and save HTTP routes."""

from __future__ import annotations

from functools import partial

from fastapi import APIRouter, Depends

from market_intelligence.domain.plans import PreviewRequest, SaveRequest, run_operation
from market_intelligence.shared.auth import Principal, require_team_member


def install_routes(
    app, store, *, prefix="/api/v1/gameplan", authorize=require_team_member
):
    router = APIRouter()
    call = partial(run_operation, store)

    @router.post(f"{prefix}/preview")
    def preview(body: PreviewRequest, principal: Principal = Depends(authorize)):
        return call(lambda s: s.preview(body, principal.email))

    @router.post(f"{prefix}/plans", status_code=201)
    def save(body: SaveRequest, principal: Principal = Depends(authorize)):
        return call(lambda s: s.save(body, principal.email))

    app.include_router(router)
