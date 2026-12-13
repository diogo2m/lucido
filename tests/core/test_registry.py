from __future__ import annotations

import pytest

from lucido.errors import PluginError
from lucido.registry import Registry, default_registry


def test_lucido_top_level_exports_match_the_core_types():
    import lucido
    from lucido.types import Action as LucidoAction

    assert lucido.Action is LucidoAction
    assert lucido.Lucido.__name__ == "Lucido"


class Thing:
    def __init__(self, config):
        self.config = dict(config)


def test_programmatic_registration_and_creation():
    registry = Registry()
    registry.register("provider", "thing", Thing)
    assert registry.names("provider") == ("thing",)
    created = registry.create("provider", "thing", {"model": "x"})
    assert created.config == {"model": "x"}
    with pytest.raises(PluginError):
        registry.register("provider", "thing", Thing)
    with pytest.raises(PluginError):
        registry.create("provider", "missing")
    with pytest.raises(PluginError):
        registry.register("nope", "x", Thing)


def test_default_registry_exposes_every_context_stage():
    registry = default_registry(discover=False)
    names = registry.names("context")
    for expected in (
        "filter:raw",
        "structurer:progressive_disclosure",
        "formatter:dat",
        "vocabulary:common_words",
        "template:default",
        "policy:default",
        "composer:default",
    ):
        assert expected in names
    assert "fake" in registry.names("provider")
    assert "openai" in registry.names("provider")
    assert "jsonl" in registry.names("evidence")
    assert "redacted_jsonl" in registry.names("evidence")
