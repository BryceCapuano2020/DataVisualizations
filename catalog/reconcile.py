#!/usr/bin/env python3
"""reconcile.py — entity-name -> ISO3 reconciliation with an auditable report.

The journalist's #1 silent-correctness risk: joining external entity data (country /
team names) to ISO3 codes by HAND. A fat-fingered alias (England->FRA) makes a
downstream model wrong while every numeric gate stays green, because the rigorous stat
certification sits on top of an UNCHECKED join key.

This tool reconciles a list of input names against the canonical ISO3 universe (the
official country names from catalog/classify.py::iso3_table) and emits the "eyeball
this" report the rigor needs: it never silently guesses. Each input lands in exactly
one bucket —

  * EXACT     — the iso3 code itself, or a normalized name, matches one canonical entry.
  * OVERRIDE  — resolved via a caller-supplied overrides dict (the manual judgment calls
                like England->GBR, USSR->RUS); REPORTED, never hidden.
  * FUZZY     — one confident near-match below exact but above a floor; the suggested
                iso3 + score are reported for a human to confirm (NOT auto-accepted).
  * AMBIGUOUS — several candidates above threshold, or the top two too close to call;
                REQUIRES human confirmation (candidates + scores listed).
  * UNMATCHED — nothing above the floor.

It also flags COLLAPSED mappings — distinct input names resolving to the SAME iso3
(e.g. "Russia" and "USSR" both -> RUS) — since those are exactly the kind of quiet
judgment call worth eyeballing.

Importable API (pure, stdlib only — difflib for fuzzy):

    from catalog.reconcile import reconcile, Reconciliation

    res = reconcile(
        names,                       # iterable of input entity names
        overrides=None,              # {name: iso3} manual mappings (precedence + reported)
        threshold=0.86,             # ambiguity / confident-fuzzy ceiling
        floor=0.6,                  # below this -> UNMATCHED
        cls=None, data_dir=None,    # passed through to iso3_table
    )
    res.mapping        # {input_name: iso3 | None}  (None for AMBIGUOUS/UNMATCHED)
    res.exact / res.override / res.fuzzy / res.ambiguous / res.unmatched  # lists of Match
    res.collapsed      # {iso3: [input_name, ...]}  for distinct names -> same code

CLI:
    python3 catalog/reconcile.py <names.txt | dataset.json> [--column NAME]
        [--overrides overrides.json] [--threshold 0.86] [--floor 0.6] [--json]

Exit policy (so it can gate a build): non-zero if ANY input is AMBIGUOUS or UNMATCHED
(human must resolve); 0 when every input is EXACT, OVERRIDE, or a confident FUZZY
suggestion. FUZZY is reported for confirmation but does not, alone, fail the gate.

Stdlib only.
"""

import argparse
import json
import sys
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
from catalog.classify import iso3_table  # noqa: E402

# Fuzzy thresholds. THRESHOLD: a single match at/above this is a confident FUZZY
# suggestion; multiple at/above it (or a near-tie at the top) is AMBIGUOUS. FLOOR: below
# this the best match is too weak to suggest -> UNMATCHED.
DEFAULT_THRESHOLD = 0.86
DEFAULT_FLOOR = 0.60
# If the best two candidates are within this score, the top one isn't clearly the
# winner -> AMBIGUOUS even if it cleared the threshold.
TIE_MARGIN = 0.04

# Bucket names (stable strings for JSON / tests).
EXACT, OVERRIDE, FUZZY, AMBIGUOUS, UNMATCHED = (
    "EXACT", "OVERRIDE", "FUZZY", "AMBIGUOUS", "UNMATCHED")


# ---------------------------------------------------------------------------
# Normalization — case-fold, strip accents & punctuation, collapse whitespace.
# ---------------------------------------------------------------------------
def normalize(name: str) -> str:
    """Fold a name to a comparison key: ascii-fold accents, drop punctuation, lowercase,
    collapse whitespace. 'Côte d'Ivoire' -> 'cote d ivoire'."""
    if name is None:
        return ""
    s = unicodedata.normalize("NFKD", str(name))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = "".join((c if c.isalnum() else " ") for c in s.lower())
    return " ".join(s.split())


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------
@dataclass
class Candidate:
    """A scored fuzzy candidate for an input name."""
    iso3: str
    country: str
    score: float


@dataclass
class Match:
    """The reconciliation outcome for one input name."""
    name: str
    bucket: str
    iso3: str = None            # resolved code (None for AMBIGUOUS / UNMATCHED)
    country: str = None         # canonical country name of iso3, when resolved
    score: float = None         # fuzzy score (FUZZY / AMBIGUOUS top candidate)
    candidates: list = field(default_factory=list)  # [Candidate] for FUZZY / AMBIGUOUS

    def as_dict(self) -> dict:
        return {
            "name": self.name, "bucket": self.bucket, "iso3": self.iso3,
            "country": self.country, "score": self.score,
            "candidates": [vars(c) for c in self.candidates],
        }


@dataclass
class Reconciliation:
    """Full reconciliation result: the usable mapping PLUS the per-bucket audit lists."""
    matches: list                      # [Match] in input order
    threshold: float
    floor: float

    @property
    def mapping(self) -> dict:
        """{input_name: iso3 | None}. None for AMBIGUOUS / UNMATCHED (no safe answer)."""
        return {m.name: m.iso3 for m in self.matches}

    def _bucket(self, b): return [m for m in self.matches if m.bucket == b]

    @property
    def exact(self): return self._bucket(EXACT)
    @property
    def override(self): return self._bucket(OVERRIDE)
    @property
    def fuzzy(self): return self._bucket(FUZZY)
    @property
    def ambiguous(self): return self._bucket(AMBIGUOUS)
    @property
    def unmatched(self): return self._bucket(UNMATCHED)

    @property
    def collapsed(self) -> dict:
        """{iso3: [name, ...]} where >1 distinct input name resolved to the same code."""
        by_iso3 = {}
        for m in self.matches:
            if m.iso3:
                by_iso3.setdefault(m.iso3, [])
                if m.name not in by_iso3[m.iso3]:
                    by_iso3[m.iso3].append(m.name)
        return {k: v for k, v in by_iso3.items() if len(v) > 1}

    @property
    def needs_review(self) -> bool:
        """True if any input is AMBIGUOUS or UNMATCHED — the build-gating signal."""
        return bool(self.ambiguous or self.unmatched)

    def as_dict(self) -> dict:
        return {
            "threshold": self.threshold, "floor": self.floor,
            "mapping": self.mapping,
            "matches": [m.as_dict() for m in self.matches],
            "buckets": {
                EXACT: [m.name for m in self.exact],
                OVERRIDE: [m.as_dict() for m in self.override],
                FUZZY: [m.as_dict() for m in self.fuzzy],
                AMBIGUOUS: [m.as_dict() for m in self.ambiguous],
                UNMATCHED: [m.name for m in self.unmatched],
            },
            "collapsed": self.collapsed,
            "needs_review": self.needs_review,
        }


# ---------------------------------------------------------------------------
# Core reconciliation
# ---------------------------------------------------------------------------
def _build_index(table: dict):
    """From iso3_table return (by_code, by_norm, items) lookups.

    by_code: {ISO3 -> country}                 — exact code match
    by_norm: {normalized_name -> iso3}         — exact (folded) name match
    items:   [(iso3, country, normalized)]     — fuzzy candidate pool
    """
    by_code, by_norm, items = {}, {}, []
    for iso3, rec in table.items():
        code = str(iso3).upper()
        country = (rec or {}).get("country") or code
        by_code[code] = country
        items.append((code, country, normalize(country)))
        nm = normalize(country)
        if nm:
            by_norm.setdefault(nm, code)
    return by_code, by_norm, items


def reconcile(names, overrides=None, threshold=DEFAULT_THRESHOLD, floor=DEFAULT_FLOOR,
              cls=None, data_dir=None, table=None) -> Reconciliation:
    """Reconcile each input name to an ISO3 code against the canonical universe.

    overrides: {name: iso3} caller judgment calls — take precedence and are reported as
    OVERRIDE (an override naming an unknown iso3 still resolves but is reported with its
    given code so a typo is eyeballable). `table` may be injected (tests); otherwise the
    canonical universe is loaded via classify.iso3_table.
    """
    if table is None:
        table = iso3_table(cls=cls, data_dir=data_dir)
    if not table:
        raise RuntimeError(
            "iso3_table() is empty — classifications.json not materialized "
            "(run: python3 catalog/fetch.py classifications)")
    by_code, by_norm, items = _build_index(table)

    # Normalize overrides keys so they match regardless of input casing/punctuation.
    norm_overrides = {normalize(k): v for k, v in (overrides or {}).items()}

    matches = []
    for raw in names:
        name = str(raw).strip()
        nm = normalize(name)

        # 1) Override — caller's explicit judgment call wins, always reported.
        if nm in norm_overrides:
            code = str(norm_overrides[nm]).upper()
            matches.append(Match(name, OVERRIDE, iso3=code,
                                 country=by_code.get(code)))
            continue

        # 2) Trivially exact — the iso3 code itself, or an exact folded name.
        if name.upper() in by_code:
            code = name.upper()
            matches.append(Match(name, EXACT, iso3=code, country=by_code[code]))
            continue
        if nm in by_norm:
            code = by_norm[nm]
            matches.append(Match(name, EXACT, iso3=code, country=by_code[code]))
            continue

        # 3) Fuzzy — score against every canonical name, rank, then bucket.
        scored = sorted(
            (Candidate(code, country, round(_ratio(nm, cnorm), 4))
             for code, country, cnorm in items),
            key=lambda c: c.score, reverse=True,
        )
        top = scored[0] if scored else None
        if top is None or top.score < floor:
            matches.append(Match(name, UNMATCHED, candidates=scored[:3]))
            continue

        runner = scored[1] if len(scored) > 1 else None
        above = [c for c in scored if c.score >= threshold]
        tie = runner is not None and (top.score - runner.score) <= TIE_MARGIN

        if len(above) > 1 or (top.score >= threshold and tie):
            # Several strong candidates, or a near-tie at the top — can't call it.
            matches.append(Match(name, AMBIGUOUS, score=top.score,
                                 candidates=scored[:3]))
        elif top.score >= threshold:
            # One confident near-match — suggest it, but flag for confirmation.
            matches.append(Match(name, FUZZY, iso3=top.iso3, country=top.country,
                                 score=top.score, candidates=scored[:3]))
        else:
            # Best is above the floor but below confidence — too weak to suggest.
            matches.append(Match(name, UNMATCHED, score=top.score,
                                 candidates=scored[:3]))

    return Reconciliation(matches, threshold=threshold, floor=floor)


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------
def load_names(path: Path, column: str = None):
    """Read input names from a newline-delimited text file, or a dataset JSON.

    JSON shapes accepted: a list of strings; a list of row-objects (needs --column); or
    an object with a `rows` list of row-objects (needs --column). Blank names dropped;
    order preserved, but duplicates kept (so COLLAPSED reflects the real input)."""
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
        rows = data.get("rows") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise ValueError(f"{path}: JSON must be a list or have a 'rows' list")
        if rows and isinstance(rows[0], dict):
            if not column:
                raise ValueError(
                    f"{path}: rows are objects — pass --column to choose the name field "
                    f"(keys: {sorted(rows[0])})")
            if column not in rows[0]:
                raise ValueError(f"{path}: column '{column}' not in rows "
                                 f"(keys: {sorted(rows[0])})")
            names = [r.get(column, "") for r in rows]
        else:
            names = rows  # list of scalars
    else:
        names = text.splitlines()
    return [str(n).strip() for n in names if str(n).strip()]


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def _cand_str(cands) -> str:
    return ", ".join(f"{c.iso3} {c.country} ({c.score:.2f})" for c in cands)


def format_report(res: Reconciliation) -> str:
    """Human-readable 'eyeball this' report grouped by bucket."""
    n = len(res.matches)
    lines = [
        f"reconcile: {n} inputs against canonical ISO3 universe "
        f"(threshold={res.threshold}, floor={res.floor})",
        f"  EXACT: {len(res.exact)}   OVERRIDE: {len(res.override)}   "
        f"FUZZY: {len(res.fuzzy)}   AMBIGUOUS: {len(res.ambiguous)}   "
        f"UNMATCHED: {len(res.unmatched)}",
    ]

    if res.override:
        lines.append("\n  OVERRIDE — caller judgment calls (confirm these mappings):")
        for m in res.override:
            tag = "" if m.country else "  [!] iso3 not in universe"
            lines.append(f"    {m.name!r} -> {m.iso3} {m.country or '?'}{tag}")

    if res.fuzzy:
        lines.append("\n  FUZZY — confident suggestion, CONFIRM before use:")
        for m in res.fuzzy:
            lines.append(f"    {m.name!r} -> {m.iso3} {m.country} (score {m.score:.2f})")
            lines.append(f"        alternatives: {_cand_str(m.candidates)}")

    if res.ambiguous:
        lines.append("\n  AMBIGUOUS — too close to call, REQUIRES human pick:")
        for m in res.ambiguous:
            lines.append(f"    {m.name!r} -> ? candidates: {_cand_str(m.candidates)}")

    if res.unmatched:
        lines.append("\n  UNMATCHED — nothing above the floor:")
        for m in res.unmatched:
            best = f"  best: {_cand_str(m.candidates[:1])}" if m.candidates else ""
            lines.append(f"    {m.name!r}{best}")

    if res.collapsed:
        lines.append("\n  COLLAPSED — distinct names resolved to the SAME iso3 (eyeball):")
        for iso3, group in sorted(res.collapsed.items()):
            joined = ", ".join(repr(g) for g in group)
            lines.append(f"    {iso3}: {joined}")

    if not res.needs_review:
        lines.append("\n  OK — every input EXACT/OVERRIDE/confident-FUZZY (no blockers).")
    else:
        lines.append(
            f"\n  REVIEW REQUIRED — {len(res.ambiguous)} ambiguous + "
            f"{len(res.unmatched)} unmatched must be resolved (non-zero exit).")
    return "\n".join(lines)


def exit_code(res: Reconciliation) -> int:
    """Gate policy: non-zero iff any input needs human resolution (AMBIGUOUS/UNMATCHED)."""
    return 1 if res.needs_review else 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv=None):
    p = argparse.ArgumentParser(
        prog="reconcile",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Reconcile entity names to ISO3 codes with an auditable report.",
        epilog=(
            "Exit policy: non-zero if ANY input is AMBIGUOUS or UNMATCHED (a human must "
            "resolve them); 0 when every input is EXACT, OVERRIDE, or a confident FUZZY "
            "suggestion. FUZZY is reported for confirmation but does not fail the gate."),
    )
    p.add_argument("input", help="newline-delimited names file, or dataset JSON")
    p.add_argument("--column", default=None,
                   help="for a dataset JSON of row-objects: the name column")
    p.add_argument("--overrides", default=None,
                   help="JSON {name: iso3} of manual judgment-call mappings")
    p.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                   help=f"confident-fuzzy / ambiguity ceiling (default {DEFAULT_THRESHOLD})")
    p.add_argument("--floor", type=float, default=DEFAULT_FLOOR,
                   help=f"below this score -> UNMATCHED (default {DEFAULT_FLOOR})")
    p.add_argument("--json", action="store_true", help="machine-readable JSON output")
    args = p.parse_args(argv)

    try:
        names = load_names(Path(args.input), column=args.column)
        overrides = None
        if args.overrides:
            overrides = json.loads(Path(args.overrides).read_text(encoding="utf-8"))
        res = reconcile(names, overrides=overrides,
                        threshold=args.threshold, floor=args.floor)
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"reconcile: {e}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(res.as_dict(), indent=2, sort_keys=True))
    else:
        print(format_report(res))
    return exit_code(res)


if __name__ == "__main__":
    sys.exit(main())
