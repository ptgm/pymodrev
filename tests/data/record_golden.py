"""
Records the golden CLI outputs (``tests/data/golden_cli.json``) used by
``tests/test_golden_cli.py`` as the characterization of the command line.

It was run on the code of v0.6.0 (before the API/CLI refactor) over every
example and every small corrupted case, for ``-t c|r|m``, ``-s 1..4`` and both
repair engines.  The outputs are stored in a canonical, order-free form
(see ``tests/helpers.py``).  Re-run it only on purpose::

    VIRTUAL_ENV=/usr PYTHONPATH=src python tests/data/record_golden.py [-j 2]
"""

from __future__ import annotations

import contextlib
import io
import json
import multiprocessing as mp
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import helpers  # noqa: E402

TIMEOUT = 15
OUT = Path(__file__).with_name("golden_cli.json")
SOLUTIONS = (1, 2, 3, 4)
ENGINES = ("nearest", "hasse")


def tasks():
    out = []
    for case in helpers.all_cases():
        out.append((case.id, "c", 1, "nearest"))
        for s in SOLUTIONS:
            for engine in ENGINES:
                out.append((case.id, "r", s, engine))
        for s in (1, 4):
            for engine in ENGINES:
                out.append((case.id, "m", s, engine))
    return out


def run_one(task, queue):
    from pymodrev import cli
    from pymodrev.parsers.parser_factory import get_parser
    from pymodrev.network.model import Model

    case_id, kind, s, engine = task
    case = {c.id: c for c in helpers.all_cases()}[case_id]
    with tempfile.TemporaryDirectory() as tmp:
        case = case.copy_to(Path(tmp))
        fmt = "j" if kind in ("c", "r") else "c"
        argv = case.cli_args("-t", kind, "-s", str(s), "-f", fmt,
                             "--repair-engine", engine)
        sys.argv = ["pymodrev"] + argv
        buf = io.StringIO()
        rc = 0
        with contextlib.redirect_stdout(buf):
            try:
                cli.main()
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        text = buf.getvalue()
        rec = {"rc": rc}
        if kind == "c":
            rec["doc"] = json.loads(text)
        elif kind == "r":
            rec["solutions"] = helpers.json_stream(text) if text.strip() else []
        else:
            prefix, ext = case.model.stem, case.model.suffix
            files = sorted(case.model.parent.glob(f"{prefix}_[0-9]*{ext}"))
            sigs = []
            for f in files:
                model = Model()
                get_parser(str(f)).read(model, str(f))
                sigs.append(helpers.model_signature(model))
            rec["models"] = [json.loads(json.dumps(x)) for x in sigs]
            rec["n_printed"] = len(re.findall(r"^Repaired model: ", text, re.M))
        queue.put(rec)


def main():
    jobs = 2
    if "-j" in sys.argv:
        jobs = int(sys.argv[sys.argv.index("-j") + 1])
    ctx = mp.get_context("fork")
    todo = tasks()
    results, lock = {}, threading.Lock()
    it = iter(todo)

    def worker():
        while True:
            with lock:
                try:
                    task = next(it)
                except StopIteration:
                    return
            q = ctx.Queue()
            p = ctx.Process(target=run_one, args=(task, q))
            t = time.time()
            p.start()
            p.join(TIMEOUT)
            key = "|".join(map(str, task))
            if p.is_alive():
                p.terminate()
                p.join()
                rec = {"timeout": True}
            else:
                try:
                    rec = q.get(timeout=5)
                except Exception:
                    rec = {"crash": True}
            with lock:
                results[key] = rec
                print(f"{len(results)}/{len(todo)} {key} {time.time() - t:.1f}s",
                      flush=True)

    threads = [threading.Thread(target=worker) for _ in range(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    OUT.write_text(json.dumps(dict(sorted(results.items())), indent=0,
                              separators=(",", ":")))
    print("written", OUT, "timeouts:",
          sum(1 for r in results.values() if r.get("timeout")),
          "crashes:", sum(1 for r in results.values() if r.get("crash")))


if __name__ == "__main__":
    main()
