"""Command line: --version, --overwrite, help text, exit codes, logging."""

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

import helpers
from pymodrev.cli import build_parser, main
from pymodrev.configuration import config

CASES = {c.id: c for c in helpers.all_cases()}
TOY = CASES["examples/toy/00"]                       # -s 4 -t m gives 6 models
CONSISTENT = CASES["examples/boolean_cell_cycle/00"]
FLIP = CASES["corrupted/fy_flip_steady_0"]           # one repaired model
SRC = str(helpers.PROJECT_ROOT / "src")


def run(case, tmp_path, *extra, capsys):
    local = case.copy_to(tmp_path)
    rc = main(local.cli_args(*extra))
    captured = capsys.readouterr()
    return local, rc, captured.out, captured.err


def models_of(local):
    return sorted(local.model.parent.glob(f"{local.model.stem}_[0-9]*{local.model.suffix}"))


# --------------------------------------------------------------------------- #
# parser
# --------------------------------------------------------------------------- #
def test_version(capsys):
    assert main(["--version"]) == 0
    out = capsys.readouterr().out
    assert out.strip() == f"pymodrev {config.version}"


def test_help_documents_exhaustive_search_and_overwrite(capsys):
    assert main(["--help"]) == 0
    text = " ".join(capsys.readouterr().out.split())
    assert "Only used by the legacy hasse engine; ignored by the nearest engine." in text
    assert "--overwrite" in text and "overwrite the repaired model files" in text
    assert "--output-dir" not in text and "--force" not in text


def test_parser_defaults_and_fixed_lists():
    args = build_parser().parse_args(
        ["-m", "m.bnet", "-obs", "o.csv", "steady", "-t", "r",
         "--fixed-nodes", "A", "B", "--fixed-edges", "A,B", "C;D"])
    assert args.fixed_nodes == ["A", "B"] and args.fixed_edges == ["A,B", "C;D"]
    assert (args.solutions, args.repair_engine, args.format) == (1, "nearest", "h")
    assert args.overwrite is False and args.exhaustive_search is False
    args = build_parser().parse_args(["-m", "m.bnet", "-obs", "o.csv", "steady", "-t", "c"])
    assert args.fixed_nodes is None and args.fixed_edges is None


@pytest.mark.parametrize("argv", [
    [],
    ["-m", "m.bnet", "-t", "r"],                                # no observations
    ["-m", "m.bnet", "-obs", "o.csv", "steady"],                # no task
    ["-m", "m.bnet", "-obs", "o.csv", "steady", "-t", "x"],
    ["-m", "m.bnet", "-obs", "o.csv", "steady", "-t", "r", "-s", "9"],
    ["-m", "m.bnet", "-obs", "o.csv", "steady", "-t", "r", "-f", "z"],
    ["-m", "m.bnet", "-obs", "o.csv", "steady", "-t", "r", "--repair-engine", "fast"],
    ["-m", "m.bnet", "-obs", "o.csv", "-t", "r"],               # odd number of -obs items
    ["-m", "m.bnet", "-obs", "o.csv", "nonexistent", "-t", "r"],  # unknown updater
    ["-m", "m.bnet", "-obs", "o.csv", "steady", "-t", "r", "--output-dir", "x"],
])
def test_usage_errors_exit_2_without_raising(argv, capsys):
    assert main(argv) == 2
    assert capsys.readouterr().err


# --------------------------------------------------------------------------- #
# exit codes
# --------------------------------------------------------------------------- #
def test_exit_0_for_consistent_inconsistent_and_repaired(tmp_path, capsys):
    _, rc, out, _ = run(CONSISTENT, tmp_path / "a", "-t", "c", "-f", "c", capsys=capsys)
    assert rc == 0 and out.strip() == "Consistent!"
    _, rc, out, _ = run(FLIP, tmp_path / "b", "-t", "c", "-f", "c", capsys=capsys)
    assert rc == 0 and out.startswith("Inconsistent!")
    _, rc, out, _ = run(FLIP, tmp_path / "c", "-t", "r", "-f", "c", capsys=capsys)
    assert rc == 0 and "@" in out
    local, rc, out, _ = run(FLIP, tmp_path / "d", "-t", "m", "-f", "c", capsys=capsys)
    assert rc == 0 and len(models_of(local)) == 1


def test_exit_0_when_no_repair_is_possible(tmp_path, capsys):
    nodes = [n for n in ("cdc25", "cdc2_cdc13", "cdc2_cdc13_a", "pp", "rum1", "sk", "slp1",
                         "start", "ste9", "wee1_mik1")]
    local, rc, out, err = run(FLIP, tmp_path, "-t", "r", "--fixed-nodes", *nodes, capsys=capsys)
    assert rc == 0                      # a normal outcome, not an error
    local, rc, out, err = run(FLIP, tmp_path / "m", "-t", "m", "--fixed-nodes", *nodes,
                              capsys=capsys)
    assert rc == 0 and models_of(local) == []


def test_exit_1_for_missing_or_invalid_model(tmp_path, capsys):
    local = FLIP.copy_to(tmp_path)
    args = ["-obs"] + [x for p, u in local.obs for x in (str(p), u)] + ["-t", "c"]
    assert main(["-m", str(tmp_path / "missing.bnet")] + args) == 1
    bad = tmp_path / "bad.bnet"
    bad.write_text("not a model @@@\n")
    assert main(["-m", str(bad)] + args) == 1
    assert capsys.readouterr().err.strip()


def test_exit_1_for_missing_or_invalid_observations(tmp_path, capsys):
    local = FLIP.copy_to(tmp_path)
    assert main(["-m", str(local.model), "-obs", str(tmp_path / "missing.csv"), "steady",
                 "-t", "c"]) == 1
    bad = tmp_path / "bad.csv"
    bad.write_text("this,is\nnot,valid,at,all\n")
    assert main(["-m", str(local.model), "-obs", str(bad), "steady", "-t", "c"]) == 1
    assert capsys.readouterr().err.strip()


def test_exit_1_for_observation_of_a_node_not_in_the_model(tmp_path, capsys):
    local = FLIP.copy_to(tmp_path)
    obs = tmp_path / "unknown.csv"
    obs.write_text("ID,not_a_node\nz,1\n")
    assert main(["-m", str(local.model), "-obs", str(obs), "steady", "-t", "c"]) == 1
    assert "not_a_node" in capsys.readouterr().err


def test_exit_1_for_unknown_fixed_node_or_edge(tmp_path, capsys):
    for extra in (["--fixed-nodes", "nope"], ["--fixed-edges", "nope,nada"],
                  ["--fixed-edges", "malformed"]):
        local = FLIP.copy_to(tmp_path / "x")
        assert main(local.cli_args("-t", "r", *extra)) == 1
        assert capsys.readouterr().err.strip()


def test_inconsistent_observations_in_the_input_do_not_raise(tmp_path, capsys):
    # an inconsistent set of observations is a normal outcome
    local, rc, out, _ = run(CASES["examples/boolean_cell_cycle/01"], tmp_path, "-t", "c",
                            capsys=capsys)
    assert rc == 0 and "inconsistent" in out.lower()


# --------------------------------------------------------------------------- #
# --overwrite
# --------------------------------------------------------------------------- #
def test_models_are_written_next_to_the_model_and_listed(tmp_path, capsys):
    local, rc, out, err = run(TOY, tmp_path, "-t", "m", "-s", "4", "-f", "c", capsys=capsys)
    assert rc == 0 and err == ""
    files = models_of(local)
    assert [f.name for f in files] == [f"model_{i}.bnet" for i in range(1, 7)]
    assert out.splitlines() == [f"Repaired model: {f}" for f in files]


def test_padding_follows_the_number_of_models(tmp_path, capsys):
    local, rc, out, _ = run(CASES["examples/boolean_cell_cycle/10"], tmp_path, "-t", "m",
                            "-s", "4", capsys=capsys)
    assert rc == 0
    assert [f.name for f in models_of(local)] == [f"model_{i}.lp" for i in range(1, 10)]
    local2, rc, out, _ = run(CASES["examples/fissionYeastDavidich2008/04"], tmp_path / "y",
                             "-t", "m", "-s", "4", capsys=capsys)
    assert rc == 0
    assert [f.name for f in models_of(local2)][0] == "model_01.bnet"    # 12 models: 2 digits


def test_existing_models_are_not_overwritten_without_the_flag(tmp_path, capsys):
    local, rc, _, _ = run(TOY, tmp_path, "-t", "m", "-s", "4", capsys=capsys)
    assert rc == 0
    before = {f: f.read_bytes() for f in models_of(local)}
    mtimes = {f: f.stat().st_mtime_ns for f in before}

    rc = main(local.cli_args("-t", "m", "-s", "4"))
    captured = capsys.readouterr()
    assert rc == 1
    assert captured.out == ""                              # nothing was written
    for f in before:
        assert str(f) in captured.err                      # every file is listed
    assert "--overwrite" in captured.err
    assert {f: f.read_bytes() for f in models_of(local)} == before
    assert {f: f.stat().st_mtime_ns for f in before} == mtimes


def test_a_single_existing_file_blocks_every_write(tmp_path, capsys):
    local = TOY.copy_to(tmp_path)
    blocker = local.model.parent / "model_3.bnet"
    blocker.write_text("precious")
    rc = main(local.cli_args("-t", "m", "-s", "4"))
    captured = capsys.readouterr()
    assert rc == 1 and captured.out == ""
    assert [f.name for f in models_of(local)] == ["model_3.bnet"]      # nothing else written
    assert blocker.read_text() == "precious"
    assert "model_3.bnet" in captured.err and "model_1.bnet" not in captured.err


def test_overwrite_replaces_existing_models(tmp_path, capsys):
    local, rc, _, _ = run(TOY, tmp_path, "-t", "m", "-s", "4", capsys=capsys)
    files = models_of(local)
    good = {f: f.read_bytes() for f in files}
    for f in files:
        f.write_text("junk")
    rc = main(local.cli_args("-t", "m", "-s", "4", "--overwrite"))
    out = capsys.readouterr().out
    assert rc == 0
    assert out.count("Repaired model: ") == len(files)
    assert {f: f.read_bytes() for f in models_of(local)} == good


def test_overwrite_without_existing_files_is_harmless(tmp_path, capsys):
    local, rc, out, _ = run(FLIP, tmp_path, "-t", "m", "--overwrite", capsys=capsys)
    assert rc == 0 and len(models_of(local)) == 1


def test_overwrite_does_not_affect_other_tasks(tmp_path, capsys):
    _, rc, out, _ = run(FLIP, tmp_path, "-t", "c", "-f", "c", "--overwrite", capsys=capsys)
    assert rc == 0 and out.startswith("Inconsistent!")


def test_the_repaired_models_task_leaves_the_original_model_alone(tmp_path, capsys):
    local = FLIP.copy_to(tmp_path)
    original = local.model.read_bytes()
    assert main(local.cli_args("-t", "m")) == 0
    assert local.model.read_bytes() == original


# --------------------------------------------------------------------------- #
# output
# --------------------------------------------------------------------------- #
def test_json_output_is_valid_json(tmp_path, capsys):
    _, rc, out, _ = run(FLIP, tmp_path, "-t", "r", "-f", "j", capsys=capsys)
    assert rc == 0 and json.loads(out)["node_repairs"]


def test_main_defaults_to_sys_argv(tmp_path, capsys, monkeypatch):
    local = FLIP.copy_to(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pymodrev"] + local.cli_args("-t", "c", "-f", "c"))
    assert main() == 0
    assert capsys.readouterr().out.startswith("Inconsistent!")


def test_main_does_not_leave_logging_or_config_changed(tmp_path, capsys):
    import dataclasses
    from pymodrev.configuration import Configuration

    def state():
        return {f: getattr(config, f) for f in
                [x.name for x in dataclasses.fields(Configuration)]
                + ["fixed_nodes", "fixed_edges"]}

    package_logger = logging.getLogger("pymodrev")
    handlers, level = list(package_logger.handlers), package_logger.level
    root_handlers = list(logging.getLogger().handlers)
    before = state()
    for argv in (FLIP.copy_to(tmp_path / "1").cli_args("-t", "r", "-d"),
                 FLIP.copy_to(tmp_path / "2").cli_args("-t", "r", "--fixed-nodes", "nope"),
                 ["--bogus"]):
        main(argv)
    capsys.readouterr()
    assert package_logger.handlers == handlers and package_logger.level == level
    assert logging.getLogger().handlers == root_handlers
    assert state() == before


def test_errors_go_to_stderr_not_stdout(tmp_path, capsys):
    local = FLIP.copy_to(tmp_path)
    assert main(local.cli_args("-t", "r", "--fixed-nodes", "nope")) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "nope" in captured.err


# --------------------------------------------------------------------------- #
# the real entry point (a subprocess): exit codes and streams
# --------------------------------------------------------------------------- #
def pymodrev(*args, cwd):
    env = dict(os.environ, PYTHONPATH=SRC)
    return subprocess.run([sys.executable, "-m", "pymodrev", *args],
                          capture_output=True, text=True, cwd=cwd, env=env)


def test_entry_point_exit_codes(tmp_path):
    local = FLIP.copy_to(tmp_path)
    obs = [x for p, u in local.obs for x in (str(p), u)]
    ok = pymodrev("-m", str(local.model), "-obs", *obs, "-t", "r", "-f", "c", cwd=tmp_path)
    assert ok.returncode == 0 and "@" in ok.stdout

    consistent = CONSISTENT.copy_to(tmp_path / "c")
    cobs = [x for p, u in consistent.obs for x in (str(p), u)]
    fine = pymodrev("-m", str(consistent.model), "-obs", *cobs, "-t", "c", "-f", "c", cwd=tmp_path)
    assert fine.returncode == 0 and fine.stdout.strip() == "Consistent!"

    missing = pymodrev("-m", str(tmp_path / "nope.bnet"), "-obs", *obs, "-t", "c", cwd=tmp_path)
    assert missing.returncode == 1 and missing.stderr.strip()

    usage = pymodrev("-m", str(local.model), "-t", "c", cwd=tmp_path)
    assert usage.returncode == 2 and "usage" in usage.stderr.lower()

    version = pymodrev("--version", cwd=tmp_path)
    assert version.returncode == 0 and config.version in version.stdout


def test_entry_point_unknown_observed_node_is_exit_1_not_255(tmp_path):
    local = FLIP.copy_to(tmp_path)
    obs = tmp_path / "unknown.csv"
    obs.write_text("ID,not_a_node\nz,1\n")
    proc = pymodrev("-m", str(local.model), "-obs", str(obs), "steady", "-t", "c", cwd=tmp_path)
    assert proc.returncode == 1 and "not_a_node" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_entry_point_overwrite(tmp_path):
    local = FLIP.copy_to(tmp_path)
    obs = [x for p, u in local.obs for x in (str(p), u)]
    cmd = ["-m", str(local.model), "-obs", *obs, "-t", "m"]
    first = pymodrev(*cmd, cwd=tmp_path)
    assert first.returncode == 0 and "Repaired model:" in first.stdout
    second = pymodrev(*cmd, cwd=tmp_path)
    assert second.returncode == 1 and "--overwrite" in second.stderr and second.stdout == ""
    third = pymodrev(*cmd, "--overwrite", cwd=tmp_path)
    assert third.returncode == 0
