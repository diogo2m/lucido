"""Append-only evidence stores."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from ..errors import EvidenceError
from ..types import RunContext
from .records import (
    build_manifest,
    canonical_json,
    sha256_file,
    validate_decision_record,
    validate_manifest,
)


class JsonlEvidence:
    """One append-only JSONL log plus one manifest per Run."""

    name = "jsonl"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.directory = Path(config.get("path", "runs"))
        self.prompt_storage = str(config.get("prompt_storage", "hash"))
        if self.prompt_storage not in ("hash", "full"):
            raise ValueError("prompt_storage must be 'hash' or 'full'")
        self.environment = config.get("environment")
        self._run: Optional[RunContext] = None
        self._manifest: Optional[Dict[str, Any]] = None
        self._handle: Optional[Any] = None
        self._log_path: Optional[Path] = None
        self._manifest_path: Optional[Path] = None
        self._count = 0

    def start_run(self, run: RunContext) -> None:
        if self._handle is not None:
            raise EvidenceError("a Run is already open")
        self.directory.mkdir(parents=True, exist_ok=True)
        safe_key = run.run_key.replace("/", "_").replace("\\", "_")
        self._log_path = self.directory / f"{safe_key}.jsonl"
        self._manifest_path = self.directory / f"{safe_key}.manifest.json"
        for path in (self._log_path, self._manifest_path):
            if path.exists():
                raise EvidenceError(
                    f"Run {run.run_key!r} already exists at {path}; "
                    "append-only evidence is never silently overwritten"
                )
        try:
            self._handle = open(self._log_path, "x", encoding="utf-8")
        except OSError as exc:
            raise EvidenceError(f"cannot create evidence log: {exc}") from exc
        self._manifest = build_manifest(
            run_key=run.run_key,
            scenario=run.scenario,
            seed=run.seed,
            config=run.config,
            prompt_storage=self.prompt_storage,
            environment=self.environment,
        )
        self._run = run
        self._count = 0

    def append(self, record: Mapping[str, Any]) -> None:
        if self._handle is None:
            raise EvidenceError("append called before start_run")
        value = dict(record)
        if self.prompt_storage == "hash":
            value.pop("prompt", None)
        errors = validate_decision_record(value)
        if errors:
            raise EvidenceError("; ".join(errors))
        if value["decision_index"] != self._count:
            raise EvidenceError(
                f"decision_index must be {self._count}; got {value['decision_index']}"
            )
        try:
            self._handle.write(canonical_json(value) + "\n")
            self._handle.flush()
        except OSError as exc:
            raise EvidenceError(f"cannot append evidence: {exc}") from exc
        self._count += 1

    def finalize(self, summary: Mapping[str, Any]) -> Mapping[str, Any]:
        if self._handle is None or self._manifest is None or self._log_path is None:
            raise EvidenceError("finalize called before start_run")
        if self._manifest_path is None:
            raise EvidenceError("evidence manifest path is not set")
        self._handle.close()
        self._handle = None
        self._manifest["decision_log_path"] = str(self._log_path)
        self._manifest["decision_log_sha256"] = sha256_file(self._log_path)
        self._manifest["decision_count"] = self._count
        self._manifest["summary"] = dict(summary)
        errors = validate_manifest(self._manifest)
        if errors:
            raise EvidenceError("; ".join(errors))
        try:
            self._manifest_path.write_text(
                json.dumps(self._manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            raise EvidenceError(f"cannot write evidence manifest: {exc}") from exc
        return dict(self._manifest)

    def close(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None


class NoopEvidence:
    """Explicit no-op evidence for embedded and test use."""

    name = "noop"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def start_run(self, run: RunContext) -> None:
        return None

    def append(self, record: Mapping[str, Any]) -> None:
        return None

    def finalize(self, summary: Mapping[str, Any]) -> Mapping[str, Any]:
        return {}
