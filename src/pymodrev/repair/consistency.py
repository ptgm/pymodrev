"""
Consistency checking utilities for model revision.

This module provides functions to evaluate whether a function or node
is consistent with a given labeling/profile.
"""

import logging
import math
from bitarray import bitarray
from typing import List, Dict, Tuple

from pymodrev.network.inconsistency_solution import InconsistencySolution
from pymodrev.network.model import Model
from pymodrev.network.observation_set import ObservationSet
from pymodrev.network.function import Function
from pymodrev.updaters.updater import Updater
from pymodrev.configuration import config, Inconsistencies
from pymodrev.network.exceptions import PyModRevError, UnknownNodeError

logger = logging.getLogger(__name__)


def check_consistency(network: Model, observation_set: ObservationSet) -> Tuple[List[InconsistencySolution], int]:
    """
    Check network consistency using ASP solver or alternative method.

    Raises UnknownNodeError when an observation names a node that is not in
    the model, and SolverError when the ASP solver fails.
    """
    for name,observation in observation_set.observations_dictionary.items():
        for node in observation.get_nodes():
            if node not in network.nodes:
                raise UnknownNodeError(
                    f"Observation {name} contains node {node} which is not in the model.")
    result, optimization = Updater.check_consistency(network, observation_set)
    return result, optimization


def consistency_to_str(
        inconsistencies: List[InconsistencySolution],
        optimization: int) -> str:
    """
    Returns the consistency of the model in three formats: 
    compact, json and human-readable.
    """
    if optimization == 0:
        # compact format
        if config.format == 'c':
            return 'Consistent!'
        # json format
        elif config.format == 'j':
            return '{"consistent": true}'
        # human-readable format
        return 'This model is consistent!'

    # else, the model is inconsistent
    # Not really printing all the inconsistency solutions
    # Only the unique inconsistency solutions with respect to:
    # . inconsistent nodes
    # . inconsistent profiles
    unique_inconsistencies = set(inconsistencies)
    s = ''
    if config.format == 'c':
        # compact format
        s += 'Inconsistent!\n'
        if optimization < 0 and not unique_inconsistencies:
            s += ' Points of repair not found, probably due to fixed edges/nodes\n'
        for inconsistency in unique_inconsistencies:
            s += " " + inconsistency.print_inconsistency() + "\n"
    elif config.format == 'j':
        # json format
        s += '{\n  "consistent": false,'
        s += '  "inconsistencies": ['
        for inconsistency in unique_inconsistencies:
            s += "    {" + inconsistency.print_inconsistency() + "},"
        s = s.rstrip(',')  # Remove trailing comma
        s += "  ]\n}"
    # else, human-readable format
    else:
        s += "This model is inconsistent!"
        for inconsistency in unique_inconsistencies:
            s += "\n" + inconsistency.print_inconsistency()

    return s


def n_func_inconsistent_with_label(
        network: Model,
        observation_set: ObservationSet,
        labeling: InconsistencySolution,
        function: Function) -> int:
    """
    Checks the consistency of a function against a labeling. It verifies each
    profile and returns the consistency status (consistent, inconsistent, or
    double inconsistency).
    """
    result = Inconsistencies.CONSISTENT.value
    for key in labeling.v_label:
        ret = n_func_inconsistent_with_label_with_profile(network, observation_set, labeling, function, key)
        logger.debug(f"Consistency value: {ret} for node {function.node_id} with function: {function.print_function(network=network)}")
        if result == Inconsistencies.CONSISTENT.value:
            result = ret
        else:
            if ret not in (result, Inconsistencies.CONSISTENT.value):
                result = Inconsistencies.DOUBLE_INC.value
                break
    return result


def n_func_inconsistent_with_label_with_profile(
        network: Model,
        observation_set: ObservationSet,
        labeling: InconsistencySolution,
        function: Function,
        profile: str) -> int:
    """
    Checks the consistency of a function with a specific profile in a given
    labeling. It evaluates the function's clauses over time and returns the
    consistency status (consistent, single inconsistency, or double
    inconsistency) based on the profile.
    """
    updater = observation_set.get_observation_updater(profile)
    if updater is not None:
        return updater.n_func_inconsistent_with_label_with_profile(network, labeling, function, profile)
    else:
        logger.error(f"Profile {profile} does not have an observation updater associated.")
        raise PyModRevError(f"Unable to repair due to unknow updater for profile {profile}")


def is_func_consistent_with_label(
        network: Model,
        observation_set: ObservationSet,
        labeling: InconsistencySolution,
        function: Function) -> bool:
    """
    Checks if a function is consistent with a labeling across all profiles.
    """
    return all(
        is_func_consistent_with_label_with_profile(network, observation_set, labeling, function, profile)
        for profile in labeling.v_label
    )


def is_func_consistent_with_label_with_profile(
        network: Model,
        observation_set: ObservationSet,
        labeling: InconsistencySolution,
        function: Function,
        profile: str) -> bool:
    """
    Evaluates whether the function's regulatory logic aligns with the expected
    time-dependent behavior of the network, ensuring that the function's
    clauses are satisfied at each time step. It considers both stable states
    and dynamic updates based on the profile's labeling.
    """
    updater = observation_set.get_observation_updater(profile)
    if updater is not None:
        return updater.is_func_consistent_with_label_with_profile(network, labeling, function, profile)
    else:
        logger.error(f"Profile {profile} does not have an observation updater associated.")
        raise PyModRevError(f"Unable to repair due to unknow updater for profile {profile}")

def get_function_value(
        network: Model,
        function: Function,
        input_map: Dict[str, int]):
    """
    Evaluates the value of a function based on the given input map. It checks
    the satisfaction of the function's clauses.
    """
    n_clauses = function.get_n_clauses()
    if n_clauses:
        clauses = function.get_clauses()
        for clause in clauses:
            is_clause_satisfiable = True
            _vars = function.bitarray_to_regulators(clause)
            for var in _vars:
                edge = network.get_edge(var, function.node_id)
                if edge is not None:
                    # Determine if clause is satisfiable based on edge sign
                    if (edge.sign > 0) == (input_map[var] == 0):
                        is_clause_satisfiable = False
                        # Stop checking if clause is already unsatisfiable
                        break
                else:
                    logger.warning(f"Missing edge from {var} to {function.node_id}")
                    return False
            if is_clause_satisfiable:
                return True
    return False


def is_function_in_bottom_half(
        network: Model,
        function: Function) -> bool:
    """
    Determines if a function is in the bottom half based on its regulators.
    If exact middle determination is enabled, it uses a different method.
    """
    if config.exact_middle_function_determination:
        logger.debug("Half determination by state")
        return is_function_in_bottom_half_by_state(network, function)
    n = function.get_n_regulators()
    n2 = n // 2
    mid_level = [n2 for _ in range(n)]
    return function.compare_level_list(mid_level) < 0


def is_function_in_bottom_half_by_state(
        network: Model,
        function: Function) -> bool:
    """
    Determines if a function is in the bottom half based on its state by
    evaluating its output across all possible input combinations.
    """
    regulators = function.regulators
    n_regulators = function.get_n_regulators()
    entries = int(math.pow(2, n_regulators))
    n_one = 0
    n_zero = 0
    for entry in range(entries):
        # Use bitarray to simulate the bitset, little-endian order
        bits = bitarray(bin(entry)[2:].zfill(16)[::-1])
        input_map = {}
        bit_index = 0
        for regulator in regulators:
            input_map[regulator] = 1 if bits[bit_index] else 0
            bit_index += 1
        if get_function_value(network, function, input_map):
            n_one += 1
            if n_one > (entries // 2):
                break
        else:
            n_zero += 1
            if n_zero > (entries // 2):
                break
    return n_zero > (entries // 2)
