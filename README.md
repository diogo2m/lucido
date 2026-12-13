# LUCIDO

LUCIDO is a Python library for hallucination-resistant network decisions. It
provides a default prompt pipeline, a mandatory validation gate, deterministic
recovery, heuristic fallbacks, model-tier scaling, and append-only evidence.

The production-oriented interface is `Lucido`: provide a model, the current
network state, and callbacks for validation and application. The snapshot is
passed to the default prompt template together with the operator intent.

## Install

```bash
pip install -e .
```

Optional example plugins:

```bash
pip install -e . -e ./examples/plugins
```

The core has no runtime dependencies. The Ollama and OpenAI-compatible
transports use the Python standard library.

## Quick start

```python
from lucido import (
    Action,
    FakeProvider,
    HallucinationType,
    Intent,
    Lucido,
    VerificationEvent,
    Violation,
)

state = {
    "demand_mbps": 70,
    "paths": {
        "edge-a": {"free_mbps": 100, "delay_ms": 8},
        "core": {"free_mbps": 200, "delay_ms": 25},
    },
}
installed = []


def validate(network_state, action):
    path = action.parameters.get("path")
    if path not in network_state["paths"]:
        return VerificationEvent.failed(
            (Violation(HallucinationType.TOPOLOGICAL_STRUCTURAL, "top.unknown_path"),)
        )
    if network_state["paths"][path]["free_mbps"] >= network_state["demand_mbps"]:
        return VerificationEvent.passed()
    return VerificationEvent.failed(
        (Violation(HallucinationType.CONSTRAINT_CAPACITY, "cap.link_capacity"),)
    )


def apply(network_state, action):
    installed.append(action.parameters["path"])


def safe_route(network_state):
    return Action("route", {"path": "edge-a"})

route_schema = {
    "type": "object",
    "required": ["name", "parameters"],
    "properties": {
        "name": {"type": "string", "enum": ["route"]},
        "parameters": {
            "type": "object",
            "required": ["path"],
            "properties": {
                "path": {"type": "string", "enum": ["edge-a", "core"]}
            },
            "additionalProperties": False,
        },
    },
    "additionalProperties": False,
}

lucido = Lucido(
    intent=Intent(
        "latency",
        "Minimize end-to-end delay while respecting link capacity.",
        {"objective": "minimize delay_ms", "direction": "lower is better"},
    ),
    # FakeProvider scripts a bad answer to exercise recovery; real providers
    # receive route_schema and constrain generation to its allowed paths.
    provider=FakeProvider({
        "responses": [{
            "primary_decision": {
                "name": "route",
                "parameters": {"path": "phantom"},
            },
            "heuristic_vote": "safe_route",
            "reasoning": "try the closest path",
        }]
    }),
    validate=validate,
    apply=apply,
    fallbacks={"safe_route": safe_route},
    recovery=lambda state, action, result: Action("route", {"path": "edge-a"}),
    action_schema=route_schema,
)

decision = lucido.decide(state=state)
print(decision.outcome, decision.committed_action)
```

This example runs without a model server. Replace `FakeProvider` with
`OllamaProvider({"model": "qwen2.5:1.5b"})` or another provider for inference.
`validate(state, action)` returns a `VerificationEvent`; `apply(state, action)`
is called only after the action passes the hard gate. `fallbacks` maps stable
names to functions that receive the current state and return an `Action`.

The schema above constrains action names and parameters. LUCIDO requires an
`action_schema` by default; supply a domain-specific schema and, when needed, a
`parse_action=` callback. The permissive generic schema is available only through
the explicit `allow_unconstrained=True` opt-out, which emits a runtime warning
and increases hallucination risk. The output envelope is:

```json
{
  "primary_decision": {"name": "route", "parameters": {"path": "edge-a"}},
  "heuristic_vote": "safe_route",
  "reasoning": "..."
}
```

## Intent and prompt template

`intent` is the operator's high-level objective. It stays in effect across
decisions until changed:

```python
lucido.set_intent(Intent("resilience", "Preserve alternate paths."))
```

For a one-off decision, pass an override without changing the default:

```python
decision = lucido.decide(
    state=network_controller.snapshot(),
    intent=Intent("capacity", "Preserve spare link capacity."),
)
```

`prompt_template` is separate from `intent`. By default, LUCIDO uses its
four-part template and inserts both the current intent and the network snapshot.
Pass a template string or a `PromptTemplate` implementation to customize it.
Advanced users can instead pass a complete `ContextPipeline` to `context=`.

## Recovery and adaptive inference

- `recovery=` is an optional function `(state, action, verification) ->
  Action | None`. LUCIDO verifies the repaired action again.
- If repair is absent or fails, LUCIDO validates the voted fallback strategies
  and commits only a hard-valid result.
- `model_tiers=[...]` optionally enables asymmetric scaling. The default
  autoscaler uses a five-decision window, a 0.3 failure threshold, two
  consecutive failures for early escalation, and 30 clean decisions before
  demotion. Configure it with `autoscaler_config=`.
- Transport failures are handled separately by `model_policy=`.
- `intent_scorer=` is optional. When supplied, it enables policy/intent-drift
  measurement and `observe`, `adjust`, or `recover` behavior. It can be an
  object with `score(entity, action)` or a callback
  `intent_scorer(state, action, intent)`.

Every `decide()` call writes one JSONL Decision Record and manifest to
`lucido-runs/` by default. Change the directory with `evidence_dir=` or provide
an `EvidenceStore` using `evidence=`. Validate the output with:

```bash
lucido validate lucido-runs
```

## Advanced integration

The callback interface is the short path. For batched sessions or custom plugin
registries, the lower-level contracts remain available:

```python
from lucido import DecisionEngine, SessionRunner
```

Main modules include `lucido.types`, `lucido.protocols`, `lucido.engine`,
`lucido.context`, `lucido.evidence`, `lucido.registry`, and `lucido.providers`.
The command line offers `lucido run`, `lucido plugins`, and `lucido validate`.

## Development

```bash
pip install -e ".[dev]" -e ./examples/plugins -e ./examples/custom_system
python -m pytest -q
```
