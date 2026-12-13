"""Deterministic provider for tests and CI.

If ``responses`` is omitted, the provider synthesizes a schema-valid object by
taking the first enum value of each schema property. This makes the full
pipeline runnable with any scenario without a model.
"""

from __future__ import annotations

import json
import time
from typing import Any, Mapping, Sequence

from .errors import ModelFailure
from .types import GenerationRequest, GenerationResult


class FakeProvider:
    name = "fake"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        raw_responses: Sequence[Any] = config.get("responses", ()) or ()
        self.responses = [self._coerce(item) for item in raw_responses]
        self.failures: dict[int, ModelFailure] = {}
        for index, failure in (config.get("failures") or {}).items():
            if isinstance(failure, ModelFailure):
                self.failures[int(index)] = failure
            else:
                self.failures[int(index)] = ModelFailure(
                    str(failure.get("kind", "connection")),
                    str(failure.get("detail", "scripted failure")),
                    provider=self.name,
                )
        self.model = str(config.get("model", "fake-deterministic"))
        self.index = 0

    @staticmethod
    def _coerce(response: Any) -> str:
        if isinstance(response, str):
            return response
        return json.dumps(response, sort_keys=True)

    def generate(self, request: GenerationRequest) -> GenerationResult:
        started = time.perf_counter()
        if self.index in self.failures:
            failure = self.failures[self.index]
            self.index += 1
            raise failure
        if self.responses:
            raw = self.responses[min(self.index, len(self.responses) - 1)]
        else:
            raw = json.dumps(self._from_schema(request.schema), sort_keys=True)
        self.index += 1
        return GenerationResult(
            raw_text=raw,
            provider=self.name,
            model=self.model,
            latency_ms=(time.perf_counter() - started) * 1000,
            prompt_tokens=len(request.prompt.split()),
            completion_tokens=len(raw.split()),
        )

    @classmethod
    def _from_schema(cls, schema: Mapping[str, Any]) -> Mapping[str, Any]:
        properties = schema.get("properties") if isinstance(schema, Mapping) else None
        if not isinstance(properties, Mapping):
            return {}
        payload = {
            name: cls._value(spec) for name, spec in properties.items() if isinstance(spec, Mapping)
        }
        payload.setdefault(
            "reasoning", "Deterministic fake-provider response."
        )
        payload.setdefault("heuristic_vote", cls._first_enum(properties) or "")
        return payload

    @classmethod
    def _value(cls, spec: Mapping[str, Any]) -> Any:
        if "enum" in spec and spec["enum"]:
            return spec["enum"][0]
        variants = spec.get("anyOf") or spec.get("oneOf")
        if isinstance(variants, list) and variants:
            return cls._value(variants[0])
        kind = spec.get("type", "object")
        if kind == "object" or "properties" in spec:
            properties = spec.get("properties") or {}
            return {
                name: cls._value(sub)
                for name, sub in properties.items()
                if isinstance(sub, Mapping)
            }
        if kind == "array":
            return []
        if kind == "integer":
            return int(spec.get("default", 0))
        if kind == "number":
            return float(spec.get("default", 0.0))
        if kind == "boolean":
            return bool(spec.get("default", False))
        return spec.get("default", "")

    @classmethod
    def _first_enum(cls, properties: Mapping[str, Any]) -> Any:
        for spec in properties.values():
            if isinstance(spec, Mapping) and spec.get("enum"):
                return spec["enum"][0]
        return ""
