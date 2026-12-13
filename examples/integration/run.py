#!/usr/bin/env python3
"""Integration example: see every stage of a decision.

Fake provider (CI-safe, deterministic):

    python examples/integration/run.py --provider fake

Real provider (Ollama, default model ``qwen2.5:1.5b``):

    ollama serve
    ollama pull qwen2.5:1.5b
    python examples/integration/run.py --provider ollama --model qwen2.5:1.5b

The example writes evidence to ``examples/integration/runs`` and prints the
command that verifies it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from lucido.config import build_run, load_config

HERE = Path(__file__).resolve().parent


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["fake", "ollama"], default="fake")
    parser.add_argument("--model", default="qwen2.5:1.5b")
    parser.add_argument(
        "--format",
        choices=["dat", "json", "yaml", "toon", "nl"],
        default="dat",
        help="telemetry representation",
    )
    parser.add_argument(
        "--on-intent-drift",
        choices=["observe", "adjust", "recover"],
        default="observe",
    )
    parser.add_argument("--max-decisions", type=int, default=3)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--evidence-dir", type=Path, default=HERE / "runs")
    return parser


def _print_decision(decision) -> None:
    print("\n" + "=" * 72)
    print(f"ENTITY {decision.entity_id}")
    print("=" * 72)

    print("\n[1] INTENT")
    print(json.dumps(decision.intent.to_dict(), indent=2, sort_keys=True))

    values = decision.context_plan.get("values", {})
    print(f"\n[2] CONTEXT PLAN (template={decision.context_plan.get('template')})")
    print("conditioned telemetry:")
    print(values.get("telemetry", "<none>"))

    print("\n[3] PROMPT")
    print(decision.prompt)

    print("\n[4] MODEL OUTPUT")
    print(decision.raw_output if decision.raw_output is not None else "<no response>")

    print("\n[5] HARD VERIFICATION")
    print(
        json.dumps(decision.verification.to_dict(), indent=2, sort_keys=True)
        if decision.verification
        else "<not attempted>"
    )

    print("\n[6] INTENT EVALUATION (soft)")
    print(
        json.dumps(
            {
                "score": decision.intent_score.value if decision.intent_score else None,
                "best_score": (
                    decision.best_intent_score.value
                    if decision.best_intent_score
                    else None
                ),
                "drift": decision.intent_drift,
            },
            indent=2,
            sort_keys=True,
        )
    )

    print("\n[7] FALLBACK / ADJUSTMENT")
    if decision.fallback_attempts:
        for attempt in decision.fallback_attempts:
            print(
                f"  {attempt.heuristic}: action={attempt.action.name} "
                f"hard={attempt.verification.ok} accepted={attempt.accepted}"
            )
    if decision.adjustment:
        print(
            json.dumps(decision.adjustment.to_dict(), indent=2, sort_keys=True)
        )
    if not decision.fallback_attempts and not decision.adjustment:
        print("  none")

    print("\n[8] COMMIT")
    print(
        f"  outcome={decision.outcome.value} "
        f"action={decision.committed_action.name if decision.committed_action else '-'}"
    )

    print("\n[9] EVIDENCE (record)")
    print(json.dumps(dict(decision.evidence), indent=2, sort_keys=True, default=str))

    print("\n[10] MEMORY (typed events, no raw reasoning)")
    for event in decision.memory_events:
        print(f"  {event.kind.value}: {json.dumps(dict(event.payload), sort_keys=True)}")


def main() -> int:
    args = _parser().parse_args()
    config = dict(load_config(HERE / "config.json"))
    provider_config = (
        {"model": args.model}
        if args.provider == "ollama"
        else dict(config["provider"]["config"])
    )
    config["provider"] = {"plugin": args.provider, "config": provider_config}
    config["context"] = {"formatter": args.format}
    config["on_intent_drift"] = args.on_intent_drift
    config["max_decisions"] = args.max_decisions
    config["seed"] = args.seed
    config["evidence"] = {
        "plugin": "jsonl",
        "config": {"path": str(args.evidence_dir), "prompt_storage": "hash"},
    }

    run = build_run(config)
    result = run.runner.run()
    for decision in result.decisions:
        _print_decision(decision)

    print("\n" + "=" * 72)
    print("RUN SUMMARY")
    print("=" * 72)
    print(json.dumps(dict(result.summary), indent=2, sort_keys=True))
    print(f"\nEvidence: {args.evidence_dir}")
    print(f"Verify:   lucido validate {args.evidence_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
