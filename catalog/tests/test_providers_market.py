#!/usr/bin/env python3
"""Tests for the SEC EDGAR company-facts fetch path in catalog/providers_market.py.

All tests are pure-stdlib unittest and run WITHOUT network access: every HTTP
call is patched via patch("catalog.fetch.http_get", ...) (providers_market calls
catalog.fetch.http_get) to return a fake company-facts JSON byte string. Mirrors
the fixture pattern in test_fetch_stooq.py / test_fetch.py.
"""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

# Ensure the repo root is importable so `from catalog... import ...` works
# regardless of where pytest/unittest is invoked from.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from catalog import fetch
from catalog import providers_market


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _obs(end, val, *, fy=2023, fp="FY", form="10-K", accn="a"):
    return {"end": end, "val": val, "fy": fy, "fp": fp, "form": form, "accn": accn}


def _make_companyfacts(entity_name="Apple Inc.", cik=320193, concepts=None) -> bytes:
    """Build a minimal company-facts JSON blob -> bytes.

    `concepts` maps a us-gaap concept name -> {unit: [obs, ...]} dict.
    """
    if concepts is None:
        concepts = {
            "Revenues": {"USD": [_obs("2023-09-30", 383285000000)]},
        }
    facts = {"us-gaap": {}}
    for name, units in concepts.items():
        facts["us-gaap"][name] = {"label": name, "units": units}
    payload = {"cik": cik, "entityName": entity_name, "facts": facts}
    return json.dumps(payload).encode("utf-8")


# ---------------------------------------------------------------------------
# fetch_edgar_companyfacts — tidy shape, padding, unit pick, coverage
# ---------------------------------------------------------------------------

class TestFetchEdgarCompanyfacts(unittest.TestCase):

    def test_headers_padding_rows_and_entity_name(self):
        """Headers exactly as specified; int CIK zero-padded into URL; one row
        per observation; entity_name surfaced in coverage and rows."""
        raw = _make_companyfacts(concepts={
            "Revenues": {"USD": [
                _obs("2022-09-24", 394328000000, fy=2022),
                _obs("2023-09-30", 383285000000, fy=2023),
            ]},
        })
        seen = []

        def fake_http_get(url, timeout=60, user_agent=None):
            seen.append((url, user_agent))
            return raw

        with patch("catalog.fetch.http_get", side_effect=fake_http_get):
            headers, rows, coverage = providers_market.fetch_edgar_companyfacts(320193)

        self.assertEqual(headers, [
            "cik", "entity_name", "concept", "unit", "period_end",
            "fiscal_year", "fiscal_period", "form", "value",
        ])
        # int 320193 -> zero-padded 10-digit CIK in URL.
        self.assertIn("CIK0000320193.json", seen[0][0])
        # Descriptive SEC UA was passed through.
        self.assertEqual(seen[0][1], providers_market.EDGAR_USER_AGENT)
        # One row per observation.
        self.assertEqual(len(rows), 2)
        # entity_name in coverage and in each row (column index 1).
        self.assertEqual(coverage["entity_name"], "Apple Inc.")
        self.assertTrue(all(r[1] == "Apple Inc." for r in rows))
        # cik column is the padded string.
        self.assertTrue(all(r[0] == "0000320193" for r in rows))
        self.assertEqual(coverage["cik"], "0000320193")
        self.assertEqual(coverage["rows"], 2)
        self.assertIn("CIK0000320193.json", coverage["source_url"])
        # value pulled from "val".
        self.assertEqual(rows[-1][8], 383285000000)

    def test_string_cik_with_noise_normalized(self):
        """A noisy string CIK ('CIK0000320193') strips to the same padded form."""
        raw = _make_companyfacts()
        with patch("catalog.fetch.http_get",
                   side_effect=lambda url, timeout=60, user_agent=None: raw):
            _, _, coverage = providers_market.fetch_edgar_companyfacts("CIK0000320193")
        self.assertEqual(coverage["cik"], "0000320193")

    def test_unit_priority_usd_over_shares(self):
        """When both USD and shares are present, USD is chosen by default priority."""
        raw = _make_companyfacts(concepts={
            "NetIncomeLoss": {
                "shares": [_obs("2023-09-30", 100)],
                "USD": [_obs("2023-09-30", 99803000000)],
            },
        })
        with patch("catalog.fetch.http_get",
                   side_effect=lambda url, timeout=60, user_agent=None: raw):
            _, rows, _ = providers_market.fetch_edgar_companyfacts(
                320193, concepts=["NetIncomeLoss"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][3], "USD")
        self.assertEqual(rows[0][8], 99803000000)

    def test_units_priority_override(self):
        """An explicit units_priority can prefer shares over USD."""
        raw = _make_companyfacts(concepts={
            "NetIncomeLoss": {
                "shares": [_obs("2023-09-30", 100)],
                "USD": [_obs("2023-09-30", 99803000000)],
            },
        })
        with patch("catalog.fetch.http_get",
                   side_effect=lambda url, timeout=60, user_agent=None: raw):
            _, rows, _ = providers_market.fetch_edgar_companyfacts(
                320193, concepts=["NetIncomeLoss"], units_priority=["shares", "USD"])
        self.assertEqual(rows[0][3], "shares")
        self.assertEqual(rows[0][8], 100)

    def test_concepts_missing_populated(self):
        """A requested concept the filer doesn't report lands in concepts_missing,
        not an error."""
        raw = _make_companyfacts(concepts={
            "Revenues": {"USD": [_obs("2023-09-30", 383285000000)]},
        })
        with patch("catalog.fetch.http_get",
                   side_effect=lambda url, timeout=60, user_agent=None: raw):
            _, _, coverage = providers_market.fetch_edgar_companyfacts(
                320193, concepts=["Revenues", "Liabilities"])
        self.assertEqual(coverage["concepts_found"], ["Revenues"])
        self.assertEqual(coverage["concepts_missing"], ["Liabilities"])

    def test_dedupe_keeps_last_restated_value(self):
        """Two observations sharing (concept, unit, period_end, fy, form) collapse
        to one row keeping the LAST (restated) value in array order."""
        raw = _make_companyfacts(concepts={
            "Revenues": {"USD": [
                _obs("2023-09-30", 383000000000, accn="old"),
                _obs("2023-09-30", 383285000000, accn="restated"),
            ]},
        })
        with patch("catalog.fetch.http_get",
                   side_effect=lambda url, timeout=60, user_agent=None: raw):
            _, rows, coverage = providers_market.fetch_edgar_companyfacts(
                320193, concepts=["Revenues"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][8], 383285000000)
        self.assertEqual(coverage["rows"], 1)

    def test_missing_end_or_val_skipped(self):
        """Observations missing 'end' or 'val' are skipped."""
        raw = _make_companyfacts(concepts={
            "Revenues": {"USD": [
                {"val": 1, "fy": 2023, "fp": "FY", "form": "10-K"},        # no end
                {"end": "2023-09-30", "fy": 2023, "fp": "FY", "form": "10-K"},  # no val
                _obs("2022-09-24", 394328000000, fy=2022),                  # good
            ]},
        })
        with patch("catalog.fetch.http_get",
                   side_effect=lambda url, timeout=60, user_agent=None: raw):
            _, rows, _ = providers_market.fetch_edgar_companyfacts(
                320193, concepts=["Revenues"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][4], "2022-09-24")

    def test_sorted_by_concept_then_period_end(self):
        """Rows are sorted by (concept, period_end)."""
        raw = _make_companyfacts(concepts={
            "Revenues": {"USD": [
                _obs("2023-09-30", 2),
                _obs("2021-09-25", 1),
            ]},
            "Assets": {"USD": [_obs("2023-09-30", 9)]},
        })
        with patch("catalog.fetch.http_get",
                   side_effect=lambda url, timeout=60, user_agent=None: raw):
            _, rows, _ = providers_market.fetch_edgar_companyfacts(
                320193, concepts=["Revenues", "Assets"])
        keyed = [(r[2], r[4]) for r in rows]
        self.assertEqual(keyed, [
            ("Assets", "2023-09-30"),
            ("Revenues", "2021-09-25"),
            ("Revenues", "2023-09-30"),
        ])

    def test_zero_concepts_found_raises(self):
        """None of the requested concepts present -> ValueError."""
        raw = _make_companyfacts(concepts={
            "Revenues": {"USD": [_obs("2023-09-30", 1)]},
        })
        with patch("catalog.fetch.http_get",
                   side_effect=lambda url, timeout=60, user_agent=None: raw):
            with self.assertRaises(ValueError) as ctx:
                providers_market.fetch_edgar_companyfacts(
                    320193, concepts=["DoesNotExist"])
        self.assertIn("none of the requested concepts", str(ctx.exception))

    def test_invalid_cik_raises(self):
        """A CIK with no digits raises ValueError before any fetch."""
        with self.assertRaises(ValueError):
            providers_market.fetch_edgar_companyfacts("abc")

    def test_default_concepts_used_when_none(self):
        """concepts=None falls back to EDGAR_DEFAULT_CONCEPTS."""
        concepts = {c: {"USD": [_obs("2023-09-30", 1)]}
                    for c in providers_market.EDGAR_DEFAULT_CONCEPTS}
        raw = _make_companyfacts(concepts=concepts)
        with patch("catalog.fetch.http_get",
                   side_effect=lambda url, timeout=60, user_agent=None: raw):
            _, _, coverage = providers_market.fetch_edgar_companyfacts(320193)
        self.assertEqual(set(coverage["concepts_found"]),
                         set(providers_market.EDGAR_DEFAULT_CONCEPTS))
        self.assertEqual(coverage["concepts_missing"], [])


# ---------------------------------------------------------------------------
# http_get user_agent param — backward-compatible override
# ---------------------------------------------------------------------------

class TestHttpGetUserAgent(unittest.TestCase):

    def test_default_user_agent_unchanged(self):
        """http_get with no user_agent sends the module default USER_AGENT."""
        captured = {}

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return b""

        def fake_urlopen(req, timeout=60):
            captured["ua"] = req.headers.get("User-agent")
            return _FakeResp()

        with patch("catalog.fetch.urllib.request.urlopen", side_effect=fake_urlopen):
            fetch.http_get("https://example.test/x")
        self.assertEqual(captured["ua"], fetch.USER_AGENT)

    def test_user_agent_override_honored(self):
        """A provided user_agent overrides the default header."""
        captured = {}

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return b""

        def fake_urlopen(req, timeout=60):
            captured["ua"] = req.headers.get("User-agent")
            return _FakeResp()

        with patch("catalog.fetch.urllib.request.urlopen", side_effect=fake_urlopen):
            fetch.http_get("https://example.test/x", user_agent="Custom UA (a@b.c)")
        self.assertEqual(captured["ua"], "Custom UA (a@b.c)")


if __name__ == "__main__":
    unittest.main()
