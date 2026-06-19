"""agents.industry_forecaster — the industry-forecaster genre package.

The genre self-registers into core's genre registry when
agents.industry_forecaster.genre is imported (mirroring agents/journalist/genre.py
and agents/market_research/genre.py). This package __init__ stays a thin marker:
registration is a side effect of importing `.genre` from an entrypoint, NOT of
importing the package itself — matching the journalist/market-research convention
(its genre.py is the seam the entrypoint imports, not its package). Stdlib only.
"""
