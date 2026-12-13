"""Example LUCIDO plugins: toy and domain-inspired network scenarios."""

from .abr import (
    ABRConservative,
    ABRIntentScorer,
    ABRMaxQuality,
    ABRScenario,
    ABRThroughputGuard,
)
from .heuristics import FirstFit, LeastLoaded, LowestLatency
from .intent import KeywordIntentPolicy
from .sfc import (
    SFCBestFit,
    SFCFirstFit,
    SFCIntentScorer,
    SFCLowestDelay,
    SFCScenario,
)
from .toy import ToyIntentScorer, ToyScenario, toy_latency_intent
from .wan import (
    WANEqualSplit,
    WANHeadroom,
    WANIntentScorer,
    WANLowestDelay,
    WANScenario,
)

__all__ = [
    "ABRConservative",
    "ABRIntentScorer",
    "ABRMaxQuality",
    "ABRScenario",
    "ABRThroughputGuard",
    "FirstFit",
    "KeywordIntentPolicy",
    "LeastLoaded",
    "LowestLatency",
    "SFCBestFit",
    "SFCFirstFit",
    "SFCIntentScorer",
    "SFCLowestDelay",
    "SFCScenario",
    "ToyIntentScorer",
    "ToyScenario",
    "WANEqualSplit",
    "WANHeadroom",
    "WANIntentScorer",
    "WANLowestDelay",
    "WANScenario",
    "toy_latency_intent",
]
