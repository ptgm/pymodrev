"""Building blocks of the API: models, observations, options, one-shot helpers."""

import pytest

import pymodrev as mrev
from pymodrev.network.exceptions import EdgeNotFoundError


# --------------------------------------------------------------------------- #
# models
# --------------------------------------------------------------------------- #
def test_model_from_dict_simplifies_expression_and_builds_edges():
    model = mrev.model_from_dict({"A": "B | (B & C)", "B": "A", "C": "C"})

    assert set(model.nodes.keys()) == {"A", "B", "C"}
    assert model.get_edge("B", "A").sign == 1
    with pytest.raises(EdgeNotFoundError):
        model.get_edge("C", "A")


def test_model_from_dict_coerces_bool_and_int_constants():
    model = mrev.model_from_dict({"A": True, "B": 0})

    assert set(model.nodes.keys()) == {"A", "B"}
    # Constant true is encoded through positive autoregulation.
    assert model.get_edge("A", "A").sign == 1
    # Constant false should not introduce regulators.
    with pytest.raises(EdgeNotFoundError):
        model.get_edge("B", "B")


@pytest.mark.parametrize("definition", [{}, [], "A", None, {"": "A"}, {1: "A"}])
def test_model_from_dict_rejects_invalid_definitions(definition):
    with pytest.raises(mrev.ValidationError):
        mrev.model_from_dict(definition)


def test_model_from_dict_reports_invalid_expression():
    with pytest.raises(mrev.PyModRevError):
        mrev.model_from_dict({"A": "B &&& (("})


def test_model_to_file_round_trips_to_bnet(tmp_path):
    model = mrev.model_from_dict({"A": "B", "B": "A"})
    out_file = tmp_path / "nested" / "model.bnet"

    mrev.model_to_file(model, out_file)

    loaded = mrev.model_from_file(out_file)
    assert set(loaded.nodes.keys()) == {"A", "B"}
    assert loaded.get_edge("B", "A").sign == 1
    assert loaded.get_edge("A", "B").sign == 1


def test_model_to_file_refuses_to_overwrite_unless_asked(tmp_path):
    model = mrev.model_from_dict({"A": "B", "B": "A"})
    other = mrev.model_from_dict({"A": "!B", "B": "A"})
    path = tmp_path / "m.bnet"
    mrev.model_to_file(model, path)

    with pytest.raises(FileExistsError):
        mrev.model_to_file(other, path)
    assert mrev.model_from_file(path).get_edge("B", "A").sign == 1   # untouched

    mrev.model_to_file(other, path, overwrite=True)
    assert mrev.model_from_file(path).get_edge("B", "A").sign == 0 or \
        mrev.model_from_file(path).get_edge("B", "A").sign == -1


def test_model_from_file_errors_are_typed(tmp_path):
    with pytest.raises(mrev.ParseError):
        mrev.model_from_file(tmp_path / "missing.bnet")
    bad = tmp_path / "bad.bnet"
    bad.write_text("this is not a model @@@\n")
    with pytest.raises(mrev.ParseError):
        mrev.model_from_file(bad)


# --------------------------------------------------------------------------- #
# observations
# --------------------------------------------------------------------------- #
def test_observations_are_independent_containers():
    a, b = mrev.Observations(), mrev.Observations()
    a.steady("o1", {"A": 1})
    assert a.ids == ["o1"] and "o1" in a and len(a) == 1
    assert b.ids == [] and len(b) == 0
    b.steady("o1", {"A": 0})          # the same id in another container is fine
    assert list(a) == ["o1"]


def test_observations_methods_chain_and_report_nodes():
    obs = (mrev.Observations()
           .steady("s", {"A": 1, "B": 0})
           .notsteady("n", {"C": 1})
           .sync_ts("t", {0: {"A": 1}, 1: {"A": 0}})
           .async_ts("u", {0: {"B": 1}})
           .sync_reach("r", {"A": 1}, {"A": 0})
           .async_reach("q", {"A": 1}, {"B": 0}))
    assert obs.ids == ["s", "n", "t", "u", "r", "q"]
    assert obs.nodes() == {"A", "B", "C"}


def test_observations_copy_is_independent():
    obs = mrev.Observations().steady("o1", {"A": 1})
    clone = obs.copy()
    clone.steady("o2", {"A": 0})
    assert obs.ids == ["o1"] and clone.ids == ["o1", "o2"]


@pytest.mark.parametrize("value, expected", [
    (1, 1), (0, 0), (True, 1), (False, 0),
    ("1", 1), ("0", 0), ("yes", 1), ("No", 0), ("T", 1), ("f", 0)])
def test_observation_values_are_coerced(value, expected):
    obs = mrev.Observations().steady("o", {"A": value})
    data = obs._set.observations_dictionary["o"].data
    assert data == [("o", None, "A", expected)]


@pytest.mark.parametrize("value", [None, "", "NA", "n/a", "nan", "*", "-"])
def test_no_restriction_values_are_skipped(value):
    obs = mrev.Observations().steady("o", {"A": 1, "B": value})
    assert obs.nodes() == {"A"}


@pytest.mark.parametrize("value", [2, -1, 0.5, "maybe", [1], {}, 1.0])
def test_non_binary_values_are_rejected(value):
    with pytest.raises(mrev.ValidationError, match="non-binary"):
        mrev.Observations().steady("o", {"A": value})


def test_observation_with_no_data_is_rejected():
    with pytest.raises(mrev.ValidationError, match="no data"):
        mrev.Observations().steady("o", {"A": "NA"})
    with pytest.raises(mrev.ValidationError, match="no data"):
        mrev.Observations().steady("o", {})


def test_duplicate_observation_id_is_rejected_and_leaves_container_unchanged():
    obs = mrev.Observations().steady("o", {"A": 1})
    with pytest.raises(mrev.ValidationError, match="Duplicated"):
        obs.sync_ts("o", {0: {"A": 1}})
    assert obs.ids == ["o"]


@pytest.mark.parametrize("bad_id", ["", "  ", None, 3])
def test_invalid_observation_id_is_rejected(bad_id):
    with pytest.raises(mrev.ValidationError):
        mrev.Observations().steady(bad_id, {"A": 1})


@pytest.mark.parametrize("data", [{"0": {"A": 1}}, {-1: {"A": 1}}, {True: {"A": 1}},
                                  {1.5: {"A": 1}}, {0: 1}, {"A": 1}, [], None])
def test_time_series_reject_invalid_data(data):
    with pytest.raises(mrev.ValidationError):
        mrev.Observations().sync_ts("t", data)


def test_steady_rejects_non_mapping_state():
    with pytest.raises(mrev.ValidationError):
        mrev.Observations().steady("o", [("A", 1)])
    with pytest.raises(mrev.ValidationError):
        mrev.Observations().steady("o", {"": 1})


def test_observations_from_file_validates_updater_and_path(tmp_path):
    with pytest.raises(mrev.ValidationError, match="Updater"):
        mrev.Observations().from_file("whatever.lp", "nope")
    with pytest.raises(mrev.ParseError):
        mrev.Observations().from_file(tmp_path / "missing.lp", "steady")


def test_observations_from_file_reads_a_file(tmp_path):
    path = tmp_path / "steady.csv"
    path.write_text("ID,A,B\nobs1,1,0\n")
    obs = mrev.Observations().from_file(path, "steady")
    assert obs.ids == ["obs1"] and obs.nodes() == {"A", "B"}
    with pytest.raises(mrev.ValidationError, match="Duplicated"):
        obs.from_file(path, "steady")


# --------------------------------------------------------------------------- #
# options
# --------------------------------------------------------------------------- #
def test_options_defaults():
    o = mrev.Options()
    assert (o.solutions, o.engine, o.exhaustive_search) == (1, "nearest", False)
    assert o.fixed_nodes == () and o.fixed_edges == ()


def test_options_are_frozen_and_comparable():
    o = mrev.Options(solutions=2)
    with pytest.raises(Exception):
        o.solutions = 3
    assert mrev.Options(solutions=2) == o


@pytest.mark.parametrize("kwargs", [
    {"solutions": 0}, {"solutions": 5}, {"solutions": "1"}, {"solutions": True},
    {"solutions": 1.0}, {"engine": "fast"}, {"engine": None},
    {"exhaustive_search": 1}, {"debug": "yes"},
    {"fixed_nodes": "A"}, {"fixed_nodes": [1]}, {"fixed_nodes": [""]},
    {"fixed_edges": "A,B"}, {"fixed_edges": ["A"]}, {"fixed_edges": ["A,B,C"]},
    {"fixed_edges": [("A", "")]}, {"fixed_edges": [3]}])
def test_options_reject_invalid_values(kwargs):
    with pytest.raises(mrev.ConfigurationError):
        mrev.Options(**kwargs)


def test_options_normalise_fixed_nodes_and_edges():
    o = mrev.Options(fixed_nodes=["A", "B"], fixed_edges=["A,B", "C;D", "E:F", ("G", "H")])
    assert o.fixed_nodes == ("A", "B")
    assert o.fixed_edges == (("A", "B"), ("C", "D"), ("E", "F"), ("G", "H"))
    assert hash(o) == hash(mrev.Options(fixed_nodes=("A", "B"), fixed_edges=o.fixed_edges))


# --------------------------------------------------------------------------- #
# one-shot helpers
# --------------------------------------------------------------------------- #
def test_check_helper():
    model = mrev.model_from_dict({"A": "A"})
    obs = mrev.Observations().steady("o", {"A": 0})
    result = mrev.check(model, obs)
    assert isinstance(result, mrev.ConsistencyResult) and result.consistent


def test_repair_helper_with_keywords_and_options():
    model = mrev.model_from_dict({"A": "A"})
    obs = mrev.Observations().notsteady("o", {"A": 0})

    by_keywords = mrev.repair(model, obs, solutions=3, engine="nearest")
    by_options = mrev.repair(model, obs, options=mrev.Options(solutions=3))
    assert by_keywords.repairable and by_keywords.solutions
    assert by_keywords.to_dict() == by_options.to_dict()


def test_helpers_reject_conflicting_or_unknown_settings():
    model = mrev.model_from_dict({"A": "A"})
    obs = mrev.Observations().steady("o", {"A": 0})
    with pytest.raises(mrev.ValidationError):
        mrev.check(model, obs, options=mrev.Options(), solutions=2)
    with pytest.raises(mrev.ValidationError):
        mrev.check(model, obs, speed="fast")
    with pytest.raises(mrev.ConfigurationError):
        mrev.check(model, obs, solutions=9)


def test_public_names():
    for name in mrev.__all__:
        assert hasattr(mrev, name), name
    assert not hasattr(mrev, "clear_obs")      # the module-level registry is gone
    assert not hasattr(mrev, "obs_steady")
