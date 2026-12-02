"""
ASP repair of a single regulatory function.

A consistent (monotone, nondegenerate) regulatory function over ``p``
regulators is an up-set of the subsets of the regulators: the subset ``S``
stands for "exactly the regulators in ``S`` have their literal true", the
function is 1 on ``S`` and on every superset of it.  The minimal elements of
the up-set are the clauses of the complete DNF; the *level* of the function
(Cury, Monteiro, Chaouiya, Def. 2) is the decreasing list of the dimensions
``p - |clause|``.

Instead of walking the Hasse diagram looking for the closest function, the
search is delegated to clingo:

* the observed rows fix the value of the up-set in some subsets;
* every regulator must be essential (nondegenerate);
* optionally the function must be above / below the current one (the same
  comparability the Hasse search had);
* the optimisation picks the lowest (most specific: clauses with many
  literals) or highest (most general) function.

The lexicographic order on levels is exactly the lexicographic order on the
vector ``(c_{p-1}, ..., c_0)`` with ``c_D`` the number of clauses of dimension
at least ``D``, which maps on clingo priorities.
"""

from __future__ import annotations

from typing import Iterable, Iterator, List, Optional, Sequence, Tuple

import clingo

UP = 'up'          # the result must be >= the reference function
DOWN = 'down'      # the result must be <= the reference function
ANY = 'any'        # no comparability restriction

LOW = 'low'        # lowest function in the Hasse diagram (many literals)
HIGH = 'high'      # highest function in the Hasse diagram (few literals)
FIRST = 'first'    # no optimisation: first consistent function found

_PROGRAM = """
{ t(S) } :- dim(S,_).
% monotone up-set
:- cov(S,T), t(S), not t(T).
% observed rows
:- pos(S), not t(S).
:- neg(S), t(S).
% nondegenerate: every regulator matters somewhere
ess(K) :- cov(S,T,K), not t(S), t(T).
:- reg(K), not ess(K).
% comparability with the reference function
:- dir(up), ref(S), not t(S).
:- dir(down), t(S), not ref(S).
% clauses of the complete DNF = minimal true subsets
nonmin(T) :- cov(S,T), t(S).
clause(S) :- t(S), not nonmin(S).
% cnt(D,S): clause S has dimension >= D
cnt(D,S) :- clause(S), dim(S,M), D = 0..M.
#show t/1.
"""

_LOW_OBJ = "#minimize{1@(D+1),S : cnt(D,S)}.\n"
_HIGH_OBJ = "#maximize{1@(D+1),S : cnt(D,S)}.\n"


def _facts(p: int, rows: Iterable[Tuple[int, int]],
           reference: Optional[Iterable[int]], direction: str) -> str:
    out: List[str] = []
    n_sub = 1 << p
    for k in range(p):
        out.append(f"reg({k}).")
    for s in range(n_sub):
        size = bin(s).count('1')
        out.append(f"dim({s},{p - size}).")
        for k in range(p):
            if not s & (1 << k):
                out.append(f"cov({s},{s | (1 << k)}).cov({s},{s | (1 << k)},{k}).")
    seen = set()
    for s, o in rows:
        if (s, o) in seen:
            continue
        seen.add((s, o))
        out.append(f"{'pos' if o else 'neg'}({s}).")
    if direction in (UP, DOWN) and reference is not None:
        out.append(f"dir({direction}).")
        for s in reference:
            out.append(f"ref({s}).")
    return "\n".join(out) + "\n"


def upset_of_clauses(p: int, clauses: Iterable[int]) -> List[int]:
    """All the subsets of ``range(p)`` that contain one of the clauses."""
    cl = list(clauses)
    return [s for s in range(1 << p) if any(s & c == c for c in cl)]


def level_of(p: int, upset: Sequence[int]) -> Tuple[int, ...]:
    """Level (decreasing clause dimensions) of an up-set (Definition 2)."""
    uset = set(upset)
    clauses = [s for s in uset
               if not any((s & ~(1 << k)) in uset for k in range(p) if s & (1 << k))]
    return tuple(sorted((p - bin(c).count('1') for c in clauses), reverse=True))


def solve_function(p: int, rows: Iterable[Tuple[int, int]],
                   reference: Optional[Iterable[int]] = None,
                   direction: str = ANY, quality: str = LOW,
                   all_optimal: bool = False,
                   limit: int = 0) -> Iterator[Tuple[int, ...]]:
    """
    Yields up-sets (sorted tuples of the true subsets) consistent with
    ``rows`` -- pairs (subset of regulators whose literal is true, required
    value).  ``quality`` selects the optimisation (LOW / HIGH / FIRST); with
    ``all_optimal`` every optimal up-set is enumerated, otherwise only one.
    """
    if p <= 0:
        return
    program = _PROGRAM
    if quality == LOW:
        program += _LOW_OBJ
    elif quality == HIGH:
        program += _HIGH_OBJ
    args = ['--warn=none']
    if quality in (LOW, HIGH) and all_optimal:
        args += ['--opt-mode=optN', '--models=0']
    elif quality in (LOW, HIGH):
        args += ['--opt-mode=opt', '--models=0']
    else:
        args += ['--models=1']
    ctl = clingo.Control(args)
    ctl.add('base', [], program + _facts(p, rows, reference, direction))
    ctl.ground([('base', [])])
    produced = 0
    best: Optional[Tuple[int, ...]] = None
    with ctl.solve(yield_=True) as handle:
        for model in handle:
            sol = tuple(sorted(
                sym.arguments[0].number
                for sym in model.symbols(shown=True) if sym.name == 't'))
            if quality == FIRST:
                yield sol
                return
            if all_optimal:
                if model.optimality_proven:
                    yield sol
                    produced += 1
                    if limit and produced >= limit:
                        return
            else:
                best = sol
    if not all_optimal and best is not None:
        yield best


# --------------------------------------------------------------------------- #
# integration with the repair search
# --------------------------------------------------------------------------- #
def _mask_to_bitarray(mask: int, size: int):
    from bitarray import bitarray
    ba = bitarray(size)
    ba.setall(False)
    for k in range(size):
        if mask >> k & 1:
            ba[k] = True
    return ba


def function_from_upset(base, upset: Sequence[int]):
    """
    Builds a ``pymodrev`` Function (same node and regulators as ``base``)
    whose true subsets are ``upset``.
    """
    from pyfunctionhood.clause import Clause
    from pyfunctionhood.function import Function as PFHFunction
    from pymodrev.network.function import Function

    p = base.get_n_regulators()
    uset = set(upset)
    masks = [s for s in uset
             if not any((s & ~(1 << k)) in uset for k in range(p) if s & (1 << k))]
    clauses = {Clause(_mask_to_bitarray(m, p), p) for m in masks}
    new_func = Function(base.node_id)
    new_func.distance_from_original = getattr(base, 'distance_from_original', 0) + 1
    new_func.regulators = base.regulators
    new_func.regulators_by_term = base.get_active_regulators(clauses)
    element = PFHFunction(p, clauses)
    new_func.son_consistent = element.is_consistent()
    new_func.add_pfh_function(element)
    return new_func


def node_rows(constraints, regulators, signs) -> List[Tuple[int, int]]:
    """(subset of regulators whose literal is true, required value) per row."""
    rows = []
    out_bits = constraints.out_bits
    for i, (state, _) in enumerate(constraints.row_values()):
        mask = 0
        for k, (reg, sign) in enumerate(zip(regulators, signs)):
            if state[reg] == sign:
                mask |= 1 << k
        rows.append((mask, (out_bits >> i) & 1))
    return rows


def resolve_quality(p: int, direction: str, topology_changed: bool,
                    setting: str, max_level_regulators: int) -> str:
    """Maps the user setting to FIRST / LOW / HIGH."""
    if setting == 'fast':
        return FIRST
    if setting in (LOW, HIGH):
        return setting
    # 'auto': optimise the level when it is cheap, otherwise first solution
    if p > max_level_regulators:
        return FIRST
    if direction == UP:
        return LOW          # smallest generalisation
    if direction == DOWN or topology_changed:
        return HIGH         # smallest particularisation / closest to sup
    return LOW
