"""Illustrative 6G SFC partitioning example.

This is a small, dependency-free port of the benchmark scenario's semantics,
not the benchmark itself: place every VNF of a chain on a data centre, enforce
CPU capacity as a hard invariant, and score latency plus packing headroom as
the soft intent.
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

HOSTS = {
    "dc-a": {"cpu_total": 16, "delay_ms": 2.0},
    "dc-b": {"cpu_total": 8, "delay_ms": 4.0},
    "dc-c": {"cpu_total": 32, "delay_ms": 9.0},
}

REQUESTS = (
    ("req-1", (("firewall", 4), ("load-balancer", 2)), 12.0),
    ("req-2", (("inspector", 6), ("cache", 4)), 18.0),
    ("req-3", (("nat", 2),), 8.0),
)

HEURISTICS = ("sfc_first_fit", "sfc_lowest_delay", "sfc_best_fit")


class SFCIntentScorer:
    def score(self, entity: Entity, action: Action) -> IntentScore:
        placement = dict(action.parameters.get("placement") or {})
        vnfs = list(entity.attributes["vnfs"])
        if any(host not in HOSTS for host in placement.values()):
            return IntentScore(0.0, {"latency_ms": 0.0, "packing": 0.0})
        if any(vnf["vnf_id"] not in placement for vnf in vnfs):
            return IntentScore(0.0, {"latency_ms": 0.0, "packing": 0.0})

        delay = sum(HOSTS[placement[v["vnf_id"]]]["delay_ms"] for v in vnfs)
        delay += 1.5 * max(0, len(vnfs) - 1)
        target = max(1.0, float(entity.attributes["target_latency_ms"]))
        latency = 1.0 / (1.0 + delay / target)

        demand: Dict[str, int] = {}
        for vnf in vnfs:
            host = placement[vnf["vnf_id"]]
            demand[host] = demand.get(host, 0) + int(vnf["cpu_req"])
        packing = min(
            max(0.0, (HOSTS[host]["cpu_total"] - demand[host]) / HOSTS[host]["cpu_total"])
            for host in demand
        )
        value = max(0.0, min(1.0, 0.5 * latency + 0.5 * packing))
        return IntentScore(
            value,
            {
                "latency_ms": float(delay),
                "latency_utility": float(latency),
                "packing_headroom": float(packing),
            },
        )


class SFCScenario:
    name = "sfc_partitioning"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})
        self.intent_scorer = SFCIntentScorer()
        self.used: Dict[str, int] = {}
        self._entities: List[Entity] = []

    def reset(self, seed: int = 0) -> None:
        self.used = {host: 0 for host in HOSTS}
        self._entities = [
            Entity(
                req_id,
                {
                    "vnfs": [
                        {"vnf_id": vnf_id, "cpu_req": cpu}
                        for vnf_id, cpu in vnfs
                    ],
                    "target_latency_ms": target,
                },
            )
            for req_id, vnfs, target in REQUESTS
        ]

    def entities(self) -> List[Entity]:
        return list(self._entities)

    def view(self, entity: Entity) -> Mapping[str, Any]:
        total = sum(HOSTS[host]["cpu_total"] for host in HOSTS)
        used = sum(self.used.values())
        return {
            "summary": {
                "request_id": entity.entity_id,
                "vnfs": len(entity.attributes["vnfs"]),
                "target_latency_ms": entity.attributes["target_latency_ms"],
                "cluster_cpu_used_pct": round(100.0 * used / total, 1),
            },
            "detail": {
                "hosts": [
                    {
                        "id": host,
                        "cpu_total": HOSTS[host]["cpu_total"],
                        "cpu_free": HOSTS[host]["cpu_total"] - self.used[host],
                        "delay_ms": HOSTS[host]["delay_ms"],
                    }
                    for host in HOSTS
                ],
                "vnfs": list(entity.attributes["vnfs"]),
            },
        }

    def action_schema(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        vnf_ids = [item["vnf_id"] for item in view["detail"]["vnfs"]]
        return {
            "type": "object",
            "required": ["primary_decision", "heuristic_vote", "reasoning"],
            "properties": {
                "primary_decision": {
                    "type": "object",
                    "required": ["placement"],
                    "properties": {
                        "placement": {
                            "type": "object",
                            "required": vnf_ids,
                            "properties": {
                                vnf_id: {
                                    "type": "string",
                                    "enum": list(HOSTS),
                                }
                                for vnf_id in vnf_ids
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
        placement = primary.get("placement") if isinstance(primary, dict) else None
        if not isinstance(placement, dict) or not placement:
            raise ParseError("primary_decision.placement is required")
        if not all(isinstance(key, str) and isinstance(value, str) for key, value in placement.items()):
            raise ParseError("placement must map VNF ids to host ids")
        vote = payload.get("heuristic_vote")
        if not isinstance(vote, str):
            raise ParseError("heuristic_vote is required")
        reasoning = payload.get("reasoning", "")
        if not isinstance(reasoning, str):
            raise ParseError("reasoning must be a string")
        return ModelDecision(
            Action("place_chain", {"placement": dict(placement)}), vote, reasoning
        )

    def check(self, entity: Entity, action: Action) -> VerificationEvent:
        placement = action.parameters.get("placement")
        if not isinstance(placement, Mapping):
            return VerificationEvent.failed(
                (
                    Violation(
                        HallucinationType.SYNTACTIC_INTERFACE,
                        "syn.schema_domain",
                        "placement must be an object",
                    ),
                )
            )
        vnfs = list(entity.attributes["vnfs"])
        vnf_ids = {vnf["vnf_id"] for vnf in vnfs}
        violations: List[Violation] = []
        if set(placement) != vnf_ids:
            violations.append(
                Violation(
                    HallucinationType.TOPOLOGICAL_STRUCTURAL,
                    "top.missing_vnf",
                    f"placement keys {sorted(placement)} != chain {sorted(vnf_ids)}",
                )
            )
        for host in placement.values():
            if host not in HOSTS:
                violations.append(
                    Violation(
                        HallucinationType.TOPOLOGICAL_STRUCTURAL,
                        "top.unknown_entity",
                        f"unknown host {host!r}",
                    )
                )
        if violations:
            return VerificationEvent.failed(tuple(violations))

        demand: Dict[str, int] = {}
        for vnf in vnfs:
            host = placement[vnf["vnf_id"]]
            demand[host] = demand.get(host, 0) + int(vnf["cpu_req"])
        for host, cores in demand.items():
            free = HOSTS[host]["cpu_total"] - self.used[host]
            if cores > free:
                violations.append(
                    Violation(
                        HallucinationType.CONSTRAINT_CAPACITY,
                        "cap.node_compute_exceeded",
                        f"host {host} demands {cores} cores, only {free} free",
                    )
                )
        if violations:
            return VerificationEvent.failed(tuple(violations))
        return VerificationEvent.passed("all VNF hosts have enough free CPU")

    def apply(self, entity: Entity, action: Action) -> None:
        placement = action.parameters["placement"]
        for vnf in entity.attributes["vnfs"]:
            self.used[placement[vnf["vnf_id"]]] += int(vnf["cpu_req"])


class _SFCHeuristic:
    name = ""
    description = ""

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def choose(self, candidates: List[Mapping[str, Any]], vnf: Mapping[str, Any]) -> Mapping[str, Any]:
        raise NotImplementedError

    def propose(self, view: Mapping[str, Any], entity: Entity) -> Action:
        remaining = {
            host["id"]: int(host["cpu_free"]) for host in view["detail"]["hosts"]
        }
        hosts = {host["id"]: host for host in view["detail"]["hosts"]}
        placement: Dict[str, str] = {}
        for vnf in entity.attributes["vnfs"]:
            candidates = [
                {
                    "id": host,
                    "cpu_free": free,
                    "delay_ms": hosts[host]["delay_ms"],
                }
                for host, free in remaining.items()
                if free >= int(vnf["cpu_req"])
            ]
            if not candidates:
                raise RuntimeError(f"no host can fit {vnf['vnf_id']}")
            chosen = self.choose(candidates, vnf)
            placement[vnf["vnf_id"]] = str(chosen["id"])
            remaining[str(chosen["id"])] -= int(vnf["cpu_req"])
        return Action("place_chain", {"placement": placement})


class SFCLowestDelay(_SFCHeuristic):
    name = "sfc_lowest_delay"
    description = "Place each VNF on the feasible host with the lowest delay."

    def choose(self, candidates, vnf):
        return min(candidates, key=lambda host: (float(host["delay_ms"]), str(host["id"])))


class SFCFirstFit(_SFCHeuristic):
    name = "sfc_first_fit"
    description = "Place each VNF on the first host with enough free CPU."

    def choose(self, candidates, vnf):
        return candidates[0]


class SFCBestFit(_SFCHeuristic):
    name = "sfc_best_fit"
    description = "Place each VNF on the feasible host with the least spare CPU."

    def choose(self, candidates, vnf):
        return min(candidates, key=lambda host: (int(host["cpu_free"]), str(host["id"])))
