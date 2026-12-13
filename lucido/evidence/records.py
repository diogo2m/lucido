"""Decision Record and Run Manifest contracts.

The shape follows the repository's existing evidence contract (append-only
JSONL records, a manifest, and three verdicts) without inheriting benchmark-only
rules such as the 60-epoch envelope or the price table.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from ..types import Decision, DecisionOutcome, HallucinationType, Violation

DECISION_SCHEMA_VERSION = "1.0"
MANIFEST_SCHEMA_VERSION = "1.0"
OUTCOMES = tuple(outcome.value for outcome in DecisionOutcome)
HALLUCINATION_TYPES = tuple(item.value for item in HallucinationType)
PARSE_STATUSES = ("parsed", "parse_error", "not_attempted")
PROMPT_STORAGE = ("hash", "full")
AUTOSCALER_EVENTS = ("none", "escalate", "deescalate")

DECISION_REQUIRED_FIELDS = (
    "schema_version",
    "run_key",
    "decision_index",
    "entity_id",
    "intent",
    "outcome",
    "proposed_action",
    "committed_action",
    "heuristic_vote",
    "fallback_used",
    "fallback_heuristic",
    "raw_output",
    "parse_status",
    "verification",
    "hallucination",
    "intent_evaluation",
    "adjustment",
    "prompt_hash",
    "provider",
    "model_id",
    "prompt_tokens",
    "completion_tokens",
    "inference_time_ms",
    "verification_time_ms",
    "hard_verified",
    "reasoning",
)

MANIFEST_REQUIRED_FIELDS = (
    "schema_version",
    "run_key",
    "scenario",
    "seed",
    "created_at",
    "framework_version",
    "prompt_storage",
    "config",
    "config_hash",
    "environment",
    "decision_log_path",
    "decision_log_sha256",
    "decision_count",
    "summary",
)


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def config_fingerprint(config: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(dict(config)).encode("utf-8")).hexdigest()


def prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_closed(value: Any, allowed: Iterable[Any], field: str, errors: List[str]) -> None:
    try:
        invalid = value not in allowed
    except TypeError:
        invalid = True
    if invalid:
        errors.append(f"{field} must be one of {sorted(map(str, allowed))}; got {value!r}")


def summarize_decisions(decisions: Sequence[Decision]) -> Dict[str, Any]:
    outcomes = {name: 0 for name in OUTCOMES}
    hallucinations = {name: 0 for name in HALLUCINATION_TYPES}
    fallbacks = 0
    repairs = 0
    drift = 0
    tier_transitions = {"escalate": 0, "deescalate": 0}
    for decision in decisions:
        outcomes[decision.outcome.value] += 1
        first = (
            decision.verification.first_failure_type
            if decision.verification
            else None
        )
        if first is None and decision.intent_drift:
            first = HallucinationType.POLICY_INTENT_DRIFT
        if first is not None:
            hallucinations[first.value] += 1
        if decision.intent_drift:
            drift += 1
        if decision.fallback_used:
            fallbacks += 1
        if decision.repair_used:
            repairs += 1
        if decision.autoscaler_event in tier_transitions:
            tier_transitions[decision.autoscaler_event] += 1
    summary = {
        "decisions": len(decisions),
        "outcomes": outcomes,
        "hallucinations": hallucinations,
        "fallbacks": fallbacks,
        "repairs": repairs,
        "intent_drift": drift,
    }
    if any(decision.model_tier is not None for decision in decisions):
        summary["tier_transitions"] = tier_transitions
    return summary


def summarize_records(records: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    outcomes = {name: 0 for name in OUTCOMES}
    hallucinations = {name: 0 for name in HALLUCINATION_TYPES}
    fallbacks = 0
    repairs = 0
    drift = 0
    tier_transitions = {"escalate": 0, "deescalate": 0}
    for record in records:
        outcome = record.get("outcome")
        if outcome in outcomes:
            outcomes[str(outcome)] += 1
        first = (record.get("hallucination") or {}).get("first_failure_type")
        if first in hallucinations:
            hallucinations[str(first)] += 1
        if record.get("fallback_used") is True:
            fallbacks += 1
        if record.get("repair_used") is True:
            repairs += 1
        event = record.get("autoscaler_event")
        if isinstance(event, str) and event in tier_transitions:
            tier_transitions[str(event)] += 1
        if (record.get("intent_evaluation") or {}).get("drift") is True:
            drift += 1
    summary = {
        "decisions": len(records),
        "outcomes": outcomes,
        "hallucinations": hallucinations,
        "fallbacks": fallbacks,
        "intent_drift": drift,
    }
    if any("repair_used" in record for record in records):
        summary["repairs"] = repairs
    if any(record.get("model_tier") is not None for record in records):
        summary["tier_transitions"] = tier_transitions
    return summary


def record_from_decision(
    decision: Decision,
    *,
    run_key: str,
    index: int,
    prompt_storage: str = "hash",
) -> Dict[str, Any]:
    if prompt_storage not in PROMPT_STORAGE:
        raise ValueError(f"prompt_storage must be one of {PROMPT_STORAGE}")

    verification = decision.verification
    violations = list(verification.violations) if verification else []
    if decision.intent_drift:
        violations.append(
            Violation(
                HallucinationType.POLICY_INTENT_DRIFT,
                "pol.avoidable_intent_miss",
                "a hard-valid portfolio action had a better intent score",
            )
        )
    first = violations[0].type if violations else None

    if decision.model_failure is not None:
        parse_status = "not_attempted"
    elif decision.model_decision is None:
        parse_status = "parse_error"
    else:
        parse_status = "parsed"

    intent_evaluation = {
        "score": decision.intent_score.value if decision.intent_score else None,
        "components": (
            dict(decision.intent_score.components) if decision.intent_score else {}
        ),
        "best_score": (
            decision.best_intent_score.value if decision.best_intent_score else None
        ),
        "drift": bool(decision.intent_drift),
        "policy": decision.adjustment.policy if decision.adjustment else None,
    }
    record: Dict[str, Any] = {
        "schema_version": DECISION_SCHEMA_VERSION,
        "run_key": run_key,
        "decision_index": index,
        "entity_id": decision.entity_id,
        "intent": decision.intent.to_dict(),
        "outcome": decision.outcome.value,
        "proposed_action": (
            decision.proposed_action.to_dict() if decision.proposed_action else None
        ),
        "committed_action": (
            decision.committed_action.to_dict() if decision.committed_action else None
        ),
        "heuristic_vote": (
            decision.model_decision.vote if decision.model_decision else None
        ),
        "fallback_used": bool(decision.fallback_used),
        "fallback_heuristic": decision.fallback_heuristic,
        "repair_attempted": bool(decision.repair_attempted),
        "repair_action": (
            decision.repair_action.to_dict() if decision.repair_action else None
        ),
        "repair_verification": (
            decision.repair_verification.to_dict()
            if decision.repair_verification
            else None
        ),
        "repair_used": bool(decision.repair_used),
        "model_tier": decision.model_tier,
        "next_model_tier": decision.next_model_tier,
        "autoscaler_event": decision.autoscaler_event,
        "autoscaler_reason": decision.autoscaler_reason,
        "raw_output": decision.raw_output,
        "parse_status": parse_status,
        "verification": verification.to_dict() if verification else None,
        "hallucination": {
            "first_failure_type": first.value if first else None,
            "violations": [violation.to_dict() for violation in violations],
            "policy_drift": {
                "detected": bool(decision.intent_drift),
                "score": intent_evaluation["score"],
                "best_score": intent_evaluation["best_score"],
            },
        },
        "intent_evaluation": intent_evaluation,
        "adjustment": decision.adjustment.to_dict() if decision.adjustment else None,
        "prompt_hash": prompt_hash(decision.prompt),
        "provider": (
            decision.generation.provider if decision.generation else None
        ),
        "model_id": decision.generation.model if decision.generation else None,
        "prompt_tokens": (
            decision.generation.prompt_tokens if decision.generation else 0
        ),
        "completion_tokens": (
            decision.generation.completion_tokens if decision.generation else 0
        ),
        "inference_time_ms": (
            decision.generation.latency_ms if decision.generation else 0.0
        ),
        "verification_time_ms": decision.verification_time_ms,
        "hard_verified": bool(
            decision.committed_verification and decision.committed_verification.ok
        ),
        "reasoning": (
            decision.model_decision.reasoning if decision.model_decision else ""
        ),
        "duration_ms": decision.duration_ms,
    }
    if prompt_storage == "full":
        record["prompt"] = decision.prompt
    return record


def validate_decision_record(record: Mapping[str, Any]) -> List[str]:
    errors: List[str] = []
    for field in DECISION_REQUIRED_FIELDS:
        if field not in record:
            errors.append(f"decision record missing required field: {field}")
    if errors:
        return errors

    if record["schema_version"] != DECISION_SCHEMA_VERSION:
        errors.append(
            f"schema_version must be {DECISION_SCHEMA_VERSION!r}; "
            f"got {record['schema_version']!r}"
        )
    if not isinstance(record["run_key"], str) or not record["run_key"]:
        errors.append("run_key must be a non-empty string")
    if not isinstance(record["decision_index"], int) or isinstance(
        record["decision_index"], bool
    ):
        errors.append("decision_index must be an integer")
    if not isinstance(record["entity_id"], str) or not record["entity_id"]:
        errors.append("entity_id must be a non-empty string")
    _check_closed(record["outcome"], OUTCOMES, "outcome", errors)
    _check_closed(record["parse_status"], PARSE_STATUSES, "parse_status", errors)
    for field in ("fallback_used", "hard_verified"):
        if not isinstance(record[field], bool):
            errors.append(f"{field} must be a boolean")
    for field in ("repair_attempted", "repair_used"):
        if field in record and not isinstance(record[field], bool):
            errors.append(f"{field} must be a boolean")
    if record.get("repair_used") is True:
        if record.get("repair_attempted") is not True:
            errors.append("repair_attempted is required when repair_used is true")
        if not isinstance(record.get("repair_action"), Mapping):
            errors.append("repair_action is required when repair_used is true")
        repair_verification = record.get("repair_verification")
        if not isinstance(repair_verification, Mapping) or repair_verification.get(
            "ok"
        ) is not True:
            errors.append(
                "a hard-valid repair_verification is required when repair_used is true"
            )
    for field in ("model_tier", "next_model_tier"):
        value = record.get(field)
        if value is not None and (
            not isinstance(value, int) or isinstance(value, bool) or value < 1
        ):
            errors.append(f"{field} must be a positive integer or null")
    if "autoscaler_event" in record:
        event = record["autoscaler_event"]
        if event is not None:
            _check_closed(event, AUTOSCALER_EVENTS, "autoscaler_event", errors)
        tier = record.get("model_tier")
        next_tier = record.get("next_model_tier")
        if event is not None and tier is None:
            errors.append("model_tier is required when autoscaler_event is set")
        valid_tier = isinstance(tier, int) and not isinstance(tier, bool)
        if event == "escalate" and valid_tier and next_tier != tier + 1:
            errors.append("escalation must advance exactly one model tier")
        if event == "deescalate" and valid_tier and next_tier != tier - 1:
            errors.append("deescalation must lower exactly one model tier")
        if event == "none" and next_tier != tier:
            errors.append("an unchanged autoscaler event must keep the same tier")
    if not isinstance(record["prompt_hash"], str) or len(record["prompt_hash"]) != 64:
        errors.append("prompt_hash must be a SHA-256 digest")
    if record["outcome"] in (DecisionOutcome.SERVED.value, DecisionOutcome.ADJUSTED.value):
        if not isinstance(record["committed_action"], Mapping):
            errors.append("committed_action is required for served/adjusted outcomes")
        if record["hard_verified"] is not True:
            errors.append("hard verification is mandatory before commit")
    if record["fallback_used"] is True and not record["fallback_heuristic"]:
        errors.append("fallback_heuristic is required when fallback_used is true")
    for field in ("prompt_tokens", "completion_tokens"):
        if not isinstance(record[field], int) or isinstance(record[field], bool):
            errors.append(f"{field} must be an integer")
    for field in ("inference_time_ms", "verification_time_ms"):
        if not _is_number(record[field]):
            errors.append(f"{field} must be a number")

    hallucination = record["hallucination"]
    if not isinstance(hallucination, Mapping):
        errors.append("hallucination must be an object")
    else:
        first = hallucination.get("first_failure_type")
        if first is not None:
            _check_closed(first, HALLUCINATION_TYPES, "hallucination.first_failure_type", errors)
        if not isinstance(hallucination.get("violations"), list):
            errors.append("hallucination.violations must be a list")
        if not isinstance(hallucination.get("policy_drift"), Mapping):
            errors.append("hallucination.policy_drift must be an object")

    for key in ("cost", "cost_usd"):
        if key in record:
            errors.append("Decision Records store usage only; cost must not be stored")
    return errors


def build_manifest(
    *,
    run_key: str,
    scenario: str,
    seed: int,
    config: Mapping[str, Any],
    prompt_storage: str,
    environment: Optional[Mapping[str, Any]] = None,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    from datetime import datetime, timezone

    config_hash = config_fingerprint(config)
    if created_at is None:
        created_at = datetime.now(timezone.utc).isoformat()
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "run_key": run_key,
        "scenario": scenario,
        "seed": int(seed),
        "created_at": created_at,
        "framework_version": _framework_version(),
        "prompt_storage": prompt_storage,
        "config": dict(config),
        "config_hash": config_hash,
        "environment": dict(
            environment
            or {
                "python": sys.version.split()[0],
                "platform": platform.platform(),
            }
        ),
        "decision_log_path": "",
        "decision_log_sha256": "0" * 64,
        "decision_count": 0,
        "summary": {},
    }


def validate_manifest(manifest: Mapping[str, Any]) -> List[str]:
    errors: List[str] = []
    for field in MANIFEST_REQUIRED_FIELDS:
        if field not in manifest:
            errors.append(f"manifest missing required field: {field}")
    if errors:
        return errors

    if manifest["schema_version"] != MANIFEST_SCHEMA_VERSION:
        errors.append(
            f"manifest schema_version must be {MANIFEST_SCHEMA_VERSION!r}"
        )
    for field in ("run_key", "scenario", "created_at", "framework_version"):
        if not isinstance(manifest[field], str) or not manifest[field]:
            errors.append(f"{field} must be a non-empty string")
    if not isinstance(manifest["seed"], int) or isinstance(manifest["seed"], bool):
        errors.append("seed must be an integer")
    _check_closed(manifest["prompt_storage"], PROMPT_STORAGE, "prompt_storage", errors)
    if not isinstance(manifest["config"], Mapping):
        errors.append("config must be an object")
    if manifest["config_hash"] != config_fingerprint(manifest["config"]):
        errors.append("config_hash does not match config")
    if not isinstance(manifest["environment"], Mapping):
        errors.append("environment must be an object")
    digest = manifest["decision_log_sha256"]
    if not isinstance(digest, str) or len(digest) != 64:
        errors.append("decision_log_sha256 must be a SHA-256 digest")
    if not isinstance(manifest["decision_count"], int) or isinstance(
        manifest["decision_count"], bool
    ):
        errors.append("decision_count must be an integer")
    if not isinstance(manifest["summary"], Mapping):
        errors.append("summary must be an object")
    return errors


def _framework_version() -> str:
    try:
        from .. import __version__

        return str(__version__)
    except Exception:  # pragma: no cover - defensive
        return "unknown"
