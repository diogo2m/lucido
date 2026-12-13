# Generic Evidence and Benchmark Certification Boundary

## Status
Accepted — 2026-10-30

## Context
[ADR 0004](0004-experiment-validity-and-traceability-gates.md) defines certification for benchmark **Runs**: append-only Decision Records, a Run Manifest, independent recomputation, and `CERTIFIED` / `CONDITIONAL` / `REJECTED` verdicts. Those rules are deliberately benchmark-specific: a fixed 60-epoch envelope, a closed scenario/scale/arm registry, price-table recomputation, dataset and topology digests, and the benchmark predicate vocabulary.

The reusable LUCIDO framework (`lucido`) is domain-agnostic. It needs the same evidentiary discipline — nothing is committed without hard verification, and every reported value must recompute from raw records — without importing benchmark rules that would make the core depend on SFC/ABR/WAN or on a particular experimental protocol.

Two evidence contracts are therefore possible. This ADR records which one is authoritative where, and what is shared.

## Decision

**ADR 0004 remains authoritative for benchmark Runs.** `simulation/evidence` and the benchmark validity gate keep their schema, their closed registries, their price table, their envelope rules, and their 0.1% float tolerance. Nothing in the framework weakens or replaces a benchmark certificate. A `lucido` certificate is never evidence for a benchmark claim.

**The framework owns a separate generic contract.** `lucido.evidence` defines a domain-agnostic Decision Record, Run Manifest, append-only JSONL store, and verifier. It is authoritative for framework Runs and integration examples, and it is deliberately narrower than ADR 0004.

**Shared invariants (both contracts):**

- one append-only JSONL log plus one manifest per Run;
- a SHA-256 digest of the log recorded in the manifest;
- contiguous `decision_index` values and a matching `decision_count`;
- closed outcome and parse-status sets;
- independent recomputation of the stored summary from raw records;
- mandatory hard verification before any `served` or `adjusted` commit;
- `CERTIFIED` / `CONDITIONAL` / `REJECTED`, with blockers overriding majors;
- missing inputs fail loud and are never silently defaulted.

**Explicitly excluded from the framework contract:**

- the 60-epoch warmup/evaluation/cooldown envelope;
- the closed scenario, scale, and arm registries;
- price tables and cost recomputation;
- dataset, topology, and price-table digests;
- benchmark predicate IDs and the benchmark's first-failure taxonomy ordering;
- the benchmark's 0.1% float tolerance (the framework summary is integer counts);
- benchmark comparability or citable-result semantics.

**Field mapping.** The framework keeps the benchmark field names where they are domain-neutral (`run_key`, `decision_index`, `entity_id`, `outcome`, `committed_action`, `raw_output`, `parse_status`, `prompt_tokens`, `completion_tokens`, `hallucination`). It extends the outcome set with `failed` (model transport failure) and `adjusted` (fallback or intent adjustment), adds `hard_verified`, and uses `parse_status = not_attempted` when no complete response exists. Prompt text is hash-only by default; full text is opt-in; redaction is an explicit evidence plugin, not a silent transform.

**Boundary rule.** A Run belongs to exactly one contract. Benchmark Runs stay in `simulation/results/runs` and are verified by `simulation.evidence.gate`. Framework Runs stay in the configured framework evidence directory and are verified by `lucido.evidence.EvidenceVerifier`. Evidence is never copied between the two stores and presented as if it satisfied the other contract.

## Consequences & Trade-offs

The framework can ship with zero core dependencies and no benchmark vocabulary, and integration users get the same fail-loud posture as the experiment package. The price is two verifiers and two record schemas: a future benchmark migration must either keep both stores or write an explicit adapter, and it must not claim ADR 0004 certification from a framework certificate.

Because the framework verifier checks integrity and the mandatory hard-verification invariant but not scientific comparability, a `CERTIFIED` framework Run means "the evidence recomputes and no unverified action was committed", not "the result is citable". That distinction must stay in the onboarding documentation and in any future migration ticket.

## Implementation note — public name

The public distribution, import package, and CLI are named `lucido`. The
evidence boundary and schema in this decision are unchanged.
