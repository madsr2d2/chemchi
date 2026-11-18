"""The difference between two described structures once their atoms are
mapped: bonds formed, broken and changed, hydrogens per mapped heavy atom and
ring changes, all in the reference's numbering.

Plain data in and plain data out: the caller hands the two structure documents
and the mapping module's result, and no RDKit object crosses this boundary.
"""
from __future__ import annotations


def _heavy_counts(atoms: list, bonds: list) -> tuple[dict[int, int], dict[int, list[int]]]:
    """Each heavy atom's explicit hydrogens and the hydrogens bonded to more
    than one heavy atom."""
    neighbours: dict[int, list[int]] = {}
    for i, j in bonds:
        neighbours.setdefault(i, []).append(j)
        neighbours.setdefault(j, []).append(i)
    counts: dict[int, int] = {}
    bridging: dict[int, list[int]] = {}
    for index, atom in enumerate(atoms):
        if atom["element"] == "H":
            heavy = [other for other in neighbours.get(index, [])
                     if atoms[other]["element"] != "H"]
            if len(heavy) > 1:
                bridging[index] = sorted(heavy)
        else:
            counts[index] = 0
    for index, atom in enumerate(atoms):
        if atom["element"] == "H":
            continue
        counts[index] = sum(1 for other in neighbours.get(index, [])
                            if atoms[other]["element"] == "H")
    return counts, bridging


def _orders(document: dict) -> dict[tuple[int, int], str] | None:
    if document.get("bond_orders") is None:
        return None
    return {tuple(entry["atoms"]): entry["order"]
            for entry in document["bond_orders"]}


def _heavy_bonds(document: dict) -> set[tuple[int, int]]:
    atoms = document["atoms"]
    return {tuple(pair) for pair in document["bonds"]
            if atoms[pair[0]]["element"] != "H"
            and atoms[pair[1]]["element"] != "H"}


def _bond_diff(target: dict, reference: dict, mapping: dict[int, int]) -> dict:
    target_bonds = _heavy_bonds(target)
    ref_bonds = _heavy_bonds(reference)
    mapped = {tuple(sorted((mapping[i], mapping[j]))) for i, j in target_bonds
              if i in mapping and j in mapping}
    formed = sorted(mapped - ref_bonds)
    broken = sorted(ref_bonds - mapped)
    unmapped = []
    for i, j in sorted(tuple(pair) for pair in target["bonds"]):
        heavy_unmapped = ((target["atoms"][i]["element"] != "H" and i not in mapping)
                          or (target["atoms"][j]["element"] != "H" and j not in mapping))
        if heavy_unmapped:
            unmapped.append({"side": "target", "atoms": [i, j],
                             "reason": "involves an unmapped atom"})
    used = set(mapping.values())
    for i, j in sorted(tuple(pair) for pair in reference["bonds"]):
        heavy_unmapped = ((reference["atoms"][i]["element"] != "H" and i not in used)
                          or (reference["atoms"][j]["element"] != "H" and j not in used))
        if heavy_unmapped:
            unmapped.append({"side": "reference", "atoms": [i, j],
                             "reason": "involves an unmapped atom"})
    why: dict[str, str] = {}
    target_orders, ref_orders = _orders(target), _orders(reference)
    changed = None
    if target_orders is None or ref_orders is None:
        why["changed"] = ("the bond orders were not perceived on the "
                          + ("target" if target_orders is None else "reference"))
    else:
        changed = []
        for i, j in sorted(mapped & ref_bonds):
            before, after = ref_orders.get((i, j)), None
            for target_i, target_j in target_bonds:
                if (target_i in mapping and target_j in mapping
                        and tuple(sorted((mapping[target_i], mapping[target_j])))
                        == (i, j)):
                    after = target_orders.get((target_i, target_j))
                    break
            if before is not None and after is not None and before != after:
                changed.append({"atoms": [i, j], "from": before, "to": after})
    return {"formed": [list(pair) for pair in formed],
            "broken": [list(pair) for pair in broken],
            "changed": changed, "unmapped": unmapped, "why": why}


def _hydrogen_diff(target: dict, reference: dict, mapping: dict[int, int]) -> dict:
    target_counts, target_bridges = _heavy_counts(target["atoms"], target["bonds"])
    ref_counts, ref_bridges = _heavy_counts(reference["atoms"], reference["bonds"])
    ambiguous = set()
    bridging = []
    for hydrogen, heavies in sorted(ref_bridges.items()):
        ambiguous.update(heavies)
        bridging.append({"hydrogen": hydrogen, "between": heavies})
    for hydrogen, heavies in sorted(target_bridges.items()):
        mapped_heavies = sorted(mapping[heavy] for heavy in heavies if heavy in mapping)
        if mapped_heavies:
            ambiguous.update(mapped_heavies)
            bridging.append({"hydrogen": None, "target_hydrogen": hydrogen,
                             "between": mapped_heavies})
    entries = []
    for target_atom, ref_atom in sorted(mapping.items(), key=lambda pair: pair[1]):
        delta = target_counts.get(target_atom, 0) - ref_counts.get(ref_atom, 0)
        if delta or ref_atom in ambiguous:
            entries.append({"atom": ref_atom, "delta": delta,
                            "ambiguous": ref_atom in ambiguous})
    return {"per_heavy": entries, "bridging": bridging, "why": {}}


def _ring_diff(target: dict, reference: dict, mapping: dict[int, int]) -> dict:
    ref_rings = {tuple(sorted(ring)) for ring in reference["rings"]}
    mapped = set()
    unmapped = []
    for ring in target["rings"]:
        if any(atom not in mapping for atom in ring):
            unmapped.append(sorted(ring))
            continue
        mapped.add(tuple(sorted(mapping[atom] for atom in ring)))
    return {"formed": [list(ring) for ring in sorted(mapped - ref_rings)],
            "opened": [list(ring) for ring in sorted(ref_rings - mapped)],
            "retained": [list(ring) for ring in sorted(mapped & ref_rings)],
            "unmapped": unmapped}


def read_diff(target: dict, reference: dict, mapping: dict) -> dict:
    """The bond, hydrogen and ring difference between two structure documents,
    with `mapping` the mapping module's result (its `mapping` field is target
    atom -> reference atom)."""
    atom_map = {target: reference for target, reference in mapping["map"]}
    return {"bonds": _bond_diff(target, reference, atom_map),
            "hydrogens": _hydrogen_diff(target, reference, atom_map),
            "rings": _ring_diff(target, reference, atom_map)}


def _elements_same(target: dict, reference: dict, mapping: dict[int, int]) -> bool:
    target_atoms = target["atoms"]
    ref_atoms = reference["atoms"]
    return all(target_atoms[target_atom]["element"] == ref_atoms[ref_atom]["element"]
               for target_atom, ref_atom in mapping.items())


def _orders_same(target: dict, reference: dict, mapping: dict[int, int]) -> bool | None:
    """Whether every mapped bond has the same order and every mapped atom the
    same formal charge; None when either side has no bond orders."""
    if target.get("bond_orders") is None or reference.get("bond_orders") is None:
        return None
    target_orders = {tuple(entry["atoms"]): entry["order"]
                     for entry in target["bond_orders"]}
    ref_orders = {tuple(entry["atoms"]): entry["order"]
                  for entry in reference["bond_orders"]}
    for pair, order in target_orders.items():
        if any(atom not in mapping for atom in pair):
            continue
        if ref_orders.get(tuple(sorted(mapping[atom] for atom in pair))) != order:
            return False
    for target_atom, ref_atom in mapping.items():
        if (target["atoms"][target_atom]["formal_charge"]
                != reference["atoms"][ref_atom]["formal_charge"]):
            return False
    return True


def _parity(order: list[int], target_order: list[int]) -> int:
    """The sign of the permutation from `order` to `target_order` (both hold
    the same atoms): +1 for an even permutation, -1 for an odd one."""
    position = {atom: index for index, atom in enumerate(order)}
    permutation = [position[atom] for atom in target_order]
    inversions = sum(1 for i in range(len(permutation))
                     for j in range(i + 1, len(permutation))
                     if permutation[i] > permutation[j])
    return -1 if inversions % 2 else 1


def _stereo_same(target: dict, reference: dict,
                 mapping: dict[int, int]) -> tuple[bool, list[str]]:
    """Whether every mapped stereocentre keeps its 3D handedness through the
    map. A near-planar or unknown centre counts as equal and warns; a centre
    on one side with no partner is a change."""
    warnings: list[str] = []
    target_centres = {entry["atom"]: entry for entry in (target["stereocentres"] or [])}
    ref_centres = {entry["atom"]: entry for entry in (reference["stereocentres"] or [])}
    target_elements = {atom["index"]: atom["element"] for atom in target["atoms"]}
    ref_elements = {atom["index"]: atom["element"] for atom in reference["atoms"]}
    for target_atom, centre in sorted(target_centres.items()):
        if target_atom not in mapping:
            continue
        ref_atom = mapping[target_atom]
        partner = ref_centres.get(ref_atom)
        if partner is None:
            return False, warnings
        left, right = centre.get("handedness"), partner.get("handedness")
        if left is None or right is None:
            warnings.append(f"atom {target_atom} has a near-planar or unknown centre: "
                            "the handedness is not compared")
            continue
        neighbours = centre.get("neighbours") or []
        if len(neighbours) != 4 or len(partner.get("neighbours") or []) != 4:
            warnings.append(f"atom {target_atom} has no four neighbours: "
                            "the handedness is not compared")
            continue
        index_order = sorted(neighbours)
        target_order = sorted(neighbours,
                              key=lambda atom: (target_elements[atom],
                                                mapping.get(atom, 10 ** 9)))
        ref_index_order = sorted(partner["neighbours"])
        reference_order = sorted(partner["neighbours"],
                                 key=lambda atom: (ref_elements[atom], atom))
        left_sign = left * _parity(index_order, target_order)
        right_sign = right * _parity(ref_index_order, reference_order)
        if left_sign != right_sign:
            return False, warnings
    for ref_atom in ref_centres:
        if ref_atom not in mapping.values():
            return False, warnings
    return True, warnings


def read_verdict(target: dict, reference: dict, mapping: dict) -> tuple[dict | None, list[str], str | None]:
    """The one verdict on how the target relates to the reference, by the
    spec's fixed order. Returns the verdict, the warnings the comparison
    raised, and a why when the verdict itself cannot be decided."""
    atom_map = {target_atom: ref_atom for target_atom, ref_atom in mapping["map"]}
    if (mapping["unmapped_target"] or mapping["unmapped_ref"]
            or mapping["timed_out"]):
        return ({"name": "partial map",
                 "reason": "the heavy-atom map is incomplete"},
                [], None)
    diff = read_diff(target, reference, mapping)
    same_connectivity = (not diff["bonds"]["formed"] and not diff["bonds"]["broken"]
                         and _elements_same(target, reference, atom_map))
    same_h = not diff["hydrogens"]["per_heavy"]
    same_charge = target["charge"] == reference["charge"]
    same_orders = _orders_same(target, reference, atom_map)
    same_stereo, warnings = _stereo_same(target, reference, atom_map)
    total_h = {side: sum(1 for atom in doc["atoms"] if atom["element"] == "H")
               for side, doc in (("target", target), ("reference", reference))}
    charge_delta = target["charge"] - reference["charge"]
    h_delta = total_h["target"] - total_h["reference"]

    if same_connectivity and same_h and same_charge:
        if same_orders is None:
            return None, warnings, ("the bond orders were not perceived on one side, "
                                    "so same species, stereo and resonance cannot be "
                                    "decided")
        if same_orders and same_stereo:
            return ({"name": "same species",
                     "reason": "same connectivity, hydrogens, charge, bond orders and "
                               "handedness"}, warnings, None)
        if same_orders and not same_stereo:
            return ({"name": "stereo change",
                     "reason": "the connectivity is kept and a mapped centre's 3D "
                               "handedness changed"}, warnings, None)
    if (same_connectivity and abs(charge_delta) == 1 and h_delta == charge_delta):
        return ({"name": "protomer",
                 "reason": f"charge {charge_delta:+d} and {h_delta:+d} H from the "
                           "reference"}, warnings, None)
    if same_connectivity and same_charge and h_delta == 0 and not same_h:
        return ({"name": "tautomer",
                 "reason": "the same heavy connectivity and charge, with H moved "
                           "between heavy atoms"}, warnings, None)
    if same_connectivity and same_h and same_charge and same_orders is False:
        return ({"name": "resonance form",
                 "reason": "same connectivity, hydrogens and charge, with different "
                           "bond orders or formal charges: not a new species"},
                warnings, None)
    return ({"name": "constitution change",
             "reason": "a complete map but a different heavy connectivity, hydrogen "
                       "count or charge"}, warnings, None)
