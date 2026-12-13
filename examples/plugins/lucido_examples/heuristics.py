"""Example heuristics for the toy scenario."""

from __future__ import annotations

from typing import Any, Mapping

from lucido.types import Action, Entity


def _feasible(view: Mapping[str, Any], entity: Entity) -> list[Mapping[str, Any]]:
    demand = int(entity.attributes["demand"])
    return [
        node for node in view["detail"]["nodes"] if int(node["free"]) >= demand
    ]


class FirstFit:
    name = "first_fit"
    description = "Take the first feasible node in declaration order."

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        candidates = _feasible(view, entity)
        if not candidates:
            raise RuntimeError("no feasible node")
        return Action(str(candidates[0]["id"]))


class LeastLoaded:
    name = "least_loaded"
    description = "Take the feasible node with the most free capacity."

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        candidates = _feasible(view, entity)
        if not candidates:
            raise RuntimeError("no feasible node")
        best = max(candidates, key=lambda node: int(node["free"]))
        return Action(str(best["id"]))


class LowestLatency:
    name = "lowest_latency"
    description = "Take the feasible node with the lowest delay."

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        candidates = _feasible(view, entity)
        if not candidates:
            raise RuntimeError("no feasible node")
        best = min(candidates, key=lambda node: float(node["latency_ms"]))
        return Action(str(best["id"]))
