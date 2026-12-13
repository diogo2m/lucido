"""Framework exceptions.

Normal decision outcomes are typed values (see ``lucido.types.DecisionOutcome``).
Exceptions are reserved for broken plugins, programmer errors, and transport
failures that the runtime cannot classify as a decision.
"""

from __future__ import annotations

from typing import Optional

MODEL_FAILURE_KINDS = frozenset({"connection", "timeout", "truncated", "transport"})


class LucidoError(Exception):
    """Base class for framework errors."""


class PluginError(LucidoError):
    """A plugin is missing, misconfigured, or violated its contract."""


class ConfigError(LucidoError):
    """A configuration mapping could not be validated or resolved."""


class ParseError(LucidoError):
    """A complete model response does not satisfy the scenario's output schema."""


class IntentResolutionError(LucidoError):
    """Free-text intent could not be resolved into a structured intent."""


class EvidenceError(LucidoError):
    """Evidence could not be read or written."""


class ModelFailure(LucidoError):
    """Transport-level model failure.

    Connection, timeout, and truncated transport are not decision failures; the
    provider reports them so the ``ModelPolicy`` can retry, escalate, or abort.
    """

    def __init__(self, kind: str, detail: str, *, provider: Optional[str] = None):
        if kind not in MODEL_FAILURE_KINDS:
            raise ValueError(
                f"unknown ModelFailure kind {kind!r}; expected one of "
                f"{sorted(MODEL_FAILURE_KINDS)}"
            )
        self.kind = kind
        self.detail = detail
        self.provider = provider
        super().__init__(f"{kind}: {detail}")
