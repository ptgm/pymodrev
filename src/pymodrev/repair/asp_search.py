"""
Function repair delegated to clingo (see ``asp_function``).
"""

import logging
from typing import List, Optional

from pymodrev.configuration import Inconsistencies, config
from pymodrev.network.edge import Edge
from pymodrev.network.inconsistency_solution import InconsistencySolution
from pymodrev.network.inconsistent_node import InconsistentNode
from pymodrev.network.model import Model
from pymodrev.network.observation_set import ObservationSet
from pymodrev.network.repair_set import RepairSet
from pymodrev.repair.asp_function import (
    ANY, DOWN, UP, function_from_upset, node_rows, resolve_quality,
    solve_function, upset_of_clauses)
from pymodrev.repair.constraints import get_node_constraints

logger = logging.getLogger(__name__)


def repair_function_with_asp(
        network: Model,
        observation_set: ObservationSet,
        inconsistency: InconsistencySolution,
        inconsistent_node: InconsistentNode,
        flipped_edges: List[Edge],
        added_edges: List[Edge],
        removed_edges: List[Edge],
        repair_type: int) -> Optional[bool]:
    """
    Looks for the function of the node (with the current topology) with
    clingo.  Returns True / False when decided, None when the node cannot be
    handled this way (the caller then falls back to the Hasse search).
    """
    node_id = inconsistent_node.identifier
    function = network.get_node(node_id).function
    if function is None or not function.regulators:
        return None
    function.get_n_clauses()      # builds the pfh function when missing
    p = function.get_n_regulators()
    if p < 2:
        return False
    constraints = get_node_constraints(network, observation_set, inconsistency, node_id)
    if constraints is None:
        return None

    regulators = list(function.regulators)
    signs = [network.get_edge(reg, node_id).sign for reg in regulators]
    rows = node_rows(constraints, regulators, signs)

    topology_changed = bool(added_edges or removed_edges)
    direction = ANY
    reference = None
    if not topology_changed and not config.force_optimum:
        if repair_type == Inconsistencies.SINGLE_INC_GEN.value:
            direction = UP
        elif repair_type == Inconsistencies.SINGLE_INC_PART.value:
            direction = DOWN
        if direction != ANY:
            masks = []
            for clause in function.get_clauses():
                signature = clause.get_signature()
                masks.append(sum(1 << k for k in range(p) if signature[k]))
            reference = upset_of_clauses(p, masks)

    quality = resolve_quality(p, direction, topology_changed,
                              'fast' if config.solutions == 1 else 'auto',
                              config.asp_level_max_regulators)
    all_optimal = config.solutions >= 3 and quality != 'first'
    found = False
    for upset in solve_function(p, rows, reference, direction, quality,
                                all_optimal=all_optimal):
        candidate = function_from_upset(function, upset)
        repair_set = RepairSet()
        repair_set.add_repaired_function(candidate)
        for edge in flipped_edges:
            repair_set.add_flipped_edge(edge)
        for edge in removed_edges:
            repair_set.remove_edge(edge)
        for edge in added_edges:
            repair_set.add_edge(edge)
        inconsistency.add_repair_set(node_id, repair_set)
        found = True
    return found
