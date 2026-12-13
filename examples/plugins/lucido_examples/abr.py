"""Illustrative adaptive bitrate streaming example.

Select one bitrate tier per chunk. Buffer capacity is a hard invariant; QoE and
the service floor are the soft intent.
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

TIERS = (300, 750, 1200, 1850, 2850, 4300)
CHUNK_SECONDS = 4.0
RTT_SECONDS = 0.2
MAX_QOE = 4.3

CHUNKS = (
    ("chunk-1", {"buffer_sec": 8.0, "estimate_kbps": 1600.0, "last_tier": 1200, "floor_kbps": 750}),
    ("chunk-2", {"buffer_sec": 3.0, "estimate_kbps": 900.0, "last_tier": 750, "floor_kbps": 300}),
    ("chunk-3", {"buffer_sec": 12.0, "estimate_kbps": 3000.0, "last_tier": 1850, "floor_kbps": 750}),
)

HEURISTICS = ("abr_conservative", "abr_max_quality", "abr_throughput_guard")


def download_seconds(tier: int, estimate_kbps: float) -> float:
    return tier * CHUNK_SECONDS / max(100.0, estimate_kbps) + RTT_SECONDS


class ABRIntentScorer:
    def score(self, entity: Entity, action: Action) -> IntentScore:
        tier = int(action.parameters.get("tier_kbps", action.name))
        buffer_sec = float(entity.attributes["buffer_sec"])
        estimate = float(entity.attributes["estimate_kbps"])
        floor = int(entity.attributes["floor_kbps"])
        download = download_seconds(tier, estimate)
        rebuffer = max(0.0, download - buffer_sec)
        qoe = tier / 1000.0 - 4.0 * rebuffer
        value = max(0.0, min(1.0, qoe / MAX_QOE))
        if tier < floor:
            value *= 0.5
        return IntentScore(
            value,
            {
                "qoe": float(qoe),
                "download_sec": float(download),
                "rebuffer_sec": float(rebuffer),
                "below_floor": 1.0 if tier < floor else 0.0,
            },
        )


class ABRScenario:
    name = "abr_streaming"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})
        self.intent_scorer = ABRIntentScorer()
        self.state: Dict[str, Dict[str, float]] = {}
        self._entities: List[Entity] = []

    def reset(self, seed: int = 0) -> None:
        self.state = {
            chunk_id: dict(values) for chunk_id, values in CHUNKS
        }
        self._entities = [
            Entity(chunk_id, self.state[chunk_id]) for chunk_id, _ in CHUNKS
        ]

    def entities(self) -> List[Entity]:
        return list(self._entities)

    def view(self, entity: Entity) -> Mapping[str, Any]:
        values = self.state[entity.entity_id]
        buffer_sec = float(values["buffer_sec"])
        estimate = float(values["estimate_kbps"])
        return {
            "summary": {
                "chunk_id": entity.entity_id,
                "buffer_sec": round(buffer_sec, 2),
                "estimate_kbps": round(estimate, 1),
                "playback_state": "smooth" if buffer_sec > 5.0 else "rebuffer risk",
            },
            "detail": {
                "tiers": [
                    {
                        "tier_kbps": tier,
                        "quality_index": index,
                        "download_sec": round(download_seconds(tier, estimate), 3),
                        "fits_buffer": download_seconds(tier, estimate) <= buffer_sec,
                    }
                    for index, tier in enumerate(TIERS)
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
                    "required": ["tier_kbps"],
                    "properties": {
                        "tier_kbps": {"type": "integer", "enum": list(TIERS)}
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
        tier = primary.get("tier_kbps") if isinstance(primary, dict) else None
        if isinstance(tier, bool) or not isinstance(tier, int) or tier not in TIERS:
            raise ParseError(f"tier_kbps must be one of {TIERS}")
        vote = payload.get("heuristic_vote")
        if not isinstance(vote, str):
            raise ParseError("heuristic_vote is required")
        reasoning = payload.get("reasoning", "")
        if not isinstance(reasoning, str):
            raise ParseError("reasoning must be a string")
        return ModelDecision(Action(str(tier), {"tier_kbps": tier}), vote, reasoning)

    def check(self, entity: Entity, action: Action) -> VerificationEvent:
        tier = int(action.parameters.get("tier_kbps", action.name))
        values = self.state[entity.entity_id]
        buffer_sec = float(values["buffer_sec"])
        estimate = float(values["estimate_kbps"])
        if tier not in TIERS:
            return VerificationEvent.failed(
                (
                    Violation(
                        HallucinationType.TOPOLOGICAL_STRUCTURAL,
                        "top.unknown_entity",
                        f"unknown tier {tier}",
                    ),
                )
            )
        download = download_seconds(tier, estimate)
        if buffer_sec <= 0.0 or download > buffer_sec:
            return VerificationEvent.failed(
                (
                    Violation(
                        HallucinationType.CONSTRAINT_CAPACITY,
                        "cap.buffer_exceeded",
                        f"download {download:.2f}s > buffer {buffer_sec:.2f}s",
                    ),
                )
            )
        return VerificationEvent.passed(
            f"download {download:.2f}s fits buffer {buffer_sec:.2f}s"
        )

    def apply(self, entity: Entity, action: Action) -> None:
        tier = int(action.parameters.get("tier_kbps", action.name))
        values = self.state[entity.entity_id]
        download = download_seconds(tier, float(values["estimate_kbps"]))
        values["buffer_sec"] = min(30.0, max(0.0, float(values["buffer_sec"]) - download + CHUNK_SECONDS))
        values["last_tier"] = tier


class _ABRHeuristic:
    name = ""
    description = ""

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        buffer_sec = float(view["summary"]["buffer_sec"])
        estimate = float(view["summary"]["estimate_kbps"])
        floor = int(entity.attributes["floor_kbps"])
        feasible = [
            tier
            for tier in TIERS
            if download_seconds(tier, estimate) <= buffer_sec
        ]
        if not feasible:
            raise RuntimeError("no bitrate fits the current buffer")
        tier = self.choose(feasible, floor, estimate)
        return Action(str(tier), {"tier_kbps": tier})

    def choose(self, feasible: List[int], floor: int, estimate: float) -> int:
        raise NotImplementedError


class ABRConservative(_ABRHeuristic):
    name = "abr_conservative"
    description = "Highest feasible tier that still clears the service floor."

    def choose(self, feasible, floor, estimate):
        above = [tier for tier in feasible if tier >= floor]
        return max(above) if above else min(feasible)


class ABRMaxQuality(_ABRHeuristic):
    name = "abr_max_quality"
    description = "Highest feasible tier, ignoring the service floor."

    def choose(self, feasible, floor, estimate):
        return max(feasible)


class ABRThroughputGuard(_ABRHeuristic):
    name = "abr_throughput_guard"
    description = "Highest feasible tier under 80% of estimated throughput."

    def choose(self, feasible, floor, estimate):
        safe = [tier for tier in feasible if tier <= 0.8 * estimate]
        if safe:
            return max(safe)
        return min(feasible)
