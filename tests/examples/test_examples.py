from __future__ import annotations

import json
from pathlib import Path

from lucido.cli import main
from lucido.registry import default_registry
from lucido_examples.heuristics import FirstFit
from lucido_examples.toy import ToyScenario

ROOT = Path(__file__).resolve().parents[2]


def test_entry_points_are_discovered():
    registry = default_registry()
    assert "toy_placement" in registry.names("scenario")
    assert "first_fit" in registry.names("heuristic")
    assert "keyword_intents" in registry.names("intent")


def test_plugins_command_lists_the_examples(capsys):
    assert main(["plugins"]) == 0
    output = capsys.readouterr().out
    assert "toy_placement" in output
    assert "first_fit" in output
    assert "formatter:dat" in output


def test_example_config_runs_and_validates(tmp_path: Path, capsys):
    config = json.loads((ROOT / "examples/integration/config.json").read_text())
    config["evidence"]["config"]["path"] = str(tmp_path)
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config))

    assert main(["run", "--config", str(config_path), "--quiet"]) == 0
    logs = list(tmp_path.glob("*.jsonl"))
    assert len(logs) == 1
    assert len(logs[0].read_text().splitlines()) == 3

    assert main(["validate", str(tmp_path)]) == 0
    assert "CERTIFIED" in capsys.readouterr().out


def test_keyword_intent_policy_resolves_free_text():
    from lucido.errors import IntentResolutionError
    from lucido_examples.intent import KeywordIntentPolicy

    policy = KeywordIntentPolicy()
    assert policy.resolve("keep latency low").name == "latency"
    assert policy.resolve("use the cheapest option").name == "cost"
    assert policy.resolve("spread the load evenly").name == "balance"
    try:
        policy.resolve("make it purple")
    except IntentResolutionError:
        pass
    else:  # pragma: no cover
        raise AssertionError("unresolvable text was accepted")


def test_free_text_intent_config_runs(tmp_path: Path):
    config = json.loads(
        (ROOT / "examples/integration/config-free-text-intent.json").read_text()
    )
    config["evidence"]["config"]["path"] = str(tmp_path)
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config))

    assert main(["run", "--config", str(config_path), "--quiet"]) == 0
    assert main(["validate", str(tmp_path)]) == 0


def test_python_config_is_supported(tmp_path: Path):
    config = json.loads((ROOT / "examples/integration/config.json").read_text())
    config["evidence"]["config"]["path"] = str(tmp_path)
    config_path = tmp_path / "config.py"
    config_path.write_text(f"CONFIG = {config!r}\n")

    assert main(["run", "--config", str(config_path), "--quiet"]) == 0
    assert len(list(tmp_path.glob("*.jsonl"))) == 1


def test_toy_scenario_enforces_capacity():
    scenario = ToyScenario()
    scenario.reset(1)
    entity = scenario.entities()[1]
    over_capacity = FirstFit().propose(scenario.view(entity), entity)
    scenario.used["edge-a"] = 5
    verification = scenario.check(scenario.entities()[1], over_capacity)
    assert over_capacity.name == "edge-a"
    assert verification.ok is False
    assert verification.first_failure_type.value == "constraint_capacity"
