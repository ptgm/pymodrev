"""
The ASP function repair (pymodrev.repair.asp_function) must return exactly the
functions a brute-force enumeration of the nondegenerate monotone functions
finds optimal for the level order of Cury, Monteiro & Chaouiya (Definition 2).
"""
import random

import pytest

from pymodrev.repair.asp_function import (
    ANY, DOWN, HIGH, LOW, UP, level_of, solve_function)


def _all_functions(p):
    n = 1 << p
    out = []
    for mask in range(1, 1 << n):
        up = {s for s in range(n) if mask >> s & 1}
        if any((s | 1 << k) not in up for s in up for k in range(p)):
            continue
        if all(any(s not in up and (s | 1 << k) in up
                   for s in range(n) if not s >> k & 1) for k in range(p)):
            out.append(tuple(sorted(up)))
    return out


FUNCS = {p: _all_functions(p) for p in (2, 3, 4)}


@pytest.mark.parametrize("seed", range(6))
def test_asp_matches_bruteforce(seed):
    rng = random.Random(seed)
    for _ in range(25):
        p = rng.choice([2, 3, 3, 4, 4])
        funcs = FUNCS[p]
        hidden = set(rng.choice(funcs))
        ref = set(rng.choice(funcs))
        rows = [(s, int(s in hidden))
                for s in rng.sample(range(1 << p), rng.randint(1, 1 << p))]
        for direction in (ANY, UP, DOWN):
            for quality in (LOW, HIGH):
                cand = [f for f in funcs
                        if all((s in f) == bool(o) for s, o in rows)
                        and (direction != UP or ref <= set(f))
                        and (direction != DOWN or set(f) <= ref)]
                if cand:
                    pick = (min if quality == LOW else max)
                    target = pick(level_of(p, f) for f in cand)
                    expected = {f for f in cand if level_of(p, f) == target}
                else:
                    expected = set()
                got = set(solve_function(p, rows, ref, direction, quality,
                                         all_optimal=True))
                assert got == expected
                single = list(solve_function(p, rows, ref, direction, quality))
                assert bool(single) == bool(expected)
                if single:
                    assert single[0] in expected
