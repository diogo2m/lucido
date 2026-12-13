"""Explicit redaction evidence wrapper.

Redaction is never automatic: a deployment opts in by naming this store. It
redacts selected textual fields and regex patterns before the JSONL record is
written. Structural fields and the decision summary are preserved so the
verifier can still recompute the Run.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Pattern, Sequence

from .store import JsonlEvidence


class RedactingEvidence(JsonlEvidence):
    name = "redacted_jsonl"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.fields = tuple(
            str(field)
            for field in config.get("fields", ("raw_output", "reasoning", "prompt"))
        )
        self.patterns: Sequence[Pattern[str]] = tuple(
            re.compile(str(pattern)) for pattern in config.get("patterns", ())
        )
        self.replacement = str(config.get("replacement", "[REDACTED]"))
        super().__init__(config)

    def append(self, record: Mapping[str, Any]) -> None:
        super().append(self._redact(dict(record)))

    def _redact(self, value: Any) -> Any:
        if isinstance(value, Mapping):
            return {
                key: (
                    self.replacement
                    if key in self.fields and isinstance(item, str)
                    else self._redact(item)
                )
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [self._redact(item) for item in value]
        if isinstance(value, str):
            result = value
            for pattern in self.patterns:
                result = pattern.sub(self.replacement, result)
            return result
        return value
