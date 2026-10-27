"""`orcamon propose`: write a reaction's Bond-change set. Everything about
this command lives here.

The set names every bond a reaction step forms or breaks, between the
partners or within either, on the partners' own atoms. `--mapped` takes an
atom-mapped reaction SMILES and translates its bond changes into partner
numbering: each reactant molecule is matched onto a partner job by graph
isomorphism, and the product side's mapped atoms give the changes. `--class`
takes a reaction class and the Reacting pair and expands the class into the
whole set from the partners' graphs; a class that needs bond orders reads
them from the partners' SMILES, as `sites` does.

RDKit is imported only inside the handler, as `new --smiles` does, so the
CLI stays standard library at module level.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ...core import bondset, graph
from ._shared import (
    Address, Command, Result, UsageError, _load, _requested_point, output,
    read_common,
)

NAME = "propose"
HELP = "write a reaction's Bond-change set"
EXAMPLE = ("orcamon propose partners/A partners/B --mapped "
           "'[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]'")

# How many isomorphisms one molecule is matched by. A molecule of a few
# dozen atoms has far fewer, and only the smallest is kept.
_MAPPINGS = 2000

# The reaction classes, in the order the skill's table lists them. Each is a
# rule from the confirmed pair to the whole set (see the expanders below).
CLASSES = (
    "addition",
    "addition-xh",
    "substitution",
    "o-transfer",
    "epoxidation",
    "h-transfer",
    "cycloaddition-4-2",
    "cycloaddition-3-2",
    "cycloaddition-2-2",
)

# How many atoms beyond the pair a class reads: its companion when the
# partners offer more than one candidate for it.
COMPANION_ATOMS = {
    "addition": 0,
    "addition-xh": 1,
    "substitution": 1,
    "o-transfer": 1,
    "epoxidation": 1,
    "h-transfer": 0,
    "cycloaddition-4-2": 0,
    "cycloaddition-3-2": 0,
    "cycloaddition-2-2": 0,
}

_ATOM_TOKEN_RE = re.compile(r"([A-Za-z])(\d+)")


def add_arguments(p) -> None:
    p.add_argument("partners", nargs="*", metavar="PARTNER",
                   help="the two partner jobs, A then B")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--class", dest="klass", choices=CLASSES,
                        help="the reaction class that expands the pair into the whole set")
    source.add_argument("--mapped", metavar="REACTION",
                        help="an atom-mapped reaction SMILES: the reactant molecules, "
                             "'>>', the product molecules; every atom mapped")
    source.add_argument("--resolve", metavar="EC_JOB",
                        help="write the set resolved onto an encounter complex's atoms, "
                             "choosing the nearest of its symmetry-equivalent atoms")
    p.add_argument("--atoms", nargs="+", metavar="ATOM",
                   help="with --class: the Reacting pair as aI bJ, a partner letter and a "
                        "0-based atom in the form the TUI's `s` takes, then a companion "
                        "atom when the class offers more than one candidate for it")
    p.add_argument("--set", metavar="FILE", default="set.json",
                   help="with --resolve: the partner set to resolve (default: %(default)s)")
    p.add_argument("--out", metavar="FILE", default="set.json",
                   help="where to write the set (default: %(default)s, in the reaction "
                        "folder)")
    output(p)


@dataclass(frozen=True)
class _Flags:
    """What `propose`'s command line asks for, as plain values."""
    partners: tuple
    klass: str | None
    mapped: str | None
    resolve: str | None
    atoms: tuple
    set: str
    out: str


def _read(args) -> _Flags:
    return _Flags(partners=tuple(args.partners), klass=args.klass,
                  mapped=args.mapped, resolve=args.resolve,
                  atoms=tuple(args.atoms or ()), set=args.set, out=args.out)


# --- the partners -----------------------------------------------------------


def _partner_document(argument: str, job, label: str, opts, warnings: list) -> dict:
    """One partner as the set file holds it: its elements and bonds in the
    job's own atom order, and the SMILES its lineage was built from."""
    from ...core.edit import bonded_pairs
    from .sites import _provenance_smiles

    point = _requested_point(job, Address())
    atoms = point.atoms
    return {
        "label": label,
        "job": argument,
        "smiles": _provenance_smiles(job, opts, warnings),
        "elements": [atom[0] for atom in atoms],
        "bonds": [list(pair) for pair in bonded_pairs(atoms)],
    }


def _partner_graph(partner: dict):
    """A partner's graph as the set file holds it: its elements and the
    connectivity `connectivity`'s bond rule read."""
    return graph.graph(partner["elements"],
                       [(i, j, "") for i, j in partner["bonds"]])


# --- the reaction classes ---------------------------------------------------


def _name(atom) -> str:
    """A partner atom as the refusal names it, `B5`."""
    return f"{atom[0]}{atom[1]}"


def _refuse(klass: str, reason: str) -> None:
    raise UsageError(f"{klass}: {reason}")


def _adjacency(bonds) -> dict:
    """Each partner atom's neighbours, from the set file's bonds."""
    found: dict = {}
    for first, second in bonds:
        found.setdefault(first, []).append(second)
        found.setdefault(second, []).append(first)
    return {atom: sorted(items) for atom, items in found.items()}


def _smiles_bond_orders(partner: dict, klass: str) -> dict:
    """A partner's bond orders, keyed by the bond's two atom numbers, from the
    SMILES its lineage names. A partner without one, or a SMILES that no
    longer matches the draft, is refused: a class that needs bond orders
    cannot guess them."""
    job = partner["job"]
    if partner["smiles"] is None:
        raise UsageError(f"--class {klass} needs the partners' bond orders: {job} has "
                         "no SMILES lineage; build it with `new --smiles`")
    try:
        from rdkit import Chem
    except ImportError:
        raise UsageError(f"--class {klass} needs RDKit for the partners' bond orders: "
                         "pip install 'orcamon[build]'") from None
    params = Chem.SmilesParserParams()
    params.removeHs = False
    molecule = Chem.MolFromSmiles(partner["smiles"], params)
    if molecule is None:
        raise UsageError(f"--class {klass}: {job}'s SMILES {partner['smiles']!r} "
                         "cannot be read")
    molecule = Chem.AddHs(molecule)
    if [atom.GetSymbol() for atom in molecule.GetAtoms()] != partner["elements"]:
        raise UsageError(f"--class {klass}: {job}'s SMILES {partner['smiles']!r} does "
                         "not describe the draft's atoms")
    bonds = {tuple(sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()))):
             bond.GetBondTypeAsDouble() for bond in molecule.GetBonds()}
    if set(bonds) != {tuple(sorted(pair)) for pair in partner["bonds"]}:
        raise UsageError(f"--class {klass}: {job}'s SMILES {partner['smiles']!r} does "
                         "not describe the draft's bonds")
    return bonds


class _Views:
    """The two partner documents as a class rule reads them: elements,
    connectivity, symmetry classes, and the bond orders a rule asks for."""

    def __init__(self, partners: list, klass: str):
        self.klass = klass
        self.documents = {item["label"]: item for item in partners}
        self.elements = {item["label"]: item["elements"] for item in partners}
        self.neighbours = {item["label"]: _adjacency(item["bonds"])
                           for item in partners}
        self.orbits = {item["label"]: graph.orbits(_partner_graph(item))
                       for item in partners}
        self._orders: dict = {}

    def element(self, atom) -> str:
        return self.elements[atom[0]][atom[1]]

    def adjacent(self, atom) -> list:
        return [(atom[0], index) for index in self.neighbours[atom[0]].get(atom[1], [])]

    def heavy(self, atom) -> list:
        return [item for item in self.adjacent(atom) if self.element(item) != "H"]

    def hydrogens(self, atom) -> list:
        return [item for item in self.adjacent(atom) if self.element(item) == "H"]

    def orbit(self, atom) -> int:
        return self.orbits[atom[0]][atom[1]]

    def order(self, first, second) -> float:
        if first[0] != second[0]:
            raise UsageError(f"{self.klass}: {_name(first)} and {_name(second)} are on "
                             "different partners and cannot be bonded")
        if first[0] not in self._orders:
            self._orders[first[0]] = _smiles_bond_orders(
                self.documents[first[0]], self.klass)
        return self._orders[first[0]][tuple(sorted((first[1], second[1])))]


def _choose(views: _Views, center, candidates, extras, what: str):
    """The one companion a class reads: the third atom when one is given, or
    the only candidate, or the lowest of several symmetry-equivalent ones. A
    candidate that is not one, and several that are not equivalent, are
    refused naming them."""
    if extras:
        chosen = extras[0]
        if chosen not in candidates:
            choices = ", ".join(_name(item) for item in candidates) or "none"
            _refuse(views.klass, f"{_name(chosen)} is not {what} of {_name(center)}: "
                                 f"the choices are {choices}")
        return chosen
    if not candidates:
        _refuse(views.klass, f"{_name(center)} has no {what}")
    if len({views.orbit(item) for item in candidates}) > 1:
        choices = ", ".join(_name(item) for item in candidates)
        _refuse(views.klass, f"{_name(center)} has more than one {what} ({choices}): "
                             "name one as a third atom")
    return min(candidates, key=lambda item: item[1])


def _carbonyl_or_imine(views: _Views, atom):
    """The O or N `atom` is doubly bonded to, or None: a carbonyl or imine
    carbon."""
    for neighbour in views.heavy(atom):
        if (views.element(neighbour) in ("O", "N")
                and views.order(atom, neighbour) == 2.0):
            return neighbour
    return None


def _is_acceptor(views: _Views, atom) -> bool:
    """Whether `atom` is a group a C=C is conjugated to: C=O, C=N, C≡N or
    NO₂."""
    if views.element(atom) == "N":
        oxygens = [item for item in views.heavy(atom) if views.element(item) == "O"]
        if len(oxygens) >= 2:
            return True
    if views.element(atom) != "C":
        return False
    for neighbour in views.heavy(atom):
        order = views.order(atom, neighbour)
        if views.element(neighbour) in ("O", "N") and order == 2.0:
            return True
        if views.element(neighbour) == "N" and order == 3.0:
            return True
    return False


def _conjugated_beta(views: _Views, atom) -> bool:
    """Whether `atom` is the β-C of a C=C conjugated to C=O, C=N, C≡N or
    NO₂."""
    for alpha in views.heavy(atom):
        if views.element(alpha) != "C" or views.order(atom, alpha) != 2.0:
            continue
        if any(acceptor != atom and _is_acceptor(views, acceptor)
               for acceptor in views.heavy(alpha)):
            return True
    return False


def _addition(views: _Views, pair, extras):
    nucleophile, carbon = pair
    if _carbonyl_or_imine(views, carbon) is None and not _conjugated_beta(views, carbon):
        _refuse("addition", f"{_name(carbon)} is not a carbonyl, imine or "
                            "conjugated β-C")
    return [(graph.FORMED, nucleophile, carbon)], []


def _addition_xh(views: _Views, pair, extras):
    nucleophile, carbon = pair
    if views.element(nucleophile) not in ("O", "N", "S"):
        _refuse("addition-xh", f"{_name(nucleophile)} is not an O, N or S nucleophile")
    hydrogens = views.hydrogens(nucleophile)
    if not hydrogens:
        _refuse("addition-xh", f"{_name(nucleophile)} carries no H")
    hydrogen = _choose(views, nucleophile, hydrogens, extras, "H")
    acceptor = _carbonyl_or_imine(views, carbon)
    if acceptor is None:
        _refuse("addition-xh", f"{_name(carbon)} is not a carbonyl or imine C")
    return ([(graph.FORMED, nucleophile, carbon),
             (graph.FORMED, hydrogen, acceptor)],
            [(graph.BROKEN, nucleophile, hydrogen)])


def _substitution(views: _Views, pair, extras):
    nucleophile, carbon = pair
    candidates = [item for item in views.heavy(carbon)
                  if item != nucleophile and views.element(item) != "C"]
    leaving = _choose(views, carbon, candidates, extras, "leaving group")
    return ([(graph.FORMED, nucleophile, carbon)],
            [(graph.BROKEN, carbon, leaving)])


def _o_transfer(views: _Views, pair, extras):
    receiver, oxygen = pair
    if views.element(receiver) not in ("N", "S", "P"):
        _refuse("o-transfer", f"{_name(receiver)} is not an N, S or P")
    if views.element(oxygen) != "O":
        _refuse("o-transfer", f"{_name(oxygen)} is not an O")
    other = _choose(views, oxygen, views.heavy(oxygen), extras,
                    "other heavy neighbour")
    return ([(graph.FORMED, receiver, oxygen)],
            [(graph.BROKEN, oxygen, other)])


def _alkene_partner(views: _Views, atom):
    """The carbon `atom` is doubly bonded to, or None."""
    found = [item for item in views.heavy(atom)
             if views.element(item) == "C" and views.order(atom, item) == 2.0]
    if len(found) > 1:
        choices = ", ".join(_name(item) for item in found)
        _refuse("epoxidation", f"{_name(atom)} is doubly bonded to more than one "
                               f"carbon ({choices})")
    return found[0] if found else None


def _epoxidation(views: _Views, pair, extras):
    carbon, oxygen = pair
    if views.element(carbon) != "C":
        _refuse("epoxidation", f"{_name(carbon)} is not an alkene carbon")
    if views.element(oxygen) != "O":
        _refuse("epoxidation", f"{_name(oxygen)} is not an O")
    second = _alkene_partner(views, carbon)
    if second is None:
        _refuse("epoxidation", f"{_name(carbon)} is not doubly bonded to a carbon")
    other = _choose(views, oxygen, views.heavy(oxygen), extras,
                    "other heavy neighbour")
    return ([(graph.FORMED, carbon, oxygen),
             (graph.FORMED, second, oxygen)],
            [(graph.BROKEN, oxygen, other)])


def _h_transfer(views: _Views, pair, extras):
    hydrogen, acceptor = pair
    if views.element(hydrogen) != "H":
        _refuse("h-transfer", f"{_name(hydrogen)} is not a hydrogen")
    donors = views.heavy(hydrogen)
    if not donors:
        _refuse("h-transfer", f"{_name(hydrogen)} is bonded to no heavy atom")
    if len(donors) > 1:
        choices = ", ".join(_name(item) for item in donors)
        _refuse("h-transfer", f"{_name(hydrogen)} is bonded to more than one heavy "
                              f"atom ({choices})")
    return ([(graph.FORMED, hydrogen, acceptor)],
            [(graph.BROKEN, hydrogen, donors[0])])


# The bond orders of the chain each cycloaddition reads: a diene's
# double-single-double, and a 1,3-dipole's two bonds with one multiple.
_CHAIN_ORDERS = {
    3: {(2.0, 1.0, 2.0)},
    2: {(2.0, 1.0), (1.0, 2.0), (2.0, 2.0)},
}


def _chain_end(views: _Views, start, length: int):
    """The other end of a conjugated chain `length` bonds from `start`, or a
    refusal when there is none."""
    endings: list = []

    def walk(atom, path, orders):
        if len(orders) == length:
            if tuple(orders) in _CHAIN_ORDERS[length]:
                endings.append(atom)
            return
        for neighbour in views.heavy(atom):
            if neighbour in path:
                continue
            walk(neighbour, path + [neighbour],
                 orders + [views.order(atom, neighbour)])

    walk(start, [start], [])
    if not endings:
        _refuse(views.klass, f"{_name(start)} is not the terminus of a "
                             f"{length}-bond conjugated chain")
    if views.element(start) == "C":
        hetero = [item for item in endings if views.element(item) in ("N", "O", "S")]
        if hetero:
            endings = hetero
    return min(endings, key=lambda item: item[1])


def _multiply_bonded(views: _Views, atom, klass: str):
    """The one heavy atom `atom` is multiply bonded to, or a refusal when
    there is none or more than one."""
    found = [item for item in views.heavy(atom) if views.order(atom, item) >= 2.0]
    if len(found) > 1:
        choices = ", ".join(_name(item) for item in found)
        _refuse(klass, f"{_name(atom)} has more than one multiply bonded neighbour "
                       f"({choices})")
    return found[0] if found else None


def _cycloaddition(views: _Views, pair, length: int):
    terminus, dienophile = pair
    other_terminus = _chain_end(views, terminus, length)
    partner = _multiply_bonded(views, dienophile, views.klass)
    if partner is None:
        _refuse(views.klass, f"{_name(dienophile)} is not multiply bonded")
    return [(graph.FORMED, terminus, dienophile),
            (graph.FORMED, other_terminus, partner)], []


def _cycloaddition_4_2(views: _Views, pair, extras):
    terminus, _dienophile = pair
    if views.element(terminus) != "C":
        _refuse("cycloaddition-4-2", f"{_name(terminus)} is not a diene carbon")
    return _cycloaddition(views, pair, 3)


def _cycloaddition_3_2(views: _Views, pair, extras):
    return _cycloaddition(views, pair, 2)


def _cycloaddition_2_2(views: _Views, pair, extras):
    first, second = pair
    if views.element(first) != "C" or views.element(second) != "C":
        _refuse("cycloaddition-2-2", "the pair is not two alkene or alkyne carbons")
    third = _multiply_bonded(views, first, "cycloaddition-2-2")
    fourth = _multiply_bonded(views, second, "cycloaddition-2-2")
    if third is None:
        _refuse("cycloaddition-2-2", f"{_name(first)} is not multiply bonded")
    if fourth is None:
        _refuse("cycloaddition-2-2", f"{_name(second)} is not multiply bonded")
    return [(graph.FORMED, first, second),
            (graph.FORMED, third, fourth)], []


_EXPANDERS = {
    "addition": _addition,
    "addition-xh": _addition_xh,
    "substitution": _substitution,
    "o-transfer": _o_transfer,
    "epoxidation": _epoxidation,
    "h-transfer": _h_transfer,
    "cycloaddition-4-2": _cycloaddition_4_2,
    "cycloaddition-3-2": _cycloaddition_3_2,
    "cycloaddition-2-2": _cycloaddition_2_2,
}


def _class_atoms(views: _Views, tokens) -> list:
    """The class command's `--atoms` as `(partner label, 0-based atom)` in the
    order given, the pair first. A token is a letter and a number, `a3` or
    `b5`, as the TUI's `s` takes them."""
    atoms: list = []
    for token in tokens:
        for piece in re.split(r"[\s,]+", token.strip()):
            if not piece:
                continue
            match = _ATOM_TOKEN_RE.fullmatch(piece)
            if match is None:
                raise UsageError(f"--atoms {piece!r}: name each atom as a partner "
                                 "letter and a 0-based number, a3 b5")
            label = match.group(1).upper()
            if label not in views.elements:
                raise UsageError(f"--atoms {piece!r}: the partners are A and B")
            index = int(match.group(2))
            count = len(views.elements[label])
            if not 0 <= index < count:
                raise UsageError(f"--atoms {piece!r}: partner {label} has {count} "
                                 f"atoms (0-{count - 1})")
            atom = (label, index)
            if atom in atoms:
                raise UsageError(f"--atoms: {_name(atom)} is named twice")
            atoms.append(atom)
    if len(atoms) < 2:
        raise UsageError("propose --class needs the Reacting pair: --atoms aI bJ, "
                         "one atom on each partner")
    if atoms[0][0] == atoms[1][0]:
        raise UsageError("propose --class: the pair needs one atom on each partner: "
                         f"both are on {atoms[0][0]}")
    return atoms


def _from_class(partners: list, klass: str, tokens) -> dict:
    """The set a reaction class expands the confirmed pair into, on the
    partners' atoms."""
    views = _Views(partners, klass)
    atoms = _class_atoms(views, tokens)
    pair, companions = atoms[:2], atoms[2:]
    allowed = COMPANION_ATOMS[klass]
    if len(companions) > allowed:
        _refuse(klass, f"takes the pair and at most {allowed} companion "
                       f"atom{'s' if allowed != 1 else ''}: {len(atoms)} atoms were given")
    formed, broken = _EXPANDERS[klass](views, pair, companions)

    def change(kind: str, first, second) -> dict:
        atoms = sorted((first, second), key=lambda atom: (atom[0], atom[1]))
        return {"atoms": [[label, index] for label, index in atoms],
                "classes": [views.orbit(atom) for atom in atoms],
                "kind": kind}

    changes = [change(*formed[0])]
    changes += sorted((change(*item) for item in formed[1:]), key=bondset.change_key)
    changes += sorted((change(*item) for item in broken), key=bondset.change_key)
    return {
        "schema": bondset.SCHEMA,
        "partners": partners,
        "changes": changes,
        "reacting_pair": 0,
        "source": {"kind": "class", "value": klass},
        "resolved": None,
    }


# --- the mapped reaction ----------------------------------------------------


def _require_rdkit() -> None:
    """RDKit, or the usage error that names the extra. It is imported here,
    inside the handler, as `new --smiles` imports its own, so the CLI stays
    standard library at module level."""
    try:
        from rdkit import Chem  # noqa: F401
    except ImportError:
        raise UsageError("orcamon propose --mapped needs RDKit: "
                         "pip install 'orcamon[build]'") from None


def _molecule_graph(mol):
    """`mol`'s atoms and bonds as a `graph.Graph`: elements as node labels and
    the connectivity unlabelled, which is what a partner graph holds."""
    labels = [atom.GetSymbol() for atom in mol.GetAtoms()]
    bonds = [(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx(), "")
             for bond in mol.GetBonds()]
    return graph.graph(labels, bonds)


def _parse(piece: str):
    """A reaction piece as RDKit reads it with explicit hydrogens kept (the
    atom order the SMILES wrote), and with every implicit hydrogen added (the
    graph the partner job holds). Returns `(raw, mol)`."""
    from rdkit import Chem

    params = Chem.SmilesParserParams()
    params.removeHs = False
    raw = Chem.MolFromSmiles(piece, params)
    if raw is None or raw.GetNumAtoms() == 0:
        raise UsageError(f"--mapped: {piece} is not a molecule")
    return raw, Chem.AddHs(raw)


def _side_bonds(pieces, side: str) -> tuple[set, dict]:
    """One reaction side's bonds keyed by atom-map numbers, and its
    map-number-to-element table. Every atom of a piece must be mapped: an
    unmapped atom could change a bond the set never names."""
    from rdkit import Chem

    bonds: set = set()
    elements: dict = {}
    for raw, _mol in pieces:
        for atom in raw.GetAtoms():
            number = atom.GetAtomMapNum()
            if number == 0:
                raise UsageError(
                    f"--mapped: an atom of {Chem.MolToSmiles(raw)} has no map number: "
                    "every atom of the reaction must be mapped")
            if number in elements:
                raise UsageError(f"--mapped: map number {number} is used twice on the "
                                 f"{side} side")
            elements[number] = atom.GetSymbol()
        for bond in raw.GetBonds():
            first = bond.GetBeginAtom().GetAtomMapNum()
            second = bond.GetEndAtom().GetAtomMapNum()
            bonds.add((min(first, second), max(first, second)))
    return bonds, elements


def _match_fragments(pieces: list, partners: list) -> list:
    """Each reactant molecule onto its partner, as `(molecule index, partner
    index, mapping)`. The molecules are tried against the partners in both
    orders, because the reaction may write either partner first."""
    if len(pieces) != 2:
        raise UsageError(f"--mapped: the reactant side has {len(pieces)} "
                         f"molecule{'s' if len(pieces) != 1 else ''} and a set needs "
                         "two partners")
    graphs = [_molecule_graph(mol) for _piece, _raw, mol in pieces]
    partner_graphs = [_partner_graph(item) for item in partners]

    def assignment(first: int, second: int):
        pairs = []
        for molecule, partner in ((first, 0), (second, 1)):
            found = min(graph.mappings(graphs[molecule], partner_graphs[partner],
                                       limit=_MAPPINGS),
                        key=tuple, default=None)
            if found is None:
                return None
            pairs.append((molecule, partner, found))
        return pairs

    for first, second in ((0, 1), (1, 0)):
        pairs = assignment(first, second)
        if pairs is not None:
            return pairs

    for index, (piece, _raw, _mol) in enumerate(pieces):
        if not any(graph.mapping(graphs[index], item) is not None
                   for item in partner_graphs):
            raise UsageError(f"--mapped: {piece} matches neither partner's graph")
    raise UsageError("--mapped: the reaction's two molecules do not match the two "
                     "partners one to one")


def _from_mapped(partners: list, reaction: str) -> dict:
    """The set of an atom-mapped reaction, on the partners' atoms."""
    _require_rdkit()

    if ">>" not in reaction:
        raise UsageError("--mapped: the reaction has no '>>' between its reactant "
                         "and product sides")
    left, right = reaction.split(">>", 1)
    if ">>" in right:
        raise UsageError("--mapped: the reaction has more than one '>>'")
    reactant_smiles = [piece for piece in left.split(".") if piece]
    if len(reactant_smiles) != 2:
        raise UsageError(f"--mapped: the reactant side has {len(reactant_smiles)} "
                         f"molecule{'s' if len(reactant_smiles) != 1 else ''} and a set "
                         "needs two partners")
    reactants = [(piece, *_parse(piece)) for piece in reactant_smiles]
    products = [_parse(piece) for piece in right.split(".") if piece]

    reactant_bonds, reactant_elements = _side_bonds(
        [(raw, mol) for _piece, raw, mol in reactants], "reactant")
    product_bonds, product_elements = _side_bonds(products, "product")
    if reactant_elements != product_elements:
        only = sorted(set(reactant_elements) ^ set(product_elements))
        number = only[0]
        raise UsageError(
            "--mapped: the reaction is not balanced: map number "
            f"{number} is {reactant_elements.get(number, 'absent')} on the reactant "
            f"side and {product_elements.get(number, 'absent')} on the product side")

    pairs = _match_fragments(reactants, partners)
    # Map number -> (partner label, partner atom index), through the one
    # isomorphism chosen for each reactant molecule. A hydrogen RDKit added
    # is not part of the SMILES, so it carries no map number.
    translation: dict = {}
    for molecule, partner, found in pairs:
        raw = reactants[molecule][1]
        for atom_index in range(raw.GetNumAtoms()):
            number = raw.GetAtomWithIdx(atom_index).GetAtomMapNum()
            if number:
                translation[number] = (partners[partner]["label"], found[atom_index])

    orbits = {item["label"]: graph.orbits(_partner_graph(item)) for item in partners}

    def change(pair, kind: str) -> dict:
        atoms = sorted((translation[number] for number in pair),
                       key=lambda atom: (atom[0], atom[1]))
        return {"atoms": [[label, index] for label, index in atoms],
                "classes": [orbits[label][index] for label, index in atoms],
                "kind": kind}

    formed = sorted((change(pair, graph.FORMED)
                     for pair in product_bonds - reactant_bonds), key=bondset.change_key)
    broken = sorted((change(pair, graph.BROKEN)
                     for pair in reactant_bonds - product_bonds), key=bondset.change_key)

    document = {
        "schema": bondset.SCHEMA,
        "partners": partners,
        "changes": formed + broken,
        "reacting_pair": 0,
        "source": {"kind": "mapped", "value": reaction},
        "resolved": None,
    }
    try:
        index = bondset.reacting_pair(document)
    except bondset.SetFileError as exc:
        raise UsageError(f"--mapped: {exc}") from None
    document["changes"] = [formed[index]] + formed[:index] + formed[index + 1:] + broken
    return document


def _resolved(opts, set_path: str, argument: str) -> dict:
    """The partner set resolved onto one encounter complex's atoms."""
    from ...core.edit import bonded_pairs

    try:
        document = bondset.read(set_path)
    except bondset.SetFileError as exc:
        raise UsageError(str(exc)) from None
    if document["resolved"] is not None:
        raise UsageError(f"{set_path} is already resolved to {document['resolved']['job']}: "
                         "--resolve takes a partner set")
    job = _load(opts, argument)
    atoms = _requested_point(job, Address()).atoms
    bonds = bonded_pairs(atoms)
    observed = graph.graph([atom[0] for atom in atoms],
                           [(i, j, "") for i, j in bonds])
    plan = bondset.partner_graph(document)
    index, _labels = bondset.numbering(document)

    def distance(first: int, second: int) -> float:
        import math

        return math.dist(atoms[first][1:], atoms[second][1:])

    # One mapping for every change, so a hydrogen that forms one bond and
    # breaks another is the same hydrogen in both. Among the symmetry-
    # equivalent mappings, the one that puts the set's forming pairs closest.
    best = None
    for found in graph.mappings(plan, observed):
        chosen = [[found[index[tuple(atom)]] for atom in change["atoms"]]
                  for change in document["changes"]]
        total = sum(distance(*pair)
                    for pair, change in zip(chosen, document["changes"])
                    if change["kind"] == graph.FORMED
                    and change["atoms"][0][0] != change["atoms"][1][0])
        key = (total, tuple(found))
        if best is None or key < best[0]:
            best = (key, chosen)
    if best is None:
        raise UsageError(f"{argument}: {_why_not_the_partners(document, plan, observed, atoms)}")

    copy = dict(document)
    copy["resolved"] = {"job": argument, "changes": best[1]}
    return copy


def _why_not_the_partners(document: dict, plan, observed, atoms: list) -> str:
    """Why an encounter complex's bond graph is not the two partners', naming
    the bond that differs when one bond does."""
    if len(plan) != len(observed):
        return (f"the encounter complex has {len(observed)} atoms and the two partners "
                f"{len(plan)}: it is not the partners' complex")
    if sorted(plan.labels) != sorted(observed.labels):
        wanted, found = {}, {}
        for label in plan.labels:
            wanted[label] = wanted.get(label, 0) + 1
        for label in observed.labels:
            found[label] = found.get(label, 0) + 1
        differing = sorted({label for label in set(wanted) | set(found)
                            if wanted.get(label) != found.get(label)})
        return (f"the encounter complex's atoms are not the two partners': "
                f"{differing[0]} is "
                f"{wanted.get(differing[0], 0)} in the partners and "
                f"{found.get(differing[0], 0)} in the complex")
    bonds = sorted({tuple(sorted((i, j))) for i in range(len(observed))
                    for j in observed.edges.get(i, {})})
    for removed in bonds:
        fewer = graph.graph(observed.labels,
                            [(i, j, "") for i, j in bonds if (i, j) != removed])
        if graph.mapping(plan, fewer) is not None:
            first, second = removed
            return (f"the encounter complex's {atoms[first][0]}{first}–"
                    f"{atoms[second][0]}{second} is a bond the two partners do not have: "
                    "the complex has reacted")
    return (f"the encounter complex's bond graph is not the two partners': "
            f"{len(bonds)} bonds against "
            f"{sum(len(item) for item in plan.edges.values()) // 2}")


# --- the command ------------------------------------------------------------


def handler(args) -> Result:
    """Write the reaction's Bond-change set and print it as the step-1
    question shows it."""
    flags = _read(args)
    opts = read_common(args)
    if flags.resolve is not None:
        if flags.partners:
            raise UsageError("--resolve takes the encounter complex, not partner jobs: "
                             "give it as --resolve EC_JOB")
        if flags.atoms:
            raise UsageError("--atoms is for --class: --resolve takes the encounter "
                             "complex")
        document = _resolved(opts, flags.set, flags.resolve)
    else:
        if len(flags.partners) != 2:
            raise UsageError("propose needs two partner jobs, A then B: "
                             "give PARTNER_A PARTNER_B")
        jobs = [_load(opts, argument) for argument in flags.partners]
        warnings: list = []
        partners = [_partner_document(argument, job, label, opts, warnings)
                    for argument, job, label in zip(flags.partners, jobs, ("A", "B"))]
        if flags.klass is not None:
            if not flags.atoms:
                raise UsageError("--class needs --atoms aI bJ: the Reacting pair, "
                                 "one atom on each partner")
            document = _from_class(partners, flags.klass, flags.atoms)
        elif flags.mapped is not None:
            if flags.atoms:
                raise UsageError("--atoms is for --class: name the class as well")
            document = _from_mapped(partners, flags.mapped)
        else:
            raise UsageError("propose needs one source for the set: --class CLASS, "
                             "--mapped REACTION or --resolve EC_JOB")
    replaced = bondset.write(flags.out, document)
    lines = bondset.lines(document)
    if flags.resolve is None:
        lines += [f"warning: {warning}" for warning in warnings]
    lines.append(f"{'replaced' if replaced else 'wrote'} {flags.out}")
    return Result(doc={"path": flags.out, "replaced": replaced, "set": document},
                  lines=lines, capped=False)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, remote_refused=True)
