from __future__ import annotations

from lucido import (
    Action,
    ContextPipeline,
    DefaultPromptTemplate,
    EvidenceVerifier,
    FakeProvider,
    HallucinationType,
    Intent,
    JsonlEvidence,
    Lucido,
    VerificationEvent,
    Violation,
)


def _response(action: str, vote: str = "safe_route"):
    return {
        "primary_decision": {
            "name": action,
            "parameters": {"path": action},
        },
        "heuristic_vote": vote,
        "reasoning": "selected from the available state",
    }


def test_lucido_uses_default_prompt_and_commits_only_after_validation(tmp_path):
    calls = []

    def validate(state, action):
        calls.append(("validate", action.name))
        if action.name == "route":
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
        calls.append(("apply", action.name))
        state["applied"] = action.name

    app = Lucido(
        provider=FakeProvider({"responses": [_response("route")]}),
        intent=Intent(
            "latency",
            "Minimize end-to-end delay across the network.",
            {"objective": "minimize delay_ms", "direction": "lower is better"},
        ),
        validate=validate,
        apply=apply,
        fallbacks={"safe_route": lambda state: Action("safe_route")},
        evidence_dir=tmp_path,
    )

    state = {"links": [{"id": "edge-a", "free_mbps": 250}]}
    decision = app.decide(state=state, entity_id="flow-1", run_key="lucido-flow-1")

    assert "Minimize end-to-end delay" in decision.prompt
    assert "edge-a" in decision.prompt
    assert decision.committed_action == Action("route", {"path": "route"})
    assert state["applied"] == "route"
    assert calls == [("validate", "route"), ("apply", "route")]
    assert decision.evidence["run_key"] == "lucido-flow-1"
    certificate = EvidenceVerifier().verify_many(tmp_path)[0]
    assert certificate.verdict == "CERTIFIED"


def test_lucido_repairs_before_fallback_and_does_not_commit_invalid_actions(tmp_path):
    applied = []
    fallback_calls = []

    def validate(state, action):
        if action.name in {"repaired", "fallback"}:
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
        apply=lambda state, action: applied.append(action.name),
        fallbacks={
            "safe_route": lambda state: (
                fallback_calls.append("called") or Action("fallback")
            )
        },
        recovery=lambda state, action, verification: Action("repaired"),
        evidence=JsonlEvidence({"path": str(tmp_path)}),
    )

    decision = app.decide(
        state={"routes": ["edge-a", "core"]},
        entity_id="flow-2",
        run_key="lucido-flow-2",
    )

    assert decision.proposed_action.name == "phantom"
    assert decision.repair_used is True
    assert decision.fallback_used is False
    assert decision.committed_action.name == "repaired"
    assert fallback_calls == []
    assert applied == ["repaired"]
    certificate = EvidenceVerifier().verify_many(tmp_path)[0]
    assert certificate.verdict == "CERTIFIED"


def test_lucido_uses_a_hard_valid_fallback_when_recovery_cannot_repair(tmp_path):
    applied = []
    fallback_calls = []

    def validate(state, action):
        if action.name == "safe":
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
        provider=FakeProvider({"responses": [_response("unsafe", "safe_route")]}),
        intent=Intent("capacity", "Preserve spare link capacity."),
        validate=validate,
        apply=lambda state, action: applied.append(action.name),
        fallbacks={
            "safe_route": lambda state: (
                fallback_calls.append("called") or Action("safe")
            )
        },
        recovery=lambda state, action, verification: None,
        evidence=JsonlEvidence({"path": str(tmp_path)}),
    )

    decision = app.decide(state={"links": ["edge-a"]}, run_key="fallback")

    assert decision.repair_attempted is True
    assert decision.repair_used is False
    assert decision.fallback_used is True
    assert decision.committed_action.name == "safe"
    assert applied == ["safe"]
    assert fallback_calls == ["called"]
    assert EvidenceVerifier().verify_many(tmp_path)[0].verdict == "CERTIFIED"


def test_intent_is_persistent_but_can_be_overridden_for_one_decision(tmp_path):
    provider = FakeProvider({"responses": [_response("route")]})
    default_intent = Intent("latency", "Minimize total path delay.")
    app = Lucido(
        provider=provider,
        intent=default_intent,
        validate=lambda state, action: VerificationEvent.passed(),
        apply=lambda state, action: None,
        fallbacks={"safe_route": lambda state: Action("safe_route")},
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
        provider=FakeProvider({"responses": [_response("route")]}),
        intent=Intent("latency", "Minimize routed delay."),
        validate=lambda state, action: VerificationEvent.passed(),
        apply=lambda state, action: None,
        fallbacks={"safe_route": lambda state: Action("safe_route")},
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
