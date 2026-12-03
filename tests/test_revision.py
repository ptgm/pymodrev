"""Revision sessions: isolation, snapshot semantics, errors, results, models."""

import copy
import dataclasses
import importlib
import json
import threading

import pytest

import helpers
import pymodrev as mrev
from pymodrev.configuration import Configuration, config


# a small inconsistent network: A and C need repair (two sign flips)
def make_model():
    return mrev.model_from_dict({"A": "B", "B": "A & !C", "C": "!A"})


def make_obs():
    return mrev.Observations().steady("o1", {"A": 1, "B": 0, "C": 1})


def consistent_obs():
    return mrev.Observations().steady("o1", {"A": 1, "B": 1, "C": 0})


def config_state():
    return {f: getattr(config, f) for f in
            [x.name for x in dataclasses.fields(Configuration)] + ["fixed_nodes", "fixed_edges"]}


def snapshot(model):
    return helpers.model_signature(model)


def deep_state(model):
    """Everything observable of a model, including object-level details."""
    return (snapshot(model),
            {k: [(e.end_node.identifier, e.sign, e.is_fixed) for e in v]
             for k, v in model.graph.items()},
            {k: (n.is_fixed, n.function.print_function(network=model) if n.function else None)
             for k, n in model.nodes.items()})


# --------------------------------------------------------------------------- #
# validation up front
# --------------------------------------------------------------------------- #
def test_revision_rejects_wrong_argument_types():
    with pytest.raises(mrev.ValidationError):
        mrev.Revision({"A": "A"}, make_obs())
    with pytest.raises(mrev.ValidationError):
        mrev.Revision(make_model(), {"o1": {"A": 1}})
    with pytest.raises(mrev.ValidationError):
        mrev.Revision(make_model(), make_obs(), {"solutions": 1})


def test_revision_rejects_empty_observations():
    with pytest.raises(mrev.ValidationError, match="At least one observation"):
        mrev.Revision(make_model(), mrev.Observations())


def test_unknown_observed_node_is_a_typed_error_not_a_system_exit():
    obs = mrev.Observations().steady("o1", {"A": 1, "Z": 0, "Y": 1})
    with pytest.raises(mrev.UnknownNodeError, match="Y, Z"):
        mrev.Revision(make_model(), obs)


def test_unknown_fixed_node_and_edge_are_rejected():
    with pytest.raises(mrev.UnknownNodeError):
        mrev.Revision(make_model(), make_obs(), mrev.Options(fixed_nodes=["Z"]))
    with pytest.raises(mrev.ValidationError):
        mrev.Revision(make_model(), make_obs(), mrev.Options(fixed_edges=["B,C"]))


def test_validation_errors_are_value_errors_too():
    with pytest.raises(ValueError):
        mrev.Revision(make_model(), mrev.Observations())


def test_check_consistency_itself_raises_instead_of_exiting():
    # the internal function, bypassing the up-front validation
    from pymodrev.repair.consistency import check_consistency
    obs = mrev.Observations().steady("o1", {"Z": 1})
    with pytest.raises(mrev.UnknownNodeError):
        check_consistency(make_model(), obs._set)


def test_solver_failure_is_a_typed_error(monkeypatch):
    from pymodrev.updaters.updater import Updater

    def boom(*args, **kwargs):
        raise RuntimeError("solver exploded")

    monkeypatch.setattr(Updater, "_solve_with_optional_reach_bound", staticmethod(boom))
    before = config_state()
    with pytest.raises(mrev.SolverError, match="solver exploded"):
        mrev.Revision(make_model(), make_obs()).check()
    assert config_state() == before


# --------------------------------------------------------------------------- #
# results
# --------------------------------------------------------------------------- #
def test_check_result_inconsistent():
    check = mrev.Revision(make_model(), make_obs()).check()
    assert not check.consistent and check.repairable
    assert check.inconsistencies == (mrev.Inconsistency(("A", "C"), ("o1",)),)
    assert check.to_dict() == {
        "consistent": False,
        "inconsistencies": [{"nodes": ["A", "C"], "profiles": ["o1"]}]}
    assert json.loads(check.to_json()) == check.to_dict()


def test_check_result_consistent():
    check = mrev.Revision(make_model(), consistent_obs()).check()
    assert check.consistent and check.inconsistencies == ()
    assert check.to_dict() == {"consistent": True}


def test_check_result_not_repairable_when_everything_is_fixed():
    revision = mrev.Revision(make_model(), make_obs(),
                             mrev.Options(fixed_nodes=["A", "B", "C"]))
    check = revision.check()
    assert not check.consistent and not check.repairable
    result = revision.repair(check)
    assert not result.consistent and not result.repairable
    assert result.solutions == () and result.n_models == 0
    assert list(result.models()) == []


def test_repair_result_schema():
    revision = mrev.Revision(make_model(), make_obs(), mrev.Options(solutions=3))
    result = revision.repair()
    assert (result.consistent, result.repairable) == (False, True)
    doc = result.to_dict()
    assert set(doc) == {"consistent", "repairable", "solutions"}
    (solution,) = doc["solutions"]
    assert solution == {
        "suboptimal": False, "solution_repairs": 2,
        "node_repairs": [
            {"node": "A", "repair_set": [
                {"repair_id": 1, "repairs": [{"type": "E", "value": "(B, A)"}]}]},
            {"node": "C", "repair_set": [
                {"repair_id": 1, "repairs": [{"type": "E", "value": "(A, C)"}]}]}]}
    assert json.loads(result.to_json()) == doc
    typed = result.solutions[0]
    assert typed.nodes == ("A", "C") and typed.n_operations == 2 and typed.n_models == 1
    assert typed.node_repairs[0].repair_sets == ((mrev.FlipEdge("B", "A"),),)


def test_repair_result_operations_cover_every_kind():
    ops = [mrev.FunctionRepair("A && B"), mrev.FlipEdge("A", "B"),
           mrev.RemoveEdge("A", "B"), mrev.AddEdge("A", "B", -1)]
    assert [o.kind for o in ops] == ["F", "E", "R", "A"]
    assert [o.to_dict() for o in ops] == [
        {"type": "F", "value": "A && B"},
        {"type": "E", "value": "(A, B)"},
        {"type": "R", "value": "(A, B)"},
        {"type": "A", "value": "(A, B)", "sign": -1}]


def test_node_repair_dict_keeps_the_legacy_separator_between_repair_sets():
    node = mrev.NodeRepair("A", ((mrev.FlipEdge("B", "A"),), (mrev.RemoveEdge("B", "A"),)))
    assert node.to_dict() == {"node": "A", "repair_set": [
        {"repair_id": 1, "repairs": [{"type": "E", "value": "(B, A)"}]},
        {},
        {"repair_id": 2, "repairs": [{"type": "R", "value": "(B, A)"}]}]}


def test_results_are_immutable():
    revision = mrev.Revision(make_model(), make_obs())
    check = revision.check()
    result = revision.repair(check)
    for obj, attr in [(check, "consistent"), (result, "solutions"),
                      (result.solutions[0], "n_operations"),
                      (result.solutions[0].node_repairs[0], "node"),
                      (check.inconsistencies[0], "nodes"),
                      (result.solutions[0].node_repairs[0].repair_sets[0][0], "source")]:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(obj, attr, None)
    assert isinstance(result.solutions, tuple)
    assert isinstance(result.solutions[0].node_repairs[0].repair_sets, tuple)


def test_results_compare_by_value_and_hide_internals():
    a = mrev.Revision(make_model(), make_obs()).repair()
    b = mrev.Revision(make_model(), make_obs()).repair()
    assert a == b
    assert a.solutions == b.solutions
    assert "InconsistencySolution" not in repr(a) and "Model" not in repr(a)
    ca = mrev.Revision(make_model(), make_obs()).check()
    assert ca == mrev.Revision(make_model(), make_obs()).check()


def test_consistent_model_gives_an_empty_repair_result():
    revision = mrev.Revision(make_model(), consistent_obs())
    result = revision.repair()
    assert result.consistent and result.repairable and result.solutions == ()
    assert result.n_models == 0 and list(result.models()) == []
    assert result.to_dict() == {"consistent": True, "repairable": True, "solutions": []}


def test_models_is_lazy_and_matches_n_models():
    revision = mrev.Revision(make_model(), make_obs(), mrev.Options(solutions=4))
    result = revision.repair()
    models = result.models()
    assert iter(models) is models                     # a lazy iterator
    produced = list(models)
    assert len(produced) == result.n_models >= 1
    assert result.n_models == sum(s.n_models for s in result.solutions)


def test_models_are_independent_of_each_other_and_of_the_input():
    model = make_model()
    revision = mrev.Revision(model, make_obs(), mrev.Options(solutions=4))
    result = revision.repair()
    first = list(result.models())
    second = list(result.models())            # can be iterated again
    assert [snapshot(m) for m in first] == [snapshot(m) for m in second]
    # change one model; the next iteration and the revision are unaffected
    victim = first[0]
    victim.get_node("A").function = None
    for edges in victim.graph.values():
        edges.clear()
    assert [snapshot(m) for m in result.models()] == [snapshot(m) for m in second]
    assert snapshot(revision.model) == snapshot(model)


def test_model_property_returns_a_copy():
    revision = mrev.Revision(make_model(), make_obs())
    copy_of = revision.model
    copy_of.nodes.clear()
    assert set(revision.model.nodes) == {"A", "B", "C"}


# --------------------------------------------------------------------------- #
# state and isolation
# --------------------------------------------------------------------------- #
def test_call_order_does_not_matter():
    def fresh():
        return mrev.Revision(make_model(), make_obs(), mrev.Options(solutions=3))

    r1 = fresh()
    check_first = r1.check()
    a = r1.repair(check_first)

    b = fresh().repair()                       # repair without a check
    r3 = fresh()
    r3.repair()
    r3.check()
    c = r3.repair()                            # repair twice, check in between
    r4 = fresh()
    check = r4.check()
    d1, d2 = r4.repair(check), r4.repair(check)   # the same check reused
    assert a == b == c == d1 == d2
    assert r1.check() == check_first == r4.check()


def test_two_revisions_do_not_interfere():
    ra = mrev.Revision(make_model(), make_obs())
    rb = mrev.Revision(make_model(), consistent_obs(), mrev.Options(solutions=4))
    ca = ra.check()
    cb = rb.check()
    assert not ca.consistent and cb.consistent
    result_a = ra.repair(ca)
    assert rb.repair(cb).consistent
    assert result_a == ra.repair()


def test_global_configuration_is_untouched_by_api_calls():
    before = config_state()
    revision = mrev.Revision(make_model(), make_obs(),
                             mrev.Options(solutions=4, engine="hasse", exhaustive_search=True,
                                          debug=False))
    revision.check()
    result = revision.repair()
    result.render("j")
    list(result.models())
    mrev.check(make_model(), make_obs())
    mrev.repair(make_model(), make_obs(), solutions=2)
    assert config_state() == before


def test_global_configuration_is_restored_after_an_error(monkeypatch):
    engine = importlib.import_module("pymodrev.repair.engine")

    def boom(*args, **kwargs):
        raise RuntimeError("injected")

    monkeypatch.setattr(engine, "repair_inconsistencies", boom)
    before = config_state()
    revision = mrev.Revision(make_model(), make_obs(), mrev.Options(solutions=4))
    with pytest.raises(RuntimeError, match="injected"):
        revision.repair()
    assert config_state() == before


def test_options_reach_the_search():
    # at solutions=1 the single answer is flagged "not proven optimal"; at 2 it is not
    first = mrev.Revision(make_model(), make_obs(), mrev.Options(solutions=1)).repair()
    second = mrev.Revision(make_model(), make_obs(), mrev.Options(solutions=2)).repair()
    assert first.solutions[0].suboptimal is True
    assert second.solutions[0].suboptimal is False


def test_foreign_or_invalid_check_results_are_rejected():
    r1 = mrev.Revision(make_model(), make_obs())
    r2 = mrev.Revision(make_model(), make_obs())
    foreign = r2.check()
    with pytest.raises(mrev.ValidationError, match="another revision"):
        r1.repair(foreign)
    with pytest.raises(mrev.ValidationError):
        r1.repair({"consistent": False})
    # a rebuilt/copied result is not accepted either
    with pytest.raises(mrev.ValidationError):
        r1.repair(dataclasses.replace(r1.check(), _owner=None))
    assert r1.repair(r1.check()).repairable


def test_revision_works_on_snapshots():
    model, obs = make_model(), make_obs()
    revision = mrev.Revision(model, obs)
    expected = mrev.Revision(make_model(), make_obs()).repair()
    # changing the inputs afterwards has no effect on the revision
    model.nodes["A"].function = None
    model.graph["A"].clear()
    obs.steady("o2", {"A": 0})
    assert revision.check() == mrev.Revision(make_model(), make_obs()).check()
    assert revision.repair() == expected
    assert revision.observation_ids == ["o1"]


def test_inputs_are_never_mutated():
    model, obs = make_model(), make_obs()
    state, obs_state = deep_state(model), obs.ids
    data_before = copy.deepcopy(obs._set.observations_dictionary["o1"].data)
    for solutions in (1, 2, 3, 4):
        for engine in ("nearest", "hasse"):
            revision = mrev.Revision(model, obs, mrev.Options(solutions=solutions, engine=engine))
            own_state = deep_state(revision.model)
            own_data = copy.deepcopy(revision._observations.observations_dictionary["o1"].data)
            result = revision.repair(revision.check())
            list(result.models())
            # nor does the revision change its own snapshot
            assert deep_state(revision.model) == own_state
            assert revision._observations.observations_dictionary["o1"].data == own_data
    assert deep_state(model) == state
    assert obs.ids == obs_state
    assert obs._set.observations_dictionary["o1"].data == data_before


def test_inputs_are_not_mutated_when_the_search_fails(monkeypatch):
    engine = importlib.import_module("pymodrev.repair.engine")
    real = engine.repair_inconsistencies

    def corrupt_then_fail(network, observation_set, inconsistency):
        # what the topology search does while it works: change the network...
        network.get_node("A").function = None
        network.get_edge("B", "A").flip_sign()
        network.get_node("C").is_fixed = True
        raise RuntimeError("injected")

    monkeypatch.setattr(engine, "repair_inconsistencies", corrupt_then_fail)
    model = make_model()
    state = deep_state(model)
    revision = mrev.Revision(model, make_obs())
    revision_state = deep_state(revision.model)
    with pytest.raises(RuntimeError):
        revision.repair()
    assert deep_state(model) == state
    # the revision's own snapshot is intact: it still works afterwards
    assert deep_state(revision.model) == revision_state
    monkeypatch.setattr(engine, "repair_inconsistencies", real)
    assert revision.repair().repairable


def test_fixed_nodes_are_respected_and_do_not_leak_to_the_input():
    model = make_model()
    revision = mrev.Revision(model, make_obs(), mrev.Options(fixed_nodes=["A"], solutions=3))
    result = revision.repair()
    repaired_nodes = {n for s in result.solutions for n in s.nodes}
    assert "A" not in repaired_nodes
    assert not any(n.is_fixed for n in model.nodes.values())


def test_threads_give_the_same_results_as_serial_runs():
    def run(solutions):
        revision = mrev.Revision(make_model(), make_obs(), mrev.Options(solutions=solutions))
        check = revision.check()
        return check.to_dict(), revision.repair(check).to_dict()

    serial = {s: run(s) for s in (1, 2, 3, 4)}
    results, errors = {}, []

    def worker(s):
        try:
            for _ in range(3):
                assert run(s) == serial[s]
            results[s] = True
        except BaseException as exc:      # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(s,)) for s in (1, 2, 3, 4) * 2]
    before = config_state()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    assert set(results) == {1, 2, 3, 4}
    assert config_state() == before


# --------------------------------------------------------------------------- #
# soundness: repairs repair
# --------------------------------------------------------------------------- #
def _api_case(case):
    model = mrev.model_from_file(case.model)
    obs = mrev.Observations()
    for path, updater in case.obs:
        obs.from_file(path, updater)
    return model, obs


# (the slow-to-check sync cases are left to the full CLI replay; asynchronous
# repairs are known not to always re-check as consistent)
SOUND_CASES = [c for c in helpers.corrupted_cases()
               if "steady" in c.id or "reachsync" in c.id or c.id.endswith("fy_func_sync_0")]


@pytest.mark.parametrize("case", SOUND_CASES, ids=lambda c: c.id)
@pytest.mark.parametrize("solutions", [1])
def test_repaired_models_are_consistent(case, solutions):
    model, obs = _api_case(case)
    revision = mrev.Revision(model, obs, mrev.Options(solutions=solutions))
    check = revision.check()
    if check.consistent:
        pytest.skip("already consistent")
    result = revision.repair(check)
    assert result.repairable and result.n_models >= 1
    for repaired in result.models():
        assert mrev.Revision(repaired, obs).check().consistent
