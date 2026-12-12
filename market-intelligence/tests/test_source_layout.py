"""Verify container entrypoints and source ownership, not just runtime routing."""

import ast
from importlib import import_module, resources
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from market_intelligence.api import create_app
from test_api import make_settings


@pytest.mark.parametrize("service", ["core", "gametime", "gameplan", "gamehut", "playerintel"])
def test_container_entrypoints_select_their_own_profile(service, monkeypatch):
    monkeypatch.setenv("MI_SERVICE", "monolith")
    module = import_module(f"market_intelligence.services.{service}.main")
    assert module.app.state.service_profile.value == service
    expected = create_app(service=service, settings=make_settings())
    assert module.app.openapi() == expected.openapi()


@pytest.mark.parametrize("service,path,method", [
    ("core", "/api/v1/reports/urls", "POST"),
    ("core", "/api/v1/subscribers/me", "GET"),
    ("gametime", "/api/v1/subscribers/gameday/games", "GET"),
    ("gameplan", "/api/v1/subscribers/gameplan/preview", "POST"),
    ("gamehut", "/api/v1/subscribers/gameplan/plans/{plan_id}/results", "GET"),
    ("playerintel", "/api/v1/playerintel/injuries", "GET"),
])
def test_business_handlers_live_with_their_owning_container(service, path, method):
    app = create_app(service=service, settings=make_settings())

    @app.middleware("http")
    async def record_handler(request, call_next):
        response = await call_next(request)
        response.headers["X-Test-Handler"] = request.scope["endpoint"].__module__
        return response

    response = TestClient(app).request(
        method, path.replace("{plan_id}", "00000000-0000-0000-0000-000000000001"),
    )
    module = "accounts" if path == "/api/v1/subscribers/me" else "routes"
    assert response.headers["X-Test-Handler"] == f"market_intelligence.services.{service}.{module}"


@pytest.mark.parametrize("service,filename", [("core", "index.html")])
def test_static_assets_are_packaged_with_their_service(service, filename):
    asset = resources.files(f"market_intelligence.services.{service}").joinpath("static", filename)
    assert asset.is_file()
    assert "<html" in asset.read_text().lower()


def test_shared_and_domain_packages_do_not_import_service_implementations():
    package = Path(__file__).parents[1] / "src/market_intelligence"
    for folder in ("shared", "domain"):
        for path in (package / folder).glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                modules = []
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [node.module or ""]
                assert not any(module.startswith("market_intelligence.services") for module in modules), path
