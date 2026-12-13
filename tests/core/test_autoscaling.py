from __future__ import annotations

from lucido.autoscaling import AsymmetricAutoscaler


def test_rolling_failure_rate_escalates_without_consecutive_failures():
    autoscaler = AsymmetricAutoscaler(
        tier_count=3,
        window=2,
        failure_threshold=0.4,
        consecutive_failures=3,
        clean_decisions=2,
    )

    assert autoscaler.observe(validation_passed=False).event == "none"
    assert autoscaler.observe(validation_passed=True).event == "none"
    transition = autoscaler.observe(validation_passed=False)

    assert transition.event == "escalate"
    assert transition.tier_before == 1
    assert transition.tier_after == 2
    assert transition.failure_rate == 0.5


def test_reset_returns_to_the_initial_tier_and_clears_feedback():
    autoscaler = AsymmetricAutoscaler(
        tier_count=3,
        consecutive_failures=1,
        initial_tier=2,
    )
    autoscaler.observe(validation_passed=False)
    assert autoscaler.current_tier == 3

    autoscaler.reset()

    assert autoscaler.current_tier == 2
    assert autoscaler.observe(validation_passed=True).event == "none"
