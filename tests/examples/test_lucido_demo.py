from __future__ import annotations

import json
from pathlib import Path

from lucido.config import build_run
from lucido.evidence import EvidenceVerifier
from lucido.registry import default_registry
from lucido_examples.heuristics import FirstFit, LeastLoaded, LowestLatency
from lucido_examples.toy import ToyRepair, ToyScenario

ROOT = Path(__file__).resolve().parents[2]


def test_lucido_demo_repairs_then_falls_back_and_tracks_tier_changes(tmp_path):
    config = json.loads(
        (ROOT / "examples/integration/config-lucido.json").read_text()
    )
    config["evidence"]["config"]["path"] = str(tmp_path)

    registry = default_registry(discover=False)
    registry.register("scenario", "toy_placement", ToyScenario)
    registry.register("repair", "toy_reanchor", ToyRepair)
    for name, factory in (
        ("first_fit", FirstFit),
        ("least_loaded", LeastLoaded),
        ("lowest_latency", LowestLatency),
    ):
        registry.register("heuristic", name, factory)

    result = build_run(config, registry=registry).runner.run()

    assert [decision.model_tier for decision in result.decisions] == [
        1,
        1,
        2,
        2,
        2,
        2,
    ]
    assert [decision.repair_used for decision in result.decisions] == [
        True,
        True,
        False,
        False,
        False,
        False,
    ]
    assert result.decisions[3].fallback_used is True
    assert result.decisions[3].committed_verification.ok is True
    assert result.summary["repairs"] == 2
    assert result.summary["tier_transitions"] == {
        "escalate": 1,
        "deescalate": 1,
    }

    certificate = EvidenceVerifier().verify_many(tmp_path)[0]
    assert certificate.verdict == "CERTIFIED"
