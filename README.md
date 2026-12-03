# pyModRev: a Python Model Revision tool for Boolean logical models

**pyModRev** is a Python-based reimplementation of [ModRev](https://github.com/FilipeGouveia/ModRev), a tool for automated **consistency checking** and **repair** of Boolean network models using **Answer Set Programming (ASP)**. Given a Boolean model and a set of experimental observations (steady states, time series, reachability), pyModRev determines whether the model explains the data. If inconsistencies are found, it identifies **minimal repair operations** to fix the model.

Built on top of the [Clingo](https://potassco.org/clingo/) ASP solver and the [`pyfunctionhood`](https://github.com/ptgm/pyfunctionhood) library, pyModRev offers:

* ✅ **The same consistency checking as [ModRev](https://filipegouveia.github.io/ModRev/)**, using the same ASP encodings
* ✅ **Pluggable update policies**: synchronous, asynchronous, complete, steady state, not-steady state, and synchronous/asynchronous reachability
* ✅ **A fast function-repair engine** (`nearest`, the default) that scales to nodes with many regulators, and the original Hasse-diagram search (`hasse`) as an option
* ✅ **A Python API** with no hidden state: build models and observations in memory, then check and repair as many times as you want
* ✅ **A command-line interface** for batch processing and reproducibility

---

### Install

Requires Python 3.10 or newer.

```bash
$ pip install pymodrev
```

To install from source (when you are inside the pymodrev directory):

```bash
$ pip install .
```

This will automatically install dependencies like `bitarray`, `pyfunctionhood`, `clingo`, `openpyxl` and `xlrd`.

---

### Quick start

The examples use the files in the [`examples/`](https://github.com/ptgm/pymodrev/tree/main/examples) folder of the repository.

From the command line:

```bash
$ pymodrev -m examples/boolean_cell_cycle/03/model.bnet -obs examples/boolean_cell_cycle/03/steady.csv steady -t r
```

From Python:

```python
import pymodrev as mrev

model = mrev.model_from_file("examples/boolean_cell_cycle/03/model.bnet")
obs = mrev.Observations().from_file("examples/boolean_cell_cycle/03/steady.csv", "steady")

result = mrev.repair(model, obs)
print(result.render("h"))   # the same text as the command line
```

Both print the repairs that make the model consistent with the observations (see [Example: get repairs](#example-get-repairs)). The rest of this page describes the [command line](#command-line) and the [Python API](#python-api).

---

### Minimal repairs and Optimal solutions

Minimal repairs follow a specific order of operations:
1. Repair functions
2. Flip the sign of the edges
3. Add or remove edges

Meaning that a repair operation of type 1 is preferred over a repair operation of type 2, which is preferred over a repair operation of type 3.

This has two main motivations:
1. Any change of type 2 and 3 also implies a change of type 1 (a new function search).
2. Modelers are more confident in the topology of the network than in the regulatory functions.

Since **pyModRev** first relies on ASP for consistency checking:
- First, it identifies the minimal set of nodes that need repair.
- Second, it tries to repair the functions of these nodes, following the order of repair operations.

A solution is:
- **optimal** if it minimizes both the number of nodes needing repair and the number of repair operations.
- **sub-optimal** if it minimizes the number of nodes needing repair, but not the number of repair operations.

#### Repair engines

How the function of a node is repaired is chosen with `--repair-engine` (`engine=` in the API):

- **`nearest`** (default) computes directly the consistent function with the fewest differences to the original one (its truth table). It does not walk the Hasse diagram, so it stays fast on nodes with many regulators.
- **`hasse`** is the original search through the Hasse diagram of functions, which grows very quickly with the number of regulators.

The two can return different functions: `nearest` minimises the number of changed truth-table entries, `hasse` the distance in the diagram. The set of nodes to repair is always the same.

---

## Command line

Boolean models can be specified using the following formats:

* `.lp` - using original [ModRev](https://filipegouveia.github.io/ModRev/) ASP encoding
* `.bnet` - using the BoolNet format (only boolean rules)
* `.ginml` / `.zginml` - using the widely used GINsim format (conserving the model layout information)

Each observation file is followed by its **updater**, the update policy it was obtained under:

| updater | the observation is... |
|---|---|
| `steady` | a steady state |
| `notsteady` | a state that is *not* steady |
| `sync`, `async` | a time series, synchronous or asynchronous update |
| `complete` | a time series under the complete (all subsets of nodes) update |
| `reachsync`, `reachasync` | an initial and a final state: the final one is reachable from the initial one |

To run **pyModRev**, use the following command structure:

```bash
$ pymodrev -h
```
```bash
options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit
  -m, --model MODEL     Input model file
  -obs, --observations OBS [UPDATER ...]
                        List of observation files and updater pairs.
                        Each observation *must* be followed by its updater type.
                        Example: -obs obs1.csv async obs2.xls sync
                        Or: -obs obs1.csv async -obs obs2.xls sync
  -t, --task {c,r,m}    Specify the task to perform:
                            c - check for consistency
                            r - get repairs
                            m - get repaired models (written next to the input model as model_N.ext)
  --exhaustive-search   Force exhaustive search of function repair operations (default=false).
                        Only used by the legacy hasse engine; ignored by the nearest engine.
  -s, --solutions {1,2,3,4}
                        All solutions are optimal w.r.t. number of nodes needing repairs.
                        But a solution may be sub-optimal w.r.t. number of repair operations.
                            1 - Show only the first ASP optimal solution, which may be
                                sup-optimal in terms of repairs (fastest & default)
                            2 - Show only the first ASP&repairs optimal solution
                            3 - Show all optimal solutions
                            4 - Show all optimal solutions, including sub-optimal repairs (slowest)
                            
  --repair-engine {nearest,hasse}
                        Engine used to repair a regulatory function (default=nearest):
                            nearest - computes directly the consistent function closest to the original one
                            hasse   - legacy breadth-first walk of the Hasse diagram (slow on nodes with many regulators)
                            
  -f, --format {c,j,h}  Specify output format (default=h):
                            c - compact format
                            j - json format
                            h - human-readable format
  --fixed-nodes FIXED_NODES [FIXED_NODES ...]
                        List of nodes ids not to repair.
                        Example: --fixed-nodes A B C
  --fixed-edges FIXED_EDGES [FIXED_EDGES ...]
                        List of edges ids not to repair.
                        Example: --fixed-edges A,B C;D E:F
  --overwrite           With -t m: overwrite the repaired model files if they already exist.
                        Without it, existing files are listed and nothing is written.
  -d, --debug           Enable debug mode
```

---

### Observation Formats

Experimental observations can be provided in `.csv`, `.xls`, `.xlsx`, or `.lp` (ModRev's old ASP facts) formats.

#### Excel (or CSV) Formats
The tool automatically detects steady-state vs. time-series formats based on the header structure:

- **Steady-state**: The header has one empty first field. The first column contains profile names, followed by node values.
  ```csv
  ,node1,node2,node3
  p1,0,1,0
  p2,1,1,1
  ```
- **Time-series**: The header has two empty first fields. The first column contains profile names, the second column contains time steps, followed by node values.
  ```csv
  ,,node1,node2,node3
  p1,0,0,1,1
  p1,1,1,1,0
  p1,2,*,0,0
  ```
  > [!TIP]
  > Missing values (empty fields, `*`, `N/A`, `NaN`, `-`) are automatically skipped, ensuring no inconsistent constraints are generated for those variables at those time points.

---

#### Example: check consistency

Using option `-t c`, `pymodrev` will report the minimal set of nodes that need to be repaired in order to make the model consistent with the given observations.

```bash
$ pymodrev -m examples/boolean_cell_cycle/03/model.bnet -obs examples/boolean_cell_cycle/03/steady.csv steady -t c
```
```bash
This model is inconsistent!
  node(s) needing repair: "p27", "rb", "cdc20", "cycd"
  present in profile(s): "p1"
```

#### Example: get repairs

Using option `-t r`, `pymodrev` will report the minimal set of repair operations for the model to be consistent with the given observations.

```bash
$ pymodrev -m examples/boolean_cell_cycle/03/model.bnet -obs examples/boolean_cell_cycle/03/steady.csv steady -t r
```
```bash
### Found Sub-optimal solution with 4 repair operations.
	Inconsistent node p27.
		Repair #1:
			Change function of p27 to: (!cycb && !cyce) || (cyca && !cycb && cycd && !p27)
	Inconsistent node rb.
		Repair #1:
			Change function of rb to: (!cycb && !cyca) || (!cycb && cycd && !p27 && cyce)
	Inconsistent node cdc20.
		Repair #1:
			Flip sign of edge (cycb,cdc20) to: positive
	Inconsistent node cycd.
		Repair #1:
			Flip sign of edge (cycd,cycd) to: positive
```

By default (`-s 1`) only the first solution found is shown, and it is flagged as *sub-optimal* because it is not proven to minimise the number of repair operations. With `-s 3` all the optimal solutions are shown, with every alternative repair of each node (here `rb` has four):

```bash
$ pymodrev -m examples/boolean_cell_cycle/03/model.bnet -obs examples/boolean_cell_cycle/03/steady.csv steady -t r -s 3
```
```bash
### Found optimal solution with 4 repair operations.
	Inconsistent node p27.
		Repair #1:
			Change function of p27 to: (!cycb && !cyce) || (cyca && !cycb && cycd && !p27)
	Inconsistent node rb.
		Repair #1:
			Change function of rb to: (!cycb && !cyca) || (!cycb && cycd && !p27) || (!cycb && !p27 && cyce)
		Repair #2:
			Change function of rb to: (!cycb && !cyca) || (!cycb && cycd && !p27) || (cycd && !p27 && !cyca && cyce)
		Repair #3:
			Change function of rb to: (!cycb && !cyca) || (!cycb && cycd && !p27 && cyce)
		Repair #4:
			Change function of rb to: (!cycb && !cyca) || (!cycb && cycd && !p27) || (!cycb && cycd && cyce)
	Inconsistent node cdc20.
		Repair #1:
			Flip sign of edge (cycb,cdc20) to: positive
	Inconsistent node cycd.
		Repair #1:
			Flip sign of edge (cycd,cycd) to: positive
```

#### Example: get repaired models

Using option `-t m`, `pymodrev` will apply the repairs to the model and write to disk the repaired models consistent with the given observations.

```bash
$ pymodrev -m examples/boolean_cell_cycle/03/model.bnet -obs examples/boolean_cell_cycle/03/steady.csv steady -t m
```

Repaired models keep the original name followed by a number, representing the number of minimal alternative repairs.
For example, one could have:

* `model_1.bnet ... model_2.bnet`, if there were only two possible minimal repaired models.
* `model_01.bnet ... model_18.bnet`, if there were eighteen possible minimal repaired models.

The repaired models are written next to the input model. If any of the files already exists, `pymodrev` lists them and
exits with an error without writing anything; use `--overwrite` to replace them.

#### Exit codes

| code | meaning |
|---|---|
| 0 | the run completed: the model is consistent, inconsistent, repaired, or no repair is possible (all normal outcomes) |
| 1 | an error: unreadable or invalid model/observations, an observation of a node that is not in the model, unknown fixed nodes/edges, or repaired model files that already exist (without `--overwrite`) |
| 2 | command line usage error |

`pymodrev --version` prints the version.

---

## Python API

Everything the command line does is available from Python. Models, observations and results are ordinary objects:
there is no hidden state, so you can run as many checks and repairs as you like, in any order.

**Build a model and observations.** A model comes from a file (`model_from_file`: `.bnet`, `.ginml`, `.zginml`, `.lp`) or from Boolean expressions (`model_from_dict`).
Observations are kept in an `Observations` container:

```python
import pymodrev as mrev

model = mrev.model_from_dict({
    "A": "B",
    "B": "A & !C",
    "C": "!A",
})

obs = mrev.Observations()
obs.steady("o1", {"A": 1, "B": 0, "C": 1})
```

> Expressions use `&`, `|`, `!` and parentheses. The command line prints functions with `&&` and `||`; replace them
> before giving a printed function back to `model_from_dict`.

The other kinds of observations are `notsteady`, `sync_ts`, `async_ts`, `sync_reach` and `async_reach`, and `from_file`
reads `.lp`, `.csv`, `.xls` or `.xlsx` observation files with their updater, as in the command line. A value is `0`, `1`,
`True`/`False` or `"1"`/`"yes"`; `None`, `"NA"` or `"*"` mean "no restriction on this node":

```python
obs = mrev.Observations()
obs.steady("o1", {"A": 1, "B": 0, "C": 1})
obs.notsteady("n1", {"A": 1})
obs.sync_ts("ts1", {0: {"A": 1, "B": 0}, 1: {"A": 0, "B": 1}})   # {time: {node: value}}
obs.async_ts("ts2", {0: {"A": 1}, 1: {"A": 1}})
obs.sync_reach("r1", {"A": 1}, {"A": 0})                         # initial and final states
obs.async_reach("r2", {"A": 1}, {"A": 0})
print(obs.ids)           # ['o1', 'n1', 'ts1', 'ts2', 'r1', 'r2']
```

**Check and repair.** A `Revision` ties a model to its observations and some `Options` (`solutions` is `-s`, `engine` is
`--repair-engine`):

```python
obs = mrev.Observations().steady("o1", {"A": 1, "B": 0, "C": 1})   # back to a single steady state
revision = mrev.Revision(model, obs, mrev.Options(solutions=3))

check = revision.check()                      # a ConsistencyResult
print(check.consistent)                       # False
print(check.inconsistencies)                  # (Inconsistency(nodes=('A', 'C'), profiles=('o1',)),)

result = revision.repair(check)               # a RepairResult (passing the check is optional)
print(result.n_models)                        # 1
print(result.solutions[0].node_repairs[0])    # NodeRepair(node='A', repair_sets=((FlipEdge(source='B', target='A'),),))
print(result.render("c"))                     # A@E,B,A/C@E,A,C   (what `pymodrev -f c` prints)
print(result.to_json())                       # the whole result as JSON
```

**Repaired models** are built lazily, in the order of the command line's `model_N` files, and are independent of each
other and of your model:

```python
import tempfile, pathlib

folder = pathlib.Path(tempfile.mkdtemp())
for i, repaired in enumerate(result.models(), start=1):
    mrev.model_to_file(repaired, folder / f"model_{i}.bnet")   # overwrite=True replaces an existing file
    print(mrev.Revision(repaired, obs).check().consistent)     # True
```

**One-shot helpers** do it in one call, taking the options as keywords:

```python
print(mrev.check(model, obs).consistent)                       # False
result = mrev.repair(model, obs, solutions=2, engine="nearest")
print(result.solutions[0].n_operations)                        # 2
```

A `RepairResult` has `solutions`; each has its `node_repairs`, with their alternative `repair_sets` made of
`FunctionRepair`, `FlipEdge`, `RemoveEdge` and `AddEdge` operations. Results are immutable dataclasses with
`to_dict()` and `to_json()`. `Options` also has `exhaustive_search`, `fixed_nodes`, `fixed_edges` (never repaired) and
`debug`.

**Errors** are typed (all derive from `mrev.PyModRevError`, and the validation ones also from `ValueError`); the library never
calls `sys.exit`:

```python
try:
    mrev.Revision(model, mrev.Observations().steady("o1", {"Z": 1}))
except mrev.UnknownNodeError as error:
    print(error)    # Observations mention node(s) that are not in the model: Z

try:
    mrev.Observations().steady("o1", {"A": 2})
except mrev.ValidationError as error:
    print(error)    # Observation 'o1': node 'A' has the non-binary value 2
```

A `Revision` works on a snapshot of the model and the observations, and never modifies the ones you give it. It can be
used from several threads, which take turns. The library does not configure logging; it logs to the `pymodrev` logger.

---

### Tests

See [tests/README.md](tests/README.md) for how to run the tests and what each one covers.

---

### Contributors
* Filipe Gouveia ([https://github.com/FilipeGouveia](https://github.com/FilipeGouveia))
* Antonio Romeu ([https://github.com/antonioromeu](https://github.com/antonioromeu))
* Pedro T. Monteiro ([https://github.com/ptgm](https://github.com/ptgm))

---

### Cite

P.T. Monteiro, F. Gouveia (2026)
**pyModRev: a Python Tool for Model Revision of Boolean Networks**
Proc. of the 24th Intl. Conf. on Computational Methods in Systems Biology (CMSB'26), LNCS 16678, 56-70
[doi:10.1007/978-3-032-30870-2_4](https://doi.org/10.1007/978-3-032-30870-2_4)
