"""Pot Target search (`chemchi pot target`).

Stores the pot's Target in its manifest (a Motif or an exact SMILES species),
searches every verified species of a loaded `PotGraph`, and ranks Target
species by minimax route height from the pot's default start.
"""
from __future__ import annotations

from pathlib import Path

from ..build import BuildError
from . import pot_species as exspecies
from . import pot_manifest as pmanifest
from . import pot_route as proute
from .pot_graph import LayerKey, PotGraph, SpeciesNode
from .pot_manifest import POT_SCHEMA, PotError, Target


def _parse_query(motif: str | None, smiles: str | None,
                 mult: int | None) -> tuple[Target, dict]:
    """Validate an incoming `--motif` or `--smiles` query before storing it."""
    from ..build import structure

    if motif is not None:
        try:
            resolved = structure.resolve_motif(motif)
        except structure.MotifError as exc:
            raise PotError(str(exc)) from None
        return Target(kind="motif", value=motif.strip()), {
            "motif": resolved,
            "doc": {
                "kind": "motif",
                "value": motif.strip(),
                "smarts": resolved.smarts,
                "catalogue_name": resolved.catalogue_name,
            },
        }
    assert smiles is not None
    try:
        elements, bonds, charge, resolved_mult, canonical = (
            structure.smiles_species(smiles, mult=mult))
    except BuildError as exc:
        raise PotError(str(exc)) from None
    sp = exspecies.species_of(elements, bonds)
    assert sp is not None
    sp_id = exspecies.species_id(sp, charge, resolved_mult)
    # A one-molecule Target is also found as a fragment of a larger species
    # (a bimolecular layer, or a product beside its byproduct); a Target that
    # names several molecules is matched as the whole species only.
    molecule_key = (exspecies.canonical_molecule_key(*sp.molecules[0])
                    if len(sp.molecules) == 1 else None)
    return Target(kind="smiles", value=smiles.strip(), mult=resolved_mult), {
        "species_id": sp_id,
        "molecule_key": molecule_key,
        "charge": charge,
        "mult": resolved_mult,
        "canonical_smiles": canonical,
        "flat_smiles": structure.non_isomeric_smiles(canonical),
        "doc": {
            "kind": "smiles",
            "value": smiles.strip(),
            "mult": resolved_mult,
            "species_id": sp_id,
            "canonical_smiles": canonical,
        },
    }


def _route_has_steps(route: dict) -> bool:
    """Whether a route crosses at least one reaction step or prep step: a
    0-step match on a step's own starting species is not a reached Target."""
    if route.get("prep_steps"):
        return True
    return any(seg.get("steps") for seg in route.get("segments") or [])


def _seg_species_count(
    seg: dict,
    field: str,
    match_counts: dict[tuple[LayerKey, str], int],
) -> int:
    sp_id = seg.get(field)
    layer_doc = seg.get("layer")
    if not sp_id or not isinstance(layer_doc, dict):
        return 0
    return match_counts.get((LayerKey.of(layer_doc), str(sp_id)), 0)


def _route_origin_count(route: dict,
                        match_counts: dict[tuple[LayerKey, str], int]) -> int:
    """Net copies of the Target already supplied along the route before the
    final reaction: starts from `segs[0]`'s start, adds copies introduced by
    `add_partner`, and subtracts copies removed by `drop_fragment`."""
    segs = route.get("segments") or []
    if not segs:
        return 0
    invested = _seg_species_count(segs[0], "start_species_id", match_counts)
    for idx, prep in enumerate(route.get("prep_steps") or []):
        if idx + 1 >= len(segs):
            break
        kind = prep.get("kind")
        before = _seg_species_count(segs[idx], "end_species_id", match_counts)
        after = _seg_species_count(segs[idx + 1], "start_species_id", match_counts)
        if kind == "add_partner":
            invested += max(0, after - before)
        elif kind == "drop_fragment":
            invested = max(0, invested - max(0, before - after))
    return invested


def _route_summary(
    graph: PotGraph,
    lkey: LayerKey,
    sp_id: str,
    match_count: int,
    match_counts: dict[tuple[LayerKey, str], int],
) -> tuple[bool, float | None, bool, list[str], bool]:
    """Reachability, minimax route height, prep flags and regeneration status
    for one Target species."""
    routes = [r for r in proute.route_to_species(graph, lkey, sp_id)
              if _route_has_steps(r)]
    if not routes:
        return False, None, False, [], False
    best = routes[0]
    via_prep = bool(best["via_prep"])
    prep_kinds = [str(p["kind"]) for p in best["prep_steps"]]
    if not via_prep:
        height = best["headline_kj"]
    else:
        segs = best["segments"]
        height = segs[-1]["max_height_kj"] if segs else None
    origin_count = _route_origin_count(best, match_counts)
    regenerated = origin_count > 0 and match_count <= origin_count
    return True, height, via_prep, prep_kinds, regenerated


def _target_row(
    node: SpeciesNode,
    layer_dict: dict,
    match_info: dict,
    route_info: tuple[bool, float | None, bool, list[str], bool],
) -> dict:
    connected, route_height_kj, via_prep, prep_kinds, regenerated = route_info
    matches = match_info["matches"]
    return {
        "species_id": node.id,
        "smiles": node.smiles,
        "formula": node.formula,
        "charge": node.charge,
        "mult": node.mult,
        "layer": layer_dict,
        "folders": list(node.folders),
        "energy_eh": node.energy_eh,
        "geometry": node.geometry,
        "fragment_match": bool(match_info["fragment_match"]),
        "fragment": match_info["fragment"],
        "fragment_formula": match_info["fragment_formula"],
        "first_match": matches[0] if matches else None,
        "matches": matches,
        "match_count": match_info["count"],
        "connected": connected,
        "regenerated": regenerated,
        "route_height_kj": route_height_kj,
        "via_prep": via_prep,
        "prep_kinds": prep_kinds,
    }


def _fragment_charge_agrees(node: SpeciesNode, compiled: dict) -> bool:
    """Whether a connectivity match carries the Target's charge: when any
    fragment has perceived SMILES, require the Target's non-isomeric canonical
    SMILES to appear there (ignoring E/Z and R/S stereochemistry so 3D
    conformers match plain SMILES Targets, while still checking formal charge
    and radical state); only fall back to whole-species net charge when no
    fragment has perceived SMILES."""
    from ..build import structure

    perceived = {
        structure.non_isomeric_smiles(smi)
        for frag in node.fragments
        if (smi := frag.get("smiles"))
    }
    if perceived:
        return compiled["flat_smiles"] in perceived
    return node.charge == compiled["charge"]


def _smiles_fragment_match(graph: PotGraph, node: SpeciesNode,
                           compiled: dict) -> dict | None:
    """The fragment of a multi-molecule species that is a one-molecule SMILES
    Target, by the same connectivity key a species id is built from, or None.
    Its matches are the fragment's 1-based atom indices, as a Motif's are."""
    from . import selection
    from .geometry import bonds

    key = compiled.get("molecule_key")
    if key is None:
        return None
    if node.mult is not None and node.mult < compiled["mult"]:
        return None
    atoms = graph.atoms(node.geometry)
    if not atoms:
        return None
    elements = [atom[0] for atom in atoms]
    pairs = bonds(atoms)
    components = exspecies.component_atoms(elements, pairs)
    if len(components) == 1 and node.mult is not None and node.mult != compiled["mult"]:
        return None
    labels = sorted(key[0])
    hits = [component for component in components
            if sorted(elements[atom] for atom in component) == labels
            and exspecies.canonical_molecule_key(
                *exspecies.component_molecule(elements, pairs, component)) == key]
    if not hits or not _fragment_charge_agrees(node, compiled):
        return None
    first = hits[0]
    return {
        "fragment_match": len(components) > 1,
        "fragment": compiled["canonical_smiles"],
        "fragment_formula": selection.formula(atoms, first),
        "matches": [[atom + 1 for atom in hit] for hit in hits],
        "count": len(hits),
    }


def _motif_match(graph: PotGraph, node: SpeciesNode,
                 motif: object) -> tuple[str, dict | None]:
    """`(outcome, match)` of one species against a Motif: outcome `no` (a
    SMILES that cannot hold it, or no hit), `not_searched` (perception
    failed) or `yes` with its match."""
    from ..build import structure

    if node.geometry and node.smiles and not structure.smiles_matches_motif(
            node.smiles, motif):  # type: ignore[arg-type]
        return "no", None
    hit = structure.match_motif(graph.atoms(node.geometry), node.charge,
                                motif)  # type: ignore[arg-type]
    if hit.status == structure.MOTIF_NOT_SEARCHED:
        return "not_searched", None
    if hit.status != structure.MOTIF_YES:
        return "no", None
    return "yes", {
        "fragment_match": len(node.fragments) > 1,
        "fragment": hit.fragment,
        "fragment_formula": hit.fragment_formula,
        "matches": [list(m) for m in hit.matches],
        "count": hit.count,
    }


def _smiles_match(graph: PotGraph, node: SpeciesNode, compiled: dict) -> dict | None:
    if node.id == compiled["species_id"]:
        return {
            "fragment_match": False,
            "fragment": None,
            "fragment_formula": None,
            "matches": [],
            "count": 1,
        }
    return _smiles_fragment_match(graph, node, compiled)


def _search_species(graph: PotGraph, target: Target,
                    compiled: dict) -> tuple[list[dict], int, list[str]]:
    """Search every verified species node of every layer for `target`."""
    matched: list[tuple[LayerKey, SpeciesNode, dict]] = []
    match_counts: dict[tuple[LayerKey, str], int] = {}
    searched = 0
    not_searched_species: list[str] = []
    for lkey, layer in graph.layers.items():
        for sp_id, node in layer.nodes.items():
            if target.kind == "motif":
                outcome, match_info = _motif_match(graph, node, compiled["motif"])
                if outcome == "not_searched":
                    not_searched_species.append(sp_id)
                    continue
            else:
                match_info = _smiles_match(graph, node, compiled)
            searched += 1
            if match_info is None:
                continue
            matched.append((lkey, node, match_info))
            match_counts[(lkey, sp_id)] = int(match_info["count"])
    rows = [
        _target_row(
            node,
            lkey.as_dict(),
            match_info,
            _route_summary(graph, lkey, node.id, int(match_info["count"]), match_counts),
        )
        for lkey, node, match_info in matched
    ]
    rows.sort(key=lambda r: (
        not r["connected"],
        r["regenerated"],
        r["route_height_kj"] is None,
        r["route_height_kj"] or 0.0,
        r["via_prep"],
        len(r["prep_kinds"]),
        r["energy_eh"] is None,
        r["energy_eh"] or 0.0,
        r["species_id"],
    ))
    not_searched_species.sort()
    return rows, searched, not_searched_species


def store_pot_target(pot_dir: Path | str, *, motif: str | None = None,
                     smiles: str | None = None, mult: int | None = None) -> Target:
    """Validate a `--motif` or `--smiles` query and store it as the pot's
    Target, replacing any stored one."""
    target, _compiled = _parse_query(motif, smiles, mult)
    pmanifest.set_pot_target(pot_dir, target)
    return target


def _compiled_target(target: Target) -> dict:
    if target.kind == "motif":
        return _parse_query(target.value, None, None)[1]
    return _parse_query(None, target.value, target.mult)[1]


def query_pot_target(graph: PotGraph) -> dict:
    """Evaluate the pot's stored Target across every verified species of its
    steps."""
    target = graph.manifest.target
    if target is None:
        raise PotError(
            "no Target is set in pot.json; pass --motif or --smiles")
    compiled = _compiled_target(target)
    graph.require_one_level_per_composition()
    rows, searched, not_searched = _search_species(graph, target, compiled)
    return {
        "schema": POT_SCHEMA,
        "name": graph.name,
        "folder": str(graph.pot_dir),
        "target": compiled["doc"],
        "target_species": rows,
        "searched": searched,
        "not_searched": len(not_searched),
        "not_searched_species": not_searched,
        "member_count": sum(1 for m in graph.members if m.kind == "step"),
    }


def _unreached(base: dict, match_count: int) -> dict:
    return {
        **base,
        "reached": False,
        "best_height_kj": None,
        "best_species_id": None,
        "via_prep": False,
        "prep_kinds": [],
        "match_count": match_count,
        "reachable_count": 0,
    }


def target_status_summary(graph: PotGraph) -> dict | None:
    """Compact Target reachability summary for `pot status` and `pot
    frontier`, or None when the pot stores no Target."""
    if graph.manifest.target is None:
        return None
    base: dict = dict(graph.manifest.target.as_dict())
    try:
        found = query_pot_target(graph)
    except PotError:
        return _unreached(base, 0)
    rows = found["target_species"]
    reachable = [r for r in rows if r["connected"] and not r["regenerated"]]
    if not reachable:
        return _unreached(base, len(rows))
    best = reachable[0]
    return {
        **base,
        "reached": True,
        "best_height_kj": best["route_height_kj"],
        "best_species_id": best["species_id"],
        "via_prep": best["via_prep"],
        "prep_kinds": best["prep_kinds"],
        "match_count": len(rows),
        "reachable_count": len(reachable),
    }
