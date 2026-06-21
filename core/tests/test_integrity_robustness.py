#!/usr/bin/env python3
"""Tests for the stats.robustness leave-one-out certification in core/integrity.py (Check 1i).

A stats.robustness badge is a DETERMINISTIC leave-one-out (jackknife) influence summary for the
HEADLINE scalar of whatever certified statistic the visual carries. The gate determines that
statistic via the SAME badge->statistic dispatch Check 1h (stats.ci) uses, rebuilds the callable
over the shipped rows, resolves the leave-out entity key the same way the within verifier does, and
recomputes the summary with catalog.derive.leave_one_out_influence. Because the jackknife is
exhaustive and order-independent (no RNG), a clean badge matches every NUMERIC field to float
precision and every BOOLEAN/INT field exactly; the gate FAILS on a tampered number
(stat-verification), a flipped sign flag (stat-verification), a summary on a badge with no
recomputable statistic (stat-linkage), and is a clean NO-OP when robustness is absent.

The "good" summary is built by ACTUALLY CALLING leave_one_out_influence over each badge's rows so
the happy path is genuinely reproducible; then tampered/structural cases prove the gate bites. We
cover a SIGNED badge (correlation), TWO magnitude badges (gini, eta^2), and the within/entity
leave-out path (regression r2 jackknifed per entity).

Strictly descriptive throughout — a sensitivity fact, no causal claim is made or tested.
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import integrity  # noqa: E402
from catalog.derive import (  # noqa: E402
    leave_one_out_influence,
    leave_one_out_table,
    gini_from_rows,
    topk_share_from_rows,
    eta_squared_from_rows,
    within_regress_from_rows,
)
from catalog.join import _pearson  # noqa: E402


def _fatals(findings):
    return [f for f in findings if f.is_fatal()]


def _with_loo(rob, rows, stat, entity_key=None):
    """Attach the TRUE per-dropped-unit jackknife vector to a robustness summary so the happy path is
    genuinely reproducible by the gate's element-wise loo_values certification."""
    rob["loo_values"] = leave_one_out_table(rows, stat, entity_key=entity_key)["loo_values"]
    return rob


def _checks(findings):
    return {f.check for f in findings}


def _column(name, type_="number"):
    return {"name": name, "type": type_}


def _ds(rows, cols, ds_id="d"):
    return {"id": ds_id, "columns": cols, "rows": rows,
            "source_url": "https://example.org/d", "publisher": "p",
            "license": "l", "retrieved_at": "2026-06-14T00:00:00Z"}


def _story(stats, ds, expectation, finding):
    return {
        "slug": "s", "title": "T", "dek": "d.", "topic_tags": ["t"], "status": "draft",
        "published_at": None, "expectation": expectation, "finding": finding,
        "datasets": [ds],
        "visuals": [{
            "id": "v1", "dataset_id": ds["id"],
            "caption": "a finding worth charting",
            "vega_lite": {"mark": "point",
                          "encoding": {"x": {"field": ds["columns"][0]["name"]},
                                       "y": {"field": ds["columns"][-1]["name"]}}},
            "stats": stats,
        }],
        "articles": [],
    }


# --------------------------------------------------------------------------- correlation (SIGNED)

def _corr_rows(n=18):
    # A clean positive line plus mild noise so r is high but every loo keeps the sign.
    return [{"country": f"C{i}", "x": float(i), "y": 2.0 * i + (1.0 if i % 2 else -1.0)}
            for i in range(n)]


def _corr_stat(rows):
    xs = [r["x"] for r in rows]
    ys = [r["y"] for r in rows]
    return _pearson(xs, ys)


def _build_corr(rows, robustness=None, tamper=None, drop_robustness=False,
                drop_value_columns=False):
    r = _pearson([row["x"] for row in rows], [row["y"] for row in rows])
    stats = {"relationship": "correlation", "pearson_r": round(r, 6),
             "source_dataset_id": "d", "n": len(rows)}
    if not drop_value_columns:
        stats["value_columns"] = ["x", "y"]
    if not drop_robustness:
        rob = dict(robustness if robustness is not None
                   else leave_one_out_influence(rows, _corr_stat))
        if tamper:
            tamper(rob)
        stats["robustness"] = rob
    cols = [_column("country", "string"), _column("x"), _column("y")]
    return _story(stats, _ds(rows, cols),
                  "Readers expect x and y to be unrelated.",
                  "x and y move together.")


# --------------------------------------------------------------------------- gini (MAGNITUDE)

def _skewed_rows(n=14):
    return [{"country": f"C{i}", "v": float(i * i)} for i in range(1, n + 1)]


def _gini_stat(rows):
    return gini_from_rows(rows, "v")


def _build_gini(rows, robustness=None, tamper=None, drop_robustness=False,
                omit_concentration=False, drop_relationship=False):
    gini = gini_from_rows(rows, "v")
    share = topk_share_from_rows(rows, "v", 3)
    n = sum(1 for r in rows if integrity._coerce_number(r.get("v")) is not None)
    stats = {"relationship": "concentration", "source_dataset_id": "d", "n": n}
    if drop_relationship:
        stats.pop("relationship")
    if not omit_concentration:
        stats["concentration"] = {"value_column": "v", "gini": round(gini, 6), "n": n,
                                  "top_k": 3, "top_k_share": round(share, 6)}
    if not drop_robustness:
        rob = dict(robustness if robustness is not None
                   else leave_one_out_influence(rows, _gini_stat))
        if tamper:
            tamper(rob)
        stats["robustness"] = rob
    cols = [_column("country", "string"), _column("v")]
    return _story(stats, _ds(rows, cols),
                  "Readers expect the column to be spread evenly.",
                  "The column is concentrated in a few rows.")


# --------------------------------------------------------------------------- eta^2 (MAGNITUDE)

def _grouped_rows():
    rows = []
    for g, vals in (("A", (1, 2, 3, 2)), ("B", (5, 6, 7, 6)), ("C", (9, 10, 11, 10))):
        for v in vals:
            rows.append({"region": g, "y": float(v)})
    return rows


def _eta2_stat(rows):
    rec = eta_squared_from_rows(rows, "y", "region")
    return None if rec is None else rec["eta_squared"]


def _build_eta2(rows, tamper=None):
    rec = eta_squared_from_rows(rows, "y", "region")
    stats = {"relationship": "categorical_decomposition",
             "categorical_decomposition": {"outcome": "y", "group": "region",
                                           "eta_squared": round(rec["eta_squared"], 6),
                                           "k": rec["k"], "n": rec["n"]},
             "source_dataset_id": "d", "n": rec["n"]}
    rob = dict(leave_one_out_influence(rows, _eta2_stat))
    if tamper:
        tamper(rob)
    stats["robustness"] = rob
    cols = [_column("region", "string"), _column("y")]
    return _story(stats, _ds(rows, cols),
                  "Readers expect the groups to look alike.",
                  "The groups differ sharply.")


# --------------------------------------------------------------------------- within (ENTITY leave-out)

def _panel_rows():
    rows = []
    for e in range(4):
        for t in range(8):
            rows.append({"iso3": f"E{e}", "year": str(2000 + t),
                         "yv": float(10 * e + 50 - 2 * t), "xv": float(t)})
    return rows


def _within_r2_stat(rows):
    rec = within_regress_from_rows(rows, "iso3", "yv", [("xv", "raw")])
    return None if rec is None else rec.get("r2")


def _build_within(rows, tamper=None, entity_key=None):
    w = within_regress_from_rows(rows, "iso3", "yv", [("xv", "raw")])
    model = {"outcome": "yv",
             "predictors": [{"name": "xv", "transform": "raw",
                             "beta_std": round(w["predictors"]["xv"]["beta_std"], 6),
                             "partial_r": round(w["predictors"]["xv"]["partial_r"], 6)}],
             "r2": round(w["r2"], 6), "n": len(rows), "n_entities": w["n_entities"],
             "within": True}
    stats = {"relationship": "regression", "model": model,
             "source_dataset_id": "d", "n": len(rows)}
    # The builder leaves out a WHOLE entity (iso3) at a time.
    rob = dict(leave_one_out_influence(rows, _within_r2_stat,
                                       entity_key=entity_key or (lambda r: r["iso3"])))
    if tamper:
        tamper(rob)
    stats["robustness"] = rob
    cols = [_column("iso3", "string"), _column("year", "string"),
            _column("yv"), _column("xv")]
    ds = _ds(rows, cols)
    ds["derived_from"] = ["panel-src"]
    ds["methodology_note"] = "within-entity fixed-effects fit"
    src = _ds(rows, cols, ds_id="panel-src")
    story = _story(stats, ds,
                   "Readers expect the cross-section trend to hold over time.",
                   "Within each entity the relationship still holds.")
    story["datasets"].append(src)
    return story


class TestRobustnessCorrelation(unittest.TestCase):

    def test_matching_passes(self):
        findings = integrity.run_integrity_checks(_build_corr(_corr_rows()))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_max_abs_shift_fails(self):
        b = _build_corr(_corr_rows(), tamper=lambda c: c.update(max_abs_shift=c["max_abs_shift"] + 0.2))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_point_fails(self):
        b = _build_corr(_corr_rows(), tamper=lambda c: c.update(point=c["point"] - 0.3))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_flipped_sign_stable_fails(self):
        # The boolean must match EXACTLY — flipping it is a fatal stat-verification.
        b = _build_corr(_corr_rows(), tamper=lambda c: c.update(sign_stable=not c["sign_stable"]))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_tampered_index_fails(self):
        b = _build_corr(_corr_rows(),
                        tamper=lambda c: c.update(most_influential_index=c["most_influential_index"] + 1))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_absent_robustness_is_clean_noop(self):
        findings = integrity.run_integrity_checks(_build_corr(_corr_rows(), drop_robustness=True))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_no_recomputable_statistic_is_linkage(self):
        # robustness present but no value_columns to resolve the correlation statistic -> linkage.
        rows = _corr_rows()
        b = _build_corr(rows, robustness=leave_one_out_influence(rows, _corr_stat),
                        drop_value_columns=True)
        b["visuals"][0]["stats"].pop("relationship", None)
        b["visuals"][0]["stats"].pop("pearson_r", None)
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    # ----------------------------------------------------------------- loo_values VECTOR (SIGNED)

    def test_loo_values_clean_passes(self):
        rows = _corr_rows()
        b = _build_corr(rows, tamper=lambda c: _with_loo(c, rows, _corr_stat))
        findings = integrity.run_integrity_checks(b)
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_loo_values_tampered_element_is_verification(self):
        rows = _corr_rows()

        def t(c):
            _with_loo(c, rows, _corr_stat)
            c["loo_values"][3] += 0.1

        b = _build_corr(rows, tamper=t)
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_loo_values_wrong_length_is_verification(self):
        rows = _corr_rows()

        def t(c):
            _with_loo(c, rows, _corr_stat)
            c["loo_values"].pop()

        b = _build_corr(rows, tamper=t)
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_loo_values_none_swap_is_verification(self):
        rows = _corr_rows()

        def t(c):
            _with_loo(c, rows, _corr_stat)
            c["loo_values"][0] = None  # a finite value forged to null

        b = _build_corr(rows, tamper=t)
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_loo_values_not_a_list_is_linkage(self):
        rows = _corr_rows()
        b = _build_corr(rows, tamper=lambda c: c.update(loo_values="nope"))
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_loo_values_string_element_is_linkage(self):
        rows = _corr_rows()

        def t(c):
            _with_loo(c, rows, _corr_stat)
            c["loo_values"][1] = "x"

        b = _build_corr(rows, tamper=t)
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))


class TestRobustnessGini(unittest.TestCase):

    def test_matching_passes(self):
        findings = integrity.run_integrity_checks(_build_gini(_skewed_rows()))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_loo_max_fails(self):
        b = _build_gini(_skewed_rows(), tamper=lambda c: c.update(loo_max=c["loo_max"] + 0.05))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_flipped_sign_meaningful_fails(self):
        # gini is magnitude-only -> sign_meaningful is False; flipping it to True is fatal.
        b = _build_gini(_skewed_rows(),
                        tamper=lambda c: c.update(sign_meaningful=not c["sign_meaningful"]))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_no_recomputable_statistic_is_linkage(self):
        rows = _skewed_rows()
        b = _build_gini(rows, robustness=leave_one_out_influence(rows, _gini_stat),
                        omit_concentration=True, drop_relationship=True)
        self.assertIn("stat-linkage", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_loo_values_clean_passes(self):
        rows = _skewed_rows()
        b = _build_gini(rows, tamper=lambda c: _with_loo(c, rows, _gini_stat))
        findings = integrity.run_integrity_checks(b)
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_loo_values_tampered_element_is_verification(self):
        rows = _skewed_rows()

        def t(c):
            _with_loo(c, rows, _gini_stat)
            c["loo_values"][2] += 0.1

        b = _build_gini(rows, tamper=t)
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))


class TestRobustnessEta2(unittest.TestCase):

    def test_matching_passes(self):
        findings = integrity.run_integrity_checks(_build_eta2(_grouped_rows()))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_n_fails(self):
        b = _build_eta2(_grouped_rows(), tamper=lambda c: c.update(n=c["n"] + 5))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))


class TestRobustnessWithinEntity(unittest.TestCase):

    def test_matching_per_entity_passes(self):
        # A summary built by leaving out a WHOLE entity must recompute clean (the gate resolves the
        # iso3 entity key the same way the within verifier does).
        findings = integrity.run_integrity_checks(_build_within(_panel_rows()))
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_tampered_loo_min_fails(self):
        b = _build_within(_panel_rows(), tamper=lambda c: c.update(loo_min=c["loo_min"] - 0.1))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_wrong_leaveout_grain_fails(self):
        # A summary built with PER-ROW leave-out (entity_key=None) does not match the gate's
        # per-ENTITY recompute -> the influence fields (n_units, index, range) differ -> fatal.
        rows = _panel_rows()
        b = _build_within(rows)
        b["visuals"][0]["stats"]["robustness"] = dict(
            leave_one_out_influence(rows, _within_r2_stat, entity_key=None))
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))

    def test_loo_values_per_entity_clean_passes(self):
        # The per-entity (iso3) jackknife VECTOR must recompute clean — proves the gate resolves the
        # SAME entity grain for the vector as for the summary.
        rows = _panel_rows()
        b = _build_within(
            rows,
            tamper=lambda c: _with_loo(c, rows, _within_r2_stat,
                                       entity_key=lambda r: r["iso3"]))
        findings = integrity.run_integrity_checks(b)
        self.assertEqual(_fatals(findings), [], msg=f"unexpected fatals: {findings}")

    def test_loo_values_per_entity_tampered_is_verification(self):
        rows = _panel_rows()

        def t(c):
            _with_loo(c, rows, _within_r2_stat, entity_key=lambda r: r["iso3"])
            c["loo_values"][0] += 0.1

        b = _build_within(rows, tamper=t)
        self.assertIn("stat-verification", _checks(_fatals(integrity.run_integrity_checks(b))))


if __name__ == "__main__":
    unittest.main()
