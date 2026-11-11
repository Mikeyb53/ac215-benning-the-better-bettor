import hashlib
import importlib.util
from pathlib import Path

import pytest


def launcher():
    path = Path(__file__).parents[1] / "scripts" / "deploy_model.py"
    spec = importlib.util.spec_from_file_location("model_deployment", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("mode,status,allowed", [
    ("research", "research_only", True),
    ("research", "blocked", False),
    ("approved-paper", "research_only", False),
    ("approved-paper", "promoted", True),
])
def test_model_release_is_validated_staged_and_preserves_app(monkeypatch, mode, status, allowed):
    module = launcher()
    content = b'{"test":true}'
    digest = hashlib.sha256(content).hexdigest()
    calls = []

    def command(*args):
        calls.append(args)
        if args[:2] == ("storage", "cp") and args[2].startswith("gs://"):
            Path(args[3]).write_bytes(content)
        return "market-intel-test" if args[:3] == ("run", "services", "update") else ""

    monkeypatch.setattr(module, "command", command)
    monkeypatch.setattr(module.BettingAgentRepository, "model", lambda self: {"status": status})
    args = [
        "--model-uri", "gs://bucket/trained.json", "--sha256", digest,
        "--strategy", "linear_contextual_ts", "--mode", mode,
    ]
    if allowed:
        module.main(args)
        update = calls[-1]
        assert "--no-traffic" in update
        assert "--update-env-vars" in update
        assert f"BETTING_AGENT_MODEL_PATH=gs://bucket/weekly-risk-agent/releases/{digest}/model.json,BETTING_AGENT_STRATEGY=linear_contextual_ts" in update
        assert "--image" not in update and "--allow-unauthenticated" not in update
    else:
        with pytest.raises(SystemExit):
            module.main(args)
        assert len(calls) == 1


def test_digest_mismatch_prevents_release(monkeypatch):
    module = launcher()
    calls = []

    def command(*args):
        calls.append(args)
        Path(args[3]).write_bytes(b"wrong")

    monkeypatch.setattr(module, "command", command)
    with pytest.raises(SystemExit):
        module.main([
            "--model-uri", "gs://bucket/model.json", "--sha256", "0" * 64,
            "--strategy", "q_learning",
        ])
    assert len(calls) == 1


def test_app_deploy_preserves_model_environment():
    text = (Path(__file__).parents[1] / "scripts" / "deploy.sh").read_text()
    assert '--update-env-vars "${ENV_VARS}"' in text
    assert "--set-env-vars" not in text
    assert "BETTING_AGENT_MODEL_PATH=" not in text
