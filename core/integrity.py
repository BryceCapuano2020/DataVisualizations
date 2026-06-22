#!/usr/bin/env python3
"""integrity.py — Statistical-integrity gate for Story bundles.

This is the correctness layer for the "surprising-but-true" genre: as stories get
looser (loosely-correlated verified datasets), this module catches the failure modes
that loose correlations invite — fabricated statistics, p-hacking, and causation prose.

Guiding principle: "a number you did not compute is prose." A claimed pearson_r MUST be
recomputable from the rows actually shipped in the bundle. The preferred path is EXPLICIT
linkage — stats.source_dataset_id + value_columns name exactly which dataset and which two
columns produced r — which the gate resolves, recomputes, and FAILS on a real mismatch
(> 0.02). A claimed pearson_r that CANNOT be verified (missing/invalid linkage, columns
absent or non-numeric, mismatched lengths, a constant column) is now FATAL by default — an
unverifiable statistic is indistinguishable from a fabricated one. A legacy heuristic
(infer the derived dataset by a unique row-count match) remains as a fallback only when no
explicit linkage is present, and its unverifiable outcomes are fatal too. Separately, a
shipped non-derived dataset whose id matches the catalog and whose catalog CSV is on disk
has a sample of its rows checked against that CSV (fabricated rows under real provenance —
fatal); if the catalog file isn't materialised we warn rather than fail.

Public API (imported by agents/journalist/submit.py):

    findings = run_integrity_checks(bundle)   -> list[Finding]
    fatal    = [f for f in findings if f.is_fatal(strict)]

Each Finding has: .check (str), .severity ("fatal"|"warn"), .message (str), .where (str).
Severities are FIXED here so the policy is auditable in one place; --strict at the
submit.py layer promotes warnings to fatal.

Stdlib only (runs in the scheduled agent env, no pip).
"""

import math
import os
import sys

# Make the repo root importable so `from catalog.join import ...` and `from core import ...`
# resolve even when submit.py is invoked as `python3 agents/journalist/submit.py` (which puts
# agents/journalist/ on sys.path, not the repo root).
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

# Claim-integrity layer (genre-neutral prose-vs-statistic lints), now a sibling under core/.
from core import claim_lint

# ---------------------------------------------------------------------------
# POLICY — read this block to understand the gate. Tune here.
# ---------------------------------------------------------------------------

# Check 1: recomputed Pearson r may differ from the claimed value by at most this.
PEARSON_TOLERANCE = 0.02

# Check 1b (regression badge): recomputed r2 / beta_std / partial_r may differ from the
# claimed value by at most this. Same spirit as PEARSON_TOLERANCE — the recompute uses
# the EXACT shared core (catalog.derive.regress_from_rows) on the shipped raw rows, so a
# real difference means a fabricated/edited number, not floating-point drift.
MODEL_TOLERANCE = 0.02

# Check 1d (concentration badge): recomputed gini / top_k_share may differ from the claimed
# value by at most this. gini and the share are unitless quantities in [0, 1], and the builder
# rounds them to 6 decimals, so a clean recompute matches FAR tighter than this — a genuine
# edit to the shipped column moves either number by much more.
CONCENTRATION_TOLERANCE = 0.01

# Check 1f (period_return badge): recomputed total_return and each per-step pct_change may differ
# from the claimed value by at most this, RELATIVE to the claimed magnitude (|rec - claimed| <=
# PERIOD_RETURN_TOLERANCE * max(1, |claimed|)). Returns are ratios that can be large (a 10x rise
# is total_return=9.0), so a relative band is the right scale; the builder rounds to 6 decimals,
# so a clean recompute matches FAR tighter — a genuine edit to a shipped price moves a return by
# much more.
PERIOD_RETURN_TOLERANCE = 0.02

# Check 1g (historical_percentile badge): recomputed percentile_rank may differ from the claimed
# value by at most this, ABSOLUTE. percentile_rank is already a fraction in [0, 1], so an absolute
# 0.01 band is the right scale (a relative band would be meaningless near 0); the builder rounds
# to 6 decimals, so a clean recompute matches FAR tighter — a genuine edit to a shipped move value
# or the claimed observed moves the rank by much more.
HISTORICAL_PERCENTILE_TOLERANCE = 0.01

# Check 1h (stats.ci badge): recomputed bootstrap point/low/high may differ from the claimed value
# by at most this, ABSOLUTE. The bootstrap is DETERMINISTIC — catalog.derive.bootstrap_ci seeds its
# resampler purely from a SHA-256 of the shipped rows + (level, iterations), so identical rows yield
# a BYTE-IDENTICAL interval. The gate recomputes with the SAME core at the badge's own level/
# iterations, so a clean badge matches to full float precision; this tiny band is only a JSON
# serialize/parse roundtrip guard (the same spirit as RESIDUAL_ABS_TOL), NOT a fudge factor — a
# genuinely forged/edited bound moves FAR more than this and is caught.
CI_TOLERANCE = 1e-6

# stats.robustness (leave-one-out / jackknife) recompute band. The jackknife is EXHAUSTIVE and
# order-independent — NO RNG — so the gate's recompute reproduces every NUMERIC field (point,
# max_abs_shift, loo_min/loo_max) to full float precision over identical rows. Reuse CI_TOLERANCE's
# value: the same JSON serialize/parse roundtrip guard, NOT a fudge factor (a forged/edited number
# moves FAR more). Booleans (sign_stable/sign_meaningful) and integer counts/index are compared
# EXACTLY, not within this band.
ROBUSTNESS_TOLERANCE = CI_TOLERANCE

# Checks 2/3/4 (hypothesis-before-correlation, causation-language, robustness-nudge) are
# JOURNALISM-EDITORIAL checks — they enforce the data-journalist genre's editorial guardrails,
# not a universal property of a number. Their phrase constants and check logic now live in
# agents/journalist/editorial_journalist.py; the journalist composes that layer alongside this
# (now genre-neutral) gate so the UNION of findings raised is byte-for-byte unchanged. The
# banned causal-phrase list lives in that journalist module (CAUSAL_PHRASES); core no longer
# re-exports it — core must not depend on a genre module.

# Checks 3b/3c (mediation-language, categorical-causal-language) are CLAIM-INTEGRITY checks —
# they police whether prose misrepresents what a certified decomposition statistic licenses,
# which is genre-neutral. Their phrase constants and check logic now live in core/claim_lint.py;
# run_integrity_checks delegates into it (passing this module's Finding + SEVERITY) so the
# findings raised are byte-for-byte unchanged. The banned-phrase lists are re-exported here
# (MEDIATION_CAUSAL_PHRASES / CATEGORICAL_CAUSAL_PHRASES) for any caller/test that referenced
# them at integrity's namespace.
MEDIATION_CAUSAL_PHRASES = claim_lint.MEDIATION_CAUSAL_PHRASES
CATEGORICAL_CAUSAL_PHRASES = claim_lint.CATEGORICAL_CAUSAL_PHRASES

# Severity per check (the one place policy lives). "fatal" blocks submit (nonzero
# exit) unless reported as unverifiable; "warn" is advisory unless --strict.
SEVERITY = {
    "stat-verification": "fatal",    # emitted as fatal on a REAL recomputed mismatch
    # A claimed pearson_r that cannot be recomputed is now FATAL by default: an
    # unverifiable statistic is indistinguishable from a fabricated one, so the
    # gate refuses to wave it through. (Was "warn"; escalated to close the trust gap.)
    "stat-unverifiable": "fatal",
    "stat-linkage": "fatal",         # pearson_r present but missing/invalid explicit linkage
    "n-consistency": "warn",
    # Shipped rows that disagree with the catalog CSV they cite is a provenance
    # breach (fabricated rows under real sourcing) — fatal.
    "row-provenance": "fatal",
    # Catalog file simply not materialised on disk: we cannot verify, so warn.
    "row-provenance-unverifiable": "warn",
    # A visual's per-chart audit stamp (visual.provenance, surfaced to READERS) must agree
    # with the data actually shipped: every provenance.columns entry must be a declared
    # column of the visual's dataset (a fabricated audit column — structural failure, mirrors
    # stat-linkage), and provenance.n must equal that dataset's shipped row count (the SAME
    # len(rows) the builder stamps and the recompute/n-consistency logic uses — a disagreement
    # is a tamper/inconsistency signal, mirrors stat-verification). Both fatal so a reader can
    # trust the audit numbers.
    "provenance-consistency": "fatal",
    # A decomposition on a severely collinear adjustor set is an unstable artifact, and one
    # on a near-zero unadjusted association has nothing to decompose — both are fatal so the
    # agent cannot present an artifact as a finding.
    "decomposition-collinear": "fatal",
    "decomposition-degenerate": "fatal",
    # Mediation/causal-mechanism phrasing on a descriptive decomposition is banned — the
    # primitive describes attenuation of an association, never a transmitted/causal effect.
    "mediation-language": "fatal",
    # Causal-determination phrasing on a descriptive categorical (between-group) variance
    # decomposition is banned — eta^2 reports the share of variance ACCOUNTED FOR by a grouping,
    # never that the grouping causes/drives/determines the outcome.
    "categorical-causal-language": "fatal",
}

# Collinearity bands for a decomposition badge (mirror catalog.derive / critique.py): a
# focal or adjustor VIF above SEVERE makes the adjusted association — and thus the whole
# decomposition — an unstable artifact (fatal); the MODERATE..SEVERE band is advisory.
DECOMP_VIF_SEVERE = 10.0
DECOMP_VIF_MODERATE = 5.0
# A decomposition needs a non-trivial unadjusted association to decompose; below this floor
# the share is numerically unstable and the decomposition is meaningless.
DECOMP_MIN_TOTAL_R = 0.1


class Finding:
    """A single integrity result. Fatality is decided at report time so --strict can
    promote warnings without rewriting the policy table."""

    __slots__ = ("check", "severity", "message", "where")

    def __init__(self, check, severity, message, where=""):
        self.check = check
        self.severity = severity
        self.message = message
        self.where = where

    def is_fatal(self, strict=False):
        if self.severity == "fatal":
            return True
        return strict and self.severity == "warn"

    def __repr__(self):
        loc = f" @ {self.where}" if self.where else ""
        return f"[{self.severity}] {self.check}{loc}: {self.message}"


def _finite_or_fatal(claimed, label, where, findings):
    """Finiteness rung on a CLAIMED scalar, applied immediately BEFORE a `|actual - claimed| > tol`
    recompute comparison. NaN/Inf defeat those comparisons:
      * a claimed NaN makes `abs(actual - claimed) > tol` False for EVERY actual (all comparisons
        with NaN are False), so a fabricated NaN slips every absolute tolerance;
      * a claimed +/-Inf collapses any RELATIVE band — tol scales by |claimed|, so the band itself
        becomes Inf and `|actual - Inf| > Inf` is False — so a fabricated infinity slips too.
    No honest recompute of these statistics yields a non-finite value, so a value that must be a
    finite number but arrives as NaN/Inf is illegitimate: FATAL stat-verification (a number you did
    not compute is prose). Returns True iff `claimed` is a finite real number; otherwise appends the
    finding and returns False so the caller skips the (already-defeated) compare.

    Note: callers handle None separately where None is a legitimate value (e.g. index-aligned
    loo_values, null share_accounted/vif) — this guard is only reached for values that MUST be finite,
    and it does NOT itself fire on None unless None reaches a compare it should not."""
    if isinstance(claimed, (int, float)) and not isinstance(claimed, bool) and math.isfinite(claimed):
        return True
    findings.append(Finding(
        "stat-verification", SEVERITY["stat-verification"],
        f"{label}={claimed!r} is not a finite number. NaN and infinity cannot be certified "
        "statistics: a claimed NaN defeats every recompute-tolerance comparison (all comparisons "
        "with NaN are False) and a claimed infinity collapses relative-tolerance bands, so a "
        "non-finite claim would slip the gate. Fix the value or the rows.",
        where,
    ))
    return False


# ---------------------------------------------------------------------------
# Statistics — reused from catalog/join.py where importable, else replicated.
#
# catalog/join.inner_join() operates on FETCHED catalog CSVs (data/<id>.csv) and does
# its own auto join-key/value-column detection, so it cannot be pointed at a raw list
# of bundle rows. Its core math, however, is small and pure. We import the private
# Pearson helper (_pearson) and reuse it directly; if that import fails for any reason
# (path/layout differences in the scheduled env), we fall back to a byte-identical
# local copy so the gate never silently goes dark. The drop-top-outlier / log-robustness
# helpers in join.py are NOT needed here (we only recompute the headline r against the
# claimed value), so they are intentionally not duplicated.
# ---------------------------------------------------------------------------

try:
    from catalog.join import _pearson as _join_pearson  # reuse join.py's math
    _PEARSON_SOURCE = "catalog.join._pearson"
except Exception:  # pragma: no cover - layout/path fallback for the agent env
    _join_pearson = None
    _PEARSON_SOURCE = "agent.integrity (local replica of catalog.join._pearson)"

# Reuse the EXACT multivariate OLS core that produced the model badge. Importing the
# shared compute (rather than reimplementing the math) makes the regression badge match
# BY CONSTRUCTION: the gate calls the same function on the shipped raw rows with the
# transforms recorded in the badge. The math is too large and stateful to replicate
# faithfully, so if the import fails we MUST NOT silently re-derive — the regression
# verifier records that it is unavailable and treats any model badge as a linkage
# failure (a model we cannot recompute is indistinguishable from a fabricated one).
try:
    from catalog.derive import regress_from_rows as _regress_from_rows
    from catalog.derive import within_regress_from_rows as _within_regress_from_rows
    from catalog.derive import decompose_association_from_rows as _decompose_from_rows
    from catalog.derive import eta_squared_from_rows as _eta_squared_from_rows
    _MODEL_CORE_SOURCE = ("catalog.derive.regress_from_rows (+ within_regress_from_rows "
                          "+ decompose_association_from_rows + eta_squared_from_rows)")
except Exception:  # pragma: no cover - layout/path fallback for the agent env
    _regress_from_rows = None
    _within_regress_from_rows = None
    _decompose_from_rows = None
    _eta_squared_from_rows = None
    _MODEL_CORE_SOURCE = "(unavailable — catalog.derive could not be imported)"

# Same discipline for the two structure-first cores. residuals_from_rows recomputes the
# per-entity predicted/residual/residual_z a "who breaks the model" story headlines; the
# clustering trio (cluster_entities + same_partition + _is_right_skewed) recomputes a
# typology dataset's cluster labels. We IMPORT and call these (never reimplement the math)
# so the shipped numbers match by construction. If the import fails the verifiers treat
# the device as unverifiable (a stat-linkage failure), exactly like the model core does.
try:
    from catalog.derive import (
        residuals_from_rows as _residuals_from_rows,
        cluster_entities as _cluster_entities,
        same_partition as _same_partition,
        segment_series_from_rows as _segment_series_from_rows,
        _is_right_skewed as _derive_is_right_skewed,
    )
    _STRUCTURE_CORE_SOURCE = ("catalog.derive (residuals_from_rows + cluster_entities + "
                              "segment_series_from_rows)")
except Exception:  # pragma: no cover - layout/path fallback for the agent env
    _residuals_from_rows = None
    _cluster_entities = None
    _same_partition = None
    _segment_series_from_rows = None
    _derive_is_right_skewed = None
    _STRUCTURE_CORE_SOURCE = "(unavailable — catalog.derive could not be imported)"

# Same discipline for the concentration cores. gini_from_rows / topk_share_from_rows recompute
# a concentration badge's Gini and top-k share from the shipped value column. We IMPORT and
# call these (never reimplement the formula) so the shipped numbers match by construction; if
# the import fails a concentration badge is treated as unverifiable (a stat-linkage failure),
# exactly like the model core.
try:
    from catalog.derive import (
        gini_from_rows as _gini_from_rows,
        topk_share_from_rows as _topk_share_from_rows,
    )
    _CONCENTRATION_CORE_SOURCE = "catalog.derive (gini_from_rows + topk_share_from_rows)"
except Exception:  # pragma: no cover - layout/path fallback for the agent env
    _gini_from_rows = None
    _topk_share_from_rows = None
    _CONCENTRATION_CORE_SOURCE = "(unavailable — catalog.derive could not be imported)"

# Same discipline for the period-return core. period_return_from_rows recomputes a period_return
# badge's ordered %-change series and total return from the shipped price/period columns. We
# IMPORT and call it (never reimplement the arithmetic) so the shipped numbers match by
# construction; if the import fails a period_return badge is treated as unverifiable (a
# stat-linkage failure), exactly like the concentration core.
try:
    from catalog.derive import period_return_from_rows as _period_return_from_rows
    _PERIOD_RETURN_CORE_SOURCE = "catalog.derive (period_return_from_rows)"
except Exception:  # pragma: no cover - layout/path fallback for the agent env
    _period_return_from_rows = None
    _PERIOD_RETURN_CORE_SOURCE = "(unavailable — catalog.derive could not be imported)"

# Same discipline for the historical-percentile core. historical_percentile_from_rows recomputes
# a historical_percentile badge's percentile rank of the claimed observed value within the shipped
# move_field column. We IMPORT and call it (never reimplement the arithmetic) so the shipped number
# matches by construction; if the import fails the badge is treated as unverifiable (a stat-linkage
# failure), exactly like the concentration / period-return cores.
try:
    from catalog.derive import historical_percentile_from_rows as _historical_percentile_from_rows
    _HISTORICAL_PERCENTILE_CORE_SOURCE = "catalog.derive (historical_percentile_from_rows)"
except Exception:  # pragma: no cover - layout/path fallback for the agent env
    _historical_percentile_from_rows = None
    _HISTORICAL_PERCENTILE_CORE_SOURCE = "(unavailable — catalog.derive could not be imported)"

# Same discipline for the bootstrap-CI core. bootstrap_ci recomputes a stats.ci badge's
# DETERMINISTIC percentile-bootstrap interval (point/low/high) around the HEADLINE scalar of the
# visual's certified statistic. We IMPORT and call it (never reimplement the resampling/seeding) so
# the shipped interval matches by construction; if the import fails a ci badge is treated as
# unverifiable (a stat-linkage failure), exactly like the per-relationship cores above.
try:
    from catalog.derive import bootstrap_ci as _bootstrap_ci
    _BOOTSTRAP_CI_CORE_SOURCE = "catalog.derive (bootstrap_ci)"
except Exception:  # pragma: no cover - layout/path fallback for the agent env
    _bootstrap_ci = None
    _BOOTSTRAP_CI_CORE_SOURCE = "(unavailable — catalog.derive could not be imported)"

# Same discipline for the leave-one-out (jackknife) influence core. leave_one_out_influence
# recomputes a stats.robustness badge's DETERMINISTIC influence summary (point / max_abs_shift /
# loo range / sign flags / most-influential unit) for the HEADLINE scalar of the visual's certified
# statistic. We IMPORT and call it (never reimplement the jackknife) so the shipped summary matches
# by construction; if the import fails a robustness badge is treated as unverifiable (a stat-linkage
# failure), exactly like the cores above.
try:
    from catalog.derive import leave_one_out_influence as _leave_one_out_influence
    _LOO_CORE_SOURCE = "catalog.derive (leave_one_out_influence)"
except Exception:  # pragma: no cover - layout/path fallback for the agent env
    _leave_one_out_influence = None
    _LOO_CORE_SOURCE = "(unavailable — catalog.derive could not be imported)"

# Same discipline for the per-dropped-unit leave-one-out VECTOR core. leave_one_out_table recomputes
# the FULL jackknife vector (every leave-out point-stat, aligned to its unit) behind the summary. We
# IMPORT and call it (never reimplement the jackknife) so a shipped loo_values matches element-wise
# by construction; if the import fails a loo_values payload is treated as unverifiable (a stat-linkage
# failure), exactly like the cores above.
try:
    from catalog.derive import leave_one_out_table as _leave_one_out_table
except Exception:  # pragma: no cover - layout/path fallback for the agent env
    _leave_one_out_table = None

# Same discipline for the single-adjustor confound-screen core behind stats.control_swap (the
# interactive control-swap explorer). screen_confounds_from_rows recomputes, for EACH leftover
# covariate, the focal's adjusted association with the outcome controlling for that one candidate;
# control_swap_candidate_fields derives the EXACT candidate set the builder screened. We IMPORT and
# call both (never reimplement the screen) so a shipped control_swap matches element-wise by
# construction; if the import fails a control_swap payload is treated as unverifiable (a stat-linkage
# failure), exactly like the cores above.
try:
    from catalog.derive import screen_confounds_from_rows as _screen_confounds_from_rows
    from catalog.derive import control_swap_candidate_fields as _control_swap_candidate_fields
except Exception:  # pragma: no cover - layout/path fallback for the agent env
    _screen_confounds_from_rows = None
    _control_swap_candidate_fields = None


def _pearson(xs, ys):
    """Pearson r over paired samples. Returns None if n<3 or a side is constant.

    Identical contract to catalog.join._pearson. Reuses that function when importable;
    the body below is a verbatim replica used only as a fallback.
    """
    if _join_pearson is not None:
        return _join_pearson(xs, ys)
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return cov / (sx * sy)


# ---------------------------------------------------------------------------
# Helpers for pulling numeric columns out of a derived dataset's shipped rows.
# ---------------------------------------------------------------------------

def _coerce_number(v):
    """Return v as a float if it is cleanly numeric, else None. Accepts int/float and
    numeric strings (mirroring join.py's float(...) coercion); rejects bools/blanks."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _numeric_value_columns(dataset):
    """Identify the dataset's numeric value columns from its declared schema AND its
    actual rows. A column qualifies when it is declared type 'number' and every
    non-missing row value coerces to a float. Returns the ordered list of such names.

    We require declared-number AND row-confirmed so we never mistake an id/key column
    (e.g. a numeric FIPS string declared 'string') for a value axis."""
    cols = dataset.get("columns")
    rows = dataset.get("rows")
    if not isinstance(cols, list) or not isinstance(rows, list):
        return []
    numeric = []
    for col in cols:
        if not isinstance(col, dict):
            continue
        name = col.get("name")
        if not isinstance(name, str) or not name:
            continue
        if col.get("type") != "number":
            continue
        ok = True
        seen_any = False
        for row in rows:
            if not isinstance(row, dict) or name not in row:
                continue
            val = row[name]
            if val is None:
                continue
            seen_any = True
            if _coerce_number(val) is None:
                ok = False
                break
        if ok and seen_any:
            numeric.append(name)
    return numeric


def _column_series(dataset, name):
    """Paired-extraction helper: returns the float values of column `name` for rows
    where it coerces, preserving row order."""
    out = []
    for row in dataset.get("rows", []):
        if isinstance(row, dict) and name in row:
            f = _coerce_number(row[name])
            if f is not None:
                out.append(f)
    return out


def _derived_datasets(bundle):
    """All datasets carrying derived_from (the inner-join outputs)."""
    out = []
    for ds in bundle.get("datasets", []) if isinstance(bundle.get("datasets"), list) else []:
        if isinstance(ds, dict) and ds.get("derived_from"):
            out.append(ds)
    return out


def _row_count(dataset):
    rows = dataset.get("rows")
    return len(rows) if isinstance(rows, list) else None


def _dataset_by_id(bundle, ds_id):
    """Return the dataset dict whose id == ds_id, or None."""
    if not isinstance(ds_id, str) or not ds_id:
        return None
    for ds in bundle.get("datasets", []) if isinstance(bundle.get("datasets"), list) else []:
        if isinstance(ds, dict) and ds.get("id") == ds_id:
            return ds
    return None


def _find_matching_derived(bundle, n):
    """Return the derived dataset whose row count equals n, if exactly one exists.

    A unique row-count match is how we line a Visual's stats up with the rows that
    produced it (the bundle has no explicit visual->derived-dataset link for stats).
    Ambiguity (0 or >1 matches) => unverifiable, by design."""
    if n is None:
        return None
    matches = [ds for ds in _derived_datasets(bundle) if _row_count(ds) == n]
    return matches[0] if len(matches) == 1 else None


# ---------------------------------------------------------------------------
# Check 1 + 5: stat verification and n-consistency.
# ---------------------------------------------------------------------------

def _check_provenance_per_visual(bundle, vis, where, findings):
    """Verify a visual's reader-facing audit stamp (visual.provenance) against the data the
    bundle actually ships, the same recompute-by-construction discipline the stat verifiers
    use. provenance = {columns: [...], n: int} is surfaced to READERS for per-chart
    auditability, so its numbers must be trustworthy:

      1. provenance.columns ⊆ the declared columns of the visual's dataset (every audit
         column is a REAL column of that dataset). A column that isn't is a fabricated audit
         entry — fatal, mirroring the stat-linkage / structural-failure severity.
      2. provenance.n == the shipped row count of the visual's dataset — len(rows), the EXACT
         quantity the builder stamps (provenance = {..., "n": len(ds["rows"])}) and the same
         row count the n-consistency / recompute logic reads via _row_count. A disagreement is
         a tamper/inconsistency signal (the audit number disagrees with the shipped data) —
         fatal, mirroring stat-verification.

    A visual WITHOUT a provenance object is a clean no-op (provenance is still optional).
    """
    prov = vis.get("provenance")
    if not isinstance(prov, dict):
        return  # no provenance stamp on this visual — nothing to verify (still optional).

    ds_id = vis.get("dataset_id")
    ds = _dataset_by_id(bundle, ds_id)
    if ds is None:
        findings.append(Finding(
            "provenance-consistency", SEVERITY["provenance-consistency"],
            f"visual carries a provenance audit stamp but its dataset_id={ds_id!r} does not "
            "resolve to any dataset id in this story, so the per-chart audit numbers cannot "
            "be verified against the shipped data.",
            where,
        ))
        return

    # --- Check (1): every provenance.columns entry is a declared column of the dataset. ---
    declared = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
    prov_columns = prov.get("columns")
    if isinstance(prov_columns, list):
        missing = [c for c in prov_columns if c not in declared]
        if missing:
            findings.append(Finding(
                "provenance-consistency", SEVERITY["provenance-consistency"],
                f"visual.provenance.columns {prov_columns!r} name column(s) {missing!r} that "
                f"are NOT declared columns of the visual's dataset {ds_id!r}. The reader-facing "
                "audit stamp must only list real columns of the dataset it encodes — fix "
                "provenance.columns or the dataset.",
                where,
            ))

    # --- Check (2): provenance.n equals the dataset's shipped row count (len(rows)). ---
    prov_n = prov.get("n")
    shipped = _row_count(ds)
    if prov_n is not None and shipped is not None:
        # A non-integer n is itself a finding: a fractional row count is meaningless,
        # and truncating it (int(3.9)==3) would let a fabricated count slip past the
        # equality check. Mirror the strict isinstance(int) guard the concentration /
        # period_return / categorical / historical_percentile paths already enforce.
        if not isinstance(prov_n, int) or isinstance(prov_n, bool):
            findings.append(Finding(
                "provenance-consistency", SEVERITY["provenance-consistency"],
                f"visual.provenance.n={prov_n!r} must be an integer equal to the {shipped} "
                f"rows shipped in the visual's dataset {ds_id!r} (a non-integer audit count "
                "is meaningless). Fix provenance.n.",
                where,
            ))
        elif prov_n != shipped:
            findings.append(Finding(
                "provenance-consistency", SEVERITY["provenance-consistency"],
                f"visual.provenance.n={prov_n} does NOT equal the {shipped} rows shipped "
                f"in the visual's dataset {ds_id!r}. The reader-facing audit count must equal "
                "the rows actually shipped (len(rows)) — a disagreement means the audit number "
                "was edited away from the data. Fix provenance.n or the shipped rows.",
                where,
            ))


def _check_stats_per_visual(bundle, vis, where, findings):
    stats = vis.get("stats")
    if not isinstance(stats, dict):
        return
    claimed_r = stats.get("pearson_r")
    claimed_n = stats.get("n")

    # --- Check 1b: regression (model) badge — recompute & certify the multivariate fit.
    # Fires when a model object is present OR relationship=="regression" (the latter
    # without a model is itself a linkage failure). Independent of pearson_r: a
    # regression badge need carry no bivariate r.
    if isinstance(stats.get("model"), dict) or stats.get("relationship") == "regression":
        _verify_model(bundle, stats, where, findings)

    # --- Check 1c: decomposition badge — recompute & certify the descriptive decomposition.
    # Fires when a decomposition object is present OR relationship=="decomposition". Like the
    # model badge it carries no pearson_r; the gate recomputes total_r / adjusted_r / share.
    if (isinstance(stats.get("decomposition"), dict)
            or stats.get("relationship") == "decomposition"):
        _verify_decomposition(bundle, stats, where, findings)

    # --- Check 1d: concentration badge — recompute & certify the descriptive inequality
    # summary. Fires when a concentration object is present OR relationship=="concentration".
    # The gate recomputes gini (and top_k_share when present) from the shipped value column.
    if (isinstance(stats.get("concentration"), dict)
            or stats.get("relationship") == "concentration"):
        _verify_concentration(bundle, stats, where, findings)

    # --- Check 1e: categorical-decomposition badge — recompute & certify the descriptive
    # between-group variance decomposition (eta^2). Fires when a categorical_decomposition
    # object is present OR relationship=="categorical_decomposition". The gate recomputes eta^2
    # (the share of the outcome's variance accounted for by the grouping) from the shipped rows.
    if (isinstance(stats.get("categorical_decomposition"), dict)
            or stats.get("relationship") == "categorical_decomposition"):
        _verify_categorical_decomposition(bundle, stats, where, findings)

    # --- Check 1f: period_return badge — recompute & certify the ordered %-change series and
    # the total period return. Fires when a period_return object is present OR
    # relationship=="period_return". The gate recomputes the per-step pct_change series and the
    # total return from the shipped price/period columns via catalog.derive.period_return_from_rows.
    if (isinstance(stats.get("period_return"), dict)
            or stats.get("relationship") == "period_return"):
        _verify_period_return(bundle, stats, where, findings)

    # --- Check 1g: historical_percentile badge — recompute & certify the percentile rank of an
    # observed value within the historical distribution of one numeric column. Fires when a
    # historical_percentile object is present OR relationship=="historical_percentile". The gate
    # recomputes the rank of the badge's CLAIMED observed value from the shipped move column via
    # catalog.derive.historical_percentile_from_rows.
    if (isinstance(stats.get("historical_percentile"), dict)
            or stats.get("relationship") == "historical_percentile"):
        _verify_historical_percentile(bundle, stats, where, findings)

    # --- Check 1h: bootstrap-CI badge — recompute & certify the DETERMINISTIC percentile-bootstrap
    # interval around the headline scalar of whatever certified statistic this badge carries. Fires
    # only when stats.ci is present (a NO-OP otherwise — absent CI never fails a story). The gate
    # resolves the statistic via the SAME relationship/badge dispatch the other checks use, rebuilds
    # that callable over the shipped rows, and recomputes the interval via catalog.derive.bootstrap_ci.
    if isinstance(stats.get("ci"), dict):
        _verify_ci(bundle, stats, where, findings)

    # --- Check 1i: leave-one-out robustness badge — recompute & certify the DETERMINISTIC jackknife
    # influence summary (point / max_abs_shift / loo range / sign flags / most-influential unit) for
    # the headline scalar of whatever certified statistic this badge carries. Fires only when
    # stats.robustness is present (a NO-OP otherwise — absent robustness never fails a story). The gate
    # resolves the statistic via the SAME relationship/badge dispatch Check 1h uses, rebuilds that
    # callable over the shipped rows, and recomputes the summary via catalog.derive.leave_one_out_influence.
    if isinstance(stats.get("robustness"), dict):
        _verify_robustness(bundle, stats, where, findings)

    # --- Check 1j: control-swap explorer badge — recompute & certify the SINGLE-ADJUSTOR confound
    # screen behind the interactive control-swap toggle: for EACH leftover covariate, the focal's
    # adjusted association with the outcome controlling for that ONE candidate. Fires only when
    # stats.control_swap is present (a NO-OP otherwise — absent control_swap never fails a story).
    # The gate derives the SAME candidate set the builder screened (control_swap_candidate_fields)
    # over the source dataset's columns and recomputes every candidate via screen_confounds_from_rows
    # over the shipped rows, certifying total_r and each candidate's adjusted_r / share_accounted /
    # vif element-wise (FATAL on a missing/extra candidate or any value mismatch). A shipped
    # interactive control-swap value is exactly as trustworthy as the published headline.
    if isinstance(stats.get("control_swap"), dict):
        _verify_control_swap(bundle, stats, where, findings)

    # --- Check 5: n consistency (independent of whether r is present) ---
    # This is the LEGACY heuristic for bivariate correlation badges WITHOUT explicit
    # linkage: it infers the joined dataset by matching stats.n to a derived dataset's
    # row count. A badge that names its source explicitly (source_dataset_id) is EXEMPT
    # — its n is authoritatively verified against that named dataset by the relationship's
    # dedicated verifier (_verify_model / _verify_concentration / _verify_period_return /
    # _verify_historical_percentile / …), and the source may legitimately be a fresh (not
    # derived) dataset whose row count this heuristic never considers. Running it there
    # produces false n-consistency warnings (e.g. a period_return badge with n=periods on
    # a fresh price series). Mirrors the has_explicit gate on the pearson_r path below.
    if claimed_n is not None and "source_dataset_id" not in stats:
        # A non-integer n cannot be a row count; reject it rather than truncating via
        # int() (which would silently match a fabricated 3.9 to a 3-row dataset).
        if not isinstance(claimed_n, int) or isinstance(claimed_n, bool):
            findings.append(Finding(
                "n-consistency", SEVERITY["n-consistency"],
                f"stats.n={claimed_n!r} must be an integer row count (the joined dataset's "
                "row count); a non-integer n cannot be lined up with any derived dataset.",
                where,
            ))
        elif _find_matching_derived(bundle, claimed_n) is None:
            # Is there any derived dataset at all whose n differs? Then flag the gap.
            derived = _derived_datasets(bundle)
            counts = [_row_count(ds) for ds in derived]
            if derived and claimed_n not in [c for c in counts if c is not None]:
                findings.append(Finding(
                    "n-consistency", SEVERITY["n-consistency"],
                    f"stats.n={claimed_n} matches no derived dataset's row count "
                    f"(derived datasets have rows={counts}). Make stats.n equal the row "
                    f"count of the joined dataset the correlation was computed on.",
                    where,
                ))

    # --- Check 1: recompute r from the shipped rows. ---
    # When a pearson_r is claimed it MUST be recomputable, and an unrecomputable
    # claim is fatal (an unverifiable statistic is indistinguishable from a
    # fabricated one). Two paths:
    #   (a) EXPLICIT linkage (preferred): stats.source_dataset_id + value_columns
    #       name exactly which dataset and which two columns produced r. Required
    #       whenever pearson_r is present.
    #   (b) HEURISTIC fallback (legacy bundles without explicit linkage): infer the
    #       derived dataset by a unique row-count match. Retained for back-compat,
    #       but its can't-line-it-up outcomes are now fatal too.
    if not isinstance(claimed_r, (int, float)) or isinstance(claimed_r, bool):
        return
    claimed_r = float(claimed_r)
    if not _finite_or_fatal(claimed_r, "stats.pearson_r", where, findings):
        return

    has_explicit = ("source_dataset_id" in stats) or ("value_columns" in stats)
    if has_explicit:
        _verify_explicit(bundle, stats, claimed_r, claimed_n, where, findings)
    else:
        _verify_heuristic(bundle, stats, claimed_r, claimed_n, where, findings)


def _verify_explicit(bundle, stats, claimed_r, claimed_n, where, findings):
    """Recompute r from the explicitly-named dataset + value_columns. Any failure to
    line it up (missing linkage, bad dataset, wrong column count, non-numeric,
    mismatched lengths, constant column) is FATAL — a stat-linkage finding."""
    src_id = stats.get("source_dataset_id")
    cols = stats.get("value_columns")

    if not isinstance(src_id, str) or not src_id:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.pearson_r={claimed_r} is present but stats.source_dataset_id is "
            "missing/invalid. A claimed correlation must name the dataset whose shipped "
            "rows it was computed from so the gate can recompute it.",
            where,
        ))
        return

    if (not isinstance(cols, list) or len(cols) != 2
            or not all(isinstance(c, str) and c for c in cols)):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.pearson_r={claimed_r} is present but stats.value_columns must be "
            f"exactly two non-empty column names (got {cols!r}). Name the two numeric "
            "series correlated so the gate can recompute r.",
            where,
        ))
        return

    ds = _dataset_by_id(bundle, src_id)
    if ds is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.source_dataset_id={src_id!r} does not resolve to any dataset id in "
            "this story, so stats.pearson_r cannot be recomputed.",
            where,
        ))
        return

    col_a, col_b = cols[0], cols[1]
    declared = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
    missing = [c for c in (col_a, col_b) if c not in declared]
    if missing:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.value_columns {cols!r} name column(s) {missing!r} absent from the "
            f"declared columns of dataset {src_id!r}. r cannot be recomputed.",
            where,
        ))
        return

    # Build PAIRED series: only rows where BOTH columns coerce to a number count.
    xs, ys = [], []
    bad = 0
    for row in ds.get("rows", []):
        if not isinstance(row, dict):
            continue
        a = _coerce_number(row.get(col_a))
        b = _coerce_number(row.get(col_b))
        if a is None or b is None:
            bad += 1
            continue
        xs.append(a)
        ys.append(b)

    if bad:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.value_columns {cols!r} in dataset {src_id!r} have {bad} row(s) where "
            "a value is missing or non-numeric, so the correlation cannot be cleanly "
            "recomputed. Ship clean numeric pairs for the two correlated columns.",
            where,
        ))
        return

    if len(xs) < 3:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.pearson_r={claimed_r} cannot be recomputed: dataset {src_id!r} yields "
            f"only {len(xs)} numeric pair(s) over columns {cols!r} (need >= 3).",
            where,
        ))
        return

    # n-consistency against the actual recomputed pair count (when n is claimed).
    # A non-integer n is rejected up front (a fractional pair count is meaningless and
    # int()-truncation would let e.g. 3.9 pass against 3 pairs) — mirrors the strict
    # isinstance(int) guard on the concentration / period_return / categorical paths.
    if claimed_n is not None:
        if not isinstance(claimed_n, int) or isinstance(claimed_n, bool):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.n={claimed_n!r} must be an integer (the recomputed numeric-pair "
                f"count); got a non-integer. Set n to the {len(xs)} pairs in {src_id!r}.",
                where,
            ))
            return
        if claimed_n != len(xs):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.n={claimed_n} does not equal the {len(xs)} numeric pairs "
                f"in {src_id!r} over columns {cols!r}. Set n to the recomputed pair count.",
                where,
            ))
            return

    actual_r = _pearson(xs, ys)
    if actual_r is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.pearson_r={claimed_r} cannot be recomputed: a column in {cols!r} of "
            f"dataset {src_id!r} is constant (zero variance). r is undefined.",
            where,
        ))
        return

    delta = abs(actual_r - claimed_r)
    if delta > PEARSON_TOLERANCE:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.pearson_r={claimed_r:+.4f} does NOT match the value recomputed from "
            f"the shipped rows of dataset {src_id!r} ({cols[0]} vs {cols[1]}): "
            f"actual r={actual_r:+.4f} (|Δ|={delta:.4f} > tol {PEARSON_TOLERANCE}). "
            "A number you did not compute is prose — fix stats.pearson_r or the rows.",
            where,
        ))
    # else: verified clean — no finding (silence == pass).


def _verify_model(bundle, stats, where, findings):
    """Recompute the multivariate regression badge from the shipped rows and certify it.

    Resolves stats.source_dataset_id, confirms model.outcome and every predictor name are
    real numeric columns, builds the paired numeric rows (dropping any row where a needed
    value is missing/non-numeric — the bivariate path's discipline), re-applies each
    predictor's recorded transform via the SHARED core catalog.derive.regress_from_rows,
    then compares the recomputed r2 / per-predictor beta_std / partial_r (when claimed) to
    the badge within MODEL_TOLERANCE. A real mismatch is a fatal stat-verification finding;
    a structural problem (missing column, too few rows, predictor mismatch, unrecomputable)
    is a fatal stat-linkage finding. Reuses the same shared compute that produced the badge,
    so a clean badge matches by construction."""
    model = stats.get("model")
    if not isinstance(model, dict):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.relationship=='regression' but stats.model is missing/invalid. A "
            "regression badge must carry a 'model' object (outcome + predictors + r2 + n) "
            "so the gate can recompute it from the shipped rows.",
            where,
        ))
        return

    if _regress_from_rows is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.model is present but the shared regression core "
            "(catalog.derive.regress_from_rows) could not be imported, so the model cannot "
            "be recomputed and certified. An unverifiable model is treated as a linkage "
            "failure.",
            where,
        ))
        return

    outcome = model.get("outcome")
    predictors = model.get("predictors")
    if not isinstance(outcome, str) or not outcome:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.model.outcome must be a non-empty column name so the gate knows which "
            "shipped column is the regression outcome.",
            where,
        ))
        return
    if not isinstance(predictors, list) or len(predictors) < 1:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.model.predictors must be a non-empty array; a regression with no "
            "predictors cannot be recomputed.",
            where,
        ))
        return

    # Extract (name, transform) specs in badge order; validate each predictor entry.
    specs = []           # [(name, transform), ...]
    claimed_beta = {}    # name -> claimed beta_std
    claimed_partial = {} # name -> claimed partial_r (only when present)
    claimed_pooled = {}  # name -> claimed pooled_beta_std (within-only contrast; when present)
    for idx, p in enumerate(predictors):
        if not isinstance(p, dict):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.model.predictors[{idx}] is not an object.", where,
            ))
            return
        name = p.get("name")
        transform = p.get("transform")
        beta = p.get("beta_std")
        if not isinstance(name, str) or not name:
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.model.predictors[{idx}].name must be a non-empty column name.",
                where,
            ))
            return
        if transform not in ("raw", "log"):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.model.predictors[{idx}] ({name!r}) has transform {transform!r}; "
                "must be one of 'raw'|'log' so the gate can reproduce the fit.",
                where,
            ))
            return
        if not isinstance(beta, (int, float)) or isinstance(beta, bool):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.model.predictors[{idx}] ({name!r}) is missing a numeric "
                "beta_std to verify.",
                where,
            ))
            return
        if not _finite_or_fatal(beta, f"stats.model.predictors[{idx}] ({name!r}) beta_std",
                                where, findings):
            return
        specs.append((name, transform))
        claimed_beta[name] = float(beta)
        partial = p.get("partial_r")
        if isinstance(partial, (int, float)) and not isinstance(partial, bool):
            if not _finite_or_fatal(partial, f"stats.model.predictors[{idx}] ({name!r}) partial_r",
                                    where, findings):
                return
            claimed_partial[name] = float(partial)
        pooled_beta = p.get("pooled_beta_std")
        if isinstance(pooled_beta, (int, float)) and not isinstance(pooled_beta, bool):
            if not _finite_or_fatal(pooled_beta,
                                    f"stats.model.predictors[{idx}] ({name!r}) pooled_beta_std",
                                    where, findings):
                return
            claimed_pooled[name] = float(pooled_beta)

    pred_names = [n for n, _t in specs]
    if len(set(pred_names)) != len(pred_names):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.model.predictors have duplicate name(s) ({pred_names!r}); each "
            "predictor must name a distinct column.",
            where,
        ))
        return

    claimed_r2 = model.get("r2")
    claimed_n = model.get("n")
    if not isinstance(claimed_r2, (int, float)) or isinstance(claimed_r2, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.model.r2 must be a number to verify the regression fit.", where,
        ))
        return
    if not _finite_or_fatal(claimed_r2, "stats.model.r2", where, findings):
        return

    # Resolve the source dataset (same lookup the bivariate path uses).
    src_id = stats.get("source_dataset_id")
    if not isinstance(src_id, str) or not src_id:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.model is present but stats.source_dataset_id is missing/invalid. A "
            "regression badge must name the dataset whose shipped rows it was fit on so "
            "the gate can recompute it.",
            where,
        ))
        return
    ds = _dataset_by_id(bundle, src_id)
    if ds is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.source_dataset_id={src_id!r} does not resolve to any dataset id in "
            "this story, so stats.model cannot be recomputed.",
            where,
        ))
        return

    declared = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
    needed = [outcome] + pred_names
    missing = [c for c in needed if c not in declared]
    if missing:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.model names column(s) {missing!r} absent from the declared columns of "
            f"dataset {src_id!r}. The model cannot be recomputed.",
            where,
        ))
        return

    # --- WITHIN / fixed-effects badge: recompute the within estimator, demeaning by entity.
    # `within: true` means the badge is the within-entity (FE) fit; the gate must demean each
    # column by its entity mean before refitting (the within_regress_from_rows core). It
    # infers the entity-key column as the lone panel key (iso3/fips/m49) declared on D — the
    # same grain the rest of the system keys on. 0 or >1 candidate keys is unverifiable.
    within = model.get("within") is True
    entity_field = None
    if within:
        if _within_regress_from_rows is None:
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                "stats.model.within is true but the shared within-entity core "
                "(catalog.derive.within_regress_from_rows) could not be imported, so the "
                "fixed-effects fit cannot be recomputed and certified.",
                where,
            ))
            return
        entity_candidates = [k for k in ("iso3", "fips", "m49") if k in declared]
        if len(entity_candidates) != 1:
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.model.within is true but dataset {src_id!r} does not declare exactly "
                f"one entity-key column (iso3/fips/m49) to demean by (found "
                f"{entity_candidates!r}). A fixed-effects badge needs an unambiguous entity "
                "grain so the gate can reproduce the within transform.",
                where,
            ))
            return
        entity_field = entity_candidates[0]

    # Does D ALSO ship the three residuals-as-subject columns? If so we certify them
    # against the same fit below (residuals dataset convention). Resolve once here so we
    # can capture each kept row's shipped residual values in perfect alignment with
    # clean_rows (same rows, same order) as we build the design.
    _RESID_COLS = ("predicted", "residual", "residual_z")
    ships_residuals = all(c in declared for c in _RESID_COLS)

    # Build paired numeric rows: keep only rows where the outcome AND every predictor
    # coerce to a number (the bivariate path's drop-missing discipline). Preserve order.
    # When D ships residual columns, capture each KEPT row's shipped predicted/residual/
    # residual_z alongside clean_rows so the residuals recompute lines up index-for-index.
    clean_rows = []
    shipped_resid = []  # parallel to clean_rows: {col: coerced float or None} per kept row
    bad = 0
    for row in ds.get("rows", []):
        if not isinstance(row, dict):
            continue
        vals = {}
        ok = True
        for c in needed:
            f = _coerce_number(row.get(c))
            if f is None:
                ok = False
                break
            vals[c] = f
        if not ok:
            bad += 1
            continue
        if within:
            # Carry the entity key (raw, uncoerced) so the within core can demean by it. A
            # row whose entity key is missing cannot be assigned to an entity — drop it.
            ev = row.get(entity_field)
            if ev is None:
                bad += 1
                continue
            vals[entity_field] = ev
        clean_rows.append(vals)
        if ships_residuals:
            shipped_resid.append({c: _coerce_number(row.get(c)) for c in _RESID_COLS})

    if len(clean_rows) < 3:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.model cannot be recomputed: dataset {src_id!r} yields only "
            f"{len(clean_rows)} fully-numeric row(s) over columns {needed!r} (need >= 3; "
            f"{bad} row(s) dropped for missing/non-numeric values).",
            where,
        ))
        return

    # n-consistency: the badge n must equal the recomputed clean row count.
    # Reject a non-integer n outright (fractional row count is meaningless; int()
    # truncation would mask a fabricated count) — mirrors the strict isinstance(int)
    # guard the concentration / period_return / categorical paths already use.
    if claimed_n is not None:
        if not isinstance(claimed_n, int) or isinstance(claimed_n, bool):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.model.n={claimed_n!r} must be an integer (the recomputed clean "
                f"row count); got a non-integer. Set n to the {len(clean_rows)} fully-"
                f"numeric rows in {src_id!r}.",
                where,
            ))
            return
        if claimed_n != len(clean_rows):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.model.n={claimed_n} does not equal the {len(clean_rows)} "
                f"fully-numeric rows in {src_id!r} over columns {needed!r}. Set n to the "
                "recomputed row count.",
                where,
            ))
            return

    # Recompute via the SHARED core — identical math to the badge by construction. For a
    # within/FE badge this is within_regress_from_rows (demean by entity, then fit); for an
    # ordinary regression it is regress_from_rows. Either way the gate calls the same
    # function that produced the badge, so a clean badge matches.
    try:
        if within:
            recomputed = _within_regress_from_rows(clean_rows, entity_field, outcome, specs)
        else:
            recomputed = _regress_from_rows(clean_rows, outcome, specs)
    except Exception as e:  # pragma: no cover - core is defensive; never crash the gate
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.model could not be recomputed from dataset {src_id!r}: the shared "
            f"{'within-entity' if within else 'regression'} core raised "
            f"{type(e).__name__}: {e}.",
            where,
        ))
        return
    if not isinstance(recomputed, dict) or recomputed.get("r2") is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.model could not be recomputed from dataset {src_id!r}: the fit is "
            + ("underdetermined within-df (n - n_entities <= predictors+1), singular (e.g. "
               "a time-invariant predictor), or otherwise undefined."
               if within else
               "underdetermined (n <= predictors+1), singular, or otherwise undefined."),
            where,
        ))
        return

    rec_preds = recomputed.get("predictors", {})

    # --- Compare r2. ---
    rec_r2 = recomputed["r2"]
    if abs(rec_r2 - claimed_r2) > MODEL_TOLERANCE:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.model.r2={claimed_r2:+.4f} does NOT match the value recomputed from the "
            f"shipped rows of dataset {src_id!r}: actual r2={rec_r2:+.4f} "
            f"(|Δ|={abs(rec_r2 - claimed_r2):.4f} > tol {MODEL_TOLERANCE}). A number you "
            "did not compute is prose — fix stats.model.r2 or the rows.",
            where,
        ))

    # --- Compare each predictor's beta_std (and partial_r when claimed). ---
    for name in pred_names:
        rp = rec_preds.get(name, {}) if isinstance(rec_preds, dict) else {}
        rec_beta = rp.get("beta_std")
        if rec_beta is None:
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.model predictor {name!r} could not be recomputed (its "
                "standardized beta is undefined — likely a constant column).",
                where,
            ))
            continue
        if abs(rec_beta - claimed_beta[name]) > MODEL_TOLERANCE:
            findings.append(Finding(
                "stat-verification", SEVERITY["stat-verification"],
                f"stats.model predictor {name!r} beta_std={claimed_beta[name]:+.4f} does "
                f"NOT match the value recomputed from the shipped rows of {src_id!r}: "
                f"actual beta_std={rec_beta:+.4f} "
                f"(|Δ|={abs(rec_beta - claimed_beta[name]):.4f} > tol {MODEL_TOLERANCE}).",
                where,
            ))
        if name in claimed_partial:
            rec_partial = rp.get("partial_r")
            if rec_partial is None:
                findings.append(Finding(
                    "stat-linkage", SEVERITY["stat-linkage"],
                    f"stats.model predictor {name!r} claims a partial_r but it could not "
                    "be recomputed (undefined — likely a constant residual).",
                    where,
                ))
            elif abs(rec_partial - claimed_partial[name]) > MODEL_TOLERANCE:
                findings.append(Finding(
                    "stat-verification", SEVERITY["stat-verification"],
                    f"stats.model predictor {name!r} partial_r={claimed_partial[name]:+.4f} "
                    f"does NOT match the value recomputed from {src_id!r}: actual "
                    f"partial_r={rec_partial:+.4f} "
                    f"(|Δ|={abs(rec_partial - claimed_partial[name]):.4f} > tol "
                    f"{MODEL_TOLERANCE}).",
                    where,
                ))

    # --- WITHIN-vs-POOLED contrast certification (pooled_beta_std). ---
    # A within badge MAY carry, per predictor, the POOLED (cross-entity / between) standardized
    # beta on the SAME rows — the Easterlin within-vs-pooled contrast. It is only meaningful on
    # a within (fixed-effects) model: an ordinary model's beta_std already IS the pooled beta.
    # When present, recompute the pooled OLS via the SHARED regress_from_rows core on the same
    # clean_rows/specs/outcome (the exact fit within_regress runs for its pooled betas) and
    # certify each claimed value matches by construction.
    if claimed_pooled and not within:
        offenders = sorted(claimed_pooled)
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.model predictor(s) {offenders!r} carry pooled_beta_std but "
            "stats.model.within is not true; the pooled contrast field is only meaningful on "
            "a within (fixed-effects) model — an ordinary model's beta_std already IS the "
            "pooled beta. Drop pooled_beta_std or set within=true.",
            where,
        ))
    elif claimed_pooled and within:
        try:
            pooled_rec = _regress_from_rows(clean_rows, outcome, specs)
        except Exception as e:  # pragma: no cover - core is defensive; never crash the gate
            pooled_rec = None
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.model carries pooled_beta_std but the pooled contrast could not be "
                f"recomputed from dataset {src_id!r}: the shared regression core raised "
                f"{type(e).__name__}: {e}.",
                where,
            ))
        else:
            if not isinstance(pooled_rec, dict) or pooled_rec.get("r2") is None:
                findings.append(Finding(
                    "stat-linkage", SEVERITY["stat-linkage"],
                    f"stats.model carries pooled_beta_std but the pooled fit on dataset "
                    f"{src_id!r} is underdetermined (n <= predictors+1), singular, or "
                    "otherwise undefined, so pooled_beta_std cannot be certified.",
                    where,
                ))
                pooled_rec = None
        if isinstance(pooled_rec, dict):
            pooled_preds = pooled_rec.get("predictors", {})
            for name in pred_names:
                if name not in claimed_pooled:
                    continue
                pp = pooled_preds.get(name, {}) if isinstance(pooled_preds, dict) else {}
                rec_pooled = pp.get("beta_std")
                if rec_pooled is None:
                    findings.append(Finding(
                        "stat-linkage", SEVERITY["stat-linkage"],
                        f"stats.model predictor {name!r} pooled_beta_std could not be "
                        "recomputed (its pooled standardized beta is undefined — likely a "
                        "constant column).",
                        where,
                    ))
                elif abs(rec_pooled - claimed_pooled[name]) > MODEL_TOLERANCE:
                    findings.append(Finding(
                        "stat-verification", SEVERITY["stat-verification"],
                        f"stats.model predictor {name!r} pooled_beta_std="
                        f"{claimed_pooled[name]:+.4f} does NOT match the pooled value "
                        f"recomputed from the shipped rows of {src_id!r}: actual pooled "
                        f"beta_std={rec_pooled:+.4f} "
                        f"(|Δ|={abs(rec_pooled - claimed_pooled[name]):.4f} > tol "
                        f"{MODEL_TOLERANCE}).",
                        where,
                    ))

    # --- Residuals-as-subject certification (folded in here because the model just fit). ---
    # When the source dataset D ALSO declares predicted/residual/residual_z, those columns
    # are a derived "who breaks the joint model" subject. Recompute them via the SHARED
    # core on the EXACT clean_rows/specs/outcome the model used (perfect alignment — same
    # rows, same order) and compare element-wise. residuals_from_rows fits the same OLS
    # regress_from_rows just verified, so a clean residuals dataset matches by construction.
    if ships_residuals:
        _verify_residuals(clean_rows, shipped_resid, outcome, specs, src_id, where, findings)
    # else (all within tolerance): verified clean — no finding (silence == pass).


# Tolerances for the residuals certification.
#   * residual_z is a standardized (unitless) quantity on the same footing as beta_std /
#     partial_r, so it shares MODEL_TOLERANCE.
#   * predicted/residual are in the outcome's RAW units, which can be large (GDP, etc.), so
#     a fixed absolute tolerance would be too strict on big values and too loose on tiny
#     ones. We use a combined abs+relative band, abs(Δ) <= RESIDUAL_ABS_TOL * (1 + |rec|):
#     ~1e-6 absolute near zero, scaling to ~1e-6 relative for large magnitudes. This is a
#     float-roundtrip guard (JSON serialize/parse of the shipped value), NOT a fudge factor
#     — a genuinely edited residual moves far more than this and is caught.
RESIDUAL_ABS_TOL = 1e-6


def _verify_residuals(clean_rows, shipped_resid, outcome, specs, src_id, where, findings):
    """Recompute the residuals-as-subject columns from the SAME (clean_rows, outcome,
    specs) the model fit on and certify the shipped predicted/residual/residual_z against
    them element-wise. shipped_resid is parallel to clean_rows: shipped_resid[i] is
    {predicted, residual, residual_z} (coerced floats or None) for the i-th kept row.

    A real element-wise mismatch is a fatal stat-verification finding (the residual subject
    was fabricated/edited away from the fit). If residuals_from_rows cannot recompute (it
    returns None — should not happen since the model already fit), that is a stat-linkage
    finding (an unverifiable residual subject is treated like a fabricated one)."""
    if _residuals_from_rows is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"dataset {src_id!r} declares residual columns (predicted/residual/residual_z) "
            "but the shared residuals core (catalog.derive.residuals_from_rows) could not "
            "be imported, so they cannot be recomputed and certified.",
            where,
        ))
        return

    try:
        rec = _residuals_from_rows(clean_rows, outcome, specs)
    except Exception as e:  # pragma: no cover - core is defensive; never crash the gate
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"dataset {src_id!r} residual columns could not be recomputed: the shared "
            f"residuals core raised {type(e).__name__}: {e}.",
            where,
        ))
        return
    if not isinstance(rec, dict) or not isinstance(rec.get("residuals"), list):
        # The model fit above, so this should not happen; treat as unverifiable.
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"dataset {src_id!r} declares residual columns but residuals_from_rows returned "
            "no residuals to certify against (the fit is underdetermined/singular).",
            where,
        ))
        return

    rec_resid = rec["residuals"]
    if len(rec_resid) != len(shipped_resid):  # pragma: no cover - built in lockstep
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"dataset {src_id!r} residual recompute produced {len(rec_resid)} rows but "
            f"{len(shipped_resid)} clean rows carry shipped residuals — cannot align.",
            where,
        ))
        return

    for i, (ship, recr) in enumerate(zip(shipped_resid, rec_resid)):
        for col in ("predicted", "residual", "residual_z"):
            s = ship.get(col)
            r = recr.get(col)
            if s is None or r is None:
                findings.append(Finding(
                    "stat-verification", SEVERITY["stat-verification"],
                    f"dataset {src_id!r} row {i} column {col!r} is missing or non-numeric "
                    "in the shipped residuals; every kept model row must carry a numeric "
                    f"{col}. A residual you did not compute is prose.",
                    where,
                ))
                continue
            if col == "residual_z":
                tol = MODEL_TOLERANCE
                ok = abs(s - r) <= tol
            else:
                tol = RESIDUAL_ABS_TOL * (1.0 + abs(r))
                ok = abs(s - r) <= tol
            if not ok:
                findings.append(Finding(
                    "stat-verification", SEVERITY["stat-verification"],
                    f"dataset {src_id!r} row {i} column {col!r}={s:+.6g} does NOT match the "
                    f"value recomputed from the same shipped rows the model fit on: actual "
                    f"{col}={r:+.6g} (|Δ|={abs(s - r):.3g} > tol {tol:.3g}). The residual "
                    "subject was edited away from the certified model fit.",
                    where,
                ))


def _verify_decomposition(bundle, stats, where, findings):
    """Recompute & certify a DESCRIPTIVE association-decomposition badge from the shipped
    rows. Resolves source_dataset_id, rebuilds the clean numeric rows over outcome + focal +
    adjustors, re-applies each recorded transform, and recomputes — via the shared core
    catalog.derive.decompose_association_from_rows — total_r (unadjusted Pearson), adjusted_r
    (the focal's partial r after adjusting for the adjustors), and share_accounted. A real
    mismatch (> tolerance) is fatal stat-verification; a structural problem is fatal
    stat-linkage. TWO extra hard guards so the agent cannot present an artifact as a finding:
    a near-zero unadjusted association (nothing to decompose) is fatal decomposition-
    degenerate, and a severely collinear focal/adjustor set (VIF>10 — the adjusted partial is
    unstable) is fatal decomposition-collinear. Reuses the same shared OLS that produced the
    badge, so a clean badge matches by construction. Descriptive throughout — it certifies an
    attenuation of an observed association, never a mediated/causal effect."""
    dec = stats.get("decomposition")
    if not isinstance(dec, dict):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.relationship=='decomposition' but stats.decomposition is missing/invalid. "
            "A decomposition badge must carry a 'decomposition' object (outcome + focal + "
            "adjustors + total_r + adjusted_r + share_accounted + n) so the gate can "
            "recompute it from the shipped rows.",
            where,
        ))
        return
    if _decompose_from_rows is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.decomposition is present but the shared decomposition core "
            "(catalog.derive.decompose_association_from_rows) could not be imported, so it "
            "cannot be recomputed and certified.",
            where,
        ))
        return

    outcome = dec.get("outcome")
    focal = dec.get("focal")
    adjustors = dec.get("adjustors")
    if not isinstance(outcome, str) or not outcome:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.decomposition.outcome must be a non-empty column name.", where,
        ))
        return
    if not isinstance(focal, dict) or not isinstance(focal.get("name"), str) \
            or not focal.get("name") or focal.get("transform") not in ("raw", "log"):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.decomposition.focal must be an object with a non-empty 'name' and a "
            "'transform' of 'raw'|'log'.",
            where,
        ))
        return
    if not isinstance(adjustors, list) or len(adjustors) < 1:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.decomposition.adjustors must be a non-empty array (the adjustor set the "
            "association is adjusted for).",
            where,
        ))
        return
    focal_name = focal["name"]
    focal_spec = (focal_name, focal["transform"])
    adjustor_specs = []
    for idx, a in enumerate(adjustors):
        if not isinstance(a, dict) or not isinstance(a.get("name"), str) or not a.get("name") \
                or a.get("transform") not in ("raw", "log"):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.decomposition.adjustors[{idx}] must be an object with a non-empty "
                "'name' and a 'transform' of 'raw'|'log'.",
                where,
            ))
            return
        adjustor_specs.append((a["name"], a["transform"]))

    names = [outcome, focal_name] + [f for f, _t in adjustor_specs]
    if len(set(names)) != len(names):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.decomposition names a column more than once ({names!r}); the outcome, "
            "focal, and each adjustor must be distinct columns.",
            where,
        ))
        return

    claimed_total = dec.get("total_r")
    claimed_adj = dec.get("adjusted_r")
    claimed_share = dec.get("share_accounted")
    claimed_n = dec.get("n")
    for key, val in (("total_r", claimed_total), ("adjusted_r", claimed_adj),
                     ("share_accounted", claimed_share)):
        if not isinstance(val, (int, float)) or isinstance(val, bool):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.decomposition.{key} must be a number to verify the decomposition.",
                where,
            ))
            return
        if not _finite_or_fatal(val, f"stats.decomposition.{key}", where, findings):
            return

    src_id = stats.get("source_dataset_id")
    if not isinstance(src_id, str) or not src_id:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.decomposition is present but stats.source_dataset_id is missing/invalid. "
            "A decomposition badge must name the dataset whose shipped rows it was computed "
            "from so the gate can recompute it.",
            where,
        ))
        return
    ds = _dataset_by_id(bundle, src_id)
    if ds is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.source_dataset_id={src_id!r} does not resolve to any dataset id in this "
            "story, so stats.decomposition cannot be recomputed.",
            where,
        ))
        return

    declared = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
    missing = [c for c in names if c not in declared]
    if missing:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.decomposition names column(s) {missing!r} absent from the declared "
            f"columns of dataset {src_id!r}. The decomposition cannot be recomputed.",
            where,
        ))
        return

    # Build clean numeric rows over outcome + focal + adjustors (drop-missing discipline).
    clean_rows = []
    bad = 0
    for row in ds.get("rows", []):
        if not isinstance(row, dict):
            continue
        vals = {}
        ok = True
        for c in names:
            f = _coerce_number(row.get(c))
            if f is None:
                ok = False
                break
            vals[c] = f
        if not ok:
            bad += 1
            continue
        clean_rows.append(vals)

    k = 1 + len(adjustor_specs)
    if len(clean_rows) <= k + 1:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.decomposition cannot be recomputed: dataset {src_id!r} yields only "
            f"{len(clean_rows)} fully-numeric row(s) over columns {names!r} (need > "
            f"{k + 1}; {bad} row(s) dropped for missing/non-numeric values).",
            where,
        ))
        return

    # Reject a non-integer n outright (a fractional row count is meaningless and int()
    # truncation would let a fabricated count slip past equality) — mirrors the strict
    # isinstance(int) guard the concentration / period_return / categorical paths use.
    if claimed_n is not None:
        if not isinstance(claimed_n, int) or isinstance(claimed_n, bool):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.decomposition.n={claimed_n!r} must be an integer (the recomputed "
                f"clean row count); got a non-integer. Set n to the {len(clean_rows)} "
                f"fully-numeric rows in {src_id!r}.",
                where,
            ))
            return
        if claimed_n != len(clean_rows):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.decomposition.n={claimed_n} does not equal the "
                f"{len(clean_rows)} fully-numeric rows in {src_id!r} over columns {names!r}. "
                "Set n to the recomputed row count.",
                where,
            ))
            return

    try:
        rec = _decompose_from_rows(clean_rows, outcome, focal_spec, adjustor_specs)
    except Exception as e:  # pragma: no cover - core is defensive; never crash the gate
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.decomposition could not be recomputed from dataset {src_id!r}: the shared "
            f"decomposition core raised {type(e).__name__}: {e}.",
            where,
        ))
        return
    if not isinstance(rec, dict) or rec.get("total_r") is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.decomposition could not be recomputed from dataset {src_id!r}: the fit is "
            "underdetermined/singular, or the focal/outcome is constant (the association is "
            "undefined).",
            where,
        ))
        return

    rec_total = rec["total_r"]
    rec_adj = rec["adjusted_r"]
    rec_share = rec["share_accounted"]

    # --- Hard guard 1: a near-zero unadjusted association has nothing to decompose. ---
    if abs(rec_total) < DECOMP_MIN_TOTAL_R:
        findings.append(Finding(
            "decomposition-degenerate", SEVERITY["decomposition-degenerate"],
            f"stats.decomposition has a near-zero unadjusted association (recomputed "
            f"total_r={rec_total:+.4f}, |r| < {DECOMP_MIN_TOTAL_R}). There is no meaningful "
            "association to decompose and the share is numerically unstable — do not present "
            "this as a finding.",
            where,
        ))
        return

    # --- Hard guard 2: a severely collinear focal/adjustor set is an unstable artifact. ---
    vif_items = [("focal " + rec["focal"]["field"], rec["focal"]["vif"])] + \
                [(a["field"], a["vif"]) for a in rec["adjustors"]]
    severe = [(f, v) for f, v in vif_items if v is not None and v > DECOMP_VIF_SEVERE]
    if severe:
        findings.append(Finding(
            "decomposition-collinear", SEVERITY["decomposition-collinear"],
            "stats.decomposition is built on a SEVERELY collinear adjustor set ("
            + ", ".join(f"{f} VIF={v:.1f}" for f, v in severe)
            + f" > {DECOMP_VIF_SEVERE}). The adjusted association is unstable, so the share "
            "accounted for is an artifact of collinearity, not a finding — drop or combine "
            "the collinear adjustors.",
            where,
        ))
        return

    # --- Compare the three recomputed quantities to the claimed badge values. ---
    if abs(rec_total - float(claimed_total)) > PEARSON_TOLERANCE:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.decomposition.total_r={float(claimed_total):+.4f} does NOT match the value "
            f"recomputed from the shipped rows of {src_id!r}: actual total_r={rec_total:+.4f} "
            f"(|Δ|={abs(rec_total - float(claimed_total)):.4f} > tol {PEARSON_TOLERANCE}). A "
            "number you did not compute is prose.",
            where,
        ))
    if abs(rec_adj - float(claimed_adj)) > MODEL_TOLERANCE:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.decomposition.adjusted_r={float(claimed_adj):+.4f} does NOT match the "
            f"value recomputed from {src_id!r}: actual adjusted_r={rec_adj:+.4f} "
            f"(|Δ|={abs(rec_adj - float(claimed_adj)):.4f} > tol {MODEL_TOLERANCE}).",
            where,
        ))
    if rec_share is not None and abs(rec_share - float(claimed_share)) > MODEL_TOLERANCE:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.decomposition.share_accounted={float(claimed_share):+.4f} does NOT match "
            f"the value recomputed from {src_id!r}: actual share={rec_share:+.4f} "
            f"(|Δ|={abs(rec_share - float(claimed_share)):.4f} > tol {MODEL_TOLERANCE}). The "
            "share is (|total_r| - |adjusted_r|) / |total_r| of the shipped rows.",
            where,
        ))
    # else (all within tolerance, non-degenerate, not collinear): verified clean — silence.


def _verify_concentration(bundle, stats, where, findings):
    """Recompute & certify a DESCRIPTIVE concentration/inequality badge from the shipped rows.
    Resolves source_dataset_id, confirms the value_column is a declared column, rebuilds the
    clean numeric values (drop-missing discipline), enforces n-consistency, and recomputes —
    via the shared cores catalog.derive.gini_from_rows / topk_share_from_rows — the Gini and
    (when top_k is present) the top-k share. A real mismatch (> CONCENTRATION_TOLERANCE) is
    fatal stat-verification; a structural problem (bad shape, missing column, core returns
    None) is fatal stat-linkage. Reuses the SAME cores that produced the badge, so a clean
    badge matches by construction. Descriptive throughout — it certifies how unevenly a column
    is distributed, never a claim about why."""
    conc = stats.get("concentration")
    if not isinstance(conc, dict):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.relationship=='concentration' but stats.concentration is missing/invalid. "
            "A concentration badge must carry a 'concentration' object (value_column + gini + "
            "n, optionally top_k + top_k_share) so the gate can recompute it from the shipped "
            "rows.",
            where,
        ))
        return
    if _gini_from_rows is None or _topk_share_from_rows is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.concentration is present but the shared concentration cores "
            "(catalog.derive.gini_from_rows / topk_share_from_rows) could not be imported, so "
            "it cannot be recomputed and certified.",
            where,
        ))
        return

    value_column = conc.get("value_column")
    if not isinstance(value_column, str) or not value_column:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.concentration.value_column must be a non-empty column name.", where,
        ))
        return
    claimed_gini = conc.get("gini")
    if not isinstance(claimed_gini, (int, float)) or isinstance(claimed_gini, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.concentration.gini must be a number to verify the concentration.", where,
        ))
        return
    if not _finite_or_fatal(claimed_gini, "stats.concentration.gini", where, findings):
        return
    claimed_n = conc.get("n")
    if not isinstance(claimed_n, int) or isinstance(claimed_n, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.concentration.n must be an integer (the clean row count).", where,
        ))
        return
    claimed_k = conc.get("top_k")
    claimed_share = conc.get("top_k_share")
    has_topk = claimed_k is not None or claimed_share is not None
    if has_topk:
        if not isinstance(claimed_k, int) or isinstance(claimed_k, bool):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                "stats.concentration.top_k must be an integer when a top-k share is claimed.",
                where,
            ))
            return
        if not isinstance(claimed_share, (int, float)) or isinstance(claimed_share, bool):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                "stats.concentration.top_k_share must be a number when top_k is set.", where,
            ))
            return
        if not _finite_or_fatal(claimed_share, "stats.concentration.top_k_share", where, findings):
            return

    src_id = stats.get("source_dataset_id")
    if not isinstance(src_id, str) or not src_id:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.concentration is present but stats.source_dataset_id is missing/invalid. "
            "A concentration badge must name the dataset whose shipped rows it was computed "
            "from so the gate can recompute it.",
            where,
        ))
        return
    ds = _dataset_by_id(bundle, src_id)
    if ds is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.source_dataset_id={src_id!r} does not resolve to any dataset id in this "
            "story, so stats.concentration cannot be recomputed.",
            where,
        ))
        return

    declared = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
    if value_column not in declared:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.concentration.value_column={value_column!r} is absent from the declared "
            f"columns of dataset {src_id!r}. The concentration cannot be recomputed.",
            where,
        ))
        return

    # Build clean numeric values over value_column (drop-missing discipline — a row whose
    # value is missing/non-numeric is dropped, so n is the clean count).
    clean_values = []
    for row in ds.get("rows", []):
        if not isinstance(row, dict):
            continue
        v = _coerce_number(row.get(value_column))
        if v is None:
            continue
        clean_values.append(v)

    if int(claimed_n) != len(clean_values):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.concentration.n={int(claimed_n)} does not equal the {len(clean_values)} "
            f"fully-numeric values in {src_id!r} for column {value_column!r}. Set n to the "
            "recomputed clean count.",
            where,
        ))
        return

    rec_gini = _gini_from_rows(ds.get("rows", []), value_column)
    if rec_gini is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.concentration could not be recomputed from dataset {src_id!r}: column "
            f"{value_column!r} is degenerate (fewer than 2 clean values, a non-positive total, "
            "or a negative value — the Gini coefficient is undefined).",
            where,
        ))
        return

    if abs(rec_gini - float(claimed_gini)) > CONCENTRATION_TOLERANCE:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.concentration.gini={float(claimed_gini):.4f} does NOT match the value "
            f"recomputed from the shipped rows of {src_id!r}: actual gini={rec_gini:.4f} "
            f"(|Δ|={abs(rec_gini - float(claimed_gini)):.4f} > tol {CONCENTRATION_TOLERANCE}). "
            "A number you did not compute is prose.",
            where,
        ))

    if has_topk:
        rec_share = _topk_share_from_rows(ds.get("rows", []), value_column, int(claimed_k))
        if rec_share is None:
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.concentration.top_k_share could not be recomputed from {src_id!r}: "
                f"top_k={int(claimed_k)} is invalid (k < 1) or column {value_column!r} is "
                "degenerate.",
                where,
            ))
            return
        if abs(rec_share - float(claimed_share)) > CONCENTRATION_TOLERANCE:
            findings.append(Finding(
                "stat-verification", SEVERITY["stat-verification"],
                f"stats.concentration.top_k_share={float(claimed_share):.4f} does NOT match the "
                f"value recomputed from {src_id!r}: actual share={rec_share:.4f} "
                f"(|Δ|={abs(rec_share - float(claimed_share)):.4f} > tol "
                f"{CONCENTRATION_TOLERANCE}). The share is sum(top {int(claimed_k)}) / sum(all) "
                "of the shipped value column.",
                where,
            ))
    # else (gini and any top-k share within tolerance): verified clean — silence.


def _verify_period_return(bundle, stats, where, findings):
    """Recompute & certify a DESCRIPTIVE period-return badge from the shipped rows. Resolves
    source_dataset_id, confirms the price_field + period_field are declared columns, and
    recomputes — via the shared core catalog.derive.period_return_from_rows — the ordered
    per-step %-change series and the total period return. A real mismatch on total_return OR any
    per-step pct_change (> PERIOD_RETURN_TOLERANCE, relative to the claimed magnitude) is fatal
    stat-verification; a structural problem (bad shape, missing column, core returns None, a
    returns-array length disagreement) is fatal stat-linkage. Reuses the SAME core that produced
    the badge, so a clean badge matches by construction. Descriptive throughout — it certifies
    how a level moved over time, never a claim about why."""
    pr = stats.get("period_return")
    if not isinstance(pr, dict):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.relationship=='period_return' but stats.period_return is missing/invalid. "
            "A period_return badge must carry a 'period_return' object (price_field + "
            "period_field + total_return + n + returns) so the gate can recompute it from the "
            "shipped rows.",
            where,
        ))
        return
    if _period_return_from_rows is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.period_return is present but the shared period-return core "
            "(catalog.derive.period_return_from_rows) could not be imported, so it cannot be "
            "recomputed and certified.",
            where,
        ))
        return

    price_field = pr.get("price_field")
    if not isinstance(price_field, str) or not price_field:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.period_return.price_field must be a non-empty column name.", where,
        ))
        return
    period_field = pr.get("period_field")
    if not isinstance(period_field, str) or not period_field:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.period_return.period_field must be a non-empty column name.", where,
        ))
        return
    claimed_total = pr.get("total_return")
    if not isinstance(claimed_total, (int, float)) or isinstance(claimed_total, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.period_return.total_return must be a number to verify the period return.",
            where,
        ))
        return
    if not _finite_or_fatal(claimed_total, "stats.period_return.total_return", where, findings):
        return
    claimed_n = pr.get("n")
    if not isinstance(claimed_n, int) or isinstance(claimed_n, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.period_return.n must be an integer (the count of periods kept).", where,
        ))
        return
    claimed_returns = pr.get("returns")
    if not isinstance(claimed_returns, list):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.period_return.returns must be a list of per-step {period, pct_change} "
            "entries.", where,
        ))
        return

    src_id = stats.get("source_dataset_id")
    if not isinstance(src_id, str) or not src_id:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.period_return is present but stats.source_dataset_id is missing/invalid. "
            "A period_return badge must name the dataset whose shipped rows it was computed from "
            "so the gate can recompute it.",
            where,
        ))
        return
    ds = _dataset_by_id(bundle, src_id)
    if ds is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.source_dataset_id={src_id!r} does not resolve to any dataset id in this "
            "story, so stats.period_return cannot be recomputed.",
            where,
        ))
        return

    declared = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
    for col in (price_field, period_field):
        if col not in declared:
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.period_return references column {col!r}, absent from the declared "
                f"columns of dataset {src_id!r}. The period return cannot be recomputed.",
                where,
            ))
            return

    rec = _period_return_from_rows(ds.get("rows", []), price_field, period_field)
    if rec is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.period_return could not be recomputed from dataset {src_id!r}: columns "
            f"({price_field!r}, {period_field!r}) are degenerate (fewer than 2 distinct periods "
            "with a clean price, or a zero prior price — the %-change is undefined).",
            where,
        ))
        return

    if int(claimed_n) != rec["n"]:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.period_return.n={int(claimed_n)} does not equal the {rec['n']} distinct "
            f"periods recomputed from {src_id!r} for ({price_field!r}, {period_field!r}). Set n "
            "to the recomputed period count.",
            where,
        ))
        return

    if len(claimed_returns) != len(rec["returns"]):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.period_return.returns has {len(claimed_returns)} entries but the recompute "
            f"from {src_id!r} produced {len(rec['returns'])} per-step changes (one per "
            "consecutive period pair). The returns series is structurally inconsistent.",
            where,
        ))
        return

    tol_total = PERIOD_RETURN_TOLERANCE * max(1.0, abs(float(claimed_total)))
    if abs(rec["total_return"] - float(claimed_total)) > tol_total:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.period_return.total_return={float(claimed_total):.4f} does NOT match the "
            f"value recomputed from the shipped rows of {src_id!r}: actual "
            f"total_return={rec['total_return']:.4f} "
            f"(|Δ|={abs(rec['total_return'] - float(claimed_total)):.4f} > tol {tol_total:.4f}). "
            "A number you did not compute is prose.",
            where,
        ))
        return

    # Verify each per-step pct_change against the recompute (a tampered intermediate value must
    # be caught even when the total still happens to line up).
    for idx, (claimed_step, rec_step) in enumerate(zip(claimed_returns, rec["returns"])):
        if not isinstance(claimed_step, dict):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.period_return.returns[{idx}] must be a {{period, pct_change}} object.",
                where,
            ))
            return
        claimed_pct = claimed_step.get("pct_change")
        if not isinstance(claimed_pct, (int, float)) or isinstance(claimed_pct, bool):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.period_return.returns[{idx}].pct_change must be a number.", where,
            ))
            return
        if not _finite_or_fatal(
                claimed_pct, f"stats.period_return.returns[{idx}].pct_change", where, findings):
            return
        rec_pct = rec_step["pct_change"]
        tol_step = PERIOD_RETURN_TOLERANCE * max(1.0, abs(float(claimed_pct)))
        if abs(rec_pct - float(claimed_pct)) > tol_step:
            findings.append(Finding(
                "stat-verification", SEVERITY["stat-verification"],
                f"stats.period_return.returns[{idx}].pct_change={float(claimed_pct):.4f} does "
                f"NOT match the value recomputed from {src_id!r}: actual pct_change={rec_pct:.4f} "
                f"(|Δ|={abs(rec_pct - float(claimed_pct)):.4f} > tol {tol_step:.4f}). Each step "
                "is p_t / p_(t-1) - 1 over the shipped price column.",
                where,
            ))
            return
    # else (total return and every per-step change within tolerance): verified clean — silence.


def _verify_historical_percentile(bundle, stats, where, findings):
    """Recompute & certify a DESCRIPTIVE historical-percentile badge from the shipped rows.
    Resolves source_dataset_id, confirms the move_field is a declared column, then verifies BOTH
    halves of the badge against the data via the shared core
    catalog.derive.historical_percentile_from_rows:

      (a) observed: the core, called with observed=None, RE-DERIVES the data's own observed — the
          latest (last clean numeric, input order = most-recent-last) move_field value of the
          shipped rows. The badge's CLAIMED observed must match that re-derived latest value
          (scale-relative tolerance, since observed is a raw move value of arbitrary scale — a
          price, a yield, a return). A tampered "today's reading" — claiming observed=5.0 when the
          data's latest is 10.0 — is now caught here even when the claimed rank is self-consistent.
      (b) percentile_rank + n: the rank of the CLAIMED observed within the historical distribution
          and the clean count, recomputed and compared as before.

    A real mismatch on observed or percentile_rank is fatal stat-verification; a structural problem
    (bad shape, missing column, core returns None, an n disagreement) is fatal stat-linkage. Reuses
    the SAME core that produced the badge, so a clean badge matches by construction. Descriptive
    throughout — it certifies where an observed value sits within a historical distribution, never a
    claim about why."""
    hp = stats.get("historical_percentile")
    if not isinstance(hp, dict):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.relationship=='historical_percentile' but stats.historical_percentile is "
            "missing/invalid. A historical_percentile badge must carry a 'historical_percentile' "
            "object (move_field + observed + percentile_rank + n) so the gate can recompute it "
            "from the shipped rows.",
            where,
        ))
        return
    if _historical_percentile_from_rows is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.historical_percentile is present but the shared historical-percentile core "
            "(catalog.derive.historical_percentile_from_rows) could not be imported, so it cannot "
            "be recomputed and certified.",
            where,
        ))
        return

    move_field = hp.get("move_field")
    if not isinstance(move_field, str) or not move_field:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.historical_percentile.move_field must be a non-empty column name.", where,
        ))
        return
    claimed_observed = hp.get("observed")
    if not isinstance(claimed_observed, (int, float)) or isinstance(claimed_observed, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.historical_percentile.observed must be a number (the value being ranked).",
            where,
        ))
        return
    if not _finite_or_fatal(claimed_observed, "stats.historical_percentile.observed", where, findings):
        return
    claimed_rank = hp.get("percentile_rank")
    if not isinstance(claimed_rank, (int, float)) or isinstance(claimed_rank, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.historical_percentile.percentile_rank must be a number to verify the rank.",
            where,
        ))
        return
    if not _finite_or_fatal(claimed_rank, "stats.historical_percentile.percentile_rank",
                            where, findings):
        return
    if not (0.0 <= float(claimed_rank) <= 1.0):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.historical_percentile.percentile_rank={float(claimed_rank)} is out of the "
            "[0, 1] range a percentile rank must occupy.",
            where,
        ))
        return
    claimed_n = hp.get("n")
    if not isinstance(claimed_n, int) or isinstance(claimed_n, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.historical_percentile.n must be an integer (the clean count of historical "
            "values).", where,
        ))
        return

    src_id = stats.get("source_dataset_id")
    if not isinstance(src_id, str) or not src_id:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.historical_percentile is present but stats.source_dataset_id is missing/"
            "invalid. A historical_percentile badge must name the dataset whose shipped rows it "
            "was computed from so the gate can recompute it.",
            where,
        ))
        return
    ds = _dataset_by_id(bundle, src_id)
    if ds is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.source_dataset_id={src_id!r} does not resolve to any dataset id in this "
            "story, so stats.historical_percentile cannot be recomputed.",
            where,
        ))
        return

    declared = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
    if move_field not in declared:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.historical_percentile references column {move_field!r}, absent from the "
            f"declared columns of dataset {src_id!r}. The percentile rank cannot be recomputed.",
            where,
        ))
        return

    # VERIFY observed AGAINST THE DATA, not just the rank of whatever observed the badge supplies.
    # The contract (catalog.derive.historical_percentile_from_rows + the builder) lets observed be
    # EITHER the data's latest row (observed=None default — the "today's reading") OR an explicit
    # value the badge ranks. Both legitimate forms share one invariant: the value being ranked is a
    # REAL point of the shipped distribution, never an invented number. So the gate requires the
    # claimed observed to MATCH one of two data-derived anchors:
    #   (1) the data's own latest value (the most-recent / last clean numeric move_field value), or
    #   (2) some clean value actually present in the move_field column.
    # This catches a fabricated "today's reading" (e.g. claimed 5.0 when the data's latest is 10.0
    # and 5.0 is nowhere in the column) — exactly audit #3's gap — while preserving the designed
    # explicit-observed feature (ranking a real historical point that is not the latest row). A
    # value that is neither the latest nor any column value is prose.
    # _coerce_number here is byte-identical to catalog.derive._coerce_number (documented invariant),
    # so this clean-value set is EXACTLY the distribution the core ranks against.
    move_vals = [
        c for c in (_coerce_number(r.get(move_field)) for r in ds.get("rows", []))
        if c is not None
    ]
    if len(move_vals) < 2:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.historical_percentile could not be recomputed from dataset {src_id!r}: column "
            f"{move_field!r} is degenerate (fewer than 2 clean numeric values — a percentile needs "
            "a distribution).",
            where,
        ))
        return

    data_latest = move_vals[-1]  # most-recent-last input order, same recency the core uses
    claimed_obs = float(claimed_observed)
    # observed is a raw move value of arbitrary scale (a price, a yield, a return), so use a
    # scale-relative band (the period_return value-check style) — an absolute 0.01 would be
    # meaningless on a $400 price. The builder persists the value verbatim, so a clean badge
    # matches FAR tighter; only a genuine fabrication clears the band against EVERY data anchor.
    def _matches(target):
        return abs(target - claimed_obs) <= HISTORICAL_PERCENTILE_TOLERANCE * max(1.0, abs(target))

    if not (_matches(data_latest) or any(_matches(v) for v in move_vals)):
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.historical_percentile.observed={claimed_obs:.4f} is not a value found in the "
            f"shipped {move_field!r} column of {src_id!r} (latest reading is {data_latest:.4f}; "
            f"range [{min(move_vals):.4f}, {max(move_vals):.4f}]). The observed value must be the "
            "data's own latest reading or a real historical point of the distribution — a "
            "'today's reading' you did not take from the rows is prose.",
            where,
        ))
        return

    rec = _historical_percentile_from_rows(
        ds.get("rows", []), move_field, observed=float(claimed_observed)
    )
    if rec is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.historical_percentile could not be recomputed from dataset {src_id!r}: column "
            f"{move_field!r} is degenerate (fewer than 2 clean numeric values — a percentile needs "
            "a distribution).",
            where,
        ))
        return

    if int(claimed_n) != rec["n"]:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.historical_percentile.n={int(claimed_n)} does not equal the {rec['n']} clean "
            f"values recomputed from {src_id!r} for {move_field!r}. Set n to the recomputed count.",
            where,
        ))
        return

    if abs(rec["percentile_rank"] - float(claimed_rank)) > HISTORICAL_PERCENTILE_TOLERANCE:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.historical_percentile.percentile_rank={float(claimed_rank):.4f} does NOT match "
            f"the value recomputed from the shipped rows of {src_id!r}: actual "
            f"percentile_rank={rec['percentile_rank']:.4f} "
            f"(|Δ|={abs(rec['percentile_rank'] - float(claimed_rank)):.4f} > tol "
            f"{HISTORICAL_PERCENTILE_TOLERANCE:.4f}) for observed={float(claimed_observed):.4f}. "
            "A number you did not compute is prose.",
            where,
        ))
        return
    # else (percentile rank within tolerance and n consistent): verified clean — silence.


def _verify_categorical_decomposition(bundle, stats, where, findings):
    """Recompute & certify a DESCRIPTIVE between-group variance decomposition (eta^2) badge from
    the shipped rows. Resolves source_dataset_id, confirms the outcome + group columns are
    declared, rebuilds the clean rows (outcome coerced to a number; group kept RAW, present and
    non-blank — the drop-missing discipline eta_squared_from_rows uses), enforces n-consistency,
    and recomputes — via the shared core catalog.derive.eta_squared_from_rows — eta_squared and
    the group count k. A real mismatch (> MODEL_TOLERANCE on the unitless eta^2) is fatal
    stat-verification; a structural problem (bad shape, missing column, degenerate decomposition)
    is fatal stat-linkage. Reuses the SAME core that produced the badge, so a clean badge matches
    by construction.

    NOTE there is deliberately NO 'degenerate' guard on a SMALL eta^2: unlike a near-zero
    correlation-decomposition (nothing to decompose), a small share of variance accounted for is
    itself an honest descriptive finding ('the grouping accounts for only 6% of the spread'). The
    only structural failure is a decomposition that cannot be formed at all (< 2 groups, a
    constant outcome, or < 2 rows — the core returns None). Descriptive throughout — it certifies
    a variance-accounted-for fact, never that the grouping causes the outcome."""
    cd = stats.get("categorical_decomposition")
    if not isinstance(cd, dict):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.relationship=='categorical_decomposition' but "
            "stats.categorical_decomposition is missing/invalid. A categorical-decomposition "
            "badge must carry a 'categorical_decomposition' object (outcome + group + "
            "eta_squared + k + n) so the gate can recompute it from the shipped rows.",
            where,
        ))
        return
    if _eta_squared_from_rows is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.categorical_decomposition is present but the shared core "
            "(catalog.derive.eta_squared_from_rows) could not be imported, so it cannot be "
            "recomputed and certified.",
            where,
        ))
        return

    outcome = cd.get("outcome")
    group = cd.get("group")
    if not isinstance(outcome, str) or not outcome:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.categorical_decomposition.outcome must be a non-empty column name.", where,
        ))
        return
    if not isinstance(group, str) or not group:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.categorical_decomposition.group must be a non-empty column name (the "
            "categorical grouping column).",
            where,
        ))
        return
    if outcome == group:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.categorical_decomposition names the same column as both outcome and group; "
            "they must be distinct columns.",
            where,
        ))
        return

    claimed_eta = cd.get("eta_squared")
    if not isinstance(claimed_eta, (int, float)) or isinstance(claimed_eta, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.categorical_decomposition.eta_squared must be a number to verify the "
            "decomposition.",
            where,
        ))
        return
    if not _finite_or_fatal(claimed_eta, "stats.categorical_decomposition.eta_squared",
                            where, findings):
        return
    claimed_k = cd.get("k")
    if not isinstance(claimed_k, int) or isinstance(claimed_k, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.categorical_decomposition.k must be an integer (the number of groups).",
            where,
        ))
        return
    claimed_n = cd.get("n")
    if not isinstance(claimed_n, int) or isinstance(claimed_n, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.categorical_decomposition.n must be an integer (the clean row count).", where,
        ))
        return

    src_id = stats.get("source_dataset_id")
    if not isinstance(src_id, str) or not src_id:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.categorical_decomposition is present but stats.source_dataset_id is "
            "missing/invalid. A categorical-decomposition badge must name the dataset whose "
            "shipped rows it was computed from so the gate can recompute it.",
            where,
        ))
        return
    ds = _dataset_by_id(bundle, src_id)
    if ds is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.source_dataset_id={src_id!r} does not resolve to any dataset id in this "
            "story, so stats.categorical_decomposition cannot be recomputed.",
            where,
        ))
        return

    declared = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
    missing = [c for c in (outcome, group) if c not in declared]
    if missing:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.categorical_decomposition names column(s) {missing!r} absent from the "
            f"declared columns of dataset {src_id!r}. The decomposition cannot be recomputed.",
            where,
        ))
        return

    # Build clean rows the SAME way eta_squared_from_rows does: outcome must coerce to a number;
    # the group must be present and non-blank, kept RAW (categorical — never float-coerced).
    clean_rows = []
    bad = 0
    for row in ds.get("rows", []):
        if not isinstance(row, dict):
            continue
        y = _coerce_number(row.get(outcome))
        g = row.get(group)
        if y is None or g is None or (isinstance(g, str) and not g.strip()):
            bad += 1
            continue
        clean_rows.append({outcome: y, group: g})

    if len(clean_rows) < 2:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.categorical_decomposition cannot be recomputed: dataset {src_id!r} yields "
            f"only {len(clean_rows)} clean row(s) over columns {[outcome, group]!r} (need >= 2; "
            f"{bad} row(s) dropped for a missing/non-numeric outcome or a missing group).",
            where,
        ))
        return

    if int(claimed_n) != len(clean_rows):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.categorical_decomposition.n={int(claimed_n)} does not equal the "
            f"{len(clean_rows)} clean rows in {src_id!r} over columns {[outcome, group]!r}. Set "
            "n to the recomputed clean count.",
            where,
        ))
        return

    try:
        rec = _eta_squared_from_rows(clean_rows, outcome, group)
    except Exception as e:  # pragma: no cover - core is defensive; never crash the gate
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.categorical_decomposition could not be recomputed from dataset {src_id!r}: "
            f"the shared core raised {type(e).__name__}: {e}.",
            where,
        ))
        return
    if not isinstance(rec, dict) or rec.get("eta_squared") is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.categorical_decomposition could not be recomputed from dataset {src_id!r}: "
            "the decomposition is degenerate — fewer than 2 distinct groups, a constant outcome "
            "(no variance to apportion), or fewer than 2 rows.",
            where,
        ))
        return

    if int(claimed_k) != rec["k"]:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.categorical_decomposition.k={int(claimed_k)} does NOT match the "
            f"{rec['k']} distinct group(s) recomputed from column {group!r} of the shipped rows "
            f"of {src_id!r}. Set k to the recomputed group count.",
            where,
        ))

    if abs(rec["eta_squared"] - float(claimed_eta)) > MODEL_TOLERANCE:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.categorical_decomposition.eta_squared={float(claimed_eta):.4f} does NOT match "
            f"the value recomputed from the shipped rows of {src_id!r}: actual "
            f"eta^2={rec['eta_squared']:.4f} (|Δ|={abs(rec['eta_squared'] - float(claimed_eta)):.4f}"
            f" > tol {MODEL_TOLERANCE}). eta^2 is between-group SS / total SS of the shipped "
            "outcome grouped by the shipped group column — a number you did not compute is prose.",
            where,
        ))
    # else (eta^2 and k within tolerance): verified clean — silence == pass.


def _verify_heuristic(bundle, stats, claimed_r, claimed_n, where, findings):
    """Legacy fallback for bundles WITHOUT explicit linkage: infer the derived
    dataset by a unique row-count match and recompute. Unverifiable outcomes are
    now FATAL (escalated from warn) so an unrecomputable claim never passes."""
    sev = SEVERITY["stat-unverifiable"]

    if not isinstance(claimed_n, (int, float)) or isinstance(claimed_n, bool):
        findings.append(Finding(
            "stat-unverifiable", sev,
            f"stats.pearson_r={claimed_r} claimed without stats.source_dataset_id/"
            "value_columns AND without stats.n, so it cannot be lined up with any "
            "dataset to recompute. Add explicit linkage (source_dataset_id + "
            "value_columns) so the gate can verify the number.",
            where,
        ))
        return

    matched = _find_matching_derived(bundle, int(claimed_n))
    if matched is None:
        findings.append(Finding(
            "stat-unverifiable", sev,
            f"stats.pearson_r={claimed_r} (n={int(claimed_n)}) is not verifiable: no single "
            "derived dataset has exactly that many rows, and no explicit "
            "source_dataset_id/value_columns were given. Add explicit linkage to make r "
            "checkable.",
            where,
        ))
        return

    numeric_cols = _numeric_value_columns(matched)
    if len(numeric_cols) != 2:
        findings.append(Finding(
            "stat-unverifiable", sev,
            f"stats.pearson_r={claimed_r} could not be recomputed: derived dataset "
            f"{matched.get('id')!r} does not have exactly two clearly-numeric value "
            f"columns (found {numeric_cols!r}). Add stats.value_columns to disambiguate.",
            where,
        ))
        return

    xs = _column_series(matched, numeric_cols[0])
    ys = _column_series(matched, numeric_cols[1])
    if len(xs) != len(ys) or len(xs) != int(claimed_n):
        findings.append(Finding(
            "stat-unverifiable", sev,
            f"stats.pearson_r={claimed_r} could not be recomputed: numeric columns "
            f"{numeric_cols!r} in {matched.get('id')!r} yielded unequal/short series "
            f"(len {len(xs)},{len(ys)} vs n={int(claimed_n)}).",
            where,
        ))
        return

    actual_r = _pearson(xs, ys)
    if actual_r is None:
        findings.append(Finding(
            "stat-unverifiable", sev,
            f"stats.pearson_r={claimed_r} could not be recomputed (a column is constant "
            f"or n<3 in derived dataset {matched.get('id')!r}).",
            where,
        ))
        return

    delta = abs(actual_r - claimed_r)
    if delta > PEARSON_TOLERANCE:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.pearson_r={claimed_r:+.4f} does NOT match the value recomputed from "
            f"the shipped rows of derived dataset {matched.get('id')!r} "
            f"({numeric_cols[0]} vs {numeric_cols[1]}): actual r={actual_r:+.4f} "
            f"(|Δ|={delta:.4f} > tol {PEARSON_TOLERANCE}). A number you did not compute "
            "is prose — fix stats.pearson_r to the true value or fix the rows.",
            where,
        ))
    # else: verified clean — no finding (silence == pass).


def _ci_statistic_for_badge(bundle, stats):
    """Resolve, from a stats badge, the (rows, statistic, headline) triple a stats.ci certifies.

    Determines which certified statistic the badge carries (the SAME relationship/badge dispatch
    the per-check verifiers use), resolves the badge's source dataset, and builds a `statistic`
    callable `rows -> scalar | None` that recomputes the HEADLINE scalar of that statistic over an
    arbitrary row list — EXACTLY what catalog.derive.bootstrap_ci resamples. This is the one place
    the badge -> statistic mapping lives, so the CI recompute reuses each relationship's existing
    core (no math is rewritten here):

        correlation (pearson_r)        -> Pearson r over the two value_columns
        regression (model)             -> r2 (within_regress_from_rows when model.within, else
                                          regress_from_rows), using the badge's predictor specs
        decomposition                  -> the focal's adjusted_r (decompose_association_from_rows)
        concentration                  -> gini (gini_from_rows)
        categorical_decomposition      -> eta^2 (eta_squared_from_rows)
        period_return                  -> total_return (period_return_from_rows)
        historical_percentile          -> percentile_rank of the badge's observed
                                          (historical_percentile_from_rows)

    Returns (rows, statistic, headline_label) on success, or (None, None, reason) when the badge
    carries no recomputable statistic to attach a CI to (a forged/orphan CI — the caller turns the
    reason into a fatal finding). `rows` is the source dataset's raw shipped rows; each core applies
    its own drop-missing discipline, so the callable can be handed any resample verbatim."""
    rel = stats.get("relationship")
    src_id = stats.get("source_dataset_id")
    ds = _dataset_by_id(bundle, src_id) if isinstance(src_id, str) and src_id else None

    # --- correlation: Pearson r over the two named value_columns. ---
    if isinstance(stats.get("pearson_r"), (int, float)) and not isinstance(stats.get("pearson_r"), bool):
        cols = stats.get("value_columns")
        if ds is None or not isinstance(cols, list) or len(cols) != 2:
            return None, None, "the correlation badge has no resolvable source_dataset_id + value_columns"
        col_a, col_b = cols[0], cols[1]

        def _stat(rows, _a=col_a, _b=col_b):
            xs, ys = [], []
            for r in rows:
                if not isinstance(r, dict):
                    continue
                a = _coerce_number(r.get(_a))
                b = _coerce_number(r.get(_b))
                if a is None or b is None:
                    continue
                xs.append(a)
                ys.append(b)
            return _pearson(xs, ys)
        return ds["rows"], _stat, f"pearson_r ({col_a} vs {col_b})"

    # --- regression: r2 via the shared OLS core (within when model.within). ---
    if isinstance(stats.get("model"), dict) or rel == "regression":
        model = stats.get("model")
        if not isinstance(model, dict) or ds is None or _regress_from_rows is None:
            return None, None, "the regression badge has no resolvable model + source dataset"
        outcome = model.get("outcome")
        preds = model.get("predictors")
        if not isinstance(outcome, str) or not isinstance(preds, list) or not preds:
            return None, None, "the regression badge model is missing outcome/predictors"
        specs = []
        for p in preds:
            if not isinstance(p, dict) or not isinstance(p.get("name"), str) \
                    or p.get("transform") not in ("raw", "log"):
                return None, None, "the regression badge has an invalid predictor spec"
            specs.append((p["name"], p["transform"]))
        within = model.get("within") is True
        entity_field = None
        if within:
            if _within_regress_from_rows is None:
                return None, None, "the within-entity core is unavailable to recompute the CI"
            declared = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
            cands = [k for k in ("iso3", "fips", "m49") if k in declared]
            if len(cands) != 1:
                return None, None, "the within regression badge has no unambiguous entity key"
            entity_field = cands[0]

        def _stat(rows, _o=outcome, _s=specs, _w=within, _e=entity_field):
            try:
                if _w:
                    rec = _within_regress_from_rows(rows, _e, _o, _s)
                else:
                    rec = _regress_from_rows(rows, _o, _s)
            except Exception:  # pragma: no cover - cores are defensive
                return None
            if not isinstance(rec, dict):
                return None
            return rec.get("r2")
        return ds["rows"], _stat, "model.r2"

    # --- decomposition: the focal's adjusted_r via the shared decomposition core. ---
    if isinstance(stats.get("decomposition"), dict) or rel == "decomposition":
        dec = stats.get("decomposition")
        if not isinstance(dec, dict) or ds is None or _decompose_from_rows is None:
            return None, None, "the decomposition badge has no resolvable object + source dataset"
        outcome = dec.get("outcome")
        focal = dec.get("focal")
        adjustors = dec.get("adjustors")
        if not isinstance(outcome, str) or not isinstance(focal, dict) \
                or focal.get("transform") not in ("raw", "log") \
                or not isinstance(focal.get("name"), str) or not isinstance(adjustors, list):
            return None, None, "the decomposition badge is malformed"
        focal_spec = (focal["name"], focal["transform"])
        adj_specs = []
        for a in adjustors:
            if not isinstance(a, dict) or not isinstance(a.get("name"), str) \
                    or a.get("transform") not in ("raw", "log"):
                return None, None, "the decomposition badge has an invalid adjustor spec"
            adj_specs.append((a["name"], a["transform"]))

        def _stat(rows, _o=outcome, _f=focal_spec, _a=adj_specs):
            try:
                rec = _decompose_from_rows(rows, _o, _f, _a)
            except Exception:  # pragma: no cover - core is defensive
                return None
            return rec.get("adjusted_r") if isinstance(rec, dict) else None
        return ds["rows"], _stat, "decomposition.adjusted_r"

    # --- concentration: gini via the shared concentration core. ---
    if isinstance(stats.get("concentration"), dict) or rel == "concentration":
        conc = stats.get("concentration")
        if not isinstance(conc, dict) or ds is None or _gini_from_rows is None:
            return None, None, "the concentration badge has no resolvable object + source dataset"
        value_column = conc.get("value_column")
        if not isinstance(value_column, str) or not value_column:
            return None, None, "the concentration badge has no value_column"

        def _stat(rows, _v=value_column):
            return _gini_from_rows(rows, _v)
        return ds["rows"], _stat, f"concentration.gini ({value_column})"

    # --- categorical_decomposition: eta^2 via the shared eta-squared core. ---
    if isinstance(stats.get("categorical_decomposition"), dict) or rel == "categorical_decomposition":
        cd = stats.get("categorical_decomposition")
        if not isinstance(cd, dict) or ds is None or _eta_squared_from_rows is None:
            return None, None, "the categorical-decomposition badge has no resolvable object + source dataset"
        outcome = cd.get("outcome")
        group = cd.get("group")
        if not isinstance(outcome, str) or not outcome or not isinstance(group, str) or not group:
            return None, None, "the categorical-decomposition badge is missing outcome/group"

        def _stat(rows, _o=outcome, _g=group):
            rec = _eta_squared_from_rows(rows, _o, _g)
            return rec.get("eta_squared") if isinstance(rec, dict) else None
        return ds["rows"], _stat, f"categorical_decomposition.eta_squared ({outcome}~{group})"

    # --- period_return: total_return via the shared period-return core. ---
    if isinstance(stats.get("period_return"), dict) or rel == "period_return":
        pr = stats.get("period_return")
        if not isinstance(pr, dict) or ds is None or _period_return_from_rows is None:
            return None, None, "the period-return badge has no resolvable object + source dataset"
        price_field = pr.get("price_field")
        period_field = pr.get("period_field")
        if not isinstance(price_field, str) or not price_field \
                or not isinstance(period_field, str) or not period_field:
            return None, None, "the period-return badge is missing price_field/period_field"

        def _stat(rows, _p=price_field, _pe=period_field):
            rec = _period_return_from_rows(rows, _p, _pe)
            return rec.get("total_return") if isinstance(rec, dict) else None
        return ds["rows"], _stat, f"period_return.total_return ({price_field})"

    # --- historical_percentile: percentile_rank of the badge's observed. ---
    if isinstance(stats.get("historical_percentile"), dict) or rel == "historical_percentile":
        hp = stats.get("historical_percentile")
        if not isinstance(hp, dict) or ds is None or _historical_percentile_from_rows is None:
            return None, None, "the historical-percentile badge has no resolvable object + source dataset"
        move_field = hp.get("move_field")
        observed = hp.get("observed")
        if not isinstance(move_field, str) or not move_field \
                or not isinstance(observed, (int, float)) or isinstance(observed, bool):
            return None, None, "the historical-percentile badge is missing move_field/observed"

        def _stat(rows, _m=move_field, _obs=float(observed)):
            rec = _historical_percentile_from_rows(rows, _m, observed=_obs)
            return rec.get("percentile_rank") if isinstance(rec, dict) else None
        return ds["rows"], _stat, f"historical_percentile.percentile_rank ({move_field})"

    return None, None, "the badge carries no certified statistic a CI can attach to"


def _verify_ci(bundle, stats, where, findings):
    """Recompute & certify a stats.ci badge: a DETERMINISTIC percentile-bootstrap confidence interval
    around the HEADLINE scalar of whatever certified statistic this visual carries.

    Resolves the statistic via _ci_statistic_for_badge (the badge->statistic dispatch, reusing each
    relationship's existing recompute core), then recomputes the interval with the SAME core
    catalog.derive.bootstrap_ci at the badge's OWN level/iterations. Because the bootstrap is
    deterministic (seeded by a SHA-256 of the shipped rows + knobs), a clean badge matches the
    recomputed point/low/high to full float precision; a real mismatch (> CI_TOLERANCE) is a fatal
    stat-verification finding (a forged CI is indistinguishable from a fabricated stat). A CI present
    on a badge with no recomputable statistic, or that the core cannot reproduce, is a fatal
    stat-linkage finding (an unverifiable interval is treated like a fabricated one)."""
    ci = stats.get("ci")
    if not isinstance(ci, dict):
        return  # defensive — caller only dispatches on an isinstance(dict) ci.

    if _bootstrap_ci is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.ci is present but the shared bootstrap core (catalog.derive.bootstrap_ci) "
            "could not be imported, so the interval cannot be recomputed and certified.",
            where,
        ))
        return

    # The claimed interval + its knobs (point/low/high/level/iterations are schema-required).
    claimed_point = ci.get("point")
    claimed_low = ci.get("low")
    claimed_high = ci.get("high")
    level = ci.get("level")
    iterations = ci.get("iterations")
    for key, val in (("point", claimed_point), ("low", claimed_low), ("high", claimed_high),
                     ("level", level)):
        if not isinstance(val, (int, float)) or isinstance(val, bool):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.ci.{key} must be a number to verify the bootstrap interval.", where,
            ))
            return
    if not isinstance(iterations, int) or isinstance(iterations, bool) or iterations < 1:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.ci.iterations must be a positive integer (the bootstrap is recomputed with "
            "exactly this many resamples — it is folded into the deterministic seed).", where,
        ))
        return
    if not (0.0 < float(level) < 1.0):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.ci.level={float(level)} must be in (0, 1) to recompute the interval.", where,
        ))
        return

    # Resolve which certified statistic the CI is for, and the callable that recomputes its headline.
    rows, statistic, headline = _ci_statistic_for_badge(bundle, stats)
    if statistic is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.ci is present but {headline}. A confidence interval must attach to a certified "
            "statistic the gate can recompute (a CI you cannot reproduce is indistinguishable from "
            "a fabricated one) — drop stats.ci or fix the badge it certifies.",
            where,
        ))
        return

    # Recompute the interval with the SAME deterministic core at the badge's OWN level/iterations.
    try:
        rec = _bootstrap_ci(rows, statistic, level=float(level), iterations=int(iterations))
    except Exception as e:  # pragma: no cover - core is defensive; never crash the gate
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.ci ({headline}) could not be recomputed: the shared bootstrap core raised "
            f"{type(e).__name__}: {e}.",
            where,
        ))
        return
    if not isinstance(rec, dict):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.ci ({headline}) could not be recomputed from the shipped rows: the statistic "
            "is undefined on the full sample or degenerates on too many resamples for a stable "
            "interval. A CI the gate cannot reproduce is treated like a fabricated one.",
            where,
        ))
        return

    for key, claimed, actual in (("point", float(claimed_point), rec["point"]),
                                 ("low", float(claimed_low), rec["low"]),
                                 ("high", float(claimed_high), rec["high"])):
        if _finite_or_fatal(claimed, f"stats.ci.{key}", where, findings) and \
                abs(actual - claimed) > CI_TOLERANCE:
            findings.append(Finding(
                "stat-verification", SEVERITY["stat-verification"],
                f"stats.ci.{key}={claimed:+.6f} does NOT match the value recomputed by the "
                f"deterministic bootstrap over the shipped rows ({headline}): actual "
                f"{key}={actual:+.6f} (|Δ|={abs(actual - claimed):.6g} > tol {CI_TOLERANCE:g}). "
                "The bootstrap is deterministic, so a clean interval matches to float precision — "
                "a number you did not compute is prose. Fix stats.ci or the rows.",
                where,
            ))
    # else (point/low/high all within tolerance): verified clean — silence == pass.


def _robustness_entity_key_for_badge(bundle, stats):
    """Resolve the leave-out ENTITY-KEY callable for a robustness recompute, or None for per-row.

    Within/panel regression badges leave out a whole ENTITY at a time (dropping one of an entity's
    many rows is not the meaningful unit), so the builder stamps a per-ENTITY jackknife. To reproduce
    it, the gate must drop by the SAME entity. This reuses the EXACT entity-key resolution
    _ci_statistic_for_badge uses for the within branch — the lone declared panel key (iso3/fips/m49)
    — so robustness's leave-out units match what the builder used. Every other badge type (and any
    pooled regression) uses per-row leave-out, so this returns None there."""
    model = stats.get("model")
    is_regression = isinstance(model, dict) or stats.get("relationship") == "regression"
    if not (is_regression and isinstance(model, dict) and model.get("within") is True):
        return None  # not a within/panel badge -> per-row leave-out (entity_key=None).
    src_id = stats.get("source_dataset_id")
    ds = _dataset_by_id(bundle, src_id) if isinstance(src_id, str) and src_id else None
    if ds is None:
        return None
    declared = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
    cands = [k for k in ("iso3", "fips", "m49") if k in declared]
    if len(cands) != 1:
        # Ambiguous/absent key -> _ci_statistic_for_badge already refuses to build a statistic,
        # so _verify_robustness will fail at the linkage stage; per-row here is a harmless fallback.
        return None
    field = cands[0]
    return lambda row: row.get(field) if isinstance(row, dict) else None


def _verify_robustness(bundle, stats, where, findings):
    """Recompute & certify a stats.robustness badge: a DETERMINISTIC leave-one-out (jackknife)
    influence summary for the HEADLINE scalar of whatever certified statistic this visual carries.

    Resolves the statistic via _ci_statistic_for_badge (the SAME badge->statistic dispatch Check 1h
    uses, reusing each relationship's recompute core), resolves the leave-out entity key the same way
    the within verifier does (per-entity for within/panel badges, per-row otherwise), then recomputes
    the summary with catalog.derive.leave_one_out_influence. The jackknife is EXHAUSTIVE and
    order-independent (no RNG), so a clean badge matches every NUMERIC field to full float precision
    (> ROBUSTNESS_TOLERANCE is fatal) and every BOOLEAN/INT field exactly; a real mismatch is a fatal
    stat-verification finding (a forged summary is indistinguishable from a fabricated stat). A
    robustness summary present on a badge with no recomputable statistic, or that the core cannot
    reproduce, is a fatal stat-linkage finding (an unverifiable summary is treated like a fabricated
    one).

    When the badge also carries a `loo_values` VECTOR (the per-dropped-unit jackknife, the interactive
    payload behind the summary), the gate recomputes the full vector with
    catalog.derive.leave_one_out_table over the SAME rows + statistic + leave-out grain and certifies
    it ELEMENT-WISE: finite entries to float precision and None entries exactly (a malformed vector, or
    one the core cannot reproduce, is fatal stat-linkage; a wrong length or any element mismatch is
    fatal stat-verification). This guarantees a shipped interactive vector is exactly as trustworthy as
    the published summary."""
    rob = stats.get("robustness")
    if not isinstance(rob, dict):
        return  # defensive — caller only dispatches on an isinstance(dict) robustness.

    if _leave_one_out_influence is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.robustness is present but the shared jackknife core "
            "(catalog.derive.leave_one_out_influence) could not be imported, so the summary cannot "
            "be recomputed and certified.",
            where,
        ))
        return

    # Resolve which certified statistic the summary is for, and the callable that recomputes its
    # headline — the SAME dispatch stats.ci uses.
    rows, statistic, headline = _ci_statistic_for_badge(bundle, stats)
    if statistic is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.robustness is present but {headline}. A leave-one-out summary must attach to a "
            "certified statistic the gate can recompute (a summary you cannot reproduce is "
            "indistinguishable from a fabricated one) — drop stats.robustness or fix the badge it "
            "certifies.",
            where,
        ))
        return

    entity_key = _robustness_entity_key_for_badge(bundle, stats)

    # Recompute the summary with the SAME deterministic core (per-entity if a within badge).
    try:
        rec = _leave_one_out_influence(rows, statistic, entity_key=entity_key)
    except Exception as e:  # pragma: no cover - core is defensive; never crash the gate
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.robustness ({headline}) could not be recomputed: the shared jackknife core "
            f"raised {type(e).__name__}: {e}.",
            where,
        ))
        return
    if not isinstance(rec, dict):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.robustness ({headline}) could not be recomputed from the shipped rows: the "
            "statistic is undefined on the full sample or degenerates on too few leave-outs for a "
            "summary. A robustness record the gate cannot reproduce is treated like a fabricated one.",
            where,
        ))
        return

    # Numeric fields: match to float precision (the jackknife is exhaustive & deterministic).
    for key in ("point", "max_abs_shift", "loo_min", "loo_max"):
        claimed = rob.get(key)
        if not isinstance(claimed, (int, float)) or isinstance(claimed, bool):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.robustness.{key} must be a number to verify the leave-one-out summary.",
                where,
            ))
            return
        if not _finite_or_fatal(claimed, f"stats.robustness.{key}", where, findings):
            return
        actual = rec[key]
        if abs(float(actual) - float(claimed)) > ROBUSTNESS_TOLERANCE:
            findings.append(Finding(
                "stat-verification", SEVERITY["stat-verification"],
                f"stats.robustness.{key}={float(claimed):+.6f} does NOT match the value recomputed by "
                f"the deterministic leave-one-out jackknife over the shipped rows ({headline}): actual "
                f"{key}={float(actual):+.6f} (|Δ|={abs(float(actual) - float(claimed)):.6g} > tol "
                f"{ROBUSTNESS_TOLERANCE:g}). The jackknife is exhaustive and deterministic, so a clean "
                "summary matches to float precision — a number you did not compute is prose. Fix "
                "stats.robustness or the rows.",
                where,
            ))

    # Boolean / integer / index fields: must match EXACTLY (no tolerance band).
    for key in ("sign_stable", "sign_meaningful", "n", "most_influential_index"):
        if key not in rob:
            continue  # required-by-schema; skip here so a malformed bundle fails at validation.
        claimed = rob.get(key)
        actual = rec.get(key)
        if claimed != actual:
            findings.append(Finding(
                "stat-verification", SEVERITY["stat-verification"],
                f"stats.robustness.{key}={claimed!r} does NOT match the value recomputed by the "
                f"deterministic leave-one-out jackknife over the shipped rows ({headline}): actual "
                f"{key}={actual!r}. The jackknife is exhaustive and deterministic, so a clean summary "
                "matches exactly — a value you did not compute is prose. Fix stats.robustness or the "
                "rows.",
                where,
            ))

    # loo_values VECTOR: the per-dropped-unit jackknife behind the summary (the interactive payload).
    # When present it must recompute element-wise off the SAME rows/statistic/leave-out grain — a
    # shipped vector the gate cannot reproduce is indistinguishable from a fabricated one.
    if "loo_values" in rob:
        claimed_vec = rob["loo_values"]
        # Shape/type: must be a list of (None | real number).
        if not isinstance(claimed_vec, list) or any(
            not (x is None or (isinstance(x, (int, float)) and not isinstance(x, bool)))
            for x in claimed_vec
        ):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                "stats.robustness.loo_values must be a list of numbers (or None) to verify the "
                "leave-one-out vector; a malformed vector cannot be certified.",
                where,
            ))
            return
        if _leave_one_out_table is None:
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                "stats.robustness.loo_values is present but the shared jackknife-vector core "
                "(catalog.derive.leave_one_out_table) could not be imported, so the vector cannot be "
                "recomputed and certified.",
                where,
            ))
            return
        try:
            rec_tbl = _leave_one_out_table(rows, statistic, entity_key=entity_key)
        except Exception as e:  # pragma: no cover - core is defensive; never crash the gate
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.robustness.loo_values ({headline}) could not be recomputed: the shared "
                f"jackknife-vector core raised {type(e).__name__}: {e}.",
                where,
            ))
            return
        if not isinstance(rec_tbl, dict):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"stats.robustness.loo_values ({headline}) could not be recomputed from the shipped "
                "rows: the jackknife vector is undefined on this sample. A vector the gate cannot "
                "reproduce is treated like a fabricated one.",
                where,
            ))
            return
        rec_vec = rec_tbl["loo_values"]
        if len(claimed_vec) != len(rec_vec):
            findings.append(Finding(
                "stat-verification", SEVERITY["stat-verification"],
                f"stats.robustness.loo_values has length {len(claimed_vec)} but the deterministic "
                f"leave-one-out jackknife over the shipped rows ({headline}) produces {len(rec_vec)} "
                "values. A vector of the wrong length cannot be the certified jackknife — fix "
                "stats.robustness or the rows.",
                where,
            ))
            return
        for i, (claimed, actual) in enumerate(zip(claimed_vec, rec_vec)):
            if claimed is None and actual is None:
                continue
            if (claimed is None) != (actual is None):
                findings.append(Finding(
                    "stat-verification", SEVERITY["stat-verification"],
                    f"stats.robustness.loo_values[{i}]={claimed!r} does NOT match the value recomputed "
                    f"by the deterministic leave-one-out jackknife over the shipped rows ({headline}): "
                    f"actual {actual!r}. A null where a finite value was recomputed (or vice versa) "
                    "means the vector does not trace to the rows — fix stats.robustness or the rows.",
                    where,
                ))
                break
            if not _finite_or_fatal(claimed, f"stats.robustness.loo_values[{i}]", where, findings):
                break
            if abs(float(claimed) - float(actual)) > ROBUSTNESS_TOLERANCE:
                findings.append(Finding(
                    "stat-verification", SEVERITY["stat-verification"],
                    f"stats.robustness.loo_values[{i}]={float(claimed):+.6f} does NOT match the value "
                    f"recomputed by the deterministic leave-one-out jackknife over the shipped rows "
                    f"({headline}): actual {float(actual):+.6f} (|Δ|="
                    f"{abs(float(claimed) - float(actual)):.6g} > tol {ROBUSTNESS_TOLERANCE:g}). The "
                    "jackknife is exhaustive and deterministic, so a clean vector matches to float "
                    "precision — a number you did not compute is prose. Fix stats.robustness or the rows.",
                    where,
                ))
                break

    # else (all fields matched): verified clean — silence == pass.


def _verify_control_swap(bundle, stats, where, findings):
    """Recompute & certify a stats.control_swap explorer: the SINGLE-ADJUSTOR confound screen
    behind the interactive control-swap toggle. For EACH leftover covariate, control_swap ships
    the focal's adjusted association with the outcome controlling for that ONE candidate — the
    precomputed value the UI swaps in when a reader toggles that control.

    The gate trusts NOTHING the UI displays that it has not reproduced from the rows:
      * The focal/outcome basis is taken from the HEADLINE model (the decomposition / regression
        badge this gate already certifies), NOT from the control_swap object's own self-reported
        labels — so a relabelled explorer cannot smuggle in a different, more flattering screen.
        control_swap's declared outcome / focal / base_adjustors MUST equal the model's (a
        mismatch is a fatal stat-linkage: a mislabelled explorer is unverifiable).
      * The candidate SET is re-derived with the SAME shared core the builder used
        (control_swap_candidate_fields over the source dataset's columns), so a dropped or
        injected candidate is fatal (stat-verification — a screen you did not compute is prose).
      * total_r, n, and every candidate's adjusted_r / share_accounted / vif are recomputed with
        catalog.derive.screen_confounds_from_rows over the SAME shipped rows and certified
        element-wise: finite values to float precision (|Δ| > ROBUSTNESS_TOLERANCE is fatal),
        None exactly (a null where a finite value was recomputed, or vice versa, is fatal). The
        screen is deterministic, so a clean explorer matches to float precision.

    Absent control_swap is a clean no-op (the caller only dispatches on an isinstance(dict))."""
    swap = stats.get("control_swap")
    if not isinstance(swap, dict):
        return  # defensive — caller only dispatches on an isinstance(dict) control_swap.

    if _screen_confounds_from_rows is None or _control_swap_candidate_fields is None:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.control_swap is present but the shared confound-screen core "
            "(catalog.derive.screen_confounds_from_rows) could not be imported, so the explorer "
            "cannot be recomputed and certified.",
            where,
        ))
        return

    # Resolve the focal/outcome basis from the HEADLINE model — never from control_swap's own
    # labels. control_swap only attaches to a decomposition or regression badge.
    decomposition = stats.get("decomposition")
    model = stats.get("model")
    if isinstance(decomposition, dict):
        outcome = decomposition.get("outcome")
        focal = decomposition.get("focal") or {}
        focal_field = focal.get("name")
        focal_transform = focal.get("transform")
        base_adjustors = [a.get("name") for a in decomposition.get("adjustors", [])
                          if isinstance(a, dict)]
    elif isinstance(model, dict):
        preds = model.get("predictors") or []
        outcome = model.get("outcome")
        focal_field = preds[0].get("name") if preds and isinstance(preds[0], dict) else None
        focal_transform = preds[0].get("transform") if preds and isinstance(preds[0], dict) else None
        base_adjustors = [p.get("name") for p in preds[1:] if isinstance(p, dict)]
    else:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.control_swap is present but the visual carries no decomposition or regression "
            "model to screen against, so the control-swap explorer cannot be recomputed and "
            "certified. A control-swap explorer the gate cannot reproduce is treated like a "
            "fabricated one — drop stats.control_swap or attach it to a model badge.",
            where,
        ))
        return

    if not (isinstance(outcome, str) and isinstance(focal_field, str)
            and focal_transform in ("raw", "log")):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.control_swap is present but the headline model's outcome/focal could not be "
            "resolved, so the control-swap explorer cannot be recomputed and certified.",
            where,
        ))
        return

    # The explorer's self-reported labels MUST match the model basis the gate screens with —
    # otherwise the toggle would be displayed against a different model than it was computed for.
    claimed_focal = swap.get("focal") if isinstance(swap.get("focal"), dict) else {}
    label_mismatches = []
    if swap.get("outcome") != outcome:
        label_mismatches.append(f"outcome {swap.get('outcome')!r}!={outcome!r}")
    if claimed_focal.get("field") != focal_field:
        label_mismatches.append(f"focal.field {claimed_focal.get('field')!r}!={focal_field!r}")
    if claimed_focal.get("transform") != focal_transform:
        label_mismatches.append(
            f"focal.transform {claimed_focal.get('transform')!r}!={focal_transform!r}")
    if "base_adjustors" in swap and list(swap["base_adjustors"]) != base_adjustors:
        label_mismatches.append(
            f"base_adjustors {swap['base_adjustors']!r}!={base_adjustors!r}")
    if label_mismatches:
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.control_swap's labels do NOT match the headline model it is attached to "
            f"({'; '.join(label_mismatches)}). The explorer would be displayed against a model "
            "it was not computed for — fix stats.control_swap or the model.",
            where,
        ))
        return

    # Resolve the SOURCE dataset rows the builder screened (source_dataset_id), and re-derive the
    # candidate set with the SAME shared core, so builder & gate screen identical candidates.
    ds = _dataset_by_id(bundle, stats.get("source_dataset_id"))
    if ds is None or not isinstance(ds.get("rows"), list):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.control_swap is present but its source dataset (stats.source_dataset_id) could "
            "not be resolved, so the control-swap explorer cannot be recomputed over the shipped "
            "rows and certified.",
            where,
        ))
        return

    candidate_fields = _control_swap_candidate_fields(
        ds.get("columns", []), outcome, focal_field, base_adjustors)

    try:
        rec = _screen_confounds_from_rows(
            ds["rows"], outcome, focal_field, candidate_fields, focal_transform=focal_transform)
    except Exception as e:  # pragma: no cover - core is defensive; never crash the gate
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            f"stats.control_swap could not be recomputed: the shared confound-screen core raised "
            f"{type(e).__name__}: {e}.",
            where,
        ))
        return
    if not isinstance(rec, dict) or not rec.get("candidates"):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.control_swap is present but the confound screen is undefined over the shipped "
            "rows (no candidate covariate screens), so the explorer cannot be reproduced. A "
            "control-swap explorer the gate cannot recompute is treated like a fabricated one.",
            where,
        ))
        return

    # total_r and n are scalar, identical across candidates. Match total_r to float precision and
    # n exactly (the screen is deterministic).
    claimed_total = swap.get("total_r")
    if not isinstance(claimed_total, (int, float)) or isinstance(claimed_total, bool):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.control_swap.total_r must be a number to verify the control-swap explorer.",
            where,
        ))
        return
    if not _finite_or_fatal(claimed_total, "stats.control_swap.total_r", where, findings):
        return
    if abs(float(claimed_total) - float(rec["total_r"])) > ROBUSTNESS_TOLERANCE:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.control_swap.total_r={float(claimed_total):+.6f} does NOT match the unadjusted "
            f"focal–outcome association recomputed by the deterministic single-adjustor screen over "
            f"the shipped rows: actual {float(rec['total_r']):+.6f} (|Δ|="
            f"{abs(float(claimed_total) - float(rec['total_r'])):.6g} > tol {ROBUSTNESS_TOLERANCE:g}). "
            "Fix stats.control_swap or the rows.",
            where,
        ))
        return
    if swap.get("n") != rec["n"]:
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            f"stats.control_swap.n={swap.get('n')!r} does NOT match the clean row count the screen "
            f"fit on over the shipped rows: actual {rec['n']!r}. Fix stats.control_swap or the rows.",
            where,
        ))
        return

    # The candidate SET must match EXACTLY — a dropped candidate hides a covariate, an injected one
    # shows a screen the rows never produced. Both are fatal (the explorer must trace to the rows).
    claimed = swap.get("candidates")
    if not isinstance(claimed, list) or any(not isinstance(c, dict) for c in claimed):
        findings.append(Finding(
            "stat-linkage", SEVERITY["stat-linkage"],
            "stats.control_swap.candidates must be a list of objects to verify the control-swap "
            "explorer; a malformed candidates list cannot be certified.",
            where,
        ))
        return
    claimed_by_field = {c.get("field"): c for c in claimed}
    # A DUPLICATE candidate field is structurally impossible from the honest screen
    # (screen_confounds_from_rows yields one entry per leftover covariate). Two candidates sharing
    # a field collapse last-wins into claimed_by_field, so the gate would certify the SURVIVING
    # entry while the UI (which find()s the FIRST match) displays the other — a transport-legal
    # forgery. Reject any duplicate field before the element-wise compare can be fooled.
    if len(claimed_by_field) != len(claimed):
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            "stats.control_swap.candidates contains a DUPLICATE field — the deterministic "
            "single-adjustor screen produces exactly one entry per covariate, so a repeated field "
            "is illegitimate. A duplicate lets a forged first entry be displayed while the gate "
            "certifies a clean later entry of the same field. Fix stats.control_swap or the rows.",
            where,
        ))
        return
    rec_by_field = {c["field"]: c for c in rec["candidates"]}
    if set(claimed_by_field) != set(rec_by_field):
        missing = sorted(set(rec_by_field) - set(claimed_by_field))
        extra = sorted(set(claimed_by_field) - set(rec_by_field))
        findings.append(Finding(
            "stat-verification", SEVERITY["stat-verification"],
            "stats.control_swap.candidates do NOT match the covariates the deterministic screen "
            f"produces over the shipped rows (missing {missing}, extra {extra}). The candidate set "
            "is derived from the source dataset's leftover numeric columns — a set you did not "
            "compute is prose. Fix stats.control_swap or the rows.",
            where,
        ))
        return

    # Element-wise: every candidate's adjusted_r / share_accounted / vif must trace to the rows.
    for field, rc in rec_by_field.items():
        cc = claimed_by_field[field]
        for key in ("adjusted_r", "share_accounted", "vif"):
            claimed_v = cc.get(key)
            actual_v = rc.get(key)
            # None must match None exactly (share_accounted/vif are legitimately null sometimes).
            if claimed_v is None and actual_v is None:
                continue
            if (claimed_v is None) != (actual_v is None):
                findings.append(Finding(
                    "stat-verification", SEVERITY["stat-verification"],
                    f"stats.control_swap candidate {field!r}.{key}={claimed_v!r} does NOT match the "
                    f"value recomputed by the deterministic single-adjustor screen over the shipped "
                    f"rows: actual {actual_v!r}. A null where a finite value was recomputed (or vice "
                    "versa) means the explorer does not trace to the rows — fix stats.control_swap "
                    "or the rows.",
                    where,
                ))
                return
            if not isinstance(claimed_v, (int, float)) or isinstance(claimed_v, bool):
                findings.append(Finding(
                    "stat-linkage", SEVERITY["stat-linkage"],
                    f"stats.control_swap candidate {field!r}.{key} must be a number (or null) to "
                    "verify the control-swap explorer.",
                    where,
                ))
                return
            if not _finite_or_fatal(
                    claimed_v, f"stats.control_swap candidate {field!r}.{key}", where, findings):
                return
            if abs(float(claimed_v) - float(actual_v)) > ROBUSTNESS_TOLERANCE:
                findings.append(Finding(
                    "stat-verification", SEVERITY["stat-verification"],
                    f"stats.control_swap candidate {field!r}.{key}={float(claimed_v):+.6f} does NOT "
                    f"match the value recomputed by the deterministic single-adjustor screen over the "
                    f"shipped rows: actual {float(actual_v):+.6f} (|Δ|="
                    f"{abs(float(claimed_v) - float(actual_v)):.6g} > tol {ROBUSTNESS_TOLERANCE:g}). "
                    "The screen is deterministic, so a clean explorer matches to float precision — a "
                    "number you did not compute is prose. Fix stats.control_swap or the rows.",
                    where,
                ))
                return

    # else (labels, candidate set, and every element matched): verified clean — silence == pass.


# Checks 2/3/4 (hypothesis-before-correlation, causation-language, robustness-nudge) are
# JOURNALISM-EDITORIAL checks and now live in agents/journalist/editorial_journalist.py. They are NOT raised
# by run_integrity_checks (this gate is genre-neutral); the journalist composes
# editorial_journalist.run_editorial_checks alongside this gate so their findings are unchanged.


# Checks 3b/3c delegate to the claim-integrity layer. Scoping predicates are re-exported here
# (other integrity code / tests may reference _is_decomposition_visual at this namespace).
_is_decomposition_visual = claim_lint.is_decomposition_visual
_is_categorical_decomposition_visual = claim_lint.is_categorical_decomposition_visual


def _check_mediation_language(bundle, findings):
    """Mediation/causal-mechanism lint, SCOPED to decomposition stories — delegates to
    claim_lint.check_mediation_language with this module's Finding + severity so the findings
    raised are unchanged."""
    claim_lint.check_mediation_language(
        bundle, findings, Finding, SEVERITY["mediation-language"])


def _check_categorical_causal_language(bundle, findings):
    """Causal-determination lint, SCOPED to categorical-decomposition (eta^2) stories —
    delegates to claim_lint.check_categorical_causal_language with this module's Finding +
    severity so the findings raised are unchanged."""
    claim_lint.check_categorical_causal_language(
        bundle, findings, Finding, SEVERITY["categorical-causal-language"])


# ---------------------------------------------------------------------------
# Check 6: row-vs-catalog provenance.
#
# A dataset can ship fabricated rows under real provenance (real source_url /
# publisher / license) and pass every other check. When a shipped non-derived
# dataset's id matches a catalog/manifest.json entry AND catalog/data/<id>.csv is
# materialised, we sample a handful of its rows and confirm the values actually
# appear in the catalog CSV. A value that does not match is a provenance breach
# (fatal). If the catalog CSV is not on disk we cannot verify (warn, not fatal).
# ---------------------------------------------------------------------------

_CATALOG_DIR = os.path.join(_REPO_ROOT, "catalog")
_CATALOG_DATA_DIR = os.path.join(_CATALOG_DIR, "data")
_CATALOG_MANIFEST = os.path.join(_CATALOG_DIR, "manifest.json")

# How many shipped rows to sample-compare per dataset (cheap, deterministic).
_PROVENANCE_SAMPLE = 8
# A shipped numeric value matches a catalog cell if within this relative epsilon
# (string CSV round-trip + minor rounding shouldn't fail an honest row).
_PROVENANCE_REL_TOL = 1e-6


def _load_catalog_manifest_ids():
    """Set of dataset ids declared in catalog/manifest.json (empty on any error)."""
    try:
        import json as _json
        with open(_CATALOG_MANIFEST, "r", encoding="utf-8") as f:
            man = _json.load(f)
        return {d.get("id") for d in man.get("datasets", []) if isinstance(d, dict)}
    except Exception:
        return set()


def _read_catalog_csv(ds_id):
    """Read catalog/data/<id>.csv into (headers, list-of-dict-rows). Returns None if
    the file is absent or unreadable."""
    path = os.path.join(_CATALOG_DATA_DIR, f"{ds_id}.csv")
    if not os.path.exists(path):
        return None
    try:
        import csv as _csv
        with open(path, newline="", encoding="utf-8") as f:
            reader = _csv.DictReader(f)
            headers = reader.fieldnames or []
            rows = list(reader)
        return headers, rows
    except Exception:
        return None


def _values_match(shipped, catalog_cell):
    """Compare a shipped row value against a catalog CSV cell (always a string).
    Numbers compare with relative tolerance; everything else compares as trimmed
    strings (case-insensitive)."""
    if shipped is None:
        return catalog_cell is None or str(catalog_cell).strip() == ""
    sn = _coerce_number(shipped)
    cn = _coerce_number(catalog_cell)
    if sn is not None and cn is not None:
        scale = max(abs(sn), abs(cn), 1.0)
        return abs(sn - cn) <= _PROVENANCE_REL_TOL * scale
    return str(shipped).strip().lower() == str(catalog_cell).strip().lower()


def _check_row_provenance(bundle, findings):
    manifest_ids = _load_catalog_manifest_ids()
    if not manifest_ids:
        return
    datasets = bundle.get("datasets") if isinstance(bundle.get("datasets"), list) else []
    for i, ds in enumerate(datasets):
        if not isinstance(ds, dict):
            continue
        ds_id = ds.get("id")
        if ds_id not in manifest_ids:
            continue
        if ds.get("derived_from"):  # derived datasets are checked by recompute, not catalog
            continue
        where = f"datasets[{i}]({ds_id})"

        cat = _read_catalog_csv(ds_id)
        if cat is None:
            findings.append(Finding(
                "row-provenance-unverifiable", SEVERITY["row-provenance-unverifiable"],
                f"dataset {ds_id!r} matches a catalog entry but catalog/data/{ds_id}.csv "
                "is not materialised, so its shipped rows could not be checked against the "
                "catalog source. Run catalog/fetch.py to enable provenance verification.",
                where,
            ))
            continue

        headers, cat_rows = cat
        # Index catalog rows by a hashable tuple of the join-key columns present in
        # both the catalog and the shipped columns, so we can find the counterpart row.
        # The candidate keys cover every shipped catalog grain: the geo/panel keys
        # (iso3/fips/m49/year) AND the fred_series time-series keys (series_id/date).
        # Including series_id+date is what brings FRED catalog datasets — a whole
        # shipped genre that legitimately has NO iso3/fips/year/m49 column — under the
        # strict cell-for-cell check instead of letting them slip out the "unverifiable"
        # warn escape hatch. The warn below now fires only for a catalog dataset that
        # shares LITERALLY no alignable key with its CSV (a genuine can't-align case),
        # not merely one outside the old geo-only key list.
        shipped_cols = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
        _KEY_CANDIDATES = ("iso3", "fips", "year", "m49", "series_id", "date")
        key_cols = [h for h in _KEY_CANDIDATES if h in headers and h in shipped_cols]
        if not key_cols:
            findings.append(Finding(
                "row-provenance-unverifiable", SEVERITY["row-provenance-unverifiable"],
                f"dataset {ds_id!r} shares no alignable key column "
                f"(iso3/fips/year/m49/series_id/date) with its catalog CSV, so individual "
                "rows could not be aligned for a provenance check.",
                where,
            ))
            continue

        # Normalize each key component so None and an empty string are identical on
        # BOTH the catalog and shipped sides. A territory with no UN M49 code ships a
        # blank m49 and the catalog CSV has a blank m49 cell too — without this, one
        # side keying as "None" and the other as "" would mismatch and trigger a false
        # provenance failure. This only normalizes the KEY tuple; value comparisons
        # (handled by _values_match) are untouched.
        def _keypart(v):
            return "" if v is None else str(v).strip()

        cat_index = {}
        for r in cat_rows:
            try:
                cat_index[tuple(_keypart(r[k]) for k in key_cols)] = r
            except (KeyError, TypeError):
                continue

        shipped_rows = ds.get("rows") if isinstance(ds.get("rows"), list) else []
        # Compare value columns the shipped dataset shares with the catalog CSV.
        value_cols = [h for h in headers if h in shipped_cols and h not in key_cols]
        checked = 0
        for row in shipped_rows:
            if checked >= _PROVENANCE_SAMPLE:
                break
            if not isinstance(row, dict):
                continue
            try:
                key = tuple(_keypart(row[k]) for k in key_cols)
            except (KeyError, TypeError):
                continue
            cat_row = cat_index.get(key)
            if cat_row is None:
                findings.append(Finding(
                    "row-provenance", SEVERITY["row-provenance"],
                    f"dataset {ds_id!r} ships a row for key {dict(zip(key_cols, key))} that "
                    "does not exist in the catalog CSV it cites — the rows do not trace to "
                    "the catalog source. Ship rows copied from catalog/data, not invented.",
                    where,
                ))
                checked += 1
                continue
            for vc in value_cols:
                if not _values_match(row.get(vc), cat_row.get(vc)):
                    findings.append(Finding(
                        "row-provenance", SEVERITY["row-provenance"],
                        f"dataset {ds_id!r} row {dict(zip(key_cols, key))} column {vc!r} "
                        f"ships {row.get(vc)!r} but the catalog CSV has "
                        f"{cat_row.get(vc)!r} — shipped values disagree with the cited "
                        "source. Ship the catalog's values, not altered ones.",
                        where,
                    ))
            checked += 1


# ---------------------------------------------------------------------------
# Check 7: typology (deterministic clustering) certification.
#
# A typology dataset ships a per-entity `cluster` label computed by the deterministic
# clustering core (catalog.derive.cluster_entities). Because the clustering is fully
# deterministic (farthest-first init, Lloyd, population-sd standardization — zero
# randomness), the gate can recompute the assignment from the shipped feature columns and
# require it to be the SAME PARTITION as the shipped labels (label NAMES are arbitrary, so
# we compare with same_partition, not by equality). A mismatch means the shipped grouping
# is not the deterministic partition of the shipped features — a fabricated/edited
# typology — and is fatal.
# ---------------------------------------------------------------------------

# Minimum clean rows to attempt a typology recompute (also must be >= k). Below this the
# clustering is too small to be a meaningful, certifiable partition.
_TYPOLOGY_MIN_ROWS = 4


def _verify_typology(bundle, findings):
    """Certify any TYPOLOGY dataset's shipped `cluster` labels against a fresh
    deterministic recompute from the shipped feature columns.

    DETECTION RULE (conservative, to avoid false positives): a dataset is treated as a
    typology iff ALL of —
      * it is DERIVED (non-empty `derived_from`), AND
      * it declares a column literally named `cluster`, AND
      * it has >= 2 numeric value columns OTHER than `cluster` (the clustering features).
    A non-derived dataset, or one without a `cluster` column, or one with < 2 numeric
    feature columns, is ignored entirely (this check is a clean no-op for it).

    For a detected typology:
      * features = the numeric value columns excluding `cluster`, in DECLARED-column order
        (the builder ships only the feature columns + cluster as value-like columns);
      * clean_rows = rows where every feature is numeric AND `cluster` is non-null,
        preserving order; need >= _TYPOLOGY_MIN_ROWS and >= k;
      * feature_specs: per feature, transform = "log" iff its raw column is strictly
        positive AND _is_right_skewed(col), else "raw" — the EXACT rule
        catalog/screen.py::screen_typology uses; features in declared order;
      * k = number of DISTINCT shipped cluster labels in clean_rows;
      * recompute cluster_entities(clean_rows, feature_specs, k); FAIL (fatal
        stat-verification) unless same_partition(shipped_labels, recomputed_labels);
        if the core returns None / is unimportable, emit a stat-linkage finding (an
        unverifiable typology is treated like a fabricated one).
    """
    datasets = bundle.get("datasets") if isinstance(bundle.get("datasets"), list) else []
    for i, ds in enumerate(datasets):
        if not isinstance(ds, dict):
            continue
        if not ds.get("derived_from"):
            continue  # only DERIVED datasets can be typologies
        declared = [c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)]
        if "cluster" not in declared:
            continue  # no cluster label column -> not a typology
        numeric = _numeric_value_columns(ds)
        features = [c for c in numeric if c != "cluster"]
        # In declared-column order (numeric already preserves declared order, but filter
        # explicitly so the feature_specs order matches the builder's exactly).
        features = [c for c in declared if c in features]
        if len(features) < 2:
            continue  # not enough numeric features to be a typology

        ds_id = ds.get("id")
        where = f"datasets[{i}]({ds_id})"

        if _cluster_entities is None or _same_partition is None or _derive_is_right_skewed is None:
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"dataset {ds_id!r} is a typology (declares a 'cluster' column over "
                f"features {features!r}) but the shared clustering core "
                "(catalog.derive.cluster_entities) could not be imported, so its labels "
                "cannot be recomputed and certified.",
                where,
            ))
            continue

        # Build clean rows: every feature numeric AND cluster present (non-null).
        clean_rows = []
        shipped_labels = []
        for row in ds.get("rows", []):
            if not isinstance(row, dict):
                continue
            label = row.get("cluster")
            if label is None:
                continue
            vals = {}
            ok = True
            for f in features:
                fv = _coerce_number(row.get(f))
                if fv is None:
                    ok = False
                    break
                vals[f] = fv
            if not ok:
                continue
            clean_rows.append(vals)
            shipped_labels.append(label)

        # k = number of distinct shipped labels in the clean rows.
        k = len({l for l in shipped_labels})
        if len(clean_rows) < max(_TYPOLOGY_MIN_ROWS, k) or k < 2:
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"dataset {ds_id!r} is a typology but yields only {len(clean_rows)} "
                f"complete-feature rows across {k} distinct cluster label(s) over features "
                f"{features!r} — too few to recompute and certify the partition (need >= "
                f"{_TYPOLOGY_MIN_ROWS} rows, >= 2 clusters, and rows >= clusters).",
                where,
            ))
            continue

        # Per-feature transform: screen_typology's exact rule (positive + right-skewed).
        feature_specs = []
        for f in features:
            col = [r[f] for r in clean_rows]
            positive = all(v > 0 for v in col)
            transform = "log" if (positive and _derive_is_right_skewed(col)) else "raw"
            feature_specs.append((f, transform))

        try:
            recomputed = _cluster_entities(clean_rows, feature_specs, k)
        except Exception as e:  # pragma: no cover - core is defensive; never crash the gate
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"dataset {ds_id!r} cluster labels could not be recomputed: the shared "
                f"clustering core raised {type(e).__name__}: {e}.",
                where,
            ))
            continue
        if not isinstance(recomputed, dict) or not isinstance(recomputed.get("labels"), list):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"dataset {ds_id!r} declares a 'cluster' typology but cluster_entities "
                f"could not recompute it over features {features!r} (fewer than k distinct "
                "standardized points, or a log feature with a non-positive value). The "
                "shipped grouping is unverifiable.",
                where,
            ))
            continue

        recomputed_labels = recomputed["labels"]
        if not _same_partition(shipped_labels, recomputed_labels):
            findings.append(Finding(
                "stat-verification", SEVERITY["stat-verification"],
                f"dataset {ds_id!r} 'cluster' labels are NOT the deterministic partition of "
                f"the shipped features {features!r}: recomputing the clustering "
                f"(cluster_entities, k={k}) groups the entities differently. A typology you "
                "did not compute is prose — the shipped grouping is fabricated or edited, "
                "not the partition the deterministic clustering produces from these rows.",
                where,
            ))
        # else: the shipped partition reproduces the deterministic one — verified clean.


# ---------------------------------------------------------------------------
# Check 8: change-point (deterministic segmentation) certification.
#
# A change-point dataset ships a per-row `segment` label and a `fitted` value computed by
# the deterministic segmentation core (catalog.derive.segment_series_from_rows). Because the
# segmentation is fully deterministic (fixed binary-segmentation rule, fixed penalty, zero
# randomness), the gate recomputes it from the shipped (year, value) columns and requires
# the shipped segments to be the SAME PARTITION as the recompute (label numbers are
# arbitrary, so compare with same_partition, not equality) AND each shipped `fitted` to
# match the recomputed piecewise-OLS prediction element-wise. A mismatch means the shipped
# breakpoints/fit are not what the deterministic segmentation produces from these rows — a
# fabricated/edited change-point — and is fatal.
# ---------------------------------------------------------------------------

# Minimum clean rows to attempt a change-point recompute: 2 * CHANGE_POINT_MIN_SEG, the
# smallest series the core could even split. Below this the segmentation is trivially a
# single segment and there is nothing to certify.
_CHANGE_POINT_MIN_ROWS = 6


def _verify_change_point(bundle, findings):
    """Certify any CHANGE-POINT dataset's shipped `segment` labels + `fitted` column against
    a fresh deterministic recompute from the shipped (year, value) columns.

    DETECTION RULE (conservative, to avoid false positives): a dataset is treated as a
    change-point series iff ALL of —
      * it is DERIVED (non-empty `derived_from`), AND
      * it declares a column literally named `segment`, AND
      * it declares a `year` column, AND
      * it has exactly ONE numeric value column OTHER than `fitted` (the series value).
    A non-derived dataset, one without a `segment` column, one without `year`, or one whose
    numeric value columns are ambiguous is ignored entirely (a clean no-op). `segment` and
    `fitted` are reserved names; a typology (which declares `cluster`, not `segment`) is
    never matched here.

    For a detected change-point dataset:
      * value_field = the lone numeric value column (excluding `fitted`);
      * clean_rows = rows where `year` is numeric, the value is numeric, `segment` is
        non-null, and (when declared) `fitted` is numeric; need >= _CHANGE_POINT_MIN_ROWS;
      * recompute segment_series_from_rows on the shipped (year, value) ONLY; FAIL (fatal
        stat-verification) unless same_partition(shipped_segments, recomputed_segments) over
        the time-sorted rows, then compare each shipped `fitted` to the recomputed piecewise
        prediction within the residual abs+rel band;
      * if the core returns None / is unimportable, emit a stat-linkage finding (an
        unverifiable segmentation is treated like a fabricated one).
    """
    datasets = bundle.get("datasets") if isinstance(bundle.get("datasets"), list) else []
    for i, ds in enumerate(datasets):
        if not isinstance(ds, dict):
            continue
        if not ds.get("derived_from"):
            continue  # only DERIVED datasets can be change-point series
        declared = [c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)]
        if "segment" not in declared or "year" not in declared:
            continue  # not a change-point dataset
        numeric = _numeric_value_columns(ds)
        value_cols = [c for c in numeric if c != "fitted"]
        if len(value_cols) != 1:
            continue  # ambiguous value axis -> conservatively not a change-point dataset
        value_field = value_cols[0]
        has_fitted = "fitted" in declared

        ds_id = ds.get("id")
        where = f"datasets[{i}]({ds_id})"

        if _segment_series_from_rows is None or _same_partition is None:
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"dataset {ds_id!r} is a change-point series (declares a 'segment' column "
                f"over value {value_field!r}) but the shared segmentation core "
                "(catalog.derive.segment_series_from_rows) could not be imported, so its "
                "segments cannot be recomputed and certified.",
                where,
            ))
            continue

        # Build clean rows: year numeric (for sort), value numeric, segment present, and
        # fitted numeric when declared. Keep the shipped segment label + fitted alongside.
        clean = []  # [{"year": float, value_field: float, "segment": label, "fitted": float|None}]
        for row in ds.get("rows", []):
            if not isinstance(row, dict):
                continue
            label = row.get("segment")
            if label is None:
                continue
            yv = _coerce_number(row.get("year"))
            vv = _coerce_number(row.get(value_field))
            if yv is None or vv is None:
                continue
            fv = _coerce_number(row.get("fitted")) if has_fitted else None
            if has_fitted and fv is None:
                # A declared fitted column that is missing/non-numeric on a kept row is a
                # fabricated-residual-class problem — fail loudly rather than skip the row.
                findings.append(Finding(
                    "stat-verification", SEVERITY["stat-verification"],
                    f"dataset {ds_id!r} ships a row (year={row.get('year')!r}) with a "
                    "missing or non-numeric 'fitted' value; every segmented row must carry "
                    "a numeric fitted. A fitted value you did not compute is prose.",
                    where,
                ))
                return
            clean.append({"year": yv, value_field: vv, "segment": label, "fitted": fv})

        if len(clean) < _CHANGE_POINT_MIN_ROWS:
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"dataset {ds_id!r} is a change-point series but yields only {len(clean)} "
                f"complete (year+{value_field}+segment) row(s) — too few to recompute and "
                f"certify the segmentation (need >= {_CHANGE_POINT_MIN_ROWS}).",
                where,
            ))
            continue

        # Recompute the segmentation from the shipped (year, value) ONLY.
        recompute_rows = [{"year": c["year"], value_field: c[value_field]} for c in clean]
        try:
            rec = _segment_series_from_rows(recompute_rows, "year", value_field)
        except Exception as e:  # pragma: no cover - core is defensive; never crash the gate
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"dataset {ds_id!r} segments could not be recomputed: the shared "
                f"segmentation core raised {type(e).__name__}: {e}.",
                where,
            ))
            continue
        if not isinstance(rec, dict) or not isinstance(rec.get("labels"), list):
            findings.append(Finding(
                "stat-linkage", SEVERITY["stat-linkage"],
                f"dataset {ds_id!r} declares a 'segment' change-point but the segmentation "
                f"core could not recompute it over (year, {value_field!r}) — the series "
                "could not be fit (constant time axis). The shipped segments are unverifiable.",
                where,
            ))
            continue

        order = rec["order"]            # clean-row indices in time-sorted order
        rec_labels = rec["labels"]      # aligned to that sorted order
        rec_fitted = rec["fitted"]
        # Align the shipped segment labels to the SAME time-sorted order before comparing.
        shipped_sorted = [clean[order[j]]["segment"] for j in range(len(order))]
        if not _same_partition(shipped_sorted, rec_labels):
            findings.append(Finding(
                "stat-verification", SEVERITY["stat-verification"],
                f"dataset {ds_id!r} 'segment' labels are NOT the deterministic segmentation "
                f"of the shipped (year, {value_field!r}) series: recomputing the change-point "
                "detection (segment_series_from_rows) breaks the series at different points. "
                "A segmentation you did not compute is prose — the shipped breakpoints are "
                "fabricated or edited, not what the deterministic core produces from these rows.",
                where,
            ))
            continue

        # Certify each shipped `fitted` against the recomputed piecewise-OLS prediction.
        if has_fitted:
            for j in range(len(order)):
                s = clean[order[j]]["fitted"]
                r = rec_fitted[j]
                if s is None or r is None:  # pragma: no cover - guarded above
                    continue
                if not _finite_or_fatal(
                        s, f"dataset {ds_id!r} 'fitted' value (year-sorted position {j})",
                        where, findings):
                    break
                tol = RESIDUAL_ABS_TOL * (1.0 + abs(r))
                if abs(s - r) > tol:
                    findings.append(Finding(
                        "stat-verification", SEVERITY["stat-verification"],
                        f"dataset {ds_id!r} 'fitted' value {s:+.6g} (year-sorted position "
                        f"{j}) does NOT match the segment's recomputed OLS prediction "
                        f"{r:+.6g} (|Δ|={abs(s - r):.3g} > tol {tol:.3g}). The piecewise fit "
                        "was edited away from the deterministic segmentation.",
                        where,
                    ))
                    break  # one mismatch is enough to fail; don't spam
        # else (clean): the shipped segmentation reproduces the deterministic one — pass.


# ---------------------------------------------------------------------------
# Entry point.
# ---------------------------------------------------------------------------

def run_integrity_checks(bundle):
    """Run all integrity checks over a (already structurally-valid) bundle.

    Returns a list[Finding]. Severity is assigned per the SEVERITY policy table;
    callers decide blocking via Finding.is_fatal(strict). Safe to call on legacy
    bundles that lack the new optional fields — it is a clean no-op for them.
    """
    findings = []
    if not isinstance(bundle, dict):
        return findings

    # Check 3b: mediation/causal-mechanism lint, scoped to decomposition stories.
    _check_mediation_language(bundle, findings)

    # Check 3c: causal-determination lint, scoped to categorical-decomposition stories.
    _check_categorical_causal_language(bundle, findings)

    # Checks 1, 5: per-visual stat verification / n-consistency. (The journalism-editorial
    # causation / hypothesis-before-correlation / robustness-nudge checks moved to
    # editorial_journalist.py; this gate is now genre-neutral.)
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    for i, vis in enumerate(visuals):
        if isinstance(vis, dict):
            _check_stats_per_visual(bundle, vis, f"visuals[{i}].stats", findings)
            # Check 1h: per-visual provenance audit stamp — columns ⊆ declared, n == len(rows).
            _check_provenance_per_visual(bundle, vis, f"visuals[{i}].provenance", findings)

    # Check 6: shipped non-derived rows must trace to the catalog CSV they cite.
    _check_row_provenance(bundle, findings)

    # Check 7: typology datasets — shipped cluster labels must be the deterministic
    # partition of the shipped features (recomputed via the shared clustering core).
    _verify_typology(bundle, findings)

    # Check 8: change-point datasets — shipped segment labels + fitted must be the
    # deterministic segmentation of the shipped (year, value) series (recomputed via the
    # shared segmentation core).
    _verify_change_point(bundle, findings)

    return findings


def pearson_source():
    """Diagnostic: where the Pearson implementation came from (reuse vs replica)."""
    return _PEARSON_SOURCE


def model_core_source():
    """Diagnostic: where the regression recompute core came from (shared import vs
    unavailable). When unavailable, model badges fail as stat-linkage (unverifiable)."""
    return _MODEL_CORE_SOURCE


def structure_core_source():
    """Diagnostic: where the residuals/clustering recompute cores came from (shared import
    vs unavailable). When unavailable, residuals/typology devices fail as stat-linkage."""
    return _STRUCTURE_CORE_SOURCE
