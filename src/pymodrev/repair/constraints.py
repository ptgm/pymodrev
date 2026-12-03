"""
Constraint rows of a node.

For every (labeling, node) the observations impose a small table of rows::

        state of the network at t   ->   value the node must take after the update

Every updater only has to say which rows it generates (see
``Updater.constraint_rows``); the repair of a regulatory function is computed
from them (see ``pymodrev.repair.nearest``) independently of the update scheme.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Set, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from pymodrev.network.inconsistency_solution import InconsistencySolution
    from pymodrev.network.model import Model
    from pymodrev.network.observation_set import ObservationSet

# Kinds of segments (one segment per observation profile)
DYNAMIC = 'dynamic'   # (a)synchronous transitions: next value is observed
STEADY = 'steady'     # steady state: the node must keep its value


class ProfileRows:
    """
    The constraint rows a single profile imposes on a single node.

    ``states`` are the time maps (``{node_id: 0/1}``) in which the node is
    evaluated (they are *not* copied), ``outs`` the value the node must take
    right after.
    """
    __slots__ = ('kind', 'states', 'outs')

    def __init__(self, kind: str, states: List[Dict[str, int]], outs: List[int]):
        self.kind = kind
        self.states = states
        self.outs = outs


class NodeConstraints:
    """All the constraint rows imposed by a labeling on one node."""

    def __init__(self, node_id: str, segments: Sequence[ProfileRows]):
        self.node_id = node_id
        self.segments = list(segments)
        self.states: List[Dict[str, int]] = []
        self.outs: List[int] = []
        for seg in self.segments:
            self.states.extend(seg.states)
            self.outs.extend(seg.outs)
        self.n_rows = len(self.states)

    def row_masks(self, regulators: Sequence[str],
                  signs: Sequence[int]) -> Tuple[Set[int], Set[int]]:
        """
        The rows seen from a function of ``regulators`` (with the given edge
        signs): the distinct subsets of regulators whose literal is true
        (bit k <-> ``regulators[k]``) in the rows that require the node to be
        1 and in the rows that require it to be 0.
        """
        pos: Set[int] = set()
        neg: Set[int] = set()
        pairs = list(zip(regulators, signs))
        for state, out in zip(self.states, self.outs):
            mask = 0
            for k, (reg, sign) in enumerate(pairs):
                if state[reg] == sign:
                    mask |= 1 << k
            (pos if out == 1 else neg).add(mask)
        return pos, neg


def get_node_constraints(
        network: 'Model',
        observation_set: 'ObservationSet',
        labeling: 'InconsistencySolution',
        node_id: str) -> Optional[NodeConstraints]:
    """
    Builds (and caches in the labeling) the NodeConstraints of ``node_id``.

    Returns None when some profile belongs to an updater that does not support
    constraint rows (callers must then use the legacy engine).
    """
    cache = labeling.constraint_cache
    if node_id in cache:
        return cache[node_id]
    segments: List[ProfileRows] = []
    result: Optional[NodeConstraints] = None
    supported = True
    for profile in labeling.v_label:
        updater = observation_set.get_observation_updater(profile)
        rows = None
        if updater is not None:
            rows = updater.constraint_rows(labeling, node_id, profile)
        if rows is None:
            supported = False
            break
        segments.append(rows)
    if supported:
        result = NodeConstraints(node_id, segments)
    cache[node_id] = result
    return result
