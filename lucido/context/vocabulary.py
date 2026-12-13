"""Common-word vocabulary transformer.

The vocabulary stage was inspired by LLMLingua, but it is not a compression
stage: it only rewrites dense acronyms into descriptive words.
"""

from __future__ import annotations

from typing import Dict, Mapping, Optional

DEFAULT_COMMON_WORD_MAP = {
    "uRLLC": "ultra-low latency mission-critical traffic",
    "eMBB": "high-throughput video streaming traffic",
    "mMTC": "massive sensor telemetry traffic",
    "VNF-FG": "service chain virtual connection",
    "Headroom": "available compute headroom",
    "LinkCapacity": "link bandwidth saturation limit",
    "QoS_Drift": "service quality degradation",
    "BGP-LS": "inter-domain topology route state",
    "SRv6": "explicit source-routed traffic path",
}


class CommonWordVocabulary:
    name = "common_words"

    def __init__(self, config: Mapping[str, object] | None = None) -> None:
        config = dict(config or {})
        mapping: Optional[Mapping[str, str]] = config.get("mapping")  # type: ignore[assignment]
        self.mapping: Dict[str, str] = dict(mapping or DEFAULT_COMMON_WORD_MAP)
        self._inverted = {plain: acronym for acronym, plain in self.mapping.items()}

    def apply(self, text: str) -> str:
        result = text
        for acronym, plain in self.mapping.items():
            result = result.replace(acronym, plain)
        return result

    def revert(self, text: str) -> str:
        result = text
        for plain, acronym in self._inverted.items():
            result = result.replace(plain, acronym)
        return result


class IdentityVocabulary:
    name = "identity"

    def __init__(self, config: Mapping[str, object] | None = None) -> None:
        self.config = dict(config or {})

    def apply(self, text: str) -> str:
        return text
