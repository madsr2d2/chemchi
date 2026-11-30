"""`chemchi pot propose`: write a reaction's Bond-change set.

The set names every bond a reaction step forms or breaks, between the
partners or within either, on the partners' own atoms. `--mapped` takes an
atom-mapped reaction SMILES and translates its bond changes into partner
numbering: each reactant molecule is matched onto a partner job by graph
isomorphism, and the product side's mapped atoms give the changes. `--product`
takes the product the step makes and writes the smallest enumerated set that
explains it. `--enumerate` writes every Candidate the pair could undergo
within the bounds, and `--pick` writes one of them.

RDKit is imported only inside the work, as `new --smiles` does, so the
CLI's startup does not load it.
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from ...core import bondset, candidates, consent, explore_records, geometry, graph, selection
from ...core.bondset import BondSet
from ...core.reads import provenance_smiles
from ._shared import Common, UsageError, load_job, read_common
from ...core.points import Address, requested_point

# How many isomorphisms one molecule is matched by. A molecule of a few
# dozen atoms has far fewer, and only the smallest is kept.
_MAPPINGS = 2000

_ATOM_TOKEN_RE = re.compile(r"([A-Za-z])(\d+)")


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("partners", nargs="*", metavar="PARTNER",
                   help="the two partner jobs, A then B; one partner with "
                        "--enumerate runs the molecule's own reactions")
    source = p.add_mutually_exclusive_group()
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
    # The three bounds default to None so a bound given at its default value
    # can be told from an omitted one; `resolved_bounds` applies
    # the published defaults.
    p.add_argument("--max-form", type=int, metavar="N",
                   help="with --enumerate: the most bonds a set forms (default: 2)")
    p.add_argument("--max-break", type=int, metavar="N",
                   help="with --enumerate: the most bonds a set breaks (default: 3)")
    p.add_argument("--max-changes", type=int, metavar="N",
                   help="with --enumerate: the most bonds a set changes in all "
                        "(default: 5)")
    p.add_argument("--atoms", nargs="+", metavar="ATOM",
                   help="with --enumerate: the Search region, the atoms whose bonds may "
                        "change, each a partner letter and a 0-based atom such as a3 b5")
    p.add_argument("--all-atoms", action="store_true",
                   help="with --enumerate: search every atom instead of scoping to "
                        "describe's reactive sites")
    p.add_argument("--catalyst", metavar="PARTNER",
                   help="with --enumerate on two partners: partner acting as catalyst "
                        "(A, B, or 'none' to disable auto-detection of small protic shuttles)")
    p.add_argument("--set", metavar="FILE", default="set.json",
                   help="with --resolve: the partner set to resolve (default: %(default)s)")
    p.add_argument("--out", metavar="FILE",
                   help="where to write the file (default: candidates.json with "
                        "--enumerate, set.json otherwise, in the reaction folder)")


@dataclass(frozen=True)
class ProposeRequest:
    """What `pot propose` was asked for: the partners or the file to read, the
    bounds, the output, and the root jobs are looked for under."""
    opts: Common
    partners: tuple
    mapped: str | None
    product: str | None
    resolve: str | None
    enumerate: bool
    pick: int | None
    candidates: str
    max_form: int | None
    max_break: int | None
    max_changes: int | None
    atoms: tuple
    catalyst: str | None
    set: str
    out: str | None
    all_atoms: bool = False

    def bounds_supplied(self) -> bool:
        """Whether any bound flag was given, whatever its value."""
        return (self.max_form is not None or self.max_break is not None
                or self.max_changes is not None)

    def resolved_bounds(self) -> tuple[int, int, int]:
        """The form, break and changes bounds: each flag's value, or the
        published default 2, 3 and 5 where it was not given (an explicit
        zero stays zero)."""
        return (2 if self.max_form is None else self.max_form,
                3 if self.max_break is None else self.max_break,
                5 if self.max_changes is None else self.max_changes)


@dataclass(frozen=True)
class ProposeAnswer:
    """`pot propose`'s answer: the set or Candidates document and its lines."""
    document: dict
    lines: list


def read_request(args: argparse.Namespace) -> ProposeRequest:
    """The `pot propose` command line as the request `propose_set` takes."""
    return ProposeRequest(opts=read_common(args), partners=tuple(args.partners),
                  mapped=args.mapped, product=args.product,
                  resolve=args.resolve, enumerate=args.enumerate,
                  pick=args.pick, candidates=args.candidates,
                  max_form=args.max_form, max_break=args.max_break,
                  max_changes=args.max_changes, atoms=tuple(args.atoms or ()),
                  catalyst=args.catalyst, set=args.set, out=args.out,
                  all_atoms=bool(args.all_atoms))


# --- the partners -----------------------------------------------------------


def _partner_job_label(job, out: str) -> str:
    """A partner job's path relative to the folder holding `out`. Refuses a
    partner outside that folder so the written document stays portable and
    every later tier resolves it from the reaction folder."""
    doc_dir = Path(out).resolve().parent
    partner_dir = job.state.path.resolve()
    try:
        rel = partner_dir.relative_to(doc_dir)
    except ValueError:
        raise UsageError(
            f"partner job {partner_dir} lies outside the output folder "
            f"{doc_dir}: place the partner inside {doc_dir} or write --out "
            "into a folder that contains every partner"
        ) from None
    return rel.as_posix()


def _partner_document(job, label: str, opts,
                      warnings: list, out: str) -> dict:
    """One partner as the set file holds it: its elements and bonds in the
    job's own atom order, and the SMILES its lineage was built from."""
    import glob

    point = requested_point(job, Address())
    atoms = point.atoms
    return {
        "label": label,
        "job": _partner_job_label(job, out),
        "smiles": provenance_smiles(
            job, lambda ref, exclude: load_job(
                opts, ref, exclude=tuple(glob.escape(name) for name in exclude)),
            warnings),
        "elements": [atom[0] for atom in atoms],
        "bonds": [list(pair) for pair in geometry.bonds(atoms)],
    }


def _charge_from_input(job) -> int | None:
    """The whole system's charge in the job's ORCA input, or None. A
    multilayer input states its high-level region on the `*` line and the
    whole system in `%qmmm`, so the total layer wins."""
    from ...core.orca_input import read_input, whole_system_charge

    return whole_system_charge(read_input(job.inp_path))[0]


def _partner_graph(partner: dict):
    """A partner's graph as the set file holds it: its elements and the
    connectivity `connectivity`'s bond rule read."""
    return graph.graph(partner["elements"],
                       [(i, j, "") for i, j in partner["bonds"]])


# --- the reaction classes ---------------------------------------------------


def _name(atom) -> str:
    """A partner atom as the refusal names it, `B5`."""
    return f"{atom[0]}{atom[1]}"


def _resolved_out_example(ec_job: str) -> str:
    """The file the chain keeps an EC's resolved copy in: ec-G/set.json for
    the EC job ec-G/opt, or the job's own folder when it has no parent."""
    job = Path(ec_job.rstrip("/"))
    return str((job.parent if job.parent != Path(".") else job) / "set.json")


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
    params.removeHs = False  # type: ignore[assignment]  # rdkit's stub types its setters as returning the parameter object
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
        "source": {"kind": "mapped", "value": reaction},
        "resolved": None,
    }
    try:
        index = bondset.chosen_change(document)
    except bondset.SetFileError as exc:
        raise UsageError(f"--mapped: {exc}") from None
    document["changes"] = [formed[index]] + formed[:index] + formed[index + 1:] + broken
    return document


# --- the given product ------------------------------------------------------


def _product_side(smiles: str):
    """The product's atoms and bonds as one graph over its own order: each
    dot-separated molecule in turn, with every hydrogen explicit."""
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

    def __init__(self, partner_labels, partner_bonds, partner_of,  # noqa: PLR0913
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
        self.partner_labels = partner_labels
        self.product_labels = product_labels
        self.partner_neighbours = _neighbours(self.n, partner_bonds)
        self.product_neighbours = _neighbours(self.n, product_bonds)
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

    def within(self, bound: int) -> list:
        """Every distinct mapping with a bond formed between the partners and
        no more than `bound` changes: each set the product's enumeration at
        that bound can keep is one of them."""
        self.target = bound
        self.solutions = []
        self._walk(0, 0, 0, collect=True)
        return self.solutions

    def changes(self, mapping: list) -> tuple[list, list]:
        """A mapping's set: the partner bonds it forms and those it breaks,
        each a pair of partner atom numbers."""
        formed, broken = [], []
        for first in range(self.n):
            for second in range(first + 1, self.n):
                kept = frozenset((first, second)) in self.before
                made = frozenset((mapping[first], mapping[second])) in self.after
                if made and not kept:
                    formed.append((first, second))
                elif kept and not made:
                    broken.append((first, second))
        return formed, broken

    def _walk(self, position: int, count: int, formed: int, collect: bool) -> None:  # noqa: C901
        target = self.target
        if collect:
            if target is not None and count > target:
                return
        elif count >= self.best:
            return
        if position == self.n:
            if count < self.best_any:
                self.best_any = count
            if formed < 1:
                return
            if collect:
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
            least = count + added + self._still_to_change()
            if not (least > self.target if collect else least >= self.best):
                self._walk(position + 1, count + added, formed + new_formed,
                           collect)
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

    def _still_to_change(self) -> int:
        """The fewest changes the bonds between a placed and an unplaced atom
        can still make: a placed atom with `r` unplaced neighbours of one
        element before, whose product atom has `q` unused neighbours of that
        element after, keeps at most the smaller, so at least `|r - q|` of
        those bonds change. Each such bond has one placed end, so no change
        is counted twice, and the bound never passes the true count."""
        least = 0
        for atom in range(self.n):
            placed = self.mapping[atom]
            if placed < 0:
                continue
            tally: dict = {}
            for other in self.partner_neighbours[atom]:
                if self.mapping[other] < 0:
                    element = self.partner_labels[other]
                    tally[element] = tally.get(element, 0) + 1
            for other in self.product_neighbours[placed]:
                if not self.used[other]:
                    element = self.product_labels[other]
                    tally[element] = tally.get(element, 0) - 1
            least += sum(abs(value) for value in tally.values())
        return least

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


def _neighbours(count: int, bonds: set) -> list:
    """Each atom's bonded atoms, from a set of two-atom bonds."""
    found: list = [[] for _ in range(count)]
    for pair in bonds:
        first, second = tuple(pair)
        found[first].append(second)
        found[second].append(first)
    return found


def _product_sets(partners: list, smiles: str, bound: int) -> list:  # noqa: C901, PLR0912
    """The smallest sets a product explains, each on the partners' atoms.

    A product needing more than `bound` changes is refused naming the fewest
    changes it does need, which a wider search finds.
    """
    partner_labels, partner_bonds, partner_of = _partner_side(partners)
    product_labels, product_bonds = _product_side(smiles)
    if sorted(partner_labels) != sorted(product_labels):
        raise UsageError(f"--product: the product's formula is "
                         f"{selection.formula([(e,) for e in product_labels])}, the partners' is "
                         f"{selection.formula([(e,) for e in partner_labels])}")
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

    documents: list = []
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
            "source": {"kind": "product", "value": smiles},
            "resolved": None,
        }
        if not formed:
            continue
        try:
            chosen = bondset.chosen_change(document)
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


def _product_given_sets(partners: list, product: tuple, bound: int) -> list:
    """Every set that makes the product within `bound` changes, as `(formed,
    broken)` pairs of `(label, index)` atoms. A set makes the product exactly
    when it is a mapping of the partners onto it, so the enumeration tries
    these alone, not the whole molecule's sets, none of which it would
    keep."""
    partner_labels, partner_bonds, partner_of = _partner_side(partners)
    product_labels, product_bonds = product
    search = _Inference(partner_labels, partner_bonds, partner_of,
                        product_labels, product_bonds, bound=bound)
    atoms = [(item["label"], position) for item in partners
             for position in range(len(item["elements"]))]
    found = []
    for mapping in search.within(bound):
        formed, broken = search.changes(mapping)
        found.append(tuple([(atoms[first], atoms[second])
                            for first, second in pairs]
                           for pairs in (formed, broken)))
    return found


def _product_bounds(sets: list, flags: ProposeRequest) -> dict:
    """The enumeration's bounds, raised to the smallest set that reaches the
    product: its formed and broken counts, and no lower than the person's."""
    formed = max(sum(1 for change in document["changes"]
                     if change["kind"] == graph.FORMED) for document in sets)
    broken = max(sum(1 for change in document["changes"]
                     if change["kind"] == graph.BROKEN) for document in sets)
    most_form, most_break, most_changes = flags.resolved_bounds()
    return {"max_form": max(most_form, formed),
            "max_break": max(most_break, broken),
            "max_changes": most_changes}


def _product_candidates(partners: list, flags: ProposeRequest,
                        progress=None
                        ) -> tuple[dict, int | None, int, int, list]:
    """The Candidates a given product's enumeration leaves, ranked fewest
    changes first, the count without the Search region, the refused counts and
    widen list (always 0, 0, []: a given product bypasses the charge and
    no-change rules and is no region run)."""
    from ...build import enumeration

    if flags.product is None:  # the flags require one of the three sources
        raise UsageError("--product needs a reaction")
    sets = _product_sets(partners, flags.product, flags.resolved_bounds()[2])
    bounds = _product_bounds(sets, flags)
    region = _search_region(partners, flags.atoms)
    product = _product_side(flags.product)
    given = _product_given_sets(partners, product, bounds["max_changes"])
    chosen = enumeration.enumerate_sets(partners, region=region, product=product,
                                        given=given, progress=progress, **bounds)
    if not chosen:
        raise UsageError("--product: no Candidate makes the product at the raised "
                         "bounds")
    document = {
        "schema": candidates.SCHEMA,
        "partners": partners,
        "bounds": bounds,
        "region": [list(atom) for atom in region] if region is not None else None,
        "source": {"kind": "product", "value": flags.product},
        "solvent": None,
        "ceiling": None,
        "starts": 2,
        "candidates": chosen,
    }
    return document, None, 0, 0, []


def _mapped_candidates(partners: list, flags: ProposeRequest
                       ) -> tuple[dict, None, int, int, list]:
    """A given mapped reaction as the one Candidate."""
    from ...build import enumeration

    if flags.mapped is None:  # the flags require one of the three sources
        raise UsageError("--mapped needs a reaction")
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
        "source": {"kind": "mapped", "value": flags.mapped},
        "solvent": None,
        "ceiling": None,
        "starts": 2,
        "candidates": [{"rank": 1, "changes": changes,
                        "products": enumeration.products_for(partners, changes)}],
    }
    return document, None, 0, 0, []


def _product_set(document: dict, flags: ProposeRequest) -> dict:
    """The smallest enumerated Candidate as an ordinary set file."""
    candidate = document["candidates"][0]
    return {
        "schema": bondset.SCHEMA,
        "partners": document["partners"],
        "changes": candidate["changes"],
        "source": {"kind": "product", "value": flags.product},
        "resolved": None,
    }


def _product_graph(document: BondSet | dict):
    """The partners' graph with the set applied: every bond the set forms and
    none it breaks, so an encounter complex that already holds it has reached
    the product."""
    planned = bondset.planned_graph(document)
    bonds = [(i, j, "") for i in range(len(planned))
             for j in planned.edges.get(i, {})
             if planned.state(i, j) != graph.BROKEN]
    return graph.graph(planned.labels, bonds)


def _search_region(partners: list, tokens) -> tuple | None:
    """`--enumerate`'s `--atoms` as the Search region: `(partner label, 0-based
    atom)` in the order given, or None when no region was asked for.
    A token is a letter and a number, `a3` or `b5`."""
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
                names = "A and B" if len(elements) == 2 else "A"
                raise UsageError(f"--atoms {piece!r}: the partner is {names}")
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


def _bounds(flags: ProposeRequest, single: bool = False) -> dict:
    """The enumeration's bounds, refused when a count cannot mean anything.
    With one partner a set need form no bond, so `--max-form 0` is allowed."""
    least = 0 if single else 1
    most_form, most_break, most_changes = flags.resolved_bounds()
    if most_form < least or most_break < 0 or most_changes < 1:
        raise UsageError(f"--max-form takes at least {least}, --max-break 0 or "
                         "more, and --max-changes at least 1")
    return {"max_form": most_form, "max_break": most_break,
            "max_changes": most_changes}


# The most non-bonds a one-molecule run enumerates with no Search region: above
# it the count is refused, with the exact number, and `--atoms` named.
REGIONLESS_NONBONDS = 1000


def _nonbond_count(partners: list) -> int:
    """The whole molecule's non-bond pairs: n(n-1)/2 less its bonds."""
    atoms = sum(len(item["elements"]) for item in partners)
    bonds = sum(len(item["bonds"]) for item in partners)
    return atoms * (atoms - 1) // 2 - bonds


def _widen(partners: list, region, bounds: dict,
           charge: int | None) -> list[dict]:
    """Each heavy atom outside the region whose addition admits at least one
    Candidate, with that count. The atom's hydrogens come with it, as the
    region rule adds them."""
    from ...build import enumeration

    found_atoms = []
    present = set(region)
    for item in partners:
        for index, element in enumerate(item["elements"]):
            atom = (item["label"], index)
            if element == "H" or atom in present:
                continue
            chosen = enumeration.enumerate_sets(
                partners, region=tuple(region) + (atom,), charge=charge,
                **bounds)
            if chosen:
                found_atoms.append({"atom": f"{item['label'].lower()}{index}",
                                    "candidates": len(chosen)})
    return found_atoms


def _validate_catalyst(flags: ProposeRequest) -> str | None:
    if flags.catalyst is None:
        return None
    if not flags.enumerate or len(flags.partners) != 2 or flags.mapped or flags.product:
        raise UsageError("--catalyst applies only to two-partner --enumerate")
    token = flags.catalyst.strip().lower()
    if token == "none":
        return "none"
    if token in ("a", "b"):
        return token.upper()
    raise UsageError(
        f"--catalyst: expected A, B or none, got {flags.catalyst!r}")


def _default_reactive_region(partners: list, jobs: list) -> tuple | None:
    """Default reactive Search region across `partners`: each partner's
    `structure.reactive_region` (role atoms plus 1-bond neighbours), falling
    back to all atoms on perception failure or empty roles. Returns None when
    nothing is pruned."""
    from ...build import structure

    selected: list[tuple[str, int]] = []
    any_pruned = False
    for partner, job in zip(partners, jobs):
        atoms = requested_point(job, Address()).atoms
        job_charge = _charge_from_input(job)
        subset = structure.reactive_region(
            atoms, job_charge, smiles_text=partner.get("smiles"))
        if subset is None:
            selected.extend((partner["label"], idx) for idx in range(len(atoms)))
        else:
            any_pruned = True
            selected.extend((partner["label"], idx) for idx in subset)
    return tuple(selected) if any_pruned else None


def _validate_all_atoms(flags: ProposeRequest) -> None:
    if not flags.all_atoms:
        return
    if not flags.enumerate or flags.mapped is not None or flags.product is not None:
        raise UsageError("--all-atoms applies only to --enumerate")
    if flags.atoms:
        raise UsageError("--all-atoms and --atoms cannot be combined")


def _enumerated(partners: list, flags: ProposeRequest,
                progress=None, charge=None,
                jobs: list | None = None
                ) -> tuple[dict, int | None, int, int, list[dict], list]:
    """The Candidates document the partners enumerate, the count without the
    Search region, how many sets the charge rule refused, how many were no
    reaction, the atoms whose addition to an empty region would admit a
    Candidate, and the catalyst label for each catalysed Candidate added."""
    from ...build import enumeration

    catalyst = _validate_catalyst(flags)
    _validate_all_atoms(flags)
    if flags.atoms:
        region = _search_region(partners, flags.atoms)
    elif flags.all_atoms or not jobs:
        region = None
    else:
        region = _default_reactive_region(partners, jobs)
    bounds = _bounds(flags, single=len(partners) == 1)
    if len(partners) == 1 and region is None:
        count = _nonbond_count(partners)
        if count > REGIONLESS_NONBONDS:
            raise UsageError(
                f"--enumerate: {count} non-bonds without a Search region, above "
                f"the {REGIONLESS_NONBONDS:,} bound: pass --atoms to name the "
                "atoms whose bonds may change")
    extra = {"charge": charge} if charge is not None else {}
    pruned: list = []
    unchanged: list = []
    catalysed: list = []
    chosen = (enumeration.enumerate_sets(partners, region=region,
                                         progress=progress, pruned=pruned,
                                         unchanged=unchanged,
                                         catalyst=catalyst,
                                         catalysed=catalysed,
                                         **extra, **bounds)
              if region is not None
              else enumeration.enumerate_sets(partners, progress=progress,
                                              pruned=pruned,
                                              unchanged=unchanged,
                                              catalyst=catalyst,
                                              catalysed=catalysed,
                                              **extra, **bounds))
    without_region = None
    document = {
        "schema": candidates.SCHEMA,
        "partners": partners,
        "bounds": bounds,
        "region": [list(atom) for atom in region] if region is not None else None,
        "source": {"kind": "enumerated"},
        "solvent": None,
        "ceiling": None,
        "starts": 2,
        "candidates": chosen,
    }
    widen = (_widen(partners, region, bounds, charge)
             if region is not None and not chosen else [])
    return document, without_region, len(pruned), len(unchanged), widen, catalysed


def _prior_candidates(out: str) -> candidates.Candidates | None:
    """The Candidates file a re-enumeration would replace, or None when there
    is none. A file this chemchi cannot read is refused with nothing written,
    so a re-enumeration never discards a file whose provenance it cannot
    carry."""
    if not Path(out).exists():
        return None
    try:
        return explore_records.read_candidates(out)
    except candidates.CandidatesFileError as exc:
        raise UsageError(f"--enumerate: {exc}") from None


def _enumerate_lines(document: dict, pruned: int = 0, unchanged: int = 0,
                     widen: list | None = None,
                     catalysed: list | None = None) -> list:
    """What `--enumerate` prints: the Candidates' count, for one molecule how
    many of them are symmetry images of an earlier Candidate, the number the
    Charge separation rule refused when any, the number that were no reaction,
    the number of catalysed Candidates added when any, and -- for a region
    that admits none -- the both-ends rule and the atoms whose addition would
    admit a Candidate. A run with a Search region has no whole-space total to
    print."""
    line = f"candidates: {len(document['candidates'])}"
    if len(document.get("partners") or []) == 1:
        from ...build import enumeration
        line += (f" \u00b7 symmetry images: "
                 f"{len(enumeration.symmetry_images(document))}")
    lines = [line]
    if catalysed:
        lines.append(f"catalysed: {len(catalysed)} (partner {catalysed[0]})")
    if pruned:
        lines.append(f"pruned: {pruned} charge-separated")
    if unchanged:
        lines.append(f"pruned: {unchanged} no change")
    if document.get("region") is not None and not document["candidates"]:
        lines.append("the both-ends rule: a region must hold both atoms of "
                     "every bond a Candidate forms or breaks")
        for entry in widen or []:
            count = entry["candidates"]
            lines.append(f"add {entry['atom']} to the region: {count} "
                         f"Candidate{'' if count == 1 else 's'}")
    return lines


# The Candidates `--enumerate` prints a row for; the rest are counted.
TABLE_ROWS = 10


def _product_text(product: dict) -> str:
    """One product as the table names it: its heavy-atom SMILES, then its
    charge when it has one and `radical` when it has an unpaired electron."""
    from ...build.smiles import without_hydrogens

    text = without_hydrogens(product["smiles"])
    if product.get("charge"):
        text += f"({product['charge']:+d})"
    if product.get("unpaired"):
        text += " radical"
    return text


def candidate_table(document: dict, path: str) -> list[str]:
    """One line per Candidate, best ranked first and at most `TABLE_ROWS`:
    its rank, each bond it forms or breaks by partner atom (`a8(H)`, as
    `--atoms` names it) and its products; the rest are counted, with the file
    that holds them."""
    rows = []
    for item in document["candidates"][:TABLE_ROWS]:
        changes = " · ".join(
            f"{bondset.KIND_WORDS.get(change['kind'], change['kind'])} " + "-".join(
                f"{label.lower()}{index}({bondset.element(document, (label, index))})"
                for label, index in change["atoms"])
            for change in item["changes"])
        products = " + ".join(_product_text(product) for product in item.get("products") or [])
        rows.append(f"c{item['rank']:<3} {changes} -> {products}")
    rest = len(document["candidates"]) - len(rows)
    if rest > 0:
        rows.append(f"{rest} more in {path}")
    return rows


def _written(out: str, document: dict) -> bool:
    """Write the set to `out`, refusing by name a path it cannot write."""
    try:
        return explore_records.write_set(out, document)
    except bondset.SetFileError as exc:
        raise UsageError(str(exc)) from None


def _picked(flags: ProposeRequest) -> dict:
    """Candidate N of the Candidates file as an ordinary set."""
    if flags.pick is None:  # `_picked` answers a `--pick` request
        raise UsageError("--pick needs a Candidate number")
    try:
        document = explore_records.read_candidates(flags.candidates)
    except candidates.CandidatesFileError as exc:
        raise UsageError(str(exc)) from None
    try:
        item = candidates.candidate(document, flags.pick)
    except candidates.CandidatesFileError as exc:
        raise UsageError(f"--pick: {exc}") from None
    return {
        "schema": bondset.SCHEMA,
        "partners": document.partners,
        "changes": item["changes"],
        "source": candidates.source(document),
        "resolved": None,
    }


def _resolved(opts, set_path: str, argument: str) -> dict:
    """The partner set resolved onto one encounter complex's atoms."""
    from ...core import pool

    try:
        document = explore_records.read_set(set_path)
    except bondset.SetFileError as exc:
        raise UsageError(str(exc)) from None
    if document.resolved is not None:
        raise UsageError(f"{set_path} is already resolved to {document.resolved['job']}: "
                         "--resolve takes a partner set")
    job = load_job(opts, argument)
    atoms = requested_point(job, Address()).atoms
    pairs = geometry.bonds(atoms)
    observed = graph.graph([atom[0] for atom in atoms],
                           [(i, j, "") for i, j in pairs])
    plan = bondset.partner_graph(document)

    # One mapping for every change, so a hydrogen that forms one bond and
    # breaks another is the same hydrogen in both. Among the symmetry-
    # equivalent mappings, the one that puts the set's forming pairs closest,
    # a bond formed inside a partner counted too.
    found = pool.resolve(document, atoms, pairs)
    if found is None:
        if graph.mapping(_product_graph(document), observed) is not None:
            raise UsageError(f"{argument} already holds the set's product")
        raise UsageError(f"{argument}: {_why_not_the_partners(document, plan, observed, atoms)}")

    copy = document.as_dict()
    copy["resolved"] = {"job": argument,
                        "changes": [list(pair) for pair in found.changes]}
    return copy


def _why_not_the_partners(document, plan, observed, atoms: list) -> str:
    """Why an encounter complex's bond graph is not the two partners', naming
    the bond that differs when one bond does."""
    if len(plan) != len(observed):
        return (f"the encounter complex has {len(observed)} atoms and the two partners "
                f"{len(plan)}: it is not the partners' complex")
    if sorted(plan.labels) != sorted(observed.labels):
        wanted: dict = {}
        found: dict = {}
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


def _reacted(document, bonds: list, atoms: list) -> str | None:
    """The bonds a reacted encounter complex formed and broke, against the two
    partners laid end to end in its own atom order: a docked complex holds the
    host's atoms, then the guest's, each in its partner's own order, so either
    partner may come first. The order whose elements are the complex's and
    whose bonds differ least is taken; None when neither order's elements
    are, and the complex's numbering says nothing of the partners'."""
    best = None
    for order in (document.partners, document.partners[::-1]):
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


def propose_set(request: ProposeRequest) -> ProposeAnswer:  # noqa: C901, PLR0912, PLR0915
    """The set, or the Candidates, the request asks for, written and printed
    as the step-1 question shows it."""
    flags = request
    opts = request.opts
    out = flags.out or ("candidates.json" if flags.enumerate else "set.json")
    _validate_all_atoms(flags)
    if flags.pick is not None:
        if flags.partners:
            raise UsageError("--pick reads the Candidates file, not partner jobs: "
                             "give it as --pick N --candidates FILE")
        if any((flags.mapped, flags.product, flags.resolve,
                flags.enumerate)) or flags.atoms:
            raise UsageError("--pick takes Candidate N of the Candidates file: "
                             "give it no source and no --atoms")
        if Path(out).resolve() == Path(flags.candidates).resolve():
            raise UsageError(
                f"--pick: --out and --candidates both name {out}: the picked set "
                "would overwrite the Candidates file; pass --out")
        document = _picked(flags)
        replaced = _written(out, document)
        lines = bondset.lines(document)
        lines.append(f"{'replaced' if replaced else 'wrote'} {out}")
        return ProposeAnswer({"path": out, "replaced": replaced, "set": document},
                             lines)
    if flags.resolve is not None:
        if flags.partners:
            raise UsageError("--resolve takes the encounter complex, not partner jobs: "
                             "give it as --resolve EC_JOB")
        if flags.enumerate:
            raise UsageError("--enumerate takes the two partners, not an encounter "
                             "complex")
        if flags.atoms:
            raise UsageError("--atoms is for --enumerate (the Search region): "
                             "--resolve takes the encounter complex")
        if Path(out).resolve() == Path(flags.set).resolve():
            raise UsageError(
                f"--resolve: --out and --set both name {out}: the resolved copy "
                f"would overwrite the partner set; pass --out (for example "
                f"{_resolved_out_example(flags.resolve)})")
        document = _resolved(opts, flags.set, flags.resolve)
    else:
        single = len(flags.partners) == 1
        if len(flags.partners) not in (1, 2):
            raise UsageError("pot propose needs one partner (with --enumerate) or two "
                             "partner jobs, A then B")
        if single and not flags.enumerate:
            raise UsageError("pot propose takes one partner only with --enumerate: "
                             "--mapped, --product and --resolve name a reaction of "
                             "two partners")
        if single and flags.mapped is not None:
            raise UsageError("--mapped is a reaction of two partners: give both "
                             "PARTNER_A PARTNER_B")
        if single and flags.product is not None:
            raise UsageError("--product explains a reaction of two partners: give "
                             "both PARTNER_A PARTNER_B")
        jobs = [load_job(opts, argument) for argument in flags.partners]
        warnings: list = []
        labels = ("A",) if single else ("A", "B")
        partners = [_partner_document(job, label, opts, warnings, out)
                    for job, label in zip(jobs, labels)]
        if flags.enumerate:
            prior = _prior_candidates(out)
            catalysed: list = []

            def progress(text):
                print(text, file=sys.stderr)
            if flags.mapped is not None:
                _validate_catalyst(flags)
                _validate_all_atoms(flags)
                if flags.atoms:
                    raise UsageError("--enumerate --mapped is the one Candidate: it "
                                     "takes no Search region")
                document, without_region, pruned, unchanged, widen = (
                    _mapped_candidates(partners, flags))
            elif flags.product is not None:
                _validate_catalyst(flags)
                _validate_all_atoms(flags)
                document, without_region, pruned, unchanged, widen = (
                    _product_candidates(partners, flags, progress))
            else:
                charge = None
                if single:
                    _validate_catalyst(flags)
                    charge = _charge_from_input(jobs[0])
                    if charge is None:
                        raise UsageError(
                            f"{flags.partners[0]}: its input states no charge: a "
                            "one-molecule enumeration needs the molecule's own "
                            "charge")
                document, without_region, pruned, unchanged, widen, catalysed = (
                    _enumerated(partners, flags, progress, charge=charge, jobs=jobs))
            document["starts"] = 3 if single else 2
            document["consent"] = consent.enumeration(
                prior, bounds=flags.mapped is not None or flags.bounds_supplied(),
                region=bool(flags.atoms))
            replaced = explore_records.write_candidates(out, document)
            lines = _enumerate_lines(document, pruned, unchanged, widen,
                                     catalysed)
            if (not flags.atoms and not flags.all_atoms
                    and document.get("region") is not None):
                total = sum(len(p.get("elements") or [])
                            for p in document.get("partners") or [])
                lines.insert(
                    1,
                    f"region: reactive sites ({len(document['region'])}/{total} "
                    "atoms; pass --all-atoms for full space)")
            lines.append(f"{'replaced' if replaced else 'wrote'} {out}")
            lines += candidate_table(document, out)
            return ProposeAnswer({"path": out, "replaced": replaced,
                                  "candidates": document, "widen": widen}, lines)
        _validate_catalyst(flags)
        if flags.mapped is not None:
            if flags.atoms:
                raise UsageError("--atoms is the Search region for --enumerate: "
                                 "it does not apply to --mapped")
            document = _from_mapped(partners, flags.mapped)
        elif flags.product is not None:
            found, _without_region, _pruned, _unchanged, _widen = (
                _product_candidates(partners, flags))
            document = _product_set(found, flags)
        else:
            raise UsageError("pot propose needs one source for the set: --mapped "
                             "REACTION, --product SMILES, --resolve EC_JOB or "
                             "--enumerate")
    replaced = _written(out, document)
    lines = bondset.lines(document)
    if flags.resolve is None:
        lines += [f"warning: {warning}" for warning in warnings]
    lines.append(f"{'replaced' if replaced else 'wrote'} {out}")
    return ProposeAnswer({"path": out, "replaced": replaced, "set": document}, lines)
