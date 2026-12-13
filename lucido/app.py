"""Plug-and-play, single-decision interface for network integrations."""

from __future__ import annotations

import json
import warnings
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from .autoscaling import AsymmetricAutoscaler
from .context import ContextPipeline
from .context.templates import DefaultPromptTemplate, DefaultTemplatePolicy
from .engine import DecisionEngine
from .errors import ConfigError, ParseError, PluginError
from .evidence.records import summarize_decisions
from .evidence.store import JsonlEvidence
from .fallback import VoteWindowFallback
from .memory import InMemoryMemory
from .policies import AbortOnFailure
from .types import (
    Action,
    Decision,
    Entity,
    Intent,
    IntentScore,
    ModelDecision,
    RunContext,
    VerificationEvent,
)

UNCONSTRAINED_ACTION_SCHEMA: Mapping[str, Any] = {
    "type": "object",
    "required": ["name", "parameters"],
    "properties": {
        "name": {"type": "string"},
        "parameters": {"type": "object", "additionalProperties": True},
    },
    "additionalProperties": False,
}


def _intent(value: Intent | str) -> Intent:
    if isinstance(value, Intent):
        return value
    if isinstance(value, str) and value.strip():
        return Intent(name="operator", description=value)
    raise ConfigError("intent must be a non-empty string or Intent")


def _state_mapping(state: Any) -> Mapping[str, Any]:
    if isinstance(state, Mapping):
        return dict(state)
    for method_name in ("model_dump", "to_dict", "dict"):
        method = getattr(state, method_name, None)
        if callable(method):
            value = method()
            if isinstance(value, Mapping):
                return dict(value)
    raise ConfigError(
        "network state must be a mapping or expose model_dump()/to_dict()"
    )


def _action(value: Any) -> Action:
    if isinstance(value, Action):
        return value
    raise PluginError("network callbacks must return Action or None")


def _fallback_items(
    fallbacks: Mapping[str, Any] | Sequence[Any],
) -> tuple[tuple[str, Any], ...]:
    if isinstance(fallbacks, (str, bytes)):
        raise ConfigError("fallbacks must be a mapping or sequence of strategies")
    if isinstance(fallbacks, Mapping):
        items = tuple((str(name), strategy) for name, strategy in fallbacks.items())
    elif isinstance(fallbacks, Sequence):
        items = tuple(
            (str(getattr(strategy, "name", "")), strategy) for strategy in fallbacks
        )
    else:
        raise ConfigError("fallbacks must be a mapping or sequence of strategies")
    if not items or any(not name for name, _ in items):
        raise ConfigError("fallbacks must contain at least one named strategy")
    if len({name for name, _ in items}) != len(items):
        raise ConfigError("fallback strategy names must be unique")
    return items


class _CallableHeuristic:
    def __init__(self, name: str, strategy: Any) -> None:
        self.name = name
        self.strategy = strategy
        if not callable(getattr(strategy, "propose", None)) and not callable(strategy):
            raise ConfigError(f"fallback {name!r} must be callable or implement propose()")
        self.description = str(
            getattr(strategy, "description", None)
            or getattr(strategy, "__doc__", None)
            or name
        ).strip()

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        propose = getattr(self.strategy, "propose", None)
        result = propose(view, entity) if callable(propose) else self.strategy(view)
        return _action(result)


class _CallableRepair:
    def __init__(self, recovery: Any) -> None:
        if not callable(recovery):
            raise ConfigError("recovery must be callable or implement repair()")
        self.recovery = recovery

    def repair(
        self,
        *,
        entity: Entity,
        view: Mapping[str, Any],
        action: Action,
        verification: VerificationEvent,
    ) -> Optional[Action]:
        method = getattr(self.recovery, "repair", None)
        if callable(method):
            result = method(
                entity=entity,
                view=view,
                action=action,
                verification=verification,
            )
        else:
            result = self.recovery(view, action, verification)
        return None if result is None else _action(result)


class _CallableIntentScorer:
    def __init__(self, scorer: Callable[..., IntentScore], state: Any, intent: Intent):
        self.scorer = scorer
        self.state = state
        self.intent = intent

    def score(self, entity: Entity, action: Action) -> IntentScore:
        result = self.scorer(self.state, action, self.intent)
        if not isinstance(result, IntentScore):
            raise PluginError("intent_scorer must return IntentScore")
        return result


class _NetworkCallbacks:
    """Adapts explicit state and callbacks to the low-level scenario contract."""

    name = "network"

    def __init__(
        self,
        *,
        network_state: Any,
        state_view: Mapping[str, Any],
        validate: Callable[[Any, Action], VerificationEvent],
        apply: Callable[[Any, Action], Any],
        action_schema: Mapping[str, Any] | Callable[[Mapping[str, Any]], Mapping[str, Any]],
        parse_action: Optional[Callable[[Mapping[str, Any]], Action]],
        intent_scorer: Any,
        fallback_names: Sequence[str],
        allow_unconstrained: bool,
    ) -> None:
        self.original_state = network_state
        self.state = state_view
        self.validate_action = validate
        self.apply_action = apply
        self._action_schema = action_schema
        self._parse_action = parse_action
        self.intent_scorer = intent_scorer
        self._fallback_names = tuple(fallback_names)
        self.allow_unconstrained = allow_unconstrained

    def reset(self, seed: int = 0) -> None:
        return None

    def entities(self) -> Sequence[Entity]:
        return ()

    def view(self, entity: Entity) -> Mapping[str, Any]:
        return self.state

    def action_schema(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        action_schema = (
            self._action_schema(view)
            if callable(self._action_schema)
            else self._action_schema
        )
        if not isinstance(action_schema, Mapping):
            raise ConfigError("action_schema must return a JSON Schema object")
        if (
            not self.allow_unconstrained
            and action_schema == UNCONSTRAINED_ACTION_SCHEMA
        ):
            raise ConfigError(
                "a domain-restricted action_schema is required by default; set "
                "allow_unconstrained=True to opt out"
            )
        return {
            "type": "object",
            "required": ["primary_decision", "heuristic_vote", "reasoning"],
            "properties": {
                "primary_decision": dict(action_schema),
                "heuristic_vote": {
                    "type": "string",
                    "enum": list(self._fallback_names),
                },
                "reasoning": {"type": "string"},
            },
            "additionalProperties": False,
        }

    def parse(self, raw: str) -> ModelDecision:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ParseError(f"invalid JSON: {exc}") from exc
        if not isinstance(payload, Mapping):
            raise ParseError("model output must be a JSON object")
        primary = payload.get("primary_decision")
        if not isinstance(primary, Mapping):
            raise ParseError("primary_decision must be an object")

        if self._parse_action is not None:
            action = self._parse_action(primary)
        else:
            name = primary.get("name")
            parameters = primary.get("parameters", {})
            if not isinstance(name, str) or not name:
                raise ParseError("primary_decision.name must be a non-empty string")
            if not isinstance(parameters, Mapping):
                raise ParseError("primary_decision.parameters must be an object")
            action = Action(name, dict(parameters))
        if not isinstance(action, Action):
            raise ParseError("parse_action must return Action")

        vote = payload.get("heuristic_vote")
        reasoning = payload.get("reasoning", "")
        if not isinstance(vote, str):
            raise ParseError("heuristic_vote must be a string")
        if not isinstance(reasoning, str):
            raise ParseError("reasoning must be a string")
        return ModelDecision(action, vote, reasoning)

    def check(self, entity: Entity, action: Action) -> VerificationEvent:
        result = self.validate_action(self.original_state, action)
        if not isinstance(result, VerificationEvent):
            raise PluginError("validate must return VerificationEvent")
        return result

    def apply(self, entity: Entity, action: Action) -> None:
        self.apply_action(self.original_state, action)


class Lucido:
    """Apply LUCIDO's verified decision loop to an explicit network snapshot.

    The operator intent is persistent by default. Pass ``intent=`` to
    :meth:`decide` for a one-off override, or use :meth:`set_intent` to change
    the default for subsequent decisions.
    """

    def __init__(
        self,
        *,
        intent: Intent | str,
        validate: Callable[[Any, Action], VerificationEvent],
        apply: Callable[[Any, Action], Any],
        fallbacks: Mapping[str, Any] | Sequence[Any],
        provider: Any = None,
        model_tiers: Optional[Sequence[Any]] = None,
        recovery: Any = None,
        action_schema: Optional[
            Mapping[str, Any] | Callable[[Mapping[str, Any]], Mapping[str, Any]]
        ] = None,
        allow_unconstrained: bool = False,
        parse_action: Optional[Callable[[Mapping[str, Any]], Action]] = None,
        prompt_template: Any = None,
        context: Any = None,
        intent_scorer: Any = None,
        fallback_policy: Any = None,
        autoscaler: Any = None,
        autoscaler_config: Optional[Mapping[str, Any]] = None,
        model_policy: Any = None,
        memory: Any = None,
        evidence: Any = None,
        evidence_dir: str | Path = "lucido-runs",
        on_intent_drift: str = "observe",
        drift_margin: float = 0.0,
        max_attempts: int = 3,
        history_window: int = 1000,
        network_name: str = "network",
    ) -> None:
        if not callable(validate):
            raise ConfigError("validate must be callable")
        if not callable(apply):
            raise ConfigError("apply must be callable")
        if intent_scorer is not None and not callable(
            getattr(intent_scorer, "score", None)
        ) and not callable(intent_scorer):
            raise ConfigError(
                "intent_scorer must implement score() or be callable"
            )
        if model_tiers is None:
            if provider is None:
                raise ConfigError("provide provider or model_tiers")
            if autoscaler is not None or autoscaler_config is not None:
                raise ConfigError("autoscaling requires model_tiers")
            self.model_tiers: Optional[tuple[Any, ...]] = None
            self.provider = provider
            self.autoscaler = None
        else:
            if isinstance(model_tiers, (str, bytes)) or not isinstance(
                model_tiers, Sequence
            ):
                raise ConfigError("model_tiers must be a sequence of providers")
            self.model_tiers = tuple(model_tiers)
            if not self.model_tiers:
                raise ConfigError("model_tiers must contain at least one provider")
            if provider is not None:
                raise ConfigError("provide provider or model_tiers, not both")
            if autoscaler is not None and autoscaler_config is not None:
                raise ConfigError("provide autoscaler or autoscaler_config, not both")
            self.provider = self.model_tiers[0]
            if autoscaler is not None:
                self.autoscaler = autoscaler
            else:
                self.autoscaler = AsymmetricAutoscaler(
                    autoscaler_config,
                    tier_count=len(self.model_tiers),
                )

        self.intent = _intent(intent)
        self.validate = validate
        self.apply_action = apply
        self.fallback_items = _fallback_items(fallbacks)
        self.fallbacks = tuple(
            _CallableHeuristic(name, strategy) for name, strategy in self.fallback_items
        )
        self.recovery = (
            _CallableRepair(recovery)
            if recovery is not None and not callable(getattr(recovery, "repair", None))
            else recovery
        )
        if not allow_unconstrained and (
            action_schema is None or action_schema == UNCONSTRAINED_ACTION_SCHEMA
        ):
            raise ConfigError(
                "a domain-restricted action_schema is required by default; set "
                "allow_unconstrained=True to opt out"
            )
        if allow_unconstrained and (
            action_schema is None or action_schema == UNCONSTRAINED_ACTION_SCHEMA
        ):
            warnings.warn(
                "using LUCIDO's open action schema increases the chance of "
                "invalid or hallucinated actions",
                RuntimeWarning,
                stacklevel=2,
            )
        self.allow_unconstrained = bool(allow_unconstrained)
        self.action_schema = (
            action_schema
            if action_schema is not None
            else UNCONSTRAINED_ACTION_SCHEMA
        )
        self.parse_action = parse_action
        self.intent_scorer = intent_scorer
        self.fallback_policy = fallback_policy or VoteWindowFallback()
        self.model_policy = model_policy or AbortOnFailure()
        self.memory = memory or InMemoryMemory()
        self.evidence = (
            evidence
            if evidence is not None
            else JsonlEvidence({"path": str(evidence_dir), "prompt_storage": "hash"})
        )
        self.on_intent_drift = on_intent_drift
        self.drift_margin = float(drift_margin)
        self.max_attempts = int(max_attempts)
        self.history_window = int(history_window)
        self.network_name = str(network_name)
        if not self.network_name.strip():
            raise ConfigError("network_name must be a non-empty string")

        template = self._prompt_template(prompt_template)
        if context is not None and template is not None:
            if not isinstance(context, ContextPipeline):
                raise ConfigError(
                    "a custom prompt_template can only be combined with ContextPipeline"
                )
            self.context = ContextPipeline(
                filter=context.filter,
                structurer=context.structurer,
                formatter=context.formatter,
                vocabulary=context.vocabulary,
                template_policy=DefaultTemplatePolicy({"template": template}),
                composer=context.composer,
            )
        elif context is not None:
            self.context = context
        elif template is not None:
            self.context = ContextPipeline(
                template_policy=DefaultTemplatePolicy({"template": template})
            )
        else:
            self.context = ContextPipeline()

    @property
    def default_intent(self) -> Intent:
        return self.intent

    def set_intent(self, intent: Intent | str) -> None:
        """Change the default operator intent for future decisions."""
        self.intent = _intent(intent)

    def decide(
        self,
        *,
        state: Any,
        intent: Intent | str | None = None,
        entity_id: Optional[str] = None,
        seed: int = 0,
        run_key: Optional[str] = None,
    ) -> Decision:
        """Generate, verify, recover if needed, and apply one decision."""
        state_view = _state_mapping(state)
        selected_intent = self.intent if intent is None else _intent(intent)
        intent_scorer = self.intent_scorer
        if intent_scorer is not None and not callable(
            getattr(intent_scorer, "score", None)
        ):
            intent_scorer = _CallableIntentScorer(
                intent_scorer, state, selected_intent
            )
        entity = Entity(entity_id or f"decision-{uuid4().hex[:12]}")
        scenario = _NetworkCallbacks(
            network_state=state,
            state_view=state_view,
            validate=self.validate,
            apply=self.apply_action,
            action_schema=self.action_schema,
            parse_action=self.parse_action,
            intent_scorer=intent_scorer,
            fallback_names=[name for name, _ in self.fallback_items],
            allow_unconstrained=self.allow_unconstrained,
        )
        key = run_key or self._new_run_key()
        run_config = {
            "framework": "lucido",
            "intent": selected_intent.to_dict(),
            "fallbacks": [item.name for item in self.fallbacks],
            "adaptive_tiers": bool(self.model_tiers),
        }
        engine = DecisionEngine(
            scenario=scenario,
            provider=self.provider,
            portfolio=self.fallbacks,
            context=self.context,
            fallback_policy=self.fallback_policy,
            repairer=self.recovery,
            model_tiers=self.model_tiers,
            autoscaler=self.autoscaler,
            memory=self.memory,
            evidence=self.evidence,
            model_policy=self.model_policy,
            intent_scorer=intent_scorer,
            on_intent_drift=self.on_intent_drift,
            drift_margin=self.drift_margin,
            max_attempts=self.max_attempts,
            history_window=self.history_window,
            prompt_storage=str(getattr(self.evidence, "prompt_storage", "hash")),
            run_key=key,
            config={**run_config, "seed": int(seed)},
        )
        engine.seed = int(seed)
        self.evidence.start_run(
            RunContext(
                run_key=key,
                scenario=self.network_name,
                seed=int(seed),
                config={**run_config, "seed": int(seed)},
            )
        )
        try:
            decision = engine.decide(entity, selected_intent)
            self.evidence.finalize(summarize_decisions([decision]))
            return decision
        except Exception:
            close = getattr(self.evidence, "close", None)
            if callable(close):
                close()
            raise

    @staticmethod
    def _prompt_template(template: Any) -> Any:
        if template is None:
            return None
        if isinstance(template, str):
            return DefaultPromptTemplate({"text": template})
        if callable(getattr(template, "render", None)):
            return template
        raise ConfigError("prompt_template must be text or implement render(values)")

    @staticmethod
    def _new_run_key() -> str:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        return f"lucido__{timestamp}__{uuid4().hex[:8]}"
