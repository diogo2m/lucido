"""Prompt templates and the deterministic template policy."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..errors import PluginError
from ..types import Entity, Intent, MemoryView


@dataclass(frozen=True)
class ContextPlan:
    """The data a composer needs. Stable ordering, no hidden state."""

    template: Any
    values: Mapping[str, str] = field(default_factory=dict)

    def render(self) -> str:
        return self.template.render(self.values)

    def to_dict(self) -> Mapping[str, Any]:
        return {
            "template": getattr(self.template, "id", type(self.template).__name__),
            "values": dict(self.values),
        }


DEFAULT_TEMPLATE = """You are a domain-agnostic decision controller.

[INTENT]
{intent_name}: {intent_description}
Objective direction: {objective}
Intent parameters: {intent_parameters}

[RECENT DECISIONS]
{memory}

[TELEMETRY]
{telemetry}

[ENTITY]
{entity}

[CANDIDATE HEURISTICS]
{portfolio}

[OUTPUT SCHEMA]
{schema}

Choose the action that best satisfies the objective in the direction stated above.
The primary decision is the action itself. The heuristic vote is the fallback
candidate used only when the primary action fails hard verification.
Return exactly one JSON object with primary_decision, heuristic_vote, and
reasoning. Do not add prose outside the JSON object.
"""


class DefaultPromptTemplate:
    id = "default"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.text = str(config.get("text", DEFAULT_TEMPLATE))
        self.id = str(config.get("id", self.id))

    def render(self, values: Mapping[str, str]) -> str:
        try:
            return self.text.format_map(dict(values))
        except KeyError as exc:
            raise PluginError(f"prompt template references unknown value {exc}") from exc


class DefaultTemplatePolicy:
    """No adaptation by default: the same plan for every decision."""

    name = "default"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.template = config.get("template") or DefaultPromptTemplate(config)

    def plan(
        self,
        *,
        intent: Intent,
        entity: Entity,
        telemetry: str,
        portfolio: Sequence[Any],
        schema: Mapping[str, Any],
        memory_view: MemoryView,
    ) -> ContextPlan:
        portfolio_text = "\n".join(
            f"- {item.name}: {item.description}" for item in portfolio
        )
        if memory_view.votes:
            memory_text = "Recent heuristic votes: " + ", ".join(memory_view.votes)
        else:
            memory_text = "No recent heuristic votes."
        values = {
            "intent_name": intent.name,
            "intent_description": intent.description,
            "objective": str(
                intent.parameters.get("objective") or intent.description or intent.name
            ),
            "intent_parameters": json.dumps(
                dict(intent.parameters), sort_keys=True, default=str
            ),
            "memory": memory_text,
            "telemetry": telemetry,
            "entity": json.dumps(
                {"entity_id": entity.entity_id, **dict(entity.attributes)},
                sort_keys=True,
                default=str,
            ),
            "portfolio": portfolio_text,
            "schema": json.dumps(dict(schema), sort_keys=True, default=str),
        }
        return ContextPlan(template=self.template, values=values)


class DefaultPromptComposer:
    name = "default"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def compose(self, plan: ContextPlan) -> str:
        return plan.render()
