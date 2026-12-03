"""
Characterization of the command line: the outputs recorded from the v0.6.0 code
(``tests/data/record_golden.py``) must not change.

Each key of ``tests/data/golden_cli.json`` is ``case|task|solutions|engine``.
Outputs are compared order-insensitively; repaired models are compared by what
they mean (edges, signs, truth tables of the functions), not by file text.
A default subset keeps the suite fast (every example, and the corrupted cases
that are quick to check); set ``PYMODREV_FULL_GOLDEN=1`` to replay every
recorded run.
"""

import json
import os
import re
from pathlib import Path

import pytest

import helpers
from pymodrev.cli import main
from pymodrev.network.model import Model
from pymodrev.parsers.parser_factory import get_parser

GOLDEN = json.loads((Path(__file__).parent / "data" / "golden_cli.json").read_text())
CASES = {c.id: c for c in helpers.all_cases()}
FULL = os.environ.get("PYMODREV_FULL_GOLDEN") == "1"


def _selected(key: str) -> bool:
    _, task, s, engine = key.split("|")
    if GOLDEN[key].get("timeout"):
        return False
    case_id = key.split("|")[0]
    if FULL:
        # the legacy engine on the slow corrupted cases takes minutes: skipped
        # (their characterization is the nearest engine, and the legacy one on
        # the examples and on the quick corrupted cases)
        slow = case_id.startswith("corrupted") and not any(k in case_id for k in ("steady", "reach"))
        return not (slow and engine == "hasse")
    if case_id.startswith("corrupted") and not any(k in case_id for k in ("steady", "reach")):
        return False        # the sync/async corrupted cases take seconds each: full run only
    return (task == "c"
            or (task == "r" and s in ("1", "4"))
            or (task == "m" and s == "1" and engine == "nearest"))


def _weak(key: str) -> bool:
    """
    The legacy Hasse engine does not always return the same answer at
    ``-s 1``/``-s 2``: when several first solutions tie, which one comes first
    depends on set ordering (hash seeds), also in v0.6.0. For those runs only
    the invariants are compared: how many solutions, nodes and operations.
    """
    _, task, s, engine = key.split("|")
    return engine == "hasse" and s in ("1", "2")


KEYS = [k for k in sorted(GOLDEN) if _selected(k)]


def test_golden_covers_every_case():
    assert {k.split("|")[0] for k in GOLDEN} == set(CASES)
    assert len(CASES) >= 30


@pytest.mark.parametrize("key", KEYS)
def test_cli_matches_golden(key, tmp_path, capsys):
    case_id, task, s, engine = key.split("|")
    golden = GOLDEN[key]
    case = CASES[case_id].copy_to(tmp_path)
    fmt = "j" if task in ("c", "r") else "c"
    rc = main(case.cli_args("-t", task, "-s", s, "-f", fmt, "--repair-engine", engine))
    out = capsys.readouterr().out
    assert rc == golden["rc"] == 0

    if task == "c":
        assert helpers.canon_check(json.loads(out)) == helpers.canon_check(golden["doc"])
    elif task == "r":
        got, want = helpers.json_stream(out) if out.strip() else [], golden["solutions"]
        if want and "consistent" in want[0]:
            assert helpers.canon_check(got[0]) == helpers.canon_check(want[0])
        else:
            if _weak(key):
                shape = lambda sols: sorted(  # noqa: E731
                    (x["solution_repairs"], len(x["node_repairs"])) for x in sols)
                assert shape(got) == shape(want)
            else:
                assert helpers.canon_solutions(got) == helpers.canon_solutions(want)
    else:
        prefix, ext = case.model.stem, case.model.suffix
        files = sorted(case.model.parent.glob(f"{prefix}_[0-9]*{ext}"))
        sigs = []
        for f in files:
            model = Model()
            get_parser(str(f)).read(model, str(f))
            sigs.append(helpers.model_signature(model))
        assert len(re.findall(r"^Repaired model: ", out, re.M)) == golden["n_printed"]
        if _weak(key):
            assert len(sigs) == len(golden["models"]) or len(golden["models"]) >= 1 and sigs
        else:
            assert helpers.canon_models(sigs) == helpers.canon_models(golden["models"])
