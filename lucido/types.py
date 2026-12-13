"""Core data types shared by the runtime and every plugin contract.

These types are deliberately small and serializable. Domain state stays inside
the scenario plugin; the runtime only passes read-only views and typed results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Mapping, Optional, Tuple

from .errors import ModelFailure


class HallucinationType(str, Enum):
    SYNTACTIC_INTERFACE = "syntactic_interface"
    TOPOLOGICAL_STRUCTURAL = "topological_structural"
    CONSTRAINT_CAPACITY = "constraint_capacity"
    POLICY_INTENT_DRIFT = "policy_intent_drift"


class DecisionOutcome(str, Enum):
    SERVED = "served"
    REJECTED = "rejected"
    FAILED = "failed"
    ADJUSTED = "adjusted"


class DriftAction(str, Enum):
    OBSERVE = "observe"
    ADJUST = "adjust"
    RECOVER = "recover"


class MemoryEventKind(str, Enum):
    VOTE = "vote"
    MODEL_FAILURE = "model_failure"
    INTENT_DRIFT_ADJUSTED = "intent_drift_adjusted"
    HALLUCINATION_FEEDBACK = "hallucination_feedback"
    OUTCOME = "outcome"


@dataclass(frozen=True)
class Intent:
    """Structured operator intent.

    ``parameters`` is free-form and scenario-specific; it is rendered into the
    prompt so the model sees the direction of the objective, not just its name.
    """

    name: str
    description: str = ""
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": dict(self.parameters),
        }


@dataclass(frozen=True)
class IntentScore:
    """Normalized intent score plus named components.

    Scores are scenario-specific and must not be aggregated across scenarios.
    """

    value: float
    components: Mapping[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"value": float(self.value), "components": dict(self.components)}


@dataclass(frozen=True)
class Entity:
    """A decision-bearing request or unit of work."""

    entity_id: str
    attributes: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"entity_id": self.entity_id, "attributes": dict(self.attributes)}


@dataclass(frozen=True)
class Action:
    """A concrete action emitted by a model or a heuristic.

    ``name`` identifies the action kind (a node, a bitrate tier, a path split).
    ``parameters`` carries the domain payload.
    """

    name: str
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "parameters": dict(self.parameters)}


class FailureAction(str, Enum):
    RETRY = "retry"
    ESCALATE = "escalate"
    ABORT = "abort"


@dataclass(frozen=True)
class FailureResponse:
    """What the ModelPolicy wants the runtime to do after a ModelFailure."""

    action: FailureAction
    provider: Optional[Any] = None
    reason: str = ""


@dataclass(frozen=True)
class MemoryView:
    """Read-only slice handed to template policies."""

    votes: Tuple[str, ...] = ()
    outcomes: Tuple[str, ...] = ()
    metrics: Mapping[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "votes": list(self.votes),
            "outcomes": list(self.outcomes),
            "metrics": dict(self.metrics),
        }


@dataclass(frozen=True)
class ModelDecision:
    """The mandatory dual output: direct action, heuristic vote, reasoning."""

    action: Action
    vote: str
    reasoning: str = ""


@dataclass(frozen=True)
class GenerationRequest:
    prompt: str
    schema: Mapping[str, Any]
    seed: int = 0


@dataclass(frozen=True)
class GenerationResult:
    raw_text: str
    provider: str
    model: str
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True)
class Violation:
    type: HallucinationType
    predicate: str
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.type.value,
            "predicate_id": self.predicate,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class VerificationEvent:
    """Result of the mandatory hard verifier."""

    ok: bool
    violations: Tuple[Violation, ...] = ()
    detail: str = ""

    @classmethod
    def passed(cls, detail: str = "") -> "VerificationEvent":
        return cls(True, (), detail)

    @classmethod
    def failed(
        cls, violations: Tuple[Violation, ...], detail: str = ""
    ) -> "VerificationEvent":
        return cls(False, tuple(violations), detail)

    @property
    def first_failure_type(self) -> Optional[HallucinationType]:
        return self.violations[0].type if self.violations else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "detail": self.detail,
            "first_failure_type": (
                self.first_failure_type.value if self.first_failure_type else None
            ),
            "violations": [violation.to_dict() for violation in self.violations],
        }


@dataclass(frozen=True)
class FallbackAttempt:
    heuristic: str
    action: Action
    verification: VerificationEvent
    intent_score: Optional[IntentScore] = None
    accepted: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "heuristic": self.heuristic,
            "action": self.action.to_dict(),
            "verification": self.verification.to_dict(),
            "intent_score": (
                self.intent_score.to_dict() if self.intent_score else None
            ),
            "accepted": self.accepted,
        }


@dataclass(frozen=True)
class Adjustment:
    original_action: Action
    adjusted_action: Action
    policy: str
    original_score: float
    adjusted_score: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "original_action": self.original_action.to_dict(),
            "adjusted_action": self.adjusted_action.to_dict(),
            "policy": self.policy,
            "original_score": float(self.original_score),
            "adjusted_score": float(self.adjusted_score),
        }


@dataclass(frozen=True)
class MemoryEvent:
    """A typed, mutable-feedback event. Raw reasoning is never stored here."""

    kind: MemoryEventKind
    entity_id: str = ""
    payload: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind.value,
            "entity_id": self.entity_id,
            "payload": dict(self.payload),
        }


@dataclass(frozen=True)
class RunContext:
    run_key: str
    scenario: str
    seed: int = 0
    config: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    """Everything an operator needs to inspect one decision end to end."""

    entity_id: str
    intent: Intent
    outcome: DecisionOutcome
    proposed_action: Optional[Action] = None
    committed_action: Optional[Action] = None
    model_decision: Optional[ModelDecision] = None
    verification: Optional[VerificationEvent] = None
    committed_verification: Optional[VerificationEvent] = None
    intent_score: Optional[IntentScore] = None
    best_intent_score: Optional[IntentScore] = None
    intent_drift: bool = False
    fallback_used: bool = False
    fallback_heuristic: Optional[str] = None
    fallback_attempts: Tuple[FallbackAttempt, ...] = ()
    repair_attempted: bool = False
    repair_action: Optional[Action] = None
    repair_verification: Optional[VerificationEvent] = None
    repair_used: bool = False
    model_tier: Optional[int] = None
    next_model_tier: Optional[int] = None
    autoscaler_event: Optional[str] = None
    autoscaler_reason: str = ""
    adjustment: Optional[Adjustment] = None
    context_plan: Mapping[str, Any] = field(default_factory=dict)
    prompt: str = ""
    raw_output: Optional[str] = None
    generation: Optional[GenerationResult] = None
    model_failure: Optional[ModelFailure] = None
    evidence: Mapping[str, Any] = field(default_factory=dict)
    memory_events: Tuple[MemoryEvent, ...] = ()
    verification_time_ms: float = 0.0
    duration_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "intent": self.intent.to_dict(),
            "outcome": self.outcome.value,
            "proposed_action": (
                self.proposed_action.to_dict() if self.proposed_action else None
            ),
            "committed_action": (
                self.committed_action.to_dict() if self.committed_action else None
            ),
            "model_decision": (
                {
                    "action": self.model_decision.action.to_dict(),
                    "vote": self.model_decision.vote,
                    "reasoning": self.model_decision.reasoning,
                }
                if self.model_decision
                else None
            ),
            "verification": (
                self.verification.to_dict() if self.verification else None
            ),
            "committed_verification": (
                self.committed_verification.to_dict()
                if self.committed_verification
                else None
            ),
            "intent_score": (
                self.intent_score.to_dict() if self.intent_score else None
            ),
            "best_intent_score": (
                self.best_intent_score.to_dict() if self.best_intent_score else None
            ),
            "intent_drift": self.intent_drift,
            "fallback_used": self.fallback_used,
            "fallback_heuristic": self.fallback_heuristic,
            "fallback_attempts": [attempt.to_dict() for attempt in self.fallback_attempts],
            "repair_attempted": self.repair_attempted,
            "repair_action": self.repair_action.to_dict() if self.repair_action else None,
            "repair_verification": (
                self.repair_verification.to_dict() if self.repair_verification else None
            ),
            "repair_used": self.repair_used,
            "model_tier": self.model_tier,
            "next_model_tier": self.next_model_tier,
            "autoscaler_event": self.autoscaler_event,
            "autoscaler_reason": self.autoscaler_reason,
            "adjustment": self.adjustment.to_dict() if self.adjustment else None,
            "context_plan": dict(self.context_plan),
            "prompt": self.prompt,
            "raw_output": self.raw_output,
            "generation": (
                {
                    "provider": self.generation.provider,
                    "model": self.generation.model,
                    "latency_ms": self.generation.latency_ms,
                    "prompt_tokens": self.generation.prompt_tokens,
                    "completion_tokens": self.generation.completion_tokens,
                }
                if self.generation
                else None
            ),
            "model_failure": (
                {
                    "kind": self.model_failure.kind,
                    "detail": self.model_failure.detail,
                }
                if self.model_failure
                else None
            ),
            "evidence": dict(self.evidence),
            "memory_events": [event.to_dict() for event in self.memory_events],
            "verification_time_ms": self.verification_time_ms,
            "duration_ms": self.duration_ms,
        }


@dataclass(frozen=True)
class SessionResult:
    run_key: str
    decisions: Tuple[Decision, ...]
    summary: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_key": self.run_key,
            "decisions": [decision.to_dict() for decision in self.decisions],
            "summary": dict(self.summary),
        }
