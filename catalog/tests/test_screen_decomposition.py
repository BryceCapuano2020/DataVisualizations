#!/usr/bin/env python3
"""Tests for catalog/screen.py's DECOMPOSE mode (mode 8): the DESCRIPTIVE association-
decomposition screen.

screen_decomposition runs derive.decompose_association and reports the UNADJUSTED association
of the focal with the outcome (total_r), the ADJUSTED association after adjusting for the
adjustor set (adjusted_r), and the share of the association accounted for by it. A confounded
cross-section fixture (the focal–outcome association attenuates after adjusting for the
adjustor) makes the assertions deterministic. Strictly descriptive throughout — never a causal
claim. Pure-stdlib unittest, mirroring the fixture style of test_screen_within.py.
"""

import csv
import math
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog.screen import screen_decomposition


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def _write_confounded_cross_section(td, n=120):
    """A moderate, realistic confound: latent z; focal x = 0.5z + noise (correlated with z but
    NOT severely collinear); outcome y = 0.6z + 0.5x + noise. The x–y association attenuates —
    but does not vanish — after adjusting for z. Deterministic 'noise' for a stable test.
    Each series is its own single-year cross-section CSV joined on iso3."""
    out, foc, adj = [], [], []
    for i in range(n):
        z = i / 20.0
        x = 0.5 * z + (math.sin(i * 1.7) + math.cos(i * 0.9)) * 0.6
        y = 0.6 * z + 0.5 * x + (math.sin(i * 2.3) + math.cos(i * 1.1)) * 0.6
        iso = f"E{i}"
        out.append([iso, y])
        foc.append([iso, x])
        adj.append([iso, z])
    _write_csv(td, "outcome", ["iso3", "yv"], out)
    _write_csv(td, "focal", ["iso3", "xv"], foc)
    _write_csv(td, "adjustor", ["iso3", "zv"], adj)


class TestScreenDecomposition(unittest.TestCase):

    def test_association_attenuates_after_adjusting(self):
        with tempfile.TemporaryDirectory() as td:
            _write_confounded_cross_section(td)
            res = screen_decomposition("outcome", "focal", ["adjustor"], data_dir=td)
            self.assertNotIn("error", res, res.get("error"))
            self.assertEqual(res["mode"], "decomposition")
            self.assertEqual(res["outcome"], "outcome")
            self.assertEqual(res["focal"], "focal")
            self.assertEqual(res["adjustors"], ["adjustor"])
            for key in ("total_r", "adjusted_r", "share_accounted"):
                self.assertIn(key, res)
                self.assertIsNotNone(res[key])
            # The observed association attenuates after adjusting for the adjustor.
            self.assertLess(abs(res["adjusted_r"]), abs(res["total_r"]))
            self.assertGreater(res["share_accounted"], 0.0)
            # VIF diagnostics surfaced for the focal and each adjustor.
            self.assertIsNotNone(res["focal_vif"])
            # The adjustor value column is named by its dataset id (multi_join convention).
            self.assertIn("adjustor", res["adjustor_vifs"])

    def test_undefined_returns_error_dict(self):
        # A constant focal (zero variance) -> no association to decompose -> error dict.
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "outcome", ["iso3", "yv"],
                       [[f"E{i}", float(i)] for i in range(30)])
            _write_csv(td, "focal", ["iso3", "xv"],
                       [[f"E{i}", 5.0] for i in range(30)])  # constant -> undefined
            _write_csv(td, "adjustor", ["iso3", "zv"],
                       [[f"E{i}", float(i % 4)] for i in range(30)])
            res = screen_decomposition("outcome", "focal", ["adjustor"], data_dir=td)
            self.assertIn("error", res)
            self.assertEqual(res["outcome"], "outcome")


if __name__ == "__main__":
    unittest.main()
