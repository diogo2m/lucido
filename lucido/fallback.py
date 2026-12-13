"""Deterministic fallback election over the last W votes."""

from __future__ import annotations

from collections import Counter
from typing import Any, Mapping, Sequence


class VoteWindowFallback:
    """Rank by vote count in the last ``window`` votes, then portfolio order."""

    name = "vote_window"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.window = int(config.get("window", 5))
        if self.window < 1:
            raise ValueError("fallback window must be >= 1")

    def elect(self, votes: Sequence[str], portfolio: Sequence[str]) -> Sequence[str]:
        order = {name: index for index, name in enumerate(portfolio)}
        recent = list(votes)[-self.window :]
        counts = Counter(name for name in recent if name in order)
        return tuple(
            sorted(order, key=lambda name: (-counts.get(name, 0), order[name]))
        )


class PortfolioOrderFallback:
    """Ignore votes and return the declared portfolio order."""

    name = "portfolio_order"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def elect(self, votes: Sequence[str], portfolio: Sequence[str]) -> Sequence[str]:
        return tuple(portfolio)
