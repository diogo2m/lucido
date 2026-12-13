"""Shared fixtures for core tests. Domain-only; no framework defaults."""

from __future__ import annotations

import json
from typing import Any, List, Mapping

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

NODES = {
    "a": {"capacity": 5, "latency": 10.0},
    "b": {"capacity": 1, "latency": 1.0},
    "c": {"capacity": 10, "latency": 30.0},
}


class Scorer:
    def score(self, entity: Entity, action: Action) -> IntentScore:
        latency = float(NODES[action.name]["latency"])
        target = float(entity.attributes["target"])
        return IntentScore(
            1.0 / (1.0 + latency / target),
            {"latency": latency},
        )


class Scenario:
    name = "test"

    def __init__(self) -> None:
        self.intent_scorer = Scorer()
        self.used = {name: 0 for name in NODES}

    def reset(self, seed: int = 0) -> None:
        self.used = {name: 0 for name in NODES}

    def entities(self) -> List[Entity]:
        return [Entity("e1", {"demand": 4, "target": 10.0})]

    def view(self, entity: Entity) -> Mapping[str, Any]:
        return {
            "summary": {"demand": entity.attributes["demand"]},
            "nodes": [
                {
                    "id": name,
                    "free": NODES[name]["capacity"] - self.used[name],
                    "latency": NODES[name]["latency"],
                }
                for name in NODES
            ],
        }

    def action_schema(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        return {
            "type": "object",
            "required": ["primary_decision", "heuristic_vote", "reasoning"],
            "properties": {
                "primary_decision": {
                    "type": "object",
                    "properties": {
                        "node": {"type": "string", "enum": ["a", "c"]}
                    },
                },
                "heuristic_vote": {"type": "string", "enum": ["first", "cheap"]},
                "reasoning": {"type": "string"},
            },
        }

    def parse(self, raw: str) -> ModelDecision:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ParseError(str(exc)) from exc
        node = payload["primary_decision"]["node"]
        return ModelDecision(
            Action(node), payload["heuristic_vote"], payload.get("reasoning", "")
        )

    def check(self, entity: Entity, action: Action) -> VerificationEvent:
        if action.name not in NODES:
            return VerificationEvent.failed(
                (Violation(HallucinationType.TOPOLOGICAL_STRUCTURAL, "top.unknown_entity"),)
            )
        free = NODES[action.name]["capacity"] - self.used[action.name]
        if free < entity.attributes["demand"]:
            return VerificationEvent.failed(
                (
                    Violation(
                        HallucinationType.CONSTRAINT_CAPACITY,
                        "cap.node_compute_exceeded",
                    ),
                )
            )
        return VerificationEvent.passed()

    def apply(self, entity: Entity, action: Action) -> None:
        self.used[action.name] += int(entity.attributes["demand"])


class FixedHeuristic:
    description = "fixed"

    def __init__(self, name: str, node: str) -> None:
        self.name = name
        self.node = node

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        return Action(self.node)


def portfolio() -> List[FixedHeuristic]:
    return [FixedHeuristic("first", "a"), FixedHeuristic("cheap", "c")]


def response(node: str, vote: str = "first", reasoning: str = "because") -> Mapping[str, Any]:
    return {
        "primary_decision": {"node": node},
        "heuristic_vote": vote,
        "reasoning": reasoning,
    }
