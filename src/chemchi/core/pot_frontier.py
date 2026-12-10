"""Target-steered frontier view (`chemchi pot frontier`) across all explore
layers of a pot.

Summarizes open, reachable verified intermediates that have not yet been
branched into an enumerating child step or preparation edge (matching both
whole species and stripped main fragments when spectator fragments are
present; a `--product` / `--mapped` child step only counts as a probe), together
with minimax barrier height, relative thermodynamic stability (`ΔE_kj`),
spectator flags, functional-group motifs (flagging newly formed motifs vs.
the layer's start), intramolecular 5-/6-ring closure cues, GFN2-xTB site descriptors (top
Fukui electrophilic and nucleophilic atoms, weakest Wiberg bonds) from the
pot's descriptor cache or xtb when it is configured, Target proximity,
and the quality flags (`irc_not_converged`, `irc_short`, `ts_relaxed`) of
the TSs on the row's best route.
"""
from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import math
import os
from pathlib import Path

from . import cresttoml
from . import geometry as cgeom
from . import pot_descriptors as pdesc
from . import pot_graph as pgraph
from . import pot_manifest as pmanifest
from . import pot_records as exrecords
from . import pot_route as proute
from . import pot_target as ptarget
from .pot_graph import LayerKey, PotGraph, PotLayer, SpeciesNode
from .pot_manifest import DEFAULT_TEMPERATURE_K, POT_SCHEMA, Conditions, PotError, Target
from .units import EH_TO_KJ_PER_MOL

SORT_CHOICES = ("barrier", "target")

_KB_J_PER_K = 1.380649e-23
_H_J_S = 6.62607015e-34
_R_KJ_PER_MOL_K = 8.314462618e-3
_SEVEN_DAYS_S = 7.0 * 86400.0
_MAX_PAIRINGS_JSON = 5
_MAX_PAIRING_CANDIDATES = 15
_MAX_VFUKUI_WORKERS = 8


@dataclass(frozen=True)
class _Probes:
    """The targeted (`--product` / `--mapped`) steps started from each species
    id and main fragment, and the species ids an enumerating step starts from."""

    ids: dict[str, set[str]]
    frags: dict[str, set[str]]
    enumerated_starts: set[str]


@dataclass(frozen=True)
class _FrontierContext:
    graph: PotGraph
    spectator_smiles: dict[str, str]
    branched_ids: set[str]
    branched_frags: set[str]
    probe: _Probes
    target: Target | None
    resolved_motif: object | None


def spectator_map(conditions: Conditions | None,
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


_TARGETED_SOURCES = ("product", "mapped")


def _targeted_folders(graph: PotGraph) -> set[str]:
    """The step folders whose Candidates came from `--product` or `--mapped`;
    a step whose source cannot be read counts as enumerated."""
    found: set[str] = set()
    for layer in graph.layers.values():
        for folder in layer.folders:
            try:
                kind = exrecords.read_candidates(graph.pot_dir / folder).source.get("kind")
            except (OSError, ValueError):
                continue
            if kind in _TARGETED_SOURCES:
                found.add(folder)
    return found


def _folder_start_frags(graph: PotGraph, spectator_smiles: dict[str, str],
                        targeted: set[str], probe: _Probes) -> set[str]:
    frags: set[str] = set()
    for layer in graph.layers.values():
        for folder, fstart in layer.folder_starts.items():
            sp_id = fstart.species_id
            node = layer.nodes.get(sp_id) if sp_id else None
            if node is None:
                continue
            if folder in targeted:
                probe.ids.setdefault(sp_id, set()).add(folder)
            else:
                probe.enumerated_starts.add(sp_id)
            main = _main_fragment_smiles(node, spectator_smiles)
            if len(main) == 1:
                if folder in targeted:
                    probe.frags.setdefault(main[0], set()).add(folder)
                else:
                    frags.add(main[0])
    return frags


def _collect_branched(
    graph: PotGraph,
    spectator_smiles: dict[str, str],
) -> tuple[set[str], set[str], _Probes]:
    """Collect `(branched_species_ids, branched_main_fragment_smiles, probes)`
    across all prep-edge parents and child explore-folder starts. A child step
    from `--product` or `--mapped` tests one hypothesis, so it records a probe
    and leaves its parent open."""
    targeted = _targeted_folders(graph)
    probe = _Probes({}, {}, set())
    branched_ids: set[str] = set()
    branched_frags = _folder_start_frags(graph, spectator_smiles, targeted, probe)
    layers = graph.layers
    # A pot with no explore layer has no species a preparation edge could
    # branch, so its edges are not read.
    for tr in (graph.transitions if layers else ()):
        p_id = tr.parent.species_id
        if not p_id:
            continue
        p_layer = tr.parent_layer
        p_node = (layers[p_layer].nodes.get(p_id)
                  if p_layer is not None and p_layer in layers else None)
        main = (_main_fragment_smiles(p_node, spectator_smiles)
                if p_node is not None else ())
        if tr.edge.child in targeted:
            probe.ids.setdefault(str(p_id), set()).add(tr.edge.child)
            for smi in main:
                probe.frags.setdefault(smi, set()).add(tr.edge.child)
            continue
        branched_ids.add(str(p_id))
        branched_frags.update(main)
    return branched_ids, branched_frags, probe


def _probed_steps(sp_id: str, node: SpeciesNode, ctx: _FrontierContext) -> int:
    """How many targeted steps start from the species, 0 once an enumerating
    step or a preparation edge has branched it."""
    main = _main_fragment_smiles(node, ctx.spectator_smiles)
    if (sp_id in ctx.branched_ids or sp_id in ctx.probe.enumerated_starts
            or (main and all(smi in ctx.branched_frags for smi in main))):
        return 0
    folders = set(ctx.probe.ids.get(sp_id, ()))
    if main and all(smi in ctx.probe.frags for smi in main):
        for smi in main:
            folders |= ctx.probe.frags[smi]
    return len(folders)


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


def _reach(
    sp_id: str,
    layer: PotLayer,
    layer_routes: Mapping[str, dict],
) -> tuple[bool, float | None, list[dict]]:
    """`(reachable, height_kj, quality)` of a species from its layer's start."""
    if sp_id == layer.start_species_id:
        return True, 0.0, []
    seg = layer_routes.get(sp_id)
    if seg is None:
        return False, None, []
    height = seg["max_height_kj"]
    return (True, round(float(height), 1) if height is not None else None,
            _route_step_flags(seg))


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
    layer_routes: Mapping[str, dict],
) -> dict[str, object]:
    is_start = sp_id == layer.start_species_id
    reachable, height_kj, quality = _reach(sp_id, layer, layer_routes)
    start_e = layer.start_energy_eh
    node_e = node.energy_eh
    delta_e_kj = (round((float(node_e) - float(start_e)) * EH_TO_KJ_PER_MOL, 1)
                  if start_e is not None and node_e is not None else None)
    branched, branched_reason = _is_branched(sp_id, node, layer, ctx)
    atoms = ctx.graph.atoms(node.geometry)
    return {
        "species_id": sp_id,
        "status": _status(is_start, reachable, branched),
        "is_start": is_start,
        "reachable": reachable,
        "branched": branched,
        "branched_reason": branched_reason,
        "probed_steps": _probed_steps(sp_id, node, ctx),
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
        "motifs": [],
        "new_motifs": [],
        "ring_closures": [],
        "qm_sites": None,
        "target_proximity": _target_proximity(node, atoms, ctx),
        "quality": quality,
        "layer": layer.key.as_dict(),
        "folders": list(node.folders),
        "geometry": node.geometry,
    }


def _attach_row_context(
    rows: list[dict[str, object]],
    graph: PotGraph,
) -> None:
    """Populate `motifs`, `new_motifs` and `ring_closures` only for the rows
    being returned, caching each layer's start-species context once."""
    from ..build import frontier as bfrontier

    layers_by_dict = {tuple(sorted(layer.key.as_dict().items())): layer
                      for layer in graph.layers.values()}
    start_cache: dict[LayerKey, tuple[list[str], list[dict[str, object]]] | None] = {}
    for row in rows:
        layer_dict = row.get("layer")
        layer = (layers_by_dict.get(tuple(sorted(layer_dict.items())))
                 if isinstance(layer_dict, dict) else None)
        start_ctx = None
        if layer is not None:
            if layer.key not in start_cache:
                start_node = (layer.nodes.get(layer.start_species_id)
                              if layer.start_species_id else None)
                start_cache[layer.key] = (
                    bfrontier.species_context(
                        graph.atoms(start_node.geometry), start_node.charge)
                    if start_node is not None else None
                )
            start_ctx = start_cache[layer.key]
        is_start = bool(row["is_start"])
        if is_start:
            node_ctx = start_ctx
        else:
            geom = row.get("geometry")
            charge = row.get("charge")
            atoms = graph.atoms(str(geom)) if isinstance(geom, str) else []
            node_ctx = bfrontier.species_context(
                atoms, charge if isinstance(charge, int) else None)
        motifs, closures = node_ctx if node_ctx is not None else ([], [])
        start_motifs = set(start_ctx[0]) if start_ctx is not None else None
        row["motifs"] = motifs
        row["new_motifs"] = ([] if is_start or start_motifs is None
                             else [m for m in motifs if m not in start_motifs])
        row["ring_closures"] = closures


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


def eyring_threshold_kj(
    temperature_k: float,
    half_life_s: float = _SEVEN_DAYS_S,
) -> float:
    """Eyring barrier (kJ/mol) corresponding to `half_life_s` at `temperature_k`."""
    prefactor = (_KB_J_PER_K * temperature_k) / _H_J_S
    return (_R_KJ_PER_MOL_K * temperature_k) * math.log(
        prefactor * half_life_s / math.log(2.0)
    )


def _kinetics_advisory(
    all_rows: list[dict[str, object]],
    temperature_k: float,
) -> dict[str, object] | None:
    if temperature_k <= 0.0:
        return None
    barriers = [
        float(r["height_kj"])
        for r in all_rows
        if not r["is_start"] and r["reachable"]
        and isinstance(r["height_kj"], (int, float))
    ]
    if not barriers:
        return None
    best_kj = min(barriers)
    threshold_kj = eyring_threshold_kj(temperature_k)
    if best_kj <= threshold_kj:
        return None
    exponent = best_kj / (_R_KJ_PER_MOL_K * temperature_k)
    prefactor = (_KB_J_PER_K * temperature_k) / _H_J_S
    half_life_days = (
        round((math.log(2.0) / prefactor) * math.exp(exponent) / 86400.0, 1)
        if exponent < 650.0 else None
    )
    return {
        "temperature_k": temperature_k,
        "best_barrier_kj": round(best_kj, 1),
        "threshold_kj": round(threshold_kj, 1),
        "half_life_days": half_life_days,
        "message": (
            f"best barrier {best_kj:.1f} kJ/mol at {temperature_k:g} K "
            f"exceeds 7-day Eyring threshold ({threshold_kj:.1f} kJ/mol); "
            "look for catalyzed, solvent-assisted, or secondary-reagent pathways"
        ),
    }


@dataclass(frozen=True)
class _ReagentSpec:
    name: str
    smiles: str
    atoms: list | None = None
    charge: int = 0
    unpaired: int = 0


@dataclass(frozen=True)
class _FrontierCandidate:
    species_id: str
    formula: str
    smiles: str
    atoms: list | None = None
    charge: int = 0
    unpaired: int = 0


def _read_xyz_frame(xyz_file: Path | None, point: int | None) -> list | None:
    if xyz_file is None or not xyz_file.is_file():
        return None
    try:
        if point is not None:
            frames = cgeom.read_xyz_frames(xyz_file)
            return frames[point - 1][1] if 1 <= point <= len(frames) else None
        return cgeom.read_xyz(xyz_file)
    except (OSError, ValueError):
        return None


def _resolve_job_source(
    job_path: Path,
    point: int | None,
    raw_smiles: str,
) -> tuple[list | None, tuple[int, int]]:
    job_dir = job_path.parent if job_path.is_file() else job_path
    toml_path = job_dir / "job.toml"
    toml_doc = cresttoml.read(toml_path) if toml_path.is_file() else None
    xyz_file: Path | None = job_path if job_path.is_file() else None
    state: tuple[int, int] | None = None
    if toml_doc is not None:
        _m, _s, chrg, mult = pgraph.crest_job_level(toml_doc)
        runtype = str(toml_doc.get("runtype") or "").strip().lower()
        ensemble_name = pgraph.STATE_ENSEMBLE_FILE.get(runtype)
        if xyz_file is None:
            if ensemble_name and (job_dir / ensemble_name).is_file():
                xyz_file = job_dir / ensemble_name
            elif point is not None and (job_dir / "crest_conformers.xyz").is_file():
                xyz_file = job_dir / "crest_conformers.xyz"
            else:
                xyz_file = pgraph.job_xyz(job_dir)
        if xyz_file is not None and ensemble_name and xyz_file.name == ensemble_name:
            chrg += pgraph.STATE_CHARGE_DELTA[runtype]
        state = (chrg, max(0, mult - 1))
    else:
        if xyz_file is None:
            xyz_file = pgraph.job_xyz(job_dir)
        state = pdesc.partner_state(job_dir, raw_smiles)
    return _read_xyz_frame(xyz_file, point), state


def _load_species_from_path(
    job_path: Path | None,
    raw_smiles: str | None,
    *,
    point: int | None = None,
) -> tuple[str | None, list | None, tuple[int, int]]:
    from ..build import frontier as bfrontier
    from ..build import species as chemistry
    from ..build import structure

    if job_path is not None:
        atoms, (charge, unpaired) = _resolve_job_source(job_path, point, raw_smiles or "")
    else:
        atoms, charge, unpaired = None, 0, 0
    can = bfrontier.canonical_smiles(raw_smiles)
    if can is None and atoms:
        try:
            doc = structure.constitution(atoms, charge).document
            can = bfrontier.canonical_smiles(doc.get("smiles"))
        except Exception:
            can = None
    if job_path is None and can is not None:
        state = chemistry.stated_state(can)
        if state is not None:
            charge, unpaired = state
    return can, atoms, (charge, unpaired)


def _conditions_reagents(
    pot_dir: Path,
    conditions: Conditions | None,
) -> dict[str, _ReagentSpec]:
    from ..build import frontier as bfrontier

    reagents: dict[str, _ReagentSpec] = {}
    if conditions is None:
        return reagents
    for reg in conditions.reagents:
        job_path: Path | None = None
        pt: int | None = None
        if reg.job:
            rel_job, pt = pmanifest.split_ref(reg.job)
            job_path = pot_dir / rel_job
        can, atoms, (charge, unpaired) = _load_species_from_path(
            job_path, reg.smiles, point=pt)
        if can is None:
            continue
        reagents.setdefault(
            can, _ReagentSpec(reg.name, can, atoms, charge, unpaired))
    solv_smi = bfrontier.solvent_smiles(conditions.solvent)
    if solv_smi is not None and conditions.solvent:
        reagents.setdefault(
            solv_smi, _ReagentSpec(conditions.solvent, solv_smi))
    return reagents


def _add_initial_partners(
    reagents: dict[str, _ReagentSpec],
    partners: list[dict],
    resolved: list[tuple[str | None, list | None, tuple[int, int]]],
) -> None:
    for partner, (can, atoms, (charge, unpaired)) in zip(partners, resolved):
        if can is None:
            continue
        label = (Path(partner["job"]).name
                 if partner.get("job") else str(partner["label"]))
        if can not in reagents or reagents[can].atoms is None:
            reagents[can] = _ReagentSpec(label, can, atoms, charge, unpaired)


def _collect_reagents_and_tried(
    graph: PotGraph,
) -> tuple[dict[str, _ReagentSpec], set[tuple[str, str]]]:
    reagents = _conditions_reagents(graph.pot_dir, graph.manifest.conditions)
    tried: set[tuple[str, str]] = set()
    first_step: tuple[list[dict], list[tuple[str | None, list | None, tuple[int, int]]]] | None = None
    root_step: tuple[list[dict], list[tuple[str | None, list | None, tuple[int, int]]]] | None = None
    for rel in pmanifest.discover_steps(graph.pot_dir):
        step_dir = graph.pot_dir / rel
        doc = exrecords.read_candidates(step_dir)
        if doc is None or not doc.partners:
            continue
        resolved = [
            _load_species_from_path(
                step_dir / (p.get("job") or f"partners/{p['label']}"),
                p.get("smiles"),
            )
            for p in doc.partners
        ]
        if len(resolved) == 2 and resolved[0][0] and resolved[1][0]:
            a_smi, b_smi = resolved[0][0], resolved[1][0]
            tried.add((min(a_smi, b_smi), max(a_smi, b_smi)))
        if first_step is None:
            first_step = (doc.partners, resolved)
        if root_step is None and exrecords.read_parent(step_dir) is None:
            root_step = (doc.partners, resolved)
    chosen = root_step if root_step is not None else first_step
    if chosen is not None:
        _add_initial_partners(reagents, chosen[0], chosen[1])
    return reagents, tried


def _row_state(row: dict[str, object], can: str, single_fragment: bool) -> tuple[int, int]:
    from ..build import species as chemistry

    if single_fragment:
        charge = row.get("charge")
        mult = row.get("mult")
        if isinstance(charge, int) and isinstance(mult, int):
            return charge, max(0, mult - 1)
    state = chemistry.stated_state(can)
    return state if state is not None else (0, 0)


def _stable_frontier_candidates(
    all_rows: list[dict[str, object]],
    graph: PotGraph,
    spectator_smiles: dict[str, str],
    reagent_smiles: set[str],
) -> list[_FrontierCandidate]:
    from ..build import frontier as bfrontier

    seen: dict[str, _FrontierCandidate] = {}
    stable = [
        r for r in all_rows
        if r["status"] == "open"
        and isinstance(r["delta_e_kj"], (int, float))
        and float(r["delta_e_kj"]) <= 0.0
    ]
    stable.sort(key=lambda r: _sort_key(r, "barrier"))
    for row in stable:
        sp_id = str(row["species_id"])
        frags = row.get("fragments")
        frag_list = frags if isinstance(frags, list) else []
        geom = row.get("geometry")
        single_atoms = (
            graph.atoms(str(geom))
            if isinstance(geom, str) and len(frag_list) <= 1 else None
        )
        items: list[tuple[str, str | None]] = [
            (str(f.get("formula") or ""), bfrontier.canonical_smiles(f.get("smiles")))
            for f in frag_list if isinstance(f, dict)
        ]
        if not items and isinstance(row.get("smiles"), str):
            items = [(str(row.get("formula") or ""),
                      bfrontier.canonical_smiles(str(row["smiles"])))]
        single_frag = len(items) == 1
        for formula, can in items:
            if can is None or can in seen:
                continue
            if can in spectator_smiles or can in reagent_smiles:
                continue
            charge, unpaired = _row_state(row, can, single_frag)
            seen[can] = _FrontierCandidate(
                species_id=sp_id,
                formula=formula,
                smiles=can,
                atoms=single_atoms if single_frag else None,
                charge=charge,
                unpaired=unpaired,
            )
            if len(seen) >= _MAX_PAIRING_CANDIDATES:
                return list(seen.values())
    return list(seen.values())


def _resolve_coords(
    smiles: str,
    atoms: list | None,
    state: tuple[int, int],
) -> list | None:
    from ..build import species as chemistry

    if atoms:
        return atoms
    charge, unpaired = state
    forms = chemistry.species_forms(smiles, charge, unpaired)
    return list(forms[0].atoms) if forms else None


def _pair_fmo_score(
    desc_a: dict[str, object],
    desc_b: dict[str, object],
) -> tuple[float, float, str] | None:
    homo_a, lumo_a = desc_a.get("homo_ev"), desc_a.get("lumo_ev")
    homo_b, lumo_b = desc_b.get("homo_ev"), desc_b.get("lumo_ev")
    fp_a, fm_a = desc_a.get("fp"), desc_a.get("fm")
    fp_b, fm_b = desc_b.get("fp"), desc_b.get("fm")
    if (not isinstance(homo_a, (int, float)) or not isinstance(lumo_a, (int, float))
            or not isinstance(homo_b, (int, float)) or not isinstance(lumo_b, (int, float))
            or not isinstance(fp_a, list) or not isinstance(fm_a, list)
            or not isinstance(fp_b, list) or not isinstance(fm_b, list)
            or not fp_a or not fp_b):
        return None
    gap_ab = float(lumo_b) - float(homo_a)
    gap_ba = float(lumo_a) - float(homo_b)
    soft_a = 1.0 / max(float(lumo_a) - float(homo_a), 0.1)
    soft_b = 1.0 / max(float(lumo_b) - float(homo_b), 0.1)
    if gap_ab <= gap_ba:
        gap_ev = gap_ab
        softness = (soft_a * max(fm_a) * len(fm_a)) * (soft_b * max(fp_b) * len(fp_b))
        direction = "species->reagent"
    else:
        gap_ev = gap_ba
        softness = (soft_b * max(fm_b) * len(fm_b)) * (soft_a * max(fp_a) * len(fp_a))
        direction = "reagent->species"
    return gap_ev, softness, direction


def _frontier_solvent(graph: PotGraph) -> str | None:
    conditions = graph.manifest.conditions
    if conditions is not None and conditions.solvent:
        return conditions.solvent
    for layer in graph.layers.values():
        if layer.key.solvent:
            return layer.key.solvent
    return None


def _score_candidate_pairings(
    candidates: list[_FrontierCandidate],
    reagents: dict[str, _ReagentSpec],
    tried: set[tuple[str, str]],
    desc_by_smi: dict[str, dict[str, object] | None],
) -> list[dict[str, object]]:
    scored: list[tuple[float, float, dict[str, object]]] = []
    for sp in candidates:
        d_sp = desc_by_smi.get(sp.smiles)
        if d_sp is None:
            continue
        for rg in reagents.values():
            if (min(sp.smiles, rg.smiles), max(sp.smiles, rg.smiles)) in tried:
                continue
            d_rg = desc_by_smi.get(rg.smiles)
            fmo = _pair_fmo_score(d_sp, d_rg) if d_rg is not None else None
            if fmo is None:
                continue
            gap_ev, softness, direction = fmo
            scored.append((round(gap_ev, 2), -softness, {
                "species_id": sp.species_id,
                "species_formula": sp.formula,
                "species_smiles": sp.smiles,
                "reagent": rg.name,
                "reagent_smiles": rg.smiles,
                "gap_ev": round(gap_ev, 2),
                "softness": round(softness, 3),
                "direction": direction,
            }))
    scored.sort(key=lambda item: (
        item[0], item[1],
        str(item[2]["species_smiles"]), str(item[2]["reagent_smiles"]),
    ))
    return [item[2] for item in scored[:_MAX_PAIRINGS_JSON]]


def _vfukui_batch(
    items: dict[str, tuple[list, int, int]],
    solvent: str | None,
    cache_dir: Path,
    pot_dir: Path,
) -> dict[str, dict[str, object] | None]:
    """Descriptors for each `{name: (atoms, charge, unpaired)}`: from the
    pot's cache, else from xtb when it can be found, else None."""
    found: dict[str, dict[str, object] | None] = {}
    missing_by_key: dict[str, tuple[list, int, int]] = {}
    name_to_key: dict[str, str] = {}
    for name, (coords, charge, unpaired) in items.items():
        key = pdesc.geometry_hash(coords, charge, unpaired, solvent)
        found[name] = pdesc.read_cached_vfukui(cache_dir, key)
        if found[name] is None:
            name_to_key[name] = key
            missing_by_key.setdefault(key, (coords, charge, unpaired))

    if missing_by_key:
        xtb_env = pdesc.resolve_xtb(root=pot_dir, cache_dir=cache_dir)
        if xtb_env.binary is not None:
            computed = _run_missing_vfukui(missing_by_key, solvent, xtb_env)
            for name, key in name_to_key.items():
                found[name] = computed.get(key)
    return found


def _run_missing_vfukui(
    missing_by_key: dict[str, tuple[list, int, int]],
    solvent: str | None,
    xtb_env: pdesc.XtbEnv,
) -> dict[str, dict[str, object] | None]:
    items = list(missing_by_key.items())
    if len(items) == 1:
        key, (coords, charge, unpaired) = items[0]
        return {key: pdesc.vfukui_descriptors(coords, charge, unpaired, solvent, xtb_env)}
    workers = max(1, min(len(items), os.cpu_count() or 1, _MAX_VFUKUI_WORKERS))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            key: pool.submit(
                pdesc.vfukui_descriptors, coords, charge, unpaired, solvent, xtb_env,
            )
            for key, (coords, charge, unpaired) in items
        }
        return {key: fut.result() for key, fut in futures.items()}


def _untried_pairings(
    all_rows: list[dict[str, object]],
    graph: PotGraph,
    spectator_smiles: dict[str, str],
) -> list[dict[str, object]]:
    reagents, tried = _collect_reagents_and_tried(graph)
    if not reagents:
        return []
    candidates = _stable_frontier_candidates(
        all_rows, graph, spectator_smiles, set(reagents))
    if not candidates:
        return []
    specs = [
        *((rg.smiles, rg.atoms, (rg.charge, rg.unpaired)) for rg in reagents.values()),
        *((sp.smiles, sp.atoms, (sp.charge, sp.unpaired)) for sp in candidates),
    ]
    items: dict[str, tuple[list, int, int]] = {}
    unresolved: set[str] = set()
    for smi, atoms, state in specs:
        if smi in items or smi in unresolved:
            continue
        coords = _resolve_coords(smi, atoms, state)
        if coords:
            items[smi] = (coords, *state)
        else:
            unresolved.add(smi)
    desc_by_smi = _vfukui_batch(items, _frontier_solvent(graph),
                                _vfukui_cache(graph), graph.pot_dir)
    return _score_candidate_pairings(candidates, reagents, tried, desc_by_smi)


def _vfukui_cache(graph: PotGraph) -> Path:
    return graph.pot_dir / "refs" / "vfukui"


def _attach_qm_sites(rows: list[dict[str, object]], graph: PotGraph) -> None:
    """Fill `qm_sites` on the open and start rows being returned, from the
    pot's descriptor cache or xtb; a row xtb cannot answer keeps None."""
    items: dict[str, tuple[list, int, int]] = {}
    for index, row in enumerate(rows):
        geom, charge, mult = row.get("geometry"), row.get("charge"), row.get("mult")
        if (row["status"] not in ("open", "start") or not isinstance(geom, str)
                or not isinstance(charge, int) or not isinstance(mult, int)):
            continue
        atoms = graph.atoms(geom)
        if atoms:
            items[str(index)] = (atoms, charge, max(0, mult - 1))
    if not items:
        return
    found = _vfukui_batch(items, _frontier_solvent(graph), _vfukui_cache(graph),
                          graph.pot_dir)
    for name, desc in found.items():
        rows[int(name)]["qm_sites"] = pdesc.qm_sites(items[name][0], desc)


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
    spectators = spectator_map(manifest.conditions, graph.layers)
    branched_ids, branched_frags, probe = _collect_branched(graph, spectators)
    ctx = _FrontierContext(
        graph=graph,
        spectator_smiles=spectators,
        branched_ids=branched_ids,
        branched_frags=branched_frags,
        probe=probe,
        target=manifest.target,
        resolved_motif=_resolved_motif(manifest.target),
    )
    target_summary = ptarget.target_status_summary(graph)

    all_rows: list[dict[str, object]] = []
    for layer in graph.layers.values():
        layer_routes = proute.minimax_layer_routes(layer, layer.start)
        all_rows.extend(
            _build_row(sp_id, node, layer, ctx, layer_routes)
            for sp_id, node in layer.nodes.items()
        )

    open_count = sum(1 for r in all_rows if r["status"] == "open")
    branched_count = sum(1 for r in all_rows if r["status"] == "branched")
    unreached_count = sum(1 for r in all_rows if r["status"] == "unreached")

    temperature_k = (
        manifest.conditions.temperature_k
        if manifest.conditions is not None else DEFAULT_TEMPERATURE_K
    )
    kinetics_advisory = _kinetics_advisory(all_rows, temperature_k)
    pairings = _untried_pairings(all_rows, graph, spectators)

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
    _attach_row_context(filtered, graph)
    _attach_qm_sites(filtered, graph)

    return {
        "schema": POT_SCHEMA,
        "name": graph.name,
        "folder": str(graph.pot_dir),
        "sort": sort,
        "show_all": show_all,
        "ceiling": ceiling,
        "target": target_summary,
        "kinetics_advisory": kinetics_advisory,
        "pairings": pairings,
        "counts": {
            "open": open_count,
            "branched": branched_count,
            "unreached": unreached_count,
            "shown": len(filtered),
            "matched": total_shown,
        },
        "frontier": filtered,
    }
