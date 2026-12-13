"""Minimal authorial system for the tutorial: place jobs on GPU workers."""

from .heuristics import FastestWorker, FirstAvailable, LeastLoadedWorker
from .scenario import TaskIntentScorer, TaskScenario

__all__ = [
    "FastestWorker",
    "FirstAvailable",
    "LeastLoadedWorker",
    "TaskIntentScorer",
    "TaskScenario",
]
