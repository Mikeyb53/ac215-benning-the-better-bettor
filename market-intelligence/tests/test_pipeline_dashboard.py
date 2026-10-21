"""Offline checks for the served dashboard; browser flows are also smoke-tested."""

from html.parser import HTMLParser
from pathlib import Path
import shutil
import subprocess

import pytest

from market_intelligence.api import create_app
from fastapi.testclient import TestClient
from test_api import FakeRepository, make_settings


HTML = Path(__file__).parents[1] / "src/market_intelligence/static/index.html"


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
