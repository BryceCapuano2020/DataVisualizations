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

Each Finding has: .check, .severity ("fatal"|"warn"|"advisory"), .message, .where.
Severity is FIXED here (auditable in one place); --strict promotes warnings to fatal.
A "fatal" finding (a chart PROVABLY drawing nothing — empty data) always blocks, strict
or not, since it can never be legible. Advisories are pure coaching and NEVER promoted.

CLI (mirrors submit.py / critique.py):

    python3 core/render_lint.py [--strict] [--json] <bundle.json>

Exit codes:
    0  No fatal findings (clean, or only warnings/advisories without --strict).
    1  At least one fatal finding (only under --strict), or a usage/file/JSON error.

Stdlib only.
"""

import json
import math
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

# A LINEAR quantitative axis whose plotted column is strongly RIGHT-SKEWED crowds its tick
# labels into a few decades and squashes the mass near the origin (the live failure the
# journalist only caught by eyeballing a screenshot). We measure skew by the ratio of the
# column's max to its median (robust to a long upper tail): above this ratio a log scale reads
# far better. Tunable; ~20 means the largest value is 20x+ the typical one — a clear power-law
# tell (wealth/population/area). Only ever an advisory (a log axis is a judgement call, never
# forced), and only for strictly-positive columns (a log scale is undefined otherwise).
SKEW_LOG_SUGGEST_RATIO = 20.0
# Don't cry skew on a tiny sample — a handful of points can't crowd an axis meaningfully.
SKEW_MIN_POINTS = 5
# Marks whose quantitative position axis is a continuous scale a log can sensibly replace. A
# BAR is excluded on purpose: bars encode magnitude from a zero baseline, where a log axis
# distorts the length comparison and is bad practice — suggesting one there would be wrong.
SKEW_RELEVANT_MARKS = ("point", "circle", "square", "line", "area", "tick")

# A quantitative position channel that declares a PERCENT intent — either an axis
# `format:"%"` (Vega multiplies the datum by 100 for the tick/tooltip label) or
# `stack:"normalize"` (Vega treats each value as a 0–1 fraction of the group total) —
# is, BY CONVENTION HERE, asserting its column is a 0–1 fraction. If the plotted column
# actually carries values on a 0–100 percent scale (e.g. a "*_share" column at 43.53,
# 60.68) the "%" format renders nonsense (4353.000000%) and normalize double-scales. We
# flag any such channel whose plotted max exceeds this ceiling. 1.0 + a hair of slack
# absorbs a legitimately-1.0 fraction and float noise without admitting a 0–100 column.
PERCENT_FRACTION_MAX = 1.0 + 1e-9

SEVERITY = {
    "point-label-crowding": "warn",      # the 57-point case — the strong tell
    "too-many-series": "warn",           # unreadable legend / indistinct colors
    "annotation-out-of-range": "warn",   # orphan marker / axis stretched into empty space
    # An annotation whose own fields are malformed so the frontend (annotateSpec.ts) draws
    # NOTHING for it: unknown/missing type, a missing required field, a non-numeric coord on
    # a quantitative axis, or a zero/negative-width band. Shipped blind — the agent only sees
    # the missing layer in a browser. Block under --strict like annotation-out-of-range.
    "annotation-malformed": "warn",
    # An annotation that targets an axis the base spec lacks (a point needs BOTH x and y; an
    # x-* needs an x axis; a y-* needs a y axis) — annotateSpec.ts skips its layer entirely.
    # Exempt for maps (geoshape has no planar x/y axes and the frontend skips annotations).
    "annotation-no-axis": "warn",
    "scatter-overplot": "advisory",      # dense but not labeled — coaching only
    "bar-too-many-categories": "advisory",
    # A linear quantitative axis on a strongly right-skewed column — a log scale would read
    # better. Pure coaching (a log axis is a judgement call), so advisory and never promoted.
    "axis-skew-suggest-log": "advisory",
    # A quantitative channel wired as a 0–1 fraction (axis format:"%" or stack:"normalize")
    # whose plotted column is actually on a 0–100 percent scale — the "%" format renders a
    # garbage tooltip (e.g. 4353%) and normalize double-scales. A real data/convention bug
    # that ships blind to a browser, so warn (promoted to fatal under --strict) like the
    # other render-breakage tells, not a soft advisory.
    "percent-scale-mismatch": "warn",
    # A color/legend channel bound to a bare integer-string cluster field ("0", "1", "2")
    # with no human-readable cluster_label column in the dataset. The legend shows opaque
    # numbers instead of the profile names the caption describes — a reader-facing blind
    # spot. Use cluster_label (produced by the builder by default) for the color encoding.
    "typology-bare-cluster-legend": "warn",
    # A positional (x or y) encoding whose title is absent or equals the raw field name —
    # either missing entirely (Vega-Lite falls back to the column identifier) or set to a
    # bare snake_case token or an all-lowercase single word that is identical to the field
    # name. Reader sees "total", "country", "gdp_per_capita" on the axis label instead of
    # a human-readable title. Advisory (coaching), never promoted to warn/fatal.
    "axis-raw-field-title": "advisory",
    # A visual has no `title` field, or it is empty/whitespace-only. The title is the
    # short takeaway headline displayed above the chart; a missing one leaves the reader
    # without the editorial punchline. Warn (strict-fatal) — same tier as
    # percent-scale-mismatch / typology-bare-cluster-legend: a real reader-facing gap
    # that the agent should fix before publishing, not just a coaching nudge.
    "visual-missing-title": "warn",
    # The visual's `title` equals its `caption` (case/whitespace-insensitive). The two
    # fields serve different roles: title = short takeaway headline; caption = longer
    # explanatory prose. Identical content means the title adds no new information.
    "title-equals-caption": "warn",
    # The visual's title is suspiciously long for a short headline — more sentence than
    # takeaway. Advisory (coaching only, never promoted), like bar-too-many-categories /
    # scatter-overplot.
    "title-too-long": "advisory",
    # The visual's title is composed only of raw snake_case / all-lowercase field tokens —
    # the same tell as axis-raw-field-title. Mirrors that check's advisory severity.
    "title-raw-field-names": "advisory",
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


def _numeric_range(rows, field):
    """(min, max) over the numeric values of `field` across `rows`, or None."""
    vals = []
    for r in rows:
        if isinstance(r, dict) and field in r:
            n = _coerce_number(r[field])
            if n is not None:
                vals.append(n)
    if not vals:
        return None
    return min(vals), max(vals)


def _value_set(rows, field):
    """Distinct raw (string-coerced) values of `field` across `rows`."""
    out = set()
    for r in rows:
        if isinstance(r, dict) and field in r and r[field] is not None:
            out.add(str(r[field]))
    return out


def _column_numeric_range(ds, field):
    """(min, max) over the numeric values of `field`, or None if no numeric values."""
    return _numeric_range(_rows(ds), field)


def _column_value_set(ds, field):
    """Distinct raw (string-coerced) values of `field` over the rows — for matching a
    literal annotation coordinate against an ordinal/temporal axis."""
    return _value_set(_rows(ds), field)


# ---------------------------------------------------------------------------
# Vega-Lite `filter` transform simulation.
#
# The count/range checks below must reason about what ACTUALLY renders, not the
# raw dataset. A defiers chart ships ~189 rows but filters to |residual_z| >= 2,
# plotting ~11; counting raw rows cries wolf. We simulate `filter` transforms on
# the rows here. Non-filter transform entries (calculate/aggregate/fold/...) are
# passed through unchanged — only `filter` entries reduce rows.
#
# SAFETY: filter EXPRESSION strings are evaluated by a small, explicit tokenizer +
# recursive-descent parser over a fixed grammar (datum refs, numeric/string
# literals, comparisons, &&/||/!, parentheses, and abs()). There is NO eval/exec
# and no attribute/name lookup into Python — an unparseable expression raises
# _FilterUnsupported and the caller falls back to "filter present, not simulable"
# (count checks then SKIP, never a false positive).
# ---------------------------------------------------------------------------


class _FilterUnsupported(Exception):
    """Raised when a filter predicate cannot be fully/safely simulated. The caller
    treats the visual's effective rows as unknown and skips count-based warnings."""


def _transforms(vega_lite):
    t = vega_lite.get("transform") if isinstance(vega_lite, dict) else None
    return t if isinstance(t, list) else []


def _has_filter_transform(vega_lite):
    return any(isinstance(t, dict) and "filter" in t for t in _transforms(vega_lite))


# --- expression filter: tokenizer + recursive-descent parser ----------------

# Token kinds: NUM, STR, NAME (datum field path tail), FUNC ('abs'), and operators.
_TWO_CHAR_OPS = (">=", "<=", "==", "===", "!=", "!==", "&&", "||")


def _tokenize_expr(expr):
    toks = []
    i, n = 0, len(expr)
    while i < n:
        c = expr[i]
        if c.isspace():
            i += 1
            continue
        # three-char ops (===, !==) before two-char before one-char.
        if expr[i:i + 3] in ("===", "!=="):
            toks.append(("OP", "==" if expr[i:i + 3] == "===" else "!="))
            i += 3
            continue
        two = expr[i:i + 2]
        if two in _TWO_CHAR_OPS:
            mapped = {"&&": "&&", "||": "||", ">=": ">=", "<=": "<=",
                      "==": "==", "!=": "!="}[two]
            toks.append(("OP", mapped))
            i += 2
            continue
        if c in "()":
            toks.append(("LPAREN" if c == "(" else "RPAREN", c))
            i += 1
            continue
        if c in "<>!":
            toks.append(("OP", c))
            i += 1
            continue
        if c in "+-":
            # Sign on a numeric literal (e.g. <= -2). Not general arithmetic.
            toks.append(("SIGN", c))
            i += 1
            continue
        if c in "'\"":
            j = i + 1
            buf = []
            while j < n and expr[j] != c:
                if expr[j] == "\\" and j + 1 < n:
                    buf.append(expr[j + 1])
                    j += 2
                    continue
                buf.append(expr[j])
                j += 1
            if j >= n:
                raise _FilterUnsupported("unterminated string literal")
            toks.append(("STR", "".join(buf)))
            i = j + 1
            continue
        if c.isdigit() or (c == "." and i + 1 < n and expr[i + 1].isdigit()):
            j = i
            while j < n and (expr[j].isdigit() or expr[j] in ".eE+-"):
                # only consume +/- as part of an exponent
                if expr[j] in "+-" and (j == i or expr[j - 1] not in "eE"):
                    break
                j += 1
            tok = expr[i:j]
            try:
                float(tok)
            except ValueError:
                raise _FilterUnsupported(f"bad numeric literal {tok!r}")
            toks.append(("NUM", float(tok)))
            i = j
            continue
        if c.isalpha() or c == "_":
            j = i
            while j < n and (expr[j].isalnum() or expr[j] in "_."):
                j += 1
            word = expr[i:j]
            i = j
            if word == "datum":
                raise _FilterUnsupported("bare 'datum' without field path")
            if word.startswith("datum."):
                field = word[len("datum."):]
                # nested datum.a.b paths and trailing dots are not supported (rows are flat).
                if not field or "." in field:
                    raise _FilterUnsupported(f"unsupported datum path {word!r}")
                toks.append(("FIELD", field))
                continue
            if word == "abs":
                toks.append(("FUNC", "abs"))
                continue
            if word in ("true", "false"):
                toks.append(("BOOL", word == "true"))
                continue
            raise _FilterUnsupported(f"unknown identifier {word!r}")
        raise _FilterUnsupported(f"unexpected char {c!r}")
    return toks


class _ExprParser:
    """Recursive-descent parser building a tiny AST of tuples. Grammar (lowest→highest):
        or   := and ('||' and)*
        and  := unary ('&&' unary)*
        unary:= '!' unary | cmp
        cmp  := term (CMPOP term)?
        term := NUM | STR | BOOL | FIELD | 'abs' '(' or ')' | '(' or ')'
    """

    _CMP = (">", ">=", "<", "<=", "==", "!=")

    def __init__(self, toks):
        self.toks = toks
        self.pos = 0

    def _peek(self):
        return self.toks[self.pos] if self.pos < len(self.toks) else (None, None)

    def _next(self):
        t = self._peek()
        self.pos += 1
        return t

    def parse(self):
        node = self._or()
        if self.pos != len(self.toks):
            raise _FilterUnsupported("trailing tokens in expression")
        return node

    def _or(self):
        node = self._and()
        while self._peek() == ("OP", "||"):
            self._next()
            node = ("or", node, self._and())
        return node

    def _and(self):
        node = self._unary()
        while self._peek() == ("OP", "&&"):
            self._next()
            node = ("and", node, self._unary())
        return node

    def _unary(self):
        if self._peek() == ("OP", "!"):
            self._next()
            return ("not", self._unary())
        return self._cmp()

    def _cmp(self):
        left = self._term()
        kind, val = self._peek()
        if kind == "OP" and val in self._CMP:
            self._next()
            right = self._term()
            return ("cmp", val, left, right)
        return left

    def _term(self):
        kind, val = self._next()
        if kind == "SIGN":
            # Signed numeric literal only (e.g. -2). A sign before anything else is invalid.
            nk, nv = self._next()
            if nk != "NUM":
                raise _FilterUnsupported("sign not applied to a numeric literal")
            return ("num", -nv if val == "-" else nv)
        if kind == "NUM":
            return ("num", val)
        if kind == "STR":
            return ("str", val)
        if kind == "BOOL":
            return ("bool", val)
        if kind == "FIELD":
            return ("field", val)
        if kind == "FUNC" and val == "abs":
            if self._next()[0] != "LPAREN":
                raise _FilterUnsupported("abs without '('")
            inner = self._or()
            if self._next()[0] != "RPAREN":
                raise _FilterUnsupported("abs without ')'")
            return ("abs", inner)
        if kind == "LPAREN":
            inner = self._or()
            if self._next()[0] != "RPAREN":
                raise _FilterUnsupported("unbalanced ')'")
            return inner
        raise _FilterUnsupported(f"unexpected token {(kind, val)!r}")


def _parse_filter_expr(expr):
    """Parse a Vega-Lite filter expression string into a safe AST, or raise
    _FilterUnsupported. Parsing happens once per visual (not per row)."""
    if not isinstance(expr, str) or not expr.strip():
        raise _FilterUnsupported("empty expression")
    return _ExprParser(_tokenize_expr(expr)).parse()


def _eval_expr(node, row):
    """Evaluate a parsed expression AST against a single row (dict). Returns a Python
    bool for boolean nodes, or a (value, is_numeric) pair for value nodes — handled
    inline by the comparison logic."""
    tag = node[0]
    if tag == "or":
        return _eval_expr(node[1], row) or _eval_expr(node[2], row)
    if tag == "and":
        return _eval_expr(node[1], row) and _eval_expr(node[2], row)
    if tag == "not":
        return not _eval_expr(node[1], row)
    if tag == "bool":
        return node[1]
    if tag == "cmp":
        return _eval_cmp(node[1], node[2], node[3], row)
    # A bare value node used as a boolean (e.g. `datum.flag`): truthiness of the value.
    val, _ = _eval_value(node, row)
    return bool(val)


def _eval_value(node, row):
    """Evaluate a value node to (python_value, is_numeric). Missing fields -> (None, False)."""
    tag = node[0]
    if tag == "num":
        return node[1], True
    if tag == "str":
        return node[1], False
    if tag == "bool":
        return node[1], False
    if tag == "field":
        raw = row.get(node[1]) if isinstance(row, dict) else None
        if raw is None:
            return None, False
        num = _coerce_number(raw)
        if num is not None:
            return num, True
        return raw, False
    if tag == "abs":
        val, is_num = _eval_value(node[1], row)
        if val is None or not is_num:
            return None, False
        return abs(val), True
    # A boolean sub-expression used as a value (e.g. inside abs of a comparison) is
    # not meaningful; treat as unsupported rather than guessing.
    raise _FilterUnsupported("boolean expression used as a value")


def _eval_cmp(op, left_node, right_node, row):
    lval, lnum = _eval_value(left_node, row)
    rval, rnum = _eval_value(right_node, row)
    # Missing/None operand: comparison does not satisfy (except != where unknown!=x is
    # genuinely true, but to stay conservative we treat any None side as not-satisfied;
    # a filtered-IN row needs a real value).
    if lval is None or rval is None:
        return False
    if lnum and rnum:
        a, b = float(lval), float(rval)
    else:
        a, b = str(lval), str(rval)
    if op == ">":
        return a > b
    if op == ">=":
        return a >= b
    if op == "<":
        return a < b
    if op == "<=":
        return a <= b
    if op == "==":
        return a == b
    if op == "!=":
        return a != b
    raise _FilterUnsupported(f"unknown comparison {op!r}")


# --- field / compound predicate objects -------------------------------------

def _eval_field_predicate(pred, row):
    """Evaluate a Vega-Lite predicate OBJECT against a row. Supports field predicates
    (equal/range/oneOf/lt/lte/gt/gte/valid) and compound and/or/not. Raises
    _FilterUnsupported for any shape we don't model."""
    if not isinstance(pred, dict):
        raise _FilterUnsupported("predicate is not an object")

    if "and" in pred:
        members = pred["and"]
        if not isinstance(members, list):
            raise _FilterUnsupported("'and' is not a list")
        return all(_eval_predicate(m, row) for m in members)
    if "or" in pred:
        members = pred["or"]
        if not isinstance(members, list):
            raise _FilterUnsupported("'or' is not a list")
        return any(_eval_predicate(m, row) for m in members)
    if "not" in pred:
        return not _eval_predicate(pred["not"], row)

    field = pred.get("field")
    if not isinstance(field, str) or not field:
        raise _FilterUnsupported("field predicate without a 'field'")
    raw = row.get(field) if isinstance(row, dict) else None

    if "valid" in pred:
        want = pred["valid"]
        # `valid` = present, non-null, and (if a float) finite. Non-float scalars and
        # numeric strings count as valid when present.
        if isinstance(raw, float):
            is_valid = math.isfinite(raw)
        else:
            is_valid = raw is not None
        return is_valid if want else not is_valid

    if "equal" in pred:
        return _scalar_eq(raw, pred["equal"])
    if "oneOf" in pred:
        opts = pred["oneOf"]
        if not isinstance(opts, list):
            raise _FilterUnsupported("'oneOf' is not a list")
        return any(_scalar_eq(raw, o) for o in opts)
    if "range" in pred:
        rng = pred["range"]
        if not isinstance(rng, list) or len(rng) != 2:
            raise _FilterUnsupported("'range' must be a 2-element list")
        return _in_range(raw, rng[0], rng[1])
    for key, op in (("lt", "<"), ("lte", "<="), ("gt", ">"), ("gte", ">=")):
        if key in pred:
            return _scalar_cmp(raw, op, pred[key])

    raise _FilterUnsupported(f"unsupported field predicate keys {sorted(pred.keys())!r}")


def _eval_predicate(pred, row):
    """Evaluate a predicate that may be an expression string OR a predicate object."""
    if isinstance(pred, str):
        return _eval_expr(_parse_filter_expr(pred), row)
    return _eval_field_predicate(pred, row)


def _scalar_eq(raw, target):
    if raw is None:
        return False
    rn, tn = _coerce_number(raw), _coerce_number(target)
    if rn is not None and tn is not None:
        return rn == tn
    return str(raw) == str(target)


def _scalar_cmp(raw, op, target):
    if raw is None:
        return False
    rn, tn = _coerce_number(raw), _coerce_number(target)
    if rn is not None and tn is not None:
        a, b = rn, tn
    else:
        a, b = str(raw), str(target)
    if op == "<":
        return a < b
    if op == "<=":
        return a <= b
    if op == ">":
        return a > b
    if op == ">=":
        return a >= b
    raise _FilterUnsupported(f"unknown op {op!r}")


def _in_range(raw, lo, hi):
    """Inclusive range; a null bound is open on that side."""
    if raw is None:
        return False
    rn = _coerce_number(raw)
    if rn is not None and (lo is None or _coerce_number(lo) is not None) and \
            (hi is None or _coerce_number(hi) is not None):
        if lo is not None and rn < _coerce_number(lo):
            return False
        if hi is not None and rn > _coerce_number(hi):
            return False
        return True
    # Non-numeric: string-compare against any provided bound.
    s = str(raw)
    if lo is not None and s < str(lo):
        return False
    if hi is not None and s > str(hi):
        return False
    return True


def _apply_filters(rows, vega_lite):
    """Return the rows that survive every `filter` transform in `vega_lite`. Raises
    _FilterUnsupported if any filter predicate cannot be fully simulated.

    For expression-string filters, the AST is parsed ONCE up front (failing fast on an
    unsupported expression) and then evaluated per row."""
    surviving = rows
    for t in _transforms(vega_lite):
        if not isinstance(t, dict) or "filter" not in t:
            continue  # calculate/aggregate/fold/etc. — pass rows through unchanged.
        pred = t["filter"]
        if isinstance(pred, str):
            ast = _parse_filter_expr(pred)  # raises _FilterUnsupported up front
            surviving = [r for r in surviving
                         if isinstance(r, dict) and _eval_expr(ast, r)]
        else:
            # Field/compound object: a malformed member raises before we trust a count.
            for r in surviving:
                if isinstance(r, dict):
                    _eval_field_predicate(pred, r)  # probe shape on first applicable row
                break
            surviving = [r for r in surviving
                         if isinstance(r, dict) and _eval_field_predicate(pred, r)]
    return surviving


def _effective_rows(ds, vega_lite):
    """The rows that ACTUALLY render for this visual, accounting for `filter` transforms.

    Returns (rows, simulable):
      - No filter transform present -> (full rows, True): behavior unchanged.
      - All filters simulable        -> (filtered rows, True): count/range against these.
      - A filter present but NOT fully simulable -> (full rows, False): the caller must
        SKIP count-based warnings (we cannot prove crowding -> no false positive)."""
    rows = _rows(ds)
    if not _has_filter_transform(vega_lite):
        return rows, True
    try:
        return _apply_filters(rows, vega_lite), True
    except _FilterUnsupported:
        return rows, False


def _effective_value_set(ds, vega_lite, field):
    """(distinct value set, simulable) for `field` over the effective (filtered) rows."""
    rows, simulable = _effective_rows(ds, vega_lite)
    return _value_set(rows, field), simulable


def _effective_numeric_range(ds, vega_lite, field):
    """((min,max) or None, simulable) for `field` over the effective (filtered) rows."""
    rows, simulable = _effective_rows(ds, vega_lite)
    return _numeric_range(rows, field), simulable


def _effective_numeric_values(ds, vega_lite, field):
    """(numeric values list, simulable) for `field` over the effective (filtered) rows —
    the full column (not just its range), so a caller can compute a median/skew."""
    rows, simulable = _effective_rows(ds, vega_lite)
    vals = []
    for r in rows:
        if isinstance(r, dict) and field in r:
            n = _coerce_number(r[field])
            if n is not None:
                vals.append(n)
    return vals, simulable


# ---------------------------------------------------------------------------
# Check 1: point-label crowding (the 57-point connected-scatter case).
# ---------------------------------------------------------------------------

def _check_point_label_crowding(bundle, vis, where, findings):
    vl = vis.get("vega_lite")
    if not isinstance(vl, dict):
        return
    ds = _dataset_by_id(bundle, vis.get("dataset_id"))
    rows, simulable = _effective_rows(ds, vl)
    if not simulable:
        return  # filter present but not simulable — can't prove crowding, skip.
    n_rows = len(rows)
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
        values, simulable = _effective_value_set(ds, vl, field)
        if not simulable:
            # A filter is present but not fully simulable — we can't prove the legend
            # crowds, so don't cry wolf. Note it as advisory (matching existing style).
            findings.append(Finding(
                "too-many-series", "advisory",
                f"{ch_name} series field {field!r} sits behind a filter transform this "
                f"lint can't simulate, so the rendered category count is unknown — "
                f"skipping the crowding check. Eyeball the legend on verify.",
                where,
            ))
            return
        distinct = len(values)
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


def _axis_type(vis, axis):
    """The Vega-Lite type of the positional axis ('x'/'y') encoding — 'quantitative',
    'temporal', 'ordinal', 'nominal' — or None if that axis is unencoded. Mirrors how
    annotateSpec.ts reads the base encoding's `type` to decide coerce() behaviour
    (numbers on quantitative, strings elsewhere). Defaults a typeless-but-present
    channel to 'quantitative', matching readAxes()' `enc.x.type ?? 'quantitative'`."""
    enc = _top_encoding(vis.get("vega_lite", {}))
    ch = _channel(enc, axis)
    if not isinstance(ch.get("field"), str) or not ch.get("field"):
        return None
    t = ch.get("type")
    return t if isinstance(t, str) and t else "quantitative"


def _is_geoshape(vega_lite):
    """A map visual: a geoshape mark, or a spec carrying a latitude/longitude/geoshape
    encoding. Such a chart has no planar x/y axes, so annotateSpec.ts skips annotations
    on it — the well-formedness check must NOT fire axis-presence warnings for maps."""
    if not isinstance(vega_lite, dict):
        return False
    if _mark_type(vega_lite) == "geoshape":
        return True
    enc = _top_encoding(vega_lite)
    if any(k in enc for k in ("latitude", "longitude", "geoshape")):
        return True
    for key in ("layer", "concat", "hconcat", "vconcat"):
        children = vega_lite.get(key)
        if isinstance(children, list) and any(
            isinstance(c, dict) and _is_geoshape(c) for c in children
        ):
            return True
    spec = vega_lite.get("spec")
    if isinstance(spec, dict) and _is_geoshape(spec):
        return True
    return False


def _check_annotation_range(bundle, vis, where, findings):
    annotations = vis.get("annotations")
    if not isinstance(annotations, list) or not annotations:
        return
    ds = _dataset_by_id(bundle, vis.get("dataset_id"))
    if ds is None:
        return
    x_field = _axis_field(vis, "x")
    y_field = _axis_field(vis, "y")
    # Validate annotation coordinates against the ACTUALLY-PLOTTED range — i.e. the rows
    # surviving the visual's `filter` transforms. (If a filter can't be simulated we fall
    # back to the full rows; an out-of-range annotation is a real authoring error either
    # way, and the full range is the looser/safer bound.)
    rows, _ = _effective_rows(ds, vis.get("vega_lite"))

    for i, ann in enumerate(annotations):
        if not isinstance(ann, dict):
            continue
        atype = ann.get("type")
        loc = f"{where}.annotations[{i}]"
        # point: literal (x, y); threshold/band: a single axis value/start/end.
        if atype == "point":
            _flag_coord_if_oob(rows, x_field, ann.get("x"), "x", atype, loc, findings)
            _flag_coord_if_oob(rows, y_field, ann.get("y"), "y", atype, loc, findings)
        elif atype in ("x-threshold", "x-band", "y-threshold", "y-band"):
            axis = atype[0]  # 'x' or 'y'
            field = x_field if axis == "x" else y_field
            if atype.endswith("threshold"):
                # A threshold is a REFERENCE line (a target/goal, a record level) that
                # legitimately sits outside the current data — e.g. an SDG target the
                # series hasn't reached. Treat it like a band edge: allow up to one data
                # span of overhang, only flag a line stranded absurdly far off-axis.
                _flag_coord_if_oob(rows, field, ann.get("value"), axis, atype, loc, findings,
                                   band_edge="value")
            else:  # band: start/end
                _flag_coord_if_oob(rows, field, ann.get("start"), axis, atype, loc, findings,
                                   band_edge="start")
                _flag_coord_if_oob(rows, field, ann.get("end"), axis, atype, loc, findings,
                                   band_edge="end")


def _flag_coord_if_oob(rows, field, coord, axis, atype, where, findings, band_edge=None):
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
        rng = _numeric_range(rows, field)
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
    values = _value_set(rows, field)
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
# Check 3b: annotation WELL-FORMEDNESS — does each annotation carry the fields it
# needs to actually DRAW? This mirrors the frontend contract in annotateSpec.ts:
# buildAnnotationLayers switches on `type` and only emits a layer when the required
# coordinate fields are present AND the targeted base axis exists; coerce() further
# requires a finite number when that axis is quantitative (a non-coercible string
# stays a string and Vega plots nothing). The agent ships annotations blind, so this
# static check catches a silently-non-drawing annotation BEFORE a browser verify.
#
# Kept SEPARATE from the range check (above) so a missing-field/no-axis finding never
# conflates with an out-of-range finding. Two codes:
#   annotation-malformed : unknown/missing type, missing required field, non-numeric
#                          coord on a quantitative axis, zero/negative-width band.
#   annotation-no-axis   : annotation targets an axis the base spec lacks (exempt for
#                          maps, which annotateSpec.ts skips wholesale).
# ---------------------------------------------------------------------------

# Required coordinate fields per annotation type (mirrors annotateSpec.ts). `text` is
# listed for point separately because it carries the extra non-empty-string rule.
_ANN_TYPES = ("point", "x-threshold", "y-threshold", "x-band", "y-band")


def _ann_field_missing(ann, key):
    """A required field is missing when absent OR null (annotateSpec.ts treats both the
    same — `a.x`/`a.value`/`a.start` being null produces no usable coordinate)."""
    return ann.get(key) is None


def _check_annotation_wellformed(bundle, vis, where, findings):
    annotations = vis.get("annotations")
    if not isinstance(annotations, list) or not annotations:
        return
    vl = vis.get("vega_lite")
    # Axis presence/type come from the SAME base encoding annotateSpec.ts reads. A map
    # (geoshape) has no planar x/y axes and the frontend skips its annotations entirely,
    # so axis-presence/numeric checks are exempt there (unknown-type / missing-field are
    # still meaningful and stay on).
    is_map = _is_geoshape(vl)
    x_type = None if is_map else _axis_type(vis, "x")
    y_type = None if is_map else _axis_type(vis, "y")
    has_x = x_type is not None
    has_y = y_type is not None

    for i, ann in enumerate(annotations):
        if not isinstance(ann, dict):
            continue
        loc = f"{where}.annotations[{i}]"
        atype = ann.get("type")

        # (1) Unknown / missing type -> annotateSpec.ts' switch has no case -> no layer.
        if atype not in _ANN_TYPES:
            findings.append(Finding(
                "annotation-malformed", SEVERITY["annotation-malformed"],
                f"annotation has type {atype!r}, which is not one of {list(_ANN_TYPES)} — "
                f"the frontend has no case for it and draws nothing. Use a supported type.",
                loc,
            ))
            continue

        # (2) Missing required field(s). (3) Numeric-where-quantitative for each coord.
        if atype == "point":
            for key, ax_type in (("x", x_type), ("y", y_type)):
                if _ann_field_missing(ann, key):
                    findings.append(Finding(
                        "annotation-malformed", SEVERITY["annotation-malformed"],
                        f"point annotation is missing required field {key!r} (null/absent) "
                        f"— without both x and y the frontend draws no marker.",
                        loc,
                    ))
                else:
                    _flag_non_numeric_on_quant(ann.get(key), ax_type, atype, key, loc, findings)
            text = ann.get("text")
            if not isinstance(text, str) or not text.strip():
                findings.append(Finding(
                    "annotation-malformed", SEVERITY["annotation-malformed"],
                    f"point annotation is missing a non-empty {('text')!r} string "
                    f"(got {text!r}) — the label layer renders blank.",
                    loc,
                ))
        elif atype in ("x-threshold", "y-threshold"):
            axis = atype[0]
            ax_type = x_type if axis == "x" else y_type
            if _ann_field_missing(ann, "value"):
                findings.append(Finding(
                    "annotation-malformed", SEVERITY["annotation-malformed"],
                    f"{atype} is missing required field 'value' (null/absent) — the "
                    f"reference line has no position and does not draw.",
                    loc,
                ))
            else:
                _flag_non_numeric_on_quant(ann.get("value"), ax_type, atype, "value", loc, findings)
        else:  # x-band / y-band
            axis = atype[0]
            ax_type = x_type if axis == "x" else y_type
            for key in ("start", "end"):
                if _ann_field_missing(ann, key):
                    findings.append(Finding(
                        "annotation-malformed", SEVERITY["annotation-malformed"],
                        f"{atype} is missing required field {key!r} (null/absent) — a band "
                        f"needs both start and end to define its extent.",
                        loc,
                    ))
                else:
                    _flag_non_numeric_on_quant(ann.get(key), ax_type, atype, key, loc, findings)
            # (5) Zero/negative-width band on a quantitative axis -> invisible rect.
            if ax_type == "quantitative" and not _ann_field_missing(ann, "start") \
                    and not _ann_field_missing(ann, "end"):
                s, e = _coerce_number(ann.get("start")), _coerce_number(ann.get("end"))
                if s is not None and e is not None and s >= e:
                    findings.append(Finding(
                        "annotation-malformed", SEVERITY["annotation-malformed"],
                        f"{atype} has start={ann.get('start')} >= end={ann.get('end')} — a "
                        f"zero/negative-width band draws an invisible rect. Make start < end.",
                        loc,
                    ))

        # (4) Axis presence. A point needs BOTH axes; x-* needs x; y-* needs y. Exempt for
        # maps (handled above: has_x/has_y are False there but we skip the warning).
        if is_map:
            continue
        if atype == "point":
            if not (has_x and has_y):
                missing = "x and y axes" if not (has_x or has_y) else (
                    "an x axis" if not has_x else "a y axis")
                findings.append(Finding(
                    "annotation-no-axis", SEVERITY["annotation-no-axis"],
                    f"point annotation needs both x and y axes but the base spec lacks "
                    f"{missing} — the frontend draws no marker. Encode both positional axes "
                    f"or drop the annotation.",
                    loc,
                ))
        else:
            axis = atype[0]
            present = has_x if axis == "x" else has_y
            if not present:
                findings.append(Finding(
                    "annotation-no-axis", SEVERITY["annotation-no-axis"],
                    f"{atype} targets the {axis}-axis but the base spec has no {axis} "
                    f"encoding — the frontend skips this annotation. Add an {axis} channel "
                    f"or change the annotation axis.",
                    loc,
                ))


def _flag_non_numeric_on_quant(coord, ax_type, atype, key, where, findings):
    """When the target axis is QUANTITATIVE, the coordinate must be coercible to a finite
    number — annotateSpec.ts' coerce() leaves a non-numeric string as a string, which Vega
    cannot place on a quantitative scale (plots nothing). On temporal/ordinal/nominal axes
    the value is stringified (structurally fine; in-domain is the range check's concern), so
    we skip those. A None coord is the missing-field check's job — skip it here."""
    if coord is None or ax_type != "quantitative":
        return
    if _coerce_number(coord) is None:
        findings.append(Finding(
            "annotation-malformed", SEVERITY["annotation-malformed"],
            f"{atype} {key}={coord!r} is not numeric but its axis is quantitative — Vega "
            f"can't place a non-number on a quantitative scale, so it won't plot. Use a "
            f"numeric coordinate.",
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
    rows, simulable = _effective_rows(ds, vl)
    if not simulable:
        return  # filter present but not simulable — can't prove overplot, skip.
    n = len(rows)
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
            values, simulable = _effective_value_set(ds, vl, ch["field"])
            if not simulable:
                return  # filter present but not simulable — can't prove crowding, skip.
            n_cat = len(values)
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
# Check 5: a linear quantitative axis on a strongly right-skewed column (advisory).
# ---------------------------------------------------------------------------

def _check_skewed_linear_axis(bundle, vis, where, findings):
    vl = vis.get("vega_lite")
    if not isinstance(vl, dict):
        return
    if _mark_type(vl) not in SKEW_RELEVANT_MARKS:
        return
    enc = _top_encoding(vl)
    ds = _dataset_by_id(bundle, vis.get("dataset_id"))
    if ds is None:
        return
    for axis in ("x", "y"):
        ch = _channel(enc, axis)
        field = ch.get("field")
        if not isinstance(field, str) or not field:
            continue
        if ch.get("type") != "quantitative":
            continue  # only a continuous position axis can crowd ticks / take a log
        scale = ch.get("scale")
        if isinstance(scale, dict) and scale.get("type") in ("log", "symlog", "sqrt", "pow"):
            continue  # already on a non-linear scale — nothing to suggest
        vals, simulable = _effective_numeric_values(ds, vl, field)
        if not simulable or len(vals) < SKEW_MIN_POINTS:
            continue
        if any(v <= 0 for v in vals):
            continue  # a log scale is undefined on a non-positive value — don't suggest it
        srt = sorted(vals)
        n = len(srt)
        median = srt[n // 2] if n % 2 else 0.5 * (srt[n // 2 - 1] + srt[n // 2])
        if median <= 0:
            continue
        ratio = srt[-1] / median
        if ratio > SKEW_LOG_SUGGEST_RATIO:
            findings.append(Finding(
                "axis-skew-suggest-log", SEVERITY["axis-skew-suggest-log"],
                f"the {axis}-axis column {field!r} is strongly right-skewed (max/median = "
                f"{ratio:.0f}x > {SKEW_LOG_SUGGEST_RATIO:.0f}) on a LINEAR scale — the tick "
                f"labels crowd into the top decade while the bulk of the points squash near "
                f"the origin. Consider a log scale: set encoding.{axis}.scale.type = 'log' "
                f"(the column is strictly positive). (Advisory.)",
                where,
            ))
            return  # one suggestion per visual is enough


# ---------------------------------------------------------------------------
# Check 6: a percent-scale column wired to a 0–1 fraction channel.
#
# A quantitative position channel that declares percent intent — axis `format:"%"`
# (Vega multiplies by 100 for the label) or `stack:"normalize"` (Vega normalizes each
# value as a 0–1 fraction of the group total) — is asserting BY CONVENTION that its bound
# column is a 0–1 fraction. The live failure: a "*_share" column shipped on a 0–100 scale
# (43.53, 60.68) under stack:"normalize" + format:"%", so a stacked-bar tooltip rendered
# "4353.000000%". This static check flags such a channel whose plotted max exceeds 1.0,
# catching the data/convention mismatch BEFORE it ships blind to a browser.
# ---------------------------------------------------------------------------

def _encoding_specs(vega_lite):
    """Yield (encoding_dict, owning_spec) for the top-level encoding and the inner
    encoding of a single facet/concat `spec` child — the levels where a position
    channel's `stack`/`axis.format` actually drives a mark. Best-effort and shallow
    (one level into `spec`), matching where the builder devices place these channels."""
    if not isinstance(vega_lite, dict):
        return
    enc = vega_lite.get("encoding")
    if isinstance(enc, dict):
        yield enc, vega_lite
    inner = vega_lite.get("spec")
    if isinstance(inner, dict):
        ie = inner.get("encoding")
        if isinstance(ie, dict):
            yield ie, inner


def _declares_percent_fraction(channel):
    """Does this encoding channel assert (by convention) that its column is a 0–1
    fraction? True when it sets stack:"normalize" OR an axis format whose code ends in
    '%' (Vega's percent format, which multiplies the datum by 100)."""
    if not isinstance(channel, dict):
        return None
    if channel.get("stack") == "normalize":
        return "stack:\"normalize\""
    axis = channel.get("axis")
    fmt = axis.get("format") if isinstance(axis, dict) else None
    if isinstance(fmt, str) and fmt.strip().endswith("%"):
        return f"axis format {fmt!r}"
    return None


def _check_percent_scale_mismatch(bundle, vis, where, findings):
    vl = vis.get("vega_lite")
    if not isinstance(vl, dict):
        return
    ds = _dataset_by_id(bundle, vis.get("dataset_id"))
    if ds is None:
        return
    for enc, owner in _encoding_specs(vl):
        for ch_name in ("x", "y", "theta", "radius"):
            ch = _channel(enc, ch_name)
            field = ch.get("field")
            if not isinstance(field, str) or not field:
                continue
            reason = _declares_percent_fraction(ch)
            if not reason:
                continue
            rng, simulable = _effective_numeric_range(ds, owner, field)
            if not simulable or rng is None:
                continue  # filter we can't simulate, or no numeric values — don't guess
            _lo, hi = rng
            if hi > PERCENT_FRACTION_MAX:
                findings.append(Finding(
                    "percent-scale-mismatch", SEVERITY["percent-scale-mismatch"],
                    f"{ch_name} channel binds {field!r} with {reason} — that declares a 0–1 "
                    f"FRACTION, but the column's plotted values reach {hi:g} (a 0–100 percent "
                    f"scale). Vega's '%' format multiplies by 100, so a value like {hi:g} "
                    f"renders as {hi * 100:g}% and stack:'normalize' double-scales. Ship "
                    f"shares as 0–1 fractions (divide the column by 100) so '%'/normalize "
                    f"read correctly, or drop the percent format and label the axis 'percent'.",
                    where,
                ))
                return  # one finding per visual is enough


def _check_typology_bare_cluster_legend(bundle, vis, where, findings):
    """Warn when the color channel is bound to the bare 'cluster' field (which carries
    opaque integer strings '0'/'1'/'2') but the dataset has no 'cluster_label' column
    providing human-readable profile names. The legend then shows bare numbers instead of
    the profile names described in the caption — a reader-facing blind spot."""
    vl = vis.get("vega_lite")
    if not isinstance(vl, dict):
        return
    ds = _dataset_by_id(bundle, vis.get("dataset_id"))
    if ds is None:
        return
    # Only trigger when the dataset looks like a typology (has a 'cluster' string column).
    col_names = {c["name"] for c in ds.get("columns", []) if isinstance(c, dict)}
    if "cluster" not in col_names:
        return
    # Check whether ANY encoding layer binds color to 'cluster' (the bare integer field).
    has_bare_cluster_color = False
    for enc, _ in _encoding_specs(vl):
        ch = _channel(enc, "color")
        if ch.get("field") == "cluster":
            has_bare_cluster_color = True
            break
    if not has_bare_cluster_color:
        return
    # Only warn if cluster_label is absent — if it's present but just not used in color,
    # the builder authored it correctly and the agent chose a custom encoding.
    if "cluster_label" in col_names:
        return
    findings.append(Finding(
        "typology-bare-cluster-legend", SEVERITY["typology-bare-cluster-legend"],
        "color channel is bound to 'cluster' (values '0', '1', '2', ...) with no "
        "'cluster_label' column in the dataset — the legend shows bare integers instead "
        "of human-readable profile names. Add a 'cluster_label' string column (the "
        "builder produces this by default) and bind the color encoding to 'cluster_label'.",
        where,
    ))


def _is_raw_field_title(title, field):
    """Return True when *title* looks like the raw column identifier rather than a
    human-readable label.  We flag two patterns:
      • title is None / empty (Vega-Lite will fall back to the field name).
      • title equals the field name verbatim (e.g. title="total", field="total").
      • title is a bare snake_case string (contains "_" but no other decoration) or an
        all-lowercase single token — both are the signature of an un-humanized fallback.
    We do NOT flag when the title is obviously different from the field name (e.g. the
    author wrote a descriptive label) — only the raw-field-name case."""
    if not title:        # None, "", or zero-length
        return True
    if not isinstance(title, str):
        return False
    t = title.strip()
    if not t:
        return True
    # Exact match with the field name.
    if field and t == field:
        return True
    # A bare snake_case string with no spaces, no digits beyond a trailing one, all lower:
    # e.g. "gdp_per_capita", "life_expectancy".  If the author wrote "Life expectancy" or
    # "GDP per capita" this does NOT fire.
    if "_" in t and t == t.lower() and " " not in t:
        return True
    # A single all-lowercase word (no spaces, no uppercase) that equals the field name
    # — e.g. title="country", field="country".
    if " " not in t and t == t.lower() and field and t == field.lower():
        return True
    return False


def _check_axis_raw_field_title(bundle, vis, where, findings):
    """Advisory: flag x or y encoding whose title is absent or is the raw field name,
    so the author knows to supply a human-readable label before publishing."""
    vl = vis.get("vega_lite")
    if not isinstance(vl, dict):
        return
    # Inspect top-level encoding only (most charts); composite specs are complex enough
    # that the author is already writing custom JSON, so false-alarm risk is higher.
    enc = _top_encoding(vl)
    if not enc:
        return
    # Skip geoshape — no meaningful x/y axes.
    if _is_geoshape(vl):
        return
    for axis in ("x", "y"):
        ch = _channel(enc, axis)
        if not ch:
            continue
        field = ch.get("field") if isinstance(ch.get("field"), str) else None
        title = ch.get("title")
        if _is_raw_field_title(title, field):
            findings.append(Finding(
                "axis-raw-field-title", SEVERITY["axis-raw-field-title"],
                f"{axis}-axis title is {title!r} — looks like the raw field name "
                f"({field!r}). Set an explicit human-readable title so Vega-Lite "
                "doesn't display the column identifier on the axis label.",
                where,
            ))


# ---------------------------------------------------------------------------
# Title-legibility checks (visual.title field).
# ---------------------------------------------------------------------------

# A chart title is a short takeaway headline, NOT a sentence. Above this character
# count it reads as a sentence fragment and is hard to scan. 70 chars is roughly
# the width of a newspaper headline column (matches the axis-raw-field-title spirit
# of "defensible limit documented in one place").
TITLE_MAX_CHARS = 70

# An alternative cap: > 12 words is almost certainly not a headline but a description.
TITLE_MAX_WORDS = 12


def _check_visual_title_lints(vis, where, findings):
    """Four title-legibility checks on vis.title.

    1. visual-missing-title  — no title or whitespace-only (warn).
    2. title-equals-caption  — title == caption (case/space-insensitive) (warn).
    3. title-too-long        — title > TITLE_MAX_CHARS chars or > TITLE_MAX_WORDS words (advisory).
    4. title-raw-field-names — title looks like raw snake_case field tokens (advisory).
    """
    title = vis.get("title")

    # --- 1. missing title ---------------------------------------------------
    if not isinstance(title, str) or not title.strip():
        findings.append(Finding(
            "visual-missing-title", SEVERITY["visual-missing-title"],
            f"visual has no title (got {title!r}). The title is the short takeaway "
            f"headline displayed above the chart; readers rely on it for the editorial "
            f"punchline. Add a concise (≤{TITLE_MAX_CHARS} chars / ≤{TITLE_MAX_WORDS} words) "
            f"headline that states what the chart SHOWS (not just what it plots).",
            where,
        ))
        return  # no further title checks if title is missing

    t = title.strip()

    # --- 2. title equals caption --------------------------------------------
    caption = vis.get("caption")
    if isinstance(caption, str):
        if t.lower().split() == caption.strip().lower().split():
            findings.append(Finding(
                "title-equals-caption", SEVERITY["title-equals-caption"],
                f"title equals caption (both are {t!r} after normalising case/whitespace). "
                f"The title should be the short takeaway headline and the caption the "
                f"longer explanatory prose — they should add different information. "
                f"Either sharpen the title into a punchline or expand the caption.",
                where,
            ))

    # --- 3. title too long --------------------------------------------------
    words = t.split()
    if len(t) > TITLE_MAX_CHARS or len(words) > TITLE_MAX_WORDS:
        findings.append(Finding(
            "title-too-long", SEVERITY["title-too-long"],
            f"title is {len(t)} chars / {len(words)} words "
            f"(cap: {TITLE_MAX_CHARS} chars / {TITLE_MAX_WORDS} words): {t!r}. "
            f"A chart title is a short takeaway headline, not a sentence — keep it "
            f"scannable. Trim to a punchy 6–10 word punchline.",
            where,
        ))

    # --- 4. title raw field names -------------------------------------------
    # Mirror the axis-raw-field-title heuristic, adapted for a visual title string.
    # A raw-field title is one of:
    #   a) A single token containing underscores and no spaces, all-lowercase —
    #      the snake_case column-name pattern (e.g. "gdp_per_capita", "life_expectancy").
    #   b) An all-lowercase string with no punctuation, digits, or capital letters —
    #      a bare unformatted identifier dump (e.g. "mortality rate children").
    # We do NOT flag titles that contain digits, punctuation, mixed-case letters, or
    # prepositions/articles (which signal natural language prose, not field names).
    _NATURAL_LANG_WORDS = {
        "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
        "of", "from", "by", "with", "as", "is", "are", "was", "were",
    }
    is_raw = False
    if " " not in t and "_" in t and t == t.lower():
        # Single snake_case token — unmistakably a field name.
        is_raw = True
    elif t == t.lower() and not any(c.isdigit() or c in "!?.,;:()[]%–—" for c in t):
        # All-lowercase, no digits, no punctuation — could be an unhuman label dump.
        # Only flag when none of the words are natural-language connective words
        # (those signal real prose, not a column-name list).
        if not any(w in _NATURAL_LANG_WORDS for w in words):
            is_raw = True
    if is_raw:
        findings.append(Finding(
            "title-raw-field-names", SEVERITY["title-raw-field-names"],
            f"title {t!r} looks like a raw column identifier or unformatted field-name "
            f"dump (all-lowercase, no capitalisation or punctuation). The title should be "
            f"a human-readable takeaway headline. Capitalise and rephrase it as a "
            f"statement (e.g. 'Child mortality fell 62% since 1990').",
            where,
        ))


# ---------------------------------------------------------------------------
# Entry point.
# ---------------------------------------------------------------------------

def _positional_field_channels(vega_lite):
    """Every (axis, channel) pair for the x/y positional encodings across the top
    encoding AND any layer/concat/facet children — the channels a mark needs in
    order to be POSITIONED. Used to prove a chart would draw blank."""
    out = []

    def walk(spec):
        if not isinstance(spec, dict):
            return
        enc = _top_encoding(spec)
        for axis in ("x", "y"):
            ch = _channel(enc, axis)
            if ch:
                out.append((axis, ch))
        for key in ("layer", "concat", "hconcat", "vconcat"):
            arr = spec.get(key)
            if isinstance(arr, list):
                for child in arr:
                    walk(child)
        walk(spec.get("spec"))

    walk(vega_lite)
    return out


def _check_blank_render(bundle, vis, where, findings):
    """The chart PROVABLY draws nothing — the silent blank-render bug that otherwise
    only surfaces by screenshot. Two deterministic tells: (a) no rows survive the
    spec's filters (empty dataset or everything filtered out); (b) a channel declared
    `quantitative` on a positional axis binds a dataset column that holds no numeric
    value in any rendered row, so no mark can be placed. Restricted to EXPLICIT
    quantitative channels bound to real columns to stay false-positive-free (a
    field-less aggregate, a geoshape lookup, or a nominal/temporal axis is untouched)."""
    vl = vis.get("vega_lite")
    if not isinstance(vl, dict):
        return
    ds = _dataset_by_id(bundle, vis.get("dataset_id"))
    if ds is None:
        return  # unresolved dataset_id is a structural error, reported elsewhere
    rows, simulable = _effective_rows(ds, vl)
    if not simulable:
        return  # filter present but not simulable — never risk a false positive
    if len(rows) == 0:
        findings.append(Finding(
            "blank-render", "fatal",
            "no rows render (dataset empty or every row filtered out) — chart draws blank",
            where))
        return
    colnames = {c.get("name") for c in ds.get("columns", []) if isinstance(c, dict)}
    for axis, ch in _positional_field_channels(vl):
        field = ch.get("field")
        if not field or field not in colnames or ch.get("type") != "quantitative":
            continue  # only explicit quantitative axes bound to a real column can blank this way
        vals, sim = _effective_numeric_values(ds, vl, field)
        if sim and not vals:
            findings.append(Finding(
                "blank-render", "fatal",
                f"{axis}-axis field {field!r} is quantitative but has no numeric value in any "
                f"rendered row — marks cannot be positioned, chart draws blank", where))
            return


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
        _check_blank_render(bundle, vis, where, findings)
        _check_point_label_crowding(bundle, vis, where, findings)
        _check_too_many_series(bundle, vis, where, findings)
        _check_annotation_range(bundle, vis, where, findings)
        _check_annotation_wellformed(bundle, vis, where, findings)
        _check_scatter_overplot(bundle, vis, where, findings)
        _check_bar_categories(bundle, vis, where, findings)
        _check_skewed_linear_axis(bundle, vis, where, findings)
        _check_percent_scale_mismatch(bundle, vis, where, findings)
        _check_typology_bare_cluster_legend(bundle, vis, where, findings)
        _check_axis_raw_field_title(bundle, vis, where, findings)
        _check_visual_title_lints(vis, where, findings)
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
