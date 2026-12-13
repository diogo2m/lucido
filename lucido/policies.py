"""Default model-failure policies.

A provider reports ModelFailure; the policy decides what the runtime does next.
There is no silent retry.
"""

from __future__ import annotations

from typing import Any, Mapping

from .errors import ModelFailure
from .types import FailureAction, FailureResponse


class AbortOnFailure:
    name = "abort"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def on_failure(self, failure: ModelFailure, attempt: int) -> FailureResponse:
        return FailureResponse(
            FailureAction.ABORT, reason=f"{failure.kind}: {failure.detail}"
        )


class RetryPolicy:
    name = "retry"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.retries = int(config.get("retries", 1))
        if self.retries < 0:
            raise ValueError("retries must be >= 0")
        self.escalation_provider = config.get("escalation_provider")

    def on_failure(self, failure: ModelFailure, attempt: int) -> FailureResponse:
        if attempt < self.retries:
            return FailureResponse(FailureAction.RETRY, reason=f"retry {attempt + 1}")
        if self.escalation_provider is not None:
            return FailureResponse(
                FailureAction.ESCALATE,
                provider=self.escalation_provider,
                reason="escalate after retries",
            )
        return FailureResponse(FailureAction.ABORT, reason="retries exhausted")
