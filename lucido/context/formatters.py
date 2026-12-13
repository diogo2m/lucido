"""Default representation formatters.

All formatters accept the structured ``{"summary": ..., "detail": ...}`` mapping
(or any mapping) and emit deterministic text. YAML and TOON are hand-rolled to
keep the core dependency-free.
"""

from __future__ import annotations

import json
from typing import Any, Mapping


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "to_dict"):
        return _jsonable(value.to_dict())
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


class JsonFormatter:
    name = "json"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def apply(self, structured: Mapping[str, Any]) -> str:
        return json.dumps(_jsonable(structured), indent=2, sort_keys=True)


class YamlFormatter:
    name = "yaml"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def apply(self, structured: Mapping[str, Any]) -> str:
        return "\n".join(_yaml_lines(_jsonable(structured), 0))


def _yaml_lines(value: Any, indent: int) -> list[str]:
    pad = "  " * indent
    if isinstance(value, Mapping):
        if not value:
            return [f"{pad}{{}}"]
        lines: list[str] = []
        for key, item in value.items():
            if isinstance(item, (Mapping, list, tuple)) and item:
                lines.append(f"{pad}{key}:")
                lines.extend(_yaml_lines(item, indent + 1))
            else:
                lines.append(f"{pad}{key}: {_scalar(item)}")
        return lines
    if isinstance(value, (list, tuple)):
        if not value:
            return [f"{pad}[]"]
        lines = []
        for item in value:
            if isinstance(item, Mapping):
                first = True
                for key, sub in item.items():
                    prefix = f"{pad}- " if first else f"{pad}  "
                    if isinstance(sub, (Mapping, list, tuple)) and sub:
                        lines.append(f"{prefix}{key}:")
                        lines.extend(_yaml_lines(sub, indent + 2))
                    else:
                        lines.append(f"{prefix}{key}: {_scalar(sub)}")
                    first = False
            else:
                lines.append(f"{pad}- {_scalar(item)}")
        return lines
    return [f"{pad}{_scalar(value)}"]


def _scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class ToonFormatter:
    """Token-oriented notation: YAML-style scalars plus compact tables."""

    name = "toon"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def apply(self, structured: Mapping[str, Any]) -> str:
        return "\n".join(_toon_lines(_jsonable(structured), 0))


def _toon_lines(value: Any, indent: int) -> list[str]:
    pad = "  " * indent
    if isinstance(value, Mapping):
        lines: list[str] = []
        for key, item in value.items():
            if isinstance(item, list) and item and isinstance(item[0], Mapping):
                columns = list(item[0].keys())
                lines.append(f"{pad}{key}[{len(item)}]{{{','.join(columns)}}}:")
                for row in item:
                    lines.append(
                        ",".join(str(row.get(column, "-")) for column in columns)
                    )
            elif isinstance(item, (Mapping, list, tuple)) and item:
                lines.append(f"{pad}{key}:")
                lines.extend(_toon_lines(item, indent + 1))
            else:
                lines.append(f"{pad}{key}: {_scalar(item)}")
        return lines
    if isinstance(value, (list, tuple)):
        return [f"{pad}- {_scalar(item)}" for item in value]
    return [f"{pad}{_scalar(value)}"]


class DatFormatter:
    """Pipe-delimited tables: macro metrics first, then per-candidate rows."""

    name = "dat"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def apply(self, structured: Mapping[str, Any]) -> str:
        value = _jsonable(structured)
        lines: list[str] = []
        if isinstance(value, Mapping):
            summary = value.get("summary")
            detail = value.get("detail")
            if isinstance(summary, Mapping):
                lines.extend(_table("METRIC", "VALUE", summary.items()))
                if detail:
                    lines.append("")
                lines.extend(_detail_tables(detail))
            else:
                lines.extend(_detail_tables(value))
        else:
            lines.append(_scalar(value))
        return "\n".join(lines).strip()


def _detail_tables(detail: Any) -> list[str]:
    if not isinstance(detail, Mapping):
        return [_scalar(detail)]
    lines: list[str] = []
    for key, value in detail.items():
        if isinstance(value, list) and value and isinstance(value[0], Mapping):
            columns = list(value[0].keys())
            lines.append(" | ".join(str(column).upper() for column in columns))
            lines.append("-" * 25)
            for row in value:
                lines.append(" | ".join(str(row.get(column, "-")) for column in columns))
            lines.append("")
        elif isinstance(value, Mapping):
            lines.extend(_table(str(key).upper(), "VALUE", value.items()))
            lines.append("")
        elif isinstance(value, list):
            lines.append(f"{key}: " + ", ".join(_scalar(item) for item in value))
        else:
            lines.append(f"{key}: {_scalar(value)}")
    return lines


def _table(left: str, right: str, items: Any) -> list[str]:
    lines = [f"{left} | {right}", "-" * 25]
    for key, value in items:
        lines.append(f"{str(key).upper()} | {_scalar(value)}")
    return lines


class NlFormatter:
    """Plain natural-language narrative for comparison with compact formats."""

    name = "nl"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def apply(self, structured: Mapping[str, Any]) -> str:
        value = _jsonable(structured)
        lines: list[str] = []
        if isinstance(value, Mapping):
            summary = value.get("summary")
            detail = value.get("detail")
            if isinstance(summary, Mapping) and summary:
                lines.append(
                    "Current operating summary: "
                    + ", ".join(f"{key} is {item}" for key, item in summary.items())
                    + "."
                )
            if isinstance(detail, Mapping):
                for key, item in detail.items():
                    lines.append(_narrate(str(key), item))
            elif not summary:
                for key, item in value.items():
                    lines.append(_narrate(str(key), item))
        else:
            lines.append(str(value))
        return "\n".join(lines).strip()


def _narrate(key: str, value: Any) -> str:
    if isinstance(value, list):
        if value and isinstance(value[0], Mapping):
            rows = []
            for item in value:
                rows.append(
                    ", ".join(f"{field} {sub}" for field, sub in item.items())
                )
            return f"{key} contains: " + "; ".join(rows) + "."
        return f"{key} contains " + ", ".join(str(item) for item in value) + "."
    if isinstance(value, Mapping):
        return (
            f"{key} contains "
            + ", ".join(f"{field} {sub}" for field, sub in value.items())
            + "."
        )
    return f"{key} is {value}."
