"""Read native eLabFTW experiment and resource links."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .experiment import _read_record_json

if TYPE_CHECKING:
    from .client import Client


RecordKey = tuple[str, int]
Edge = tuple[RecordKey, RecordKey]


@dataclass
class LinkGraph:
    """A directed graph keyed by (eLabFTW entity type, numeric ID).

    ``nodes`` maps each key to its title. Each edge runs from the record that
    owns the link to the linked record. ``expanded`` contains the keys whose
    incoming and outgoing neighborhoods have been read.
    """

    root: RecordKey
    nodes: dict[RecordKey, str] = field(default_factory=dict)
    edges: set[Edge] = field(default_factory=set)
    expanded: set[RecordKey] = field(default_factory=set)

    def merge(self, other: LinkGraph) -> None:
        """Add a neighborhood in place, keeping this graph's original root."""
        for key, title in other.nodes.items():
            if key in other.expanded or not self.nodes.get(key):
                self.nodes[key] = title
        self.edges.update(other.edges)
        self.expanded.update(other.expanded)


def build_link_graph(
    client: Client, entity_type: str, entity_id: int, *, depth: int = 1
) -> LinkGraph:
    """Read both directions of native record links using the client's permissions.

    At depth 1 only the root record is requested. Greater depths read one detail
    per expanded record, even when several paths reach it. At depth 0 the result
    contains just the root and its title. Each invocation reads current data.
    An unsuccessful detail request raises the SDK error.
    """
    if entity_type not in ("experiments", "items"):
        raise ValueError("entity_type must be 'experiments' or 'items'")
    if type(entity_id) is not int or entity_id <= 0:
        raise ValueError("entity_id must be a positive integer")
    if type(depth) is not int or depth < 0:
        raise ValueError("depth must be a nonnegative integer")

    root = (entity_type, entity_id)
    graph = LinkGraph(root, nodes={root: ""})
    pending = deque([(root, 0)])
    while pending:
        key, distance = pending.popleft()
        kind, record_id = key
        getter = client.items.get_item if kind == "items" else client.experiments.get_experiment
        record = _read_record_json(getter, record_id, _request_timeout=(5, 30))
        graph.nodes[key] = record.get("title") or ""
        if depth == 0:
            break
        graph.expanded.add(key)
        for collection, peer_kind, incoming in (
            ("experiments_links", "experiments", False),
            ("items_links", "items", False),
            ("related_experiments_links", "experiments", True),
            ("related_items_links", "items", True),
        ):
            for link in record.get(collection) or ():
                # eLabFTW puts the remote endpoint in entityid in both directions.
                peer_id = link["entityid"]
                if isinstance(peer_id, str) and peer_id.isascii() and peer_id.isdecimal():
                    peer_id = int(peer_id)
                if type(peer_id) is not int or peer_id <= 0:
                    raise ValueError(f"Invalid entityid in eLabFTW {collection}")
                peer = (peer_kind, peer_id)
                if peer not in graph.nodes:
                    graph.nodes[peer] = link.get("title") or ""
                    if distance + 1 < depth:
                        pending.append((peer, distance + 1))
                graph.edges.add((peer, key) if incoming else (key, peer))
    return graph
