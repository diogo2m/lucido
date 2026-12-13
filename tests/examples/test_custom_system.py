from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("custom_system")

from custom_system.scenario import TaskScenario  # noqa: E402

from lucido.cli import main  # noqa: E402
from lucido.registry import default_registry  # noqa: E402
from lucido.types import Action  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def test_authorial_plugins_are_discovered():
    registry = default_registry()
    assert "task_placement" in registry.names("scenario")
    for name in ("first_available", "fastest_worker", "least_loaded_worker"):
        assert name in registry.names("heuristic")


def test_authorial_capacity_is_a_hard_invariant():
    scenario = TaskScenario()
    scenario.reset(1)
    job = scenario.entities()[0]  # 4 units
    scenario.free["gpu-b"] = 2
    verification = scenario.check(job, Action("gpu-b", {"worker": "gpu-b"}))
    assert verification.ok is False
    assert verification.first_failure_type.value == "constraint_capacity"


def test_authorial_parse_rejects_bad_schema():
    from lucido.errors import ParseError

    scenario = TaskScenario()
    with pytest.raises(ParseError):
        scenario.parse('{"primary_decision": {}, "heuristic_vote": "x"}')


def test_authorial_config_runs_and_validates(tmp_path: Path):
    config = json.loads((ROOT / "examples/custom_system/config.json").read_text())
    config["evidence"]["config"]["path"] = str(tmp_path)
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config))

    assert main(["run", "--config", str(config_path), "--quiet"]) == 0
    assert main(["validate", str(tmp_path)]) == 0
