# Changelog

All notable changes to this project will be documented in this file.

---

## v0.6.1 - 2026-12-03

This release reworks the Python API and the command line.
The API change is **breaking**: no compatibility wrappers are kept :/

### Added
- New Python API without hidden state: `Observations` (a container of observations), `Options` (validated settings) and `Revision` (a session with `check()` and `repair()` that never modifies its inputs and is safe to use from several threads), plus the one-shot helpers `check()` and `repair()`.
- Immutable results (`ConsistencyResult`, `RepairResult` and the repair operations) with `to_dict()`, `to_json()` and `render()`, and repaired models built on demand with `models()`.
- Typed exceptions deriving from `PyModRevError`. The library no longer calls `sys.exit`.
- Command line: `--version`, and `--overwrite` for `-t m`.
- Tests of the API and the command line, including golden outputs recorded from v0.6.0 and a CLI-versus-API equivalence check. `tests/README.md` documents them all.

### Changed
- **API (breaking):** `clear_obs`, the `obs_*` functions, `is_consistent` and the old `repair` are replaced by `Observations`, `Revision`, `check` and `repair`. `model_from_dict`, `model_from_file` and `model_to_file` stay; they now raise errors for invalid input, and `model_to_file` needs `overwrite=True` to replace a file.
- Command line: with `-t m`, existing repaired model files are no longer silently overwritten (use `--overwrite`). Exit codes are 0 for normal outcomes, 1 for errors and 2 for usage errors.
- README.md rewritten, with a Quick start, a Python API section and regenerated examples.

### Fixed
- `--exhaustive-search` help text: it only applies to the `hasse` repair engine.

## v0.6.0 - 2026-12-03

### Added
- `nearest` repair engine, now the default.
- `--repair-engine {nearest,hasse}` option. `hasse` keeps the previous search (`pyfunctionhood`).
- `repair/constraints.py` and `Updater.constraint_rows`: per node, the table "network state to required next value" for sync, async, complete, steady and reachability observations.
- `tests/test_nearest.py`: closed form and ASP fallback against brute force, projection after add/remove, every inconsistency kind, every update scheme, every `-s` level, fallback to `hasse`, command line.
- `LICENSE` file (AGPL v3).

### Changed
- Repairs can differ from earlier versions: the Hamming-nearest function is returned instead of the Hasse-nearest one. With `-s 3`/`-s 4` every function at the optimal distance is returned. `--exhaustive-search` has no effect on the `nearest` engine.
- `tests/test_model_files.py::test_example_output` compares against the exact answers of the Hasse engine and runs with `--repair-engine hasse`.
- Python 3.10 or newer is required (3.9 was already not importable). Dependencies: `clingo>=5.5`, `pyfunctionhood>=0.2.1`; `openpyxl` and `xlrd` (Excel observation files) are now regular dependencies; `pytest` is the `test` extra and no longer in `requirements.txt`.
- Packaging: packages are discovered automatically and the `asp_rules/*.lp` files are declared as package data (no longer dependent on `setuptools_scm` picking up tracked files). The declared license is AGPL v3 (was MIT in the metadata).

### Known issues
- Repairs of asynchronous observations may not re-check as consistent (also in earlier versions).
- The ASP fallback is slow for functions with 7 or more regulators when optimising or enumerating all ties; above 7 regulators the first non-degenerate function is returned.

## v0.5.8 - 2026-08-07

### Fixed
- `repair()` in the Python API now interacts correctly with a previous `is_consistent()` call.

## v0.5.7 - 2026-08-07

### Fixed
- File writing through the Python API.

## v0.5.6 - 2026-08-07

### Changed
- Default solution mode is the first (fastest) solution.
- Reachability: incremental bounded verification and further optimizations; several repair search optimizations.
- Observation files must now be coherent with the updater type given for them.

## v0.5.5 - 2026-06-05

### Changed
- Separate Python API methods for steady-state, reachability and time-series observations.

## v0.5.4 - 2026-06-03

### Changed
- Tweaks to the Python API observation methods.

## v0.5.3 - 2026-06-03

### Added
- Explicit Python API methods for the different observation types.

## v0.5.2 - 2026-06-01

### Added
- Reachability updaters (`reachsync`, `reachasync`) with their ASP rules and examples. Updaters now have a user-facing type and a separate name used in ASP facts.

### Changed
- Simplified and cleaned the function search code.

### Fixed
- Early stopping of consistency solutions.
- Optimization criteria for reachability.

## v0.5.1 - 2026-05-22

### Changed
- Further iteration of the Python API; refactored printing into string conversion.

## v0.5.0 - 2026-05-21

### Added
- Initial Python API (`pymodrev`), an updater factory.

### Changed
- Network split into model and observations; internal cleanups.

## v0.4.1 - 2026-05-10

### Changed
- If the user only checks consistency, the first ASP call is enough.
- README help updated (fixed nodes example); forward references to avoid circular imports.

## v0.4.0 - 2026-05-09

### Added
- Observations with different updaters in the same run (e.g. sync and async); each profile is checked and repaired with its own updater.
- `notsteady` updater (avoid a given steady state), `steady` updater renamed from the longer steady-state name.
- `--fixed-nodes` and `--fixed-edges` options and toy example tests for them.
- Granular solution output modes, providing clearer labeling for optimal and sub-optimal repairs.
- Better detection of pip/python paths in global and virtual environments.

### Changed
- Unified solution selection logic under a single `--sol` argument (replacing internal `--single-sol` and `--sub-opt` flags).
- Updated README and documentation to reflect the new command-line interface.

## v0.3.0 - 2026-04-11

### Changed
- Variable names are now quoted in generated logic programs for ASP compliance.
- Replaced the `-v`/`--verbose` flag with the more specific `-f`/`--format` implementation.
- Refined internal configuration names and progress output terminology for consistency.

### Fixed
- Fixed a bug where providing multiple observation-updater pairs would only process the last one.

## v0.2 - Mar 2026

### Added
- Added `.csv`, `.xls`, and `.xlsx` formats support for observation files.

---

## v0.1 - Mar 2026

### Added
- Added `.csv` format support as a proposal for observation files.
- Option to write and export repaired model files under a new unified parser module.
- Full `model.zginml` support with unified parsing of Boolean expressions.
- Added `vertex` node support.
- Fully functioning `asp_reader` with example files and `pytest` integration.
- Replaced custom shell test scripts (`run_tests.sh`) with native `pytest` testing (`test_model_files.py`).
- Extensively populated the `examples/` directory for test automation.
- Introduced a standard logging system, including a specific debug mode for updaters.
- Support for multiple observation files of the same topology in a single run.

### Changed
- Readers have been redesigned as polymorphic Parsers (`parser_ginml.py`, `parser_bnet.py`, `parser_asp.py`), capable of both `read()` and `write()` operations.
- The BNET parser now evaluates functions comprehensively using Quine-McCluskey logic reduction, dropping degenerate regulators, and assuming monotonicity (defaulting to positive).
- Repaired `GINsim` networks now retain their original `.ginml` XML layout styling and preserve the inner files of `.zginml` zip archives.
- Edge signs are explicitly displayed in function repair proposals.
- Significant refactoring of the repair engine, and simplified dynamic loading of updater classes.
- Changed configuration class structures, now utilizing elegant pythonic `@property` getters and setters.
- Migrated all command-line interface arguments to `argparse`.
- Cleaned up unneeded dependencies such as `asp_helper` and consolidated the code.

### Fixed
- Fixed node order sorting in multiple `.lp` model test files.
- Resolved severe syntax errors causing invalid `JSON` outputs.

---

## v0.x - Feb 2025
- First base stable release with consistency check and repair operations
