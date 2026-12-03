# Tests

## Running them

```bash
$ python3 -m venv .venv && source .venv/bin/activate
$ pip install -e ".[test]"
$ pytest                              # the default suite (about a minute)
$ PYMODREV_FULL_GOLDEN=1 pytest       # every recorded command line run and the slow equivalence cases (minutes)
$ pytest --cov=pymodrev               # with coverage
$ pytest tests/test_cli.py            # one file
```

The tests need the files in `examples/` and `tests/data/`, so run them from a clone of the repository.

## How the suite is organised

There are three layers: unit tests of the data structures, tests of one feature at a time, and
"safety nets" that compare whole runs against a reference. Each file below says what it is for.

### Data structures and parsers (unit tests)

| file | what it checks |
|---|---|
| `test_node.py`, `test_edge.py`, `test_function.py`, `test_model.py` | the building blocks of a network: nodes, signed edges, regulatory functions (terms, regulators, truth-table distance), and the model that holds them (adding/removing nodes and edges, missing-edge errors) |
| `test_repair_set.py`, `test_inconsistent_node.py`, `test_inconsistency_solution.py` | the containers that describe a repair: sets of operations, a node that needs repair, a full solution (initial state, comparisons) |
| `test_apply_repair.py` | applying each kind of repair operation to a model: add an edge, remove an edge, flip a sign, change a function, and all four combined |
| `test_bnet_parser.py` | reading `.bnet` models: identity, negation, AND/OR, XOR made monotone, degenerate variables removed, constants, comments, nested expressions |
| `test_observation_parsers.py` | reading observation files (`.lp`, `.csv`) into observations for each updater |
| `test_observation_set.py` | the set of observations of a run: adding, duplicates, parse errors |
| `test_updater_factory.py` | the list of update policies (`steady`, `sync`, `async`, `complete`, `notsteady`, `reachsync`, `reachasync`) and the factory that builds them |

### Features

| file | what it checks |
|---|---|
| `test_api.py` | the Python building blocks: `model_from_dict` / `model_from_file` / `model_to_file`, the `Observations` container (every observation kind, value coercion, validation, `from_file`), `Options` validation, and the one-shot `check` / `repair` helpers |
| `test_revision.py` | the `Revision` session: validation up front (empty or unknown observations, unknown fixed nodes/edges), the result objects (`to_dict`, `to_json`, `render`, every operation kind, lazy `models()`), isolation (the inputs are never modified, snapshot semantics, results belong to their revision, threads take turns), and soundness (repaired models are consistent) |
| `test_cli.py` | the command line: argument parsing, `--version`, `--help`, `--overwrite`, the exit codes (0 normal outcomes, 1 errors, 2 usage), output formats and where repaired models are written, and the real entry point run as a subprocess (streams and exit codes) |
| `test_nearest.py` | the `nearest` repair engine: the truth-table primitives, the closed form for every case (too specific, too general, both, infeasible, already consistent) against brute force, the ASP fallback, the reference function after topology operations, the constraints of every updater, end to end through the API for every inconsistency kind and `-s` level, and that it is never farther than the Hasse engine |

### Safety nets (whole runs)

| file | what it checks |
|---|---|
| `test_model_files.py` | the original integration test: runs the program over every `examples/*/*` folder and compares the repairs with its `output.txt` (using `compare_outputs.py`, which ignores the order of terms) |
| `test_golden_cli.py` | **characterization of the command line**: replays the CLI over every example and a set of small corrupted models and compares with outputs recorded from v0.6.0 (`tests/data/golden_cli.json`). It guarantees that refactors do not change what the tool answers |
| `test_equivalence.py` | the command line and the API agree: for every case the verdict, the repairs (`-f j` against `RepairResult.to_dict()`) and the repaired models are the same |

## How the whole-run comparisons work

- **Golden outputs.** `tests/data/record_golden.py` ran the v0.6.0 command line for every case, task (`-t c|r|m`),
  solution level (`-s 1..4`) and engine, and stored the results in `tests/data/golden_cli.json`.
  Re-record only when the repairs are meant to change:
  `PYTHONPATH=src python tests/data/record_golden.py`.
- **Cases.** The examples in `examples/` plus 14 small corrupted models in `tests/data/corrupted/<case>/`
  (a `model.bnet`, an `obs.csv` and a `kind` file with the update policy), one for each kind of damage
  (added edge, removed edge, flipped sign, changed function) and update policy.
- **Order does not matter.** pymodrev iterates over sets, so the order of repairs, terms and models can change between
  runs. Outputs are compared in a canonical form, and repaired models by what they mean (edges, signs and truth tables of
  the functions), not by their text (`tests/helpers.py`).
- **The Hasse engine at `-s 1` / `-s 2`.** When several first solutions tie, which one comes first depends on the hash
  seed, also in v0.6.0. For those runs only the counts (solutions, nodes, operations) are compared.
- **Default subset.** The corrupted sync/async cases take seconds each (the ASP consistency stage), so the default run
  uses every example and the quick corrupted cases; `PYMODREV_FULL_GOLDEN=1` runs everything.
