"""Thin command line interface: run, plugins, validate."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from .config import build_run, load_config
from .registry import KINDS, default_registry


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lucido",
        description="Budget-aware network decisions with mandatory hard verification.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run a configured session")
    run.add_argument("--config", type=Path, required=True)
    run.add_argument("--provider", default=None)
    run.add_argument("--model", default=None)
    run.add_argument("--evidence-dir", type=Path, default=None)
    run.add_argument("--max-decisions", type=int, default=None)
    run.add_argument("--seed", type=int, default=None)
    run.add_argument("--quiet", action="store_true")
    run.add_argument("--json", action="store_true", dest="as_json")

    plugins = sub.add_parser("plugins", help="list registered plugins")
    plugins.add_argument("--kind", choices=KINDS, default=None)

    validate = sub.add_parser("validate", help="recompute evidence and report a verdict")
    validate.add_argument("path", type=Path)
    validate.add_argument("--json", action="store_true", dest="as_json")
    return parser


def _apply_overrides(config: Mapping[str, Any], args: argparse.Namespace) -> dict:
    value = dict(config)
    if args.provider:
        existing = value.get("provider")
        inner = dict(existing.get("config") or {}) if isinstance(existing, Mapping) else {}
        value["provider"] = {"plugin": args.provider, "config": inner}
    if args.model:
        existing = value.get("provider")
        if isinstance(existing, Mapping):
            inner = dict(existing.get("config") or {})
            inner["model"] = args.model
            value["provider"] = {"plugin": existing.get("plugin", "ollama"), "config": inner}
        else:
            value["provider"] = {"plugin": "ollama", "config": {"model": args.model}}
    if args.evidence_dir:
        existing = value.get("evidence")
        inner = dict(existing.get("config") or {}) if isinstance(existing, Mapping) else {}
        inner["path"] = str(args.evidence_dir)
        value["evidence"] = {"plugin": "jsonl", "config": inner}
    if args.max_decisions is not None:
        value["max_decisions"] = args.max_decisions
    if args.seed is not None:
        value["seed"] = args.seed
    return value


def _print_decision(decision: Any) -> None:
    action = decision.committed_action.name if decision.committed_action else "-"
    vote = decision.model_decision.vote if decision.model_decision else "-"
    hard = (
        decision.committed_verification.ok
        if decision.committed_verification
        else False
    )
    score = f"{decision.intent_score.value:.3f}" if decision.intent_score else "-"
    print(
        f"{decision.entity_id}: {decision.outcome.value} "
        f"action={action} vote={vote} hard={hard} intent={score} "
        f"drift={decision.intent_drift} fallback={decision.fallback_heuristic or '-'}"
    )


def _run(args: argparse.Namespace) -> int:
    config = _apply_overrides(load_config(args.config), args)
    run = build_run(config)
    result = run.runner.run()
    if args.as_json:
        print(json.dumps(result.to_dict(), indent=2, sort_keys=True))
    else:
        if not args.quiet:
            for decision in result.decisions:
                _print_decision(decision)
        summary = result.summary
        print(
            f"[lucido] run {result.run_key}: {summary['decisions']} decision(s), "
            f"outcomes={summary['outcomes']}, fallbacks={summary['fallbacks']}, "
            f"drift={summary['intent_drift']}"
        )
        evidence = getattr(run.engine.evidence, "directory", None)
        if evidence is not None:
            print(f"[lucido] evidence: {evidence}")
    return 0


def _plugins(args: argparse.Namespace) -> int:
    registry = default_registry()
    rows = [
        row
        for row in registry.listing()
        if args.kind is None or row[0] == args.kind
    ]
    for kind, name, origin in rows:
        print(f"{kind}\t{name}\t{origin}")
    return 0


def _validate(args: argparse.Namespace) -> int:
    registry = default_registry()
    verifier = registry.create("verifier", "default")
    certificates = verifier.verify_many(args.path)
    if args.as_json:
        print(
            json.dumps(
                {
                    "certificates": [item.to_dict() for item in certificates],
                    "counts": _counts(certificates),
                },
                indent=2,
                sort_keys=True,
            )
        )
    else:
        for certificate in certificates:
            blockers = sum(
                1 for finding in certificate.findings if finding.severity == "blocker"
            )
            majors = sum(
                1 for finding in certificate.findings if finding.severity == "major"
            )
            print(
                f"{certificate.run_key}: {certificate.verdict} "
                f"({blockers} blockers, {majors} majors)"
            )
    return 1 if any(item.verdict == "REJECTED" for item in certificates) else 0


def _counts(certificates: Sequence[Any]) -> Mapping[str, int]:
    return {
        "CERTIFIED": sum(1 for item in certificates if item.verdict == "CERTIFIED"),
        "CONDITIONAL": sum(1 for item in certificates if item.verdict == "CONDITIONAL"),
        "REJECTED": sum(1 for item in certificates if item.verdict == "REJECTED"),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "run":
            return _run(args)
        if args.command == "plugins":
            return _plugins(args)
        if args.command == "validate":
            return _validate(args)
    except Exception as exc:
        print(f"[lucido] error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
