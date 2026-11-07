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
import re
from pathlib import Path

from . import graph as graphs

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


_ORGANIC_ATOMS = ("Cl", "Br", "B", "C", "N", "O", "P", "S", "F", "I",
                  "b", "c", "n", "o", "p", "s")
_BRACKET_ATOM_RE = re.compile(r"([A-Z][a-z]?|[a-z])")
_BRACKET_CHARGE_RE = re.compile(r"([+-]+)(\d*)")


def _smiles_atoms(smiles: str) -> tuple[list, list]:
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


def _absolute_charge(smiles: str) -> int:
    """A molecule's total absolute formal charge, with an adjacent `[S+]` and
    `[O-]` pair counted as none: the pair is a sulfoxide's dative bond, not
    two ions (#358)."""
    if not smiles:
        return 0
    atoms, edges = _smiles_atoms(smiles)
    total = sum(abs(charge) for _element, charge in atoms)
    dative = 0
    for first, second in edges:
        one, other = atoms[first], atoms[second]
        if ((one == ("S", 1) and other == ("O", -1))
                or (one == ("O", -1) and other == ("S", 1))):
            dative += 1
    return total - 2 * dative


def _job_charge(tree, partner: dict) -> int | None:
    """The whole system's charge in a partner job's ORCA input, or None when
    the job states none. A multilayer input states the whole system in its
    total layer (#331)."""
    if tree is None:
        return None
    from .orca_input import read_input

    document = read_input(Path(tree) / partner.get("job", "") / "job.inp")
    if document is None:
        return None
    if document.multilayer and "total" in document.layers:
        return document.layers["total"][0]
    return document.charge


def charge_free(document: dict, candidate: dict, tree=None) -> bool:
    """Whether a Candidate's product holds no more absolute formal charge
    than the molecule, an adjacent `[S+]`-`[O-]` pair counting as none. The
    charge is read from the document's own SMILES, so the core needs no
    chemistry toolkit (#358); a one-molecule partner with no SMILES reads it
    from its job input (#331)."""
    products = sum(_absolute_charge(product.get("smiles") or "")
                   for product in candidate.get("products") or [])
    partners = 0
    for partner in document.get("partners") or []:
        smiles = partner.get("smiles") or ""
        charge = _absolute_charge(smiles) if smiles else _job_charge(tree, partner)
        partners += abs(charge or 0)
    return products <= partners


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


def _change_signature(candidate: dict) -> tuple:
    """The kinds and symmetry classes of a Candidate's changes: two symmetry
    images share it, and so can two different reactions, so it only screens
    the pairs the condensed graphs must decide (#399)."""
    return tuple(sorted(
        (change.get("kind"),
         tuple(sorted(change.get("classes") or [])))
        for change in candidate.get("changes") or []))


def _reaction_graph(partner: dict, candidate: dict) -> "graphs.Graph":
    """A Candidate's condensed graph of reaction over the partner's atoms:
    every bond of the molecule, kept, formed or broken."""
    before = {tuple(sorted(pair)) for pair in partner["bonds"]}
    after = set(before)
    for change in candidate.get("changes") or []:
        pair = tuple(sorted(atom[1] for atom in change["atoms"]))
        if change.get("kind") == graphs.FORMED:
            after.add(pair)
        else:
            after.discard(pair)
    return graphs.cgr(partner["elements"], before, after)


def symmetry_images(document: dict) -> dict:
    """Each Candidate rank mapped to the rank of the earlier Candidate it is a
    symmetry image of. Only a one-molecule document keeps its images; the
    two-partner path already collapses them, so it has none.

    Two Candidates are images when an isomorphism carries one's kept, formed
    and broken bonds onto the other's: an automorphism of the partner. The
    changes' `classes` screen the pairs first, since images always share them,
    and the condensed graphs decide: classes alone do not, because a bond
    formed on one arm and broken on the other shares the orbit multiset of a
    real image (#399)."""
    partners = document.get("partners") or []
    if len(partners) != 1:
        return {}
    partner = partners[0]
    groups: dict = {}
    for candidate in document.get("candidates") or []:
        groups.setdefault(_change_signature(candidate), []).append(candidate)
    images: dict = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        classes: list = []
        for candidate in sorted(members, key=lambda item: item["rank"]):
            reaction = _reaction_graph(partner, candidate)
            for representative, rank in classes:
                if graphs.mapping(reaction, representative) is not None:
                    images[candidate["rank"]] = rank
                    break
            else:
                classes.append((reaction, candidate["rank"]))
    return images
