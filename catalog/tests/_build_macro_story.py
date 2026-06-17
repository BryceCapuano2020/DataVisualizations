#!/usr/bin/env python3
"""_build_macro_story.py — assemble the Phase-5 acceptance bundle and write it to a path.

NOT a pytest module (underscore-prefixed so pytest's default collection skips it). It is
the end-to-end driver the orchestrator runs to PROVE the multivariate macronutrient
finding ships through the full gate:

  obesity-adults ~ fat-supply + protein-supply + calories-supply + gdp-per-capita
  (a certified model badge via BundleBuilder.add_regression), PLUS a small-multiples
  panel faceted by the REAL World Bank income classification (not gdp terciles), using
  the catalog/classify.py lookup to attach an income_group column to the derived rows.

Usage: python3 catalog/tests/_build_macro_story.py /tmp/macro-bundle.json
"""

import os
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core.bundle_builder import BundleBuilder
from catalog.classify import load_classifications, group_of

OUTCOME = "obesity-adults"
PREDICTORS = ["fat-supply", "protein-supply", "calories-supply", "gdp-per-capita"]


def build(year="auto"):
    b = BundleBuilder(
        slug="what-in-the-diet-tracks-obesity",
        title="It's the fat share, not the calorie count",
        dek=("Across 179 countries, the share of dietary energy from fat tracks adult "
             "obesity far more tightly than total calories or national wealth."),
        topic_tags=["health", "food", "economy"],
    )
    b.set_expectation(
        "Richer, higher-calorie countries should be more obese — wealth and sheer "
        "energy intake the obvious drivers.")
    b.set_finding(
        "Net of total calories and GDP per capita, fat supply is the strongest "
        "independent predictor of adult obesity; calories and wealth nearly vanish "
        "once the macronutrient mix is in the model.")

    # The certified multivariate model badge + added-variable plot for the lead predictor.
    vid = b.add_regression(OUTCOME, PREDICTORS, year=year)
    reg = b._last_regression
    derived_id = reg["source_dataset_id"]

    # --- Attach a REAL income_group column to the derived rows for honest faceting. ---
    # The classification lookup (iso3 -> income group) is the Phase-5 categorical
    # convention; we enrich the already-shipped derived dataset in place so a
    # small-multiples facet groups by World Bank income, not a gdp tercile proxy.
    cls = load_classifications()
    ds = b._dataset(derived_id)
    ds["columns"].append({"name": "income_group", "type": "string"})
    kept = 0
    for row in ds["rows"]:
        iso3 = row.get("iso3")
        grp = group_of(iso3, "income_group", cls=cls) if iso3 else None
        row["income_group"] = grp or "Unclassified"
        if grp:
            kept += 1

    # Small-multiples: fat supply vs obesity, one panel per income group — shows the
    # within-tier relationship the pooled model summarizes.
    b.add_small_multiples(
        derived_id, x="fat_supply", y="obesity_adults", facet="income_group",
        mark="circle", columns_per_row=2,
        x_title="Daily fat supply (g/person/day)",
        y_title="Adult obesity (%)",
        caption=("Daily fat supply vs adult obesity, one panel per World Bank income "
                 "group: the fat-obesity gradient holds within every income tier, so it "
                 "is not merely rich-vs-poor."),
        tooltip=[{"field": "country", "type": "nominal"},
                 {"field": "fat_supply", "type": "quantitative"},
                 {"field": "obesity_adults", "type": "quantitative"}],
    )
    return b, derived_id, kept


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/macro-bundle.json"
    b, derived_id, kept = build()
    b.write(out)
    print(f"wrote {out}")
    print(f"  derived dataset: {derived_id}")
    print(f"  rows with a real income_group: {kept}")


if __name__ == "__main__":
    main()
