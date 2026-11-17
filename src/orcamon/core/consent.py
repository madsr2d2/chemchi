"""The Consent block: what `candidates.json` records of how each exploration
input got its value (ADR 0059).

The block is `{"supplied", "defaults", "unknown", "crest_ok"}`. The first
three partition `NAMES`, each list in that fixed order. `supplied` means the
input was explicitly supplied at some point in this folder -- it records
explicitness, not a person's approval, and not necessarily where today's
value came from -- and it stays once set. `defaults` is a known default
choice this implementation made. `unknown` is an input with no default that
was never supplied, or whose history an older file never recorded: a
schema-2 file is never given a reconstructed history. `crest_ok` names the
partners whose conformer search has a recorded acceptance; the plan owns it.
"""
from __future__ import annotations

from collections.abc import Iterable

from . import candidates
SUPPLIED = "supplied"
DEFAULT = "defaults"
UNKNOWN = "unknown"

NAMES = ("bounds", "region", "starts", "solvent", "ceiling", "poses",
         "conformers")
KEYS = ("supplied", "defaults", "unknown", "crest_ok")


def block(supplied: Iterable[str] = (), defaults: Iterable[str] = (),
          crest_ok: Iterable[str] = ()) -> dict:
    """The block that names `supplied` and `defaults`; every other name is
    unknown, and each list follows the canonical order."""
    supplied, defaults = set(supplied), set(defaults)
    chosen = supplied | defaults
    return {SUPPLIED: [name for name in NAMES if name in supplied],
            DEFAULT: [name for name in NAMES
                      if name in defaults and name not in supplied],
            UNKNOWN: [name for name in NAMES if name not in chosen],
            "crest_ok": list(crest_ok)}


def recorded(document: candidates.Candidates) -> bool:
    """Whether the document carries a Consent block."""
    return isinstance(document.consent, dict)


def current(document: candidates.Candidates) -> dict:
    """The document's Consent block; a document that has none is migrated
    first."""
    migrate(document)
    found = document.consent
    return found if isinstance(found, dict) else block()


def migrate(document: candidates.Candidates) -> None:
    """Give a document with no Consent block schema 3 and a block that
    records every name as unknown: what an older file's choices were was
    never written down."""
    if recorded(document):
        return
    document.schema = candidates.SCHEMA
    document.consent = block()


def note(document: candidates.Candidates, name: str, how: str) -> None:
    """Record that `name` was `how` -- SUPPLIED or DEFAULT -- by the command
    running now. A supplied name stays supplied; a default is recorded only
    over an unknown name, since a name already recorded as a default or
    supplied holds its provenance."""
    held = current(document)
    kinds = {kind: set(held[kind]) for kind in (SUPPLIED, DEFAULT)}
    if name in kinds[SUPPLIED]:
        return
    if how == SUPPLIED:
        kinds[SUPPLIED].add(name)
        kinds[DEFAULT].discard(name)
    elif name not in kinds[DEFAULT]:
        kinds[DEFAULT].add(name)
    document.consent = block(kinds[SUPPLIED], kinds[DEFAULT],
                             held["crest_ok"])


def enumeration(prior: candidates.Candidates | None, *, bounds: bool,
                region: bool) -> dict:
    """The block a new enumeration writes: `bounds` and `region` supplied or
    default as the command line says, the published starts, ceiling, poses
    and conformers defaults, and the solvent unknown (it has no default).
    Over a schema-3 file the names it supplied stay supplied and its
    `crest_ok` stays; over a schema-2 file the poses, conformers and solvent
    are unknown, since their old values live on in other files and their
    history was never written."""
    supplied = {name for name, flagged in (("bounds", bounds),
                                           ("region", region)) if flagged}
    defaults = {"starts", "ceiling"} | ({"bounds", "region"} - supplied)
    crest_ok: list = []
    if prior is not None and isinstance(prior.consent, dict):
        supplied |= set(prior.consent[SUPPLIED])
        defaults |= {"poses", "conformers"}
        crest_ok = prior.consent["crest_ok"]
    elif prior is None:
        defaults |= {"poses", "conformers"}
    return block(supplied, defaults, crest_ok)
