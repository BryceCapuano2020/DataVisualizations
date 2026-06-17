#!/usr/bin/env python3
"""genre.py — a genre-NEUTRAL protocol + registry for agent genres.

A "genre" is the editorial personality of an agent that emits Story bundles (the
data-journalist is the first and default genre; others can register later). This
module owns ONLY the genre-neutral seam:

  * a Genre descriptor — what a genre must declare to drive the submit gate, and
  * a registry — register(genre) / resolve(agent_type) so submit.py can look up
    the right genre for a given bundle's `agent_type` without knowing any genre's
    specifics.

GENRE-BLINDNESS / IMPORT DIRECTION — this module must NOT import anything from
`agents/*`. It defines the protocol and registry; the actual genre objects are
registered BY their own packages (e.g. agents/journalist/genre.py calls
register(...) at import time). Dependencies flow downward only: agents/* depends
on core/, never the reverse. (Mirror of integrity.py / bundle_size.py: core/ is
the shared, genre-neutral rail.)

DEFAULT GENRE — absence of an `agent_type` on a bundle means the journalist:
resolve(None) and resolve("") both return the genre registered under
DEFAULT_AGENT_TYPE ("journalist"). An unknown, non-empty agent_type is an error
(ValueError) — fail loud rather than silently mis-gate a bundle. The default
genre object itself lives in (and is registered by) the journalist package; this
module only knows the default's *name*, not its contents.

Stdlib only (runs in the scheduled-agent env, no pip).
"""

from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence


# The genre that applies when a bundle declares no `agent_type`. Absence ==
# journalist. The matching Genre object is registered by agents/journalist/genre.py
# on import; this module only knows the name so it stays free of journalist code.
DEFAULT_AGENT_TYPE = "journalist"


# payload_validator hook: inspects a bundle/payload and returns a list of
# human-readable error strings (empty == clean). Genre-blind: bundle -> errors.
PayloadValidator = Callable[[dict], Sequence[str]]

# editorial_checks hook: takes the bundle PLUS a finding_factory the caller supplies
# (so the caller's own Finding type is produced) and returns the genre's editorial
# findings. The factory is opaque here (the genre and caller agree on its shape);
# from this module's view it is (bundle, finding_factory) -> findings. Kept distinct
# from PayloadValidator because it carries that second argument.
EditorialChecks = Callable[[dict, Any], Sequence[Any]]


@dataclass(frozen=True)
class Genre:
    """The genre-neutral contract a genre declares to drive the submit gate.

    Fields:
      agent_type:          the bundle's `agent_type` value this genre answers to
                           (e.g. "journalist"). Used as the registry key.
      required_top_level:  the top-level fields a bundle of this genre MUST carry
                           (the genre-specific required envelope). submit.py uses
                           this in place of a hard-coded list.
      payload_validator:   optional hook(bundle) -> list[str] for genre-specific
                           payload checks. Default None == no-op.
      editorial_checks:    optional hook(bundle, finding_factory) -> findings for
                           genre-specific editorial findings, produced via the
                           caller-supplied finding_factory. Default None == no-op.
                           (The journalist adapter wraps editorial_journalist here.)

    Frozen so a registered genre is an immutable descriptor; required_top_level is
    normalized to a tuple at construction for the same reason.
    """

    agent_type: str
    required_top_level: tuple[str, ...]
    payload_validator: Optional[PayloadValidator] = None
    editorial_checks: Optional[EditorialChecks] = None

    def __post_init__(self):
        # Normalize required_top_level to an immutable tuple regardless of how it
        # was passed (list/tuple/other sequence), so callers can iterate it safely
        # and membership checks are cheap. object.__setattr__ because frozen=True.
        object.__setattr__(self, "required_top_level", tuple(self.required_top_level))


# ---------------------------------------------------------------------------
# Registry. Module-level so registration via import side effect is visible to any
# importer. Idempotent: re-registering the same agent_type REPLACES the prior
# entry (last writer wins) rather than raising — tests and re-imports must be safe.
# ---------------------------------------------------------------------------
_REGISTRY: dict[str, Genre] = {}


def register(genre: Genre) -> None:
    """Register (or replace) a genre under its agent_type.

    Re-registering the same agent_type replaces the prior entry (idempotent /
    last-writer-wins) so repeated imports in tests do not raise.
    """
    if not isinstance(genre, Genre):
        raise TypeError(f"register() expects a Genre, got {type(genre).__name__}.")
    if not isinstance(genre.agent_type, str) or not genre.agent_type:
        raise ValueError("Genre.agent_type must be a non-empty string.")
    _REGISTRY[genre.agent_type] = genre


def resolve(agent_type: Optional[str]) -> Genre:
    """Resolve a bundle's `agent_type` to its registered Genre.

    None or "" => the default genre (DEFAULT_AGENT_TYPE, i.e. journalist): absence
    of an agent_type means the journalist. A non-empty agent_type that was never
    registered raises ValueError (fail loud). If even the default genre has not
    been registered yet (no genre package imported), raises a clear LookupError —
    in practice importing the journalist package registers it on import.
    """
    key = agent_type if agent_type else DEFAULT_AGENT_TYPE
    genre = _REGISTRY.get(key)
    if genre is not None:
        return genre

    if key == DEFAULT_AGENT_TYPE:
        raise LookupError(
            f"Default genre {DEFAULT_AGENT_TYPE!r} is not registered. Import the "
            "genre's package (e.g. `import agents.journalist.genre`) so it "
            "self-registers before calling resolve()."
        )
    raise ValueError(
        f"Unknown agent_type {agent_type!r}. Registered genres: "
        f"{sorted(_REGISTRY)}."
    )
