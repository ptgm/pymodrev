"""
"Nearest" repair engine: the consistent function closest to the original one,
computed directly instead of walking the Hasse diagram.

A (monotone) regulatory function over ``p`` regulators is an up-set ``T`` of
the subsets of regulators: the subset ``S`` stands for "exactly the regulators
in ``S`` have their literal true", and ``f(S) = 1`` iff ``S`` is in ``T``.  The
observations are rows ``S -> required value``.  The truth table is stored as a
Python integer with one bit per subset, so the closures below are a handful of
big-integer operations.

With ``T0`` the table of the original function (``f0``), ``P`` the up-closure
of the rows that must be 1 and ``D`` the down-closure of the rows that must be
0, the function with the fewest differing truth-table entries that is monotone
and consistent is, when it exists (``P`` and ``D`` do not intersect)::

        T* = (T0 | P) & ~D

Every single inconsistency (too specific, too general), double inconsistency
and edge sign flip is the same computation.  Only when ``T*`` leaves some
regulator unused (the model must only have non-degenerate functions) clingo
searches the nearest non-degenerate function (``_solve_asp``).

After an edge was removed the reference is ``f0`` without the literal of the
removed regulator in every clause; after an edge was added it is ``f0``
itself (the new regulator has to become essential).
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

import clingo

from pymodrev.configuration import config
from pymodrev.network.function import Function
from pymodrev.network.repair_set import RepairSet
from pymodrev.repair.constraints import get_node_constraints

logger = logging.getLogger(__name__)

# Above this number of regulators the truth table (2^p bits) is not built
MAX_REGULATORS = 22
# Above this number of regulators the ASP fallback does not optimise (the
# first non-degenerate consistent function is taken): proving the optimum
# grows too fast
MAX_OPTIMISED_REGULATORS = 7


# --------------------------------------------------------------------------- #
# truth tables as big integers (bit S <-> subset S of the regulators)
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=None)
def _tables(p: int) -> Tuple[int, Tuple[int, ...], Tuple[int, ...]]:
    """(all ones, lo[k], hi[k]); lo[k]/hi[k] mark the subsets without/with k."""
    size = 1 << p
    full = (1 << size) - 1
    lo, hi = [], []
    for k in range(p):
        block = (1 << (1 << k)) - 1
        width = 1 << (k + 1)
        x = block
        while width < size:
            x |= x << width
            width <<= 1
        lo.append(x)
        hi.append(x << (1 << k))
    return full, tuple(lo), tuple(hi)


def from_masks(masks: Iterable[int]) -> int:
    table = 0
    for m in masks:
        table |= 1 << m
    return table


def to_masks(table: int) -> List[int]:
    out = []
    while table:
        low = table & -table
        out.append(low.bit_length() - 1)
        table ^= low
    return out


def up_closure(table: int, p: int) -> int:
    _, lo, _ = _tables(p)
    for k in range(p):
        table |= (table & lo[k]) << (1 << k)
    return table


def down_closure(table: int, p: int) -> int:
    _, _, hi = _tables(p)
    for k in range(p):
        table |= (table & hi[k]) >> (1 << k)
    return table


def minimal_masks(table: int, p: int) -> List[int]:
    """The clauses: minimal subsets of an up-set."""
    _, lo, _ = _tables(p)
    non_minimal = 0
    for k in range(p):
        non_minimal |= (table & lo[k]) << (1 << k)
    return to_masks(table & ~non_minimal)


def is_nondegenerate(table: int, p: int) -> bool:
    """Every regulator is essential."""
    _, lo, _ = _tables(p)
    for k in range(p):
        if not (((~table & lo[k]) << (1 << k)) & table):
            return False
    return True


def distance(a: int, b: int) -> int:
    """Number of subsets in which two functions differ."""
    return (a ^ b).bit_count()


def level_of(table: int, p: int) -> Tuple[int, ...]:
    """Level (Cury et al. 2019, Def. 2): decreasing clause dimensions."""
    return tuple(sorted((p - m.bit_count() for m in minimal_masks(table, p)),
                        reverse=True))


# --------------------------------------------------------------------------- #
# the closed form
# --------------------------------------------------------------------------- #
def nearest_table(p: int, pos: Iterable[int], neg: Iterable[int],
                  t0: int) -> Optional[int]:
    """
    ``(T0 | P) & ~D`` -- the monotone function consistent with the rows with
    the fewest differences to ``T0`` -- or None when no monotone function is
    consistent (a row that must be 1 is dominated by a row that must be 0).
    It may still use only some of the regulators.
    """
    up = up_closure(from_masks(pos), p)
    down = down_closure(from_masks(neg), p)
    if up & down:
        return None
    return (t0 | up) & ~down


# --------------------------------------------------------------------------- #
# ASP fallback: nearest non-degenerate function
# --------------------------------------------------------------------------- #
_PROGRAM = """
{ t(S) } :- dim(S,_).
:- cov(S,T), t(S), not t(T).
:- pos(S), not t(S).
:- neg(S), t(S).
ess(K) :- cov(S,T,K), not t(S), t(T).
:- reg(K), not ess(K).
nonmin(T) :- cov(S,T), t(S).
clause(S) :- t(S), not nonmin(S).
cnt(D,S) :- clause(S), dim(S,M), D = 0..M.
#show t/1.
"""


def _asp_facts(p: int, pos: Iterable[int], neg: Iterable[int], t0: int) -> str:
    out: List[str] = [f"reg({k})." for k in range(p)]
    for s in range(1 << p):
        out.append(f"dim({s},{p - s.bit_count()}).")
        for k in range(p):
            if not s & (1 << k):
                t = s | (1 << k)
                out.append(f"cov({s},{t}).cov({s},{t},{k}).")
    out.extend(f"pos({s})." for s in sorted(set(pos)))
    out.extend(f"neg({s})." for s in sorted(set(neg)))
    out.extend(f"ref({s})." for s in to_masks(t0))
    return "\n".join(out) + "\n"


def _solve_asp(p: int, pos: Iterable[int], neg: Iterable[int], t0: int,
               solutions: int) -> List[int]:
    """
    Nearest non-degenerate monotone consistent functions (truth tables).

    One function (the first found) when p > MAX_OPTIMISED_REGULATORS.
    -s 1: one optimal function.
    -s 2: one optimal function (distance, then the lowest level as the tie-break).
    -s 3, 4: every function at the optimal distance (the ties).
    """
    program = _PROGRAM
    dist = p + 2
    optimise = p <= MAX_OPTIMISED_REGULATORS
    if optimise:
        program += (f"#minimize{{1@{dist},S : t(S), not ref(S); "
                    f"1@{dist},S : ref(S), not t(S)}}.\n")
        if solutions == 2:
            program += "#minimize{1@(D+1),S : cnt(D,S)}.\n"
    all_optimal = solutions >= 3
    if not optimise:
        args = ['--warn=none', '--models=1']
    elif all_optimal:
        args = ['--warn=none', '--opt-mode=optN', '--models=0']
    else:
        args = ['--warn=none', '--opt-mode=opt', '--models=0']
    ctl = clingo.Control(args)
    ctl.add('base', [], program + _asp_facts(p, pos, neg, t0))
    ctl.ground([('base', [])])
    found: List[int] = []
    best: Optional[int] = None
    with ctl.solve(yield_=True) as handle:
        for model in handle:
            table = from_masks(
                sym.arguments[0].number
                for sym in model.symbols(shown=True) if sym.name == 't')
            if not optimise:          # no objective: the first model is the answer
                return [table]
            if all_optimal:
                if model.optimality_proven:
                    found.append(table)
            else:
                best = table
    if not all_optimal and best is not None:
        found.append(best)
    return found


# --------------------------------------------------------------------------- #
# integration with the topology search
# --------------------------------------------------------------------------- #
def reference_table(original: Function, regulators: Sequence[str]) -> int:
    """
    Truth table, over ``regulators``, of the original function projected on
    them: the literals of regulators that are not in the list (removed edges)
    are dropped from every clause, regulators that are new (added edges) are
    not used.
    """
    p = len(regulators)
    index: Dict[str, int] = {reg: k for k, reg in enumerate(regulators)}
    clauses: List[int] = []
    if original.regulators and original.get_n_clauses() > 0:
        for clause in original.get_clauses():
            mask = 0
            for idx, bit in enumerate(clause.get_signature()):
                if bit:
                    k = index.get(original.regulators[idx])
                    if k is not None:
                        mask |= 1 << k
            clauses.append(mask)
    return up_closure(from_masks(clauses), p)


def function_from_table(node_id: str, regulators: Sequence[str], table: int) -> Function:
    """A pymodrev Function over ``regulators`` whose true subsets are ``table``."""
    p = len(regulators)
    function = Function(node_id)
    function.regulators = list(regulators)
    clauses = sorted(minimal_masks(table, p), key=lambda m: (m.bit_count(), m))
    for term, mask in enumerate(clauses, start=1):
        for k in range(p):
            if mask >> k & 1:
                function.add_regulator_to_term(term, regulators[k])
    return function


def _topology_solution_is_enough(inconsistent_node, n_topology_ops: int,
                                 n_flips: int) -> bool:
    """
    A repair with these topology operations and no function change was already
    found: changing the function as well can only be worse.
    """
    if not inconsistent_node.is_repaired():
        return False
    n_ra = inconsistent_node.n_add_remove_operations
    n_fe = inconsistent_node.n_flip_edges_operations
    n_op = inconsistent_node.n_repair_operations
    return (n_ra == n_topology_ops - n_flips and n_fe == n_flips
            and n_op == n_topology_ops)


def repair_node_function_nearest(
        network, observation_set, inconsistency, inconsistent_node,
        flipped_edges, added_edges, removed_edges,
        consistency_cache: dict) -> Optional[bool]:
    """
    Repairs the function of a node for the current topology (the node already
    has its regulators/edge signs after the add/remove/flip operations).

    Returns True when at least one repair set was added, False when the
    topology cannot be repaired, and None when this engine does not apply
    (the caller then uses the legacy engine).
    """
    node_id = inconsistent_node.identifier
    original = consistency_cache.get('original_function')
    function = network.get_node(node_id).function
    if original is None or function is None or not function.regulators:
        return None
    regulators = list(function.regulators)
    p = len(regulators)
    if p > MAX_REGULATORS:
        logger.warning(f"Node {node_id} has {p} regulators: nearest engine skipped")
        return None
    constraints = get_node_constraints(network, observation_set, inconsistency, node_id)
    if constraints is None:
        return None

    changed_topology = bool(flipped_edges or added_edges or removed_edges)
    if not changed_topology and inconsistent_node.has_topological_error():
        return False

    signs = [network.get_edge(reg, node_id).sign for reg in regulators]
    pos, neg = constraints.row_masks(regulators, signs)
    t0 = reference_table(original, regulators)
    star = nearest_table(p, pos, neg, t0)
    if star is None:
        return False

    if is_nondegenerate(star, p):
        tables = [star]
    else:
        tables = _solve_asp(p, pos, neg, t0, config.solutions)
        if not tables:
            return False
    function_changes = [t != t0 for t in tables]
    if not changed_topology and not any(function_changes):
        logger.debug(f"Node {node_id} is already consistent with the rows")
        return False
    n_topology = len(flipped_edges) + len(added_edges) + len(removed_edges)
    for table, changes in zip(tables, function_changes):
        if changes and _topology_solution_is_enough(
                inconsistent_node, n_topology, len(flipped_edges)):
            logger.debug("Better solution already found. No function search.")
            return False
        repair_set = RepairSet()
        if changes or added_edges or removed_edges:
            repair_set.add_repaired_function(function_from_table(node_id, regulators, table))
        for edge in flipped_edges:
            repair_set.add_flipped_edge(edge)
        for edge in removed_edges:
            repair_set.remove_edge(edge)
        for edge in added_edges:
            repair_set.add_edge(edge)
        inconsistency.add_repair_set(node_id, repair_set)
        if config.solutions <= 2:
            break
    return True
