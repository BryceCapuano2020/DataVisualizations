"""agents.consulting — the consulting genre package.

A second, real genre alongside agents.journalist. It registers a Genre into the
genre-neutral registry in core/genre.py (see genre.py in this package) WITHOUT
touching the certified data core or the integrity gate: consulting reuses the
shared data/visual surfaces verbatim and adds only a structured `payload`
(executive prose + a recommendation set). core/ never imports this package;
dependencies flow downward only (agents/* -> core/, never the reverse).
"""
