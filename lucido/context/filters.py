"""Default context filters.

Filters are generic and operate on a conventional mapping shape. A scenario is
free to use any keys; the reference filters document the keys they understand.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping, Sequence


class RawFilter:
    """Identity filter: the whole view is passed to the structurer."""

    name = "raw"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self.config = dict(config or {})

    def apply(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        return dict(view)


class RagFilter:
    """Keep only retrieved/candidate material, dropping the raw substrate.

    ``keys`` selects the sections that survive. The default keeps a retrieval
    section and the entity-scoped candidates.
    """

    name = "rag"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.keys: Sequence[str] = tuple(
            config.get("keys", ("retrieved", "candidates", "entity"))
        )

    def apply(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        return {key: view[key] for key in self.keys if key in view}


class TopologySlicingFilter:
    """Prune a graph to the nodes and edges reachable from the scoped candidates."""

    name = "topology_slicing"

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        config = dict(config or {})
        self.node_key = str(config.get("node_key", "nodes"))
        self.edge_key = str(config.get("edge_key", "edges"))
        self.scope_key = str(config.get("scope_key", "candidates"))
        self.summary_key = str(config.get("summary_key", "summary"))

    def apply(self, view: Mapping[str, Any]) -> Mapping[str, Any]:
        scoped = view.get(self.scope_key) or ()
        keep = {
            str(item.get("id", item.get("name")))
            for item in scoped
            if isinstance(item, Mapping) and (item.get("id") or item.get("name"))
        }
        result: Dict[str, Any] = dict(view)
        if self.node_key in view:
            result[self.node_key] = [
                item
                for item in view[self.node_key]
                if not keep or str(item.get("id", item.get("name"))) in keep
            ]
        if self.edge_key in view:
            result[self.edge_key] = [
                item
                for item in view[self.edge_key]
                if not keep
                or (
                    str(item.get("source")) in keep
                    and str(item.get("target")) in keep
                )
            ]
        return result


def _ids(items: Iterable[Any]) -> list[str]:
    return [str(item.get("id")) for item in items if isinstance(item, Mapping)]
