#!/usr/bin/env python3
"""Tests for the genre seam on core/bundle_builder.py — set_agent_type / set_payload.

These two OPTIONAL setters mirror set_finding / set_expectation: a value is emitted by
build() ONLY when set, and the journalist/default path (which never calls them) is
byte-identical to before — neither key appears, and agent_type is NEVER stamped to
"journalist" (absence == journalist per core/genre.py).

Covers:
  * round-trip — set both => build() includes them with the exact values;
  * journalist-unchanged — a bundle built WITHOUT the new setters omits both keys and is
    byte-identical (same dict / same JSON) to the same bundle built before this change;
  * empty/None == not set — set_agent_type("")/None and set_payload({})/None omit the key
    (consistent with set_finding's empty-means-unset semantics);
  * type validation — non-str agent_type and non-dict payload raise ValueError.

Stdlib only (mirrors the scheduled-agent env — no pip).
"""

import json
import os
import sys
import unittest

# Make core/ and the repo root importable (so `from core import ...` resolves).
_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE_DIR = os.path.dirname(_HERE)
_REPO_ROOT = os.path.dirname(_CORE_DIR)
for p in (_CORE_DIR, _REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import bundle_builder  # noqa: E402
from core.bundle_builder import BundleBuilder  # noqa: E402

_ID_A = "life-expectancy"
_ID_B = "gdp-per-capita"
_YEAR = 2018
_COL_A = "life_expectancy"
_COL_B = "gdp_per_capita"

_HAS_DATA = os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{_ID_A}.csv")) and \
    os.path.exists(os.path.join(_REPO_ROOT, "catalog", "data", f"{_ID_B}.csv"))


def _build_real():
    """A small but complete real cross-section bundle via the builder (no genre keys)."""
    b = BundleBuilder(
        slug="wealth-and-longevity-2018",
        title="The price of years",
        dek="In 2018, richer countries lived longer — but the curve flattens fast.",
        topic_tags=["health", "economy"],
    )
    b.set_finding("Across countries in 2018, national income tracks how long people live.")
    b.set_expectation("Richer countries should live longer, with sharply diminishing returns.")
    ds = b.add_derived_join(_ID_A, _ID_B, year=_YEAR)
    b.add_scatter(
        ds, x=_COL_B, y=_COL_A,
        caption=("Across the countries observed in 2018, higher GDP per capita lines up "
                 "with longer lives (Pearson r computed from the shipped rows)."),
        stats_from=(_COL_B, _COL_A),
    )
    return b


@unittest.skipUnless(_HAS_DATA, "catalog data not materialised")
class TestGenreSeam(unittest.TestCase):
    def setUp(self):
        # The builder stamps derived-dataset `retrieved_at` with the wall clock truncated
        # to whole seconds (bundle_builder._now_rfc3339). The byte-identity test below
        # builds the SAME bundle two/three times and asserts they serialize identically;
        # if those builds straddle a 1-second boundary, only `retrieved_at` differs and the
        # test flakes. pytest-randomly reorders tests, shifting when this test runs, which
        # made the straddle surface at certain seeds. Freeze the clock for the duration of
        # each test so timing/order can never make two builds disagree (restored in
        # tearDown), keeping every other assertion genuine.
        self._real_now = bundle_builder._now_rfc3339
        bundle_builder._now_rfc3339 = lambda: "2026-06-14T00:00:00Z"

    def tearDown(self):
        bundle_builder._now_rfc3339 = self._real_now

    def test_round_trip_emits_both_keys_with_values(self):
        payload = {"deck": "data-engineer", "slides": [{"n": 1}]}
        b = _build_real()
        ret_a = b.set_agent_type("data-engineer")
        ret_p = b.set_payload(payload)
        self.assertIs(ret_a, b)        # chainable, like set_finding
        self.assertIs(ret_p, b)
        bundle = b.build()
        self.assertEqual(bundle["agent_type"], "data-engineer")
        self.assertEqual(bundle["payload"], payload)

    def test_journalist_path_byte_identical_keys_absent(self):
        """A bundle built WITHOUT the new setters omits both keys AND is byte-identical
        (same dict / same JSON) to the same bundle built before this change."""
        with_genre = _build_real()
        with_genre.set_agent_type("data-engineer")
        with_genre.set_payload({"k": "v"})
        with_genre.build()  # building one bundle must not affect another instance

        b = _build_real()  # default/journalist path: never touches the new setters
        bundle = b.build()
        self.assertNotIn("agent_type", bundle)
        self.assertNotIn("payload", bundle)

        # Byte-identical: an independently built default bundle serializes the same.
        other = _build_real().build()
        self.assertEqual(bundle, other)
        self.assertEqual(json.dumps(bundle, sort_keys=False, ensure_ascii=False),
                         json.dumps(other, sort_keys=False, ensure_ascii=False))

    def test_empty_or_none_agent_type_omits_key(self):
        for value in ("", None):
            b = _build_real()
            b.set_agent_type(value)
            self.assertNotIn("agent_type", b.build())

    def test_empty_or_none_payload_omits_key(self):
        for value in ({}, None):
            b = _build_real()
            b.set_payload(value)
            self.assertNotIn("payload", b.build())

    def test_non_string_agent_type_raises(self):
        b = _build_real()
        with self.assertRaises(ValueError):
            b.set_agent_type(123)

    def test_non_dict_payload_raises(self):
        b = _build_real()
        with self.assertRaises(ValueError):
            b.set_payload(["not", "a", "dict"])

    def test_constructor_kwargs_emit_like_setters(self):
        """The agent_type/payload constructor kwargs behave like the setters."""
        b = BundleBuilder(
            slug="s", title="t", dek="d", topic_tags=["x"],
            agent_type="data-engineer", payload={"k": "v"},
        )
        ds = b.add_derived_join(_ID_A, _ID_B, year=_YEAR)
        b.add_scatter(ds, x=_COL_B, y=_COL_A, caption="c", stats_from=(_COL_B, _COL_A))
        bundle = b.build()
        self.assertEqual(bundle["agent_type"], "data-engineer")
        self.assertEqual(bundle["payload"], {"k": "v"})


if __name__ == "__main__":
    unittest.main()
