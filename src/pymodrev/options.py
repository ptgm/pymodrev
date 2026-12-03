"""Validated settings of a model revision."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Sequence, Tuple, Union

from pymodrev.network.exceptions import ConfigurationError

__all__ = ["Options", "ENGINES"]

ENGINES = ("nearest", "hasse")

EdgeLike = Union[str, Sequence[str]]


def _edge_pair(edge: EdgeLike) -> Tuple[str, str]:
    """'A,B' / 'A;B' / 'A:B' or ('A', 'B') -> ('A', 'B')."""
    if isinstance(edge, str):
        parts = re.split("[,;:]", edge)
    elif isinstance(edge, Sequence):
        parts = list(edge)
    else:
        raise ConfigurationError(f"Edge {edge!r} incorrectly defined (expected 'A,B')")
    if len(parts) != 2 or not all(isinstance(p, str) and p for p in parts):
        raise ConfigurationError(f"Edge {edge!r} incorrectly defined (expected 'A,B')")
    return parts[0], parts[1]


@dataclass(frozen=True)
class Options:
    """
    How to search for repairs.

    ``solutions`` (1-4) is the amount of effort and of answers: 1 the first
    solution found (fast, may be sub-optimal in repair operations), 2 the first
    optimal one, 3 all optimal ones, 4 all of them, flagging the sub-optimal.
    ``engine`` is how a regulatory function is repaired: ``"nearest"`` (the
    consistent function closest to the original) or ``"hasse"`` (legacy walk
    of the Hasse diagram; much slower on nodes with many regulators).
    ``exhaustive_search`` only matters to the ``hasse`` engine.
    ``fixed_nodes`` / ``fixed_edges`` (``"A,B"`` or ``("A", "B")``) are never
    repaired. ``debug`` prints the ASP solver warnings.
    """

    solutions: int = 1
    engine: str = "nearest"
    exhaustive_search: bool = False
    fixed_nodes: Tuple[str, ...] = ()
    fixed_edges: Tuple[Tuple[str, str], ...] = ()
    debug: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.solutions, bool) or not isinstance(self.solutions, int) \
                or self.solutions not in (1, 2, 3, 4):
            raise ConfigurationError(f"solutions must be 1, 2, 3 or 4, got {self.solutions!r}")
        if self.engine not in ENGINES:
            raise ConfigurationError(
                f"engine must be one of {', '.join(ENGINES)}, got {self.engine!r}")
        for name in ("exhaustive_search", "debug"):
            if not isinstance(getattr(self, name), bool):
                raise ConfigurationError(f"{name} must be a bool")
        nodes = self.fixed_nodes
        if isinstance(nodes, str) or not isinstance(nodes, Iterable):
            raise ConfigurationError("fixed_nodes must be a collection of node names")
        nodes = tuple(nodes)
        if not all(isinstance(n, str) and n for n in nodes):
            raise ConfigurationError("fixed_nodes must contain non-empty strings")
        edges = self.fixed_edges
        if isinstance(edges, str) or not isinstance(edges, Iterable):
            raise ConfigurationError("fixed_edges must be a collection of edges")
        object.__setattr__(self, "fixed_nodes", nodes)
        object.__setattr__(self, "fixed_edges", tuple(_edge_pair(e) for e in edges))
