from __future__ import annotations

import pytest

from lucido import (
    Action,
    ConfigError,
    ContextPipeline,
    DefaultPromptTemplate,
    EvidenceVerifier,
    FakeProvider,
    HallucinationType,
    Intent,
    JsonlEvidence,
    Lucido,
    UNCONSTRAINED_ACTION_SCHEMA,
    VerificationEvent,
    Violation,
)


def _response(path: str, vote: str = "safe_route", action_name: str = "route"):
    return {
        "primary_decision": {
            "name": action_name,
            "parameters": {"path": path},
        },
        "heuristic_vote": vote,
        "reasoning": "selected from the available state",
    }


def _route_schema(paths=("edge-a", "core")):
    return {
        "type": "object",
        "required": ["name", "parameters"],
        "properties": {
            "name": {"type": "string", "enum": ["route"]},
            "parameters": {
                "type": "object",
                "required": ["path"],
                "properties": {"path": {"type": "string", "enum": list(paths)}},
                "additionalProperties": False,
            },
        },
        "additionalProperties": False,
    }


def test_domain_action_schema_is_required_by_default():
    options = {
        "provider": FakeProvider(),
        "intent": Intent("latency", "Minimize path delay."),
        "validate": lambda state, action: VerificationEvent.passed(),
        "apply": lambda state, action: None,
        "fallbacks": {"safe_route": lambda state: Action("safe_route")},
    }
    with pytest.raises(ConfigError, match="action_schema"):
        Lucido(**options)
    with pytest.raises(ConfigError, match="action_schema"):
        Lucido(**options, action_schema=UNCONSTRAINED_ACTION_SCHEMA)


def test_open_action_schema_requires_explicit_opt_out():
    with pytest.warns(RuntimeWarning, match="increases the chance"):
        app = Lucido(
            provider=FakeProvider(),
            intent=Intent("latency", "Minimize path delay."),
            validate=lambda state, action: VerificationEvent.passed(),
            apply=lambda state, action: None,
            fallbacks={"safe_route": lambda state: Action("safe_route")},
            allow_unconstrained=True,
        )

    assert app.allow_unconstrained is True
    assert app.action_schema == UNCONSTRAINED_ACTION_SCHEMA


def test_lucido_uses_default_prompt_and_commits_only_after_validation(tmp_path):
    calls = []

    def validate(state, action):
        calls.append(("validate", action.name))
        if action.parameters.get("path") == "edge-a":
            return VerificationEvent.passed()
        return VerificationEvent.failed(
            (
                Violation(
                    HallucinationType.CONSTRAINT_CAPACITY,
                    "cap.link_capacity",
                    "route exceeds the link capacity",
                ),
            )
        )

    def apply(state, action):
        calls.append(("apply", action.parameters["path"]))
        state["applied"] = action.parameters["path"]

    app = Lucido(
        provider=FakeProvider({"responses": [_response("edge-a")]}),
        intent=Intent(
            "latency",
            "Minimize end-to-end delay across the network.",
            {"objective": "minimize delay_ms", "direction": "lower is better"},
        ),
        validate=validate,
        apply=apply,
        fallbacks={"safe_route": lambda state: Action("safe_route")},
        action_schema=_route_schema(),
        evidence_dir=tmp_path,
    )

    state = {
        "demand_mbps": 70,
        "links": [{"id": "edge-a", "free_mbps": 250}],
    }
    decision = app.decide(state=state, entity_id="flow-1", run_key="lucido-flow-1")

    assert "Minimize end-to-end delay" in decision.prompt
    assert "edge-a" in decision.prompt
    assert decision.committed_action == Action("route", {"path": "edge-a"})
    assert state["applied"] == "edge-a"
    assert calls == [("validate", "route"), ("apply", "edge-a")]
    assert decision.evidence["run_key"] == "lucido-flow-1"
    certificate = EvidenceVerifier().verify_many(tmp_path)[0]
    assert certificate.verdict == "CERTIFIED"


def test_lucido_repairs_before_fallback_and_does_not_commit_invalid_actions(tmp_path):
    applied = []
    fallback_calls = []

    def validate(state, action):
        if action.parameters.get("path") in {"edge-a", "core"}:
            return VerificationEvent.passed()
        return VerificationEvent.failed(
            (
                Violation(
                    HallucinationType.TOPOLOGICAL_STRUCTURAL,
                    "top.unknown_path",
                    f"unknown path {action.name}",
                ),
            )
        )

    app = Lucido(
        provider=FakeProvider({"responses": [_response("phantom")]}),
        intent=Intent("availability", "Keep all admitted traffic reachable."),
        validate=validate,
        apply=lambda state, action: applied.append(action.parameters["path"]),
        fallbacks={
            "safe_route": lambda state: (
                fallback_calls.append("called") or Action("route", {"path": "core"})
            )
        },
        recovery=lambda state, action, verification: Action(
            "route", {"path": "edge-a"}
        ),
        action_schema=_route_schema(),
        evidence=JsonlEvidence({"path": str(tmp_path)}),
    )

    decision = app.decide(
        state={"routes": ["edge-a", "core"]},
        entity_id="flow-2",
        run_key="lucido-flow-2",
    )

    assert decision.proposed_action.parameters["path"] == "phantom"
    assert decision.repair_used is True
    assert decision.fallback_used is False
    assert decision.committed_action == Action("route", {"path": "edge-a"})
    assert fallback_calls == []
    assert applied == ["edge-a"]
    certificate = EvidenceVerifier().verify_many(tmp_path)[0]
    assert certificate.verdict == "CERTIFIED"


def test_lucido_uses_a_hard_valid_fallback_when_recovery_cannot_repair(tmp_path):
    applied = []
    fallback_calls = []

    def validate(state, action):
        if action.parameters.get("path") == "core":
            return VerificationEvent.passed()
        return VerificationEvent.failed(
            (
                Violation(
                    HallucinationType.CONSTRAINT_CAPACITY,
                    "cap.bandwidth",
                    "the proposed path is saturated",
                ),
            )
        )

    app = Lucido(
        provider=FakeProvider({"responses": [_response("edge-a", "safe_route")]}),
        intent=Intent("capacity", "Preserve spare link capacity."),
        validate=validate,
        apply=lambda state, action: applied.append(action.parameters["path"]),
        fallbacks={
            "safe_route": lambda state: (
                fallback_calls.append("called") or Action("route", {"path": "core"})
            )
        },
        recovery=lambda state, action, verification: None,
        action_schema=_route_schema(),
        evidence=JsonlEvidence({"path": str(tmp_path)}),
    )

    decision = app.decide(state={"links": ["edge-a"]}, run_key="fallback")

    assert decision.repair_attempted is True
    assert decision.repair_used is False
    assert decision.fallback_used is True
    assert decision.committed_action == Action("route", {"path": "core"})
    assert applied == ["core"]
    assert fallback_calls == ["called"]
    assert EvidenceVerifier().verify_many(tmp_path)[0].verdict == "CERTIFIED"


def test_intent_is_persistent_but_can_be_overridden_for_one_decision(tmp_path):
    provider = FakeProvider({"responses": [_response("edge-a")]})
    default_intent = Intent("latency", "Minimize total path delay.")
    app = Lucido(
        provider=provider,
        intent=default_intent,
        validate=lambda state, action: VerificationEvent.passed(),
        apply=lambda state, action: None,
        fallbacks={"safe_route": lambda state: Action("safe_route")},
        action_schema=_route_schema(),
        evidence=JsonlEvidence({"path": str(tmp_path)}),
    )

    one_off = app.decide(
        state={"links": ["edge-a"]},
        intent=Intent("resilience", "Preserve alternate paths."),
        run_key="one-off",
    )
    app.set_intent(Intent("capacity", "Preserve link headroom."))
    persistent = app.decide(
        state={"links": ["edge-a"]},
        run_key="persistent",
    )

    assert "Preserve alternate paths" in one_off.prompt
    assert "Preserve link headroom" in persistent.prompt
    assert app.intent.name == "capacity"
    assert len(list(tmp_path.glob("*.manifest.json"))) == 2


def test_prompt_template_is_separate_from_operator_intent(tmp_path):
    app = Lucido(
        provider=FakeProvider({"responses": [_response("edge-a")]}),
        intent=Intent("latency", "Minimize routed delay."),
        validate=lambda state, action: VerificationEvent.passed(),
        apply=lambda state, action: None,
        fallbacks={"safe_route": lambda state: Action("safe_route")},
        action_schema=_route_schema(),
        context=ContextPipeline(),
        prompt_template=(
            "CUSTOM LUCIDO TEMPLATE\n"
            "Operator objective: {intent_description}\n"
            "Network snapshot: {telemetry}\n"
            "Schema: {schema}\n"
        ),
        evidence=JsonlEvidence({"path": str(tmp_path)}),
    )

    decision = app.decide(state={"links": ["edge-a"]}, run_key="custom-template")

    assert decision.prompt.startswith("CUSTOM LUCIDO TEMPLATE")
    assert "Operator objective: Minimize routed delay." in decision.prompt
    assert "Network snapshot:" in decision.prompt
