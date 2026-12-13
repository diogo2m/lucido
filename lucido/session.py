"""Thin session runner: reset, iterate entities, finalize evidence."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from .evidence.records import summarize_decisions
from .types import Intent, RunContext, SessionResult


class SessionRunner:
    def __init__(
        self,
        engine: Any,
        intent: Intent,
        *,
        seed: int = 0,
        max_decisions: Optional[int] = None,
        run_key: Optional[str] = None,
    ) -> None:
        self.engine = engine
        self.intent = intent
        self.seed = int(seed)
        self.max_decisions = max_decisions
        self.run_key = run_key

    def run(self) -> SessionResult:
        self.engine.scenario.reset(self.seed)
        run_key = self.run_key or (
            f"{self.engine.scenario.name}__seed{self.seed}__"
            f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"
        )
        self.engine.run_key = run_key
        self.engine.seed = self.seed
        self.engine.reset()
        self.engine.evidence.start_run(
            RunContext(
                run_key=run_key,
                scenario=str(self.engine.scenario.name),
                seed=self.seed,
                config=self.engine.config,
            )
        )
        decisions = []
        try:
            for entity in self.engine.scenario.entities():
                if self.max_decisions is not None and len(decisions) >= self.max_decisions:
                    break
                decisions.append(self.engine.decide(entity, self.intent))
        except Exception:
            close = getattr(self.engine.evidence, "close", None)
            if close is not None:
                close()
            raise
        summary = summarize_decisions(decisions)
        self.engine.evidence.finalize(summary)
        return SessionResult(run_key=run_key, decisions=tuple(decisions), summary=summary)
