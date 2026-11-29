"""The Candidates document: the file `chemchi pot propose --enumerate` writes and
the `chemchi pot` step actions read and update.

A Candidates document is one Reaction folder's state. It holds the partners as
a set holds them, the enumeration's bounds and Search region, the run's
solvent once a plan has chosen it, the Energy ceiling and the number of starts
once they are chosen, and one entry per Candidate: its rank, its set (the set
file's `changes`) and its product molecules.

The document is versioned like the report and the set: a changed key set bumps
`schema`, and the reader refuses a schema it does not know.

    schema       5
    partners     one or two entries, A then B, as the set file holds them
    bounds       max_form, max_break, max_changes
    region       the Search region's atoms as [label, index], or null
    source       how the Candidates were made: `enumerated`, or `mapped` or
                 `product` with the reaction or product that restricted them
    solvent      the ALPB solvent's name, null for gas phase, or null until
                 a plan names it
    ceiling      the Energy ceiling in kJ/mol, or null until chosen
    starts       how many starts each Candidate's TS search takes, 1 or more
    candidates   rank, changes, products
    consent      the Consent block (`core/consent.py`): which
                 inputs were supplied, are known defaults or are unknown,
                 and the partners whose conformer search is accepted. Schema
                 3 added it; a schema-2 file has none, and the reader still
                 accepts it. Schema 4 dropped `open_shell`, each candidate's
                 `screen` and each partner's `energy_kj`: a schema-3 file's
                 recorded ones are read as absent. Schema 5 dropped `poses`
                 and `conformers` from the Consent block, since an
                 exploration no longer docks: an older file's two names are
                 read as absent.
"""
from __future__ import annotations

from typing import overload

import re
from dataclasses import dataclass, field

from .explore_document import MISSING, Document, Missing

SCHEMA = 5
READABLE_SCHEMAS = (2, 3, 4, 5)

TOP_KEYS = ("schema", "partners", "bounds", "region", "source", "solvent",
            "ceiling", "starts", "candidates", "consent")
BOUND_KEYS = ("max_form", "max_break", "max_changes")
CANDIDATE_KEYS = ("rank", "changes", "products")
PRODUCT_KEYS = ("smiles", "charge", "unpaired")


class CandidatesFileError(ValueError):
    """A Candidates file that cannot be read: a schema or a JSON document the
    reader does not know."""


_ORGANIC_ATOMS = ("Cl", "Br", "B", "C", "N", "O", "P", "S", "F", "I",
                  "b", "c", "n", "o", "p", "s")
_BRACKET_ATOM_RE = re.compile(r"([A-Z][a-z]?|[a-z])")
_BRACKET_CHARGE_RE = re.compile(r"([+-]+)(\d*)")
_BRACKET_H_RE = re.compile(r"H(\d*)")

# Valence-shell group electrons used for closed-shell octet checks on formal
# charges. Hypervalent third-row S and P accept 8, 10 or 12 valence electrons.
_GROUP_ELECTRONS = {
    "H": 1, "B": 3, "C": 4, "N": 5, "O": 6, "F": 7,
    "Si": 4, "P": 5, "S": 6, "Cl": 7, "Br": 7, "I": 7,
}
_HYPERVALENT_ELEMENTS = frozenset({"S", "P"})

# Bonded (+1, -1) dative or hypervalent motifs whose formal charges are a
# Lewis-structure convention for a closed-shell neutral group, keyed by
# `(positive_element, negative_element)` -> allowed bond orders. Ylides such
# as water oxide `[O+]-[O-]`, carbonyl ylides `[C-]-[O+]`/`[C-]=[O+]`, and
# `[C+]-[C-]`/`[C+]-[O-]` are intentionally excluded.
_NEUTRAL_DATIVE_PAIRS: dict[tuple[str, str], tuple[float, ...]] = {
    ("O", "C"): (3.0,),
    ("N", "C"): (1.0, 2.0, 3.0),
    ("N", "O"): (1.0, 2.0),
    ("N", "N"): (1.0, 2.0, 3.0),
    ("N", "B"): (1.0, 2.0, 3.0),
    ("O", "B"): (1.0, 2.0),
    ("P", "B"): (1.0,),
    ("S", "O"): (1.0,),
    ("P", "O"): (1.0,),
    ("S", "N"): (1.0,),
    ("P", "N"): (1.0,),
}

_ZWITTERION_POSITIVE = frozenset({"O", "N", "S", "P"})
_ZWITTERION_NEGATIVE = frozenset({"O", "N", "S", "F", "Cl", "Br", "I"})


def _bond_order(first_aromatic: bool, second_aromatic: bool,
                symbol: str | None) -> float:
    if symbol == "=":
        return 2.0
    if symbol == "#":
        return 3.0
    if symbol == ":":
        return 1.5
    if symbol == "-":
        return 1.0
    return 1.5 if (first_aromatic and second_aromatic) else 1.0


def _parse_bracket_atom(body: str) -> tuple[str, int, int, bool]:
    """Parse one `[...]` SMILES atom into `(element, charge, h_count, aromatic)`."""
    start = 0
    while start < len(body) and body[start].isdigit():
        start += 1
    trimmed = body[start:]
    found = _BRACKET_ATOM_RE.match(trimmed)
    raw = found.group(0) if found else trimmed[:1]
    element = raw.upper() if len(raw) == 1 else raw
    rest = trimmed[len(raw):].split(":", 1)[0]
    h_match = _BRACKET_H_RE.search(rest)
    h_count = ((int(h_match.group(1)) if h_match.group(1) else 1)
               if h_match is not None else 0)
    charge = 0
    charged = _BRACKET_CHARGE_RE.search(rest)
    if charged is not None:
        count = int(charged.group(2)) if charged.group(2) \
            else len(charged.group(1))
        charge = count if charged.group(1)[0] == "+" else -count
    return element, charge, h_count, raw.islower()


class _SmilesGraph:
    """Minimal pure-Python SMILES bond-order graph for formal-charge checks."""

    def __init__(self) -> None:
        self.atoms: list = []
        self.edges: list = []
        self.branches: list = []
        self.rings: dict = {}
        self.previous: int | None = None
        self.pending: str | None = None

    def add(self, element: str, charge: int, h_count: int, aromatic: bool) -> None:
        pos = len(self.atoms)
        self.atoms.append((element, charge, h_count, aromatic))
        if self.previous is not None:
            order = _bond_order(self.atoms[self.previous][3], aromatic,
                                self.pending)
            self.edges.append((self.previous, pos, order))
        self.previous = pos
        self.pending = None

    def ring(self, number: str) -> None:
        if self.previous is None:
            self.pending = None
            return
        if number in self.rings:
            other, open_sym = self.rings.pop(number)
            order = _bond_order(self.atoms[other][3],
                                self.atoms[self.previous][3],
                                self.pending or open_sym)
            self.edges.append((other, self.previous, order))
        else:
            self.rings[number] = (self.previous, self.pending)
        self.pending = None

    def step(self, smiles: str, index: int) -> int:
        char = smiles[index]
        if char == "[":
            end = smiles.find("]", index)
            if end < 0:
                return len(smiles)
            self.add(*_parse_bracket_atom(smiles[index + 1:end]))
            return end + 1
        if char == "%":
            self.ring(smiles[index + 1:index + 3])
            return index + 3
        if char.isdigit():
            self.ring(char)
            return index + 1
        if char in "().-=#:$/\\":
            self._punctuation(char)
            return index + 1
        return self._organic(smiles, index)

    def _punctuation(self, char: str) -> None:
        if char == "(":
            self.branches.append(self.previous)
        elif char == ")":
            self.previous = self.branches.pop() if self.branches else self.previous
            self.pending = None
        elif char == ".":
            self.previous = None
            self.pending = None
        elif char in "-=#:":
            self.pending = char

    def _organic(self, smiles: str, index: int) -> int:
        two = smiles[index:index + 2]
        if two in ("Cl", "Br"):
            self.add(two, 0, 0, False)
            return index + 2
        char = smiles[index]
        if char in _ORGANIC_ATOMS:
            self.add(char.upper(), 0, 0, char.islower())
        return index + 1


def _smiles_graph(smiles: str) -> tuple[list, list]:
    """A SMILES's atoms as `(element, formal_charge, total_valence)` and edges
    as `(first, second, bond_order)`. Only bracket atoms carry formal charge,
    so their explicit H count plus incident bond orders gives exact valence."""
    parser = _SmilesGraph()
    index = 0
    while index < len(smiles):
        index = parser.step(smiles, index)
    valences = [float(h_count)
                for _element, _charge, h_count, _ar in parser.atoms]
    for first, second, order in parser.edges:
        valences[first] += order
        valences[second] += order
    return ([(element, charge, valences[pos])
             for pos, (element, charge, _h, _ar) in enumerate(parser.atoms)],
            parser.edges)


def _closed_shell(element: str, charge: int, total_valence: float) -> bool:
    group = _GROUP_ELECTRONS.get(element)
    if group is None or abs(total_valence - round(total_valence)) > 1e-6:
        return False
    electrons = group - charge + round(total_valence)
    if element in _HYPERVALENT_ELEMENTS:
        return electrons in (8, 10, 12)
    return electrons == 8


def _charge_residuals(smiles: str) -> tuple[int, list, bool]:
    """Uncancelled formal charge magnitude, residual charged atoms
    `(element, charge, total_valence)`, and whether any uncancelled opposite
    charges sit on directly bonded atoms (a non-whitelisted ylide)."""
    if not smiles:
        return 0, [], False
    atoms, edges = _smiles_graph(smiles)
    remaining = [abs(charge) for _element, charge, _val in atoms]
    for first, second, order in edges:
        if atoms[first][1] * atoms[second][1] >= 0:
            continue
        if remaining[first] == 0 or remaining[second] == 0:
            continue
        pos_i, neg_i = (first, second) if atoms[first][1] > 0 else (second, first)
        pos_el, pos_q, pos_v = atoms[pos_i]
        neg_el, neg_q, neg_v = atoms[neg_i]
        allowed = _NEUTRAL_DATIVE_PAIRS.get((pos_el, neg_el))
        if allowed is None or round(order, 1) not in allowed:
            continue
        if not (_closed_shell(pos_el, pos_q, pos_v)
                and _closed_shell(neg_el, neg_q, neg_v)):
            continue
        units = min(remaining[pos_i], remaining[neg_i])
        remaining[pos_i] -= units
        remaining[neg_i] -= units
    bonded_ylide = any(
        atoms[first][1] * atoms[second][1] < 0
        and remaining[first] > 0 and remaining[second] > 0
        for first, second, _order in edges
    )
    residuals = [
        (atoms[pos][0], atoms[pos][1], atoms[pos][2])
        for pos, rem in enumerate(remaining) if rem > 0 for _ in range(rem)
    ]
    return sum(remaining), residuals, bonded_ylide


def charge_separation(smiles: str) -> int:
    """A molecule's Charge separation: the sum of its atoms' absolute formal
    charges after cancelling whitelisted closed-shell dative or hypervalent
    bonded pairs (`[C-]#[O+]`, `[N+][O-]`, `[N+][N-]`, `[B-][N+]`, `[S+][O-]`,
    etc.). Bonded ylides such as `[O+]-[O-]`, `[C-]-[O+]` and `[C+]-[C-]` are
    not cancelled and count in full."""
    return _charge_residuals(smiles)[0]


def is_stabilised_zwitterion(products: list, baseline: int = 0) -> bool:
    """Whether `products` carries exactly one extra closed-shell heteroatom
    `(+1, -1)` formal-charge pair above `baseline`, with no non-whitelisted
    bonded ylide such as `[O+]-[O-]`. From partners with no separation of
    their own the pair sits in one molecule, an intramolecular zwitterion
    such as an oxocarbenium alkoxide or a tetrahedral adduct: a pair split
    over two fragments is an ion pair, which is not proposed (ADR 0078)."""
    total = 0
    residuals: list = []
    charged_items = 0
    for item in products or ():
        if (item.get("unpaired") or 0) > 0:
            return False
        sep, res, bonded_ylide = _charge_residuals(item.get("smiles") or "")
        if bonded_ylide:
            return False
        total += sep
        residuals.extend(res)
        charged_items += bool(res)
    if baseline == 0 and charged_items > 1:
        return False
    if total != baseline + 2:
        return False
    pos = [atom for atom in residuals if atom[1] > 0]
    neg = [atom for atom in residuals if atom[1] < 0]
    ok_pos = [atom for atom in pos
              if atom[1] == 1 and atom[0] in _ZWITTERION_POSITIVE
              and _closed_shell(atom[0], 1, atom[2])]
    ok_neg = [atom for atom in neg
              if atom[1] == -1 and atom[0] in _ZWITTERION_NEGATIVE
              and _closed_shell(atom[0], -1, atom[2])]
    if baseline == 0:
        return (len(pos) == 1 and len(neg) == 1
                and len(ok_pos) == 1 and len(ok_neg) == 1)
    return (bool(ok_pos) and bool(ok_neg)
            and len(ok_pos) == len(pos) and len(ok_neg) == len(neg))


def baseline_charge_separation(document: Candidates | dict) -> int:
    """The partners' summed Charge separation from their recorded SMILES."""
    document = as_candidates(document)
    return sum(charge_separation(partner.get("smiles") or "")
               for partner in document.partners or ())


def candidate_needs_solvent(document: Candidates | dict,
                            candidate: dict) -> bool:
    """Whether an enumerated Candidate was admitted as a solvent-only
    stabilised heteroatom zwitterion (kept with `--solvent`, skipped in gas
    phase)."""
    document = as_candidates(document)
    if (document.source or {}).get("kind", "enumerated") != "enumerated":
        return False
    products = candidate.get("products") or []
    if not products:
        return False
    baseline = baseline_charge_separation(document)
    return is_stabilised_zwitterion(products, baseline)


@dataclass
class Candidates(Document):
    schema: int
    partners: list
    bounds: dict
    region: list | None
    source: dict
    solvent: str | None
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
    one consent point the step gives it."""
    document = as_candidates(document)
    return (document.source or {}).get("kind") == "mapped"

