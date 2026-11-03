"""The Candidates document: the file `orcamon propose --enumerate` writes and
`orcamon explore` reads and updates.

A Candidates document is one Reaction folder's state. It holds the partners as
a set holds them (with the screen's optimised energy once it has run), the
enumeration's bounds and Search region, the run's solvent and open-shell
choice once the product screen has asked for them, the Energy ceiling and the
number of starts once they are chosen, and one entry per Candidate: its rank,
its set (the set file's `changes`), its product molecules, and its screen
result.

The document is versioned like the report and the set: a changed key set bumps
`schema`, and the reader refuses a schema it does not know.

    schema       2
    partners     one or two entries, A then B, as the set file holds them;
                 the screen adds each partner's `energy_kj`
    bounds       max_form, max_break, max_changes
    region       the Search region's atoms as [label, index], or null
    source       how the Candidates were made: `enumerated`, or `mapped` or
                 `product` with the reaction or product that restricted them
    solvent      the ALPB solvent's name, null for gas phase, or null until
                 the screen names it
    open_shell   whether open-shell products may run, or null until the screen
    ceiling      the Energy ceiling in kJ/mol, or null until chosen
    starts       how many starts each Candidate's TS search takes, 1 or more
    candidates   rank, changes, products, screen; the screen's keys are
                 stable, product_energy_kj (the products' summed energy in
                 kJ/mol), above_ceiling and open_shell
"""
from __future__ import annotations

import json
from pathlib import Path

SCHEMA = 2

TOP_KEYS = ("schema", "partners", "bounds", "region", "source", "solvent",
            "open_shell", "ceiling", "starts", "candidates")
BOUND_KEYS = ("max_form", "max_break", "max_changes")
CANDIDATE_KEYS = ("rank", "changes", "products", "screen")
PRODUCT_KEYS = ("smiles", "charge", "unpaired")
SCREEN_KEYS = ("stable", "product_energy_kj", "above_ceiling", "open_shell")


class CandidatesFileError(ValueError):
    """A Candidates file that cannot be read: a schema or a JSON document the
    reader does not know."""


def read(path) -> dict:
    """The Candidates document `path` holds. A schema this orcamon does not
    know is refused, naming it, before any of the document is used."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise CandidatesFileError(f"{path}: the Candidates cannot be read "
                                  f"({exc})") from None
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise CandidatesFileError(f"{path}: the Candidates are not JSON "
                                  f"({exc})") from None
    if not isinstance(document, dict):
        raise CandidatesFileError(f"{path}: the Candidates are not a JSON document")
    schema = document.get("schema")
    if schema != SCHEMA:
        raise CandidatesFileError(
            f"{path}: Candidates schema {schema!r} is unknown: this orcamon "
            f"reads schema {SCHEMA}")
    return document


def write(path, document: dict) -> bool:
    """Write `document` as `path`, returning whether it replaced a file that
    was there. The document is written whole and never merged."""
    target = Path(path)
    replaced = target.exists()
    try:
        target.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    except OSError as exc:
        raise CandidatesFileError(f"{path}: the Candidates cannot be written "
                                  f"({exc})") from None
    return replaced


def candidate(document: dict, rank: int) -> dict:
    """The Candidate of `rank`, or a `CandidatesFileError` naming the range
    the document has."""
    for item in document["candidates"]:
        if item["rank"] == rank:
            return item
    count = len(document["candidates"])
    raise CandidatesFileError(
        f"rank {rank}: the document has {count} Candidate"
        f"{'s' if count != 1 else ''} (1-{count})" if count else
        f"rank {rank}: the document has no Candidates")


def source(document: dict) -> dict:
    """The set source of a Candidate the enumeration wrote: the presentation
    asked for, or the enumeration and the bounds and region it was run with."""
    found = document.get("source") or {"kind": "enumerated"}
    if found.get("kind") != "enumerated":
        return {"kind": found["kind"], "value": found.get("value")}
    bounds = document["bounds"]
    value = (f"form<={bounds['max_form']} break<={bounds['max_break']} "
             f"changes<={bounds['max_changes']}")
    if document["region"] is not None:
        atoms = " ".join(f"{label}{index}" for label, index in document["region"])
        value += f" region {atoms}"
    return {"kind": "enumeration", "value": value}


def is_mapped(document: dict) -> bool:
    """Whether a given mapped reaction made this document: one Candidate, the
    one consent point `explore` gives it."""
    return (document.get("source") or {}).get("kind") == "mapped"
