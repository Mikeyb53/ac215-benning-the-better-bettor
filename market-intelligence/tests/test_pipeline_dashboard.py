"""Offline checks for the served dashboard; browser flows are also smoke-tested."""

from html.parser import HTMLParser
from pathlib import Path
import shutil
import subprocess

import pytest

from market_intelligence.api import create_app
from fastapi.testclient import TestClient
from test_api import FakeRepository, make_settings


HTML = Path(__file__).parents[1] / "src/market_intelligence/services/core/static/index.html"


class DashboardParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.buttons = []
        self.scripts = []
        self.inline_script = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "button":
            self.buttons.append(attrs)
        if tag == "script" and "src" not in attrs:
            self.inline_script = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.inline_script = False

    def handle_data(self, data):
        if self.inline_script:
            self.scripts.append(data)


def test_served_dashboard_has_read_only_pipeline_navigation():
    app = create_app(settings=make_settings(), repository=FakeRepository())
    response = TestClient(app).get("/")
    assert response.status_code == 200
    parser = DashboardParser()
    parser.feed(response.text)
    assert len(parser.ids) == len(set(parser.ids))
    assert any(button.get("data-panel") == "pipelines" for button in parser.buttons)
    assert {"pipeline-refresh", "pipeline-filters", "pipeline-runs", "pipeline-detail"} <= set(parser.ids)


def test_dashboard_javascript_parses():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for dashboard JavaScript syntax validation")
    parser = DashboardParser()
    parser.feed(HTML.read_text())
    result = subprocess.run(
        [node, "--check"], input="\n".join(parser.scripts),
        text=True, capture_output=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr


def test_gamehut_branding_preserves_replay_technical_identifiers():
    html = HTML.read_text()
    assert '<button data-panel="gamereplay">Gamehut</button>' in html
    assert "<h2>Gamehut " in html
    assert "Queue Gamehut for current filters" in html
    assert "Queue Gamehut:" in html
    assert "Game Replay" not in html
    assert "/api/v1/gamereplay/runs" in html
    assert 'id="replay-create"' in html


def test_gameplan_ui_exposes_immutable_review_and_shared_gamehut_results():
    html = HTML.read_text()
    parser = DashboardParser()
    parser.feed(html)
    assert any(button.get("data-panel") == "gameplan" for button in parser.buttons)
    assert {"plan-confirm", "plan-confirm-all", "plan-exposure", "plan-prev", "plan-next",
            "plan-parent", "plan-save", "hut-plan-load", "hut-plan-result"} <= set(parser.ids)
    assert 'name="snapshot_mode"' in html and 'name="forecast"' in html
    assert "function renderPaperPlan(" in html
    assert "renderPaperPlan(result, planNode(\"hut-plan-result\"))" in html
    assert "resetPaperWorkspace();" in html


def test_weekly_rl_ui_keeps_manual_paper_approval_and_gamehut_results_separate():
    html = HTML.read_text()
    parser = DashboardParser()
    parser.feed(html)
    assert {
        "agent-model-refresh", "agent-recommend", "agent-confirm", "agent-approve",
        "agent-view-results", "hut-agent-portfolio-id", "hut-agent-load",
        "hut-agent-results",
    } <= set(parser.ids)
    assert "/api/v1/betting-agent/recommendations" in html
    assert "/api/v1/betting-agent/recommendations/${encodeURIComponent(weeklyRecommendation.recommendation_id)}/approve" in html
    assert "/api/v1/betting-agent/portfolios/${encodeURIComponent(id)}/results" in html
    assert "confirm_paper_only: true" in html
    assert "not a hard maximum-loss guarantee" in html
    assert "This does not change legacy Gameplan plans." in html
    assert "linear Thompson-sampling challenger" in html
    assert "deterministic posterior means (no exploration)" in html
    assert "configured strategy" in html
