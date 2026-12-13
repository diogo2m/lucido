"""Model providers. A provider is transport only: prompt in, text out."""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from typing import Any, Mapping

from .errors import ModelFailure
from .types import GenerationRequest, GenerationResult


class OllamaProvider:
    name = "ollama"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.model = str(config.get("model", "qwen2.5:1.5b")).strip()
        if not self.model:
            raise ValueError("ollama provider requires a model")
        self.url = str(config.get("url", "http://localhost:11434")).rstrip("/")
        self.timeout = float(config.get("timeout", 120))
        self.options = {
            "temperature": float(config.get("temperature", 0)),
            "num_ctx": int(config.get("num_ctx", 16384)),
        }
        if config.get("num_predict") is not None:
            self.options["num_predict"] = int(config["num_predict"])
        # Ollama accepts a JSON schema in ``format``. Schemas supplied by the
        # scenario are the grammar contract; ``json`` is the fallback mode.
        self.schema_format = bool(config.get("schema_format", True))

    def generate(self, request: GenerationRequest) -> GenerationResult:
        schema = dict(request.schema or {})
        format_value: Any = schema if self.schema_format and schema else "json"
        body = json.dumps(
            {
                "model": self.model,
                "prompt": request.prompt,
                "stream": False,
                "format": format_value,
                "options": {**self.options, "seed": request.seed},
            }
        ).encode("utf-8")
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(
                urllib.request.Request(
                    f"{self.url}/api/generate",
                    data=body,
                    headers={"Content-Type": "application/json"},
                ),
                timeout=self.timeout,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (socket.timeout, TimeoutError) as exc:
            raise ModelFailure("timeout", str(exc), provider=self.name) from exc
        except urllib.error.URLError as exc:
            raise ModelFailure("connection", str(exc), provider=self.name) from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise ModelFailure("transport", str(exc), provider=self.name) from exc

        if not isinstance(payload, dict):
            raise ModelFailure(
                "truncated", "provider returned a non-object payload", provider=self.name
            )
        if payload.get("error"):
            raise ModelFailure(
                "connection", str(payload["error"]), provider=self.name
            )
        raw = payload.get("response")
        if not isinstance(raw, str):
            raise ModelFailure(
                "truncated", "provider response has no text", provider=self.name
            )
        if payload.get("done_reason") == "length":
            raise ModelFailure(
                "truncated", "model hit the decode budget", provider=self.name
            )
        return GenerationResult(
            raw_text=raw,
            provider=self.name,
            model=str(payload.get("model", self.model)),
            latency_ms=(time.perf_counter() - started) * 1000,
            prompt_tokens=int(payload.get("prompt_eval_count", 0) or 0),
            completion_tokens=int(payload.get("eval_count", 0) or 0),
        )


class OpenAICompatibleProvider:
    """Remote chat-completions transport for OpenAI-compatible endpoints.

    Credentials are read from ``api_key`` or, preferably, the environment
    variable named by ``api_key_env``. The provider never logs the key.
    """

    name = "openai"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.url = str(
            config.get("url", "https://api.openai.com/v1/chat/completions")
        )
        self.model = str(config.get("model", "")).strip()
        if not self.model:
            raise ValueError("openai-compatible provider requires a model")
        self.timeout = float(config.get("timeout", 120))
        self.temperature = float(config.get("temperature", 0))
        self.max_tokens = config.get("max_tokens")
        self.api_key = str(
            config.get("api_key")
            or os.environ.get(str(config.get("api_key_env", "OPENAI_API_KEY")), "")
        )
        self.response_format = config.get("response_format", "json_object")
        self.extra_headers = dict(config.get("extra_headers") or {})

    def generate(self, request: GenerationRequest) -> GenerationResult:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "user", "content": request.prompt}],
            "temperature": self.temperature,
        }
        if self.max_tokens is not None:
            body["max_tokens"] = int(self.max_tokens)
        response_format = self.response_format
        if response_format == "json_object":
            body["response_format"] = {"type": "json_object"}
        elif response_format == "json_schema":
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "decision",
                    "schema": dict(request.schema or {}),
                    "strict": False,
                },
            }
        elif isinstance(response_format, Mapping):
            body["response_format"] = dict(response_format)

        headers = {"Content-Type": "application/json", **self.extra_headers}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        started = time.perf_counter()
        try:
            with urllib.request.urlopen(
                urllib.request.Request(
                    self.url,
                    data=json.dumps(body).encode("utf-8"),
                    headers=headers,
                ),
                timeout=self.timeout,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (socket.timeout, TimeoutError) as exc:
            raise ModelFailure("timeout", str(exc), provider=self.name) from exc
        except urllib.error.HTTPError as exc:
            detail = f"HTTP {exc.code}"
            try:
                text = exc.read().decode("utf-8", errors="replace")
                if text:
                    detail += f": {text[:300]}"
            except Exception:  # pragma: no cover - body may be unreadable
                pass
            raise ModelFailure("connection", detail, provider=self.name) from exc
        except urllib.error.URLError as exc:
            raise ModelFailure("connection", str(exc), provider=self.name) from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise ModelFailure("transport", str(exc), provider=self.name) from exc

        if not isinstance(payload, dict):
            raise ModelFailure(
                "truncated", "provider returned a non-object payload", provider=self.name
            )
        if payload.get("error"):
            raise ModelFailure(
                "connection", str(payload["error"]), provider=self.name
            )
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ModelFailure(
                "truncated", "provider response has no choices", provider=self.name
            )
        choice = choices[0] if isinstance(choices[0], Mapping) else {}
        message = choice.get("message") or {}
        raw = message.get("content") if isinstance(message, Mapping) else None
        if not isinstance(raw, str):
            raise ModelFailure(
                "truncated", "provider response has no text content", provider=self.name
            )
        if choice.get("finish_reason") in ("length", "content_filter"):
            raise ModelFailure(
                "truncated",
                f"finish_reason={choice.get('finish_reason')}",
                provider=self.name,
            )
        usage = payload.get("usage") or {}
        return GenerationResult(
            raw_text=raw,
            provider=self.name,
            model=str(payload.get("model", self.model)),
            latency_ms=(time.perf_counter() - started) * 1000,
            prompt_tokens=int(usage.get("prompt_tokens", 0) or 0),
            completion_tokens=int(usage.get("completion_tokens", 0) or 0),
        )
