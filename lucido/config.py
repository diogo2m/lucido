"""Build a runnable session from an opaque configuration mapping."""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from .context import ContextPipeline
from .engine import DecisionEngine
from .errors import ConfigError
from .registry import Registry, default_registry
from .session import SessionRunner
from .types import Intent


@dataclass
class Run:
    engine: DecisionEngine
    runner: SessionRunner
    intent: Intent


def load_config(path: Path | str) -> Mapping[str, Any]:
    """Load JSON, or a Python file exposing ``build()`` or ``CONFIG``."""

    path = Path(path)
    if path.suffix == ".json":
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError(f"cannot read config {path}: {exc}") from exc
        if not isinstance(value, Mapping):
            raise ConfigError("config file must contain a JSON object")
        return value

    if not path.exists():
        raise ConfigError(f"config file not found: {path}")
    spec = importlib.util.spec_from_file_location("lucido_user_config", path)
    if spec is None or spec.loader is None:
        raise ConfigError(f"cannot import config {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["lucido_user_config"] = module
    spec.loader.exec_module(module)
    build = getattr(module, "build", None)
    if callable(build):
        value = build()
    else:
        value = getattr(module, "CONFIG", None)
    if not isinstance(value, Mapping):
        raise ConfigError(f"{path} must define build() -> mapping or CONFIG mapping")
    return value


def build_run(
    config: Mapping[str, Any], *, registry: Optional[Registry] = None
) -> Run:
    registry = registry or default_registry()
    config = dict(config)
    config.setdefault("seed", 0)

    if "scenario" not in config:
        raise ConfigError("config must declare a scenario")
    scenario = _resolve(registry, "scenario", config["scenario"])
    model_tier_specs = config.get("model_tiers")
    if model_tier_specs is None:
        if config.get("autoscaler") is not None:
            raise ConfigError("autoscaler requires model_tiers")
        provider = _resolve(registry, "provider", config.get("provider", "fake"))
        model_tiers = None
        autoscaler = None
    else:
        if "provider" in config:
            raise ConfigError("use model_tiers instead of provider when autoscaling")
        if isinstance(model_tier_specs, (str, bytes)) or not isinstance(
            model_tier_specs, Sequence
        ):
            raise ConfigError("model_tiers must be a non-empty list of provider specs")
        model_tiers = [
            _resolve(registry, "provider", item) for item in model_tier_specs
        ]
        if not model_tiers:
            raise ConfigError("model_tiers must contain at least one provider")
        provider = model_tiers[0]
        autoscaler = _build_autoscaler(
            config.get("autoscaler"), len(model_tiers), registry
        )

    declared = config.get("heuristics", ())
    if isinstance(declared, str):
        declared = [declared]
    heuristics = [_resolve(registry, "heuristic", item) for item in declared]
    if not heuristics:
        raise ConfigError("config must declare at least one heuristic")

    context = _build_context(config.get("context"), registry)
    fallback_policy = _resolve(
        registry, "fallback", config.get("fallback", "vote_window")
    )
    memory = _resolve(registry, "memory", config.get("memory", "in_memory"))
    model_policy = _resolve(
        registry, "model_policy", config.get("model_policy", "abort")
    )
    repairer = (
        _resolve(registry, "repair", config["repair"])
        if config.get("repair") is not None
        else None
    )
    prompt_storage = str(config.get("prompt_storage", "hash"))
    evidence = _build_evidence(config.get("evidence"), registry, prompt_storage)
    prompt_storage = str(getattr(evidence, "prompt_storage", prompt_storage))
    intent_policy = (
        _resolve(registry, "intent", config["intent_policy"])
        if config.get("intent_policy") is not None
        else None
    )
    intent = _build_intent(config.get("intent"), intent_policy)

    engine = DecisionEngine(
        scenario=scenario,
        provider=provider,
        portfolio=heuristics,
        context=context,
        fallback_policy=fallback_policy,
        repairer=repairer,
        model_tiers=model_tiers,
        autoscaler=autoscaler,
        memory=memory,
        evidence=evidence,
        model_policy=model_policy,
        on_intent_drift=str(config.get("on_intent_drift", "observe")),
        drift_margin=float(config.get("drift_margin", 0.0)),
        max_attempts=int(config.get("max_attempts", 3)),
        history_window=int(config.get("history_window", 1000)),
        prompt_storage=prompt_storage,
        run_key=str(config.get("run_key", "local")),
        config=config,
    )
    runner = SessionRunner(
        engine,
        intent,
        seed=int(config["seed"]),
        max_decisions=(
            int(config["max_decisions"]) if config.get("max_decisions") is not None else None
        ),
        run_key=config.get("run_key"),
    )
    return Run(engine=engine, runner=runner, intent=intent)


def _build_autoscaler(spec: Any, tier_count: int, registry: Registry) -> Any:
    if spec is None:
        spec = "asymmetric"
    if isinstance(spec, str):
        name = spec
        options: dict[str, Any] = {}
    elif isinstance(spec, Mapping):
        name = str(spec.get("plugin") or spec.get("name") or "asymmetric")
        if "plugin" in spec or "name" in spec:
            nested = spec.get("config") or {}
            if not isinstance(nested, Mapping):
                raise ConfigError("autoscaler.config must be an object")
            options = dict(nested)
        else:
            options = dict(spec)
    else:
        return spec
    options["tier_count"] = tier_count
    return registry.create("autoscaler", name, options)


def _resolve(registry: Registry, kind: str, spec: Any) -> Any:
    if isinstance(spec, str):
        return registry.create(kind, spec, {})
    if isinstance(spec, Mapping):
        name = spec.get("plugin") or spec.get("name")
        if not name:
            raise ConfigError(
                f"{kind} specification must declare 'plugin' or be a plugin instance"
            )
        return registry.create(kind, str(name), spec.get("config") or {})
    if spec is None:
        raise ConfigError(f"missing {kind} specification")
    return spec


def _stage(
    registry: Registry, stage: str, spec: Any, default: str
) -> Any:
    if spec is None:
        spec = default
    if isinstance(spec, str) and ":" not in spec:
        spec = f"{stage}:{spec}"
    elif isinstance(spec, Mapping):
        name = spec.get("plugin") or spec.get("name")
        if not name:
            raise ConfigError(f"context.{stage} must declare a plugin")
        name = str(name)
        if ":" not in name:
            name = f"{stage}:{name}"
        return registry.create("context", name, spec.get("config") or {})
    if isinstance(spec, str):
        return registry.create("context", spec, {})
    return spec


def _build_context(spec: Any, registry: Registry) -> ContextPipeline:
    if spec is None:
        return ContextPipeline()
    if isinstance(spec, ContextPipeline):
        return spec
    if not isinstance(spec, Mapping):
        raise ConfigError("context must be a mapping or ContextPipeline")
    return ContextPipeline(
        filter=_stage(registry, "filter", spec.get("filter"), "filter:raw"),
        structurer=_stage(
            registry, "structurer", spec.get("structurer"), "structurer:progressive_disclosure"
        ),
        formatter=_stage(registry, "formatter", spec.get("formatter"), "formatter:dat"),
        vocabulary=_stage(
            registry, "vocabulary", spec.get("vocabulary"), "vocabulary:common_words"
        ),
        template_policy=_stage(registry, "policy", spec.get("policy"), "policy:default"),
        composer=_stage(registry, "composer", spec.get("composer"), "composer:default"),
    )


def _build_evidence(
    spec: Any, registry: Registry, prompt_storage: str
) -> Any:
    if spec is None:
        spec = {"plugin": "jsonl", "config": {"path": "runs"}}
    if isinstance(spec, Mapping):
        spec = dict(spec)
        if str(spec.get("plugin", "jsonl")) == "jsonl":
            inner = dict(spec.get("config") or {})
            inner.setdefault("prompt_storage", prompt_storage)
            spec["config"] = inner
    return _resolve(registry, "evidence", spec)


def _build_intent(spec: Any, policy: Any = None) -> Intent:
    if isinstance(spec, Intent):
        return spec
    if isinstance(spec, str):
        if policy is not None:
            return policy.resolve(spec)
        return Intent(name=spec)
    if not isinstance(spec, Mapping):
        raise ConfigError("config must declare a structured intent")
    if "name" not in spec:
        raise ConfigError("intent must declare a name")
    return Intent(
        name=str(spec["name"]),
        description=str(spec.get("description", "")),
        parameters=dict(spec.get("parameters") or {}),
    )
