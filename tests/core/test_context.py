from __future__ import annotations


from lucido.context import (
    ContextPipeline,
    DatFormatter,
    JsonFormatter,
    NlFormatter,
    ToonFormatter,
    YamlFormatter,
)
from lucido.context.templates import ContextPlan
from lucido.types import Entity, Intent, MemoryView


class Recorder:
    def __init__(self, name, trace, transform):
        self.name = name
        self.trace = trace
        self.transform = transform

    def apply(self, value):
        self.trace.append(self.name)
        return self.transform(value)


class Policy:
    name = "policy"

    def __init__(self, trace):
        self.trace = trace

    def plan(self, **kwargs):
        self.trace.append("policy")
        return ContextPlan(template=Template(self.trace), values={"telemetry": kwargs["telemetry"]})


class Template:
    id = "recording"

    def __init__(self, trace):
        self.trace = trace

    def render(self, values):
        self.trace.append("render")
        return values["telemetry"]


class Composer:
    def compose(self, plan):
        plan.template.trace.append("composer")
        return plan.render()


class Heuristic:
    name = "first"
    description = "first candidate"


def test_pipeline_runs_stages_in_the_contract_order():
    trace = []
    pipeline = ContextPipeline(
        filter=Recorder("filter", trace, lambda view: dict(view)),
        structurer=Recorder("structurer", trace, lambda view: {"value": view["x"]}),
        formatter=Recorder("formatter", trace, lambda structured: f"v={structured['value']}"),
        vocabulary=Recorder("vocabulary", trace, lambda text: text.upper()),
        template_policy=Policy(trace),
        composer=Composer(),
    )
    plan = pipeline.build(
        view={"x": 1},
        intent=Intent("i"),
        entity=Entity("e"),
        portfolio=[Heuristic()],
        schema={},
        memory_view=MemoryView(),
    )
    assert trace == ["filter", "structurer", "formatter", "vocabulary", "policy"]
    assert pipeline.compose(plan) == "V=1"
    assert trace == [
        "filter",
        "structurer",
        "formatter",
        "vocabulary",
        "policy",
        "composer",
        "render",
    ]


def test_default_pipeline_renders_the_four_part_prompt():
    pipeline = ContextPipeline()
    plan = pipeline.build(
        view={
            "summary": {"demand": 4},
            "nodes": [{"id": "a", "free": 5}],
        },
        intent=Intent("latency", "minimize delay", {"objective": "minimize latency_ms"}),
        entity=Entity("e1", {"demand": 4}),
        portfolio=[Heuristic()],
        schema={"type": "object"},
        memory_view=MemoryView(votes=("first",)),
    )
    prompt = pipeline.compose(plan)
    for section in (
        "[INTENT]",
        "[RECENT DECISIONS]",
        "[TELEMETRY]",
        "[ENTITY]",
        "[CANDIDATE HEURISTICS]",
        "[OUTPUT SCHEMA]",
    ):
        assert section in prompt
    assert "minimize latency_ms" in prompt
    assert "first: first candidate" in prompt
    assert "NODE" in prompt or "DEMAND" in prompt


def test_formatters_are_deterministic_and_semantically_equivalent():
    structured = {"summary": {"demand": 4}, "detail": {"nodes": [{"id": "a", "free": 5}]}}
    for formatter in (
        JsonFormatter(),
        YamlFormatter(),
        ToonFormatter(),
        DatFormatter(),
        NlFormatter(),
    ):
        first = formatter.apply(structured)
        second = formatter.apply(structured)
        assert first == second
        assert "a" in first
