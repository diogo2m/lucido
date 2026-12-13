from __future__ import annotations

import json
import urllib.error

import pytest

from lucido.errors import ModelFailure
from lucido.providers import OpenAICompatibleProvider
from lucido.types import GenerationRequest


class Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def install(monkeypatch, payload=None, error=None):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data)
        captured["auth"] = request.headers.get("Authorization")
        captured["timeout"] = timeout
        if error is not None:
            raise error
        return Response(payload or {})

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    return captured


def request() -> GenerationRequest:
    return GenerationRequest(
        prompt="choose",
        schema={"type": "object", "properties": {"a": {"type": "string"}}},
    )


def test_openai_compatible_transport_parses_usage_and_content(monkeypatch):
    captured = install(
        monkeypatch,
        {
            "model": "remote-model",
            "choices": [
                {
                    "message": {"content": '{"a": "x"}'},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7},
        },
    )
    provider = OpenAICompatibleProvider(
        {"model": "remote-model", "api_key": "secret", "url": "https://example/v1"}
    )
    result = provider.generate(request())
    assert result.raw_text == '{"a": "x"}'
    assert result.model == "remote-model"
    assert result.prompt_tokens == 11
    assert result.completion_tokens == 7
    assert captured["body"]["response_format"] == {"type": "json_object"}
    assert captured["body"]["messages"][0]["content"] == "choose"
    assert captured["auth"] == "Bearer secret"


def test_openai_compatible_can_request_a_json_schema(monkeypatch):
    captured = install(
        monkeypatch,
        {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]},
    )
    provider = OpenAICompatibleProvider(
        {"model": "remote", "response_format": "json_schema"}
    )
    provider.generate(request())
    schema = captured["body"]["response_format"]["json_schema"]["schema"]
    assert schema["type"] == "object"


def test_openai_compatible_reports_truncation(monkeypatch):
    install(
        monkeypatch,
        {"choices": [{"message": {"content": "{}"}, "finish_reason": "length"}]},
    )
    provider = OpenAICompatibleProvider({"model": "remote"})
    with pytest.raises(ModelFailure) as caught:
        provider.generate(request())
    assert caught.value.kind == "truncated"


def test_openai_compatible_reports_timeout(monkeypatch):
    install(monkeypatch, error=TimeoutError("slow"))
    provider = OpenAICompatibleProvider({"model": "remote"})
    with pytest.raises(ModelFailure) as caught:
        provider.generate(request())
    assert caught.value.kind == "timeout"


def test_openai_compatible_reports_connection_failure(monkeypatch):
    install(monkeypatch, error=urllib.error.URLError("down"))
    provider = OpenAICompatibleProvider({"model": "remote"})
    with pytest.raises(ModelFailure) as caught:
        provider.generate(request())
    assert caught.value.kind == "connection"
