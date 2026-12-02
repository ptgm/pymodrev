"""
Topological repair operations for model revision.

This module provides functions that handle edge add/remove/flip operations
to repair inconsistencies in the network topology.
"""

import logging
from itertools import combinations
from typing import Dict, List, Optional

from pymodrev.network.inconsistency_solution import InconsistencySolution
from pymodrev.network.inconsistent_node import InconsistentNode
from pymodrev.network.repair_set import RepairSet
from pymodrev.network.model import Model
from pymodrev.network.observation_set import ObservationSet
from pymodrev.network.function import Function
from pymodrev.network.edge import Edge
from pymodrev.repair.consistency import n_func_inconsistent_with_label
from pymodrev.repair.constraints import get_node_constraints
from pymodrev.repair.function_search import (
    search_comparable_functions,
    search_non_comparable_functions,
)
from pymodrev.configuration import config, Inconsistencies
from pymodrev.repair.asp_search import repair_function_with_asp

logger = logging.getLogger(__name__)


def node_repair_key(
        network: Model,
        observation_set: ObservationSet,
        inconsistency: InconsistencySolution,
        inconsistent_node: InconsistentNode):
    """
    A hashable key such that two inconsistent nodes with the same key have
    exactly the same repairs: the repair of a node only depends on the
    constraints the labeling imposes on it (and on its repair type), not on the
    remaining details of the ASP model (e.g. the order in which other nodes
    were updated). Returns None when the key cannot be computed.
    """
    constraints = get_node_constraints(network, observation_set, inconsistency,
                                       inconsistent_node.identifier)
    if constraints is None:
        return None
    return (inconsistent_node.identifier, inconsistent_node.repair_type,
            inconsistent_node.topological_error, constraints.signature)


def solution_repair_key(
        network: Model,
        observation_set: ObservationSet,
        inconsistency: InconsistencySolution):
    """
    Key identifying the repairs of a whole solution: two ASP solutions with the
    same key lead to exactly the same repair output.
    """
    keys = []
    for node in inconsistency.inconsistent_nodes.values():
        key = node_repair_key(network, observation_set, inconsistency, node)
        if key is None:
            return None
        keys.append(key)
    return tuple(keys)


def _hopeless(best: Optional[InconsistencySolution],
              inconsistency: InconsistencySolution,
              extra_ar: int, extra_flips: int, extra_total: int) -> bool:
    """
    True when a solution with (at least) these repair operations would be
    strictly dominated by ``best`` (no component better, at least one worse),
    so it could neither become the best solution nor be printed.

    The partial counters of ``inconsistency`` only include the nodes already
    repaired; ``extra_*`` are lower bounds for the node being repaired.
    """
    if best is None or config.solutions not in (2, 3):
        return False
    ar = inconsistency.n_ar_operations + extra_ar
    flips = inconsistency.n_e_operations + extra_flips
    total = inconsistency.n_repair_operations + extra_total
    return (ar >= best.n_ar_operations
            and flips >= best.n_e_operations
            and total >= best.n_repair_operations
            and (ar > best.n_ar_operations
                 or flips > best.n_e_operations
                 or total > best.n_repair_operations))


def repair_inconsistencies(
        network: Model,
        observation_set: ObservationSet,
        inconsistency: InconsistencySolution,
        node_cache: Optional[Dict] = None,
        best: Optional[InconsistencySolution] = None) -> None:
    """
    This function receives an inconsistent model with a set of nodes to be
    repaired and tries to repair the target nodes making the model consistent
    returning the set of repair operations to be applied.

    ``node_cache`` (optional) memoises the repair of each node across the
    (usually many) ASP solutions of the same problem, which very often only
    differ in details that are irrelevant for the repair of a given node.

    ``best`` (optional) is the best solution found so far: the search for the
    repairs of a solution is abandoned (flagging ``inconsistency.dominated``)
    as soon as it is known it cannot be better than it.
    """
    for node_id, node in inconsistency.inconsistent_nodes.items():
        key = None
        if node_cache is not None:
            key = node_repair_key(network, observation_set, inconsistency, node)
        cached = node_cache.get(key) if key is not None else None
        if cached is not None:
            repair_sets, impossible = cached
            for repair_set in repair_sets:
                inconsistency.add_repair_set(node_id, repair_set)
            if impossible:
                inconsistency.has_impossibility = True
        else:
            if key is not None:
                inconsistency._repair_set_log = []
            try:
                repair_node_consistency(network, observation_set, inconsistency,
                                        node, best)
            finally:
                log, inconsistency._repair_set_log = inconsistency._repair_set_log, None
            # a node whose search was cut short because of ``best`` says
            # nothing about its real repairs: do not memoise it
            if key is not None and not inconsistency.dominated:
                node_cache[key] = (log, inconsistency.has_impossibility)
        if inconsistency.has_impossibility:
            logger.debug(f"#Found a node with impossibility - {node_id}")
            return
        logger.debug(f"#Found a repair for node - {node_id}")


def repair_node_consistency(
        network: Model,
        observation_set: ObservationSet,
        inconsistency: InconsistencySolution,
        inconsistent_node: InconsistentNode,
        best: Optional[InconsistencySolution] = None) -> None:
    """
    This function repairs a given node and determines all possible solutions
    consider 0 .. N add/remove repair operations, starting with 0 repairs of
    this type
    """
    original_node = network.get_node(inconsistent_node.identifier)
    original_function = original_node.function
    original_regulators = original_function.regulators \
        if original_function is not None \
        else []
    original_regulators_set = set(original_regulators)
    list_edges_remove = []
    list_edges_add = []

    for regulator in original_regulators:
        edge = network.get_edge(regulator, original_function.node_id)
        if edge is not None and not edge.is_fixed:
            list_edges_remove.append(edge)

    max_n_remove = len(list_edges_remove)
    max_n_add = len(network.nodes) - max_n_remove

    for node_id, node in network.nodes.items():
        if node_id not in original_regulators_set:
            new_edge = Edge(node, original_node, 1)
            list_edges_add.append(new_edge)

    sol_found = False
    consistency_cache = {}

    # Iterate through the number of add/remove operations
    for n_operations in range(max_n_remove + max_n_add + 1):
        if not inconsistent_node.is_repaired() and \
                _hopeless(best, inconsistency, n_operations, 0, n_operations):
            logger.debug(f"Abandoning node {inconsistent_node.identifier}: dominated by the best solution")
            inconsistency.dominated = True
            inconsistency.has_impossibility = True
            return
        # Add/remove operations are prioritized lexicographically in repair
        # quality. Once a node already has a repair with fewer add/remove
        # operations, higher n_operations cannot improve it.
        if inconsistent_node.is_repaired() and \
                n_operations > inconsistent_node.n_add_remove_operations:
            break

        for n_add in range(n_operations + 1):
            if n_add > max_n_add:
                break
            n_remove = n_operations - n_add
            if n_remove > max_n_remove:
                continue
            logger.debug(f"Testing {n_add} adds and {n_remove} removes")

            for add_combination in iter_edges_combinations(list_edges_add,
                                                           n_add):
                for remove_combination in iter_edges_combinations(list_edges_remove,
                                                                  n_remove):
                    is_sol = False

                    # Remove and add edges
                    for edge in remove_combination:
                        logger.debug(f"Remove edge from {edge.start_node.identifier}")
                        network.remove_edge(edge.start_node,
                                            edge.end_node)

                    for edge in add_combination:
                        logger.debug(f"Add edge from {edge.start_node.identifier}")
                        network.add_edge(edge.start_node,
                                         edge.end_node, edge.sign)

                    # If n_operations > 0, the function must be changed
                    if n_operations > 0:
                        new_function = Function(original_node.identifier)
                        clause_id = 1
                        removed_regulators = {
                            edge.start_node.identifier for edge in remove_combination
                        }

                        for regulator in original_regulators:
                            if regulator not in removed_regulators:
                                # TODO try using add_regulator_to_term and only when needed add the clause
                                new_function.add_regulator_to_term(clause_id,
                                                                   regulator)
                                clause_id += 1

                        for edge in add_combination:
                            # TODO try using add_regulator_to_term and only when needed add the clause
                            new_function.add_regulator_to_term(
                                clause_id, edge.start_node.identifier)
                            clause_id += 1

                        # TODO does this makes sense? only creating the PFH function if the new function has regulators?
                        if new_function.regulators:
                            new_function.create_pfh_function()
                        original_node.function = new_function

                    # Test with edge flips starting with 0 edge flips
                    is_sol = repair_node_consistency_flipping_edges(
                        network, observation_set, inconsistency, inconsistent_node,
                        add_combination, remove_combination,
                        consistency_cache, best)

                    # Add and remove edges for the original network
                    for edge in remove_combination:
                        network.add_edge(edge.start_node,
                                         edge.end_node, edge.sign)

                    for edge in add_combination:
                        network.remove_edge(edge.start_node,
                                            edge.end_node)

                    # Restore the original function
                    original_node.function = original_function

                    if is_sol:
                        sol_found = True
                        if config.solutions == 1:
                            logger.debug("No more solutions - showing only first ASP solution")
                            return
        if sol_found:
            break
    if not sol_found:
        inconsistency.has_impossibility = True
        logger.warning(f"Not possible to repair node {inconsistent_node.identifier}")
    return


def repair_node_consistency_flipping_edges(
        network: Model,
        observation_set: ObservationSet,
        inconsistency: InconsistencySolution,
        inconsistent_node: InconsistentNode,
        added_edges: List[Edge],
        removed_edges: List[Edge],
        consistency_cache: dict,
        best: Optional[InconsistencySolution] = None) -> bool:
    """
    Tries to repair a node's consistency by flipping edges in the network.
    It tests different combinations of edge flips and checks if the
    inconsistency is resolved.
    """
    function = network.get_node(inconsistent_node.identifier).function
    regulators = function.regulators if function is not None else []
    list_edges = []

    for regulator in regulators:
        edge = network.get_edge(regulator, function.node_id)
        if edge is not None and not edge.is_fixed:
            list_edges.append(edge)
    logger.debug(f"Searching solution flipping edges for {inconsistent_node.identifier}")

    sol_found = False
    iterations = len(list_edges)

    # Limit the number of flip edges if the node has already been repaired
    if inconsistent_node.is_repaired():
        iterations = inconsistent_node.n_flip_edges_operations
    n_add_remove = len(added_edges) + len(removed_edges)
    for n_edges in range(iterations + 1):
        if not inconsistent_node.is_repaired() and _hopeless(
                best, inconsistency, n_add_remove, n_edges, n_add_remove + n_edges):
            break
        logger.debug(f"Testing with {n_edges} edge flips")

        # For each set of flipping edges
        for edge_set in iter_edges_combinations(list_edges, n_edges):
            # Flip all edges
            for edge in edge_set:
                edge.flip_sign()
                logger.debug(f"Flip edge from {edge.start_node.identifier}")
            is_sol = repair_node_consistency_functions(network, observation_set, inconsistency,
                                                       inconsistent_node,
                                                       edge_set, added_edges,
                                                       removed_edges,
                                                       consistency_cache)
            # Put network back to normal by flipping edges back
            for edge in edge_set:
                edge.flip_sign()
                logger.debug(f"Return flip edge from {edge.start_node.identifier}")
            if is_sol:
                logger.debug("Is solution by flipping edges")
                sol_found = True
                if config.solutions == 1:
                    logger.debug("No more solutions - showing only first ASP solution")
                    return True
        if sol_found:
            logger.debug(f"Ready to end with {n_edges} edges flipped")
            break

    return sol_found


def iter_edges_combinations(edges: List[Edge], n: int):
    """
    Lazily yield all possible combinations of edges with specified size.

    A generator avoids materializing huge intermediate lists and lets
    mode 1 short-circuit earlier.
    """
    for combination in combinations(edges, n):
        yield list(combination)


def repair_node_consistency_functions(
        network: Model,
        observation_set: ObservationSet,
        inconsistency: InconsistencySolution,
        inconsistent_node: InconsistentNode,
        flipped_edges: List[Edge],
        added_edges: List[Edge],
        removed_edges: List[Edge],
        consistency_cache: dict) -> bool:
    """
    Repairs a node's function if needed by checking for consistency after
    topological changes, and if necessary, searches for a function change to
    resolve inconsistencies.
    """
    sol_found = False
    repair_type = inconsistent_node.repair_type

    # If any topological operation was performed, validate if the model
    # became consistent
    if flipped_edges or added_edges or removed_edges:
        target_function = network.get_node(inconsistent_node.identifier).function
        if target_function is None:
            repair_type = n_func_inconsistent_with_label(
                network,
                observation_set,
                inconsistency,
                target_function,
            )
        else:
            cache_key = (
                "topology",
                inconsistent_node.identifier,
                hash(target_function),
                tuple(
                    (reg, network.get_edge(reg, target_function.node_id).sign)
                    for reg in target_function.regulators
                ),
            )
            if cache_key in consistency_cache:
                repair_type = consistency_cache[cache_key]
            else:
                repair_type = n_func_inconsistent_with_label(
                    network,
                    observation_set,
                    inconsistency,
                    target_function,
                )
                consistency_cache[cache_key] = repair_type
        if repair_type == Inconsistencies.CONSISTENT.value:
            logger.debug("Node consistent with only topological changes")

            repair_set = RepairSet()

            for edge in flipped_edges:
                repair_set.add_flipped_edge(edge)

            # Add and remove edges in the solution repair set
            for edge in removed_edges:
                repair_set.remove_edge(edge)

            for edge in added_edges:
                repair_set.add_edge(edge)

            if added_edges or removed_edges:
                repair_set.add_repaired_function(network.get_node(
                    inconsistent_node.identifier).function)

            inconsistency.add_repair_set(inconsistent_node.identifier,
                                         repair_set)
            return True
    else:
        # No operation was performed yet, validate if it is a topological
        # change
        if inconsistent_node.has_topological_error():
            return False

    if repair_type == Inconsistencies.CONSISTENT.value:
        logger.warning(f"Found a consistent node before expected: {inconsistent_node.identifier}")

    # If a solution was already found, avoid searching for function changes
    if inconsistent_node.is_repaired():
        n_ra_op = inconsistent_node.n_add_remove_operations
        n_fe_op = inconsistent_node.n_flip_edges_operations
        n_op = inconsistent_node.n_repair_operations

        if (n_ra_op == len(added_edges) + len(removed_edges)) and (
                n_fe_op == len(flipped_edges)) and (n_op == n_ra_op + n_fe_op):
            logger.debug("Better solution already found. No function search.")
            return False

    # No function (whatever its shape) can be consistent when the rows cannot
    # be separated by the regulators of the function: skip the search
    target_function = network.get_node(inconsistent_node.identifier).function
    if target_function is not None and target_function.regulators:
        constraints = get_node_constraints(network, observation_set, inconsistency,
                                           inconsistent_node.identifier)
        if constraints is not None and not constraints.separable(
                [(reg, network.get_edge(reg, target_function.node_id).sign)
                 for reg in target_function.regulators]):
            logger.debug("Constraints not separable with these regulators/signs")
            return False

    if config.repair_engine == 'asp':
        asp_result = repair_function_with_asp(
            network, observation_set, inconsistency, inconsistent_node,
            flipped_edges, added_edges, removed_edges, repair_type)
        if asp_result is not None:
            return asp_result

    # Model is not consistent and a function change is necessary
    if repair_type == Inconsistencies.DOUBLE_INC.value:
        if added_edges or removed_edges:
            # If we have a double inconsistency and at least one edge was
            # removed or added, it means that the function was changed to the
            # bottom function, and it's not repairable
            return False
        
        # Case of double inconsistency
        logger.debug(f"Searching for non-comparable functions for node {inconsistent_node.identifier}")
        sol_found = search_non_comparable_functions(network, observation_set, inconsistency,
                                                    inconsistent_node,
                                                    flipped_edges, added_edges,
                                                    removed_edges,
                                                    consistency_cache)

        logger.debug(f"End searching for non-comparable functions for node {inconsistent_node.identifier}")

    elif config.force_optimum:
        # Case user configuration force-optimum = True
        logger.debug(f"Searching for non-comparable functions for node {inconsistent_node.identifier}")
        sol_found = search_non_comparable_functions(network, observation_set, inconsistency,
                                               inconsistent_node,
                                               flipped_edges, added_edges,
                                               removed_edges,
                                               consistency_cache)
        logger.debug(f"End searching for non-comparable functions for node {inconsistent_node.identifier}")

    else:
        # Case of single inconsistency
        logger.debug(f"Searching for comparable functions for node {inconsistent_node.identifier}")
        sol_found = search_comparable_functions(
            network, observation_set, inconsistency, inconsistent_node, flipped_edges,
            added_edges, removed_edges,
            repair_type == Inconsistencies.SINGLE_INC_GEN.value,
            consistency_cache)
        logger.debug(f"End searching for comparable functions for node {inconsistent_node.identifier}")

    return sol_found
