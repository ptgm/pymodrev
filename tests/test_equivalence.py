"""
The command line and the API must give the same answers: they run the same
search, so for every case the verdict, the repairs (JSON of ``-f j`` against
``RepairResult.to_dict()``) and the repaired models must agree.

The default matrix is every example at ``-s 3`` and the corrupted cases that are
quick to check at ``-s 1``, with the nearest engine; ``PYMODREV_FULL_GOLDEN=1`` adds the other
solution levels and the legacy engine on the examples, and the slow
corrupted cases at ``-s 1``.
"""

import json
import os
import re

import pytest

import helpers
import pymodrev as mrev
from pymodrev.cli import main
from pymodrev.network.model import Model
from pymodrev.parsers.parser_factory import get_parser

FULL = os.environ.get("PYMODREV_FULL_GOLDEN") == "1"
CASES = helpers.all_cases()
# the corrupted cases (a model with many observations) can take seconds to a
# minute per run (the ASP consistency stage, whatever the engine): by default
# only the quick ones run, with the fastest setting
def quick(case):
    """Examples, and the corrupted cases that are quick to check."""
    return case.id.startswith("examples") or any(k in case.id for k in ("steady", "reach"))


MATRIX = [(c, 1 if c.id.startswith("corrupted") else 3, "nearest")
          for c in CASES if quick(c)]
if FULL:
    # The two paths run the same search, so the full matrix does not need every
    # combination on the slow cases: every example at every level with both
    # engines, the corrupted cases only at -s 1 with the nearest engine (the
    # ASP consistency stage takes seconds to minutes there, whatever the
    # level), and the quick corrupted ones also with the legacy engine.
    MATRIX = []
    for c in CASES:
        if c.id.startswith("examples"):
            MATRIX += [(c, s, e) for s in (1, 2, 3, 4) for e in ("nearest", "hasse")]
        else:
            MATRIX.append((c, 1, "nearest"))
            if quick(c):
                MATRIX.append((c, 1, "hasse"))


def api_revision(case, solutions, engine):
    model = mrev.model_from_file(case.model)
    obs = mrev.Observations()
    for path, updater in case.obs:
        obs.from_file(path, updater)
    return mrev.Revision(model, obs, mrev.Options(solutions=solutions, engine=engine))


def written_models(local):
    files = sorted(local.model.parent.glob(f"{local.model.stem}_[0-9]*{local.model.suffix}"))
    out = []
    for f in files:
        model = Model()
        get_parser(str(f)).read(model, str(f))
        out.append(helpers.model_signature(model))
    return out


@pytest.mark.parametrize("case, solutions, engine", MATRIX,
                         ids=lambda v: v.id if hasattr(v, "id") else str(v))
def test_cli_and_api_agree(case, solutions, engine, tmp_path, capsys):
    revision = api_revision(case, solutions, engine)
    check = revision.check()
    result = revision.repair(check)

    common = ["-s", str(solutions), "--repair-engine", engine]
    local = case.copy_to(tmp_path)

    # 1. the verdict (the small corrupted cases take seconds per run: they only
    # compare the models)
    thorough = case.id.startswith("examples")
    if thorough:
        assert main(local.cli_args("-t", "c", "-f", "j", *common)) == 0
        cli_check = json.loads(capsys.readouterr().out)
        assert helpers.canon_check(cli_check) == helpers.canon_check(check.to_dict())
        assert check.consistent == cli_check["consistent"]
    if check.consistent:
        assert result.consistent and result.solutions == ()
        return

    # 2. the repairs
    if thorough:
        assert main(local.cli_args("-t", "r", "-f", "j", *common)) == 0
        out = capsys.readouterr().out
        cli_solutions = helpers.json_stream(out) if out.strip() else []
        assert helpers.canon_solutions(cli_solutions) == helpers.canon_solutions(
            [s.to_dict() for s in result.solutions])
        assert result.repairable == bool(cli_solutions)
    # the structured result is exactly the JSON the library renders
    rendered = result.render("j")
    assert (helpers.json_stream(rendered) if rendered.strip() else []) == \
        [s.to_dict() for s in result.solutions]

    # 3. the repaired models
    assert main(local.cli_args("-t", "m", "-f", "c", *common)) == 0
    printed = re.findall(r"^Repaired model: (.*)$", capsys.readouterr().out, re.M)
    cli_models = written_models(local)
    api_models = [helpers.model_signature(m) for m in result.models()]
    assert len(printed) == len(cli_models) == len(api_models) == result.n_models
    assert helpers.canon_models(cli_models) == helpers.canon_models(api_models)
