"""Plugin contracts.

Every contract is a ``typing.Protocol`` so implementations do not need to
inherit from framework classes. The runtime owns mutation: plugins receive
read-only mappings and return explicit results.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Mapping, Protocol, Sequence, runtime_checkable

from .autoscaling import TierTransition
from .errors import ModelFailure
from .types import (
    Action,
    Entity,
    FailureResponse,
    GenerationRequest,
    GenerationResult,
    Intent,
    IntentScore,
    MemoryEvent,
    MemoryView,
    ModelDecision,
    RunContext,
    VerificationEvent,
)

if TYPE_CHECKING:  # pragma: no cover - import cycle for type checkers only
    from .context.templates import ContextPlan


@runtime_checkable
class IntentScorer(Protocol):
    """Scenario-specific, normalized intent scoring."""

    def score(self, entity: Entity, action: Action) -> IntentScore:
        ...


@runtime_checkable
class Heuristic(Protocol):
    name: str
    description: str

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        ...


@runtime_checkable
class ScenarioPlugin(Protocol):
    """Owns the environment, the action schema, parsing, and hard checks."""

    name: str

    def reset(self, seed: int = 0) -> None:
        ...

    def entities(self) -> Iterable[Entity]:
        ...

    def view(self, entity: Entity) -> Mapping[str, Any]:
        ...

    def action_schema(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        ...

    def parse(self, raw: str) -> ModelDecision:
        ...

    def check(self, entity: Entity, action: Action) -> VerificationEvent:
        ...

    def apply(self, entity: Entity, action: Action) -> None:
        ...

    @property
    def intent_scorer(self) -> IntentScorer:
        ...


@runtime_checkable
class RepairPolicy(Protocol):
    """Attempts deterministic, scenario-aware repair of an invalid action."""

    def repair(
        self,
        *,
        entity: Entity,
        view: Mapping[str, Any],
        action: Action,
        verification: VerificationEvent,
    ) -> Action | None:
        ...


@runtime_checkable
class Autoscaler(Protocol):
    """Selects a model tier from hard-verification feedback."""

    @property
    def current_tier(self) -> int:
        ...

    def observe(self, *, validation_passed: bool) -> TierTransition:
        ...

    def reset(self) -> None:
        ...


@runtime_checkable
class Provider(Protocol):
    """Transport only: render a prompt, return text and usage."""

    name: str

    def generate(self, request: GenerationRequest) -> GenerationResult:
        ...


@runtime_checkable
class ModelPolicy(Protocol):
    """Decides retry / escalate / abort after a ModelFailure."""

    def on_failure(self, failure: ModelFailure, attempt: int) -> FailureResponse:
        ...


@runtime_checkable
class FallbackElectionPolicy(Protocol):
    """Elects fallback heuristics from the last W votes, deterministically."""

    def elect(self, votes: Sequence[str], portfolio: Sequence[str]) -> Sequence[str]:
        ...


@runtime_checkable
class IntentPolicy(Protocol):
    """Optional free-text to structured-intent adapter."""

    def resolve(self, text: str) -> Intent:
        ...


@runtime_checkable
class ContextFilter(Protocol):
    def apply(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        ...


@runtime_checkable
class ContextStructurer(Protocol):
    def apply(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        ...


@runtime_checkable
class Formatter(Protocol):
    name: str

    def apply(self, structured: Mapping[str, Any]) -> str:
        ...


@runtime_checkable
class VocabularyTransformer(Protocol):
    def apply(self, text: str) -> str:
        ...


@runtime_checkable
class PromptTemplate(Protocol):
    id: str

    def render(self, values: Mapping[str, str]) -> str:
        ...


@runtime_checkable
class TemplatePolicy(Protocol):
    """Produces a deterministic ContextPlan from the conditioned stages."""

    def plan(
        self,
        *,
        intent: Intent,
        entity: Entity,
        telemetry: str,
        portfolio: Sequence[Heuristic],
        schema: Mapping[str, Any],
        memory_view: MemoryView,
    ) -> "ContextPlan":
        ...


@runtime_checkable
class PromptComposer(Protocol):
    def compose(self, plan: "ContextPlan") -> str:
        ...


@runtime_checkable
class Memory(Protocol):
    def record(self, event: MemoryEvent) -> None:
        ...

    def view(self, window: int = 5) -> MemoryView:
        ...


@runtime_checkable
class EvidenceStore(Protocol):
    def start_run(self, run: RunContext) -> None:
        ...

    def append(self, record: Mapping[str, Any]) -> None:
        ...

    def finalize(self, summary: Mapping[str, Any]) -> Mapping[str, Any]:
        ...


@runtime_checkable
class EvidenceVerifier(Protocol):
    def verify(self, path: Path) -> Any:
        ...
