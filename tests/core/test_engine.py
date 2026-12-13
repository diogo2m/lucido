from __future__ import annotations

import json

from lucido import (
    AbortOnFailure,
    DecisionEngine,
    DecisionOutcome,
    RetryPolicy,
)
from lucido.context import ContextPipeline
from lucido.errors import ModelFailure
from lucido.memory import InMemoryMemory
from lucido.testing import FakeProvider
from lucido.types import Action, DriftAction, Intent

from tests.core.support import Scenario, portfolio, response

INTENT = Intent("latency", "minimize delay", {"objective": "minimize latency"})


def engine(**kwargs) -> DecisionEngine:
    options = dict(
        scenario=Scenario(),
        provider=FakeProvider({"responses": [response("a")]}),
        portfolio=portfolio(),
        context=ContextPipeline(),
        run_key="test-run",
    )
    options.update(kwargs)
    return DecisionEngine(**options)


def decide(engine: DecisionEngine):
    return engine.decide(engine.scenario.entities()[0], INTENT)


def test_serves_a_hard_valid_proposal():
    decision = decide(engine())
    assert decision.outcome is DecisionOutcome.SERVED
    assert decision.committed_action.name == "a"
    assert decision.committed_verification.ok is True
    assert decision.fallback_used is False


def test_fallback_is_used_when_the_proposal_fails_hard_verification():
    decision = decide(
        engine(provider=FakeProvider({"responses": [response("b", "first")]}))
    )
    assert decision.outcome is DecisionOutcome.ADJUSTED
    assert decision.proposed_action.name == "b"
    assert decision.committed_action.name == "a"
    assert decision.fallback_used is True
    assert decision.fallback_heuristic == "first"
    assert decision.committed_verification.ok is True
    # The invalid proposal was never applied.
    assert decision.proposed_action.name != "a"


def test_deterministic_repair_runs_before_fallback_and_is_verified():
    class Repair:
        def repair(self, *, entity, view, action, verification):
            assert entity.entity_id == "e1"
            assert action.name == "b"
            assert verification.ok is False
            return Action("a")

    class NoFallback:
        def elect(self, votes, portfolio):
            raise AssertionError("fallback must not run after a valid repair")

    decision = decide(
        engine(
            provider=FakeProvider({"responses": [response("b", "first")]}),
            repairer=Repair(),
            fallback_policy=NoFallback(),
        )
    )

    assert decision.outcome is DecisionOutcome.ADJUSTED
    assert decision.proposed_action.name == "b"
    assert decision.repair_attempted is True
    assert decision.repair_action.name == "a"
    assert decision.repair_verification.ok is True
    assert decision.repair_used is True
    assert decision.committed_action.name == "a"
    assert decision.committed_verification.ok is True
    assert decision.fallback_used is False
    assert decision.verification.first_failure_type.value == "constraint_capacity"


def test_fallback_runs_when_deterministic_repair_remains_invalid():
    class FailedRepair:
        def repair(self, *, entity, view, action, verification):
            return action

    decision = decide(
        engine(
            provider=FakeProvider({"responses": [response("b", "first")]}),
            repairer=FailedRepair(),
        )
    )

    assert decision.repair_attempted is True
    assert decision.repair_action.name == "b"
    assert decision.repair_verification.ok is False
    assert decision.repair_used is False
    assert decision.fallback_used is True
    assert decision.committed_action.name == "a"
    assert decision.committed_verification.ok is True


def test_validation_failures_escalate_tier_and_clean_streak_scales_down(tmp_path):
    from lucido.autoscaling import AsymmetricAutoscaler
    from lucido.evidence import EvidenceVerifier, JsonlEvidence
    from lucido.session import SessionRunner
    from lucido.types import Entity

    class FourRequests(Scenario):
        def entities(self):
            return [
                Entity(f"e{index}", {"demand": 1, "target": 10.0})
                for index in range(1, 5)
            ]

    small = FakeProvider(
        {"model": "small", "responses": [response("ghost", "first")]}
    )
    strong = FakeProvider({"model": "strong", "responses": [response("c")]})
    autoscaler = AsymmetricAutoscaler(
        tier_count=2,
        window=5,
        failure_threshold=0.3,
        consecutive_failures=2,
        clean_decisions=2,
    )
    decision_engine = engine(
        scenario=FourRequests(),
        provider=small,
        model_tiers=[small, strong],
        autoscaler=autoscaler,
        evidence=JsonlEvidence({"path": str(tmp_path)}),
    )

    result = SessionRunner(decision_engine, INTENT, seed=1, run_key="tiered").run()

    assert [item.generation.model for item in result.decisions] == [
        "small",
        "small",
        "strong",
        "strong",
    ]
    assert [item.model_tier for item in result.decisions] == [1, 1, 2, 2]
    assert [item.next_model_tier for item in result.decisions] == [1, 2, 2, 1]
    assert [item.autoscaler_event for item in result.decisions] == [
        "none",
        "escalate",
        "none",
        "deescalate",
    ]
    certificate = EvidenceVerifier().verify_many(tmp_path)[0]
    assert certificate.verdict == "CERTIFIED"
    records = [
        json.loads(line)
        for line in (tmp_path / "tiered.jsonl").read_text().splitlines()
    ]
    assert [item["model_tier"] for item in records] == [1, 1, 2, 2]
    assert [item["next_model_tier"] for item in records] == [1, 2, 2, 1]
    assert [item["autoscaler_event"] for item in records] == [
        "none",
        "escalate",
        "none",
        "deescalate",
    ]
    assert certificate.metrics["tier_transitions"] == {
        "escalate": 1,
        "deescalate": 1,
    }


def test_build_run_can_configure_lucido_recovery_and_tiers():
    from lucido.autoscaling import AsymmetricAutoscaler
    from lucido.config import build_run
    from lucido.registry import default_registry

    class Repair:
        def repair(self, *, entity, view, action, verification):
            return None

    run = build_run(
        {
            "scenario": Scenario(),
            "model_tiers": [
                {"plugin": "fake", "config": {"model": "small"}},
                {"plugin": "fake", "config": {"model": "strong"}},
            ],
            "autoscaler": {
                "window": 3,
                "failure_threshold": 0.3,
                "consecutive_failures": 1,
                "clean_decisions": 4,
            },
            "repair": Repair(),
            "heuristics": portfolio(),
            "intent": INTENT,
        },
        registry=default_registry(discover=False),
    )

    assert [provider.model for provider in run.engine.model_tiers] == [
        "small",
        "strong",
    ]
    assert isinstance(run.engine.autoscaler, AsymmetricAutoscaler)
    assert run.engine.autoscaler.window == 3
    assert run.engine.repairer is not None


def test_vote_window_ranks_by_recent_votes_then_portfolio_order():
    from lucido.fallback import VoteWindowFallback

    policy = VoteWindowFallback({"window": 3})
    assert list(policy.elect(["a", "c", "a"], ["a", "c"])) == ["a", "c"]
    assert list(policy.elect(["c", "a", "c"], ["a", "c"])) == ["c", "a"]
    assert list(policy.elect(["a", "c"], ["a", "c"])) == ["a", "c"]


def test_parse_error_is_a_syntactic_hallucination_at_the_gate():
    decision = decide(engine(provider=FakeProvider({"responses": ["not json"]})))
    assert decision.verification.first_failure_type.value == "syntactic_interface"
    assert decision.model_decision is None
    assert decision.outcome is DecisionOutcome.ADJUSTED
    assert decision.committed_action.name == "a"
    assert decision.evidence["parse_status"] == "parse_error"


def test_model_failure_aborts_without_becoming_a_decision_failure():
    provider = FakeProvider(
        {
            "responses": [response("a")],
            "failures": {0: ModelFailure("connection", "down")},
        }
    )
    decision = decide(engine(provider=provider, model_policy=AbortOnFailure()))
    assert decision.outcome is DecisionOutcome.FAILED
    assert decision.committed_action is None
    assert decision.model_failure.kind == "connection"
    assert decision.evidence["parse_status"] == "not_attempted"
    assert decision.evidence["outcome"] == "failed"


def test_model_policy_can_retry_without_a_silent_retry():
    provider = FakeProvider(
        {
            "responses": [response("a")],
            "failures": {0: ModelFailure("timeout", "slow")},
        }
    )
    decision = decide(
        engine(provider=provider, model_policy=RetryPolicy({"retries": 1}), max_attempts=2)
    )
    assert decision.outcome is DecisionOutcome.SERVED
    assert [event.kind.value for event in decision.memory_events].count("model_failure") == 1


def test_intent_drift_observe_records_but_does_not_adjust():
    decision = decide(
        engine(
            provider=FakeProvider({"responses": [response("c", "cheap")]}),
            on_intent_drift=DriftAction.OBSERVE,
        )
    )
    assert decision.outcome is DecisionOutcome.SERVED
    assert decision.committed_action.name == "c"
    assert decision.intent_drift is True
    assert decision.adjustment is None
    kinds = [event.kind.value for event in decision.memory_events]
    assert "hallucination_feedback" in kinds
    assert decision.evidence["hallucination"]["first_failure_type"] == "policy_intent_drift"


def test_intent_drift_adjust_commits_the_best_and_keeps_the_original():
    decision = decide(
        engine(
            provider=FakeProvider({"responses": [response("c", "cheap")]}),
            on_intent_drift=DriftAction.ADJUST,
        )
    )
    assert decision.outcome is DecisionOutcome.ADJUSTED
    assert decision.proposed_action.name == "c"
    assert decision.committed_action.name == "a"
    assert decision.adjustment.original_action.name == "c"
    assert decision.adjustment.adjusted_action.name == "a"
    assert "intent_drift_adjusted" in [
        event.kind.value for event in decision.memory_events
    ]


def test_intent_drift_margin_can_suppress_adjustment():
    decision = decide(
        engine(
            provider=FakeProvider({"responses": [response("c", "cheap")]}),
            on_intent_drift=DriftAction.ADJUST,
            drift_margin=10.0,
        )
    )
    assert decision.intent_drift is False
    assert decision.outcome is DecisionOutcome.SERVED
    assert decision.committed_action.name == "c"


def test_memory_never_stores_raw_reasoning():
    memory = InMemoryMemory()
    decision = decide(
        engine(
            provider=FakeProvider(
                {"responses": [response("a", "first", "SECRET-REASONING")]}
            ),
            memory=memory,
        )
    )
    assert decision.model_decision.reasoning == "SECRET-REASONING"
    dumped = json.dumps([event.to_dict() for event in memory.events])
    assert "SECRET-REASONING" not in dumped
    assert "reasoning" not in dumped
