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

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from . import pot_route as proute
from . import pot_target as ptarget
from .pot_graph import LayerKey, PotGraph, PotLayer, SpeciesNode
from .pot_manifest import POT_SCHEMA, Conditions, PotError, Target
from .units import EH_TO_KJ_PER_MOL

SORT_CHOICES = ("barrier", "target")


@dataclass(frozen=True)
class _FrontierContext:
    graph: PotGraph
    conditions: Conditions | None
    spectator_smiles: dict[str, str]
    branched_ids: set[str]
    branched_frags: set[str]
    target: Target | None
    resolved_motif: object | None


def _spectator_map(conditions: Conditions | None,
                   layers: Mapping[LayerKey, PotLayer]) -> dict[str, str]:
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
    for layer in layers.values():
        solv = layer.key.solvent
        solv_smi = bfrontier.solvent_smiles(solv)
        if solv_smi is not None and solv_smi not in spectators:
            spectators[solv_smi] = str(solv)
    return spectators


def _node_fragment_smiles(node: SpeciesNode) -> list[tuple[str, str | None]]:
    """Return `[(formula, canonical_smiles_or_none), ...]` for `node`."""
    from ..build import frontier as bfrontier

    result: list[tuple[str, str | None]] = []
    for frag in node.fragments:
        f_formula = str(frag.get("formula") or "")
        f_smi = bfrontier.canonical_smiles(frag.get("smiles"))
        result.append((f_formula, f_smi))
    if not result and node.smiles:
        can = bfrontier.canonical_smiles(node.smiles)
        result.append((str(node.formula or ""), can))
    return result


def _main_fragment_smiles(node: SpeciesNode,
                          spectator_smiles: dict[str, str]) -> tuple[str, ...]:
    """Sorted canonical SMILES of non-spectator fragments of `node`."""
    kept = [
        smi for _formula, smi in _node_fragment_smiles(node)
        if smi is not None and smi not in spectator_smiles
    ]
    return tuple(sorted(kept))


def _folder_start_frags(graph: PotGraph,
                        spectator_smiles: dict[str, str]) -> set[str]:
    frags: set[str] = set()
    for layer in graph.layers.values():
        for fstart in layer.folder_starts.values():
            sp_id = fstart.species_id
            node = layer.nodes.get(sp_id) if sp_id else None
            if node is None:
                continue
            main = _main_fragment_smiles(node, spectator_smiles)
            if len(main) == 1:
                frags.add(main[0])
    return frags


def _collect_branched(
    graph: PotGraph,
    spectator_smiles: dict[str, str],
) -> tuple[set[str], set[str]]:
    """Collect `(branched_species_ids, branched_main_fragment_smiles)` across
    all prep-edge parents and child explore-folder starts."""
    branched_ids: set[str] = set()
    branched_frags = _folder_start_frags(graph, spectator_smiles)
    layers = graph.layers
    # A pot with no explore layer has no species a preparation edge could
    # branch, so its edges are not read.
    for tr in (graph.transitions if layers else ()):
        p_id = tr.parent.species_id
        if not p_id:
            continue
        branched_ids.add(str(p_id))
        p_layer = tr.parent_layer
        p_node = (layers[p_layer].nodes.get(p_id)
                  if p_layer is not None and p_layer in layers else None)
        if p_node is not None:
            branched_frags.update(_main_fragment_smiles(p_node, spectator_smiles))
    return branched_ids, branched_frags


def _is_branched(
    sp_id: str,
    node: SpeciesNode,
    layer: PotLayer,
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
            start_node = layer.nodes.get(layer.start_species_id)
            start_main = (_main_fragment_smiles(start_node, ctx.spectator_smiles)
                          if start_node is not None else ())
            if main != start_main:
                return True, "stripped fragment branched"
    return False, None


def _spectator_labels(node: SpeciesNode, spectator_smiles: dict[str, str]) -> list[str]:
    labels: list[str] = []
    seen: set[str] = set()
    for f_formula, smi in _node_fragment_smiles(node):
        if smi is not None and smi in spectator_smiles:
            tag = f_formula or spectator_smiles[smi]
            if tag not in seen:
                seen.add(tag)
                labels.append(tag)
    return labels


def _target_proximity(
    node: SpeciesNode,
    atoms: list,
    ctx: _FrontierContext,
) -> dict[str, object] | None:
    from ..build import frontier as bfrontier

    if ctx.target is None:
        return None
    if ctx.target.kind == "smiles":
        return bfrontier.smiles_target_proximity(
            node.smiles, node.charge, ctx.target.value)
    if ctx.resolved_motif is not None:
        return bfrontier.motif_target_proximity(
            atoms, node.charge, ctx.resolved_motif)  # type: ignore[arg-type]
    return None


def _step_ts_label(step: dict) -> str | None:
    """The pruned `ts-NN` folder name when the step's saddle was pruned, else None."""
    job = step.get("job")
    if isinstance(job, str):
        parts = Path(job).parts
        if len(parts) >= 2 and parts[-1] == "full" and parts[-2].startswith("ts-"):
            return parts[-2]
    return None


def _route_step_flags(route: dict) -> list[dict]:
    """The quality flags of every TS on a route, each naming its scan (and
    pruned `ts-NN` when pruned), so a row reached only through an unconverged
    or barely-moving IRC says so."""
    flags: list[dict] = []
    for step in route.get("steps") or ():
        ts_label = _step_ts_label(step)
        for flag in step.get("quality") or ():
            item = {**flag, "scan": step.get("scan"), "folder": step.get("folder")}
            if ts_label is not None:
                item["ts"] = ts_label
            flags.append(item)
    return flags


def _reach(sp_id: str, layer: PotLayer) -> tuple[bool, float | None, list[dict]]:
    """`(reachable, height_kj, quality)` of a species from its layer's start."""
    if sp_id == layer.start_species_id:
        return True, 0.0, []
    routes = proute.find_layer_routes(layer, layer.start, sp_id, max_routes=1)
    if not routes:
        return False, None, []
    height = routes[0]["max_height_kj"]
    return (True, round(float(height), 1) if height is not None else None,
            _route_step_flags(routes[0]))


def _status(is_start: bool, reachable: bool, branched: bool) -> str:
    if is_start:
        return "start"
    if not reachable:
        return "unreached"
    return "branched" if branched else "open"


def _build_row(
    sp_id: str,
    node: SpeciesNode,
    layer: PotLayer,
    ctx: _FrontierContext,
) -> dict[str, object]:
    from ..build import frontier as bfrontier

    is_start = sp_id == layer.start_species_id
    reachable, height_kj, quality = _reach(sp_id, layer)
    start_e = layer.start_energy_eh
    node_e = node.energy_eh
    delta_e_kj = (round((float(node_e) - float(start_e)) * EH_TO_KJ_PER_MOL, 1)
                  if start_e is not None and node_e is not None else None)
    branched, branched_reason = _is_branched(sp_id, node, layer, ctx)
    atoms = ctx.graph.atoms(node.geometry)
    medium = ctx.conditions.medium if ctx.conditions is not None else None
    return {
        "species_id": sp_id,
        "status": _status(is_start, reachable, branched),
        "is_start": is_start,
        "reachable": reachable,
        "branched": branched,
        "branched_reason": branched_reason,
        "height_kj": height_kj,
        "delta_e_kj": delta_e_kj,
        "energy_eh": node_e,
        "formula": node.formula,
        "charge": node.charge,
        "mult": node.mult,
        "smiles": node.smiles,
        "fragments": [
            {
                "formula": frag.get("formula"),
                "smiles": frag.get("smiles"),
                "atom_count": frag.get("atom_count"),
            }
            for frag in node.fragments
        ],
        "spectators": _spectator_labels(node, ctx.spectator_smiles),
        "hints": bfrontier.describe_hints(atoms, node.charge, medium=medium),
        "target_proximity": _target_proximity(node, atoms, ctx),
        "quality": quality,
        "layer": layer.key.as_dict(),
        "folders": list(node.folders),
        "geometry": node.geometry,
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


def _resolved_motif(target: Target | None) -> object | None:
    from ..build import structure

    if target is None or target.kind != "motif":
        return None
    try:
        return structure.resolve_motif(target.value)
    except structure.MotifError:
        return None


def pot_frontier(
    graph: PotGraph,
    *,
    show_all: bool = False,
    ceiling: float | None = None,
    top: int | None = None,
    sort: str = "barrier",
) -> dict[str, object]:
    """The frontier of open, reachable intermediates across every explore
    layer of the pot."""
    if sort not in SORT_CHOICES:
        raise PotError(
            f"unknown --sort {sort!r} (expected one of {', '.join(SORT_CHOICES)})")
    if top is not None and top < 1:
        raise PotError(f"--top must be at least 1, got {top}")

    graph.require_one_level_per_composition()
    manifest = graph.manifest
    spectators = _spectator_map(manifest.conditions, graph.layers)
    branched_ids, branched_frags = _collect_branched(graph, spectators)
    ctx = _FrontierContext(
        graph=graph,
        conditions=manifest.conditions,
        spectator_smiles=spectators,
        branched_ids=branched_ids,
        branched_frags=branched_frags,
        target=manifest.target,
        resolved_motif=_resolved_motif(manifest.target),
    )
    target_summary = ptarget.target_status_summary(graph)

    all_rows = [_build_row(sp_id, node, layer, ctx)
                for layer in graph.layers.values()
                for sp_id, node in layer.nodes.items()]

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
        "schema": POT_SCHEMA,
        "name": graph.name,
        "folder": str(graph.pot_dir),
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
