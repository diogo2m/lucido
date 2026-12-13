"""The synchronous decision engine.

Order is fixed: intent -> context -> prompt -> provider -> parse -> hard verify
-> intent evaluate/observe/adjust -> commit -> evidence/memory.
"""

from __future__ import annotations

import json
import time
from typing import Any, Mapping, Optional, Sequence, Tuple

from .autoscaling import AsymmetricAutoscaler
from .context.pipeline import ContextPipeline
from .errors import ConfigError, ModelFailure, ParseError, PluginError
from .evidence.records import record_from_decision
from .evidence.store import NoopEvidence
from .fallback import VoteWindowFallback
from .memory import (
    InMemoryMemory,
    drift_adjusted_event,
    hallucination_feedback_event,
    model_failure_event,
    outcome_event,
    vote_event,
)
from .policies import AbortOnFailure
from .types import (
    Action,
    Adjustment,
    Decision,
    DecisionOutcome,
    DriftAction,
    Entity,
    FailureAction,
    FallbackAttempt,
    GenerationRequest,
    GenerationResult,
    HallucinationType,
    Intent,
    IntentScore,
    MemoryEvent,
    ModelDecision,
    VerificationEvent,
    Violation,
)


class DecisionEngine:
    def __init__(
        self,
        *,
        scenario: Any,
        provider: Any,
        portfolio: Sequence[Any],
        context: Any = None,
        fallback_policy: Any = None,
        repairer: Any = None,
        model_tiers: Optional[Sequence[Any]] = None,
        autoscaler: Any = None,
        memory: Any = None,
        evidence: Any = None,
        model_policy: Any = None,
        intent_scorer: Any = None,
        on_intent_drift: str = "observe",
        drift_margin: float = 0.0,
        max_attempts: int = 3,
        history_window: int = 1000,
        prompt_storage: str = "hash",
        run_key: str = "local",
        config: Mapping[str, Any] | None = None,
    ) -> None:
        self.scenario = scenario
        if model_tiers is None:
            if autoscaler is not None:
                raise ConfigError("an autoscaler requires model_tiers")
            self.model_tiers: Tuple[Any, ...] = ()
            self.autoscaler = None
            self.provider = provider
        else:
            self.model_tiers = tuple(model_tiers)
            if not self.model_tiers:
                raise ConfigError("model_tiers must contain at least one provider")
            self.autoscaler = (
                autoscaler
                if autoscaler is not None
                else AsymmetricAutoscaler(tier_count=len(self.model_tiers))
            )
            if not all(
                hasattr(self.autoscaler, attribute)
                for attribute in ("current_tier", "observe", "reset")
            ):
                raise ConfigError(
                    "autoscaler must expose current_tier, observe(), and reset()"
                )
            self.provider = self.model_tiers[0]
        self.portfolio = tuple(portfolio)
        if not self.portfolio:
            raise ConfigError("the heuristic portfolio must not be empty")
        self._heuristics = {heuristic.name: heuristic for heuristic in self.portfolio}
        if len(self._heuristics) != len(self.portfolio):
            raise ConfigError("heuristic names must be unique")
        self.context = context or ContextPipeline()
        self.fallback_policy = fallback_policy or VoteWindowFallback()
        self.repairer = repairer
        self.memory = memory or InMemoryMemory()
        self.evidence = evidence or NoopEvidence()
        self.model_policy = model_policy or AbortOnFailure()
        self.intent_scorer = (
            intent_scorer
            if intent_scorer is not None
            else getattr(scenario, "intent_scorer", None)
        )
        try:
            self.on_intent_drift = DriftAction(on_intent_drift)
        except ValueError as exc:
            raise ConfigError(
                f"on_intent_drift must be one of "
                f"{[item.value for item in DriftAction]}; got {on_intent_drift!r}"
            ) from exc
        self.drift_margin = float(drift_margin)
        self.max_attempts = max(1, int(max_attempts))
        self.history_window = int(history_window)
        if prompt_storage not in ("hash", "full"):
            raise ConfigError("prompt_storage must be 'hash' or 'full'")
        self.prompt_storage = prompt_storage
        self.run_key = run_key
        self.config = dict(config or {})
        self.seed = int(self.config.get("seed", 0))
        self._decision_index = 0

    def reset(self) -> None:
        self._decision_index = 0
        if self.autoscaler is not None:
            self.autoscaler.reset()

    def decide(self, entity: Entity, intent: Intent) -> Decision:
        started = time.perf_counter()
        events: list[MemoryEvent] = []

        view = self.scenario.view(entity)
        schema = self.scenario.action_schema(view)
        plan = self.context.build(
            view=view,
            intent=intent,
            entity=entity,
            portfolio=self.portfolio,
            schema=schema,
            memory_view=self.memory.view(window=5),
        )
        prompt = self.context.compose(plan)

        provider, model_tier = self._select_model_tier()
        generation, failure = self._generate(
            prompt, schema, entity.entity_id, events, provider
        )
        if failure is not None:
            self._emit(
                outcome_event(
                    entity.entity_id,
                    outcome=DecisionOutcome.FAILED.value,
                    fallback_used=False,
                    intent_drift=False,
                ),
                events,
            )
            decision = Decision(
                entity_id=entity.entity_id,
                intent=intent,
                outcome=DecisionOutcome.FAILED,
                context_plan=plan.to_dict(),
                prompt=prompt,
                model_failure=failure,
                model_tier=model_tier,
                next_model_tier=(
                    self.autoscaler.current_tier if self.autoscaler is not None else None
                ),
                autoscaler_event="none" if model_tier is not None else None,
                autoscaler_reason=(
                    "transport failure; no validation feedback"
                    if model_tier is not None
                    else ""
                ),
                memory_events=tuple(events),
                duration_ms=(time.perf_counter() - started) * 1000,
            )
            return self._append_evidence(decision)

        raw_output = generation.raw_text if generation else ""
        model_decision, parse_error = self._parse(raw_output)
        if model_decision is not None:
            self._emit(
                vote_event(entity.entity_id, model_decision.vote), events
            )

        verification_started = time.perf_counter()
        if model_decision is not None:
            challenge = model_decision.action
            try:
                verification = self.scenario.check(entity, challenge)
            except Exception as exc:  # pragma: no cover - defensive
                raise PluginError(
                    f"scenario.check raised for entity {entity.entity_id!r}: {exc}"
                ) from exc
        else:
            verification = VerificationEvent.failed(
                (
                    Violation(
                        HallucinationType.SYNTACTIC_INTERFACE,
                        "syn.parse_error",
                        parse_error or "model output does not match the schema",
                    ),
                ),
                parse_error or "schema violation",
            )

        tier_transition = (
            self.autoscaler.observe(validation_passed=verification.ok)
            if self.autoscaler is not None
            else None
        )
        proposed = model_decision.action if model_decision else None
        committed: Optional[Action] = None
        committed_verification: Optional[VerificationEvent] = None
        fallback_used = False
        fallback_heuristic: Optional[str] = None
        fallback_attempts: Tuple[FallbackAttempt, ...] = ()
        repair_attempted = False
        repair_action: Optional[Action] = None
        repair_verification: Optional[VerificationEvent] = None
        repair_used = False

        if verification.ok and proposed is not None:
            committed = proposed
            committed_verification = verification
        else:
            if self.repairer is not None and proposed is not None:
                repair_attempted = True
                try:
                    repair_action = self.repairer.repair(
                        entity=entity,
                        view=view,
                        action=proposed,
                        verification=verification,
                    )
                except Exception as exc:
                    raise PluginError(
                        f"repair policy raised for entity {entity.entity_id!r}: {exc}"
                    ) from exc
                if repair_action is not None:
                    if not isinstance(repair_action, Action):
                        raise PluginError("repair policy must return Action or None")
                    try:
                        repair_verification = self.scenario.check(
                            entity, repair_action
                        )
                    except Exception as exc:  # pragma: no cover - defensive
                        raise PluginError(
                            f"scenario.check raised for repaired action "
                            f"{entity.entity_id!r}: {exc}"
                        ) from exc
                    if repair_verification.ok:
                        committed = repair_action
                        committed_verification = repair_verification
                        repair_used = True

            if not repair_used:
                (
                    committed,
                    committed_verification,
                    fallback_heuristic,
                    fallback_attempts,
                ) = self._elect_fallback(entity, view)
                fallback_used = committed is not None

        verification_ms = (time.perf_counter() - verification_started) * 1000
        outcome = (
            DecisionOutcome.SERVED if committed is not None else DecisionOutcome.REJECTED
        )
        if fallback_used or repair_used:
            outcome = DecisionOutcome.ADJUSTED

        score: Optional[IntentScore] = None
        best_score: Optional[IntentScore] = None
        drift = False
        adjustment: Optional[Adjustment] = None

        if committed is not None and self.intent_scorer is not None:
            score = self.intent_scorer.score(entity, committed)
            best_action, best_score, best_verification = self._best_intent_action(
                entity, view
            )
            drift = (
                best_score is not None
                and score.value + self.drift_margin < best_score.value
            )

            if drift:
                self._emit(
                    hallucination_feedback_event(
                        entity.entity_id,
                        first_failure_type=HallucinationType.POLICY_INTENT_DRIFT.value,
                        predicate_ids=["pol.avoidable_intent_miss"],
                    ),
                    events,
                )

                if self.on_intent_drift is DriftAction.ADJUST:
                    if (
                        best_action is not None
                        and best_verification is not None
                        and best_action != committed
                    ):
                        adjustment = Adjustment(
                            committed,
                            best_action,
                            DriftAction.ADJUST.value,
                            score.value,
                            best_score.value,
                        )
                        committed = best_action
                        committed_verification = best_verification
                        score = best_score
                        outcome = DecisionOutcome.ADJUSTED
                elif self.on_intent_drift is DriftAction.RECOVER:
                    (
                        recovered,
                        recovered_verification,
                        recovered_name,
                        recovered_attempts,
                    ) = self._elect_fallback(entity, view)
                    fallback_attempts = fallback_attempts + recovered_attempts
                    if (
                        recovered is not None
                        and recovered != committed
                        and recovered_verification is not None
                    ):
                        adjustment = Adjustment(
                            committed,
                            recovered,
                            DriftAction.RECOVER.value,
                            score.value,
                            self.intent_scorer.score(entity, recovered).value,
                        )
                        committed = recovered
                        committed_verification = recovered_verification
                        fallback_used = True
                        fallback_heuristic = recovered_name
                        score = self.intent_scorer.score(entity, recovered)
                        outcome = DecisionOutcome.ADJUSTED
                    else:
                        committed = None
                        committed_verification = None
                        score = None
                        outcome = DecisionOutcome.REJECTED

        if adjustment is not None:
            self._emit(
                drift_adjusted_event(
                    entity.entity_id,
                    policy=adjustment.policy,
                    original=adjustment.original_action.name,
                    adjusted=adjustment.adjusted_action.name,
                    original_score=adjustment.original_score,
                    adjusted_score=adjustment.adjusted_score,
                ),
                events,
            )

        if verification.first_failure_type is not None:
            self._emit(
                hallucination_feedback_event(
                    entity.entity_id,
                    first_failure_type=verification.first_failure_type.value,
                    predicate_ids=[item.predicate for item in verification.violations],
                ),
                events,
            )

        if committed is not None:
            try:
                self.scenario.apply(entity, committed)
            except Exception as exc:  # pragma: no cover - defensive
                raise PluginError(
                    f"scenario.apply raised for entity {entity.entity_id!r}: {exc}"
                ) from exc

        self._emit(
            outcome_event(
                entity.entity_id,
                outcome=outcome.value,
                fallback_used=fallback_used,
                intent_drift=drift,
            ),
            events,
        )

        decision = Decision(
            entity_id=entity.entity_id,
            intent=intent,
            outcome=outcome,
            proposed_action=proposed,
            committed_action=committed,
            model_decision=model_decision,
            verification=verification,
            committed_verification=committed_verification,
            intent_score=score,
            best_intent_score=best_score,
            intent_drift=drift,
            fallback_used=fallback_used,
            fallback_heuristic=fallback_heuristic,
            fallback_attempts=fallback_attempts,
            repair_attempted=repair_attempted,
            repair_action=repair_action,
            repair_verification=repair_verification,
            repair_used=repair_used,
            model_tier=model_tier,
            next_model_tier=(
                tier_transition.tier_after if tier_transition is not None else None
            ),
            autoscaler_event=(
                tier_transition.event if tier_transition is not None else None
            ),
            autoscaler_reason=(
                tier_transition.reason if tier_transition is not None else ""
            ),
            adjustment=adjustment,
            context_plan=plan.to_dict(),
            prompt=prompt,
            raw_output=raw_output,
            generation=generation,
            evidence={},
            memory_events=tuple(events),
            verification_time_ms=verification_ms,
            duration_ms=(time.perf_counter() - started) * 1000,
        )
        return self._append_evidence(decision)

    def _generate(
        self,
        prompt: str,
        schema: Mapping[str, Any],
        entity_id: str,
        events: list[MemoryEvent],
        selected_provider: Any,
    ) -> Tuple[Optional[GenerationResult], Optional[ModelFailure]]:
        provider = selected_provider
        attempt = 0
        while True:
            try:
                return (
                    provider.generate(
                        GenerationRequest(prompt=prompt, schema=schema, seed=self.seed)
                    ),
                    None,
                )
            except ModelFailure as failure:
                self._emit(
                    model_failure_event(entity_id, failure.kind, failure.detail), events
                )
                response = self.model_policy.on_failure(failure, attempt)
                if response.action is FailureAction.RETRY and attempt + 1 < self.max_attempts:
                    attempt += 1
                    continue
                if (
                    response.action is FailureAction.ESCALATE
                    and response.provider is not None
                    and attempt + 1 < self.max_attempts
                ):
                    provider = response.provider
                    attempt += 1
                    continue
                return None, failure

    def _select_model_tier(self) -> Tuple[Any, Optional[int]]:
        if not self.model_tiers:
            return self.provider, None
        tier = int(self.autoscaler.current_tier)
        if not 1 <= tier <= len(self.model_tiers):
            raise PluginError(
                f"autoscaler selected tier {tier}; expected 1..{len(self.model_tiers)}"
            )
        return self.model_tiers[tier - 1], tier

    def _parse(self, raw: str) -> tuple[Optional[ModelDecision], Optional[str]]:
        try:
            decision = self.scenario.parse(raw)
        except ParseError as exc:
            return None, str(exc)
        except json.JSONDecodeError as exc:
            return None, f"invalid JSON: {exc}"
        except (KeyError, TypeError, ValueError) as exc:
            # Naive parsers surface schema violations as ordinary Python errors.
            return None, f"schema violation: {exc}"
        except Exception as exc:  # pragma: no cover - defensive
            raise PluginError(f"scenario.parse raised: {exc}") from exc
        if not isinstance(decision, ModelDecision):
            raise PluginError("scenario.parse must return ModelDecision")
        if decision.vote not in self._heuristics:
            return None, (
                f"heuristic_vote {decision.vote!r} is not in the portfolio "
                f"{sorted(self._heuristics)}"
            )
        return decision, None

    def _elect_fallback(
        self, entity: Entity, view: Mapping[str, Any]
    ) -> Tuple[
        Optional[Action], Optional[VerificationEvent], Optional[str], Tuple[FallbackAttempt, ...]
    ]:
        votes = self.memory.view(window=self.history_window).votes
        ranked = self.fallback_policy.elect(
            votes, tuple(self._heuristics)
        )
        attempts: list[FallbackAttempt] = []
        best: Optional[
            Tuple[float, int, str, Action, VerificationEvent, Optional[IntentScore]]
        ] = None
        for order, name in enumerate(ranked):
            heuristic = self._heuristics.get(name)
            if heuristic is None:
                continue
            try:
                action = heuristic.propose(view, entity)
            except Exception:
                continue
            verification = self.scenario.check(entity, action)
            score = (
                self.intent_scorer.score(entity, action)
                if verification.ok and self.intent_scorer is not None
                else None
            )
            attempts.append(FallbackAttempt(name, action, verification, score))
            if verification.ok:
                rank = score.value if score is not None else 0.0
                key = (rank, -order)
                if best is None or key > best[:2]:
                    best = (rank, -order, name, action, verification, score)

        if best is None:
            return None, None, None, tuple(attempts)
        _, _, name, action, verification, _ = best
        accepted = tuple(
            FallbackAttempt(
                item.heuristic,
                item.action,
                item.verification,
                item.intent_score,
                accepted=item.heuristic == name and item.action == action,
            )
            for item in attempts
        )
        return action, verification, name, accepted

    def _best_intent_action(
        self, entity: Entity, view: Mapping[str, Any]
    ) -> Tuple[Optional[Action], Optional[IntentScore], Optional[VerificationEvent]]:
        if self.intent_scorer is None:
            return None, None, None
        best: Optional[Tuple[float, int, Action, IntentScore, VerificationEvent]] = None
        for order, heuristic in enumerate(self.portfolio):
            try:
                action = heuristic.propose(view, entity)
            except Exception:
                continue
            verification = self.scenario.check(entity, action)
            if not verification.ok:
                continue
            score = self.intent_scorer.score(entity, action)
            key = (score.value, -order)
            if best is None or key > best[:2]:
                best = (score.value, -order, action, score, verification)
        if best is None:
            return None, None, None
        return best[2], best[3], best[4]

    def _emit(self, event: MemoryEvent, events: list[MemoryEvent]) -> None:
        self.memory.record(event)
        events.append(event)

    def _append_evidence(self, decision: Decision) -> Decision:
        from dataclasses import replace

        record = record_from_decision(
            decision,
            run_key=self.run_key,
            index=self._decision_index,
            prompt_storage=self.prompt_storage,
        )
        self.evidence.append(record)
        self._decision_index += 1
        return replace(decision, evidence=record)
