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

    schema       3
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
    consent      the Consent block (`core/consent.py`, ADR 0059): which
                 inputs were supplied, are known defaults or are unknown,
                 and the partners whose conformer search is accepted. Schema
                 3 added it; a schema-2 file has none, and the reader still
                 accepts it.
"""
from __future__ import annotations

from typing import overload

import re
from dataclasses import dataclass, field
from pathlib import Path

from .explore_document import MISSING, Document, Missing

SCHEMA = 3
READABLE_SCHEMAS = (2, 3)

TOP_KEYS = ("schema", "partners", "bounds", "region", "source", "solvent",
            "open_shell", "ceiling", "starts", "candidates", "consent")
BOUND_KEYS = ("max_form", "max_break", "max_changes")
CANDIDATE_KEYS = ("rank", "changes", "products", "screen")
PRODUCT_KEYS = ("smiles", "charge", "unpaired")
SCREEN_KEYS = ("stable", "product_energy_kj", "above_ceiling", "open_shell")


class CandidatesFileError(ValueError):
    """A Candidates file that cannot be read: a schema or a JSON document the
    reader does not know."""


_ORGANIC_ATOMS = ("Cl", "Br", "B", "C", "N", "O", "P", "S", "F", "I",
                  "b", "c", "n", "o", "p", "s")
_BRACKET_ATOM_RE = re.compile(r"([A-Z][a-z]?|[a-z])")
_BRACKET_CHARGE_RE = re.compile(r"([+-]+)(\d*)")


def _smiles_atoms(smiles: str) -> tuple[list, list]:  # noqa: C901, PLR0912, PLR0915
    """A SMILES's atoms as `(element, formal charge)` and the atom numbers a
    bond joins. Branches, ring closures and bond symbols are followed; bond
    orders are not needed for the charge rule. Only a bracket atom can carry
    a charge, so its `[S+]`-style annotation is the charge."""
    atoms: list = []
    edges: list = []
    branches: list = []
    rings: dict = {}
    previous = None
    index = 0

    def add(element: str, charge: int) -> None:
        nonlocal previous
        atoms.append((element, charge))
        if previous is not None:
            edges.append((previous, len(atoms) - 1))
        previous = len(atoms) - 1

    while index < len(smiles):
        char = smiles[index]
        if char == "[":
            end = smiles.find("]", index)
            if end < 0:
                break
            body = smiles[index + 1:end]
            found = _BRACKET_ATOM_RE.match(body)
            element = found.group(0) if found else body[:1]
            charge = 0
            charged = _BRACKET_CHARGE_RE.search(body)
            if charged is not None:
                count = int(charged.group(2)) if charged.group(2) \
                    else len(charged.group(1))
                charge = count if charged.group(1)[0] == "+" else -count
            add(element.upper(), charge)
            index = end + 1
        elif char == "%":
            number = smiles[index + 1:index + 3]
            index += 3
            if previous is not None:
                if number in rings:
                    edges.append((rings.pop(number), previous))
                else:
                    rings[number] = previous
        elif char.isdigit():
            if previous is not None:
                if char in rings:
                    edges.append((rings.pop(char), previous))
                else:
                    rings[char] = previous
            index += 1
        elif char == "(":
            branches.append(previous)
            index += 1
        elif char == ")":
            previous = branches.pop() if branches else previous
            index += 1
        elif char == ".":
            previous = None
            index += 1
        elif char in "-=#:$/\\":
            index += 1
        else:
            two = smiles[index:index + 2]
            if two in ("Cl", "Br"):
                add(two, 0)
                index += 2
            elif smiles[index:index + 1] in _ORGANIC_ATOMS:
                add(char.upper(), 0)
                index += 1
            else:
                index += 1
    return atoms, edges


def charge_separation(smiles: str) -> int:
    """A molecule's Charge separation: the sum of its atoms' absolute formal
    charges, with every bond between two atoms of opposite charge counted as
    neutral. One bond neutralises one unit on each atom, so `[C-]#[O+]`,
    `[N+]–[O-]` and `[B-]–[N+]` measure none while two charges with no bond
    between them count in full."""
    if not smiles:
        return 0
    atoms, edges = _smiles_atoms(smiles)
    remaining = [abs(charge) for _element, charge in atoms]
    for first, second in edges:
        if atoms[first][1] * atoms[second][1] < 0:
            units = min(remaining[first], remaining[second])
            remaining[first] -= units
            remaining[second] -= units
    return sum(remaining)


def _partner_charge(tree, partner: dict) -> int | None:
    """The whole system's charge in a partner job's ORCA input, or None when
    the job states none. A multilayer input states the whole system in its
    total layer."""
    if tree is None:
        return None
    from .orca_input import read_input, whole_system_charge

    return whole_system_charge(
        read_input(Path(tree) / partner.get("job", "") / "job.inp"))[0]


@dataclass
class Candidates(Document):
    schema: int
    partners: list
    bounds: dict
    region: list | None
    source: dict
    solvent: str | None
    open_shell: bool | None
    ceiling: float | None
    starts: int | None
    candidates: list
    consent: dict | Missing = MISSING
    # Whether the file this record was read from carried no Consent block
    # (a schema-2 file): the fact survives the migration write, so the plan
    # can say `not recorded` for the invocation that read it.
    entered_unrecorded: bool = field(init=False, default=False,
                                     metadata={"derived": True})

    def __post_init__(self) -> None:
        self.entered_unrecorded = self.consent is MISSING


def read_candidates_value(document: dict) -> Candidates:
    """One in-memory Candidates mapping as its record, as the writer's caller
    built it."""
    return Candidates(schema=document.get("schema", SCHEMA),
                      partners=document.get("partners") or [],
                      bounds=document.get("bounds") or {},
                      region=document.get("region"),
                      source=document.get("source") or {"kind": "enumerated"},
                      solvent=document.get("solvent"),
                      open_shell=document.get("open_shell"),
                      ceiling=document.get("ceiling"),
                      starts=document.get("starts"),
                      candidates=document.get("candidates") or [],
                      consent=document.get("consent", MISSING))


@overload
def as_candidates(document: Candidates) -> Candidates: ...


@overload
def as_candidates(document: dict) -> Candidates: ...


def as_candidates(document: Candidates | dict) -> Candidates:
    """The Candidates record, whether the caller holds the record or the
    mapping it built."""
    if isinstance(document, Candidates) or not isinstance(document, dict):
        return document
    return read_candidates_value(document)


def charge_free(document: Candidates | dict, candidate: dict,
                tree: Path | str | None = None) -> bool:
    """Whether a Candidate's product's Charge separation does not exceed the
    partners' own: a bonded pair of opposite charges counts as none, a
    separated ion pair or a remote zwitterion counts in full. The charge is
    read from the document's own SMILES, so the core needs no chemistry
    toolkit; a one-molecule partner with no SMILES reads it from
    its job input."""
    document = as_candidates(document)
    products = sum(charge_separation(product.get("smiles") or "")
                   for product in candidate.get("products") or [])
    partners = 0
    for partner in document.partners or []:
        smiles = partner.get("smiles") or ""
        charge = charge_separation(smiles) if smiles else _partner_charge(tree, partner)
        partners += abs(charge or 0)
    return products <= partners


def candidate(document: Candidates | dict, rank: int) -> dict:
    """The Candidate of `rank`, or a `CandidatesFileError` naming the range
    the document has."""
    document = as_candidates(document)
    for item in document.candidates:
        if item["rank"] == rank:
            return item
    count = len(document.candidates)
    raise CandidatesFileError(
        f"rank {rank}: the document has {count} Candidate"
        f"{'s' if count != 1 else ''} (1-{count})" if count else
        f"rank {rank}: the document has no Candidates")


def source(document: Candidates | dict) -> dict:
    """The set source of a Candidate the enumeration wrote: the presentation
    asked for, or the enumeration and the bounds and region it was run with."""
    document = as_candidates(document)
    found = document.source or {"kind": "enumerated"}
    if found.get("kind") != "enumerated":
        return {"kind": found["kind"], "value": found.get("value")}
    bounds = document.bounds
    value = (f"form<={bounds['max_form']} break<={bounds['max_break']} "
             f"changes<={bounds['max_changes']}")
    if document.region is not None:
        atoms = " ".join(f"{label}{index}" for label, index in document.region)
        value += f" region {atoms}"
    return {"kind": "enumeration", "value": value}


def is_mapped(document: Candidates | dict) -> bool:
    """Whether a given mapped reaction made this document: one Candidate, the
    one consent point `explore` gives it."""
    document = as_candidates(document)
    return (document.source or {}).get("kind") == "mapped"

