"""Plugin registry: programmatic factories plus Python entry points."""

from __future__ import annotations

import importlib.metadata
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .errors import PluginError

KINDS = (
    "scenario",
    "provider",
    "heuristic",
    "model_policy",
    "autoscaler",
    "repair",
    "fallback",
    "intent",
    "context",
    "memory",
    "evidence",
    "verifier",
)

ENTRY_POINT_GROUPS = {
    "scenario": "lucido.scenarios",
    "provider": "lucido.providers",
    "heuristic": "lucido.heuristics",
    "model_policy": "lucido.model_policies",
    "autoscaler": "lucido.autoscalers",
    "repair": "lucido.repairs",
    "fallback": "lucido.fallback",
    "intent": "lucido.intent",
    "context": "lucido.context",
    "memory": "lucido.memory",
    "evidence": "lucido.evidence",
    "verifier": "lucido.verifiers",
}
CONTEXT_STAGES = ("filter", "structurer", "formatter", "vocabulary", "template", "composer")

Factory = Callable[[Mapping[str, Any]], Any]


class _EntryPointFactory:
    def __init__(self, entry_point: Any) -> None:
        self.entry_point = entry_point

    def __call__(self, config: Mapping[str, Any]) -> Any:
        loaded = self.entry_point.load()
        if isinstance(loaded, type) or callable(loaded):
            return loaded(config)
        return loaded

    @property
    def origin(self) -> str:
        distribution = getattr(self.entry_point, "dist", None)
        name = getattr(distribution, "name", None) or getattr(
            distribution, "metadata", {}
        ).get("Name", "entry-point")
        return f"entry-point:{name}"


class Registry:
    def __init__(self) -> None:
        self._factories: Dict[str, Dict[str, Tuple[Factory, str]]] = {
            kind: {} for kind in KINDS
        }

    def register(
        self,
        kind: str,
        name: str,
        factory: Factory,
        *,
        replace: bool = False,
    ) -> None:
        if kind not in self._factories:
            raise PluginError(f"unknown plugin kind {kind!r}; expected {list(KINDS)}")
        if not name:
            raise PluginError("plugin name must not be empty")
        existing = self._factories[kind].get(name)
        if existing is not None and not replace:
            raise PluginError(f"{kind} plugin {name!r} is already registered")
        self._factories[kind][name] = (factory, "programmatic")

    def names(self, kind: Optional[str] = None) -> Sequence[str]:
        if kind is None:
            return tuple(
                sorted(name for group in self._factories.values() for name in group)
            )
        return tuple(sorted(self._factories[kind]))

    def get(self, kind: str, name: str) -> Factory:
        try:
            return self._factories[kind][name][0]
        except KeyError as exc:
            raise PluginError(
                f"unknown {kind} plugin {name!r}; available: "
                f"{sorted(self._factories[kind])}"
            ) from exc

    def origin(self, kind: str, name: str) -> str:
        return self._factories[kind][name][1]

    def create(self, kind: str, name: str, config: Mapping[str, Any] | None = None) -> Any:
        factory = self.get(kind, name)
        try:
            return factory(dict(config or {}))
        except PluginError:
            raise
        except Exception as exc:
            raise PluginError(
                f"could not create {kind} plugin {name!r}: {exc}"
            ) from exc

    def discover(self) -> None:
        for kind, group in ENTRY_POINT_GROUPS.items():
            for entry_point in _entry_points(group):
                if entry_point.name in self._factories[kind]:
                    continue
                self._factories[kind][entry_point.name] = (
                    _EntryPointFactory(entry_point),
                    f"entry-point:{_dist_name(entry_point)}",
                )

    def listing(self) -> List[Tuple[str, str, str]]:
        return [
            (kind, name, self._factories[kind][name][1])
            for kind in KINDS
            for name in sorted(self._factories[kind])
        ]


def _entry_points(group: str) -> Sequence[Any]:
    try:
        entry_points = importlib.metadata.entry_points()
        if hasattr(entry_points, "select"):
            return tuple(entry_points.select(group=group))
        return tuple(entry_points.get(group, ()))
    except Exception:  # pragma: no cover - metadata backend failure
        return ()


def _dist_name(entry_point: Any) -> str:
    distribution = getattr(entry_point, "dist", None)
    if distribution is None:
        return "entry-point"
    name = getattr(distribution, "name", None)
    if name:
        return str(name)
    metadata = getattr(distribution, "metadata", None)
    try:
        return str(metadata["Name"])
    except Exception:
        return "entry-point"


def default_registry(*, discover: bool = True) -> Registry:
    from .autoscaling import AsymmetricAutoscaler
    from .context import (
        CommonWordVocabulary,
        DatFormatter,
        DefaultPromptComposer,
        DefaultPromptTemplate,
        DefaultTemplatePolicy,
        IdentityVocabulary,
        JsonFormatter,
        NlFormatter,
        ProgressiveDisclosureStructurer,
        RagFilter,
        RawFilter,
        ToonFormatter,
        TopologySlicingFilter,
        YamlFormatter,
    )
    from .evidence import (
        EvidenceVerifier,
        JsonlEvidence,
        NoopEvidence,
        RedactingEvidence,
    )
    from .fallback import PortfolioOrderFallback, VoteWindowFallback
    from .memory import InMemoryMemory, NullMemory
    from .policies import AbortOnFailure, RetryPolicy
    from .providers import OllamaProvider, OpenAICompatibleProvider
    from .testing import FakeProvider

    registry = Registry()
    for name, factory in (
        ("fake", FakeProvider),
        ("ollama", OllamaProvider),
        ("openai", OpenAICompatibleProvider),
    ):
        registry.register("provider", name, factory)
    for name, factory in (
        ("abort", AbortOnFailure),
        ("retry", RetryPolicy),
    ):
        registry.register("model_policy", name, factory)
    registry.register("autoscaler", "asymmetric", AsymmetricAutoscaler)
    for name, factory in (
        ("vote_window", VoteWindowFallback),
        ("portfolio_order", PortfolioOrderFallback),
    ):
        registry.register("fallback", name, factory)
    for name, factory in (
        ("in_memory", InMemoryMemory),
        ("null", NullMemory),
    ):
        registry.register("memory", name, factory)
    for name, factory in (
        ("jsonl", JsonlEvidence),
        ("redacted_jsonl", RedactingEvidence),
        ("noop", NoopEvidence),
    ):
        registry.register("evidence", name, factory)
    registry.register("verifier", "default", EvidenceVerifier)

    for name, factory in (
        ("filter:raw", RawFilter),
        ("filter:rag", RagFilter),
        ("filter:topology_slicing", TopologySlicingFilter),
        ("structurer:progressive_disclosure", ProgressiveDisclosureStructurer),
        ("formatter:json", JsonFormatter),
        ("formatter:yaml", YamlFormatter),
        ("formatter:toon", ToonFormatter),
        ("formatter:dat", DatFormatter),
        ("formatter:nl", NlFormatter),
        ("vocabulary:common_words", CommonWordVocabulary),
        ("vocabulary:identity", IdentityVocabulary),
        ("template:default", DefaultPromptTemplate),
        ("composer:default", DefaultPromptComposer),
    ):
        registry.register("context", name, factory)
    registry.register("context", "policy:default", DefaultTemplatePolicy)
    if discover:
        registry.discover()
    return registry
