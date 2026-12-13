"""Reference IntentPolicy: keyword-based free-text resolution.

This is an example, not a core heuristic. Real deployments should replace it
with their own parser or model-backed policy.
"""

from __future__ import annotations

from typing import Any, Mapping

from lucido.errors import IntentResolutionError
from lucido.types import Intent

_SPECS = {
    "latency": (
        ("latency", "delay", "fast", "responsive"),
        "Place the request on the feasible resource with the lowest delay.",
        {"objective": "minimize latency_ms", "direction": "lower is better"},
    ),
    "cost": (
        ("cost", "cheap", "budget", "efficient"),
        "Use the least expensive feasible resource.",
        {"objective": "minimize cost", "direction": "lower is better"},
    ),
    "balance": (
        ("balance", "even", "spread", "utilization"),
        "Spread load evenly across the feasible resources.",
        {"objective": "balance utilization", "direction": "closer to even is better"},
    ),
    "resilience": (
        ("resilience", "failover", "survive", "robust"),
        "Prefer feasible resources that preserve failover headroom.",
        {"objective": "maximize failover headroom", "direction": "higher is better"},
    ),
    "throughput": (
        ("throughput", "bandwidth", "capacity"),
        "Maximize delivered throughput within hard capacities.",
        {"objective": "maximize throughput", "direction": "higher is better"},
    ),
}


class KeywordIntentPolicy:
    name = "keyword_intents"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def resolve(self, text: str) -> Intent:
        lowered = str(text).lower()
        for name, (keywords, description, parameters) in _SPECS.items():
            if any(keyword in lowered for keyword in keywords):
                return Intent(name, description, dict(parameters))
        raise IntentResolutionError(
            f"cannot resolve intent from {text!r}; expected one of "
            f"{sorted(_SPECS)} keywords"
        )
