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
