from __future__ import annotations

import json
from pathlib import Path

from lucido import DecisionEngine, SessionRunner
from lucido.context import ContextPipeline
from lucido.errors import EvidenceError
from lucido.evidence import EvidenceVerifier, JsonlEvidence, RedactingEvidence
from lucido.testing import FakeProvider
from lucido.types import Action, Intent

from tests.core.support import Scenario, portfolio, response

INTENT = Intent("latency", "minimize delay", {"objective": "minimize latency"})


def run(tmp_path: Path, *, run_key: str = "run-1", responses=None, failures=None):
    evidence = JsonlEvidence({"path": str(tmp_path)})
    provider = FakeProvider(
        {"responses": responses or [response("a")], "failures": failures or {}}
    )
    engine = DecisionEngine(
        scenario=Scenario(),
        provider=provider,
        portfolio=portfolio(),
        context=ContextPipeline(),
        evidence=evidence,
        run_key=run_key,
    )
    return SessionRunner(engine, INTENT, seed=1, run_key=run_key).run()


def test_certified_run_round_trips(tmp_path: Path):
    result = run(tmp_path)
    certificates = EvidenceVerifier().verify_many(tmp_path)
    assert len(certificates) == 1
    assert certificates[0].verdict == "CERTIFIED", certificates[0].findings
    assert certificates[0].metrics["outcomes"]["served"] == 1
    record = json.loads((tmp_path / f"{result.run_key}.jsonl").read_text().splitlines()[0])
    assert record["hard_verified"] is True
    assert "prompt" not in record


def test_repair_path_is_recorded_and_certified(tmp_path: Path):
    class Repair:
        def repair(self, *, entity, view, action, verification):
            return Action("a")

    evidence = JsonlEvidence({"path": str(tmp_path)})
    engine = DecisionEngine(
        scenario=Scenario(),
        provider=FakeProvider({"responses": [response("b")]}),
        portfolio=portfolio(),
        context=ContextPipeline(),
        evidence=evidence,
        repairer=Repair(),
        run_key="repaired",
    )
    SessionRunner(engine, INTENT, seed=1, run_key="repaired").run()

    record = json.loads((tmp_path / "repaired.jsonl").read_text().splitlines()[0])
    certificate = EvidenceVerifier().verify_many(tmp_path)[0]
    assert record["verification"]["ok"] is False
    assert record["repair_attempted"] is True
    assert record["repair_action"]["name"] == "a"
    assert record["repair_verification"]["ok"] is True
    assert record["repair_used"] is True
    assert certificate.verdict == "CERTIFIED"
    assert certificate.metrics["repairs"] == 1


def test_full_prompt_storage_is_opt_in(tmp_path: Path):
    evidence = JsonlEvidence({"path": str(tmp_path), "prompt_storage": "full"})
    engine = DecisionEngine(
        scenario=Scenario(),
        provider=FakeProvider({"responses": [response("a")]}),
        portfolio=portfolio(),
        context=ContextPipeline(),
        evidence=evidence,
        prompt_storage="full",
        run_key="full-prompt",
    )
    SessionRunner(engine, INTENT, seed=1, run_key="full-prompt").run()
    certificate = EvidenceVerifier().verify_many(tmp_path)[0]
    assert certificate.verdict == "CERTIFIED"
    record = json.loads((tmp_path / "full-prompt.jsonl").read_text().splitlines()[0])
    assert "prompt" in record


def test_tampering_is_rejected(tmp_path: Path):
    result = run(tmp_path)
    log_path = tmp_path / f"{result.run_key}.jsonl"
    record = json.loads(log_path.read_text().splitlines()[0])
    record["outcome"] = "rejected"
    log_path.write_text(json.dumps(record, sort_keys=True) + "\n")
    certificate = EvidenceVerifier().verify_many(tmp_path)[0]
    assert certificate.verdict == "REJECTED"
    assert any(finding.code == "digest_mismatch" for finding in certificate.findings)


def test_a_run_with_a_model_failure_is_conditional(tmp_path: Path):
    from lucido.errors import ModelFailure

    run(tmp_path, failures={0: ModelFailure("timeout", "slow")})
    certificate = EvidenceVerifier().verify_many(tmp_path)[0]
    assert certificate.verdict == "CONDITIONAL"
    assert any(finding.code == "model_failures" for finding in certificate.findings)


def test_append_only_run_keys_are_never_overwritten(tmp_path: Path):
    run(tmp_path)
    evidence = JsonlEvidence({"path": str(tmp_path)})
    engine = DecisionEngine(
        scenario=Scenario(),
        provider=FakeProvider({"responses": [response("a")]}),
        portfolio=portfolio(),
        context=ContextPipeline(),
        evidence=evidence,
        run_key="run-1",
    )
    try:
        SessionRunner(engine, INTENT, seed=1, run_key="run-1").run()
    except EvidenceError as exc:
        assert "already exists" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("duplicate run key was silently accepted")


def test_missing_manifest_is_rejected(tmp_path: Path):
    (tmp_path / "orphan.jsonl").write_text("{}\n")
    certificate = EvidenceVerifier().verify_many(tmp_path)[0]
    assert certificate.verdict == "REJECTED"
    assert certificate.findings[0].code == "missing_manifest"


def test_redacting_evidence_hides_selected_text(tmp_path: Path):
    evidence = RedactingEvidence(
        {"path": str(tmp_path), "patterns": [r"sk-[A-Za-z0-9]+"]}
    )
    engine = DecisionEngine(
        scenario=Scenario(),
        provider=FakeProvider(
            {"responses": [response("a", "first", "token sk-secret123")]}
        ),
        portfolio=portfolio(),
        context=ContextPipeline(),
        evidence=evidence,
        run_key="redacted",
    )
    SessionRunner(engine, INTENT, seed=1, run_key="redacted").run()

    text = (tmp_path / "redacted.jsonl").read_text()
    assert "sk-secret123" not in text
    record = json.loads(text.splitlines()[0])
    assert record["raw_output"] == "[REDACTED]"
    assert record["reasoning"] == "[REDACTED]"
    assert record["hard_verified"] is True
    assert EvidenceVerifier().verify_many(tmp_path)[0].verdict == "CERTIFIED"


def test_redaction_patterns_can_target_any_string(tmp_path: Path):
    evidence = RedactingEvidence(
        {"path": str(tmp_path), "fields": [], "patterns": ["secret"]}
    )
    engine = DecisionEngine(
        scenario=Scenario(),
        provider=FakeProvider({"responses": [response("a", "first", "my secret")]}),
        portfolio=portfolio(),
        context=ContextPipeline(),
        evidence=evidence,
        run_key="pattern",
    )
    SessionRunner(engine, INTENT, seed=1, run_key="pattern").run()
    record = json.loads((tmp_path / "pattern.jsonl").read_text().splitlines()[0])
    assert record["reasoning"] == "my [REDACTED]"
    assert "secret" not in record["raw_output"]


def test_empty_directory_is_rejected(tmp_path: Path):
    certificate = EvidenceVerifier().verify(tmp_path)
    assert certificate.verdict == "REJECTED"
    assert any(finding.code == "empty_evidence" for finding in certificate.findings)
