#!/usr/bin/env python3
"""gen_recompute_parity.py — emit the TS<->Python parity fixture for the browser recompute cores.

`frontend/src/lib/recompute.ts` ports three Python source-of-truth cores so the in-browser
tamper studio can recompute a badge with zero backend / zero LLM cost. To prove that port never
silently drifts, this script runs the REAL Python cores over representative inputs and captures
their outputs as the expected values:

  * pearson    <- catalog.join._pearson
  * gini       <- catalog.derive.gini_from_rows
  * topKShare  <- catalog.derive.topk_share_from_rows

Inputs include the flagship `under5-rate-vs-income-2022` pairs (read from the committed example
story) plus hand-chosen arrays exercising every degenerate guard: n < 3, a constant column,
perfectly-equal and maximally-unequal Gini distributions, and k >= n for topKShare.

Each case is `{fn, args, expected}`; Python None -> JSON null. The Gini/top-k cores take ROWS in
Python (with drop-missing coercion upstream); the TS ports take clean numeric arrays directly, so
we feed pre-cleaned values and adapt them to row dicts here for an apples-to-apples recompute.

Deterministic, stdlib only. Run from anywhere:  /opt/homebrew/bin/python3 eval/gen_recompute_parity.py
"""

from __future__ import annotations

import json
import os
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from catalog.join import _pearson  # noqa: E402
from catalog.derive import gini_from_rows, topk_share_from_rows  # noqa: E402

_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "recompute_parity.json")
_VF = "v"  # row value field for the rows-based Gini / top-k cores


def _rows(values):
    """Adapt a clean numeric array to the row-dict shape the Python concentration cores expect."""
    return [{_VF: v} for v in values]


def _pearson_case(xs, ys):
    return {"fn": "pearson", "args": [xs, ys], "expected": _pearson(xs, ys)}


def _gini_case(values):
    return {"fn": "gini", "args": [values], "expected": gini_from_rows(_rows(values), _VF)}


def _topk_case(values, k):
    return {"fn": "topKShare", "args": [values, k],
            "expected": topk_share_from_rows(_rows(values), _VF, k)}


def _flagship_pairs():
    """The flagship under-5 mortality vs. GDP pairs from the committed example story, if reachable."""
    path = os.path.join(_REPO_ROOT, "frontend", "src", "data", "example-story.json")
    try:
        story = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for ds in story.get("datasets", []):
        if ds.get("id") == "under5-rate-vs-income-2022":
            rows = ds.get("rows", [])
            xs = [float(r["gdp_per_capita"]) for r in rows]
            ys = [float(r["rate_per_1000"]) for r in rows]
            return xs, ys
    return None


def _cases():
    cases = []

    # --- pearson ---
    flagship = _flagship_pairs()
    if flagship is not None:
        cases.append(_pearson_case(*flagship))  # the flagship correlation badge
    cases.append(_pearson_case([1.0, 2.0, 3.0, 4.0, 5.0], [2.0, 4.0, 6.0, 8.0, 10.0]))  # perfect +1
    cases.append(_pearson_case([1.0, 2.0, 3.0, 4.0], [4.0, 3.0, 2.0, 1.0]))             # perfect -1
    cases.append(_pearson_case([1.0, 2.0, 3.0, 5.0, 8.0], [2.0, 1.0, 4.0, 3.0, 7.0]))   # noisy partial
    cases.append(_pearson_case([1.0, 2.0], [3.0, 4.0]))            # edge: n < 3 -> null
    cases.append(_pearson_case([5.0, 5.0, 5.0, 5.0], [1.0, 2.0, 3.0, 4.0]))  # edge: constant x -> null

    # --- gini ---
    cases.append(_gini_case([10.0, 10.0, 10.0, 10.0]))            # perfectly equal -> 0
    cases.append(_gini_case([0.0, 0.0, 0.0, 100.0]))             # maximally unequal -> near (n-1)/n
    cases.append(_gini_case([1.0, 2.0, 3.0, 4.0, 5.0, 6.0]))     # graded
    cases.append(_gini_case([590.0, 2160.0, 720.0, 1240.0]))     # realistic incomes
    cases.append(_gini_case([7.0]))                              # edge: n < 2 -> null
    cases.append(_gini_case([3.0, -1.0, 4.0]))                   # edge: negative -> null
    cases.append(_gini_case([0.0, 0.0, 0.0]))                   # edge: total <= 0 -> null

    # --- topKShare ---
    cases.append(_topk_case([50.0, 30.0, 20.0, 10.0, 5.0], 2))   # top-2 share
    cases.append(_topk_case([1.0, 1.0, 1.0, 1.0], 1))           # uniform, k=1
    cases.append(_topk_case([5.0, 3.0, 2.0], 3))               # edge: k == n -> 1.0
    cases.append(_topk_case([5.0, 3.0, 2.0], 9))               # edge: k > n -> 1.0
    cases.append(_topk_case([5.0, 3.0, 2.0], 0))               # edge: k < 1 -> null
    cases.append(_topk_case([2.0, -1.0, 3.0], 1))              # edge: negative -> null
    cases.append(_topk_case([0.0, 0.0], 1))                   # edge: total <= 0 -> null

    return cases


def main() -> int:
    cases = _cases()
    os.makedirs(os.path.dirname(_OUT), exist_ok=True)
    with open(_OUT, "w", encoding="utf-8") as fh:
        json.dump(cases, fh, indent=2)
        fh.write("\n")
    nulls = sum(1 for c in cases if c["expected"] is None)
    print(f"wrote {_OUT}: {len(cases)} cases ({nulls} None/null)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
