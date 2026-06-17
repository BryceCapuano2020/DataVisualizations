"""agents.market_research — the market-research genre package.

The genre self-registers into core's genre registry when agents.market_research.genre
is imported (mirroring agents/journalist/genre.py). This package __init__ stays a thin
marker: registration is a side effect of importing `.genre` from an entrypoint, NOT of
importing the package itself — matching the journalist convention (its genre.py is the
seam the entrypoint imports, not its package). Stdlib only.
"""
