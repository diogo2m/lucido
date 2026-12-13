"""The fixed-order context pipeline.

Order is part of the contract:
``ContextFilter -> ContextStructurer -> Formatter -> VocabularyTransformer ->
TemplatePolicy -> PromptComposer``.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..types import Entity, Intent, MemoryView
from .filters import RawFilter
from .formatters import DatFormatter
from .structurers import ProgressiveDisclosureStructurer
from .templates import (
    ContextPlan,
    DefaultPromptComposer,
    DefaultTemplatePolicy,
)
from .vocabulary import CommonWordVocabulary


class ContextPipeline:
    def __init__(
        self,
        *,
        filter: Any = None,
        structurer: Any = None,
        formatter: Any = None,
        vocabulary: Any = None,
        template_policy: Any = None,
        composer: Any = None,
    ) -> None:
        self.filter = filter or RawFilter()
        self.structurer = structurer or ProgressiveDisclosureStructurer()
        self.formatter = formatter or DatFormatter()
        self.vocabulary = vocabulary or CommonWordVocabulary()
        self.template_policy = template_policy or DefaultTemplatePolicy()
        self.composer = composer or DefaultPromptComposer()

    def stages(self) -> Sequence[Any]:
        return (
            self.filter,
            self.structurer,
            self.formatter,
            self.vocabulary,
            self.template_policy,
            self.composer,
        )

    def build(
        self,
        *,
        view: Mapping[str, Any],
        intent: Intent,
        entity: Entity,
        portfolio: Sequence[Any],
        schema: Mapping[str, Any],
        memory_view: MemoryView | None = None,
    ) -> ContextPlan:
        filtered = self.filter.apply(view)
        structured = self.structurer.apply(filtered)
        telemetry = self.formatter.apply(structured)
        telemetry = self.vocabulary.apply(telemetry)
        return self.template_policy.plan(
            intent=intent,
            entity=entity,
            telemetry=telemetry,
            portfolio=portfolio,
            schema=schema,
            memory_view=memory_view or MemoryView(),
        )

    def compose(self, plan: ContextPlan) -> str:
        return self.composer.compose(plan)
