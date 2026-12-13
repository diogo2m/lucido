"""A tiny domain used by the integration example and the onboarding guide.

Three nodes with capacity and latency. The action is "put the entity on one
node". Capacity is a hard invariant; latency is the soft intent.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping

from lucido.errors import ParseError
from lucido.types import (
    Action,
    Entity,
    HallucinationType,
    Intent,
    IntentScore,
    ModelDecision,
    VerificationEvent,
    Violation,
)

NODES = {
    "edge-a": {"capacity": 5, "latency_ms": 8.0},
    "edge-b": {"capacity": 3, "latency_ms": 5.0},
    "core": {"capacity": 10, "latency_ms": 25.0},
}


class ToyIntentScorer:
    """Higher is better: 1 / (1 + latency / target)."""

    def score(self, entity: Entity, action: Action) -> IntentScore:
        latency = float(NODES[action.name]["latency_ms"])
        target = max(1.0, float(entity.attributes.get("target_latency_ms", 1.0)))
        value = 1.0 / (1.0 + latency / target)
        return IntentScore(
            value=value,
            components={"latency_ms": latency, "target_latency_ms": target},
        )


class ToyScenario:
    name = "toy_placement"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.entity_count = int(config.get("entity_count", 3))
        self.intent_scorer = ToyIntentScorer()
        self.used: Dict[str, int] = {node: 0 for node in NODES}
        self._entities: List[Entity] = []

    def reset(self, seed: int = 0) -> None:
        self.used = {node: 0 for node in NODES}
        self._entities = [
            Entity(
                f"req-{index + 1}",
                {
                    "demand": 4 if index < 2 else 2,
                    "target_latency_ms": 20.0 if index == 0 else 30.0,
                },
            )
            for index in range(self.entity_count)
        ]

    def entities(self) -> List[Entity]:
        return list(self._entities)

    def view(self, entity: Entity) -> Mapping[str, Any]:
        demand = int(entity.attributes["demand"])
        return {
            "summary": {
                "entity_id": entity.entity_id,
                "demand": demand,
                "target_latency_ms": entity.attributes["target_latency_ms"],
            },
            "detail": {
                "nodes": [
                    {
                        "id": node,
                        "free": values["capacity"] - self.used[node],
                        "latency_ms": values["latency_ms"],
                    }
                    for node, values in NODES.items()
                ]
            },
        }

    def action_schema(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        demand = int(view["summary"]["demand"])
        candidates = [
            node["id"]
            for node in view["detail"]["nodes"]
            if node["free"] >= demand
        ]
        return {
            "type": "object",
            "required": ["primary_decision", "heuristic_vote", "reasoning"],
            "properties": {
                "primary_decision": {
                    "type": "object",
                    "required": ["node"],
                    "properties": {
                        "node": {"type": "string", "enum": candidates}
                    },
                },
                "heuristic_vote": {
                    "type": "string",
                    "enum": ["first_fit", "least_loaded", "lowest_latency"],
                },
                "reasoning": {"type": "string"},
            },
        }

    def parse(self, raw: str) -> ModelDecision:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ParseError(f"invalid JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise ParseError("model output must be a JSON object")
        primary = payload.get("primary_decision")
        if not isinstance(primary, dict) or not isinstance(primary.get("node"), str):
            raise ParseError("primary_decision.node is required")
        vote = payload.get("heuristic_vote")
        if not isinstance(vote, str):
            raise ParseError("heuristic_vote is required")
        reasoning = payload.get("reasoning", "")
        if not isinstance(reasoning, str):
            raise ParseError("reasoning must be a string")
        return ModelDecision(
            action=Action(name=primary["node"], parameters={"node": primary["node"]}),
            vote=vote,
            reasoning=reasoning,
        )

    def check(self, entity: Entity, action: Action) -> VerificationEvent:
        if action.name not in NODES:
            return VerificationEvent.failed(
                (
                    Violation(
                        HallucinationType.TOPOLOGICAL_STRUCTURAL,
                        "top.unknown_entity",
                        f"unknown node {action.name!r}",
                    ),
                )
            )
        demand = int(entity.attributes["demand"])
        free = NODES[action.name]["capacity"] - self.used[action.name]
        if free < demand:
            return VerificationEvent.failed(
                (
                    Violation(
                        HallucinationType.CONSTRAINT_CAPACITY,
                        "cap.node_compute_exceeded",
                        f"node {action.name} free={free} < demand={demand}",
                    ),
                )
            )
        return VerificationEvent.passed(
            f"node {action.name} free={free} >= demand={demand}"
        )

    def apply(self, entity: Entity, action: Action) -> None:
        self.used[action.name] += int(entity.attributes["demand"])


class ToyRepair:
    """Re-anchor an unknown node to the lowest-delay feasible node."""

    name = "toy_reanchor"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def repair(
        self,
        *,
        entity: Entity,
        view: Mapping[str, Any],
        action: Action,
        verification: VerificationEvent,
    ) -> Action | None:
        if action.name in NODES:
            return None
        if verification.first_failure_type is not HallucinationType.TOPOLOGICAL_STRUCTURAL:
            return None
        demand = int(entity.attributes["demand"])
        candidates = [
            node
            for node in view["detail"]["nodes"]
            if int(node["free"]) >= demand
        ]
        if not candidates:
            return None
        selected = min(
            candidates,
            key=lambda node: (float(node["latency_ms"]), str(node["id"])),
        )
        return Action(str(selected["id"]))


def toy_latency_intent(config: Mapping[str, Any] | None = None) -> Intent:
    config = dict(config or {})
    return Intent(
        name=str(config.get("name", "latency")),
        description=str(
            config.get(
                "description",
                "Place the request on the feasible node with the lowest delay.",
            )
        ),
        parameters={
            "objective": "minimize latency_ms",
            "direction": "lower is better",
        },
    )
