"""Independent evidence verifier.

It recomputes the Run summary from raw records and checks digests, indices,
closed outcome sets, and the mandatory-hard-verification invariant.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .records import (
    sha256_file,
    summarize_records,
    validate_decision_record,
    validate_manifest,
)

BLOCKER = "blocker"
MAJOR = "major"
CERTIFIED = "CERTIFIED"
CONDITIONAL = "CONDITIONAL"
REJECTED = "REJECTED"


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    message: str
    run_key: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "run_key": self.run_key,
        }


@dataclass
class Certificate:
    run_key: str
    verdict: str
    findings: List[Finding] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)
    log_path: Optional[str] = None
    manifest_path: Optional[str] = None

    @property
    def citable(self) -> bool:
        return self.verdict == CERTIFIED

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_key": self.run_key,
            "verdict": self.verdict,
            "citable": self.citable,
            "findings": [finding.to_dict() for finding in self.findings],
            "metrics": self.metrics,
            "log_path": self.log_path,
            "manifest_path": self.manifest_path,
        }


def _blocker(code: str, message: str, run_key: Optional[str] = None) -> Finding:
    return Finding(BLOCKER, code, message, run_key)


def _major(code: str, message: str, run_key: Optional[str] = None) -> Finding:
    return Finding(MAJOR, code, message, run_key)


def _read_json(path: Path) -> tuple[Optional[Any], Optional[str]]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, f"missing file: {path}"
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"unreadable file: {path}: {exc}"


def _read_log(path: Path) -> tuple[List[Dict[str, Any]], List[Finding]]:
    findings: List[Finding] = []
    records: List[Dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return [], [_blocker("missing_log", f"Decision log not found: {path}")]
    except OSError as exc:
        return [], [_blocker("unreadable_log", f"Cannot read {path}: {exc}")]
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            findings.append(
                _blocker("blank_record", f"Blank JSONL line at {path}:{number}")
            )
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            findings.append(
                _blocker(
                    "invalid_record_json",
                    f"Cannot parse Decision Record at {path}:{number}: {exc}",
                )
            )
            continue
        if not isinstance(record, dict):
            findings.append(
                _blocker(
                    "invalid_record_json",
                    f"Decision Record at {path}:{number} is not an object",
                )
            )
            continue
        records.append(record)
    return records, findings


def _verdict(findings: Sequence[Finding]) -> str:
    if any(finding.severity == BLOCKER for finding in findings):
        return REJECTED
    if any(finding.severity == MAJOR for finding in findings):
        return CONDITIONAL
    return CERTIFIED


def _flatten(value: Mapping[str, Any], prefix: str = "") -> Dict[str, Any]:
    flat: Dict[str, Any] = {}
    for key, item in value.items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(item, Mapping):
            flat.update(_flatten(item, name))
        else:
            flat[name] = item
    return flat


def verify_run(log_path: Path, manifest_path: Path) -> Certificate:
    log_path = Path(log_path)
    manifest_path = Path(manifest_path)
    run_key = manifest_path.name.removesuffix(".manifest.json")
    findings: List[Finding] = []

    manifest, error = _read_json(manifest_path)
    if manifest is None:
        findings.append(_blocker("missing_manifest", error or "manifest missing", run_key))
        return Certificate(run_key, REJECTED, findings, {}, str(log_path), str(manifest_path))
    if not isinstance(manifest, dict):
        findings.append(_blocker("manifest_invalid", "manifest is not an object", run_key))
        return Certificate(run_key, REJECTED, findings, {}, str(log_path), str(manifest_path))

    run_key = str(manifest.get("run_key", run_key))
    if manifest_path.name != f"{run_key}.manifest.json":
        findings.append(
            _blocker(
                "run_key_filename_mismatch",
                "manifest run_key does not match its filename",
                run_key,
            )
        )
    for message in validate_manifest(manifest):
        findings.append(_blocker("manifest_invalid", message, run_key))

    recorded_log = manifest.get("decision_log_path")
    if recorded_log:
        candidate = Path(recorded_log)
        if candidate.exists():
            log_path = candidate
        elif log_path.exists():
            log_path = log_path
        else:
            log_path = log_path
    if manifest.get("decision_log_sha256") and log_path.exists():
        if manifest["decision_log_sha256"] != sha256_file(log_path):
            findings.append(
                _blocker(
                    "digest_mismatch",
                    "Decision log digest does not match the manifest",
                    run_key,
                )
            )

    records, log_findings = _read_log(log_path)
    findings.extend(log_findings)
    if any(finding.code == "missing_log" for finding in log_findings):
        return Certificate(run_key, REJECTED, findings, {}, str(log_path), str(manifest_path))

    if manifest.get("decision_count") != len(records):
        findings.append(
            _blocker(
                "decision_count_mismatch",
                f"Manifest records {manifest.get('decision_count')} decisions; "
                f"log has {len(records)}",
                run_key,
            )
        )

    for position, record in enumerate(records):
        prefix = f"record[{position}]"
        for message in validate_decision_record(record):
            findings.append(_blocker("record_invalid", f"{prefix}: {message}", run_key))
        if record.get("run_key") != run_key:
            findings.append(
                _blocker(
                    "record_run_key_mismatch",
                    f"{prefix}: run_key does not match the manifest",
                    run_key,
                )
            )
        if record.get("decision_index") != position:
            findings.append(
                _blocker(
                    "decision_index_gap",
                    f"{prefix}: decision_index is {record.get('decision_index')}, "
                    f"expected {position}",
                    run_key,
                )
            )
        if manifest.get("prompt_storage") == "full" and "prompt" not in record:
            findings.append(
                _blocker(
                    "missing_prompt",
                    f"{prefix}: manifest declares full prompts but the record omits it",
                    run_key,
                )
            )
        if manifest.get("prompt_storage") == "hash" and "prompt" in record:
            findings.append(
                _major(
                    "prompt_leak",
                    f"{prefix}: prompt text is present although the manifest "
                    "declares hash-only storage",
                    run_key,
                )
            )

    recomputed = summarize_records(records)
    stored = manifest.get("summary")
    if isinstance(stored, Mapping):
        stored_flat = _flatten(stored)
        recomputed_flat = _flatten(recomputed)
        for key in sorted(set(stored_flat) | set(recomputed_flat)):
            if stored_flat.get(key) != recomputed_flat.get(key):
                findings.append(
                    _blocker(
                        "recomputation_mismatch",
                        f"summary.{key}: stored {stored_flat.get(key)!r} does not "
                        f"recompute to {recomputed_flat.get(key)!r}",
                        run_key,
                    )
                )

    environment = manifest.get("environment") or {}
    if isinstance(environment, Mapping) and environment.get("git_dirty") is True:
        findings.append(
            _major(
                "dirty_tree",
                "git_dirty is true; the Run is exploratory and non-certifiable",
                run_key,
            )
        )
    if recomputed["outcomes"].get("failed", 0):
        findings.append(
            _major(
                "model_failures",
                f"{recomputed['outcomes']['failed']} decision(s) failed at the "
                "model transport layer",
                run_key,
            )
        )

    return Certificate(
        run_key=run_key,
        verdict=_verdict(findings),
        findings=findings,
        metrics=recomputed,
        log_path=str(log_path),
        manifest_path=str(manifest_path),
    )


class EvidenceVerifier:
    name = "default"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def verify_many(self, path: Path) -> List[Certificate]:
        path = Path(path)
        if path.is_dir():
            return self._verify_directory(path)
        if path.name.endswith(".manifest.json"):
            run_key = path.name.removesuffix(".manifest.json")
            log_path = path.with_name(f"{run_key}.jsonl")
            return [verify_run(log_path, path)]
        if path.suffix == ".jsonl":
            manifest_path = path.with_suffix(".manifest.json")
            return [verify_run(path, manifest_path)]
        return [
            Certificate(
                run_key="<path>",
                verdict=REJECTED,
                findings=[_blocker("missing_evidence", f"No evidence at {path}")],
            )
        ]

    def verify(self, path: Path) -> Certificate:
        certificates = self.verify_many(path)
        if len(certificates) == 1:
            return certificates[0]
        findings: List[Finding] = []
        for certificate in certificates:
            findings.extend(certificate.findings)
        counts = {
            CERTIFIED: sum(1 for item in certificates if item.verdict == CERTIFIED),
            CONDITIONAL: sum(1 for item in certificates if item.verdict == CONDITIONAL),
            REJECTED: sum(1 for item in certificates if item.verdict == REJECTED),
        }
        if not certificates:
            findings.append(_blocker("empty_evidence", f"No Runs found in {path}"))
            verdict = REJECTED
        elif counts[REJECTED]:
            verdict = REJECTED
        elif counts[CONDITIONAL]:
            verdict = CONDITIONAL
        else:
            verdict = CERTIFIED
        return Certificate(
            run_key="<all>",
            verdict=verdict,
            findings=findings,
            metrics={"runs": len(certificates), "counts": counts},
            log_path=str(path),
        )

    def _verify_directory(self, path: Path) -> List[Certificate]:
        certificates: List[Certificate] = []
        if not path.is_dir():
            return [
                Certificate(
                    run_key="<runs-dir>",
                    verdict=REJECTED,
                    findings=[
                        _blocker("missing_runs_dir", f"No runs directory: {path}")
                    ],
                )
            ]
        manifest_paths = sorted(path.glob("*.manifest.json"))
        known = {item.name.removesuffix(".manifest.json") for item in manifest_paths}
        for manifest_path in manifest_paths:
            run_key = manifest_path.name.removesuffix(".manifest.json")
            log_path = path / f"{run_key}.jsonl"
            certificates.append(verify_run(log_path, manifest_path))
        for log_path in sorted(path.glob("*.jsonl")):
            run_key = log_path.name.removesuffix(".jsonl")
            if run_key in known:
                continue
            certificates.append(
                Certificate(
                    run_key=run_key,
                    verdict=REJECTED,
                    findings=[
                        _blocker(
                            "missing_manifest",
                            f"Raw log {log_path.name} has no manifest",
                            run_key,
                        )
                    ],
                    log_path=str(log_path),
                )
            )
        if not certificates:
            certificates.append(
                Certificate(
                    run_key="<runs-dir>",
                    verdict=REJECTED,
                    findings=[_blocker("empty_evidence", f"No Runs found in {path}")],
                )
            )
        return certificates
