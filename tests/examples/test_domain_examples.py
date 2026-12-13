from __future__ import annotations

import json
from pathlib import Path

import pytest

from lucido import DecisionEngine, SessionRunner
from lucido.cli import main
from lucido.context import ContextPipeline
from lucido.registry import default_registry
from lucido.testing import FakeProvider
from lucido.types import Action, Intent

ROOT = Path(__file__).resolve().parents[2]

SCENARIOS = {
    "sfc_partitioning": ["sfc_first_fit", "sfc_lowest_delay", "sfc_best_fit"],
    "abr_streaming": ["abr_conservative", "abr_max_quality", "abr_throughput_guard"],
    "wan_te": ["wan_equal_split", "wan_lowest_delay", "wan_headroom"],
}


def test_domain_entry_points_are_discovered():
    registry = default_registry()
    for scenario in SCENARIOS:
        assert scenario in registry.names("scenario")
    for heuristics in SCENARIOS.values():
        for heuristic in heuristics:
            assert heuristic in registry.names("heuristic")


@pytest.mark.parametrize("scenario_name", sorted(SCENARIOS))
def test_domain_scenario_runs_end_to_end(scenario_name):
    registry = default_registry()
    scenario = registry.create("scenario", scenario_name)
    portfolio = [
        registry.create("heuristic", name) for name in SCENARIOS[scenario_name]
    ]
    engine = DecisionEngine(
        scenario=scenario,
        provider=FakeProvider(),
        portfolio=portfolio,
        context=ContextPipeline(),
        run_key=f"domain-{scenario_name}",
    )
    result = SessionRunner(engine, Intent("test", "exercise the scenario"), seed=1).run()
    assert len(result.decisions) == 3
    assert any(decision.committed_action is not None for decision in result.decisions)
    for decision in result.decisions:
        if decision.committed_verification:
            assert decision.committed_verification.ok is True


def test_sfc_capacity_is_a_hard_invariant():
    from lucido_examples.sfc import SFCScenario

    scenario = SFCScenario()
    scenario.reset(1)
    request = scenario.entities()[1]  # inspector(6) + cache(4), target dc-b has 8
    action = Action(
        "place_chain",
        {"placement": {"inspector": "dc-b", "cache": "dc-b"}},
    )
    verification = scenario.check(request, action)
    assert verification.ok is False
    assert verification.first_failure_type.value == "constraint_capacity"


def test_abr_buffer_is_a_hard_invariant():
    from lucido_examples.abr import ABRScenario

    scenario = ABRScenario()
    scenario.reset(1)
    chunk = scenario.entities()[1]  # 3 s buffer, 900 kbps estimate
    verification = scenario.check(chunk, Action("4300", {"tier_kbps": 4300}))
    assert verification.ok is False
    assert verification.first_failure_type.value == "constraint_capacity"


def test_wan_link_capacity_is_a_hard_invariant():
    from lucido_examples.wan import WANScenario

    scenario = WANScenario()
    scenario.reset(1)
    scenario.links["a-b"]["load_gbps"] = scenario.links["a-b"]["cap_gbps"]
    flow = scenario.entities()[0]
    verification = scenario.check(
        flow, Action("split", {"splits": {"p1": 1.0, "p2": 0.0, "p3": 0.0}})
    )
    assert verification.ok is False
    assert verification.first_failure_type.value == "constraint_capacity"


@pytest.mark.parametrize("name", ["sfc", "abr", "wan"])
def test_domain_cli_configs_run_and_validate(name, tmp_path: Path):
    config = json.loads((ROOT / f"examples/integration/config-{name}.json").read_text())
    config["evidence"]["config"]["path"] = str(tmp_path)
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config))
    assert main(["run", "--config", str(config_path), "--quiet"]) == 0
    assert main(["validate", str(tmp_path)]) == 0
