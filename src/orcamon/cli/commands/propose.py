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
from pathlib import Path

from ...core import bondset, candidates, graph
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
    source = p.add_mutually_exclusive_group()
    source.add_argument("--class", dest="klass", choices=CLASSES,
                        help="the reaction class that expands the pair into the whole set")
    source.add_argument("--mapped", metavar="REACTION",
                        help="an atom-mapped reaction SMILES: the reactant molecules, "
                             "'>>', the product molecules; every atom mapped")
    source.add_argument("--product", metavar="SMILES",
                        help="the product the step makes: the smallest Bond-change set "
                             "that explains it, up to --max-changes")
    source.add_argument("--resolve", metavar="EC_JOB",
                        help="write the set resolved onto an encounter complex's atoms, "
                             "choosing the nearest of its symmetry-equivalent atoms")
    p.add_argument("--enumerate", action="store_true",
                   help="enumerate every Bond-change set the pair could undergo within "
                        "the bounds and write them as ranked Candidates")
    p.add_argument("--pick", type=int, metavar="N",
                   help="write Candidate N of the Candidates file as a set file")
    p.add_argument("--candidates", metavar="FILE", default="candidates.json",
                   help="with --pick: the Candidates file to read (default: %(default)s)")
    p.add_argument("--max-form", type=int, default=2, metavar="N",
                   help="with --enumerate: the most bonds a set forms (default: %(default)s)")
    p.add_argument("--max-break", type=int, default=2, metavar="N",
                   help="with --enumerate: the most bonds a set breaks (default: %(default)s)")
    p.add_argument("--max-changes", type=int, default=5, metavar="N",
                   help="with --enumerate: the most bonds a set changes in all "
                        "(default: %(default)s)")
    p.add_argument("--atoms", nargs="+", metavar="ATOM",
                   help="with --enumerate: the Search region, the atoms whose bonds may "
                        "change; with --class: the Reacting pair as aI bJ, a partner "
                        "letter and a 0-based atom in the form the TUI's `s` takes, then "
                        "a companion atom when the class offers more than one candidate "
                        "for it")
    p.add_argument("--set", metavar="FILE", default="set.json",
                   help="with --resolve: the partner set to resolve (default: %(default)s)")
    p.add_argument("--out", metavar="FILE",
                   help="where to write the file (default: candidates.json with "
                        "--enumerate, set.json otherwise, in the reaction folder)")
    output(p)


@dataclass(frozen=True)
class _Flags:
    """What `propose`'s command line asks for, as plain values."""
    partners: tuple
    klass: str | None
    mapped: str | None
    product: str | None
    resolve: str | None
    enumerate: bool
    pick: int | None
    candidates: str
    max_form: int
    max_break: int
    max_changes: int
    atoms: tuple
    set: str
    out: str | None


def _read(args) -> _Flags:
    return _Flags(partners=tuple(args.partners), klass=args.klass,
                  mapped=args.mapped, product=args.product,
                  resolve=args.resolve, enumerate=args.enumerate,
                  pick=args.pick, candidates=args.candidates,
                  max_form=args.max_form, max_break=args.max_break,
                  max_changes=args.max_changes, atoms=tuple(args.atoms or ()),
                  set=args.set, out=args.out)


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


def _resolved_out_example(ec_job: str) -> str:
    """The file the chain keeps an EC's resolved copy in: ec-G/set.json for
    the EC job ec-G/opt, or the job's own folder when it has no parent."""
    job = Path(ec_job.rstrip("/"))
    return str((job.parent if job.parent != Path(".") else job) / "set.json")


def _smiles_bond_orders(partner: dict, klass: str, kekule: bool = False) -> dict:
    """A partner's bond orders, keyed by the bond's two atom numbers, from the
    SMILES its lineage names, aromatic bonds as 1.5 or, with `kekule`, as the
    single and double bonds of a Kekulé structure. A partner without one, or a
    SMILES that no longer matches the draft, is refused: a class that needs
    bond orders cannot guess them."""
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
    if kekule:
        Chem.Kekulize(molecule, clearAromaticFlags=True)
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

    def order(self, first, second, kekule: bool = False) -> float:
        if first[0] != second[0]:
            raise UsageError(f"{self.klass}: {_name(first)} and {_name(second)} are on "
                             "different partners and cannot be bonded")
        key = (first[0], kekule)
        if key not in self._orders:
            self._orders[key] = _smiles_bond_orders(
                self.documents[first[0]], self.klass, kekule)
        return self._orders[key][tuple(sorted((first[1], second[1])))]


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
# multiple-single-multiple, and a 1,3-dipole's two bonds with one multiple.
# The chain is read from the partner's Kekulé structure, so an aromatic
# ring's bonds are single or double and furan's diene is its α-carbons'
# C=C-C=C, not a walk through the ring oxygen (review 2 of #271). Each entry
# is a predicate per bond from the start of the chain.
def _a_multiple_bond(order: float) -> bool:
    return order >= 2.0


def _a_single_bond(order: float) -> bool:
    return order == 1.0


_CHAIN_PATTERNS = {
    3: ((_a_multiple_bond, _a_single_bond, _a_multiple_bond),),
    2: ((_a_multiple_bond, _a_single_bond), (_a_single_bond, _a_multiple_bond),
        (_a_multiple_bond, _a_multiple_bond)),
}


def _chain_fits(orders: list, length: int) -> bool:
    """Whether a chain's bond orders are one of the patterns a cycloaddition
    reads."""
    return any(all(check(order) for order, check in zip(orders, pattern))
               for pattern in _CHAIN_PATTERNS[length])


def _chain_end(views: _Views, start, length: int):
    """The other end of a conjugated chain `length` bonds from `start`, or a
    refusal when there is none. A 1,3-dipole's middle atom is N, O or S, so a
    plain C=C-C is no dipole. Among several chains, the one through the
    fewest heteroatoms is the conjugated one (#283)."""
    endings: list = []
    carbon_middles = 0

    def walk(atom, path, orders):
        nonlocal carbon_middles
        if len(orders) == length:
            if not _chain_fits(orders, length):
                return
            if length == 2 and views.element(path[1]) not in ("N", "O", "S"):
                carbon_middles += 1
                return
            endings.append((sum(1 for item in path
                                if views.element(item) != "C"), atom))
            return
        for neighbour in views.heavy(atom):
            if neighbour in path:
                continue
            walk(neighbour, path + [neighbour],
                 orders + [views.order(atom, neighbour, kekule=True)])

    walk(start, [start], [])
    if not endings and carbon_middles:
        _refuse(views.klass, f"{_name(start)} is not the terminus of a 1,3-dipole: "
                             "the dipole's middle atom is N, O or S")
    if not endings:
        _refuse(views.klass, f"{_name(start)} is not the terminus of a "
                             f"{length}-bond conjugated chain")
    if views.element(start) == "C":
        hetero = [item for item in endings
                  if views.element(item[1]) in ("N", "O", "S")]
        if hetero:
            endings = hetero
    return min(endings, key=lambda item: (item[0], item[1][1]))[1]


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


def _parse(piece: str, where: str = "--mapped"):
    """A reaction piece as RDKit reads it with explicit hydrogens kept (the
    atom order the SMILES wrote), and with every implicit hydrogen added (the
    graph the partner job holds). Returns `(raw, mol)`."""
    from rdkit import Chem

    params = Chem.SmilesParserParams()
    params.removeHs = False
    raw = Chem.MolFromSmiles(piece, params)
    if raw is None or raw.GetNumAtoms() == 0:
        raise UsageError(f"{where}: {piece} is not a molecule")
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


# --- the given product ------------------------------------------------------


def _formula(elements) -> str:
    """A formula as the refusal names it: carbon, hydrogen, then the other
    elements in alphabetical order, each count written unless it is one."""
    counts: dict = {}
    for element in elements:
        counts[element] = counts.get(element, 0) + 1
    ordered = ([element for element in ("C", "H") if element in counts]
               + sorted(element for element in counts if element not in ("C", "H")))
    return "".join(element + (str(counts[element]) if counts[element] != 1 else "")
                   for element in ordered)


def _product_side(smiles: str):
    """The product's atoms and bonds as one graph over its own order: each
    dot-separated molecule in turn, with every hydrogen explicit."""
    _require_rdkit()

    labels: list = []
    bonds: set = set()
    pieces = [piece for piece in smiles.split(".") if piece]
    if not pieces:
        raise UsageError("--product: the product is no molecule")
    for piece in pieces:
        _raw, mol = _parse(piece, "--product")
        offset = len(labels)
        labels += [atom.GetSymbol() for atom in mol.GetAtoms()]
        for bond in mol.GetBonds():
            bonds.add(frozenset((offset + bond.GetBeginAtomIdx(),
                                 offset + bond.GetEndAtomIdx())))
    return labels, bonds


def _partner_side(partners: list):
    """The two partners as one graph over partner numbering: its element
    labels, its bonds, and each atom's partner label."""
    index: dict = {}
    labels: list = []
    partner_of: list = []
    for item in partners:
        for position, element in enumerate(item["elements"]):
            index[(item["label"], position)] = len(labels)
            labels.append(element)
            partner_of.append(item["label"])
    bonds = {frozenset((index[(item["label"], first)],
                        index[(item["label"], second)]))
             for item in partners for first, second in item["bonds"]}
    return labels, bonds, partner_of


class _Inference:
    """The search for the smallest Bond-change set a product explains.

    Every partner atom takes one product atom of its own element; the search
    is branch and bound over those bijections, ordering the atoms along the
    partners' own bonds so that each placement compares its bonds at once,
    and pruning as soon as the changes so far pass the smallest set already
    found. The colour refinement of both graphs together orders the
    candidates: an atom whose environment is unchanged is tried on the
    product atom with the same colour first. Product atoms an automorphism
    exchanges while fixing every placed atom lead to the same set, so only
    one of them is tried.
    """

    def __init__(self, partner_labels, partner_bonds, partner_of,
                 product_labels, product_bonds, bound=5):
        self.n = len(partner_labels)
        self.before = partner_bonds
        self.after = product_bonds
        self.partner_of = partner_of
        self.bound = bound
        self.product_graph = graph.graph(
            product_labels,
            [(min(pair), max(pair), "bond") for pair in product_bonds])
        partner_graph = graph.graph(
            partner_labels,
            [(min(pair), max(pair), "bond") for pair in partner_bonds])
        self.partner_colours, self.product_colours = graph.joint_colours(
            partner_graph, self.product_graph)
        self.candidates = [[j for j in range(self.n)
                            if product_labels[j] == partner_labels[i]]
                           for i in range(len(partner_labels))]
        self.order = self._order()
        self.mapping = [-1] * self.n
        self.used = [False] * self.n
        self.best = self.bound + 1
        self.best_any = self.bound + 1
        self.target = None
        self.solutions: list = []

    def _count(self, atom: int) -> int:
        return sum(1 for colour in self.product_colours
                   if colour == self.partner_colours[atom])

    def _order(self) -> list:
        """Every partner atom once, each after an atom it is bonded to where
        the graph allows: the most constrained atom first, then its
        neighbours, so a placement compares its bonds as soon as it is
        made."""
        adjacency = {i: sorted(j for j in range(self.n)
                               if frozenset((i, j)) in self.before)
                     for i in range(self.n)}
        start = min(range(self.n),
                    key=lambda i: (self._count(i), -len(adjacency[i]), i))
        order, seen, frontier = [], set(), [start]
        while frontier:
            atom = frontier.pop(0)
            if atom in seen:
                continue
            seen.add(atom)
            order.append(atom)
            fresh = [j for j in adjacency[atom] if j not in seen]
            fresh.sort(key=lambda j: (self._count(j), -len(adjacency[j]), j))
            frontier.extend(fresh)
        return order + [i for i in range(self.n) if i not in seen]

    # -- the search -------------------------------------------------------

    def minimum(self) -> int | None:
        """The fewest bond changes any mapping with a bond formed between the
        partners needs, or None when that is past the bound."""
        self._walk(0, 0, 0, collect=False)
        return None if self.best > self.bound else self.best

    def smallest(self) -> list:
        """Every distinct smallest mapping: one per set, not one per
        symmetry-equivalent bijection."""
        target = self.minimum()
        if target is None:
            return []
        self.target = target
        self.solutions = []
        self._walk(0, 0, 0, collect=True)
        return self.solutions

    def _walk(self, position: int, count: int, formed: int, collect: bool) -> None:
        if collect:
            if count > self.target:
                return
        elif count >= self.best:
            return
        if position == self.n:
            if count < self.best_any:
                self.best_any = count
            if formed < 1:
                return
            if collect:
                if count == self.target:
                    self.solutions.append(list(self.mapping))
            else:
                self.best = count
            return
        atom = self.order[position]
        options = [j for j in self.candidates[atom] if not self.used[j]]
        options.sort(key=lambda j: (self.product_colours[j]
                                    != self.partner_colours[atom], j))
        tried: list = []
        for product_atom in options:
            if any(self._interchangeable(product_atom, other) for other in tried):
                continue
            tried.append(product_atom)
            added, new_formed = self._changes(atom, product_atom)
            if (count + added > self.target if collect
                    else count + added >= self.best):
                continue
            self.mapping[atom] = product_atom
            self.used[product_atom] = True
            self._walk(position + 1, count + added, formed + new_formed, collect)
            self.used[product_atom] = False
            self.mapping[atom] = -1

    def _changes(self, atom: int, product_atom: int) -> tuple:
        """The bonds `atom`'s placement adds to the change count, and how many
        of them form a bond between the partners."""
        count = formed = 0
        for other in range(self.n):
            placed = self.mapping[other]
            if placed < 0:
                continue
            kept = frozenset((atom, other)) in self.before
            made = frozenset((product_atom, placed)) in self.after
            if kept == made:
                continue
            count += 1
            if (made and not kept
                    and self.partner_of[atom] != self.partner_of[other]):
                formed += 1
        return count, formed

    def _interchangeable(self, first: int, second: int) -> bool:
        """Whether a product automorphism carries `first` onto `second` while
        fixing every placed product atom."""
        if self.product_colours[first] != self.product_colours[second]:
            return False
        fixed = tuple(self.mapping[i] for i in range(self.n) if self.mapping[i] >= 0)
        for node in fixed:
            if (self.product_graph.state(first, node)
                    != self.product_graph.state(second, node)):
                return False
        return graph.automorphism(self.product_graph, first, second, fixed)


def _product_sets(partners: list, smiles: str, bound: int) -> list:
    """The smallest sets a product explains, each on the partners' atoms.

    A product needing more than `bound` changes is refused naming the fewest
    changes it does need, which a wider search finds.
    """
    partner_labels, partner_bonds, partner_of = _partner_side(partners)
    product_labels, product_bonds = _product_side(smiles)
    if sorted(partner_labels) != sorted(product_labels):
        raise UsageError(f"--product: the product's formula is "
                         f"{_formula(product_labels)}, the partners' is "
                         f"{_formula(partner_labels)}")
    search = _Inference(partner_labels, partner_bonds, partner_of,
                        product_labels, product_bonds, bound=bound)
    mappings = search.smallest()
    if not mappings:
        if search.best_any < search.best:
            raise UsageError("--product: the product's smallest set forms no bond "
                             "between the partners: it is not a reaction of two "
                             "partners")
        wide_bound = len(partner_bonds) + len(product_bonds)
        wide = _Inference(partner_labels, partner_bonds, partner_of,
                          product_labels, product_bonds, bound=wide_bound)
        needed = wide.minimum()
        if needed is None:
            raise UsageError("--product: no Bond-change set explains the product")
        raise UsageError(f"--product: the product needs {needed} bond changes: "
                         f"raise --max-changes")

    index, _labels = bondset.numbering({"partners": partners})
    atoms_of = {number: atom for atom, number in index.items()}
    orbits = {item["label"]: graph.orbits(_partner_graph(item)) for item in partners}

    def change(kind: str, pair) -> dict:
        atoms = sorted(atoms_of[number] for number in pair)
        return {"atoms": [[label, position] for label, position in atoms],
                "classes": [orbits[label][position] for label, position in atoms],
                "kind": kind}

    documents = []
    for mapping in mappings:
        inverse = {product_atom: atom for atom, product_atom in enumerate(mapping)}
        formed, broken = [], []
        for pair in product_bonds:
            first, second = tuple(pair)
            partners_pair = frozenset((inverse[first], inverse[second]))
            if partners_pair not in partner_bonds:
                formed.append(change(graph.FORMED, sorted(partners_pair)))
        for pair in partner_bonds:
            first, second = tuple(pair)
            if frozenset((mapping[first], mapping[second])) not in product_bonds:
                broken.append(change(graph.BROKEN, sorted(pair)))
        formed.sort(key=bondset.change_key)
        broken.sort(key=bondset.change_key)
        document = {
            "schema": bondset.SCHEMA,
            "partners": partners,
            "changes": formed + broken,
            "reacting_pair": 0,
            "source": {"kind": "product", "value": smiles},
            "resolved": None,
        }
        if not formed:
            continue
        try:
            chosen = bondset.reacting_pair(document)
        except bondset.SetFileError:
            continue
        document["changes"] = ([formed[chosen]] + formed[:chosen]
                               + formed[chosen + 1:] + broken)
        graph_of_set = bondset.planned_graph(document)
        if any(graph.mapping(graph_of_set, bondset.planned_graph(other)) is not None
               for other in documents):
            continue
        documents.append(document)
    if not documents:
        raise UsageError("--product: the product forms no bond between the "
                         "partners")
    return documents


def _product_bounds(sets: list, flags: _Flags) -> dict:
    """The enumeration's bounds, raised to the smallest set that reaches the
    product: its formed and broken counts, and no lower than the person's."""
    formed = max(sum(1 for change in document["changes"]
                     if change["kind"] == graph.FORMED) for document in sets)
    broken = max(sum(1 for change in document["changes"]
                     if change["kind"] == graph.BROKEN) for document in sets)
    return {"max_form": max(flags.max_form, formed),
            "max_break": max(flags.max_break, broken),
            "max_changes": flags.max_changes}


def _product_candidates(partners: list, flags: _Flags) -> tuple[dict, int | None]:
    """The Candidates a given product's enumeration leaves, ranked fewest
    changes first, and the count without the Search region."""
    from ...build import enumeration

    sets = _product_sets(partners, flags.product, flags.max_changes)
    bounds = _product_bounds(sets, flags)
    region = _search_region(partners, flags.atoms)
    product = _product_side(flags.product)
    chosen = enumeration.enumerate_sets(partners, region=region, product=product,
                                        **bounds)
    everywhere = (len(enumeration.enumerate_sets(partners, product=product, **bounds))
                  if region is not None else None)
    if not chosen:
        raise UsageError("--product: no Candidate makes the product at the raised "
                         "bounds")
    document = {
        "schema": candidates.SCHEMA,
        "partners": partners,
        "bounds": bounds,
        "region": [list(atom) for atom in region] if region is not None else None,
        "solvent": None,
        "open_shell": None,
        "ceiling": None,
        "candidates": chosen,
    }
    return document, everywhere


def _mapped_candidates(partners: list, flags: _Flags) -> tuple[dict, None]:
    """A given mapped reaction as the one Candidate."""
    from ...build import enumeration

    set_document = _from_mapped(partners, flags.mapped)
    changes = set_document["changes"]
    formed = sum(1 for change in changes if change["kind"] == graph.FORMED)
    broken = len(changes) - formed
    document = {
        "schema": candidates.SCHEMA,
        "partners": partners,
        "bounds": {"max_form": formed, "max_break": broken,
                   "max_changes": len(changes)},
        "region": None,
        "solvent": None,
        "open_shell": None,
        "ceiling": None,
        "candidates": [{"rank": 1, "changes": changes,
                        "reacting_pair": set_document["reacting_pair"],
                        "products": enumeration.products_for(partners, changes),
                        "screen": None}],
    }
    return document, None


def _product_set(document: dict, flags: _Flags) -> dict:
    """The smallest enumerated Candidate as an ordinary set file."""
    candidate = document["candidates"][0]
    return {
        "schema": bondset.SCHEMA,
        "partners": document["partners"],
        "changes": candidate["changes"],
        "reacting_pair": candidate["reacting_pair"],
        "source": {"kind": "product", "value": flags.product},
        "resolved": None,
    }


def _product_graph(document: dict):
    """The partners' graph with the set applied: every bond the set forms and
    none it breaks, so an encounter complex that already holds it has reached
    the product (#283)."""
    planned = bondset.planned_graph(document)
    bonds = [(i, j, "") for i in range(len(planned))
             for j in planned.edges.get(i, {})
             if planned.state(i, j) != graph.BROKEN]
    return graph.graph(planned.labels, bonds)


def _search_region(partners: list, tokens) -> tuple | None:
    """`--enumerate`'s `--atoms` as the Search region: `(partner label,
    0-based atom)` in the order given, or None when no region was asked for.
    A token is a letter and a number, `a3` or `b5`, as `--class` takes it."""
    if not tokens:
        return None
    elements = {item["label"]: item["elements"] for item in partners}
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
            if label not in elements:
                raise UsageError(f"--atoms {piece!r}: the partners are A and B")
            index = int(match.group(2))
            count = len(elements[label])
            if not 0 <= index < count:
                raise UsageError(f"--atoms {piece!r}: partner {label} has {count} "
                                 f"atoms (0-{count - 1})")
            atom = (label, index)
            if atom in atoms:
                raise UsageError(f"--atoms: {_name(atom)} is named twice")
            atoms.append(atom)
    return tuple(atoms)


def _bounds(flags: _Flags) -> dict:
    """The enumeration's bounds, refused when a count cannot mean anything."""
    if flags.max_form < 1 or flags.max_break < 0 or flags.max_changes < 1:
        raise UsageError("--max-form takes at least 1, --max-break 0 or more, and "
                         "--max-changes at least 1: a set forms a bond between the "
                         "partners")
    return {"max_form": flags.max_form, "max_break": flags.max_break,
            "max_changes": flags.max_changes}


def _enumerated(partners: list, flags: _Flags) -> tuple[dict, int | None]:
    """The Candidates document the pair enumerates, and the count without the
    Search region when one was given."""
    from ...build import enumeration

    region = _search_region(partners, flags.atoms)
    bounds = _bounds(flags)
    if region is not None:
        everywhere = enumeration.enumerate_sets(partners, **bounds)
        chosen = enumeration.enumerate_sets(partners, region=region, **bounds)
        without_region = len(everywhere)
    else:
        chosen = enumeration.enumerate_sets(partners, **bounds)
        without_region = None
    document = {
        "schema": candidates.SCHEMA,
        "partners": partners,
        "bounds": bounds,
        "region": [list(atom) for atom in region] if region is not None else None,
        "solvent": None,
        "open_shell": None,
        "ceiling": None,
        "candidates": chosen,
    }
    return document, without_region


def _enumerate_lines(document: dict, without_region: int | None) -> list:
    """What `--enumerate` prints: the Candidate count without the Search
    region, the count with it, and the file written."""
    count = without_region if without_region is not None else len(document["candidates"])
    lines = [f"candidates: {count}"]
    if document["region"] is not None:
        lines.append(f"with the search region: {len(document['candidates'])}")
    return lines


def _picked(flags: _Flags) -> dict:
    """Candidate N of the Candidates file as an ordinary set."""
    try:
        document = candidates.read(flags.candidates)
    except candidates.CandidatesFileError as exc:
        raise UsageError(str(exc)) from None
    try:
        item = candidates.candidate(document, flags.pick)
    except candidates.CandidatesFileError as exc:
        raise UsageError(f"--pick: {exc}") from None
    return {
        "schema": bondset.SCHEMA,
        "partners": document["partners"],
        "changes": item["changes"],
        "reacting_pair": item["reacting_pair"],
        "source": candidates.source(document),
        "resolved": None,
    }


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
        if graph.mapping(_product_graph(document), observed) is not None:
            raise UsageError(f"{argument} already holds the set's product")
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
    reacted = _reacted(document, bonds, atoms)
    if reacted is not None:
        return reacted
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


def _reacted(document: dict, bonds: list, atoms: list) -> str | None:
    """The bonds a reacted encounter complex formed and broke, against the two
    partners laid end to end in its own atom order: a docked complex holds the
    host's atoms, then the guest's, each in its partner's own order, so either
    partner may come first. The order whose elements are the complex's and
    whose bonds differ least is taken; None when neither order's elements
    are, and the complex's numbering says nothing of the partners' (#297)."""
    best = None
    for order in (document["partners"], document["partners"][::-1]):
        elements = [element for item in order for element in item["elements"]]
        if elements != [atom[0] for atom in atoms]:
            continue
        start, before = 0, set()
        for item in order:
            before |= {tuple(sorted((start + first, start + second)))
                       for first, second in item["bonds"]}
            start += len(item["elements"])
        formed = sorted(set(bonds) - before)
        broken = sorted(before - set(bonds))
        if formed or broken:
            if best is None or len(formed) + len(broken) < len(best[0]) + len(best[1]):
                best = (formed, broken)
    if best is None:
        return None

    def named(pairs):
        return ", ".join(f"{atoms[i][0]}{i}–{atoms[j][0]}{j}" for i, j in pairs) or "none"

    return (f"the complex has reacted into another product: it formed "
            f"{named(best[0])} and broke {named(best[1])}")


# --- the command ------------------------------------------------------------


def handler(args) -> Result:
    """Write the reaction's Bond-change set and print it as the step-1
    question shows it, or enumerate the pair's Candidates and print their
    count."""
    flags = _read(args)
    opts = read_common(args)
    out = flags.out or ("candidates.json" if flags.enumerate else "set.json")
    if flags.pick is not None:
        if flags.partners:
            raise UsageError("--pick reads the Candidates file, not partner jobs: "
                             "give it as --pick N --candidates FILE")
        if any((flags.klass, flags.mapped, flags.product, flags.resolve,
                flags.enumerate)) or flags.atoms:
            raise UsageError("--pick takes Candidate N of the Candidates file: "
                             "give it no source and no --atoms")
        if Path(out).resolve() == Path(flags.candidates).resolve():
            raise UsageError(
                f"--pick: --out and --candidates both name {out}: the picked set "
                "would overwrite the Candidates file; pass --out")
        document = _picked(flags)
        replaced = bondset.write(out, document)
        lines = bondset.lines(document)
        lines.append(f"{'replaced' if replaced else 'wrote'} {out}")
        return Result(doc={"path": out, "replaced": replaced, "set": document},
                      lines=lines, capped=False)
    if flags.resolve is not None:
        if flags.partners:
            raise UsageError("--resolve takes the encounter complex, not partner jobs: "
                             "give it as --resolve EC_JOB")
        if flags.enumerate:
            raise UsageError("--enumerate takes the two partners, not an encounter "
                             "complex")
        if flags.atoms:
            raise UsageError("--atoms is for --enumerate (the Search region) or "
                             "--class: --resolve takes the encounter complex")
        if Path(out).resolve() == Path(flags.set).resolve():
            raise UsageError(
                f"--resolve: --out and --set both name {out}: the resolved copy "
                f"would overwrite the partner set; pass --out (for example "
                f"{_resolved_out_example(flags.resolve)})")
        document = _resolved(opts, flags.set, flags.resolve)
    else:
        if len(flags.partners) != 2:
            raise UsageError("propose needs two partner jobs, A then B: "
                             "give PARTNER_A PARTNER_B")
        jobs = [_load(opts, argument) for argument in flags.partners]
        warnings: list = []
        partners = [_partner_document(argument, job, label, opts, warnings)
                    for argument, job, label in zip(flags.partners, jobs, ("A", "B"))]
        if flags.enumerate:
            if flags.klass is not None:
                raise UsageError("--enumerate takes the pair's atoms: it needs no "
                                 "--class")
            if flags.mapped is not None:
                if flags.atoms:
                    raise UsageError("--enumerate --mapped is the one Candidate: it "
                                     "takes no Search region")
                document, without_region = _mapped_candidates(partners, flags)
            elif flags.product is not None:
                document, without_region = _product_candidates(partners, flags)
            else:
                document, without_region = _enumerated(partners, flags)
            replaced = candidates.write(out, document)
            lines = _enumerate_lines(document, without_region)
            lines.append(f"{'replaced' if replaced else 'wrote'} {out}")
            return Result(doc={"path": out, "replaced": replaced,
                               "candidates": document},
                          lines=lines, capped=False)
        if flags.klass is not None:
            if not flags.atoms:
                raise UsageError("--class needs --atoms aI bJ: the Reacting pair, "
                                 "one atom on each partner")
            document = _from_class(partners, flags.klass, flags.atoms)
        elif flags.mapped is not None:
            if flags.atoms:
                raise UsageError("--atoms is for --enumerate or --class: name the "
                                 "class as well")
            document = _from_mapped(partners, flags.mapped)
        elif flags.product is not None:
            found, _without_region = _product_candidates(partners, flags)
            document = _product_set(found, flags)
        else:
            raise UsageError("propose needs one source for the set: --class CLASS, "
                             "--mapped REACTION, --product SMILES, --resolve EC_JOB "
                             "or --enumerate")
    replaced = bondset.write(out, document)
    lines = bondset.lines(document)
    if flags.resolve is None:
        lines += [f"warning: {warning}" for warning in warnings]
    lines.append(f"{'replaced' if replaced else 'wrote'} {out}")
    return Result(doc={"path": out, "replaced": replaced, "set": document},
                  lines=lines, capped=False)



COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, remote_refused=True)
