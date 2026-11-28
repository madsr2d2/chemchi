"""Campaign Target search (`chemchi campaign target`).

Stores or reads the campaign's Target in `campaign.toml` (a Motif or an exact
SMILES species), searches every verified species across explore members, and
ranks Target species by minimax route height from the campaign's default start.
"""
from __future__ import annotations

from pathlib import Path

from ..build import BuildError
from . import campaign_manifest as cmanifest
from . import campaign_route as croute
from . import explore_species as exspecies
from .campaign_manifest import CAMPAIGN_SCHEMA, CampaignError, Target
from .geometry import read_xyz


def _parse_query(motif: str | None, smiles: str | None,
                 mult: int | None) -> tuple[Target, dict]:
    """Validate an incoming `--motif` or `--smiles` query before storing it."""
    from ..build import structure

    if motif is not None:
        try:
            resolved = structure.resolve_motif(motif)
        except structure.MotifError as exc:
            raise CampaignError(str(exc)) from None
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
        raise CampaignError(str(exc)) from None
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
        "doc": {
            "kind": "smiles",
            "value": smiles.strip(),
            "mult": resolved_mult,
            "species_id": sp_id,
            "canonical_smiles": canonical,
        },
    }


def _route_summary(layers: dict[tuple, dict], transitions: list[dict],
                   lkey: tuple, sp_id: str) -> tuple[bool, float | None, bool, list[str]]:
    """Reachability and minimax route height for one Target species."""
    routes = croute.route_to_species(layers, transitions, lkey, sp_id)
    if not routes:
        return False, None, False, []
    best = routes[0]
    via_prep = bool(best["via_prep"])
    prep_kinds = [str(p["kind"]) for p in best["prep_steps"]]
    if not via_prep:
        height = best["headline_kj"]
    else:
        segs = best["segments"]
        height = segs[-1]["max_height_kj"] if segs else None
    return True, height, via_prep, prep_kinds


def _target_row(node: dict, layer_dict: dict, match_info: dict,
                route_info: tuple[bool, float | None, bool, list[str]]) -> dict:
    connected, route_height_kj, via_prep, prep_kinds = route_info
    matches = match_info["matches"]
    return {
        "species_id": node["id"],
        "smiles": node["smiles"],
        "formula": node["formula"],
        "charge": node["charge"],
        "mult": node["mult"],
        "layer": layer_dict,
        "folders": list(node["folders"]),
        "energy_eh": node["energy_eh"],
        "geometry": node["geometry"],
        "fragment": match_info["fragment"],
        "fragment_formula": match_info["fragment_formula"],
        "first_match": matches[0] if matches else None,
        "matches": matches,
        "match_count": match_info["count"],
        "connected": connected,
        "route_height_kj": route_height_kj,
        "via_prep": via_prep,
        "prep_kinds": prep_kinds,
    }


def _read_species_atoms(camp: Path, rel_geom: str | None) -> list:
    if not rel_geom:
        return []
    try:
        return read_xyz(camp / rel_geom) or []
    except (OSError, ValueError):
        return []


def _fragment_charge_agrees(node: dict, compiled: dict) -> bool:
    """Whether a connectivity match carries the Target's charge: the
    fragment's perceived SMILES equal to the Target's settles it; without
    one, the species must carry the Target's net charge."""
    perceived = {frag.get("smiles") for frag in node.get("fragments") or ()}
    if compiled["canonical_smiles"] in perceived:
        return True
    return node.get("charge") == compiled["charge"]


def _smiles_fragment_match(camp: Path, node: dict, compiled: dict) -> dict | None:
    """The fragment of a multi-molecule species that is a one-molecule SMILES
    Target, by the same connectivity key a species id is built from, or None.
    Its matches are the fragment's 1-based atom indices, as a Motif's are."""
    from . import selection
    from .geometry import bonds

    key = compiled.get("molecule_key")
    if key is None or node.get("mult") != compiled["mult"]:
        return None
    atoms = _read_species_atoms(camp, node.get("geometry"))
    if not atoms:
        return None
    elements = [atom[0] for atom in atoms]
    pairs = bonds(atoms)
    labels = sorted(key[0])
    hits = [component for component in exspecies.component_atoms(elements, pairs)
            if sorted(elements[atom] for atom in component) == labels
            and exspecies.canonical_molecule_key(
                *exspecies.component_molecule(elements, pairs, component)) == key]
    if not hits or not _fragment_charge_agrees(node, compiled):
        return None
    first = hits[0]
    return {
        "fragment": compiled["canonical_smiles"],
        "fragment_formula": selection.formula(atoms, first),
        "matches": [[atom + 1 for atom in hit] for hit in hits],
        "count": len(hits),
    }


def _search_species(camp: Path, layers: dict[tuple, dict],
                    transitions: list[dict], target: Target,
                    compiled: dict) -> tuple[list[dict], int, list[str]]:
    """Search every verified species node across `layers` for `target`."""
    from ..build import structure

    rows: list[dict] = []
    searched = 0
    not_searched_species: list[str] = []
    for lkey, lgraph in layers.items():
        layer_dict = lgraph["layer"]
        for sp_id, node in lgraph["nodes"].items():
            if target.kind == "motif":
                geom = node.get("geometry")
                smi = node.get("smiles")
                if geom and smi and not structure.smiles_matches_motif(smi, compiled["motif"]):
                    searched += 1
                    continue
                atoms = _read_species_atoms(camp, geom)
                hit = structure.match_motif(atoms, node.get("charge"), compiled["motif"])
                if hit.status == structure.MOTIF_NOT_SEARCHED:
                    not_searched_species.append(sp_id)
                    continue
                searched += 1
                if hit.status != structure.MOTIF_YES:
                    continue
                match_info = {
                    "fragment": hit.fragment,
                    "fragment_formula": hit.fragment_formula,
                    "matches": [list(m) for m in hit.matches],
                    "count": hit.count,
                }
            else:
                searched += 1
                if sp_id == compiled["species_id"]:
                    match_info = {
                        "fragment": None,
                        "fragment_formula": None,
                        "matches": [],
                        "count": 1,
                    }
                else:
                    found = _smiles_fragment_match(camp, node, compiled)
                    if found is None:
                        continue
                    match_info = found
            route_info = _route_summary(layers, transitions, lkey, sp_id)
            rows.append(_target_row(node, layer_dict, match_info, route_info))
    rows.sort(key=lambda r: (
        not r["connected"],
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


def query_campaign_target(campaign_dir: Path | str, *,
                          motif: str | None = None,
                          smiles: str | None = None,
                          mult: int | None = None) -> dict:
    """Store (when a query is supplied) and evaluate the campaign's Target
    across all verified species of its explore members."""
    camp = Path(campaign_dir)
    if motif is not None or smiles is not None:
        target, compiled = _parse_query(motif, smiles, mult)
        manifest = cmanifest.set_campaign_target(camp, target)
    else:
        manifest = cmanifest.read_manifest(camp)
        if manifest.target is None:
            raise CampaignError(
                "no Target is set in campaign.toml; pass --motif or --smiles")
        target = manifest.target
        if target.kind == "motif":
            _, compiled = _parse_query(target.value, None, None)
        else:
            _, compiled = _parse_query(None, target.value, target.mult)

    explore_members = [m for m in manifest.members if m.kind == "explore"]
    layers, folder_to_layer = croute.build_layers(camp, manifest.members)
    transitions = (croute.resolve_prep_transitions(
        camp, manifest.prep_edges, layers, folder_to_layer) if layers else [])
    rows, searched, not_searched = _search_species(
        camp, layers, transitions, target, compiled)
    return {
        "schema": CAMPAIGN_SCHEMA,
        "name": manifest.name,
        "folder": str(camp),
        "target": compiled["doc"],
        "target_species": rows,
        "searched": searched,
        "not_searched": len(not_searched),
        "not_searched_species": not_searched,
        "member_count": len(explore_members),
    }


def target_status_summary(campaign_dir: Path | str) -> dict | None:
    """Compact Target reachability summary for `campaign status`, or None
    when no Target is stored in `campaign.toml`."""
    camp = Path(campaign_dir)
    manifest = cmanifest.read_manifest(camp)
    if manifest.target is None:
        return None
    base: dict = dict(manifest.target.as_dict())
    try:
        found = query_campaign_target(camp)
    except CampaignError:
        return {
            **base,
            "reached": False,
            "best_height_kj": None,
            "best_species_id": None,
            "via_prep": False,
            "prep_kinds": [],
            "match_count": 0,
            "reachable_count": 0,
        }
    rows = found["target_species"]
    reachable = [r for r in rows if r["connected"]]
    if not reachable:
        return {
            **base,
            "reached": False,
            "best_height_kj": None,
            "best_species_id": None,
            "via_prep": False,
            "prep_kinds": [],
            "match_count": len(rows),
            "reachable_count": 0,
        }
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
