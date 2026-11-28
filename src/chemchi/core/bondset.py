"""The Bond-change set: the file chemchi writes, its reader, and its text.

A set is every bond a reaction step forms or breaks -- between the partners or
within either -- named on the partners' atoms. `chemchi pot propose` writes it;
`chemchi changes --against` and the chain's later commands read it. The file
carries its own `schema`, versioned like the report's: a changed key set bumps
it, and the reader refuses a schema it does not know.

The document's keys are the contract:

    schema        2
    partners      one or two entries, A then B: label, job, smiles, elements,
                  bonds
    changes       atoms (partner label and 0-based atom), classes and kind
    source        kind and value
    resolved      null in a partner set; the EC's numbering in its copy
"""
from __future__ import annotations

from typing import overload

from dataclasses import dataclass

from .explore_document import Document

SCHEMA = 2

TOP_KEYS = ("schema", "partners", "changes", "source", "resolved")
PARTNER_KEYS = ("label", "job", "smiles", "elements", "bonds")
CHANGE_KEYS = ("atoms", "classes", "kind")

KINDS = ("formed", "broken")

# The chain's distances, provisional until the first record. The
# covalent sum each one multiplies is the two elements' Cordero radii, the
# table `connectivity`'s bond rule uses.
ALIGNED_EXTRA = 1.2   # an Aligned EC holds each forming pair at sum + 1.2 A
TARGET_FORMED = 1.0   # a Target complex holds each formed bond at its sum
TARGET_BROKEN = 1.6   # ... and each broken bond at 1.6 x its sum

# How the printed set names each kind: a proposed change is "forms"/"breaks",
# the change the comparison saw is "formed"/"broken".
KIND_WORDS = {"formed": "forms", "broken": "breaks"}

# How the printed set names each source.
SOURCE_WORDS = {
    "mapped": "mapped reaction",
    "product": "given product",
    "class": "reaction class",
    "given": "given set",
    "enumeration": "enumeration",
}


class SetFileError(ValueError):
    """A set file that cannot be read: a schema or a JSON document the reader
    does not know."""


@dataclass
class BondSet(Document):
    schema: int | None
    partners: list
    changes: list
    source: dict | None
    resolved: dict | None


@overload
def as_set(document: BondSet) -> BondSet: ...


@overload
def as_set(document: dict) -> BondSet: ...


def as_set(document: BondSet | dict) -> BondSet:
    """The set record, whether the caller holds the record or the mapping it
    built."""
    if isinstance(document, BondSet) or not isinstance(document, dict):
        return document
    return BondSet(schema=document.get("schema"), partners=document.get("partners") or [],
                   changes=document.get("changes") or [],
                   source=document.get("source"), resolved=document.get("resolved"))


def partner(document: BondSet | dict, label: str) -> dict:
    """The partner whose `label` is `label`."""
    return next(item for item in as_set(document).partners if item["label"] == label)


def element(document: BondSet | dict, atom: tuple[str, int] | list) -> str:
    """The element of a `[label, index]` atom pair."""
    label, index = atom
    return partner(document, label)["elements"][index]


def change_atoms(change: dict) -> tuple:
    """A change's two atoms as `((label, index), (label, index))`."""
    return tuple((atom[0], atom[1]) for atom in change["atoms"])


def change_key(change: dict) -> tuple:
    """A change ordered for sorting: its atoms, then its kind, so two
    documents of one reaction list their changes in one order."""
    return (change_atoms(change), change["kind"])


def chosen_change(document: BondSet | dict) -> int:
    """The index in `document["changes"]` of the change a writer puts first:
    the bond formed between the partners that involves no hydrogen, ties to
    the lowest A atom then B atom; a bond to H only when every bond formed
    between the partners carries one. It orders the changes; a schema-2 file
    stores no index for it.

    Raises `SetFileError` when no bond forms between the partners, because
    such a set is not a reaction of two partners.
    """
    from .graph import FORMED

    document = as_set(document)
    formed = [change for change in document.changes if change["kind"] == FORMED]
    between = [change for change in formed
               if change["atoms"][0][0] != change["atoms"][1][0]]
    if not between:
        raise SetFileError("the set forms no bond between the partners: "
                           "a reaction of two partners forms one")
    heavy = [change for change in between
             if "H" not in (element(document, change["atoms"][0]),
                            element(document, change["atoms"][1]))]
    candidates = heavy or between

    def key(change: dict):
        first, second = change["atoms"]
        # `atoms` is A first then B (the writer normalises it), so the tie is
        # on the A atom, then the B atom.
        return (first[1], second[1])

    chosen = min(candidates, key=key)
    return document.changes.index(chosen)


def numbering(document: BondSet | dict) -> tuple:
    """Every partner atom's number in partner numbering -- A's atoms, then
    B's -- and the element list that numbering gives: `({(label, atom):
    number}, elements)`."""
    document = as_set(document)
    index: dict = {}
    labels: list = []
    for item in document.partners:
        for position, element in enumerate(item["elements"]):
            index[(item["label"], position)] = len(labels)
            labels.append(element)
    return index, labels


def partner_graph(document: BondSet | dict):
    """The two partners as one labelled graph over partner numbering, which
    is the graph an encounter complex's own bond graph must match."""
    from . import graph as graphs

    document = as_set(document)
    index, labels = numbering(document)
    bonds = [(index[(item["label"], first)], index[(item["label"], second)], "")
             for item in document.partners for first, second in item["bonds"]]
    return graphs.graph(labels, bonds)


def planned_graph(document: BondSet | dict):
    """The planned reaction as a condensed graph over the partners' atoms:
    every partner bond is kept unless the set breaks it, every formed change
    is a formed bond, and every broken change a broken bond.

    The graph is built in partner numbering; the comparison with a geometry's
    observed CGR is up to isomorphism, so an EC's own numbering needs no
    translation here.
    """
    from . import graph as graphs

    document = as_set(document)
    index, labels = numbering(document)
    before = {tuple(sorted((index[(item["label"], first)], index[(item["label"], second)])))
              for item in document.partners for first, second in item["bonds"]}
    formed: set[tuple[int, int]] = set()
    broken: set[tuple[int, int]] = set()
    for change in document.changes:
        pair = tuple(sorted(index[tuple(atom)] for atom in change["atoms"]))
        (formed if change["kind"] == graphs.FORMED else broken).add(pair)
    return graphs.cgr(labels, before, (before - broken) | formed)


def covalent_sum(first: str, second: str) -> float:
    """The two elements' Cordero covalent radii, summed -- the length every
    chain distance is measured from."""
    from .geometry import COVALENT_RADII

    return COVALENT_RADII[first] + COVALENT_RADII[second]


def constraints(document: BondSet | dict, stage: str, elements: list) -> list:
    """The distance constraints a resolved set asks for at one stage, as
    `(i, j, value)` triples in the encounter complex's numbering. `elements`
    is that complex's element list, in the numbering `resolved.changes` names.

    `aligned`: each bond the set forms between the partners at its covalent
    sum + `ALIGNED_EXTRA`; a bond formed inside a partner and a broken bond
    are not constrained. `target`: each formed bond, between the partners or
    not, at its sum x `TARGET_FORMED`, and each broken bond at its sum x
    `TARGET_BROKEN`.
    """
    document = as_set(document)
    resolved = document.resolved or {}
    rows = []
    for index, change in enumerate(document.changes):
        first, second = resolved["changes"][index]
        between = change["atoms"][0][0] != change["atoms"][1][0]
        length = covalent_sum(elements[first], elements[second])
        if stage == "aligned":
            if change["kind"] == "formed" and between:
                rows.append((first, second, length + ALIGNED_EXTRA))
        elif change["kind"] == "formed":
            rows.append((first, second, length * TARGET_FORMED))
        else:
            rows.append((first, second, length * TARGET_BROKEN))
    return rows


def lines(document: BondSet | dict) -> list:
    """The set as the step-1 question shows it: one line per change, every
    atom with its label, number and element, then the line naming the set's
    source. A resolved copy shows each change's encounter-complex numbers
    beside the partners'."""
    document = as_set(document)
    resolved = document.resolved
    parts = []
    for index, change in enumerate(document.changes):
        first, second = change["atoms"]
        text = (f"{KIND_WORDS.get(change['kind'], change['kind'])} "
                f"{first[0]}{first[1]}({element(document, first)})"
                f"–{second[0]}{second[1]}({element(document, second)})")
        if resolved:
            ec_first, ec_second = resolved["changes"][index]
            text += f" [EC {ec_first}–{ec_second}]"
        parts.append(text)
    source = document.source or {}
    return [" · ".join(parts),
            f"source: {SOURCE_WORDS.get(source['kind'], source['kind'])}"]
