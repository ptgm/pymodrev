"""
Immutable results of a consistency check and of a repair search.

The dataclasses are plain values (frozen, comparable, ``to_dict()`` /
``to_json()``); the machinery needed to render them like the command line does
and to build the repaired models is kept in private attributes that do not take
part in comparisons or in ``repr``.
"""

from __future__ import annotations

import copy
import itertools
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union

from pymodrev.configuration import configured
from pymodrev.network.inconsistency_solution import InconsistencySolution
from pymodrev.network.model import Model
from pymodrev.repair.consistency import consistency_to_str
from pymodrev.repair.repair import apply_repair

__all__ = [
    "Inconsistency", "ConsistencyResult",
    "FunctionRepair", "FlipEdge", "RemoveEdge", "AddEdge", "Operation",
    "NodeRepair", "RepairSolution", "RepairResult",
]


def _unquote(name: str) -> str:
    """ASP quotes are not shown (same as the command line output)."""
    return name.replace('"', '')


# --------------------------------------------------------------------------- #
# consistency
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Inconsistency:
    """Nodes that need repair, and the observation profiles that expose them."""

    nodes: Tuple[str, ...]
    profiles: Tuple[str, ...]

    def to_dict(self) -> Dict[str, List[str]]:
        return {"nodes": [_unquote(n) for n in self.nodes],
                "profiles": [_unquote(p) for p in self.profiles]}


@dataclass(frozen=True)
class ConsistencyResult:
    """
    Outcome of :meth:`Revision.check`.

    ``repairable`` is False when the solver found inconsistent data but no
    node that can be repaired (fixed nodes/edges, or observations that expect
    different outputs for the same input).
    """

    consistent: bool
    inconsistencies: Tuple[Inconsistency, ...] = ()
    repairable: bool = True
    _raw: Any = field(default=None, repr=False, compare=False)
    _optimization: int = field(default=0, repr=False, compare=False)
    _owner: Any = field(default=None, repr=False, compare=False)

    def to_dict(self) -> Dict[str, Any]:
        if self.consistent:
            return {"consistent": True}
        return {"consistent": False,
                "inconsistencies": [i.to_dict() for i in self.inconsistencies]}

    def to_json(self, indent: Optional[int] = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    def render(self, fmt: str = "h") -> str:
        """The text the command line prints (``fmt``: c, j or h)."""
        with configured(format=fmt):
            return consistency_to_str(self._raw, self._optimization)


def consistency_result(raw: List[InconsistencySolution], optimization: int,
                       owner: object) -> ConsistencyResult:
    unique = []
    for solution in set(raw):
        unique.append(Inconsistency(tuple(solution.inconsistent_nodes),
                                    tuple(solution.inconsistent_profiles)))
    unique.sort(key=lambda i: (i.nodes, i.profiles))
    return ConsistencyResult(
        consistent=optimization == 0,
        inconsistencies=tuple(unique) if optimization != 0 else (),
        repairable=optimization >= 0,
        _raw=raw, _optimization=optimization, _owner=owner)


# --------------------------------------------------------------------------- #
# repair operations
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class FunctionRepair:
    """The regulatory function of the node becomes ``function``."""

    function: str
    kind: str = field(default="F", init=False, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        return {"type": "F", "value": self.function}


@dataclass(frozen=True)
class FlipEdge:
    """The sign of the edge ``source -> target`` is flipped."""

    source: str
    target: str
    kind: str = field(default="E", init=False, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        return {"type": "E", "value": f"({self.source}, {self.target})"}


@dataclass(frozen=True)
class RemoveEdge:
    """The edge ``source -> target`` is removed."""

    source: str
    target: str
    kind: str = field(default="R", init=False, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        return {"type": "R", "value": f"({self.source}, {self.target})"}


@dataclass(frozen=True)
class AddEdge:
    """An edge ``source -> target`` with ``sign`` (1 or -1) is added."""

    source: str
    target: str
    sign: int
    kind: str = field(default="A", init=False, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        return {"type": "A", "value": f"({self.source}, {self.target})",
                "sign": self.sign}


Operation = Union[FunctionRepair, FlipEdge, RemoveEdge, AddEdge]


@dataclass(frozen=True)
class NodeRepair:
    """The equally good alternatives (``repair_sets``) to repair one node."""

    node: str
    repair_sets: Tuple[Tuple[Operation, ...], ...]

    def to_dict(self) -> Dict[str, Any]:
        sets: List[Dict[str, Any]] = []
        for i, operations in enumerate(self.repair_sets, start=1):
            if i > 1:
                # legacy quirk of the JSON output: an empty object separates
                # the repair sets of a node
                sets.append({})
            sets.append({"repair_id": i,
                         "repairs": [op.to_dict() for op in operations]})
        return {"node": self.node, "repair_set": sets}


@dataclass(frozen=True)
class RepairSolution:
    """
    One way to repair the model: a repair set choice for each inconsistent
    node. ``suboptimal`` is True when the solution is not proven optimal in
    the number of repair operations (always at ``solutions=1``).
    """

    suboptimal: bool
    n_operations: int
    node_repairs: Tuple[NodeRepair, ...]
    _source: Any = field(default=None, repr=False, compare=False)

    @property
    def nodes(self) -> Tuple[str, ...]:
        return tuple(r.node for r in self.node_repairs)

    @property
    def n_models(self) -> int:
        """How many models the combinations of the repair sets give."""
        sets = [len(r.repair_sets) for r in self.node_repairs if r.repair_sets]
        n = 1
        for s in sets:
            n *= s
        return n

    def to_dict(self) -> Dict[str, Any]:
        return {"suboptimal": self.suboptimal,
                "solution_repairs": self.n_operations,
                "node_repairs": [r.to_dict() for r in self.node_repairs]}


def repair_solution(solution: InconsistencySolution, suboptimal: bool,
                    network: Model) -> RepairSolution:
    nodes = []
    for node in solution.inconsistent_nodes.values():
        repair_sets = []
        for rs in node.repair_sets:
            ops: List[Operation] = []
            for func in rs.repaired_functions:
                ops.append(FunctionRepair(
                    func.print_function(network=network, repair_set=rs)))
            for e in rs.flipped_edges:
                ops.append(FlipEdge(e.start_node.identifier, e.end_node.identifier))
            for e in rs.removed_edges:
                ops.append(RemoveEdge(e.start_node.identifier, e.end_node.identifier))
            for e in rs.added_edges:
                ops.append(AddEdge(e.start_node.identifier, e.end_node.identifier, e.sign))
            repair_sets.append(tuple(ops))
        nodes.append(NodeRepair(node.identifier, tuple(repair_sets)))
    return RepairSolution(suboptimal, solution.n_repair_operations, tuple(nodes),
                          _source=solution)


# --------------------------------------------------------------------------- #
# repair
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class RepairResult:
    """
    Outcome of :meth:`Revision.repair`.

    ``consistent``: the model needed no repair (``solutions`` is then empty).
    ``repairable``: False only for an inconsistent model for which no repair
    was found. ``solutions`` are the repairs; :meth:`models` builds the
    repaired models lazily.
    """

    consistent: bool
    repairable: bool
    solutions: Tuple[RepairSolution, ...] = ()
    _pairs: Any = field(default=(), repr=False, compare=False)
    _network: Any = field(default=None, repr=False, compare=False)
    _owner: Any = field(default=None, repr=False, compare=False)

    @property
    def n_models(self) -> int:
        """How many models :meth:`models` yields."""
        return sum(self._count(sol) for sol, _ in self._pairs)

    @staticmethod
    def _count(sol: InconsistencySolution) -> int:
        n = 1
        for node in sol.inconsistent_nodes.values():
            if node.repair_sets:
                n *= len(node.repair_sets)
        return n

    def to_dict(self) -> Dict[str, Any]:
        return {"consistent": self.consistent,
                "repairable": self.repairable,
                "solutions": [s.to_dict() for s in self.solutions]}

    def to_json(self, indent: Optional[int] = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    def render(self, fmt: str = "h") -> str:
        """The text the command line prints for ``-t r`` (``fmt``: c, j or h)."""
        with configured(format=fmt):
            return "".join(sol.solution_to_str(self._network, subopt)
                           for sol, subopt in self._pairs)

    def models(self) -> Iterator[Model]:
        """
        The repaired models, lazily, in the order of the command line's
        ``model_N`` files: for each solution, the cartesian product of the
        repair sets of its nodes (nodes sorted by name). Each model is
        independent of the others and of the model that was revised.
        """
        for sol, _ in self._pairs:
            options = []
            for node_id in sorted(sol.inconsistent_nodes):
                i_node = sol.inconsistent_nodes[node_id]
                if i_node.repair_sets:
                    options.append([(node_id, rs) for rs in i_node.repair_sets])
            for combination in itertools.product(*options):
                model = copy.deepcopy(self._network)
                apply_repair(model, sol, dict(combination))
                for node_id, _ in combination:   # do not share Function objects
                    node = model.get_node(node_id)
                    node.function = copy.deepcopy(node.function)
                yield model


def repair_result(pairs: List[Tuple[InconsistencySolution, bool]], network: Model,
                  owner: object) -> RepairResult:
    solutions = tuple(repair_solution(sol, subopt, network) for sol, subopt in pairs)
    return RepairResult(consistent=False, repairable=bool(solutions),
                        solutions=solutions, _pairs=tuple(pairs),
                        _network=network, _owner=owner)
