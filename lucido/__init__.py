"""LUCIDO: budget-aware network decisions with mandatory hard verification.

The low-level pipeline remains available for advanced integrations; ``Lucido``
is the production-oriented, explicit-state entry point.
"""

from .app import UNCONSTRAINED_ACTION_SCHEMA, Lucido
from .autoscaling import AsymmetricAutoscaler, TierTransition
from .config import Run, build_run, load_config
from .context import ContextPipeline
from .context.templates import DefaultPromptTemplate
from .engine import DecisionEngine
from .errors import (
    ConfigError,
    EvidenceError,
    IntentResolutionError,
    LucidoError,
    ModelFailure,
    ParseError,
    PluginError,
)
from .evidence import (
    CERTIFIED,
    CONDITIONAL,
    REJECTED,
    Certificate,
    EvidenceVerifier,
    JsonlEvidence,
    NoopEvidence,
    RedactingEvidence,
)
from .fallback import PortfolioOrderFallback, VoteWindowFallback
from .memory import InMemoryMemory, NullMemory
from .policies import AbortOnFailure, RetryPolicy
from .protocols import (
    Autoscaler,
    Heuristic,
    IntentScorer,
    PromptTemplate,
    Provider,
    RepairPolicy,
    ScenarioPlugin,
)
from .providers import OllamaProvider, OpenAICompatibleProvider
from .registry import Registry, default_registry
from .session import SessionRunner
from .testing import FakeProvider
from .types import (
    Action,
    Adjustment,
    Decision,
    DecisionOutcome,
    DriftAction,
    Entity,
    FailureAction,
    FailureResponse,
    FallbackAttempt,
    GenerationRequest,
    GenerationResult,
    HallucinationType,
    Intent,
    IntentScore,
    MemoryEvent,
    MemoryEventKind,
    MemoryView,
    ModelDecision,
    RunContext,
    SessionResult,
    VerificationEvent,
    Violation,
)

__version__ = "0.1.0"

__all__ = [
    "AbortOnFailure",
    "Action",
    "Adjustment",
    "AsymmetricAutoscaler",
    "Autoscaler",
    "CERTIFIED",
    "CONDITIONAL",
    "Certificate",
    "ConfigError",
    "ContextPipeline",
    "Decision",
    "DecisionEngine",
    "DecisionOutcome",
    "UNCONSTRAINED_ACTION_SCHEMA",
    "DefaultPromptTemplate",
    "DriftAction",
    "Entity",
    "EvidenceError",
    "EvidenceVerifier",
    "FailureAction",
    "FailureResponse",
    "FallbackAttempt",
    "FakeProvider",
    "GenerationRequest",
    "GenerationResult",
    "HallucinationType",
    "Heuristic",
    "InMemoryMemory",
    "Intent",
    "IntentResolutionError",
    "IntentScorer",
    "IntentScore",
    "JsonlEvidence",
    "Lucido",
    "LucidoError",
    "MemoryEvent",
    "MemoryEventKind",
    "MemoryView",
    "ModelDecision",
    "ModelFailure",
    "NoopEvidence",
    "NullMemory",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "ParseError",
    "RedactingEvidence",
    "PluginError",
    "PortfolioOrderFallback",
    "PromptTemplate",
    "Provider",
    "REJECTED",
    "RepairPolicy",
    "Registry",
    "RetryPolicy",
    "Run",
    "RunContext",
    "SessionResult",
    "SessionRunner",
    "ScenarioPlugin",
    "TierTransition",
    "VerificationEvent",
    "Violation",
    "VoteWindowFallback",
    "build_run",
    "default_registry",
    "load_config",
]
