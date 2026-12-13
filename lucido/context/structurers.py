"""Default context structurer: two-tier progressive disclosure."""

from __future__ import annotations

from typing import Any, Dict, Mapping


class ProgressiveDisclosureStructurer:
    """Split a view into a small macro summary and scoped detail.

    If the scenario already provides ``summary`` and ``detail`` sections, they
    are preserved. Otherwise scalars become the summary and mappings/collections
    become the detail section.
    """

    name = "progressive_disclosure"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def apply(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        if "summary" in view or "detail" in view:
            return {
                "summary": dict(view.get("summary") or {}),
                "detail": dict(view.get("detail") or {}),
            }

        summary: Dict[str, Any] = {}
        detail: Dict[str, Any] = {}
        for key, value in view.items():
            if isinstance(value, (str, int, float, bool)) or value is None:
                summary[key] = value
            else:
                detail[key] = value
        return {"summary": summary, "detail": detail}
