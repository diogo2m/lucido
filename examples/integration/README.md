# Integration example and onboarding

> Tutorial passo a passo em português: [`docs/tutorial.pt-BR.md`](../../docs/tutorial.pt-BR.md).

This example shows two ways to integrate LUCIDO: the short callback-based API
for an application, and the advanced plugin API for reusable scenarios.

It uses a toy three-node placement domain (`lucido_examples`) so the pipeline is
visible without SFC/ABR/WAN machinery. The core package does not depend on it.

## Install

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e . -e ./examples/plugins
lucido plugins
```

`lucido plugins` must list `toy_placement`, `first_fit`, `least_loaded`,
`lowest_latency`, and the built-in context stages.

## Run without a model (CI path)

```bash
python examples/integration/run.py --provider fake
```

The fake provider replays the scripted responses in `config.json`. The same run
through the CLI:

```bash
lucido run --config examples/integration/config.json --provider fake
lucido validate examples/integration/runs
```

`validate` prints `CERTIFIED`, `CONDITIONAL`, or `REJECTED`. Exit code is `0`
unless a Run is rejected.

### Free-text intent

`IntentPolicy` is optional. When configured, `intent` may be free text and the
policy resolves it before the session starts:

```json
"intent": "minimize latency",
"intent_policy": {"plugin": "keyword_intents", "config": {}}
```

Try the shipped example:

```bash
lucido run --config examples/integration/config-free-text-intent.json --provider fake
```

`keyword_intents` lives in `examples/plugins`; it is a reference rule-based
policy, not a core component. An unresolvable string raises
`IntentResolutionError`.

## LUCIDO recovery and adaptive tiers

Run the complete recovery loop without a real model or API key:

```bash
lucido run --config examples/integration/config-lucido.json
lucido validate examples/integration/runs-lucido
```

The config uses two scripted fake tiers and the `toy_reanchor` repair plugin. It
demonstrates the operational order:

1. A hard-invalid proposal is recorded.
2. The repair plugin proposes a deterministic correction; the runtime verifies
   it before commit.
3. If repair does not produce a valid action, the voted heuristic fallback is
   evaluated and verified before commit.
4. Validation failures promote the next decision to a stronger tier; a clean
   streak eventually permits a demotion.

The autoscaler observes the **original model proposal**, so a successful repair
does not conceal a hallucination. `model_tiers` is an ordered list from weakest
to strongest. Supplying it enables the built-in asymmetric autoscaler; configure
`window`, `failure_threshold`, `consecutive_failures`, and `clean_decisions`
under `autoscaler`. Model transport failures remain the responsibility of
`ModelPolicy` and do not count as validation failures.

Defaults are `window=5`, `failure_threshold=0.3`, two consecutive validation
failures, and 30 clean decisions before demotion. The sample lowers the clean
streak to two so the full cycle is visible in a short run.

`RepairPolicy` is domain-specific and optional. Register it through the
`lucido.repairs` entry-point group; it receives the read-only view, proposed
action, and failed verification. The engine always verifies its returned action
again. Omitting a repair plugin skips Stage 1 and preserves the existing
fallback-only behavior.

Use `--json` to inspect `repair_verification`, `model_tier`,
`next_model_tier`, and `autoscaler_reason` in each decision, or inspect the
append-only JSONL records under the configured evidence directory.

## Run with a real provider (Ollama)

```bash
ollama serve
ollama pull qwen2.5:1.5b
python examples/integration/run.py --provider ollama --model qwen2.5:1.5b
```

The Ollama adapter is transport-only. It uses the local HTTP API, asks for JSON,
sets temperature to 0, and reports connection/timeout/truncated responses as
`ModelFailure` rather than as decision failures.

### Remote provider (OpenAI-compatible)

`openai` is a built-in provider for chat-completions endpoints. It sends the
same prompt, asks for JSON, reports `finish_reason=length` as a truncated
`ModelFailure`, and reads the key from the environment by default:

```json
"provider": {
  "plugin": "openai",
  "config": {
    "url": "https://api.openai.com/v1/chat/completions",
    "model": "your-model",
    "api_key_env": "OPENAI_API_KEY",
    "response_format": "json_object"
  }
}
```

Set `"response_format": "json_schema"` to send the scenario schema as a strict
JSON schema, or pass a mapping for a provider-specific response format. For a
local vLLM/llama.cpp endpoint, point `url` at it and omit the key. Keep
credentials out of committed config files.

Any other transport is still a `Provider` with one method; register it through
the `lucido.providers` entry-point group or the programmatic registry.

## Domain examples

The example package also ships small deterministic ports of the three benchmark
domains. They are illustrative, not benchmark-equivalent, and never import
`simulation/`:

```bash
lucido run --config examples/integration/config-sfc.json --provider fake
lucido run --config examples/integration/config-abr.json --provider fake
lucido run --config examples/integration/config-wan.json --provider fake
lucido validate examples/integration/runs-sfc
lucido validate examples/integration/runs-abr
lucido validate examples/integration/runs-wan
```

| Scenario | Hard invariant | Soft intent |
|---|---|---|
| `sfc_partitioning` | host CPU capacity, chain completeness | chain latency + packing headroom |
| `abr_streaming` | chunk download fits the player buffer | normalized QoE + service floor |
| `wan_te` | link capacity, non-negative splits summing to 1 | maximum path share / balance |

Each config uses scripted fake responses to exercise a different path: SFC shows
intent drift, ABR shows capacity-driven fallback, and WAN shows a valid but
badly balanced split under `observe`.

## What every stage looks like

`run.py` prints the ten stages in order:

1. **Intent** — structured name, description, parameters. The parameters state
   the direction of the objective (`minimize latency_ms`), not just the name.
2. **Context plan** — template id plus the conditioned telemetry after
   `filter → structurer → formatter → vocabulary`.
3. **Prompt** — the four-part template: intent, recent decisions, telemetry,
   entity, portfolio, output schema.
4. **Model output** — raw text exactly as returned by the provider.
5. **Hard verification** — `ok` and every violation with its taxonomy type and
   predicate id.
6. **Intent evaluation** — normalized score, best hard-valid portfolio score,
   and the counterfactual drift flag.
7. **Fallback / adjustment** — every fallback candidate and its hard check, or
   the recorded original/adjusted actions.
8. **Commit** — the outcome (`served`, `rejected`, `failed`, `adjusted`) and the
   committed action.
9. **Evidence** — the exact JSONL record written for this decision.
10. **Memory** — typed events only; raw reasoning stays in the decision and
    evidence, never in Memory.

## What is mandatory, defaulted, adapted, or combined

| Kind | Mandatory | Default | Adapt when | Combine when |
|---|---|---|---|---|
| `ScenarioPlugin` | yes: `reset`, `entities`, `view`, `action_schema`, `parse`, `check`, `apply`, `intent_scorer` | none | your domain has different state, schema, or hard invariants | keep parsing in the scenario, add a separate scorer if scoring is reusable |
| `Provider` | yes | `fake` for tests; `ollama`, `openai` for real runs | you use a different transport or model | retries/escalation belong in `ModelPolicy`, not the provider |
| `Heuristic` portfolio | yes, at least one | none | you need domain algorithms | fallback election ranks the same portfolio |
| `IntentScorer` | yes (on the scenario or passed to the engine) | scenario's `intent_scorer` | scoring is domain-specific | never aggregate scores across scenarios |
| `IntentPolicy` | no | none | you accept free text from an operator | `keyword_intents` is the reference example; resolve text before `decide` |
| `ModelPolicy` | no | `abort` | you want retry or escalation | keep it separate from the provider |
| `FallbackElectionPolicy` | no | `vote_window` (W=5) | you need a different election rule | heuristics stay the same |
| `ContextFilter` | no | `raw` | you need RAG or topology slicing | stack it with a formatter and vocabulary |
| `ContextStructurer` | no | progressive disclosure | your macro/detail split differs | combine with any formatter |
| `Formatter` | no | `dat` | you want JSON/YAML/TOON/NL | switch per run with `--format` |
| `VocabularyTransformer` | no | common words | your domain has different acronyms | keep it before the template policy |
| `TemplatePolicy` / `PromptTemplate` | no | no adaptation | you read `MemoryView` or need extra sections | pair a policy with a template |
| `Memory` | no | in-memory | you need durable feedback | evidence stays separate |
| `EvidenceStore` | no | `jsonl` | you want `noop` or a custom store | pair with the verifier |
| `EvidenceVerifier` | no | `default` | you have extra certification rules | recompute, do not trust the writer |

## Evidence contract

- One append-only JSONL log plus one manifest per Run.
- Each record carries the proposed and committed actions, hard verification,
  taxonomy violations, intent evaluation, usage, and a prompt hash.
- Prompt text is hash-only by default; `"prompt_storage": "full"` is opt-in.
- Redaction is explicit: use the `redacted_jsonl` evidence plugin with
  `fields` (default `raw_output`, `reasoning`, `prompt`) and regex `patterns`.
  It redacts before writing; structural fields and the summary are preserved so
  the verifier can still recompute the Run. The prompt hash is computed before
  redaction, so a redacted full prompt is not a commitment to reproduce the
  original text.
- `lucido validate` independently recomputes the Run summary and rejects digest,
  index, count, closed-set, or mandatory-verification violations.
- `CONDITIONAL` means the evidence is intact but the Run has a major finding
  (for example, a model-transport failure or a dirty tree recorded in the
  environment). `REJECTED` means the evidence cannot be trusted.

The framework keeps the shape of the repository's benchmark evidence contract,
but not its benchmark-only rules (60-epoch envelope, closed scenario set, price
table). Those stay with `simulation/` until the migration effort.

## Acceptance checklist

1. `pip install -e . -e ./examples/plugins` succeeds.
2. `lucido plugins` lists the example plugins and built-in stages.
3. `lucido run --config examples/integration/config.json --provider fake`
   completes the pipeline and writes evidence.
4. `python examples/integration/run.py --provider ollama` runs against a real
   model; the remote adapter is documented above.
5. `lucido validate examples/integration/runs` prints a verdict.
6. This guide states what is mandatory, defaulted, adapted, and combined.
7. `run.py` prints intent, context plan, prompt, model output, hard verification,
   intent evaluation, fallback/adjustment, commit, evidence, and memory.

## Troubleshooting

- `unknown scenario plugin 'toy_placement'`: install `./examples/plugins`.
- `ModelFailure: connection`: `ollama serve` is not running, or the URL is wrong.
- `ModelFailure: truncated`: the decode budget or context window is too small;
  raise `num_predict` / `num_ctx` in the provider config.
- `EvidenceError: already exists`: Run keys are append-only. Change the seed or
  use a different evidence directory.
- Drift is detected but not corrected: the default is `observe`. Use
  `--on-intent-drift adjust` (commit the best hard-valid action) or `recover`
  (run the fallback election and refuse to commit if recovery cannot improve).

Use the `lucido` package and CLI for all new integrations.
