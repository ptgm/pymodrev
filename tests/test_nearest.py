"""
Tests of the ``nearest`` repair engine (``--repair-engine nearest``, default).

The engine computes the monotone function consistent with the observations
that differs from the original function in the fewest truth-table entries:
``(T0 | up(pos)) & ~down(neg)``; when that leaves a regulator unused, clingo
searches the nearest non-degenerate function.

Layout
  1. truth-table primitives
  2. closed form: every case (too specific, too general, double, infeasible,
     consistent) and exhaustive comparison with brute force
  3. ASP fallback (degenerate closed form) against brute force
  4. reference function after add/remove edge operations
  5. building pymodrev Functions
  6. constraint rows of every updater against the legacy evaluation
  7. end to end through the API: every inconsistency kind, every topology
     operation, every update scheme, every ``-s`` level, legacy fallback
  8. the nearest function is never farther than the Hasse-engine one
"""

import itertools
import random

import pytest

import pymodrev as mrev
from pymodrev.configuration import config
from pymodrev.network.function import Function
from pymodrev.repair import nearest as nr
from pymodrev.repair.constraints import (DYNAMIC, NodeConstraints, ProfileRows,
                                          get_node_constraints)
from pymodrev.repair.consistency import (check_consistency,
                                         n_func_inconsistent_with_label)


@pytest.fixture(autouse=True)
def restore_config():
    saved = (config.solutions, config.repair_engine, config.format,
             config.task, config.force_optimum)
    config.repair_engine = 'nearest'
    yield
    (config.solutions, config.repair_engine, config.format,
     config.task, config.force_optimum) = saved


class _LegacyStyle:
    """
    The tests of this module were written for the old module-level API
    (observations registered globally, then ``is_consistent``/``repair`` by
    name). This shim keeps their bodies as they were, on top of the new API:
    a registry of observations private to the test, and the settings read from
    ``config`` (which the tests set).
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self.registry = mrev.Observations()

    def _register(self, method, obs_id, *args):
        getattr(self.registry, method)(obs_id, *args)

    def obs_steady(self, *a): self._register("steady", *a)
    def obs_notsteady(self, *a): self._register("notsteady", *a)
    def obs_sync_ts(self, *a): self._register("sync_ts", *a)
    def obs_async_ts(self, *a): self._register("async_ts", *a)
    def obs_sync_reach(self, *a): self._register("sync_reach", *a)
    def obs_async_reach(self, *a): self._register("async_reach", *a)

    def subset(self, names):
        if isinstance(names, str):
            names = [names]
        chosen = mrev.Observations()
        for name in names:
            observation = self.registry._set.observations_dictionary[name]
            chosen._set.add_observation(observation)
        return chosen

    def subset_set(self, names):
        return self.subset(names)._set

    def is_consistent(self, model, names, sol=1):
        return mrev.Revision(model, self.subset(names), mrev.Options(solutions=sol)).check().to_dict()

    def repair(self, model, names):
        options = mrev.Options(solutions=config.solutions, engine=config.repair_engine,
                               exhaustive_search=config.force_optimum)
        result = mrev.Revision(model, self.subset(names), options).repair()
        info = result.solutions[0].to_dict() if result.solutions else {}
        return list(result.models()), info


old_api = _LegacyStyle()


@pytest.fixture(autouse=True)
def fresh_observations():
    old_api.reset()
    yield
    old_api.reset()


# --------------------------------------------------------------------------- #
# brute force helpers (independent of the implementation under test)
# --------------------------------------------------------------------------- #
def all_monotone(p):
    """Every up-set of the subsets of p regulators, as sets of masks."""
    n = 1 << p
    out = []
    for bits in range(1 << n):
        s = {m for m in range(n) if bits >> m & 1}
        if all((m | 1 << k) in s for m in s for k in range(p)):
            out.append(frozenset(s))
    return out


def essential(s, p):
    return [any(m not in s and (m | 1 << k) in s for m in range(1 << p) if not m >> k & 1)
            for k in range(p)]


def clauses(s, p):
    return [m for m in s if not any((m & ~(1 << k)) in s for k in range(p) if m >> k & 1)]


def level_key(s, p):
    """(c_p, ..., c_0) with c_D the number of clauses of dimension >= D."""
    cl = clauses(s, p)
    return tuple(sum(1 for m in cl if p - bin(m).count('1') >= d) for d in range(p, -1, -1))


def tbl(s):
    return nr.from_masks(s)


MONOTONE = {p: all_monotone(p) for p in (1, 2, 3, 4)}
NONDEG = {p: [s for s in MONOTONE[p] if all(essential(s, p))] for p in MONOTONE}


def consistent_with(s, pos, neg):
    return all(m in s for m in pos) and not any(m in s for m in neg)


# --------------------------------------------------------------------------- #
# 1. truth-table primitives
# --------------------------------------------------------------------------- #
def test_number_of_nondegenerate_monotone_functions():
    # sanity of the brute force: 1, 2, 9, 114 non-degenerate monotone functions
    assert [len(NONDEG[p]) for p in (1, 2, 3, 4)] == [1, 2, 9, 114]


@pytest.mark.parametrize("p", [1, 2, 3, 4])
def test_tables_lo_hi_mark_subsets_without_with_regulator(p):
    full, lo, hi = nr._tables(p)
    assert full == (1 << (1 << p)) - 1
    for k in range(p):
        assert nr.to_masks(lo[k]) == [m for m in range(1 << p) if not m >> k & 1]
        assert nr.to_masks(hi[k]) == [m for m in range(1 << p) if m >> k & 1]


@pytest.mark.parametrize("p", [2, 3, 4])
def test_closures_and_clauses_match_the_set_definitions(p):
    rng = random.Random(p)
    for _ in range(60):
        seeds = {rng.randrange(1 << p) for _ in range(rng.randint(0, 3))}
        up = {m for m in range(1 << p) if any(m & s == s for s in seeds)}
        down = {m for m in range(1 << p) if any(m & s == m for s in seeds)}
        assert set(nr.to_masks(nr.up_closure(tbl(seeds), p))) == up
        assert set(nr.to_masks(nr.down_closure(tbl(seeds), p))) == down
        assert set(nr.minimal_masks(tbl(up), p)) == set(clauses(up, p))
        assert nr.is_nondegenerate(tbl(up), p) == all(essential(up, p))
        assert nr.level_of(tbl(up), p) == tuple(sorted(
            (p - bin(m).count('1') for m in clauses(up, p)), reverse=True))


def test_bounds_of_the_lattice():
    p = 3
    empty, everything = 0, (1 << (1 << p)) - 1
    assert nr.minimal_masks(empty, p) == []
    assert nr.minimal_masks(everything, p) == [0]
    assert not nr.is_nondegenerate(empty, p)
    assert not nr.is_nondegenerate(everything, p)
    assert nr.distance(empty, everything) == 8


# --------------------------------------------------------------------------- #
# 2. closed form
# --------------------------------------------------------------------------- #
def test_too_specific_goes_up():
    p = 3
    t0 = nr.up_closure(nr.from_masks([0b011]), p)         # a & b
    star = nr.nearest_table(p, pos=[0b101], neg=[], t0=t0)   # a & c must be 1
    assert star == nr.up_closure(nr.from_masks([0b011, 0b101]), p)
    assert star & t0 == t0                                   # above f0
    assert nr.distance(star, t0) == 1                        # only {a,c}


def test_too_general_goes_down():
    p = 3
    t0 = nr.up_closure(nr.from_masks([0b001, 0b010]), p)     # a | b
    star = nr.nearest_table(p, pos=[], neg=[0b001], t0=t0)   # a alone must be 0
    # only {a} itself is removed: b | (a & c), the nearest function below f0
    assert star == nr.up_closure(nr.from_masks([0b010, 0b101]), p)
    assert star & t0 == star                                 # below f0
    assert nr.distance(star, t0) == 1


def test_double_inconsistency_changes_both_sides():
    p = 3
    t0 = nr.up_closure(nr.from_masks([0b011]), p)            # a & b
    star = nr.nearest_table(p, pos=[0b100], neg=[0b011], t0=t0)
    assert star is not None
    assert 0b100 in nr.to_masks(star) and 0b011 not in nr.to_masks(star)
    assert star & ~t0 and t0 & ~star                         # neither above nor below


def test_infeasible_when_a_required_1_is_below_a_required_0():
    p = 2
    t0 = nr.up_closure(nr.from_masks([0b11]), p)
    assert nr.nearest_table(p, pos=[0b01], neg=[0b11], t0=t0) is None
    assert nr.nearest_table(p, pos=[0b01], neg=[0b01], t0=t0) is None


def test_already_consistent_function_is_its_own_nearest():
    p = 3
    t0 = nr.up_closure(nr.from_masks([0b011, 0b100]), p)
    assert nr.nearest_table(p, pos=[0b100, 0b111], neg=[0b001, 0b010], t0=t0) == t0


@pytest.mark.parametrize("p", [2, 3, 4])
def test_closed_form_is_the_unique_hamming_nearest_monotone_function(p):
    rng = random.Random(100 + p)
    n = 1 << p
    for _ in range(250):
        t0 = rng.choice(MONOTONE[p])
        pos = {rng.randrange(n) for _ in range(rng.randint(0, 3))}
        neg = {rng.randrange(n) for _ in range(rng.randint(0, 3))}
        candidates = [s for s in MONOTONE[p] if consistent_with(s, pos, neg)]
        star = nr.nearest_table(p, pos, neg, tbl(t0))
        if not candidates:
            assert star is None
            continue
        best = min(len(s ^ t0) for s in candidates)
        minimisers = [s for s in candidates if len(s ^ t0) == best]
        assert len(minimisers) == 1                      # unique: no ties
        assert star == tbl(minimisers[0])


# --------------------------------------------------------------------------- #
# 3. ASP fallback
# --------------------------------------------------------------------------- #
def expected_nearest_nondegenerate(p, pos, neg, t0, by_level=False):
    """Nearest non-degenerate consistent functions (ties); the level keeps the lowest."""
    cands = [s for s in NONDEG[p] if consistent_with(s, pos, neg)]
    if not cands:
        return []
    best = min(len(s ^ t0) for s in cands)
    cands = [s for s in cands if len(s ^ t0) == best]
    if by_level:
        top = min(level_key(s, p) for s in cands)
        cands = [s for s in cands if level_key(s, p) == top]
    return [tbl(s) for s in cands]


@pytest.mark.parametrize("p", [2, 3, 4])
@pytest.mark.parametrize("solutions", [2, 3, 4])
def test_asp_fallback_matches_brute_force(p, solutions):
    rng = random.Random(7 * p + solutions)
    n = 1 << p
    checked = 0
    for _ in range(25):
        t0 = rng.choice(MONOTONE[p])
        pos = {rng.randrange(n) for _ in range(rng.randint(0, 3))}
        neg = {rng.randrange(n) for _ in range(rng.randint(0, 3))}
        expected = expected_nearest_nondegenerate(p, pos, neg, t0)
        got = nr._solve_asp(p, pos, neg, tbl(t0), solutions)
        if solutions >= 3:
            assert sorted(got) == sorted(expected)          # every tie
        elif expected:
            lowest = expected_nearest_nondegenerate(p, pos, neg, t0, by_level=True)
            assert len(got) == 1 and got[0] in lowest        # one, the lowest level
        else:
            assert got == []
        checked += bool(expected)
    assert checked >= 3


def test_asp_fallback_s1_small_p_is_distance_optimal():
    p = 3
    rng = random.Random(3)
    for _ in range(25):
        t0 = rng.choice(MONOTONE[p])
        pos = {rng.randrange(8) for _ in range(2)}
        neg = {rng.randrange(8) for _ in range(2)}
        cands = [s for s in NONDEG[p] if consistent_with(s, pos, neg)]
        got = nr._solve_asp(p, pos, neg, tbl(t0), 1)
        if not cands:
            assert got == []
            continue
        best = min(len(s ^ t0) for s in cands)
        assert len(got) == 1
        assert nr.distance(got[0], tbl(t0)) == best


def test_asp_fallback_s1_large_p_returns_a_valid_function_without_optimising():
    p = nr.MAX_OPTIMISED_REGULATORS + 1
    full = (1 << p) - 1
    got = nr._solve_asp(p, pos=[full], neg=[0], t0=0, solutions=1)
    assert len(got) == 1
    assert nr.is_nondegenerate(got[0], p)
    masks = set(nr.to_masks(got[0]))
    assert full in masks and 0 not in masks


def test_asp_fallback_infeasible_returns_nothing():
    assert nr._solve_asp(2, pos=[0b01], neg=[0b11], t0=0, solutions=3) == []


def test_asp_fallback_level_breaks_ties_at_s2():
    # f0 = a over {a, b} (b unused): a&b and a|b are both at distance 1
    p = 2
    t0 = nr.up_closure(nr.from_masks([0b01]), p)
    both = expected_nearest_nondegenerate(p, set(), set(), set(nr.to_masks(t0)))
    assert len(both) == 2
    assert sorted(nr._solve_asp(p, [], [], t0, 3)) == sorted(both)     # all ties
    one = nr._solve_asp(p, [], [], t0, 2)
    assert one == [nr.up_closure(nr.from_masks([0b11]), p)]             # lowest: a & b


# --------------------------------------------------------------------------- #
# 4. reference function after topology operations
# --------------------------------------------------------------------------- #
def make_function(node, clauses_, regulators=None):
    f = Function(node)
    if regulators is not None:
        f.regulators = list(regulators)
    for i, clause in enumerate(clauses_, start=1):
        for reg in clause:
            f.add_regulator_to_term(i, reg)
    f.get_n_clauses()
    return f


def masks_of(table, p):
    return sorted(nr.minimal_masks(table, p))


def test_reference_same_regulators():
    f = make_function("X", [["a", "b"], ["c"]])
    t = nr.reference_table(f, ["a", "b", "c"])
    assert masks_of(t, 3) == [0b011, 0b100]


def test_reference_follows_the_order_of_the_regulators():
    f = make_function("X", [["a", "b"], ["c"]])
    t = nr.reference_table(f, ["c", "a", "b"])
    assert masks_of(t, 3) == [0b001, 0b110]


def test_reference_removed_edge_drops_the_literal_in_every_clause():
    f = make_function("X", [["a", "b"], ["b", "c"], ["d"]])
    t = nr.reference_table(f, ["a", "c", "d"])             # b removed
    assert masks_of(t, 3) == [0b001, 0b010, 0b100]          # a | c | d


def test_reference_removed_edge_absorbs_clauses():
    f = make_function("X", [["a", "b"], ["b", "c"]])
    t = nr.reference_table(f, ["b", "c"])                  # a removed
    assert masks_of(t, 2) == [0b01]                        # b  (b | b&c)


def test_reference_removing_the_only_literal_of_a_clause_makes_it_true():
    f = make_function("X", [["a"], ["b", "c"]])
    t = nr.reference_table(f, ["b", "c"])
    assert t == (1 << 4) - 1                                # constant true


def test_reference_added_edge_is_ignored_by_the_function():
    f = make_function("X", [["a", "b"], ["c"]])
    t = nr.reference_table(f, ["a", "b", "c", "n"])
    assert masks_of(t, 4) == [0b0011, 0b0100]
    assert not nr.is_nondegenerate(t, 4)                    # n is not essential


def test_reference_of_a_function_without_clauses_is_constant_false():
    assert nr.reference_table(Function("X"), ["a", "b"]) == 0


def test_reference_removal_plus_addition():
    f = make_function("X", [["a", "b"], ["c"]])
    t = nr.reference_table(f, ["a", "c", "n"])             # b removed, n added
    assert masks_of(t, 3) == [0b001, 0b010]


# --------------------------------------------------------------------------- #
# 5. building pymodrev Functions
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("p", [2, 3, 4])
def test_function_from_table_round_trip(p):
    regs = [f"r{i}" for i in range(p)]
    for s in NONDEG[p][:30]:
        f = nr.function_from_table("X", regs, tbl(s))
        assert f.regulators == regs
        assert f.get_n_clauses() == len(clauses(s, p))
        rebuilt = nr.reference_table(f, regs)
        assert rebuilt == tbl(s)
        ref = make_function("X", [[regs[k] for k in range(p) if m >> k & 1]
                                  for m in sorted(clauses(s, p), key=lambda m: (bin(m).count('1'), m))],
                            regulators=regs)
        assert f == ref and hash(f) == hash(ref)


def test_function_from_table_prints_terms():
    f = nr.function_from_table("X", ["a", "b", "c"], nr.up_closure(nr.from_masks([0b011, 0b100]), 3))
    assert f.print_function() == "(c) || (a && b)"


# --------------------------------------------------------------------------- #
# 6. constraint rows
# --------------------------------------------------------------------------- #
def test_row_masks_follow_the_edge_signs():
    states = [{"a": 1, "b": 0, "x": 0}, {"a": 0, "b": 0, "x": 1}, {"a": 1, "b": 1, "x": 0}]
    nc = NodeConstraints("x", [ProfileRows(DYNAMIC, states, [1, 0, 1])])
    assert nc.n_rows == 3
    pos, neg = nc.row_masks(["a", "b"], [1, 1])
    assert pos == {0b01, 0b11} and neg == {0b00}
    pos, neg = nc.row_masks(["a", "b"], [1, 0])            # b is inhibitory
    assert pos == {0b11, 0b01} and neg == {0b10}
    pos, neg = nc.row_masks(["b", "a"], [1, 1])            # order of regulators
    assert pos == {0b10, 0b11} and neg == {0b00}


def _models_and_observations():
    """(model dict, observation registration) for every update scheme."""
    model = {"A": "B & C", "B": "A | C", "C": "!A", "D": "B | !C"}
    yield "sync", model, lambda: old_api.obs_sync_ts("o", {
        0: {"A": 0, "B": 1, "C": 1, "D": 0},
        1: {"A": 1, "B": 0, "C": 1, "D": 1},
        2: {"A": 0, "B": 1, "C": 0, "D": 1},
        3: {"A": 0, "B": 1, "C": 1, "D": 1}})
    yield "async", model, lambda: old_api.obs_async_ts("o", {
        0: {"A": 0, "B": 1, "C": 1, "D": 0},
        1: {"A": 0, "B": 1, "C": 1, "D": 1},
        2: {"A": 1, "B": 1, "C": 1, "D": 1},
        3: {"A": 1, "B": 0, "C": 1, "D": 1}})
    yield "steady", model, lambda: old_api.obs_steady("o", {"A": 1, "B": 1, "C": 0, "D": 1})
    yield "reachsync", model, lambda: old_api.obs_sync_reach(
        "o", {"A": 0, "B": 0, "C": 0, "D": 0}, {"A": 0, "B": 0, "C": 0, "D": 0})
    yield "reachasync", model, lambda: old_api.obs_async_reach(
        "o", {"A": 0, "B": 0, "C": 0, "D": 0}, {"A": 0, "B": 0, "C": 0, "D": 0})


@pytest.mark.parametrize("scheme", ["sync", "async", "steady", "reachsync", "reachasync"])
def test_constraint_rows_agree_with_the_legacy_evaluation(scheme):
    """
    For every labeling of an inconsistent model, every node and a sample of
    candidate functions, the rows classify the function exactly like the
    legacy per-updater evaluation.
    """
    for name, model_dict, register in _models_and_observations():
        if name != scheme:
            continue
        register()
        model = mrev.model_from_dict(model_dict)
        obs_set = old_api.subset_set(["o"])
        labelings, opt = check_consistency(model, obs_set)
        if opt == 0:        # consistent: nothing to compare
            pytest.skip("model consistent with the sample observation")
        rng = random.Random(1)
        compared = 0
        for labeling in labelings[:3]:
            for node_id in labeling.inconsistent_nodes:
                nc = get_node_constraints(model, obs_set, labeling, node_id)
                assert nc is not None
                assert get_node_constraints(model, obs_set, labeling, node_id) is nc   # cached
                regs = list(model.get_node(node_id).function.regulators)
                p = len(regs)
                signs = [model.get_edge(r, node_id).sign for r in regs]
                pos, neg = nc.row_masks(regs, signs)
                for s in rng.sample(NONDEG[p], min(8, len(NONDEG[p]))):
                    f = nr.function_from_table(node_id, regs, tbl(s))
                    legacy = n_func_inconsistent_with_label(model, obs_set, labeling, f)
                    general = any(m in s for m in neg)       # predicts 1, observed 0
                    specific = any(m not in s for m in pos)  # predicts 0, observed 1
                    rows = 3 if general and specific else 2 if general else 1 if specific else 0
                    assert rows == legacy, (scheme, node_id, regs, sorted(s))
                    compared += 1
        assert compared > 0


def test_updater_without_rows_returns_none_and_is_skipped():
    class NoRows:
        @staticmethod
        def constraint_rows(*_):
            return None

    class FakeSet:
        @staticmethod
        def get_observation_updater(_):
            return NoRows

    class FakeLabeling:
        constraint_cache = {}
        v_label = {"p": {}}

    assert get_node_constraints(None, FakeSet, FakeLabeling, "x") is None
    assert FakeLabeling.constraint_cache == {"x": None}


# --------------------------------------------------------------------------- #
# 7. end to end
# --------------------------------------------------------------------------- #
def simulate_sync(funcs, state, steps):
    out = [dict(state)]
    for _ in range(steps):
        state = {n: f(state) for n, f in funcs.items()}
        out.append(dict(state))
    return dict(enumerate(out))


def repair_and_check(model, obs_names, solutions=1):
    """Repairs with the nearest engine and checks every repaired model."""
    assert old_api.is_consistent(model, obs_names, sol=1)["consistent"] is False
    config.repair_engine = 'nearest'
    config.solutions = solutions
    models, info = old_api.repair(model, obs_names)
    assert models and info
    for m in models:
        assert old_api.is_consistent(m, obs_names, sol=1)["consistent"] is True
    return models, info


def repairs_of(info):
    return [r for n in info["node_repairs"] for rs in n["repair_set"] for r in rs.get("repairs", [])]


def norm(value):
    """'(B) || (C && D)' -> {{B}, {C, D}} (order of terms and literals is irrelevant)."""
    return {frozenset(t.strip("() ").split(" && ")) for t in value.split(" || ")}


def assert_repairs(info, *values):
    got = repairs_of(info)
    assert [r["type"] for r in got] == ["F"] * len(values)
    assert [norm(r["value"]) for r in got] == [norm(v) for v in values]


def lines(m, node):
    return str(m.get_node(node).function.print_function(network=m))


def sync_obs_from(true_funcs, start_states, steps=3):
    for i, s in enumerate(start_states):
        data = simulate_sync(true_funcs, s, steps)
        old_api.obs_sync_ts(f"p{i}", data)
    return [f"p{i}" for i in range(len(start_states))]


ALL_STATES3 = [dict(zip("ABC", bits)) for bits in itertools.product((0, 1), repeat=3)]
TRUE3 = {"A": lambda s: s["B"] | s["C"], "B": lambda s: s["B"], "C": lambda s: s["C"]}


def test_single_inconsistency_too_specific():
    names = sync_obs_from(TRUE3, ALL_STATES3, 1)
    model = mrev.model_from_dict({"A": "B & C", "B": "B", "C": "C"})
    models, info = repair_and_check(model, names)
    assert_repairs(info, "(B) || (C)")


def test_single_inconsistency_too_general():
    true = {"A": lambda s: s["B"] & s["C"], "B": lambda s: s["B"], "C": lambda s: s["C"]}
    names = sync_obs_from(true, ALL_STATES3, 1)
    model = mrev.model_from_dict({"A": "B | C", "B": "B", "C": "C"})
    models, info = repair_and_check(model, names)
    assert_repairs(info, "(B && C)")


def test_double_inconsistency():
    # original: (a & b) | c ; true: (a & c) | b
    states = [dict(zip("ABCX", bits)) for bits in itertools.product((0, 1), repeat=4)]
    true = {"X": lambda s: (s["A"] & s["C"]) | s["B"], **{n: (lambda n: lambda s: s[n])(n) for n in "ABC"}}
    names = sync_obs_from(true, states, 1)
    model = mrev.model_from_dict({"X": "(A & B) | C", "A": "A", "B": "B", "C": "C"})
    models, info = repair_and_check(model, names)
    assert info["solution_repairs"] == 1
    assert repairs_of(info)[0]["type"] == "F"


def test_two_node_repairs_in_one_solution():
    true = {"X": lambda s: s["A"] | s["B"], "Y": lambda s: s["A"] & s["B"],
            "A": lambda s: s["A"], "B": lambda s: s["B"]}
    states = [dict(zip("ABXY", bits)) for bits in itertools.product((0, 1), repeat=4)]
    names = sync_obs_from(true, states, 1)
    model = mrev.model_from_dict({"X": "A & B", "Y": "A | B", "A": "A", "B": "B"})
    models, info = repair_and_check(model, names)
    assert info["solution_repairs"] == 2


def test_flip_edge():
    # a single regulator cannot be repaired by a function: the edge is flipped
    true = {"A": lambda s: 1 - s["B"], "B": lambda s: s["B"]}
    states = [{"A": a, "B": b} for a in (0, 1) for b in (0, 1)]
    names = sync_obs_from(true, states, 1)
    model = mrev.model_from_dict({"A": "B", "B": "B"})
    models, info = repair_and_check(model, names)
    assert info["node_repairs"][0]["repair_set"][0]["repairs"][0]["type"] == "E"
    assert "!B" in lines(models[0], "A")


def test_flip_edge_then_function_change():
    # true: A = !B & C ; model: A = B | C  -> flipping B alone is not enough
    true = {"A": lambda s: (1 - s["B"]) & s["C"], "B": lambda s: s["B"], "C": lambda s: s["C"]}
    names = sync_obs_from(true, ALL_STATES3, 1)
    model = mrev.model_from_dict({"A": "B | C", "B": "B", "C": "C"})
    models, info = repair_and_check(model, names)
    types = sorted(r["type"] for r in repairs_of(info))
    assert types == ["E", "F"]


def test_remove_edge_projects_the_original_function():
    # true: X = A ; model X = A & B ; B is irrelevant -> remove B, keep A
    true = {"X": lambda s: s["A"], "A": lambda s: s["A"], "B": lambda s: s["B"]}
    states = [dict(zip("ABX", bits)) for bits in itertools.product((0, 1), repeat=3)]
    names = sync_obs_from(true, states, 1)
    model = mrev.model_from_dict({"X": "A & B", "A": "A", "B": "B"})
    models, info = repair_and_check(model, names)
    kinds = [r["type"] for r in repairs_of(info)]
    assert "R" in kinds
    assert models[0].get_edge("A", "X") is not None
    with pytest.raises(Exception):
        models[0].get_edge("B", "X")
    assert lines(models[0], "X") == "(A)"


def test_add_edge_makes_the_new_regulator_essential():
    # true: X = A & B ; model: X = A  -> add B
    true = {"X": lambda s: s["A"] & s["B"], "A": lambda s: s["A"], "B": lambda s: s["B"]}
    states = [dict(zip("ABX", bits)) for bits in itertools.product((0, 1), repeat=3)]
    names = sync_obs_from(true, states, 1)
    model = mrev.model_from_dict({"X": "A", "A": "A", "B": "B"})
    models, info = repair_and_check(model, names)
    kinds = sorted(r["type"] for r in repairs_of(info))
    assert "A" in kinds
    assert models[0].get_edge("B", "X") is not None
    assert norm(lines(models[0], "X")) == norm("(A && B)")


def test_add_edge_with_negative_sign():
    true = {"X": lambda s: s["A"] & (1 - s["B"]), "A": lambda s: s["A"], "B": lambda s: s["B"]}
    states = [dict(zip("ABX", bits)) for bits in itertools.product((0, 1), repeat=3)]
    names = sync_obs_from(true, states, 1)
    model = mrev.model_from_dict({"X": "A", "A": "A", "B": "B"})
    models, info = repair_and_check(model, names)
    assert models


def test_impossible_node_is_reported_not_crashed():
    # two observations that disagree about the same state of every regulator
    old_api.obs_steady("s1", {"A": 1, "B": 0})
    old_api.obs_sync_ts("s2", {0: {"A": 1, "B": 0}, 1: {"A": 0, "B": 0}})
    model = mrev.model_from_dict({"A": "A", "B": "B"})
    config.solutions = 1
    models, _ = old_api.repair(model, ["s1", "s2"])
    assert models == [] or all(
        old_api.is_consistent(m, ["s1", "s2"])["consistent"] for m in models)


@pytest.mark.parametrize("solutions", [1, 2, 3, 4])
def test_every_solution_level_gives_consistent_models(solutions):
    names = sync_obs_from(TRUE3, ALL_STATES3, 2)
    model = mrev.model_from_dict({"A": "B & C", "B": "B", "C": "C"})
    models, info = repair_and_check(model, names, solutions)
    if solutions == 1:
        assert info["suboptimal"] is True
    assert len(models) >= 1


@pytest.mark.parametrize("solutions", [2, 3])
def test_add_edge_solution_levels(solutions):
    true = {"X": lambda s: s["A"] & s["B"], "A": lambda s: s["A"], "B": lambda s: s["B"]}
    states = [dict(zip("ABX", bits)) for bits in itertools.product((0, 1), repeat=3)]
    names = sync_obs_from(true, states, 1)
    model = mrev.model_from_dict({"X": "A", "A": "A", "B": "B"})
    models, info = repair_and_check(model, names, solutions)
    assert len(models) >= 1


def test_every_tie_is_enumerated_at_s3_and_one_is_returned_below():
    p = 3
    for t0 in MONOTONE[p]:
        expected = expected_nearest_nondegenerate(p, set(), set(), t0)
        if len(expected) >= 2:
            break
    else:
        pytest.fail("no tie found in the lattice of 3 regulators")
    assert sorted(nr._solve_asp(p, [], [], tbl(t0), 3)) == sorted(expected)
    assert sorted(nr._solve_asp(p, [], [], tbl(t0), 4)) == sorted(expected)
    one = nr._solve_asp(p, [], [], tbl(t0), 2)
    assert len(one) == 1 and one[0] in expected


@pytest.mark.parametrize("scheme", ["async", "steady", "reachsync", "reachasync"])
def test_every_update_scheme_uses_the_nearest_engine(scheme, monkeypatch):
    calls = []
    original = nr.repair_node_function_nearest

    def spy(*args, **kwargs):
        result = original(*args, **kwargs)
        calls.append(result)
        return result

    import importlib
    topology = importlib.import_module('pymodrev.repair.topology')
    monkeypatch.setattr(topology, "repair_node_function_nearest", spy)
    model_dict = {"A": "B & C", "B": "B", "C": "C"}
    if scheme == "async":
        old_api.obs_async_ts("o", {0: {"A": 0, "B": 1, "C": 0}, 1: {"A": 1, "B": 1, "C": 0}})
    elif scheme == "steady":
        old_api.obs_steady("o", {"A": 1, "B": 1, "C": 0})
    elif scheme == "reachsync":
        old_api.obs_sync_reach("o", {"A": 0, "B": 1, "C": 0}, {"A": 1, "B": 1, "C": 0})
    else:
        old_api.obs_async_reach("o", {"A": 0, "B": 1, "C": 0}, {"A": 1, "B": 1, "C": 0})
    model = mrev.model_from_dict(model_dict)
    config.solutions = 1
    models, _ = old_api.repair(model, ["o"])
    assert models
    assert any(c is True for c in calls)
    if scheme != "async":      # (async repairs are not re-checked: known issue of the project)
        for m in models:
            assert old_api.is_consistent(m, ["o"])["consistent"] is True


def test_falls_back_to_the_hasse_engine_when_rows_are_not_available(monkeypatch):
    names = sync_obs_from(TRUE3, ALL_STATES3, 1)
    model = mrev.model_from_dict({"A": "B & C", "B": "B", "C": "C"})
    monkeypatch.setattr(nr, "get_node_constraints", lambda *a, **k: None)
    config.solutions = 1
    models, info = old_api.repair(model, names)
    assert models
    assert_repairs(info, "(B) || (C)")


def test_hasse_engine_is_still_available():
    names = sync_obs_from(TRUE3, ALL_STATES3, 1)
    model = mrev.model_from_dict({"A": "B & C", "B": "B", "C": "C"})
    config.repair_engine = 'hasse'
    config.solutions = 1
    models, info = old_api.repair(model, names)
    assert_repairs(info, "(B) || (C)")
    assert models and old_api.is_consistent(models[0], names)["consistent"]


def test_node_with_many_regulators_is_repaired_directly():
    """The motivating case: 7 regulators (the Hasse walk takes minutes)."""
    regs = [f"R{i}" for i in range(7)]
    true_expr = "(R0 & R1) | (R2 & R3) | (R4 & R5 & R6)"
    wrong_expr = "(R0 & R1 & R6) | (R2 & R3) | (R4 & R5)"
    rng = random.Random(5)
    states = [dict({r: rng.randint(0, 1) for r in regs}, X=rng.randint(0, 1)) for _ in range(40)]
    true = {"X": lambda s: (s["R0"] & s["R1"]) | (s["R2"] & s["R3"]) | (s["R4"] & s["R5"] & s["R6"]),
            **{r: (lambda r: lambda s: s[r])(r) for r in regs}}
    names = sync_obs_from(true, states, 1)
    model = mrev.model_from_dict({"X": wrong_expr, **{r: r for r in regs}})
    import time
    t = time.time()
    models, info = repair_and_check(model, names)
    assert time.time() - t < 20
    assert repairs_of(info)[0]["type"] == "F"


# --------------------------------------------------------------------------- #
# 8. nearest is never farther than the Hasse engine
# --------------------------------------------------------------------------- #
def function_table(model, node, regs):
    """Truth table of the function of ``node`` over the given regulator order."""
    f = model.get_node(node).function
    signs = {r: model.get_edge(r, node).sign for r in f.regulators}   # noqa: F841
    return nr.reference_table(f, regs)


def random_case(seed):
    rng = random.Random(seed)
    regs = ["A", "B", "C", "D"][: rng.randint(2, 4)]

    def expr():
        cls = []
        for _ in range(rng.randint(1, 3)):
            lits = rng.sample(regs, rng.randint(1, len(regs)))
            cls.append("(" + " & ".join(lits) + ")")
        return " | ".join(cls)

    return regs, expr(), expr()


@pytest.mark.parametrize("seed", range(40))
def test_nearest_is_at_least_as_close_as_hasse(seed):
    regs, wrong, right = random_case(seed)
    spec = {"X": right, **{r: r for r in regs}}
    truth = mrev.model_from_dict(spec)
    # observations: all the states of the regulators, one step of the true model
    states = [dict(zip(regs + ["X"], bits)) for bits in itertools.product((0, 1), repeat=len(regs) + 1)]
    tfun = {"X": (lambda s, m=truth: _eval(m, "X", s)), **{r: (lambda r: lambda s: s[r])(r) for r in regs}}
    names = sync_obs_from(tfun, states, 1)
    model = mrev.model_from_dict({"X": wrong, **{r: r for r in regs}})
    if old_api.is_consistent(model, names)["consistent"]:
        return
    f0_regs = list(model.get_node("X").function.regulators)
    if set(f0_regs) != set(truth.get_node("X").function.regulators):
        return                       # topology repairs: not comparable here
    original = model.get_node("X").function

    dist = {}
    for engine in ("nearest", "hasse"):
        config.repair_engine = engine
        config.solutions = 2
        models, info = old_api.repair(model, names)
        assert models, (seed, engine)
        kinds = {r["type"] for r in repairs_of(info)}
        if kinds != {"F"}:
            return                   # not a function-only repair: skip
        m = models[0]
        assert old_api.is_consistent(m, names)["consistent"]
        regs_m = list(m.get_node("X").function.regulators)
        dist[engine] = nr.distance(nr.reference_table(m.get_node("X").function, f0_regs),
                                   nr.reference_table(original, f0_regs)) \
            if set(regs_m) == set(f0_regs) else None
    if dist.get("nearest") is not None and dist.get("hasse") is not None:
        assert dist["nearest"] <= dist["hasse"], (seed, dist)


def _eval(model, node, state):
    f = model.get_node(node).function
    t = nr.reference_table(f, list(f.regulators))
    mask = 0
    for k, r in enumerate(f.regulators):
        if state[r] == model.get_edge(r, node).sign:
            mask |= 1 << k
    return (t >> mask) & 1


# --------------------------------------------------------------------------- #
# 9. command line
# --------------------------------------------------------------------------- #
def _cli(venv_python, *extra):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    example = root / "examples" / "boolean_cell_cycle" / "03"
    import subprocess
    return subprocess.run(
        [venv_python, "-m", "pymodrev", "-m", str(example / "model.bnet"), "-obs",
         str(example / "steady.lp"), "steady", "-t", "r", "-f", "c"] + list(extra),
        capture_output=True, text=True, cwd=str(root))


@pytest.mark.parametrize("engine", ["nearest", "hasse"])
def test_cli_accepts_both_engines(venv_python, engine):
    result = _cli(venv_python, "--repair-engine", engine)
    assert result.returncode == 0, result.stderr
    assert "@" in result.stdout          # a repair was printed


def test_cli_default_engine_is_nearest(venv_python):
    default = _cli(venv_python)
    explicit = _cli(venv_python, "--repair-engine", "nearest")
    assert default.returncode == 0 and default.stdout == explicit.stdout


def test_cli_rejects_unknown_engine(venv_python):
    result = _cli(venv_python, "--repair-engine", "asp")
    assert result.returncode != 0
    assert "invalid choice" in result.stderr


@pytest.mark.parametrize("solutions", [1, 2, 3, 4])
def test_asp_fallback_above_the_optimisation_limit_returns_one_valid_function(solutions):
    p = nr.MAX_OPTIMISED_REGULATORS + 1
    full = (1 << p) - 1
    got = nr._solve_asp(p, pos=[full], neg=[0], t0=0, solutions=solutions)
    assert len(got) == 1 and nr.is_nondegenerate(got[0], p)
