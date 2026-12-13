"""Heuristics for the tutorial's authorial domain."""

from __future__ import annotations

from typing import Any, List, Mapping

from lucido.types import Action, Entity


def _feasible(view: Mapping[str, Any], entity: Entity) -> List[Mapping[str, Any]]:
    units = int(entity.attributes["units"])
    return [
        worker for worker in view["detail"]["workers"] if int(worker["free"]) >= units
    ]


class FirstAvailable:
    name = "first_available"
    description = "Take the first worker with enough free capacity."

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        candidates = _feasible(view, entity)
        if not candidates:
            raise RuntimeError("no worker has enough free capacity")
        return Action(str(candidates[0]["id"]), {"worker": str(candidates[0]["id"])})


class FastestWorker:
    name = "fastest_worker"
    description = "Take the feasible worker with the highest speed."

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        candidates = _feasible(view, entity)
        if not candidates:
            raise RuntimeError("no worker has enough free capacity")
        best = max(candidates, key=lambda worker: (float(worker["speed"]), str(worker["id"])))
        return Action(str(best["id"]), {"worker": str(best["id"])})


class LeastLoadedWorker:
    name = "least_loaded_worker"
    description = "Take the feasible worker with the most free capacity."

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        candidates = _feasible(view, entity)
        if not candidates:
            raise RuntimeError("no worker has enough free capacity")
        best = max(candidates, key=lambda worker: (int(worker["free"]), str(worker["id"])))
        return Action(str(best["id"]), {"worker": str(best["id"])})
