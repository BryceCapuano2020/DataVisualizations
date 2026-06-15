#!/usr/bin/env python3
"""integrity.py — Statistical-integrity gate for Story bundles.

This is the correctness layer for the "surprising-but-true" genre: as stories get
looser (loosely-correlated verified datasets), this module catches the failure modes
that loose correlations invite — fabricated statistics, p-hacking, and causation prose.

Guiding principle: "a number you did not compute is prose." When a statistic CAN be
reproduced from the rows actually shipped in the bundle, we recompute it and FAIL on a
real mismatch. When it can't be lined up confidently, we DO NOT fail — we warn that it
is unverifiable, so illustrative examples pass while fabricated stats get caught.

Public API (imported by agent/submit.py):

    findings = run_integrity_checks(bundle)   -> list[Finding]
    fatal    = [f for f in findings if f.is_fatal(strict)]

Each Finding has: .check (str), .severity ("fatal"|"warn"), .message (str), .where (str).
Severities are FIXED here so the policy is auditable in one place; --strict at the
submit.py layer promotes warnings to fatal.

Stdlib only (runs in the scheduled agent env, no pip).
"""

import math
import os
import re
import sys

# Make the repo root importable so `from catalog.join import ...` resolves even when
# submit.py is invoked as `python3 agent/submit.py` (which puts agent/ on sys.path,
# not the repo root). Contained to agent/*.py per the task's edit boundary.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

# ---------------------------------------------------------------------------
# POLICY — read this block to understand the gate. Tune here.
# ---------------------------------------------------------------------------

# Check 1: recomputed Pearson r may differ from the claimed value by at most this.
PEARSON_TOLERANCE = 0.02

# Check 3: causation lint. A correlation is a fact; an explanation is prose.
# These phrases, matched case-insensitively on word boundaries, are BANNED in
# dek / finding / visual captions. FATAL by default (preserves the site's
# no-causation guardrail). Edit this list to change what is banned.
CAUSAL_PHRASES = [
    "because",
    "due to",
    "driven by",
    "leads to",
    "leading to",
    "causes",
    "caused by",
    "results in",
    "suggesting",
    "as a result of",
    "thanks to",
]

# Severity per check (the one place policy lives). "fatal" blocks submit (nonzero
# exit) unless reported as unverifiable; "warn" is advisory unless --strict.
SEVERITY = {
    "stat-verification": "fatal",    # only emitted as fatal on a REAL recomputed mismatch
    "stat-unverifiable": "warn",     # the can't-line-it-up advisory
    "hypothesis-before-correlation": "warn",
    "causation-language": "fatal",
    "robustness-nudge": "warn",
    "n-consistency": "warn",
}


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

def _check_stats_per_visual(bundle, vis, where, findings):
    stats = vis.get("stats")
    if not isinstance(stats, dict):
        return
    claimed_r = stats.get("pearson_r")
    claimed_n = stats.get("n")

    # --- Check 5: n consistency (independent of whether r is present) ---
    if isinstance(claimed_n, (int, float)) and not isinstance(claimed_n, bool):
        matched = _find_matching_derived(bundle, int(claimed_n))
        if matched is None:
            # Is there any derived dataset at all whose n differs? Then flag the gap.
            derived = _derived_datasets(bundle)
            counts = [_row_count(ds) for ds in derived]
            if derived and int(claimed_n) not in [c for c in counts if c is not None]:
                findings.append(Finding(
                    "n-consistency", SEVERITY["n-consistency"],
                    f"stats.n={int(claimed_n)} matches no derived dataset's row count "
                    f"(derived datasets have rows={counts}). Make stats.n equal the row "
                    f"count of the joined dataset the correlation was computed on.",
                    where,
                ))

    # --- Check 4: robustness nudge (r present, no robustness note) ---
    if claimed_r is not None and not _nonempty_str(stats.get("robustness")):
        findings.append(Finding(
            "robustness-nudge", SEVERITY["robustness-nudge"],
            "stats.pearson_r is present without a 'robustness' note. Loose correlations "
            "need one — report a drop-top-outlier and/or log check (see catalog/join.py's "
            "pearson_r_drop_extreme / pearson_r_log).",
            where,
        ))

    # --- Check 1: recompute r from the shipped rows when verifiable ---
    if not isinstance(claimed_r, (int, float)) or isinstance(claimed_r, bool):
        return
    claimed_r = float(claimed_r)

    # We can only verify with a row-count-matched derived dataset.
    if not isinstance(claimed_n, (int, float)) or isinstance(claimed_n, bool):
        findings.append(Finding(
            "stat-unverifiable", SEVERITY["stat-unverifiable"],
            f"stats.pearson_r={claimed_r} claimed but stats.n is missing, so it cannot "
            "be lined up with a derived dataset to recompute. Treat the number as "
            "unverified from this bundle.",
            where,
        ))
        return

    matched = _find_matching_derived(bundle, int(claimed_n))
    if matched is None:
        findings.append(Finding(
            "stat-unverifiable", SEVERITY["stat-unverifiable"],
            f"stats.pearson_r={claimed_r} (n={int(claimed_n)}) is not verifiable from this "
            "bundle: no single derived (derived_from) dataset has exactly that many rows. "
            "Ship the joined rows as a derived dataset with n matching to make r checkable.",
            where,
        ))
        return

    numeric_cols = _numeric_value_columns(matched)
    if len(numeric_cols) != 2:
        findings.append(Finding(
            "stat-unverifiable", SEVERITY["stat-unverifiable"],
            f"stats.pearson_r={claimed_r} could not be recomputed: derived dataset "
            f"{matched.get('id')!r} does not have exactly two clearly-numeric value "
            f"columns (found {numeric_cols!r}). r left unverified.",
            where,
        ))
        return

    xs = _column_series(matched, numeric_cols[0])
    ys = _column_series(matched, numeric_cols[1])
    if len(xs) != len(ys) or len(xs) != int(claimed_n):
        findings.append(Finding(
            "stat-unverifiable", SEVERITY["stat-unverifiable"],
            f"stats.pearson_r={claimed_r} could not be recomputed: numeric columns "
            f"{numeric_cols!r} in {matched.get('id')!r} yielded unequal/short series "
            f"(len {len(xs)},{len(ys)} vs n={int(claimed_n)}). r left unverified.",
            where,
        ))
        return

    actual_r = _pearson(xs, ys)
    if actual_r is None:
        findings.append(Finding(
            "stat-unverifiable", SEVERITY["stat-unverifiable"],
            f"stats.pearson_r={claimed_r} could not be recomputed (a column is constant "
            f"or n<3 in derived dataset {matched.get('id')!r}). r left unverified.",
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


def _nonempty_str(v):
    return isinstance(v, str) and bool(v.strip())


# ---------------------------------------------------------------------------
# Check 2: hypothesis before correlation (anti p-hacking).
# ---------------------------------------------------------------------------

def _check_hypothesis_before_correlation(bundle, findings):
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    ships_stats = any(isinstance(v, dict) and isinstance(v.get("stats"), dict) for v in visuals)
    if not ships_stats:
        return
    has_expectation = _nonempty_str(bundle.get("expectation"))
    has_finding = _nonempty_str(bundle.get("finding"))
    if not has_expectation:
        extra = "" if has_finding else " (and no 'finding' either)"
        findings.append(Finding(
            "hypothesis-before-correlation", SEVERITY["hypothesis-before-correlation"],
            "A correlation (Visual.stats) is shipped but the story states no 'expectation' "
            f"— the naive prior the correlation was tested against{extra}. This is the "
            "genre's main integrity risk (p-hacking): state the hypothesis BEFORE the "
            "correlation, or the result reads as a fishing expedition.",
            "(root)",
        ))


# ---------------------------------------------------------------------------
# Check 3: causation language lint.
# ---------------------------------------------------------------------------

# Precompiled word-boundary patterns for each banned phrase (case-insensitive).
_CAUSAL_PATTERNS = [
    (phrase, re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE))
    for phrase in CAUSAL_PHRASES
]


def _scan_causal(text, where, findings):
    if not isinstance(text, str) or not text:
        return
    for phrase, pat in _CAUSAL_PATTERNS:
        if pat.search(text):
            findings.append(Finding(
                "causation-language", SEVERITY["causation-language"],
                f"banned causal phrase {phrase!r} found. A correlation is a fact; an "
                "explanation is prose. State what the data shows, not why.",
                where,
            ))


def _check_causation(bundle, findings):
    _scan_causal(bundle.get("dek"), "dek", findings)
    _scan_causal(bundle.get("finding"), "finding", findings)
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    for i, vis in enumerate(visuals):
        if isinstance(vis, dict):
            _scan_causal(vis.get("caption"), f"visuals[{i}].caption", findings)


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

    # Check 3: causation lint over dek/finding/captions.
    _check_causation(bundle, findings)

    # Check 2: hypothesis before correlation.
    _check_hypothesis_before_correlation(bundle, findings)

    # Checks 1, 4, 5: per-visual stat verification / robustness / n-consistency.
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    for i, vis in enumerate(visuals):
        if isinstance(vis, dict):
            _check_stats_per_visual(bundle, vis, f"visuals[{i}].stats", findings)

    return findings


def pearson_source():
    """Diagnostic: where the Pearson implementation came from (reuse vs replica)."""
    return _PEARSON_SOURCE
