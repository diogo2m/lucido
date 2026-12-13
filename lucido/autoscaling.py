"""Asymmetric model-tier selection driven by hard-verification outcomes."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Mapping


@dataclass(frozen=True)
class TierTransition:
    tier_before: int
    tier_after: int
    event: str
    failure_rate: float
    reason: str


class AsymmetricAutoscaler:
    """Escalate quickly on invalid proposals and demote after a clean streak.

    The tier numbers are one-based. Only hard-verification outcomes are
    observed; recovery success does not erase a failure in the original model
    proposal.
    """

    name = "asymmetric"

    def __init__(
        self,
        config: Mapping[str, Any] | None = None,
        *,
        tier_count: int | None = None,
        initial_tier: int | None = None,
        window: int | None = None,
        failure_threshold: float | None = None,
        consecutive_failures: int | None = None,
        clean_decisions: int | None = None,
    ) -> None:
        config = dict(config or {})
        self.tier_count = int(
            tier_count if tier_count is not None else config.get("tier_count", 1)
        )
        self.initial_tier = int(
            initial_tier if initial_tier is not None else config.get("initial_tier", 1)
        )
        self.window = int(window if window is not None else config.get("window", 5))
        self.failure_threshold = float(
            failure_threshold
            if failure_threshold is not None
            else config.get("failure_threshold", 0.3)
        )
        self.consecutive_failures = int(
            consecutive_failures
            if consecutive_failures is not None
            else config.get("consecutive_failures", 2)
        )
        self.clean_decisions = int(
            clean_decisions
            if clean_decisions is not None
            else config.get("clean_decisions", 30)
        )
        if self.tier_count < 1:
            raise ValueError("tier_count must be >= 1")
        if not 1 <= self.initial_tier <= self.tier_count:
            raise ValueError("initial_tier must be within the available model tiers")
        if self.window < 1:
            raise ValueError("autoscaler window must be >= 1")
        if not 0.0 <= self.failure_threshold <= 1.0:
            raise ValueError("failure_threshold must be between 0 and 1")
        if self.consecutive_failures < 1:
            raise ValueError("consecutive_failures must be >= 1")
        if self.clean_decisions < 1:
            raise ValueError("clean_decisions must be >= 1")
        self.reset()

    @property
    def current_tier(self) -> int:
        return self._current_tier

    def reset(self) -> None:
        self._current_tier = self.initial_tier
        self._window: Deque[bool] = deque(maxlen=self.window)
        self._consecutive_failures = 0
        self._clean_streak = 0

    def observe(self, *, validation_passed: bool) -> TierTransition:
        before = self._current_tier
        failed = not validation_passed
        self._window.append(failed)

        if failed:
            self._consecutive_failures += 1
            self._clean_streak = 0
        else:
            self._consecutive_failures = 0
            self._clean_streak += 1

        failure_rate = sum(self._window) / len(self._window)
        event = "none"
        if failed and self._current_tier < self.tier_count and (
            self._consecutive_failures >= self.consecutive_failures
            or (
                len(self._window) == self.window
                and failure_rate > self.failure_threshold
            )
        ):
            self._current_tier += 1
            event = "escalate"
        elif (
            validation_passed
            and self._current_tier > 1
            and self._clean_streak >= self.clean_decisions
        ):
            self._current_tier -= 1
            event = "deescalate"
            self._clean_streak = 0

        reason = (
            f"failure_rate={failure_rate:.2f} over W={len(self._window)}; "
            f"consecutive_failures={self._consecutive_failures}; "
            f"clean_streak={self._clean_streak}"
        )
        return TierTransition(
            tier_before=before,
            tier_after=self._current_tier,
            event=event,
            failure_rate=failure_rate,
            reason=reason,
        )
