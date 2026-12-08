"""The Bond-change sets one or two partners could undergo: the enumeration
behind `chemchi pot propose --enumerate`.

Every combination of formed and broken bonds within the person's bounds is
generated. Two partners must form at least one bond between them; one partner
forms or breaks bonds inside the molecule, so a set that forms no bond is a
ring opening or a dissociation. A combination
is pruned as it goes by each atom's bond count (H at most 1, C at most 4, ...),
which needs no RDKit, and the survivors are kept only when RDKit assigns the
product valid bond orders and sanitises it and the product's Charge separation
does not exceed the partners' own. For two partners, two sets that are
the same under the partners' symmetry are one Candidate: RDKit's canonical
SMILES of the set encoded as one molecule, its kept, formed and broken bonds as
three bond types, gives the same classes as the package's graph isomorphism on
the measured set. For one molecule every surviving combination is its own
Candidate, so a Search region names exactly what is scanned.

The product molecules come from the assignment: each fragment's canonical
SMILES, its formal charge and its unpaired electrons, which the enumeration's
no-change rule compares. The partners' total charge is the sum their SMILES
state, since a set file holds no charge.

RDKit is imported at module level: only `chemchi pot propose --enumerate` imports
this module, which keeps RDKit out of the CLI's startup.
"""
from __future__ import annotations

import itertools
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..core.candidates import Candidates

from rdkit import Chem, RDLogger
from rdkit.Chem import rdDetermineBonds

from ..core import bondset, graph as graphs
from ..core.candidates import charge_separation, is_stabilised_zwitterion
from .molecule import supplied_bond_mol

# RDKit's complaints about valence are expected while the enumeration tries
# combinations, and are not the command's output.
RDLogger.DisableLog("rdApp.*")

# The most bonds an atom may hold in a product, by element. An element not
# listed takes DEFAULT_DEGREE, so an unusual partner is bounded rather than
# unbounded.
MAX_DEGREE = {
    "H": 1, "B": 4, "C": 4, "N": 4, "O": 3, "F": 1, "Si": 4, "P": 5, "S": 6,
    "Cl": 1, "Br": 1, "I": 1,
}
DEFAULT_DEGREE = 4

# The three bond types the symmetry key writes the set's bonds as.
KEPT_BOND = Chem.BondType.SINGLE
FORMED_BOND = Chem.BondType.DOUBLE
BROKEN_BOND = Chem.BondType.TRIPLE


def total_charge(partners) -> int:
    """The partners' total formal charge, as their SMILES state it. A partner
    with no SMILES lineage contributes the neutral 0: a set file holds no
    charge, and the enumeration has nothing else to read."""
    charge = 0
    for item in partners:
        smiles = item.get("smiles")
        if not smiles:
            continue
        mol = Chem.MolFromSmiles(smiles)
        if mol is not None:
            charge += Chem.GetFormalCharge(mol)
    return charge


def _side(partners):
    """The partners as one atom order: their elements, each atom's partner
    position, their bonds as sorted pairs, and `(label, index) -> number`."""
    labels: list = []
    side: list = []
    before: set = set()
    number: dict = {}
    offset = 0
    for position, item in enumerate(partners):
        for index, element in enumerate(item["elements"]):
            labels.append(element)
            side.append(position)
            number[(item["label"], index)] = offset + index
        for first, second in item["bonds"]:
            before.add(tuple(sorted((offset + first, offset + second))))
        offset += len(item["elements"])
    return labels, side, before, number


def _region(partners, atoms) -> set | None:
    """The Search region's flat atom numbers, with the hydrogens of every
    marked heavy atom added. None when no region was given."""
    if atoms is None:
        return None
    labels, _side_of, before, number = _side(partners)
    allowed = {number[tuple(atom)] for atom in atoms}
    changed = True
    while changed:
        changed = False
        for first, second in before:
            if (first in allowed and labels[first] != "H"
                    and labels[second] == "H" and second not in allowed):
                allowed.add(second)
                changed = True
            if (second in allowed and labels[second] != "H"
                    and labels[first] == "H" and first not in allowed):
                allowed.add(first)
                changed = True
    return allowed


def _products(labels, bonds, charge, *, allow_charged_fragments=True):
    """The product molecules `bonds` give at `charge`: each fragment's
    canonical SMILES, charge and unpaired electrons, or None when RDKit cannot
    assign valid bond orders and sanitise the result. `allow_charged_fragments`
    is passed to RDKit: False draws a homolysis as radicals rather than an ion
    pair."""
    mol = supplied_bond_mol(list(labels), list(bonds))
    mol.AddConformer(Chem.Conformer(mol.GetNumAtoms()), assignId=True)
    try:
        rdDetermineBonds.DetermineBondOrders(
            mol, charge=charge, embedChiral=False,
            allowChargedFragments=allow_charged_fragments)
        Chem.SanitizeMol(mol)
        fragments = Chem.GetMolFrags(mol, asMols=True, sanitizeFrags=True)
    except Exception:
        return None
    return [{"smiles": Chem.MolToSmiles(fragment),
             "charge": Chem.GetFormalCharge(fragment),
             "unpaired": sum(atom.GetNumRadicalElectrons()
                             for atom in fragment.GetAtoms())}
            for fragment in fragments]


def _partner_molecules(products) -> tuple | None:
    """The molecules a product list stands for, as a multiset of canonical
    SMILES with formal charge: the identity a no-change set is judged by."""
    if products is None:
        return None
    return tuple(sorted((item["smiles"], item["charge"]) for item in products))


def _clean_homolysis(formed_count: int, broken_count: int,
                     products: list[dict]) -> bool:
    """True for a single-bond cleavage yielding two monoradical fragments."""
    return (formed_count == 0 and broken_count == 1
            and len(products) == 2
            and all(item["unpaired"] == 1 for item in products))


def _products_within(labels, bonds, charge, limit, *, allow_radicals=True):
    """The product molecules `bonds` give at `charge` when their Charge
    separation is no greater than `limit`, preferring RDKit's charged
    assignment and, for a single-bond cleavage, retrying with radicals when
    that assignment is over the limit. Only a clean two-fragment monoradical
    homolysis is accepted from the radical retry, excluding polyradicals and
    carbenes. None when neither assignment sanitises."""
    products = _products(labels, bonds, charge)
    if products is None:
        return None
    if sum(charge_separation(item["smiles"]) for item in products) <= limit:
        return products
    if not allow_radicals:
        return products
    radicals = _products(labels, bonds, charge, allow_charged_fragments=False)
    if (radicals is not None
            and len(radicals) == 2
            and all(item["unpaired"] == 1 for item in radicals)
            and sum(charge_separation(item["smiles"])
                    for item in radicals) <= limit):
        return radicals
    return products


def _excess_unpaired(formed_count: int, broken_count: int,
                     products: list[dict], partner_unpaired: int) -> bool:
    """True when `products` introduces unpaired electrons beyond
    `partner_unpaired` (polyradicals, carbenes, nitrenes) outside a clean
    single-bond homolysis."""
    total_unpaired = sum(item["unpaired"] for item in products)
    return (total_unpaired > partner_unpaired
            and not _clean_homolysis(formed_count, broken_count, products))


def _is_nitrogen_ylide_bond(bond) -> bool:
    """True for a bonded `[N+]-[C-]`, `[N+]=[C-]`, or `[N+]-[N-]` ylide
    (excluding closed-shell dative isonitriles `[N+]#[C-]` and diazo/azide
    `[N+]=[N-]` / `[N+]#[N-]`)."""
    a1, a2 = bond.GetBeginAtom(), bond.GetEndAtom()
    q1, q2 = a1.GetFormalCharge(), a2.GetFormalCharge()
    if q1 * q2 >= 0:
        return False
    pos, neg = (a1, a2) if q1 > 0 else (a2, a1)
    pair = (pos.GetSymbol(), neg.GetSymbol())
    order = bond.GetBondTypeAsDouble()
    return ((pair == ("N", "C") and order < 2.5)
            or (pair == ("N", "N") and order < 1.5))


def has_nitrogen_ylide(smiles: str) -> bool:
    """Whether `smiles` contains a bonded `[N+]-[C-]`, `[N+]=[C-]`, or
    `[N+]-[N-]` ylide."""
    if not smiles or ("[N+" not in smiles and "[n+" not in smiles):
        return False
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return False
    return any(_is_nitrogen_ylide_bond(bond) for bond in mol.GetBonds())


def product_key(candidate: dict,
                expected_elements: dict[str, int]) -> tuple:
    """Canonical product multiset `(smiles, charge, unpaired)` for
    product-graph deduplication, or `()` when products are absent or do not
    conserve the partners' element counts."""
    products = candidate.get("products") or []
    if not products:
        return ()
    if expected_elements:
        counts: dict[str, int] = {}
        for item in products:
            mol = Chem.MolFromSmiles(str(item.get("smiles") or ""))
            if mol is None:
                return ()
            for atom in Chem.AddHs(mol).GetAtoms():
                sym = atom.GetSymbol()
                counts[sym] = counts.get(sym, 0) + 1
        if counts != expected_elements:
            return ()
    return tuple(sorted(
        (str(item.get("smiles") or ""),
         int(item.get("charge") or 0),
         int(item.get("unpaired") or 0))
        for item in products
    ))


def _multi_step_ylide(formed_count: int, broken_count: int,
                      products: list[dict]) -> bool:
    """True when a multi-bond change produces a `[N+]-[C-]`, `[N+]=[C-]`, or
    `[N+]-[N-]` ylide."""
    return ((formed_count > 1 or broken_count > 1)
            and any(has_nitrogen_ylide(item["smiles"]) for item in products))


def _partner_separation(labels, bonds, charge) -> int:
    """The partners' own Charge separation at `charge`: read from their own
    bond graph the same way a Candidate's product is, and `abs(charge)` when
    that graph cannot be sanitised -- the smallest separation it must carry."""
    products = _products(labels, sorted(bonds), charge)
    if products is None:
        return abs(charge)
    return sum(charge_separation(product["smiles"]) for product in products)


def _symmetry_key(labels, before, after) -> str:
    """The set's symmetry class: RDKit's canonical SMILES of the set encoded
    as one molecule, its kept bonds single, formed bonds double and broken
    bonds triple."""
    kept, formed, broken = sorted(before & after), sorted(after - before), sorted(before - after)
    mol = supplied_bond_mol(list(labels), kept + formed + broken)
    for kind, pairs in ((FORMED_BOND, formed), (BROKEN_BOND, broken)):
        for first, second in pairs:
            mol.GetBondBetweenAtoms(first, second).SetBondType(kind)
    return Chem.MolToSmiles(mol, canonical=True)


def _product_graph(labels, bonds) -> "graphs.Graph":
    """A product's atoms and bonds as one unlabelled-bond graph."""
    return graphs.graph(labels, [(first, second, "") for first, second in bonds])


def makes_the_product(labels, after, product) -> bool:
    """Whether the product's bond graph is isomorphic to the one `after`
    gives, symmetry included."""
    product_labels, product_bonds = product
    if sorted(labels) != sorted(product_labels):
        return False
    return graphs.mapping(_product_graph(labels, after),
                         _product_graph(product_labels, product_bonds)) is not None


def _change_signature(candidate: dict) -> tuple:
    """The kinds and symmetry classes of a Candidate's changes: two symmetry
    images share it, and so can two different reactions, so it only groups
    the Candidates a canonical key must decide."""
    return tuple(sorted(
        (change.get("kind"),
         tuple(sorted(change.get("classes") or [])))
        for change in candidate.get("changes") or []))


def symmetry_images(document: Candidates | dict) -> dict:
    """Each Candidate rank mapped to the rank of the earlier Candidate it is a
    symmetry image of. Only a one-molecule document keeps its images; the
    two-partner path already collapsed them, so it has none.

    The changes' `classes` group the Candidates by the orbits they share, since images always do, and the set's canonical key decides inside
    a group: the same key is the same Candidate up to the partner's symmetry.
    The key is `_symmetry_key`, computed once per Candidate in a group that
    could hold an image, never while the enumeration runs."""
    from ..core.candidates import as_candidates

    document = as_candidates(document)
    partners = document.partners or []
    if len(partners) != 1:
        return {}
    partner = partners[0]
    before = {tuple(sorted(pair)) for pair in partner["bonds"]}
    groups: dict = {}
    for candidate in document.candidates or []:
        groups.setdefault(_change_signature(candidate), []).append(candidate)
    first: dict = {}
    images: dict = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        for candidate in sorted(members, key=lambda item: item["rank"]):
            after = set(before)
            for change in candidate.get("changes") or []:
                pair = tuple(sorted(atom[1] for atom in change["atoms"]))
                if change.get("kind") == graphs.FORMED:
                    after.add(pair)
                else:
                    after.discard(pair)
            key = _symmetry_key(partner["elements"], before, after)
            if key in first:
                images[candidate["rank"]] = first[key]
            else:
                first[key] = candidate["rank"]
    return images


def _orbits(partners) -> dict:
    """Each partner atom's symmetry class, by the set file's `classes` rule."""
    found = {}
    for item in partners:
        orbits = graphs.orbits(graphs.graph(
            item["elements"], [(first, second, "")
                               for first, second in item["bonds"]]))
        found[item["label"]] = orbits
    return found


def products_for(partners, changes) -> list:
    """The product molecules a set of changes gives, in the `changes` form a
    set file holds: each fragment's canonical SMILES, charge and unpaired
    electrons."""
    labels, _side_of, before, number = _side(partners)
    after = set(before)
    for change in changes:
        pair = tuple(sorted(number[tuple(atom)] for atom in change["atoms"]))
        if change["kind"] == graphs.FORMED:
            after.add(pair)
        else:
            after.discard(pair)
    return _products(labels, sorted(after), total_charge(partners)) or []


def _every_set(pairs, side_of, allowed, bounds, progress):
    """Every `(formed, broken)` set within `bounds` (most formed, most broken,
    most changes) over `pairs`, the non-bonds and the bonds: with `side_of`,
    two partners' sets, each forming a bond between them; without it, one
    molecule's, which may form none. Inside the Search region `allowed` when
    one is given. `progress` is told each count of formed bonds as it
    starts."""
    nonbonds, existing = pairs
    single = side_of is None
    for formed_count in range(0 if single else 1, bounds[0] + 1):
        if progress is not None:
            progress(f"enumerate: forming up to {formed_count} "
                     f"bond{'' if formed_count == 1 else 's'}")
        for formed in itertools.combinations(nonbonds, formed_count):
            if not single and not any(side_of[first] != side_of[second]
                                      for first, second in formed):
                continue
            if _inside(formed, allowed):
                for broken in _broken_sets(existing, formed_count, bounds,
                                           single, allowed):
                    yield formed, broken


def _broken_sets(existing, formed_count, bounds, single, allowed):
    """The bonds a set forming `formed_count` bonds may break within
    `bounds`: none at all only where a bond forms or two partners react."""
    _max_form, max_break, max_changes = bounds
    for broken_count in range(0, min(max_break, max_changes - formed_count) + 1):
        if single and formed_count + broken_count == 0:
            continue
        for broken in itertools.combinations(existing, broken_count):
            if _inside(broken, allowed):
                yield broken


def _given_sets(given, number, allowed, bounds) -> list:
    """The sets `given` names, each `(formed, broken)` pairs of `(label,
    index)` atoms, as the enumeration's sorted pairs of flat atom numbers:
    those within `bounds` and inside the Search region `allowed`, in the
    order `_every_set` yields them, so a symmetry class keeps the same
    member either way."""
    max_form, max_break, max_changes = bounds
    kept = set()
    for formed_atoms, broken_atoms in given:
        formed, broken = (
            tuple(sorted(tuple(sorted(number[tuple(atom)] for atom in pair))
                         for pair in pairs))
            for pairs in (formed_atoms, broken_atoms))
        if (len(formed) <= max_form and len(broken) <= max_break
                and len(formed) + len(broken) <= max_changes
                and _inside(formed, allowed) and _inside(broken, allowed)):
            kept.add((formed, broken))
    return sorted(kept, key=lambda pair: (len(pair[0]), pair[0],
                                          len(pair[1]), pair[1]))


def _inside(pairs, allowed) -> bool:
    return allowed is None or all(first in allowed and second in allowed
                                  for first, second in pairs)


def enumerate_sets(partners, *, max_form: int = 2, max_break: int = 2,  # noqa: C901, PLR0912, PLR0913, PLR0915
                   max_changes: int = 5, region=None, product=None, charge=None,
                   progress=None, pruned=None, unchanged=None,
                   catalysis_hook=None, given=None):
    """Every distinct Bond-change set the partners may undergo within the
    bounds, ranked fewest changes first. Two partners break ties by symmetry
    class, one molecule by its changed atoms' `(label, index)` order. A set
    whose product's Charge separation exceeds the partners' own is refused
    before ranking, and `pruned`, when given, grows by one entry per refused
    Candidate: every set for one molecule, one per symmetry class for two
    partners. A set that breaks a bond and is a neutral homolysis is retried
    as a radical pair before it is refused; a formed-only addition is not.
    A given `product` bypasses that rule.

    A set whose products are the partners' own molecules -- the same
    canonical SMILES with formal charge, as a multiset -- is no reaction and
    is refused. `unchanged`, when given, grows by one entry per such set,
    with the charge rule's unit: every set for one molecule, one per symmetry
    class for two partners.

    One partner: the between-partners rule does not apply, a set may
    form no bond (a ring opening or a dissociation), and the writer puts the
    first formed heavy-atom bond first, or the first broken bond when none
    forms.

    Each Candidate is `{rank, changes, products}`: the set's changes in the
    set file's form, the change the writer puts first at the front, and the
    product molecules the Candidate's set produces. `region` is a sequence of
    `(label, index)` Search-region atoms; `product` is a `(labels, bonds)`
    product graph the candidates are restricted to. `given`, when not None,
    is the only sets tried, each `(formed, broken)` pairs of `(label, index)`
    atoms, in place of every set within the bounds. `progress`, when
    given, is told each stage as it starts -- one line per count of formed
    bonds, never one per set.
    """
    labels, side_of, before, number = _side(partners)
    single = len(partners) == 1
    n = len(labels)
    allowed = _region(partners, region)
    charge = total_charge(partners) if charge is None else charge
    partner_products = (_products(labels, sorted(before), charge)
                        if product is None else None)
    separation = (0 if product is not None
                  else (sum(charge_separation(item["smiles"])
                            for item in partner_products)
                        if partner_products is not None else abs(charge)))
    partner_molecules = _partner_molecules(partner_products)
    partner_unpaired = (sum(item["unpaired"] for item in partner_products)
                        if partner_products else 0)
    degrees = [0] * n
    for first, second in before:
        degrees[first] += 1
        degrees[second] += 1
    nonbonds = [(first, second) for first in range(n) for second in range(first + 1, n)
                if (first, second) not in before]
    existing = sorted(before)
    if allowed is not None:
        # A region's pairs are generated first: only a pair inside it can
        # change, so the whole molecule's non-bonds are never listed.
        nonbonds = [pair for pair in nonbonds
                    if pair[0] in allowed and pair[1] in allowed]
        existing = [pair for pair in existing
                    if pair[0] in allowed and pair[1] in allowed]
    orbits = _orbits(partners)
    names = {position: atom for atom, position in number.items()}

    def change(kind: str, pair) -> dict:
        atoms = sorted((names[position] for position in pair),
                       key=lambda atom: (atom[0], atom[1]))
        return {"atoms": [[label, index] for label, index in atoms],
                "classes": [orbits[label][index] for label, index in atoms],
                "kind": kind}

    found: list = [] if single else {}
    pruned_keys: set = set()
    unchanged_keys: set = set()
    sets = (_given_sets(given, number, allowed, (max_form, max_break,
                                                 max_changes))
            if given is not None
            else _every_set((nonbonds, existing),
                            side_of if not single else None, allowed,
                            (max_form, max_break, max_changes), progress))
    for formed, broken in sets:
        formed_count, broken_count = len(formed), len(broken)
        counts = list(degrees)
        for first, second in formed:
            counts[first] += 1
            counts[second] += 1
        for first, second in broken:
            counts[first] -= 1
            counts[second] -= 1
        if any(counts[position] > MAX_DEGREE.get(labels[position],
                                                 DEFAULT_DEGREE)
               for position in range(n)):
            continue
        # No bare hydrogen: a hydrogen the set leaves with no bond
        # is a free atom, not a reaction's product.
        if any(counts[position] == 0 and labels[position] == "H"
               for position in range(n)):
            continue
        after = sorted((before - set(broken)) | set(formed))
        if product is not None:
            products = _products(labels, after, charge)
            if products is None:
                continue
            if not makes_the_product(labels, after, product):
                continue
        else:
            products = _products_within(
                labels, after, charge, separation,
                allow_radicals=(formed_count == 0 and broken_count == 1))
            if products is None:
                continue
            if _excess_unpaired(formed_count, broken_count, products,
                                partner_unpaired):
                continue
            if ((sum(charge_separation(item["smiles"])
                     for item in products) > separation
                 and not (formed_count <= 1 and broken_count <= 1
                          and is_stabilised_zwitterion(
                              products, separation)))
                    or _multi_step_ylide(formed_count, broken_count, products)):
                if pruned is not None:
                    if single:
                        pruned.append(tuple(after))
                    else:
                        key = _symmetry_key(labels, before,
                                            set(after))
                        if key not in pruned_keys:
                            pruned_keys.add(key)
                            pruned.append(tuple(after))
                continue
            # A set whose products are the partners is no reaction;
            # it is refused beside the charge-separated ones, with
            # the same unit: one per set, or per symmetry class.
            if (unchanged is not None
                    and partner_molecules is not None
                    and _partner_molecules(products)
                    == partner_molecules):
                if single:
                    unchanged.append(tuple(after))
                else:
                    key = _symmetry_key(labels, before, set(after))
                    if key not in unchanged_keys:
                        unchanged_keys.add(key)
                        unchanged.append(tuple(after))
                continue
        if not single:
            # Two partners' symmetry images are one Candidate. A
            # one-molecule run keeps every image, so it
            # computes no canonical key.
            key = _symmetry_key(labels, before, set(after))
            if key in found:
                continue
        found_changes = sorted((change(graphs.FORMED, pair) for pair in formed),
                               key=bondset.change_key)
        broken_changes = sorted((change(graphs.BROKEN, pair) for pair in broken),
                                key=bondset.change_key)
        provisional = {
            "schema": bondset.SCHEMA,
            "partners": partners,
            "changes": found_changes + broken_changes,
            "source": {"kind": "enumeration", "value": ""},
            "resolved": None,
        }
        if single:
            # No bond is between partners, so `chosen_change`'s
            # rule cannot apply. The writer's first change is the
            # first formed bond that is not to hydrogen, or the
            # first broken bond when none forms.
            heavy = [item for item in found_changes
                     if "H" not in (item["atoms"][0][0],
                                    item["atoms"][1][0])]
            if found_changes:
                chosen = found_changes.index((heavy or found_changes)[0])
                changes = (found_changes[chosen:] + found_changes[:chosen]
                           + broken_changes)
            else:
                changes = list(broken_changes)
        else:
            chosen = bondset.chosen_change(provisional)
            changes = (found_changes[chosen:chosen + 1]
                       + found_changes[:chosen]
                       + found_changes[chosen + 1:] + broken_changes)
        if single:
            found.append({"changes": changes,
                          "products": products})
        else:
            found[key] = {"changes": changes, "products": products}

    if not single and product is None and max_form >= 1 and catalysis_hook is not None:
        catalysis_hook(found)

    if single:
        # No canonical string ranks a one-molecule run: the changed atoms'
        # `(label, index)` order is deterministic. It does not put every
        # pair of images next to each other once a set changes several bonds.
        def rank_key(entry: dict):
            return (len(entry["changes"]),
                    sorted(tuple(atom) for change in entry["changes"]
                           for atom in change["atoms"]))
        ranked = sorted(found, key=rank_key)
    else:
        ranked = [entry for _key, entry in
                  sorted(found.items(),
                         key=lambda item: (len(item[1]["changes"]), item[0]))]
    candidates = []
    for rank, candidate in enumerate(ranked, 1):
        candidates.append({"rank": rank, "changes": candidate["changes"],
                           "products": candidate["products"]})
    return candidates
