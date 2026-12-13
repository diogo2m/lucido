"""Authorial domain: assign a GPU job to a worker.

Hard invariant: the worker must have enough free capacity.
Soft intent: minimize the job's completion time (units / speed).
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

WORKERS = {
    "gpu-a": {"capacity": 8, "speed": 1.0},
    "gpu-b": {"capacity": 4, "speed": 2.0},
    "gpu-c": {"capacity": 16, "speed": 0.5},
}

JOBS = (
    ("job-1", 4, 5.0),
    ("job-2", 4, 4.0),
    ("job-3", 2, 3.0),
)

HEURISTICS = ("first_available", "fastest_worker", "least_loaded_worker")


class TaskIntentScorer:
    def score(self, entity: Entity, action: Action) -> IntentScore:
        if action.name not in WORKERS:
            return IntentScore(0.0, {"completion_ms": 0.0})
        units = float(entity.attributes["units"])
        speed = float(WORKERS[action.name]["speed"])
        completion = units / speed
        target = max(1.0, float(entity.attributes["target_ms"]))
        value = 1.0 / (1.0 + completion / target)
        return IntentScore(
            value,
            {"completion_ms": completion, "speed": speed},
        )


class TaskScenario:
    name = "task_placement"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})
        self.intent_scorer = TaskIntentScorer()
        self.free: Dict[str, int] = {}
        self._entities: List[Entity] = []

    def reset(self, seed: int = 0) -> None:
        self.free = {worker: values["capacity"] for worker, values in WORKERS.items()}
        self._entities = [
            Entity(job_id, {"units": units, "target_ms": target})
            for job_id, units, target in JOBS
        ]

    def entities(self) -> List[Entity]:
        return list(self._entities)

    def view(self, entity: Entity) -> Mapping[str, Any]:
        return {
            "summary": {
                "job_id": entity.entity_id,
                "units": entity.attributes["units"],
                "target_ms": entity.attributes["target_ms"],
            },
            "detail": {
                "workers": [
                    {
                        "id": worker,
                        "free": self.free[worker],
                        "speed": values["speed"],
                    }
                    for worker, values in WORKERS.items()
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
                    "required": ["worker"],
                    "properties": {
                        "worker": {"type": "string", "enum": list(WORKERS)}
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
        worker = primary.get("worker") if isinstance(primary, dict) else None
        if not isinstance(worker, str):
            raise ParseError("primary_decision.worker is required")
        vote = payload.get("heuristic_vote")
        if not isinstance(vote, str):
            raise ParseError("heuristic_vote is required")
        reasoning = payload.get("reasoning", "")
        if not isinstance(reasoning, str):
            raise ParseError("reasoning must be a string")
        return ModelDecision(
            Action(worker, {"worker": worker}), vote, reasoning
        )

    def check(self, entity: Entity, action: Action) -> VerificationEvent:
        if action.name not in WORKERS:
            return VerificationEvent.failed(
                (
                    Violation(
                        HallucinationType.TOPOLOGICAL_STRUCTURAL,
                        "top.unknown_entity",
                        f"unknown worker {action.name!r}",
                    ),
                )
            )
        units = int(entity.attributes["units"])
        if self.free[action.name] < units:
            return VerificationEvent.failed(
                (
                    Violation(
                        HallucinationType.CONSTRAINT_CAPACITY,
                        "cap.node_compute_exceeded",
                        f"worker {action.name} free={self.free[action.name]} < units={units}",
                    ),
                )
            )
        return VerificationEvent.passed(
            f"worker {action.name} has {self.free[action.name]} free units"
        )

    def apply(self, entity: Entity, action: Action) -> None:
        self.free[action.name] -= int(entity.attributes["units"])
