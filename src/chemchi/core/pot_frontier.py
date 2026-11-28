"""Target-steered frontier view (`chemchi pot frontier`) across all explore
layers of a pot.

Summarizes open, reachable verified intermediates that have not yet been
branched into a child step or preparation edge (matching both whole species
and stripped main fragments when spectator fragments are present), together
with minimax barrier height, relative thermodynamic stability (`ΔE_kj`),
spectator flags, compact `describe` activation hints, Target proximity, and
the quality flags (`irc_not_converged`, `irc_short`, `ts_relaxed`) of the TSs
on the row's best route.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import campaign_manifest as cmanifest
from . import campaign_route as croute
from . import campaign_target as ctarget
from .campaign_manifest import CAMPAIGN_SCHEMA, CampaignError, Conditions, Target
from .geometry import read_xyz
from .units import EH_TO_KJ_PER_MOL

SORT_CHOICES = ("barrier", "target")


@dataclass(frozen=True)
class _FrontierContext:
    pot_dir: Path
    conditions: Conditions | None
    spectator_smiles: dict[str, str]
    branched_ids: set[str]
    branched_frags: set[str]
    target: Target | None
    resolved_motif: object | None


def _spectator_map(conditions: Conditions | None,
                   layers: dict[tuple, dict]) -> dict[str, str]:
    """Map canonical SMILES -> display label for spectator species from
    `[conditions].reagents`, `[conditions].solvent`, and layer solvents."""
    from ..build import frontier as bfrontier

    spectators: dict[str, str] = {}
    if conditions is not None:
        solv_smi = bfrontier.solvent_smiles(conditions.solvent)
        if solv_smi is not None and conditions.solvent:
            spectators[solv_smi] = conditions.solvent
        for reagent in conditions.reagents:
            if reagent.smiles:
                can = bfrontier.canonical_smiles(reagent.smiles)
                if can is not None:
                    spectators[can] = reagent.name
    for lgraph in layers.values():
        solv = lgraph["layer"].get("solvent")
        solv_smi = bfrontier.solvent_smiles(solv)
        if solv_smi is not None and solv_smi not in spectators:
            spectators[solv_smi] = str(solv)
    return spectators


def _node_fragment_smiles(node: dict) -> list[tuple[str, str | None]]:
    """Return `[(formula, canonical_smiles_or_none), ...]` for `node`."""
    from ..build import frontier as bfrontier

    frags = node.get("fragments") or []
    result: list[tuple[str, str | None]] = []
    for frag in frags:
        f_formula = str(frag.get("formula") or "")
        f_smi = bfrontier.canonical_smiles(frag.get("smiles"))
        result.append((f_formula, f_smi))
    if not result and node.get("smiles"):
        can = bfrontier.canonical_smiles(node.get("smiles"))
        result.append((str(node.get("formula") or ""), can))
    return result


def _main_fragment_smiles(node: dict,
                          spectator_smiles: dict[str, str]) -> tuple[str, ...]:
    """Sorted canonical SMILES of non-spectator fragments of `node`."""
    kept = [
        smi for _formula, smi in _node_fragment_smiles(node)
        if smi is not None and smi not in spectator_smiles
    ]
    return tuple(sorted(kept))


def _folder_start_frags(layers: dict[tuple, dict],
                        spectator_smiles: dict[str, str]) -> set[str]:
    frags: set[str] = set()
    for lgraph in layers.values():
        for fstart in (lgraph.get("folder_starts") or {}).values():
            sp_id = fstart.get("species_id")
            node = lgraph["nodes"].get(sp_id) if sp_id else None
            if node is None:
                continue
            main = _main_fragment_smiles(node, spectator_smiles)
            if len(main) == 1:
                frags.add(main[0])
    return frags


def _collect_branched(
    layers: dict[tuple, dict],
    transitions: list[dict],
    spectator_smiles: dict[str, str],
) -> tuple[set[str], set[str]]:
    """Collect `(branched_species_ids, branched_main_fragment_smiles)` across
    all prep-edge parents and child explore-folder starts."""
    branched_ids: set[str] = set()
    branched_frags = _folder_start_frags(layers, spectator_smiles)

    for tr in transitions:
        p_id = tr.get("parent_species_id")
        if not p_id:
            continue
        branched_ids.add(str(p_id))
        p_layer = tr.get("parent_layer")
        p_node = layers[p_layer]["nodes"].get(p_id) if p_layer in layers else None
        if p_node is not None:
            branched_frags.update(_main_fragment_smiles(p_node, spectator_smiles))
    return branched_ids, branched_frags


def _is_branched(
    sp_id: str,
    node: dict,
    lgraph: dict,
    ctx: _FrontierContext,
) -> tuple[bool, str | None]:
    if sp_id in ctx.branched_ids:
        return True, "prep edge"
    # Check if stripping spectator fragments matches a branched main fragment
    # (only when the node actually has spectator fragments or multiple fragments,
    # or when another layer started directly from this species).
    frags = _node_fragment_smiles(node)
    spectator_present = any(
        smi is not None and smi in ctx.spectator_smiles for _f, smi in frags
    )
    if spectator_present:
        main = _main_fragment_smiles(node, ctx.spectator_smiles)
        if main and all(smi in ctx.branched_frags for smi in main):
            # Avoid self-matching a single-layer start's own fragment if not branched.
            start_node = lgraph["nodes"].get(lgraph["start_species_id"])
            start_main = (_main_fragment_smiles(start_node, ctx.spectator_smiles)
                          if start_node is not None else ())
            if main != start_main:
                return True, "stripped fragment branched"
    return False, None


def _spectator_labels(node: dict, spectator_smiles: dict[str, str]) -> list[str]:
    labels: list[str] = []
    seen: set[str] = set()
    for f_formula, smi in _node_fragment_smiles(node):
        if smi is not None and smi in spectator_smiles:
            tag = f_formula or spectator_smiles[smi]
            if tag not in seen:
                seen.add(tag)
                labels.append(tag)
    return labels


def _read_atoms(pot_dir: Path, rel_geom: str | None) -> list:
    if not rel_geom:
        return []
    try:
        return read_xyz(pot_dir / rel_geom) or []
    except (OSError, ValueError):
        return []


def _target_proximity(
    node: dict,
    atoms: list,
    ctx: _FrontierContext,
) -> dict[str, object] | None:
    from ..build import frontier as bfrontier

    if ctx.target is None:
        return None
    if ctx.target.kind == "smiles":
        return bfrontier.smiles_target_proximity(
            node.get("smiles"), node.get("charge"), ctx.target.value)
    if ctx.resolved_motif is not None:
        return bfrontier.motif_target_proximity(
            atoms, node.get("charge"), ctx.resolved_motif)  # type: ignore[arg-type]
    return None


def _route_step_flags(route: dict) -> list[dict]:
    """The quality flags of every TS on a route, each naming its scan, so a
    row reached only through an unconverged or barely-moving IRC says so."""
    return [{**flag, "scan": step.get("scan"), "folder": step.get("folder")}
            for step in route.get("steps") or ()
            for flag in step.get("quality") or ()]


def _build_row(
    sp_id: str,
    node: dict,
    lgraph: dict,
    ctx: _FrontierContext,
) -> dict[str, object]:
    from ..build import frontier as bfrontier

    is_start = sp_id == lgraph["start_species_id"]
    quality: list[dict] = []
    if is_start:
        reachable = True
        height_kj: float | None = 0.0
    else:
        routes = croute.find_layer_routes(
            lgraph,
            (lgraph["start_ref"], lgraph["start_species_id"], lgraph["start_energy_eh"]),
            sp_id,
            max_routes=1,
        )
        reachable = bool(routes)
        height_kj = (round(float(routes[0]["max_height_kj"]), 1)
                     if routes and routes[0]["max_height_kj"] is not None else None)
        if routes:
            quality = _route_step_flags(routes[0])

    start_e = lgraph["start_energy_eh"]
    node_e = node.get("energy_eh")
    delta_e_kj = (round((float(node_e) - float(start_e)) * EH_TO_KJ_PER_MOL, 1)
                  if start_e is not None and node_e is not None else None)

    branched, branched_reason = _is_branched(sp_id, node, lgraph, ctx)
    if is_start:
        status = "start"
    elif not reachable:
        status = "unreached"
    elif branched:
        status = "branched"
    else:
        status = "open"

    atoms = _read_atoms(ctx.pot_dir, node.get("geometry"))
    medium = ctx.conditions.medium if ctx.conditions is not None else None
    hints = bfrontier.describe_hints(atoms, node.get("charge"), medium=medium)
    spectators = _spectator_labels(node, ctx.spectator_smiles)
    proximity = _target_proximity(node, atoms, ctx)

    return {
        "species_id": sp_id,
        "status": status,
        "is_start": is_start,
        "reachable": reachable,
        "branched": branched,
        "branched_reason": branched_reason,
        "height_kj": height_kj,
        "delta_e_kj": delta_e_kj,
        "energy_eh": node_e,
        "formula": node["formula"],
        "charge": node["charge"],
        "mult": node["mult"],
        "smiles": node["smiles"],
        "fragments": [
            {
                "formula": frag.get("formula"),
                "smiles": frag.get("smiles"),
                "atom_count": frag.get("atom_count"),
            }
            for frag in (node.get("fragments") or [])
        ],
        "spectators": spectators,
        "hints": hints,
        "target_proximity": proximity,
        "quality": quality,
        "layer": lgraph["layer"],
        "folders": list(node["folders"]),
        "geometry": node["geometry"],
    }


def _sort_key(row: dict[str, object], sort_by: str) -> tuple:
    h = row["height_kj"]
    de = row["delta_e_kj"]
    h_val = float(h) if isinstance(h, (int, float)) else 0.0
    de_val = float(de) if isinstance(de, (int, float)) else 0.0
    if sort_by == "target":
        prox = row.get("target_proximity")
        score = (float(prox["score"])
                 if isinstance(prox, dict) and isinstance(prox.get("score"), (int, float))
                 else -1.0)
        return (
            row["status"] != "open",
            -score,
            h is None,
            h_val,
            de is None,
            de_val,
            str(row["species_id"]),
        )
    return (
        row["status"] != "open",
        h is None,
        h_val,
        de is None,
        de_val,
        str(row["species_id"]),
    )


def pot_frontier(
    pot_dir: Path | str,
    *,
    show_all: bool = False,
    ceiling: float | None = None,
    top: int | None = None,
    sort: str = "barrier",
) -> dict[str, object]:
    """Compute the frontier of open, reachable intermediates across all explore
    layers of `pot_dir`."""
    from ..build import structure

    if sort not in SORT_CHOICES:
        raise CampaignError(
            f"unknown --sort {sort!r} (expected one of {', '.join(SORT_CHOICES)})")
    if top is not None and top < 1:
        raise CampaignError(f"--top must be at least 1, got {top}")

    pot = Path(pot_dir)
    manifest = cmanifest.read_manifest(pot)
    layers, folder_to_layer = croute.build_layers(pot, manifest.members)
    transitions = (croute.resolve_prep_transitions(
        pot, manifest.prep_edges, layers, folder_to_layer) if layers else [])

    spectators = _spectator_map(manifest.conditions, layers)
    branched_ids, branched_frags = _collect_branched(layers, transitions, spectators)
    target_summary = ctarget.target_status_summary(pot)

    resolved_motif: object | None = None
    if manifest.target is not None and manifest.target.kind == "motif":
        try:
            resolved_motif = structure.resolve_motif(manifest.target.value)
        except structure.MotifError:
            resolved_motif = None

    ctx = _FrontierContext(
        pot_dir=pot,
        conditions=manifest.conditions,
        spectator_smiles=spectators,
        branched_ids=branched_ids,
        branched_frags=branched_frags,
        target=manifest.target,
        resolved_motif=resolved_motif,
    )

    all_rows: list[dict[str, object]] = []
    for lgraph in layers.values():
        for sp_id, node in lgraph["nodes"].items():
            all_rows.append(_build_row(sp_id, node, lgraph, ctx))

    open_count = sum(1 for r in all_rows if r["status"] == "open")
    branched_count = sum(1 for r in all_rows if r["status"] == "branched")
    unreached_count = sum(1 for r in all_rows if r["status"] == "unreached")

    filtered = [r for r in all_rows if show_all or r["status"] == "open"]
    if ceiling is not None:
        filtered = [
            r for r in filtered
            if r["height_kj"] is None or float(r["height_kj"]) <= ceiling  # type: ignore[arg-type]
        ]
    filtered.sort(key=lambda r: _sort_key(r, sort))
    total_shown = len(filtered)
    if top is not None:
        filtered = filtered[:top]

    return {
        "schema": CAMPAIGN_SCHEMA,
        "name": manifest.name,
        "folder": str(pot),
        "sort": sort,
        "show_all": show_all,
        "ceiling": ceiling,
        "target": target_summary,
        "counts": {
            "open": open_count,
            "branched": branched_count,
            "unreached": unreached_count,
            "shown": len(filtered),
            "matched": total_shown,
        },
        "frontier": filtered,
    }
