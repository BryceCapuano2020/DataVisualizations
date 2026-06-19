#!/usr/bin/env python3
"""Tests for catalog/derive.py — the synthesis primitives.

Pure-stdlib unittest, no network, no disk catalog data. CSV fixtures are written to
a tempdir and passed via data_dir= override (mirrors test_join.py).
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

from catalog.derive import (
    multi_join, per_capita, ratio, per_dollar, index_to_base, residualize,
    join_sources, control_for, decompose_association,
    _ols_simple, _is_right_skewed, _sample_skewness,
)
from catalog.join import _pearson


def _write_csv(td, eid, headers, rows):
    with open(Path(td) / f"{eid}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


# ---------------------------------------------------------------------------
# Multi-way inner join.
# ---------------------------------------------------------------------------

class TestMultiJoin(unittest.TestCase):

    def test_three_way_inner_join(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "va"], [
                ["USA", "2020", "1"], ["FRA", "2020", "2"], ["DEU", "2020", "3"],
            ])
            _write_csv(td, "b", ["iso3", "year", "vb"], [
                ["USA", "2020", "10"], ["FRA", "2020", "20"], ["DEU", "2020", "30"],
            ])
            _write_csv(td, "c", ["iso3", "year", "vc"], [
                ["USA", "2020", "100"], ["FRA", "2020", "200"],
                # DEU missing from c -> dropped from the inner join
            ])
            res = multi_join(["a", "b", "c"], data_dir=td)
            self.assertEqual(res["n"], 2)
            isos = {r["iso3"] for r in res["rows"]}
            self.assertEqual(isos, {"USA", "FRA"})
            # Each row carries one value column per input, named by id.
            self.assertEqual(res["value_fields"], ["a", "b", "c"])
            usa = next(r for r in res["rows"] if r["iso3"] == "USA")
            self.assertEqual((usa["a"], usa["b"], usa["c"]), (1.0, 10.0, 100.0))

    def test_duplicate_key_guard_preserved(self):
        """multi_join must raise on a duplicate join key in ANY input (join.py guard)."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "va"], [["USA", "2020", "1"]])
            _write_csv(td, "b", ["iso3", "year", "vb"], [
                ["USA", "2020", "10"], ["USA", "2020", "11"],  # dup!
            ])
            _write_csv(td, "c", ["iso3", "year", "vc"], [["USA", "2020", "100"]])
            with self.assertRaises(ValueError) as ctx:
                multi_join(["a", "b", "c"], data_dir=td)
            self.assertIn("duplicate", str(ctx.exception).lower())

    def test_hyphenated_ids_become_safe_fields(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "co2-pc", ["iso3", "year", "v"], [["USA", "2020", "1"]])
            _write_csv(td, "gdp-pc", ["iso3", "year", "v"], [["USA", "2020", "2"]])
            _write_csv(td, "life-x", ["iso3", "year", "v"], [["USA", "2020", "3"]])
            res = multi_join(["co2-pc", "gdp-pc", "life-x"], data_dir=td)
            self.assertEqual(res["value_fields"], ["co2_pc", "gdp_pc", "life_x"])

    def test_raises_without_shared_key(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "v"], [["USA", "1"]])
            _write_csv(td, "b", ["iso3", "v"], [["USA", "2"]])
            _write_csv(td, "c", ["fips", "v"], [["01", "3"]])  # no shared key with a/b
            with self.assertRaises(ValueError):
                multi_join(["a", "b", "c"], data_dir=td)


# ---------------------------------------------------------------------------
# Derived metrics.
# ---------------------------------------------------------------------------

class TestDerivedMetrics(unittest.TestCase):

    def test_per_capita(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "total", ["iso3", "year", "emissions"], [
                ["USA", "2020", "1000"], ["FRA", "2020", "300"],
            ])
            _write_csv(td, "pop", ["iso3", "year", "population"], [
                ["USA", "2020", "100"], ["FRA", "2020", "60"],
            ])
            res = per_capita("total", "pop", data_dir=td)
            self.assertEqual(res["n"], 2)
            usa = next(r for r in res["rows"] if r["iso3"] == "USA")
            self.assertAlmostEqual(usa["per_capita"], 10.0)
            fra = next(r for r in res["rows"] if r["iso3"] == "FRA")
            self.assertAlmostEqual(fra["per_capita"], 5.0)

    def test_per_capita_skips_zero_population(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "total", ["iso3", "year", "x"], [
                ["USA", "2020", "1000"], ["ZZZ", "2020", "5"],
            ])
            _write_csv(td, "pop", ["iso3", "year", "population"], [
                ["USA", "2020", "100"], ["ZZZ", "2020", "0"],  # zero pop -> skipped
            ])
            res = per_capita("total", "pop", data_dir=td)
            self.assertEqual(res["n"], 1)

    def test_ratio_and_per_dollar(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "co2", ["iso3", "year", "co2"], [
                ["USA", "2020", "20"], ["FRA", "2020", "5"],
            ])
            _write_csv(td, "gdp", ["iso3", "year", "gdp"], [
                ["USA", "2020", "1000"], ["FRA", "2020", "500"],
            ])
            res = ratio("co2", "gdp", data_dir=td)
            usa = next(r for r in res["rows"] if r["iso3"] == "USA")
            self.assertAlmostEqual(usa["ratio"], 0.02)
            # per_dollar is the same math under a clearer name.
            pd = per_dollar("co2", "gdp", data_dir=td)
            self.assertEqual(pd["op"], "per_dollar")
            usa2 = next(r for r in pd["rows"] if r["iso3"] == "USA")
            self.assertAlmostEqual(usa2["per_dollar"], 0.02)

    def test_ratio_skips_zero_denominator(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "x", ["iso3", "year", "x"], [
                ["USA", "2020", "20"], ["ZZZ", "2020", "5"],
            ])
            _write_csv(td, "y", ["iso3", "year", "y"], [
                ["USA", "2020", "10"], ["ZZZ", "2020", "0"],  # zero denom -> skipped
            ])
            res = ratio("x", "y", data_dir=td)
            self.assertEqual(res["n"], 1)

    def test_index_to_base_panel(self):
        """Each entity is indexed to its OWN base-year value = 100."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "series", ["iso3", "year", "v"], [
                ["USA", "2000", "50"], ["USA", "2010", "75"], ["USA", "2020", "100"],
                ["FRA", "2000", "20"], ["FRA", "2010", "30"], ["FRA", "2020", "40"],
            ])
            res = index_to_base("series", "2000", by="iso3", data_dir=td)
            usa = {r["year"]: r["index"] for r in res["rows"] if r["iso3"] == "USA"}
            self.assertAlmostEqual(usa["2000"], 100.0)
            self.assertAlmostEqual(usa["2010"], 150.0)
            self.assertAlmostEqual(usa["2020"], 200.0)
            fra = {r["year"]: r["index"] for r in res["rows"] if r["iso3"] == "FRA"}
            self.assertAlmostEqual(fra["2020"], 200.0)  # 40/20*100

    def test_index_to_base_drops_entities_missing_base_year(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "series", ["iso3", "year", "v"], [
                ["USA", "2000", "50"], ["USA", "2010", "75"],
                ["FRA", "2010", "30"],  # no 2000 base -> FRA dropped entirely
            ])
            res = index_to_base("series", "2000", by="iso3", data_dir=td)
            isos = {r["iso3"] for r in res["rows"]}
            self.assertEqual(isos, {"USA"})

    def test_index_to_base_requires_year_column(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "noyears", ["iso3", "v"], [["USA", "1"]])
            with self.assertRaises(ValueError):
                index_to_base("noyears", "2000", data_dir=td)


# ---------------------------------------------------------------------------
# Residualize / control-for-confounder — the marquee primitive.
# ---------------------------------------------------------------------------

class TestResidualize(unittest.TestCase):

    def test_ols_simple(self):
        # y = 2x + 1 exactly.
        fit = _ols_simple([0, 1, 2, 3], [1, 3, 5, 7])
        self.assertIsNotNone(fit)
        slope, intercept = fit
        self.assertAlmostEqual(slope, 2.0)
        self.assertAlmostEqual(intercept, 1.0)

    def test_ols_none_for_constant_x(self):
        self.assertIsNone(_ols_simple([5, 5, 5], [1, 2, 3]))

    def test_confound_collapses_correlation(self):
        """THE confound case: outcome and predictor are BOTH pure functions of a
        control (wealth). Raw r is high; after partialling out the control the
        partial r is ~0 — proving the link was the confounder all along."""
        with tempfile.TemporaryDirectory() as td:
            # control C is the only real driver. outcome = 3C + noise_o,
            # predictor = 2C + noise_p, where noise_o and noise_p are INDEPENDENT.
            # So predictor<->outcome correlate ONLY through C; partial r ~ 0.
            iso = [f"C{i:03d}" for i in range(60)]
            controls = [float(i) for i in range(60)]
            # Independent, deterministic, mean-zero "noise" patterns (orthogonal-ish).
            noise_o = [((i * 7) % 11) - 5 for i in range(60)]
            noise_p = [((i * 5) % 13) - 6 for i in range(60)]
            outcome = [3.0 * c + no for c, no in zip(controls, noise_o)]
            predictor = [2.0 * c + npz for c, npz in zip(controls, noise_p)]

            _write_csv(td, "outcome", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{outcome[i]}"] for i in range(60)])
            _write_csv(td, "predictor", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{predictor[i]}"] for i in range(60)])
            _write_csv(td, "control", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{controls[i]}"] for i in range(60)])

            res = residualize("outcome", "predictor", "control", data_dir=td)
            raw = res["stats"]["raw_r"]
            partial = res["stats"]["partial_r"]
            self.assertEqual(res["stats"]["n"], 60)
            # Raw correlation is strong (both ride the control).
            self.assertGreater(abs(raw), 0.85)
            # After controlling for the confounder it collapses toward zero.
            self.assertLess(abs(partial), 0.15)
            # And the control explains each series strongly.
            self.assertGreater(abs(res["stats"]["r_control_outcome"]), 0.9)
            self.assertGreater(abs(res["stats"]["r_control_predictor"]), 0.9)

    def test_genuine_link_survives_control(self):
        """Negative control: when the predictor->outcome link is REAL (not via the
        control), the partial r stays high after residualizing."""
        with tempfile.TemporaryDirectory() as td:
            iso = [f"C{i:03d}" for i in range(60)]
            predictor = [float(i) for i in range(60)]
            control = [((i * 3) % 17) for i in range(60)]   # unrelated to predictor
            # outcome is a direct function of the predictor (+ tiny control term).
            outcome = [4.0 * p + 0.1 * c for p, c in zip(predictor, control)]
            _write_csv(td, "outcome", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{outcome[i]}"] for i in range(60)])
            _write_csv(td, "predictor", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{predictor[i]}"] for i in range(60)])
            _write_csv(td, "control", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{control[i]}"] for i in range(60)])
            res = residualize("outcome", "predictor", "control", data_dir=td)
            self.assertGreater(abs(res["stats"]["raw_r"]), 0.9)
            self.assertGreater(abs(res["stats"]["partial_r"]), 0.9)  # survives

    def test_residual_columns_attached(self):
        with tempfile.TemporaryDirectory() as td:
            for name, mul in (("outcome", 3), ("predictor", 2), ("control", 1)):
                _write_csv(td, name, ["iso3", "year", "v"],
                           [[f"C{i}", "2020", f"{mul*i + (i%3)}"] for i in range(10)])
            res = residualize("outcome", "predictor", "control", data_dir=td)
            self.assertIn("resid_outcome", res["columns"])
            self.assertIn("resid_predictor", res["columns"])
            for r in res["rows"]:
                self.assertIn("resid_outcome", r)
                self.assertIn("resid_predictor", r)

    def test_partial_r_matches_pearson_of_residuals(self):
        """The reported partial_r must equal Pearson(resid_predictor, resid_outcome)
        recomputed from the shipped residual columns (integrity-gate parity)."""
        with tempfile.TemporaryDirectory() as td:
            for name, mul, off in (("outcome", 3, 7), ("predictor", 2, 5), ("control", 1, 0)):
                _write_csv(td, name, ["iso3", "year", "v"],
                           [[f"C{i}", "2020", f"{mul*i + ((i*off) % 9)}"] for i in range(40)])
            res = residualize("outcome", "predictor", "control", data_dir=td)
            rp = [r["resid_predictor"] for r in res["rows"]]
            ro = [r["resid_outcome"] for r in res["rows"]]
            self.assertAlmostEqual(res["stats"]["partial_r"], _pearson(rp, ro), places=10)

    def test_raises_when_too_few_rows(self):
        with tempfile.TemporaryDirectory() as td:
            for name in ("outcome", "predictor", "control"):
                _write_csv(td, name, ["iso3", "year", "v"], [["USA", "2020", "1"]])
            with self.assertRaises(ValueError):
                residualize("outcome", "predictor", "control", data_dir=td)

    def test_raises_on_constant_control(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "outcome", ["iso3", "year", "v"],
                       [[f"C{i}", "2020", f"{i}"] for i in range(5)])
            _write_csv(td, "predictor", ["iso3", "year", "v"],
                       [[f"C{i}", "2020", f"{2*i}"] for i in range(5)])
            _write_csv(td, "control", ["iso3", "year", "v"],
                       [[f"C{i}", "2020", "5"] for i in range(5)])  # constant
            with self.assertRaises(ValueError):
                residualize("outcome", "predictor", "control", data_dir=td)


# ---------------------------------------------------------------------------
# Honesty guards: log-control for skewed wealth-like controls + pooled panels.
# ---------------------------------------------------------------------------

class TestSkewDetection(unittest.TestCase):

    def test_skewness_sign(self):
        # Symmetric -> ~0; long upper tail -> positive.
        self.assertAlmostEqual(_sample_skewness([1, 2, 3, 4, 5]), 0.0, places=6)
        self.assertGreater(_sample_skewness([1, 1, 1, 1, 100]), 1.0)

    def test_right_skewed_flag_fires_on_exponential_control(self):
        # GDP/income-like: exponentially spaced (right-skewed, all positive).
        xs = [math.exp(i / 3.0) for i in range(40)]
        self.assertTrue(_is_right_skewed(xs))

    def test_right_skewed_flag_quiet_on_symmetric_control(self):
        # Evenly spaced symmetric series -> not right-skewed.
        xs = [float(i) for i in range(40)]
        self.assertFalse(_is_right_skewed(xs))


class TestLogControl(unittest.TestCase):

    def test_linear_survives_but_logcontrol_collapses(self):
        """THE production bug class: outcome and predictor are both LOG-linear in a
        right-skewed positive control. Residualizing on the RAW control underfits the
        log effect and leaves wealth variance behind -> linear partial says 'survives',
        while residualizing on ln(control) collapses it to ~0 (the honest verdict)."""
        with tempfile.TemporaryDirectory() as td:
            iso = [f"C{i:03d}" for i in range(80)]
            # Right-skewed positive control (wealth): exponentially spaced.
            control = [math.exp(i / 8.0) for i in range(80)]
            lc = [math.log(c) for c in control]
            # Both series are LINEAR IN ln(control) + INDEPENDENT mean-zero noise.
            # So they correlate ONLY through ln(control): the log-control partial ~ 0.
            noise_o = [((i * 7) % 11) - 5 for i in range(80)]
            noise_p = [((i * 5) % 13) - 6 for i in range(80)]
            outcome = [3.0 * l + no for l, no in zip(lc, noise_o)]
            predictor = [2.0 * l + npz for l, npz in zip(lc, noise_p)]

            _write_csv(td, "outcome", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{outcome[i]}"] for i in range(80)])
            _write_csv(td, "predictor", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{predictor[i]}"] for i in range(80)])
            _write_csv(td, "control", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{control[i]}"] for i in range(80)])

            res = residualize("outcome", "predictor", "control", data_dir=td)
            s = res["stats"]
            # Control is correctly flagged as right-skewed & positive.
            self.assertTrue(s["control_right_skewed"])
            self.assertTrue(s["control_positive"])
            self.assertIsNotNone(s["partial_r_logcontrol"])
            # The bug: LINEAR control leaves real residual correlation ("survives").
            self.assertGreater(abs(s["partial_r"]), 0.3)
            # The fix: LOG control collapses it toward zero ("collapses").
            self.assertLess(abs(s["partial_r_logcontrol"]), 0.15)
            # Headline must use the honest log-control number.
            self.assertEqual(s["headline_partial_r"], s["partial_r_logcontrol"])

    def test_logcontrol_none_when_control_not_positive(self):
        """A right-skewed control with a non-positive value cannot be logged ->
        partial_r_logcontrol is None and the headline falls back to the linear one."""
        with tempfile.TemporaryDirectory() as td:
            iso = [f"C{i:03d}" for i in range(40)]
            control = [math.exp(i / 6.0) - 3.0 for i in range(40)]  # first values <= 0
            self.assertTrue(any(c <= 0 for c in control))
            outcome = [2.0 * i + (i % 3) for i in range(40)]
            predictor = [3.0 * i + (i % 5) for i in range(40)]
            _write_csv(td, "outcome", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{outcome[i]}"] for i in range(40)])
            _write_csv(td, "predictor", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{predictor[i]}"] for i in range(40)])
            _write_csv(td, "control", ["iso3", "year", "v"],
                       [[iso[i], "2020", f"{control[i]}"] for i in range(40)])
            res = residualize("outcome", "predictor", "control", data_dir=td)
            s = res["stats"]
            self.assertFalse(s["control_positive"])
            self.assertIsNone(s["partial_r_logcontrol"])
            self.assertEqual(s["headline_partial_r"], s["partial_r"])


class TestPooledPanelWarning(unittest.TestCase):

    def test_pooled_flag_set_for_multi_year_panel(self):
        """Join key includes 'year' spanning >1 year -> pooled=True with the right
        n_years / n_entities (each entity counted once per year it appears)."""
        with tempfile.TemporaryDirectory() as td:
            rows_o, rows_p, rows_c = [], [], []
            entities = [f"C{i:02d}" for i in range(10)]
            years = ["2018", "2019", "2020"]
            for e_i, e in enumerate(entities):
                for y_i, y in enumerate(years):
                    base = e_i * 3 + y_i
                    rows_o.append([e, y, f"{2.0 * base + (base % 3)}"])
                    rows_p.append([e, y, f"{3.0 * base + (base % 5)}"])
                    rows_c.append([e, y, f"{1.0 + base}"])
            _write_csv(td, "outcome", ["iso3", "year", "v"], rows_o)
            _write_csv(td, "predictor", ["iso3", "year", "v"], rows_p)
            _write_csv(td, "control", ["iso3", "year", "v"], rows_c)
            res = residualize("outcome", "predictor", "control", data_dir=td)
            s = res["stats"]
            self.assertTrue(s["pooled"])
            self.assertEqual(s["n_years"], 3)
            self.assertEqual(s["n_entities"], 10)
            self.assertEqual(s["n"], 30)

    def test_not_pooled_for_single_year_cross_section(self):
        """One distinct year -> pooled=False even though 'year' is in the key."""
        with tempfile.TemporaryDirectory() as td:
            for name, mul in (("outcome", 3), ("predictor", 2), ("control", 1)):
                _write_csv(td, name, ["iso3", "year", "v"],
                           [[f"C{i}", "2020", f"{mul * i + (i % 3)}"] for i in range(20)])
            res = residualize("outcome", "predictor", "control", data_dir=td)
            s = res["stats"]
            self.assertFalse(s["pooled"])
            self.assertEqual(s["n_years"], 1)
            self.assertEqual(s["n_entities"], 20)


# ---------------------------------------------------------------------------
# One-call synthesis wrappers: join_sources + control_for.
# ---------------------------------------------------------------------------

class TestJoinSources(unittest.TestCase):

    def test_shared_key_detected_and_lineage(self):
        """Auto-detects the [iso3, year] intersection and carries derived_from = root ids."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "va"], [
                ["USA", "2020", "1"], ["FRA", "2020", "2"], ["DEU", "2020", "3"],
            ])
            _write_csv(td, "b", ["iso3", "year", "vb"], [
                ["USA", "2020", "10"], ["FRA", "2020", "20"], ["DEU", "2020", "30"],
            ])
            res = join_sources(["a", "b"], data_dir=td)
            self.assertEqual(res["on"], ["iso3", "year"])
            self.assertEqual(res["derived_from"], ["a", "b"])
            self.assertEqual(res["n"], 3)
            self.assertIsNone(res["normalized_field"])
            # Join keys are string-typed (CSV-native), values floated.
            usa = next(r for r in res["rows"] if r["iso3"] == "USA")
            self.assertIsInstance(usa["iso3"], str)
            self.assertIsInstance(usa["year"], str)
            self.assertEqual((usa["a"], usa["b"]), (1.0, 10.0))

    def test_equals_underlying_multi_join(self):
        """Without slicing/normalizing, join_sources is multi_join verbatim + lineage."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "va"], [["USA", "2020", "1"]])
            _write_csv(td, "b", ["iso3", "year", "vb"], [["USA", "2020", "9"]])
            mj = multi_join(["a", "b"], data_dir=td)
            js = join_sources(["a", "b"], data_dir=td)
            self.assertEqual(js["rows"], mj["rows"])
            self.assertEqual(js["value_fields"], mj["value_fields"])

    def test_single_year_cross_section(self):
        """year=YYYY slices the joined panel to that one cross-section."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "va"], [
                ["USA", "2019", "1"], ["USA", "2020", "2"],
                ["FRA", "2019", "3"], ["FRA", "2020", "4"],
            ])
            _write_csv(td, "b", ["iso3", "year", "vb"], [
                ["USA", "2019", "10"], ["USA", "2020", "20"],
                ["FRA", "2019", "30"], ["FRA", "2020", "40"],
            ])
            res = join_sources(["a", "b"], year=2020, data_dir=td)
            self.assertEqual(res["year"], "2020")
            self.assertEqual(res["n"], 2)
            self.assertTrue(all(r["year"] == "2020" for r in res["rows"]))

    def test_auto_year_picks_max_n(self):
        with tempfile.TemporaryDirectory() as td:
            # 2020 has 2 joinable entities, 2019 only 1 -> "auto" picks 2020.
            _write_csv(td, "a", ["iso3", "year", "va"], [
                ["USA", "2019", "1"], ["USA", "2020", "2"], ["FRA", "2020", "4"],
            ])
            _write_csv(td, "b", ["iso3", "year", "vb"], [
                ["USA", "2019", "10"], ["USA", "2020", "20"], ["FRA", "2020", "40"],
            ])
            res = join_sources(["a", "b"], year="auto", data_dir=td)
            self.assertEqual(res["year"], "2020")
            self.assertEqual(res["n"], 2)

    def test_normalize_by_per_capita_path(self):
        """normalize_by names a denominator -> a per-capita/ratio column = first/denominator."""
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "emissions", ["iso3", "year", "co2"], [
                ["USA", "2020", "1000"], ["FRA", "2020", "300"],
            ])
            _write_csv(td, "pop", ["iso3", "year", "population"], [
                ["USA", "2020", "100"], ["FRA", "2020", "60"],
            ])
            res = join_sources(["emissions", "pop"], normalize_by="pop", data_dir=td)
            self.assertEqual(res["normalized_field"], "per_pop")
            self.assertIn("per_pop", res["columns"])
            usa = next(r for r in res["rows"] if r["iso3"] == "USA")
            self.assertAlmostEqual(usa["per_pop"], 10.0)   # 1000/100
            fra = next(r for r in res["rows"] if r["iso3"] == "FRA")
            self.assertAlmostEqual(fra["per_pop"], 5.0)    # 300/60
            # Matches per_capita() exactly (same denominator core).
            pc = per_capita("emissions", "pop", data_dir=td)
            pc_usa = next(r for r in pc["rows"] if r["iso3"] == "USA")
            self.assertAlmostEqual(usa["per_pop"], pc_usa["per_capita"])

    def test_normalize_skips_zero_denominator(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "x", ["iso3", "year", "x"], [
                ["USA", "2020", "1000"], ["ZZZ", "2020", "5"],
            ])
            _write_csv(td, "den", ["iso3", "year", "d"], [
                ["USA", "2020", "100"], ["ZZZ", "2020", "0"],  # zero denom -> dropped
            ])
            res = join_sources(["x", "den"], normalize_by="den", out_field="rate",
                               data_dir=td)
            self.assertEqual(res["normalized_field"], "rate")
            self.assertEqual(res["n"], 1)

    def test_normalize_by_must_be_a_joined_id(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "va"], [["USA", "2020", "1"]])
            _write_csv(td, "b", ["iso3", "year", "vb"], [["USA", "2020", "2"]])
            with self.assertRaises(ValueError):
                join_sources(["a", "b"], normalize_by="not-joined", data_dir=td)

    def test_normalize_by_cannot_be_the_numerator(self):
        with tempfile.TemporaryDirectory() as td:
            _write_csv(td, "a", ["iso3", "year", "va"], [["USA", "2020", "1"]])
            _write_csv(td, "b", ["iso3", "year", "vb"], [["USA", "2020", "2"]])
            with self.assertRaises(ValueError):
                join_sources(["a", "b"], normalize_by="a", data_dir=td)


class TestControlFor(unittest.TestCase):

    def _write_confound_case(self, td, n=60):
        """outcome & predictor both ride a confound -> total_r high, partial_r ~ 0."""
        iso = [f"C{i:03d}" for i in range(n)]
        confound = [float(i) for i in range(n)]
        noise_o = [((i * 7) % 11) - 5 for i in range(n)]
        noise_p = [((i * 5) % 13) - 6 for i in range(n)]
        outcome = [3.0 * c + no for c, no in zip(confound, noise_o)]
        predictor = [2.0 * c + npz for c, npz in zip(confound, noise_p)]
        _write_csv(td, "outcome", ["iso3", "year", "v"],
                   [[iso[i], "2020", f"{outcome[i]}"] for i in range(n)])
        _write_csv(td, "predictor", ["iso3", "year", "v"],
                   [[iso[i], "2020", f"{predictor[i]}"] for i in range(n)])
        _write_csv(td, "confound", ["iso3", "year", "v"],
                   [[iso[i], "2020", f"{confound[i]}"] for i in range(n)])

    def test_decomposition_and_lineage(self):
        with tempfile.TemporaryDirectory() as td:
            self._write_confound_case(td)
            res = control_for("outcome", "predictor", ["confound"], data_dir=td)
            self.assertEqual(res["op"], "control_for")
            self.assertEqual(res["derived_from"], ["outcome", "predictor", "confound"])
            self.assertEqual(res["confound_ids"], ["confound"])
            s = res["stats"]
            # The confound accounts for the bulk of the association.
            self.assertGreater(abs(s["total_r"]), 0.6)
            self.assertLess(abs(s["adjusted_r"]), 0.25)
            self.assertGreater(s["share_accounted"], 0.5)
            # partial_r is surfaced as the focal's adjusted partial.
            self.assertEqual(s["partial_r"], s["adjusted_r"])

    def test_stats_equal_underlying_decompose_association(self):
        """control_for must wrap decompose_association's certified core verbatim."""
        with tempfile.TemporaryDirectory() as td:
            self._write_confound_case(td)
            wrapped = control_for("outcome", "predictor", ["confound"], data_dir=td)
            core = decompose_association("outcome", "predictor", ["confound"], data_dir=td)
            self.assertAlmostEqual(wrapped["stats"]["total_r"], core["stats"]["total_r"],
                                   places=12)
            self.assertAlmostEqual(wrapped["stats"]["adjusted_r"],
                                   core["stats"]["adjusted_r"], places=12)
            self.assertAlmostEqual(wrapped["stats"]["share_accounted"],
                                   core["stats"]["share_accounted"], places=12)
            self.assertEqual(wrapped["rows"], core["rows"])

    def test_requires_a_confound(self):
        with tempfile.TemporaryDirectory() as td:
            self._write_confound_case(td, n=10)
            with self.assertRaises(ValueError):
                control_for("outcome", "predictor", [], data_dir=td)

    def test_none_when_underdetermined(self):
        with tempfile.TemporaryDirectory() as td:
            self._write_confound_case(td, n=3)  # n <= k+1 -> no model
            self.assertIsNone(control_for("outcome", "predictor", ["confound"], data_dir=td))


if __name__ == "__main__":
    unittest.main()
