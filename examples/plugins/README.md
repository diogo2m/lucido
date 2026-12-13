# lucido-examples

Tutorial passo a passo (pt-BR): [`docs/tutorial.pt-BR.md`](../../docs/tutorial.pt-BR.md).

A separate editable package that shows how plugins are registered through
Python entry points.

```bash
pip install -e . -e ./examples/plugins
lucido plugins
```

It provides:

- `toy_placement`, `sfc_partitioning`, `abr_streaming`, and `wan_te` scenarios
  (`lucido.scenarios`)
- toy, SFC, ABR, and WAN heuristics (`lucido.heuristics`)
- `toy_reanchor`, a deterministic repair policy for invalid toy placements
  (`lucido.repairs`)
- `keyword_intents`, a reference `IntentPolicy` (`lucido.intent`)

The three domain scenarios are small deterministic ports of the benchmark
semantics, not the benchmark itself: they keep the hard/soft split (capacity
and path feasibility are hard; latency, QoE, and load balance are intent) but
use tiny synthetic instances. The framework does not depend on this package, and
this package does not import `simulation/`.
