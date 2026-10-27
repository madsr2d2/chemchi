"""`orcamon propose`: write a reaction's Bond-change set. Everything about
this command lives here.

The set names every bond a reaction step forms or breaks, between the
partners or within either, on the partners' own atoms. `--mapped` takes an
atom-mapped reaction SMILES and translates its bond changes into partner
numbering: each reactant molecule is matched onto a partner job by graph
isomorphism, and the product side's mapped atoms give the changes.

RDKit is imported only inside the handler, as `new --smiles` does, so the
CLI stays standard library at module level.
"""
from __future__ import annotations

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


def add_arguments(p) -> None:
    p.add_argument("partners", nargs="*", metavar="PARTNER",
                   help="the two partner jobs, A then B")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--mapped", metavar="REACTION",
                        help="an atom-mapped reaction SMILES: the reactant molecules, "
                             "'>>', the product molecules; every atom mapped")
    source.add_argument("--resolve", metavar="EC_JOB",
                        help="write the set resolved onto an encounter complex's atoms, "
                             "choosing the nearest of its symmetry-equivalent atoms")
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
    mapped: str | None
    resolve: str | None
    set: str
    out: str


def _read(args) -> _Flags:
    return _Flags(partners=tuple(args.partners), mapped=args.mapped,
                  resolve=args.resolve, set=args.set, out=args.out)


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
        document = _resolved(opts, flags.set, flags.resolve)
    else:
        if len(flags.partners) != 2:
            raise UsageError("propose needs two partner jobs, A then B: "
                             "give PARTNER_A PARTNER_B")
        jobs = [_load(opts, argument) for argument in flags.partners]
        warnings: list = []
        partners = [_partner_document(argument, job, label, opts, warnings)
                    for argument, job, label in zip(flags.partners, jobs, ("A", "B"))]
        if flags.mapped is None:
            raise UsageError("propose needs one source for the set: --mapped REACTION "
                             "or --resolve EC_JOB")
        document = _from_mapped(partners, flags.mapped)
    replaced = bondset.write(flags.out, document)
    lines = bondset.lines(document)
    if flags.resolve is None:
        lines += [f"warning: {warning}" for warning in warnings]
    lines.append(f"{'replaced' if replaced else 'wrote'} {flags.out}")
    return Result(doc={"path": flags.out, "replaced": replaced, "set": document},
                  lines=lines, capped=False)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, remote_refused=True)
