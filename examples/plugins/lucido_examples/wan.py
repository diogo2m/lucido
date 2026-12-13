"""Illustrative WAN traffic-engineering example.

Split a commodity across candidate paths. Path structure, non-negative splits,
and the unit-sum constraint are hard structural rules; link capacity is a hard
capacity invariant; balance is the soft intent.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping

from lucido.errors import ParseError
from lucido.types import (
    Action,
    Entity,
    HallucinationType,
    IntentScore,
    ModelDecision,
    VerificationEvent,
    Violation,
)

LINKS = {
    "a-b": {"cap_gbps": 30.0, "load_gbps": 8.0},
    "b-d": {"cap_gbps": 30.0, "load_gbps": 8.0},
    "a-c": {"cap_gbps": 24.0, "load_gbps": 6.0},
    "c-d": {"cap_gbps": 24.0, "load_gbps": 6.0},
    "b-c": {"cap_gbps": 18.0, "load_gbps": 4.0},
}

PATHS = {
    "p1": {"links": ("a-b", "b-d"), "delay_ms": 6.0},
    "p2": {"links": ("a-c", "c-d"), "delay_ms": 9.0},
    "p3": {"links": ("a-b", "b-c", "c-d"), "delay_ms": 12.0},
}

FLOWS = (("flow-1", 8.0), ("flow-2", 9.0), ("flow-3", 6.0))

HEURISTICS = ("wan_equal_split", "wan_lowest_delay", "wan_headroom")


class WANIntentScorer:
    def score(self, entity: Entity, action: Action) -> IntentScore:
        splits = dict(action.parameters.get("splits") or {})
        positive = [float(value) for value in splits.values() if float(value) > 0.0]
        share = max(positive) if positive else 1.0
        ideal = 1.0 / max(1, len(PATHS))
        balance = max(0.0, min(1.0, (1.0 - share) / max(1e-9, 1.0 - ideal)))
        value = balance * (0.5 if share > 0.5 else 1.0)
        return IntentScore(
            value,
            {"max_path_share": float(share), "balance": float(balance)},
        )


class WANScenario:
    name = "wan_te"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})
        self.intent_scorer = WANIntentScorer()
        self.links: Dict[str, Dict[str, float]] = {}
        self._entities: List[Entity] = []

    def reset(self, seed: int = 0) -> None:
        self.links = {link_id: dict(values) for link_id, values in LINKS.items()}
        self._entities = [
            Entity(flow_id, {"volume_gbps": volume})
            for flow_id, volume in FLOWS
        ]

    def entities(self) -> List[Entity]:
        return list(self._entities)

    def view(self, entity: Entity) -> Mapping[str, Any]:
        volumes = [link["load_gbps"] / link["cap_gbps"] for link in self.links.values()]
        volume = float(entity.attributes["volume_gbps"])
        return {
            "summary": {
                "flow_id": entity.entity_id,
                "volume_gbps": volume,
                "network_avg_utilization": round(100.0 * sum(volumes) / len(volumes), 1),
                "max_link_saturation": round(100.0 * max(volumes), 1),
            },
            "detail": {
                "paths": [
                    {
                        "path_id": path_id,
                        "hops": " -> ".join(PATHS[path_id]["links"]),
                        "delay_ms": PATHS[path_id]["delay_ms"],
                        "free_headroom_gbps": round(
                            min(
                                self.links[link]["cap_gbps"] - self.links[link]["load_gbps"]
                                for link in PATHS[path_id]["links"]
                            ),
                            3,
                        ),
                    }
                    for path_id in PATHS
                ]
            },
        }

    def action_schema(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        return {
            "type": "object",
            "required": ["primary_decision", "heuristic_vote", "reasoning"],
            "properties": {
                "primary_decision": {
                    "type": "object",
                    "required": ["splits"],
                    "properties": {
                        "splits": {
                            "type": "object",
                            "required": list(PATHS),
                            "properties": {
                                path_id: {"type": "number"}
                                for path_id in PATHS
                            },
                        }
                    },
                },
                "heuristic_vote": {"type": "string", "enum": list(HEURISTICS)},
                "reasoning": {"type": "string"},
            },
        }

    def parse(self, raw: str) -> ModelDecision:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ParseError(f"invalid JSON: {exc}") from exc
        primary = payload.get("primary_decision") if isinstance(payload, dict) else None
        splits = primary.get("splits") if isinstance(primary, dict) else None
        if not isinstance(splits, dict) or not splits:
            raise ParseError("primary_decision.splits is required")
        result: Dict[str, float] = {}
        for path_id, value in splits.items():
            if path_id not in PATHS:
                raise ParseError(f"unknown path {path_id!r}")
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ParseError(f"split for {path_id} must be numeric")
            if float(value) < 0.0 or float(value) > 1.0:
                raise ParseError(f"split for {path_id} is outside [0, 1]")
            result[str(path_id)] = float(value)
        if abs(sum(result.values()) - 1.0) > 1e-6:
            raise ParseError(f"splits sum to {sum(result.values())}, not 1.0")
        vote = payload.get("heuristic_vote")
        if not isinstance(vote, str):
            raise ParseError("heuristic_vote is required")
        reasoning = payload.get("reasoning", "")
        if not isinstance(reasoning, str):
            raise ParseError("reasoning must be a string")
        return ModelDecision(Action("split", {"splits": result}), vote, reasoning)

    def check(self, entity: Entity, action: Action) -> VerificationEvent:
        splits = action.parameters.get("splits")
        if not isinstance(splits, Mapping) or not splits:
            return VerificationEvent.failed(
                (
                    Violation(
                        HallucinationType.SYNTACTIC_INTERFACE,
                        "syn.schema_domain",
                        "splits must be a non-empty object",
                    ),
                )
            )
        violations: List[Violation] = []
        total = 0.0
        for path_id, value in splits.items():
            if path_id not in PATHS:
                violations.append(
                    Violation(
                        HallucinationType.TOPOLOGICAL_STRUCTURAL,
                        "top.unknown_entity",
                        f"unknown path {path_id!r}",
                    )
                )
                continue
            fraction = float(value)
            if fraction < 0.0 or fraction > 1.0:
                violations.append(
                    Violation(
                        HallucinationType.TOPOLOGICAL_STRUCTURAL,
                        "top.route_arc",
                        f"split {path_id}={fraction} is outside [0, 1]",
                    )
                )
            total += fraction
        if not violations and abs(total - 1.0) > 1e-6:
            violations.append(
                Violation(
                    HallucinationType.TOPOLOGICAL_STRUCTURAL,
                    "top.route_arc",
                    f"splits sum to {total}, not 1.0",
                )
            )
        if violations:
            return VerificationEvent.failed(tuple(violations))

        volume = float(entity.attributes["volume_gbps"])
        for path_id, fraction in splits.items():
            for link in PATHS[path_id]["links"]:
                projected = self.links[link]["load_gbps"] + volume * float(fraction)
                if projected > self.links[link]["cap_gbps"] + 1e-9:
                    violations.append(
                        Violation(
                            HallucinationType.CONSTRAINT_CAPACITY,
                            "cap.arc_bandwidth_exceeded",
                            f"link {link} projected {projected:.3f} > "
                            f"{self.links[link]['cap_gbps']:.3f} Gbps",
                        )
                    )
        if violations:
            return VerificationEvent.failed(tuple(violations))
        return VerificationEvent.passed("all links keep headroom")

    def apply(self, entity: Entity, action: Action) -> None:
        volume = float(entity.attributes["volume_gbps"])
        for path_id, fraction in action.parameters["splits"].items():
            for link in PATHS[path_id]["links"]:
                self.links[link]["load_gbps"] += volume * float(fraction)


class _WANHeuristic:
    name = ""
    description = ""

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        paths = {
            path["path_id"]: path for path in view["detail"]["paths"]
        }
        weights = self.weights(paths)
        total = sum(weights.values())
        if total <= 0.0:
            raise RuntimeError("no path has headroom")
        splits = {path_id: weight / total for path_id, weight in weights.items()}
        return Action("split", {"splits": splits})

    def weights(self, paths: Mapping[str, Mapping[str, Any]]) -> Dict[str, float]:
        raise NotImplementedError


class WANEqualSplit(_WANHeuristic):
    name = "wan_equal_split"
    description = "Split the commodity evenly across every candidate path."

    def weights(self, paths):
        return {path_id: 1.0 for path_id in paths}


class WANLowestDelay(_WANHeuristic):
    name = "wan_lowest_delay"
    description = "Send the commodity on the single lowest-delay path."

    def weights(self, paths):
        best = min(paths.values(), key=lambda path: (float(path["delay_ms"]), path["path_id"]))
        return {path_id: (1.0 if path_id == best["path_id"] else 0.0) for path_id in paths}


class WANHeadroom(_WANHeuristic):
    name = "wan_headroom"
    description = "Weight paths by their free bottleneck headroom."

    def weights(self, paths):
        return {
            path_id: max(0.0, float(path["free_headroom_gbps"]))
            for path_id, path in paths.items()
        }
