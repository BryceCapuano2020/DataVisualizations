#!/usr/bin/env python3
"""render_lint.py — the agent-side RENDER-QUALITY lint for Story bundles.

A passing schema check and a passing integrity gate prove a bundle is structurally
valid and its numbers are real. Neither proves the charts will RENDER LEGIBLY. On live
runs the agent shipped a connected-scatter that auto-labeled all 57 year-points into "an
unreadable mess" and only caught it by eyeballing a browser screenshot — burning a
verify+rebuild cycle. This module is the cheap, deterministic preventive: it statically
inspects each visual's `vega_lite` spec TOGETHER WITH the rows of its referenced dataset
and flags the legibility tells BEFORE anything renders.

It is the render sibling of integrity.py (numbers) and critique.py (editorial). Same
Finding shape, same severity policy, same CLI, so the three feel uniform. It knows how
the frontend's enhanceSpec.ts upgrades a plain spec (a connected scatter gets a per-point
text label; a multi-series line/bar gets a color legend), so it predicts what the agent's
spec will actually look like once rendered, not just what the JSON literally says.

Public API (mirrors integrity.py / critique.py):

    findings = run_render_checks(bundle)   -> list[Finding]
    fatal    = [f for f in findings if f.is_fatal(strict)]

Each Finding has: .check, .severity ("warn"|"advisory"), .message, .where. Severity is
FIXED here (auditable in one place); --strict promotes warnings to fatal. Advisories are
pure coaching and are NEVER promoted.

CLI (mirrors submit.py / critique.py):

    python3 agent/render_lint.py [--strict] [--json] <bundle.json>

Exit codes:
    0  No fatal findings (clean, or only warnings/advisories without --strict).
    1  At least one fatal finding (only under --strict), or a usage/file/JSON error.

Stdlib only.
"""

import json
import sys


# ---------------------------------------------------------------------------
# POLICY — tune here. These thresholds mirror what the frontend (enhanceSpec.ts)
# and a human reader can actually take in.
# ---------------------------------------------------------------------------

# A line/point mark whose plotted rows imply a PER-POINT text label becomes an
# unreadable mess past this many points. The live failure was a 57-point connected
# scatter; 25 is a generous ceiling for legible per-point labeling.
POINT_LABEL_MAX = 25

# A nominal/ordinal color (or detail) series channel produces one legend swatch /
# one colored line per distinct value. Past this many the legend is unreadable and
# colors stop being distinguishable.
MAX_COLOR_SERIES = 8

# A plain point/circle/square scatter with this many points is dense but legible
# (no per-point labels) — only flag as a soft advisory past here, since overplotting
# (not labeling) is the concern.
SCATTER_OVERPLOT_ADVISORY = 400

# A point/threshold annotation within this fraction of the data span past a bound is
# treated as ON the data (a display-rounded peak/extreme label, e.g. 1.69 vs max 1.6881),
# not an orphan marker. Keeps the check from nagging a correctly-placed extreme label.
POINT_RANGE_EPS_FRAC = 0.01

SEVERITY = {
    "point-label-crowding": "warn",      # the 57-point case — the strong tell
    "too-many-series": "warn",           # unreadable legend / indistinct colors
    "annotation-out-of-range": "warn",   # orphan marker / axis stretched into empty space
    "scatter-overplot": "advisory",      # dense but not labeled — coaching only
    "bar-too-many-categories": "advisory",
}


class Finding:
    """A single render-lint result. Mirrors integrity.Finding / critique.Finding so the
    three checkers report uniformly. Fatality is decided at report time so --strict can
    promote warnings; advisories are never fatal."""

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
# Spec inspection helpers — these mirror submit.py / enhanceSpec.ts so the lint
# predicts the SAME mark/encoding the frontend will actually render.
# ---------------------------------------------------------------------------

def _mark_type(vega_lite):
    """Top-level mark type (string or {type}); peeks into the first layer/concat child
    of a composite spec. Same best-effort logic as submit.py's _mark_type."""
    if not isinstance(vega_lite, dict):
        return ""
    mark = vega_lite.get("mark")
    if isinstance(mark, str):
        return mark
    if isinstance(mark, dict) and isinstance(mark.get("type"), str):
        return mark["type"]
    for key in ("layer", "concat", "hconcat", "vconcat"):
        children = vega_lite.get(key)
        if isinstance(children, list):
            for child in children:
                mt = _mark_type(child)
                if mt:
                    return mt
    spec = vega_lite.get("spec")
    if isinstance(spec, dict):
        return _mark_type(spec)
    return ""


def _mark_dict(vega_lite):
    """The mark as a dict (so we can read flags like `point`, `text`), or {}."""
    m = vega_lite.get("mark") if isinstance(vega_lite, dict) else None
    return m if isinstance(m, dict) else {}


def _top_encoding(vega_lite):
    """The top-level encoding object, or {} (composite specs may not have one)."""
    enc = vega_lite.get("encoding") if isinstance(vega_lite, dict) else None
    return enc if isinstance(enc, dict) else {}


def _channel(enc, name):
    ch = enc.get(name) if isinstance(enc, dict) else None
    return ch if isinstance(ch, dict) else {}


def _has_text_layer(vega_lite):
    """Does the spec EXPLICITLY carry a text mark anywhere (a per-point label layer
    the agent authored)? Distinct from the implicit label enhanceSpec adds."""
    if not isinstance(vega_lite, dict):
        return False
    if _mark_type_is(vega_lite.get("mark"), "text"):
        return True
    for key in ("layer", "concat", "hconcat", "vconcat"):
        arr = vega_lite.get(key)
        if isinstance(arr, list) and any(_has_text_layer(c) for c in arr):
            return True
    spec = vega_lite.get("spec")
    if isinstance(spec, dict) and _has_text_layer(spec):
        return True
    return False


def _mark_type_is(mark, want):
    if isinstance(mark, str):
        return mark == want
    if isinstance(mark, dict):
        return mark.get("type") == want
    return False


def _is_connected_scatter(vega_lite):
    """Mirror enhanceSpec.isConnectedScatter: a LINE whose BOTH axes are quantitative
    and whose points are ordered by a time field (encoding.order, or a temporal
    detail). The frontend labels EVERY point with the order field -> the 57-point mess."""
    if _mark_type(vega_lite) != "line":
        return False
    enc = _top_encoding(vega_lite)
    x, y = _channel(enc, "x"), _channel(enc, "y")
    both_quant = x.get("type") == "quantitative" and y.get("type") == "quantitative"
    order = _channel(enc, "order")
    detail = _channel(enc, "detail")
    order_field = order.get("field") or (detail.get("field") if detail.get("type") == "temporal" else None)
    return bool(both_quant and order_field)


# ---------------------------------------------------------------------------
# Dataset access.
# ---------------------------------------------------------------------------

def _dataset_by_id(bundle, ds_id):
    for ds in bundle.get("datasets", []) if isinstance(bundle.get("datasets"), list) else []:
        if isinstance(ds, dict) and ds.get("id") == ds_id:
            return ds
    return None


def _rows(ds):
    return ds.get("rows", []) if isinstance(ds, dict) and isinstance(ds.get("rows"), list) else []


def _coerce_number(v):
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


def _column_numeric_range(ds, field):
    """(min, max) over the numeric values of `field`, or None if no numeric values."""
    vals = []
    for r in _rows(ds):
        if isinstance(r, dict) and field in r:
            n = _coerce_number(r[field])
            if n is not None:
                vals.append(n)
    if not vals:
        return None
    return min(vals), max(vals)


def _column_value_set(ds, field):
    """Distinct raw (string-coerced) values of `field` over the rows — for matching a
    literal annotation coordinate against an ordinal/temporal axis."""
    out = set()
    for r in _rows(ds):
        if isinstance(r, dict) and field in r and r[field] is not None:
            out.add(str(r[field]))
    return out


# ---------------------------------------------------------------------------
# Check 1: point-label crowding (the 57-point connected-scatter case).
# ---------------------------------------------------------------------------

def _check_point_label_crowding(bundle, vis, where, findings):
    vl = vis.get("vega_lite")
    if not isinstance(vl, dict):
        return
    ds = _dataset_by_id(bundle, vis.get("dataset_id"))
    n_rows = len(_rows(ds))
    if n_rows == 0:
        return

    mt = _mark_type(vl)
    connected = _is_connected_scatter(vl)
    # Per-point text is IMPLIED when:
    #  - the frontend will label a connected scatter's every point (enhanceSpec), OR
    #  - the agent authored an explicit text-mark layer over a point/line spec.
    author_text_layer = _has_text_layer(vl) and mt in ("line", "point", "circle", "square")
    implied = connected or author_text_layer
    if not implied:
        return
    if n_rows <= POINT_LABEL_MAX:
        return

    kind = "connected scatter" if connected else f"{mt} chart with a text-label layer"
    reason = (
        "the frontend auto-labels every point of a connected scatter with its order/time "
        "value" if connected else "it carries a per-point text-label layer"
    )
    findings.append(Finding(
        "point-label-crowding", SEVERITY["point-label-crowding"],
        f"{kind} plotting {n_rows} points where {reason} — that many point labels overlap "
        f"into an unreadable mess (the threshold is {POINT_LABEL_MAX}). Thin the labeled "
        f"points: label only a few anchors (first/last/turning-point years) via explicit "
        f"`annotations`, sample to every Nth point, or split the series. A static check "
        f"now beats catching it in a browser screenshot later.",
        where,
    ))


# ---------------------------------------------------------------------------
# Check 2: too many color/category series.
# ---------------------------------------------------------------------------

def _check_too_many_series(bundle, vis, where, findings):
    vl = vis.get("vega_lite")
    if not isinstance(vl, dict):
        return
    enc = _top_encoding(vl)
    # The series channel is color (legend) or detail (distinct lines). Only nominal/
    # ordinal series crowd a legend; a quantitative color is a continuous scale (fine).
    for ch_name in ("color", "detail"):
        ch = _channel(enc, ch_name)
        field = ch.get("field")
        if not isinstance(field, str) or not field:
            continue
        ctype = ch.get("type")
        if ch_name == "color" and ctype not in ("nominal", "ordinal", None):
            continue  # quantitative/temporal color = continuous scale, not a legend list
        ds = _dataset_by_id(bundle, vis.get("dataset_id"))
        distinct = len(_column_value_set(ds, field))
        if distinct > MAX_COLOR_SERIES:
            findings.append(Finding(
                "too-many-series", SEVERITY["too-many-series"],
                f"{ch_name} series field {field!r} has {distinct} distinct categories "
                f"(> {MAX_COLOR_SERIES}). That many colored series make an unreadable "
                f"legend and indistinguishable line/point colors. Keep it to the top "
                f"~{MAX_COLOR_SERIES} (group the long tail into 'Other'), facet into small "
                f"multiples, or switch to a heatmap where many categories read.",
                where,
            ))
            return  # one finding per visual is enough


# ---------------------------------------------------------------------------
# Check 3: annotation coordinate out of the plotted data range.
# ---------------------------------------------------------------------------

def _axis_field(vis, axis):
    """The dataset column encoded on the given positional axis ('x' or 'y'), or None."""
    enc = _top_encoding(vis.get("vega_lite", {}))
    ch = _channel(enc, axis)
    f = ch.get("field")
    return f if isinstance(f, str) and f else None


def _check_annotation_range(bundle, vis, where, findings):
    annotations = vis.get("annotations")
    if not isinstance(annotations, list) or not annotations:
        return
    ds = _dataset_by_id(bundle, vis.get("dataset_id"))
    if ds is None:
        return
    x_field = _axis_field(vis, "x")
    y_field = _axis_field(vis, "y")

    for i, ann in enumerate(annotations):
        if not isinstance(ann, dict):
            continue
        atype = ann.get("type")
        loc = f"{where}.annotations[{i}]"
        # point: literal (x, y); threshold/band: a single axis value/start/end.
        if atype == "point":
            _flag_coord_if_oob(ds, x_field, ann.get("x"), "x", atype, loc, findings)
            _flag_coord_if_oob(ds, y_field, ann.get("y"), "y", atype, loc, findings)
        elif atype in ("x-threshold", "x-band", "y-threshold", "y-band"):
            axis = atype[0]  # 'x' or 'y'
            field = x_field if axis == "x" else y_field
            if atype.endswith("threshold"):
                # A threshold is a REFERENCE line (a target/goal, a record level) that
                # legitimately sits outside the current data — e.g. an SDG target the
                # series hasn't reached. Treat it like a band edge: allow up to one data
                # span of overhang, only flag a line stranded absurdly far off-axis.
                _flag_coord_if_oob(ds, field, ann.get("value"), axis, atype, loc, findings,
                                   band_edge="value")
            else:  # band: start/end
                _flag_coord_if_oob(ds, field, ann.get("start"), axis, atype, loc, findings,
                                   band_edge="start")
                _flag_coord_if_oob(ds, field, ann.get("end"), axis, atype, loc, findings,
                                   band_edge="end")


def _flag_coord_if_oob(ds, field, coord, axis, atype, where, findings, band_edge=None):
    """Flag a literal annotation coordinate that falls OUTSIDE the plotted range of the
    referenced column. Numeric coords are checked against [min,max]; string coords
    against the set of values present on an ordinal/temporal axis."""
    if coord is None or field is None:
        return
    # Bands legitimately extend a little past the data to shade an open-ended era — a
    # band edge AT/just beyond the boundary is normal. We only flag a band edge that is
    # FAR outside (more than the data span beyond an end), and a point/threshold that is
    # strictly outside the data range.
    num = _coerce_number(coord)
    if num is not None:
        rng = _column_numeric_range(ds, field)
        if rng is None:
            return
        lo, hi = rng
        span = (hi - lo) or 1.0
        if band_edge:
            # Allow up to one full data-span of overhang for a band edge / reference line.
            # A band/threshold that overhangs modestly is normal (shading an era, marking
            # an unmet target); only flag one stranded absurdly far off-axis.
            if num < lo - span or num > hi + span:
                part = "" if band_edge == "value" else f" {band_edge}"
                findings.append(Finding(
                    "annotation-out-of-range", SEVERITY["annotation-out-of-range"],
                    f"{atype}{part} {axis}={coord} is far outside the plotted "
                    f"{field!r} range [{lo:g}, {hi:g}] — it stretches the {axis}-axis into "
                    f"empty space. Clamp it to near the data extent.",
                    where,
                ))
        else:
            # Allow a small tolerance (1% of the data span) past a bound: an annotation
            # labelling a peak/extreme is often a display-rounded copy of the max/min value
            # (e.g. 1.69 vs an actual max of 1.6881), which sits ON the data, not stranded
            # off-axis. Only flag a coordinate meaningfully outside the plotted range.
            eps = span * POINT_RANGE_EPS_FRAC
            if num < lo - eps or num > hi + eps:
                findings.append(Finding(
                    "annotation-out-of-range", SEVERITY["annotation-out-of-range"],
                    f"{atype} {axis}={coord} is outside the plotted {field!r} range "
                    f"[{lo:g}, {hi:g}] — it renders an orphan marker and stretches the "
                    f"{axis}-axis into empty space. Move it onto a real data coordinate "
                    f"inside the range, or drop it.",
                    where,
                ))
        return
    # Non-numeric (ordinal/temporal) coordinate: must be a value present in the column.
    values = _column_value_set(ds, field)
    if values and str(coord) not in values:
        sample = sorted(values)[:4]
        findings.append(Finding(
            "annotation-out-of-range", SEVERITY["annotation-out-of-range"],
            f"{atype} {axis}={coord!r} is not a value present in {field!r} (e.g. "
            f"{sample}…) — an ordinal/temporal annotation must sit on an existing "
            f"category/period, or it renders off-axis. Use a value the data contains.",
            where,
        ))


# ---------------------------------------------------------------------------
# Check 4: scatter overplot (advisory) + bar category count (advisory).
# ---------------------------------------------------------------------------

def _check_scatter_overplot(bundle, vis, where, findings):
    vl = vis.get("vega_lite")
    if not isinstance(vl, dict):
        return
    if _mark_type(vl) not in ("point", "circle", "square"):
        return
    if _is_connected_scatter(vl):
        return  # handled by the crowding check
    ds = _dataset_by_id(bundle, vis.get("dataset_id"))
    n = len(_rows(ds))
    if n > SCATTER_OVERPLOT_ADVISORY:
        findings.append(Finding(
            "scatter-overplot", SEVERITY["scatter-overplot"],
            f"scatter plots {n} points (> {SCATTER_OVERPLOT_ADVISORY}) — dense enough to "
            f"overplot into a blob. Consider lowering opacity, sizing points down, or a "
            f"2D density/heatmap if the cloud hides structure. (Advisory: legible, just "
            f"dense.)",
            where,
        ))


def _check_bar_categories(bundle, vis, where, findings):
    vl = vis.get("vega_lite")
    if not isinstance(vl, dict) or _mark_type(vl) != "bar":
        return
    enc = _top_encoding(vl)
    # The categorical axis of a bar chart (nominal/ordinal x or y).
    for axis in ("x", "y"):
        ch = _channel(enc, axis)
        if ch.get("type") in ("nominal", "ordinal") and isinstance(ch.get("field"), str):
            ds = _dataset_by_id(bundle, vis.get("dataset_id"))
            n_cat = len(_column_value_set(ds, ch["field"]))
            if n_cat > 30:
                findings.append(Finding(
                    "bar-too-many-categories", SEVERITY["bar-too-many-categories"],
                    f"bar chart has {n_cat} categories on {ch['field']!r} (> 30) — the bars "
                    f"and their labels get hair-thin/illegible. Show the top N, or rotate "
                    f"to a horizontal bar / lollipop. (Advisory.)",
                    where,
                ))
                return


# ---------------------------------------------------------------------------
# Entry point.
# ---------------------------------------------------------------------------

def run_render_checks(bundle):
    """Run all render-quality checks over a (structurally-valid) bundle. Returns
    list[Finding]. Severity per the SEVERITY table; callers decide blocking via
    Finding.is_fatal(strict). A clean, legible story yields nothing."""
    findings = []
    if not isinstance(bundle, dict):
        return findings
    visuals = bundle.get("visuals") if isinstance(bundle.get("visuals"), list) else []
    for i, vis in enumerate(visuals):
        if not isinstance(vis, dict):
            continue
        where = f"visuals[{i}]"
        _check_point_label_crowding(bundle, vis, where, findings)
        _check_too_many_series(bundle, vis, where, findings)
        _check_annotation_range(bundle, vis, where, findings)
        _check_scatter_overplot(bundle, vis, where, findings)
        _check_bar_categories(bundle, vis, where, findings)
    return findings


# ---------------------------------------------------------------------------
# CLI / reporting (mirrors critique.py).
# ---------------------------------------------------------------------------

def _print_report(findings, strict):
    fatal = [f for f in findings if f.is_fatal(strict)]
    warn = [f for f in findings if f.severity == "warn" and not f.is_fatal(strict)]
    advisory = [f for f in findings if f.severity == "advisory"]

    print("RENDER-QUALITY LINT (legibility before render)")
    print("  Catches point-label crowding, too-many-series legends, and out-of-range annotations.")
    if not findings:
        print("  Clean — no render-legibility tells. Charts should draw legibly.")
        return

    if fatal:
        print(f"\n  {len(fatal)} fatal finding(s) (--strict promoted warnings):\n")
        for f in fatal:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    x [{f.check}]{loc}: {f.message}")
    remaining_warn = warn if not strict else []
    if remaining_warn:
        print(f"\n  {len(remaining_warn)} warning(s) (use --strict to promote to fatal):\n")
        for f in remaining_warn:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    ! [{f.check}]{loc}: {f.message}")
    if advisory:
        print(f"\n  {len(advisory)} advisory note(s) (coaching; never block):\n")
        for f in advisory:
            loc = f" @ {f.where}" if f.where else ""
            print(f"    ~ [{f.check}]{loc}: {f.message}")


def main():
    args = sys.argv[1:]
    strict = "--strict" in args
    as_json = "--json" in args
    args = [a for a in args if a not in ("--strict", "--json")]

    if not args:
        print(__doc__)
        sys.exit(1)

    bundle_path = args[0]
    try:
        with open(bundle_path, "r", encoding="utf-8") as f:
            bundle = json.load(f)
    except FileNotFoundError:
        print(f"ERROR: bundle file not found: {bundle_path}", file=sys.stderr)
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"ERROR: invalid JSON in {bundle_path}: {e}", file=sys.stderr)
        sys.exit(1)

    findings = run_render_checks(bundle)

    if as_json:
        payload = {
            "bundle": bundle_path,
            "findings": [
                {"check": f.check, "severity": f.severity, "message": f.message,
                 "where": f.where, "fatal": f.is_fatal(strict)}
                for f in findings
            ],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(f"Render-linting: {bundle_path}\n")
        _print_report(findings, strict)

    fatal = [f for f in findings if f.is_fatal(strict)]
    if fatal:
        if not as_json:
            print(f"\nRENDER LINT: {len(fatal)} fatal finding(s) — fix before rendering.")
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
