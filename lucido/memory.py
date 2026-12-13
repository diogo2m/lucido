"""Mutable feedback memory.

Memory stores typed events and metrics, never raw reasoning. Evidence is a
separate, append-only store.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from .types import MemoryEvent, MemoryEventKind, MemoryView


class InMemoryMemory:
    name = "in_memory"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.max_events = int(config.get("max_events", 10_000))
        self.events: List[MemoryEvent] = []

    def record(self, event: MemoryEvent) -> None:
        if not isinstance(event, MemoryEvent):
            raise TypeError("Memory.record expects a MemoryEvent")
        self.events.append(event)
        if len(self.events) > self.max_events:
            del self.events[: len(self.events) - self.max_events]

    def view(self, window: int = 5) -> MemoryView:
        votes = [
            str(event.payload["heuristic"])
            for event in self.events
            if event.kind is MemoryEventKind.VOTE and "heuristic" in event.payload
        ]
        outcomes = [
            str(event.payload["outcome"])
            for event in self.events
            if event.kind is MemoryEventKind.OUTCOME and "outcome" in event.payload
        ]
        metrics: Dict[str, int] = {}
        for event in self.events:
            metrics[event.kind.value] = metrics.get(event.kind.value, 0) + 1
        return MemoryView(
            votes=tuple(votes[-window:]) if window > 0 else (),
            outcomes=tuple(outcomes),
            metrics=metrics,
        )


class NullMemory:
    name = "null"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def record(self, event: MemoryEvent) -> None:
        return None

    def view(self, window: int = 5) -> MemoryView:
        return MemoryView()


def vote_event(entity_id: str, heuristic: str) -> MemoryEvent:
    return MemoryEvent(
        MemoryEventKind.VOTE, entity_id, {"heuristic": heuristic}
    )


def model_failure_event(entity_id: str, kind: str, detail: str) -> MemoryEvent:
    return MemoryEvent(
        MemoryEventKind.MODEL_FAILURE,
        entity_id,
        {"kind": kind, "detail": detail},
    )


def drift_adjusted_event(
    entity_id: str,
    *,
    policy: str,
    original: str,
    adjusted: str,
    original_score: float,
    adjusted_score: float,
) -> MemoryEvent:
    return MemoryEvent(
        MemoryEventKind.INTENT_DRIFT_ADJUSTED,
        entity_id,
        {
            "policy": policy,
            "original": original,
            "adjusted": adjusted,
            "original_score": float(original_score),
            "adjusted_score": float(adjusted_score),
        },
    )


def hallucination_feedback_event(
    entity_id: str,
    *,
    first_failure_type: str,
    predicate_ids: list[str],
) -> MemoryEvent:
    return MemoryEvent(
        MemoryEventKind.HALLUCINATION_FEEDBACK,
        entity_id,
        {
            "first_failure_type": first_failure_type,
            "predicate_ids": list(predicate_ids),
        },
    )


def outcome_event(
    entity_id: str,
    *,
    outcome: str,
    fallback_used: bool,
    intent_drift: bool,
) -> MemoryEvent:
    return MemoryEvent(
        MemoryEventKind.OUTCOME,
        entity_id,
        {
            "outcome": outcome,
            "fallback_used": bool(fallback_used),
            "intent_drift": bool(intent_drift),
        },
    )
