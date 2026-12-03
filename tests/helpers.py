"""
Shared helpers for the API/CLI tests: discovery of the example cases, and
order-insensitive canonical forms of repair outputs and models, so that the
outputs of different code paths can be compared semantically (set iteration
order inside pymodrev is not deterministic).
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

from pymodrev.network.model import Model
from pymodrev.repair.consistency import get_function_value

PROJECT_ROOT = Path(__file__).parent.parent
EXAMPLES_DIR = PROJECT_ROOT / "examples"
CORRUPTED_DIR = Path(__file__).parent / "data" / "corrupted"

MODEL_EXTENSIONS = (".bnet", ".lp", ".zginml", ".ginml")


# --------------------------------------------------------------------------- #
# cases
# --------------------------------------------------------------------------- #
class Case:
    """A model file with its observation files: ``obs = [(path, updater)]``."""

    def __init__(self, case_id: str, model: Path, obs: List[Tuple[Path, str]]):
        self.id = case_id
        self.model = model
        self.obs = obs

    def __repr__(self) -> str:
        return f"Case({self.id})"

    def copy_to(self, directory: Path) -> "Case":
        """Copy the model and the observation files to ``directory``."""
        import shutil
        directory.mkdir(parents=True, exist_ok=True)
        model = directory / self.model.name
        shutil.copy(self.model, model)
        obs = []
        for path, updater in self.obs:
            target = directory / path.name
            shutil.copy(path, target)
            obs.append((target, updater))
        return Case(self.id, model, obs)

    def cli_args(self, *extra: str) -> List[str]:
        args = ["-m", str(self.model), "-obs"]
        for path, updater in self.obs:
            args += [str(path), updater]
        return args + list(extra)


def _example_case(example_dir: Path) -> Case | None:
    model = None
    for ext in MODEL_EXTENSIONS:
        candidate = example_dir / f"model{ext}"
        if candidate.exists():
            model = candidate
            break
    if model is None:
        return None
    stems: Dict[str, Path] = {}
    for f in sorted(example_dir.iterdir()):
        if f.name.startswith("model") or f.suffix not in (".lp", ".csv"):
            continue
        # prefer the .lp version when both exist
        if f.stem not in stems or f.suffix == ".lp":
            stems[f.stem] = f
    if not stems:
        return None
    obs = [(path, stem.split("_")[0]) for stem, path in sorted(stems.items())]
    rel = example_dir.relative_to(EXAMPLES_DIR)
    return Case(f"examples/{rel.as_posix()}", model, obs)


def example_cases() -> List[Case]:
    cases = []
    for category in sorted(EXAMPLES_DIR.iterdir()):
        if not category.is_dir():
            continue
        for example_dir in sorted(category.iterdir()):
            if example_dir.is_dir():
                case = _example_case(example_dir)
                if case is not None:
                    cases.append(case)
    return cases


def corrupted_cases() -> List[Case]:
    cases = []
    for d in sorted(CORRUPTED_DIR.iterdir()) if CORRUPTED_DIR.exists() else []:
        if (d / "model.bnet").exists():
            updater = (d / "kind").read_text().strip()
            cases.append(Case(f"corrupted/{d.name}", d / "model.bnet",
                              [(d / "obs.csv", updater)]))
    return cases


def all_cases() -> List[Case]:
    return example_cases() + corrupted_cases()


# --------------------------------------------------------------------------- #
# canonical forms
# --------------------------------------------------------------------------- #
def canon_function_text(text: str):
    """'(B && A) || (D && !C)' -> a canonical, order-free form."""
    clauses = []
    for clause in text.split("||"):
        clean = clause.replace("(", "").replace(")", "").strip()
        if clean:
            clauses.append(tuple(sorted(v.strip() for v in clean.split("&&"))))
    return tuple(sorted(clauses))


def canon_solution(sol: dict):
    """Canonical (hashable, order-free) form of one JSON solution object."""
    nodes = []
    for node in sol["node_repairs"]:
        repair_sets = set()
        for rs in node["repair_set"]:
            if not rs:
                continue   # the {} separators between repair sets
            ops = set()
            for r in rs["repairs"]:
                if r["type"] == "F":
                    ops.add(("F", canon_function_text(r["value"])))
                else:
                    ops.add((r["type"], r["value"], r.get("sign")))
            repair_sets.add(frozenset(ops))
        nodes.append((node["node"], frozenset(repair_sets)))
    return (bool(sol["suboptimal"]), sol["solution_repairs"],
            frozenset(nodes))


def json_stream(text: str) -> List[dict]:
    """Parses concatenated JSON objects (what ``-f j`` prints for -s 3/4)."""
    decoder = json.JSONDecoder()
    out, i, text = [], 0, text.strip()
    while i < len(text):
        obj, j = decoder.raw_decode(text, i)
        out.append(obj)
        i = j
        while i < len(text) and text[i].isspace():
            i += 1
    return out


def canon_solutions(solutions: List[dict]) -> frozenset:
    return frozenset(canon_solution(s) for s in solutions)


def canon_check(doc: dict):
    """Canonical form of the JSON of a consistency check."""
    if doc["consistent"]:
        return ("consistent",)
    items = frozenset((frozenset(i["nodes"]), frozenset(i["profiles"]))
                      for i in doc.get("inconsistencies", []))
    return ("inconsistent", items)


def model_signature(model: Model) -> tuple:
    """
    Semantic signature of a model: per node, its regulators with the sign of
    each edge and the truth table of its function over the sorted regulators.
    """
    sig = []
    for node_id in sorted(model.nodes):
        node = model.nodes[node_id]
        edges = sorted((e.start_node.identifier, e.sign)
                       for start in model.graph.values() for e in start
                       if e.end_node.identifier == node_id)
        function = node.function
        table = ""
        if function is not None:
            regs = sorted(function.regulators)
            bits = []
            for values in itertools.product((0, 1), repeat=len(regs)):
                bits.append("1" if get_function_value(
                    model, function, dict(zip(regs, values))) else "0")
            table = "".join(bits)
        sig.append((node_id, tuple(edges), table))
    return tuple(sig)


def canon_models(signatures: List[tuple]) -> List[str]:
    """Order-free (multiset) form of a collection of model signatures."""
    return sorted(json.dumps(s) for s in signatures)


def iter_chunks(items, n) -> Iterator[list]:
    items = list(items)
    for i in range(0, len(items), n):
        yield items[i:i + n]
