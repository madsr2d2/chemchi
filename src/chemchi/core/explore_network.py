"""Compact per-folder species and reaction-edge summary (`species.json`).

Built directly from a Reaction folder's existing `candidates.json`, `plan.json`,
`reference.json`, and verified `scans/*/saddle.json` records with their IRC
ends (`rc`, `pc`). Each distinct species is keyed by its canonical connectivity
graph (under the package's one bond rule) plus `(charge, mult)`, enriched with
Hill formula, fragment breakdown, and RDKit metadata (canonical SMILES,
fixed-H InChIKey, CIP stereocentres) when bond-order perception succeeds.

Serves both the outer-loop human/agent workflow (`chemchi explore FOLDER
--species`) and cross-folder campaign composition without re-reading `scans/`.
"""
from __future__ import annotations

import heapq
import json
import math
import os
from pathlib import Path

from . import candidates, explore_kept as exkept, explore_planning as explanning
from . import explore_quality as exquality
from . import explore_records as exrecords
from . import explore_species as exspecies
from . import explore_status as exstatus
from . import orca_input, selection
from .geometry import read_xyz
from .explore_shared import REFERENCE_LEVEL, StatusRecordError
from .units import EH_TO_KJ_PER_MOL

SPECIES_FILE = "species.json"
SPECIES_SCHEMA = 1


def species_path(tree: Path | str) -> Path:
    """The owned species summary file in a Reaction folder."""
    return Path(tree) / SPECIES_FILE


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _partner_charge_mult(tree: Path, job: str,
                         label: str) -> tuple[int | None, int | None]:
    """Read one partner's `(charge, mult)` from its `.inp` file, falling back
    to supplied pool `provenance.json` when available."""
    folder = tree / job
    inp = folder / "job.inp"
    if not inp.is_file() and folder.is_dir():
        candidates_inp = sorted(folder.glob("*.inp"))
        inp = candidates_inp[0] if candidates_inp else inp
    if inp.is_file():
        try:
            parsed = orca_input.parse_input(inp.read_text(errors="replace"))
            charge, mult = orca_input.whole_system_charge(parsed)
            if charge is not None or mult is not None:
                return charge, mult
        except OSError:
            pass
    for pool_dir in (tree / "pool" / label, tree / "pool"):
        prov = exrecords.read_provenance(pool_dir)
        if prov is not None and isinstance(prov.charge, int):
            mult_val = prov.mult if isinstance(prov.mult, int) else 1
            return prov.charge, mult_val
    return None, None


def _system_charge_mult(tree: Path,
                        document: candidates.Candidates) -> tuple[int | None, int | None, dict]:
    """Whole-system `(charge, mult)` and per-partner `(charge, mult)` map."""
    jobs = explanning.partner_jobs(document)
    per_partner: dict[str, tuple[int | None, int | None]] = {}
    charges: list[int] = []
    mults: list[int] = []
    for label, job in sorted(jobs.items()):
        charge, mult = _partner_charge_mult(tree, job, label)
        per_partner[label] = (charge, mult)
        if charge is not None:
            charges.append(charge)
        if mult is not None:
            mults.append(mult)
    if len(charges) != len(jobs):
        return None, None, per_partner
    total_charge = sum(charges)
    if len(mults) != len(jobs):
        total_mult: int | None = 1
    else:
        total_mult = 1 + sum(max(1, m) - 1 for m in mults)
    return total_charge, total_mult, per_partner


def _partner_xyz_path(tree: Path, job: str) -> Path | None:
    folder = tree / job
    xyz = folder / "job.xyz"
    if xyz.is_file():
        return xyz
    if folder.is_dir():
        found = sorted(folder.glob("*.xyz"))
        if found:
            return found[0]
    return None


def _all_partner_elements(document: candidates.Candidates) -> list[str]:
    elements: list[str] = []
    for partner in document.partners:
        elements.extend(partner.get("elements") or [])
    return elements


def folder_layer(tree: Path | str, document: candidates.Candidates | dict,
                 plan: exrecords.Plan | dict | None = None,
                 reference: exrecords.Reference | dict | None = None) -> dict:
    """The Reaction folder's layer key: `(formula, charge, mult, method,
    solvent)`."""
    tree = Path(tree)
    document = candidates.as_candidates(document)
    stored_plan = exrecords.as_plan(plan) if plan is not None else exrecords.read_plan(tree)
    ref = reference if isinstance(reference, exrecords.Reference) else exrecords.read_reference(tree)
    charge, mult, _per_partner = _system_charge_mult(tree, document)
    elements = _all_partner_elements(document)
    formula_str = selection.formula([(el, 0.0, 0.0, 0.0) for el in elements]) if elements else ""
    solvent = stored_plan.solvent if stored_plan is not None else document.solvent
    method = (ref.level if ref is not None and ref.level else REFERENCE_LEVEL)
    return {
        "formula": formula_str,
        "charge": charge,
        "mult": mult,
        "method": method,
        "solvent": solvent,
    }


def _sorted_fragments(fragments: list[dict]) -> list[dict]:
    return sorted(
        fragments,
        key=lambda item: (-int(item.get("atom_count") or 0),
                          str(item.get("formula") or ""),
                          str(item.get("smiles") or "")))


def _fallback_metadata(species: exspecies.Species) -> dict:
    """Connectivity-only metadata when no geometry file is available."""
    all_atoms: list[tuple[str, float, float, float]] = []
    fragments = []
    for labels, _bonds in species.molecules:
        atoms = [(el, 0.0, 0.0, 0.0) for el in labels]
        all_atoms.extend(atoms)
        fragments.append({
            "formula": selection.formula(atoms),
            "atom_count": len(labels),
            "smiles": None,
        })
    return {
        "formula": selection.formula(all_atoms) if all_atoms else "",
        "fragments": _sorted_fragments(fragments),
        "smiles": None,
        "inchikey_fixed_h": None,
        "stereocentres": None,
    }


def _perceive_geometry_metadata(tree: Path, rel_xyz: str | None,
                                charge: int | None,
                                species: exspecies.Species) -> dict:
    """Perceive RDKit metadata for one species from its best `.xyz` geometry,
    falling back gracefully to connectivity-only metadata."""
    if not rel_xyz:
        return _fallback_metadata(species)
    path = tree / rel_xyz
    try:
        atoms = read_xyz(path)
    except (OSError, ValueError):
        return _fallback_metadata(species)
    if not atoms:
        return _fallback_metadata(species)
    from ..build import structure

    meta = structure.species_metadata(atoms, charge)
    meta["fragments"] = _sorted_fragments(meta["fragments"])
    return meta


def _inchikey_from_smiles(smiles: str | None) -> str | None:
    if not smiles:
        return None
    from rdkit import Chem, rdBase

    with rdBase.BlockLogs():
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            return None
        try:
            return Chem.MolToInchiKey(mol, options="/FixedH")
        except Exception:
            return None


def _partner_atoms(tree: Path, jobs: dict) -> list[tuple[str, list]] | None:
    loaded: list[tuple[str, list]] = []
    for label, job in sorted(jobs.items()):
        xyz = _partner_xyz_path(tree, job)
        if xyz is None:
            return None
        try:
            atoms = read_xyz(xyz)
        except (OSError, ValueError):
            return None
        if not atoms:
            return None
        loaded.append((label, atoms))
    return loaded


def _perceive_start_metadata(tree: Path, document: candidates.Candidates,
                             per_partner: dict,
                             start_species: exspecies.Species) -> dict:
    """Perceive start metadata from partner geometries (each at its own
    charge), combining two partners into one start record."""
    from ..build import structure

    jobs = explanning.partner_jobs(document)
    if len(jobs) == 1:
        label, job = next(iter(jobs.items()))
        xyz = _partner_xyz_path(tree, job)
        rel = str(xyz.relative_to(tree)) if xyz is not None else None
        return _perceive_geometry_metadata(tree, rel, per_partner[label][0],
                                           start_species)
    loaded = _partner_atoms(tree, jobs)
    if loaded is None:
        return _fallback_metadata(start_species)
    fragments: list[dict] = []
    smiles_parts: list[str] = []
    all_atoms: list = []
    stereos: list[dict] = []
    all_smiles, all_stereo, offset = True, True, 0
    for label, atoms in loaded:
        all_atoms.extend(atoms)
        meta = structure.species_metadata(atoms, per_partner[label][0])
        fragments.extend(meta["fragments"])
        if meta["smiles"]:
            smiles_parts.append(meta["smiles"])
        else:
            all_smiles = False
        if meta["stereocentres"] is None:
            all_stereo = False
        else:
            stereos.extend({**item, "atom": item["atom"] + offset}
                           for item in meta["stereocentres"])
        offset += len(atoms)
    combined = ".".join(sorted(smiles_parts)) if all_smiles and smiles_parts else None
    return {
        "formula": selection.formula(all_atoms) if all_atoms else "",
        "fragments": _sorted_fragments(fragments),
        "smiles": combined,
        "inchikey_fixed_h": _inchikey_from_smiles(combined),
        "stereocentres": stereos if all_stereo else None,
    }


_Adjacency = dict[str, list[tuple[str, float | None, int]]]


def _adjacency(node_ids: list[str], edges: list[dict]) -> _Adjacency:
    """Each species' neighbours, with the TS height and the index of the
    edge that joins them."""
    adj: _Adjacency = {nid: [] for nid in node_ids}
    for index, edge in enumerate(edges):
        src, dst = edge["rc_species"], edge["pc_species"]
        height = _finite(edge.get("height_kj"))
        adj.setdefault(src, []).append((dst, height, index))
        adj.setdefault(dst, []).append((src, height, index))
    return adj


def _reachable_from(start_id: str, node_ids: list[str],
                    adj: _Adjacency) -> dict[str, bool]:
    reachable: dict[str, bool] = {nid: False for nid in node_ids}
    if start_id not in reachable:
        return reachable
    reachable[start_id] = True
    queue = [start_id]
    while queue:
        here = queue.pop(0)
        for nxt, _height, _index in adj.get(here, ()):
            if not reachable.get(nxt, False):
                reachable[nxt] = True
                queue.append(nxt)
    return reachable


def _minimax_heights(start_id: str, node_ids: list[str],
                     edges: list[dict],
                     has_start_energy: bool) -> tuple[dict[str, bool],
                                                      dict[str, float | None],
                                                      dict[str, list[dict]]]:
    """Reachability, minimax highest TS above start (in kJ/mol) from
    `start_id` across verified edges inside this folder, and the quality
    flags of the edges on each species' minimax route, each naming its
    scan."""
    adj = _adjacency(node_ids, edges)
    reachable = _reachable_from(start_id, node_ids, adj)
    best: dict[str, float | None] = {nid: None for nid in node_ids}
    via: dict[str, tuple[str, int]] = {}
    if start_id not in reachable:
        return reachable, best, {}
    if has_start_energy:
        best[start_id] = 0.0
    heap: list[tuple[float, str]] = [(-float("inf"), start_id)]
    seen_best: dict[str, float] = {start_id: -float("inf")}
    while heap:
        cost, here = heapq.heappop(heap)
        if cost > seen_best.get(here, float("inf")):
            continue
        for nxt, height, index in adj.get(here, ()):
            if height is None:
                continue
            cand = height if cost == -float("inf") else max(cost, height)
            if cand < seen_best.get(nxt, float("inf")):
                seen_best[nxt] = cand
                if nxt != start_id:
                    best[nxt] = cand
                    via[nxt] = (here, index)
                heapq.heappush(heap, (cand, nxt))
    return reachable, best, {nid: _route_quality(nid, via, edges) for nid in via}


def _route_quality(target: str, via: dict[str, tuple[str, int]],
                   edges: list[dict]) -> list[dict]:
    """The quality flags along the minimax route `via` holds to `target`,
    from the start outwards."""
    flags: list[dict] = []
    here = target
    seen: set[str] = set()
    while here in via and here not in seen:
        seen.add(here)
        here, index = via[here]
        edge = edges[index]
        flags[:0] = [{**flag, "scan": edge.get("scan")}
                     for flag in edge.get("quality") or ()]
    return flags


def _start_partners(document: candidates.Candidates,
                    reference: exrecords.Reference | None) -> list[dict]:
    jobs = explanning.partner_jobs(document)
    ref_by_label = {str(p.get("label")): p
                    for p in (reference.partners if reference else [])}
    rows = []
    for label, job in sorted(jobs.items()):
        ref_entry = ref_by_label.get(label) or {}
        rows.append({
            "label": label,
            "job": job,
            "reference_job": ref_entry.get("job"),
            "source": ref_entry.get("source"),
            "energy_eh": _finite(ref_entry.get("energy_eh")),
        })
    return rows


def _edge_height(record: dict, start_energy: float | None) -> float | None:
    stored = _finite(record.get("height_kj"))
    if stored is not None:
        return stored
    ts_e = _finite(record.get("energy_eh"))
    if ts_e is not None and start_energy is not None:
        return (ts_e - start_energy) * EH_TO_KJ_PER_MOL
    return None


def _oriented_end_info(record: dict, rc: dict, pc: dict,
                       start_species: exspecies.Species,
                       start_energy: float | None) -> dict:
    """Orient a verified saddle's RC/PC ends so a first step always starts from
    `start_species`, returning species, energies, barrier, and `.xyz` paths."""
    rc_is_start = (exspecies.same_species(rc["species"], start_species)
                   and exstatus.end_matches_reference_energy(
                       _finite(record.get("rc_energy_eh")), start_energy))
    pc_is_start = (exspecies.same_species(pc["species"], start_species)
                   and exstatus.end_matches_reference_energy(
                       _finite(record.get("pc_energy_eh")), start_energy))
    reverse = pc_is_start and not rc_is_start
    ends = record.get("ends") or {}
    rc_name = ends.get("pc" if reverse else "rc")
    pc_name = ends.get("rc" if reverse else "pc")
    rc_e = _finite(record.get("pc_energy_eh" if reverse else "rc_energy_eh"))
    pc_e = _finite(record.get("rc_energy_eh" if reverse else "pc_energy_eh"))
    ts_e = _finite(record.get("energy_eh"))
    barrier = _finite(record.get("barrier_kj"))
    if reverse and ts_e is not None and rc_e is not None:
        barrier = (ts_e - rc_e) * EH_TO_KJ_PER_MOL
    elif barrier is None and ts_e is not None and rc_e is not None:
        barrier = (ts_e - rc_e) * EH_TO_KJ_PER_MOL
    return {
        "reverse": reverse,
        "rc_species": pc["species"] if reverse else rc["species"],
        "pc_species": rc["species"] if reverse else pc["species"],
        "rc_energy_eh": rc_e,
        "pc_energy_eh": pc_e,
        "ts_energy_eh": ts_e,
        "height_kj": _edge_height(record, start_energy),
        "barrier_kj": barrier,
        "rc_geometry": f"{rc_name}.xyz" if rc_name else None,
        "pc_geometry": f"{pc_name}.xyz" if pc_name else None,
    }


def _update_node(nodes: dict, sp_id: str, observation: dict) -> None:
    """Register or update a species node's lowest energy, best geometry,
    lowest incident barrier, and saddle count."""
    node = nodes.get(sp_id)
    if node is None:
        node = {
            "species": observation["species"],
            "is_start": False,
            "energy_eh": None,
            "geometry": None,
            "min_barrier_kj": None,
            "saddle_count": 0,
        }
        nodes[sp_id] = node
    node["saddle_count"] += 1
    energy_eh = observation["energy_eh"]
    geometry = observation["geometry"]
    barrier_kj = observation["barrier_kj"]
    if energy_eh is not None:
        if node["energy_eh"] is None or energy_eh < node["energy_eh"]:
            node["energy_eh"] = energy_eh
            if geometry is not None:
                node["geometry"] = geometry
        elif node["geometry"] is None and geometry is not None:
            node["geometry"] = geometry
    elif node["geometry"] is None and geometry is not None:
        node["geometry"] = geometry
    if barrier_kj is not None:
        if node["min_barrier_kj"] is None or barrier_kj < node["min_barrier_kj"]:
            node["min_barrier_kj"] = barrier_kj


def _initial_nodes(tree: Path, document: candidates.Candidates,
                   start_id: str, start_species: exspecies.Species,
                   start_energy: float | None) -> dict[str, dict]:
    nodes: dict[str, dict] = {
        start_id: {
            "species": start_species,
            "is_start": True,
            "energy_eh": start_energy,
            "geometry": None,
            "min_barrier_kj": None,
            "saddle_count": 0,
        }
    }
    if len(document.partners) == 1:
        start_xyz = _partner_xyz_path(tree, explanning.partner_jobs(document)["A"])
        if start_xyz is not None:
            nodes[start_id]["geometry"] = str(start_xyz.relative_to(tree))
    return nodes


def _edge_from_saddle(tree: Path, record: dict, context: dict) -> dict | None:
    """Build one verified reaction edge and update `context['nodes']`, or
    return None when the saddle is unverified, lost H, or has no change."""
    if not record.get("verified") or record.get("reaction") is None:
        return None
    reaction, rc, pc = exspecies.record_reaction(tree, record)
    if reaction is None or rc is None or pc is None:
        return None
    if exspecies.lone_h(rc["species"]) or exspecies.lone_h(pc["species"]):
        return None
    changes = reaction["changes"]
    if not changes["formed"] and not changes["broken"]:
        return None
    oriented = _oriented_end_info(
        record, rc, pc, context["start_species"], context["start_energy"])
    shown = exspecies.reverse_reaction(reaction) if oriented["reverse"] else reaction
    charge, mult = context["charge"], context["mult"]
    rc_id = exspecies.species_id(oriented["rc_species"], charge, mult)
    pc_id = exspecies.species_id(oriented["pc_species"], charge, mult)
    _update_node(context["nodes"], rc_id, {
        "species": oriented["rc_species"], "energy_eh": oriented["rc_energy_eh"],
        "geometry": oriented["rc_geometry"], "barrier_kj": oriented["barrier_kj"],
    })
    _update_node(context["nodes"], pc_id, {
        "species": oriented["pc_species"], "energy_eh": oriented["pc_energy_eh"],
        "geometry": oriented["pc_geometry"], "barrier_kj": oriented["barrier_kj"],
    })
    scan_name = record.get("scan")
    return {
        "scan": scan_name,
        "job": record.get("job"),
        "ts": context["ts_rank"].get(scan_name),
        "candidate": context["ranks"].get(scan_name, record.get("answer")),
        "state": context["states"].get(scan_name) or "not connected",
        "same_graph": rc_id == pc_id,
        "rc_species": rc_id,
        "pc_species": pc_id,
        "ts_energy_eh": oriented["ts_energy_eh"],
        "rc_energy_eh": oriented["rc_energy_eh"],
        "pc_energy_eh": oriented["pc_energy_eh"],
        "height_kj": oriented["height_kj"],
        "barrier_kj": oriented["barrier_kj"],
        "imaginary_cm1": _finite(record.get("imaginary")),
        "changes": {
            "formed": [list(pair) for pair in shown["changes"]["formed"]],
            "broken": [list(pair) for pair in shown["changes"]["broken"]],
        },
        "rc_geometry": oriented["rc_geometry"],
        "pc_geometry": oriented["pc_geometry"],
        "quality": exquality.saddle_quality(tree, record),
    }


def _render_species_rows(tree: Path, document: candidates.Candidates,
                         context: dict, reachable: dict,
                         routes: tuple[dict, dict]) -> list[dict]:
    minimax, quality = routes
    charge, mult = context["charge"], context["mult"]
    per_partner = context["per_partner"]
    rows: list[dict] = []
    for sp_id, info in context["nodes"].items():
        if info["is_start"]:
            meta = _perceive_start_metadata(tree, document, per_partner,
                                            info["species"])
        else:
            meta = _perceive_geometry_metadata(tree, info["geometry"], charge,
                                               info["species"])
        rows.append({
            "id": sp_id,
            "is_start": info["is_start"],
            "formula": meta["formula"],
            "charge": charge,
            "mult": mult,
            "fragments": meta["fragments"],
            "smiles": meta["smiles"],
            "inchikey_fixed_h": meta["inchikey_fixed_h"],
            "stereocentres": meta["stereocentres"],
            "energy_eh": info["energy_eh"],
            "min_height_kj": minimax.get(sp_id),
            "min_barrier_kj": info["min_barrier_kj"],
            "reachable": bool(reachable.get(sp_id, False)),
            "geometry": info["geometry"],
            "saddle_count": info["saddle_count"],
            "quality": quality.get(sp_id, []),
        })
    rows.sort(key=lambda row: (
        not row["is_start"],
        not row["reachable"],
        row["min_height_kj"] is None, row["min_height_kj"] or 0.0,
        row["min_barrier_kj"] is None, row["min_barrier_kj"] or 0.0,
        row["energy_eh"] is None, row["energy_eh"] or 0.0,
        row["id"],
    ))
    return rows


def build_species_summary(tree: Path | str,
                          document: candidates.Candidates | dict,
                          *,
                          plan: exrecords.Plan | dict | None = None,
                          saddles: list | None = None,
                          index: dict | None = None) -> dict:
    """Build the compact per-folder species and reaction-edges summary
    document from the folder's records without writing anything to disk."""
    tree = Path(tree)
    document = candidates.as_candidates(document)
    stored_plan = exrecords.as_plan(plan) if plan is not None else exrecords.read_plan(tree)
    ref = exrecords.read_reference(tree)
    charge, mult, per_partner = _system_charge_mult(tree, document)
    layer = folder_layer(tree, document, plan=stored_plan, reference=ref)
    start_species = exspecies.reactant_species(document)
    start_id = exspecies.species_id(start_species, charge, mult)
    start_energy = _finite(ref.energy_eh) if ref is not None else None

    kept = exkept.kept_sets(document, plan=stored_plan, tree=tree)
    saddles = exrecords.read_saddles(tree, kept) if saddles is None else saddles
    plain_saddles = [s.as_dict() if hasattr(s, "as_dict") else dict(s)
                     for s in saddles]
    answers = exrecords.read_answers(tree, kept)
    planned = stored_plan.grids if stored_plan is not None else []
    nodes = _initial_nodes(tree, document, start_id, start_species,
                           start_energy)
    context: dict = {
        "charge": charge,
        "mult": mult,
        "per_partner": per_partner,
        "start_species": start_species,
        "start_energy": start_energy,
        "ranks": exrecords.answer_ranks(
            document,
            [*planned, *({"scan": r.get("scan"), "answer": r.get("answer")}
                         for r in plain_saddles)],
            answers),
        "states": exstatus.route_states(tree, document, plain_saddles),
        "ts_rank": {row["scan"]: row["ts"]
                    for row in (index or {}).get("ranked", [])},
        "nodes": nodes,
    }
    edges = [edge for record in plain_saddles
             if (edge := _edge_from_saddle(tree, record, context)) is not None]
    edges.sort(key=lambda e: (
        e["height_kj"] is None, e["height_kj"] or 0.0,
        e["barrier_kj"] is None, e["barrier_kj"] or 0.0,
        e["scan"] or ""))
    reachable, minimax, quality = _minimax_heights(
        start_id, list(nodes), edges,
        has_start_energy=start_energy is not None)
    return {
        "schema": SPECIES_SCHEMA,
        "layer": layer,
        "start": {
            "species_id": start_id,
            "energy_eh": start_energy,
            "partners": _start_partners(document, ref),
        },
        "species": _render_species_rows(tree, document, context, reachable,
                                        (minimax, quality)),
        "edges": edges,
    }


def write_species_summary(tree: Path | str, summary: dict) -> bool:
    """Atomically write `species.json` in `tree` without touching `scans/`."""
    target = species_path(tree)
    replaced = target.exists()
    text = json.dumps(summary, indent=1, allow_nan=False) + "\n"
    temporary = target.with_name(f".{target.name}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return replaced


def read_species_summary(tree: Path | str, *,
                         strict: bool = False) -> dict | None:
    """Read `species.json` from `tree`, or None when absent. With `strict`, a
    present file that is malformed or carries an unknown schema raises
    `StatusRecordError`."""
    path = species_path(tree)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        if strict:
            raise StatusRecordError(
                f"{SPECIES_FILE}: {getattr(exc, 'strerror', None) or exc}") from None
        return None
    try:
        document = json.loads(text)
    except ValueError as exc:
        if strict:
            raise StatusRecordError(f"{SPECIES_FILE}: {exc}") from None
        return None
    if not isinstance(document, dict) or document.get("schema") != SPECIES_SCHEMA:
        if strict:
            raise StatusRecordError(
                f"{SPECIES_FILE}: schema {document.get('schema') if isinstance(document, dict) else None!r} "
                f"is unknown (expected {SPECIES_SCHEMA})")
        return None
    return document


def _summary_is_fresh(tree: Path, path: Path) -> bool:
    """Whether `species.json` is at least as new as every record it summarises."""
    try:
        summary_mtime = path.stat().st_mtime_ns
    except OSError:
        return False
    sources = [tree / "candidates.json", tree / "plan.json",
               tree / "reference.json", tree / "ts" / "index.json"]
    sources.extend((tree / "scans").glob("*/saddle.json"))
    for src in sources:
        try:
            if src.stat().st_mtime_ns > summary_mtime:
                return False
        except OSError:
            continue
    return True


def _carries_quality(summary: dict) -> bool:
    """Whether a stored summary already carries the quality flags; one
    written before they were read is rebuilt in memory."""
    return (all("quality" in edge for edge in summary.get("edges") or ())
            and all("quality" in row for row in summary.get("species") or ()))


def species_summary_for(tree: Path | str,
                        document: candidates.Candidates | dict,
                        *, strict: bool = False) -> dict:
    """Read-only accessor: returns `species.json` when present and fresh, else
    computes the exact same summary in memory without modifying the folder."""
    tree = Path(tree)
    document = candidates.as_candidates(document)
    path = species_path(tree)
    if path.is_file():
        stored = read_species_summary(tree, strict=strict)
        if (stored is not None and _summary_is_fresh(tree, path)
                and _carries_quality(stored)):
            return stored
    plan = exrecords.read_plan(tree, strict=strict)
    exrecords.read_reference(tree, strict=strict)
    kept = exkept.kept_sets(document, plan=plan, tree=tree)
    answers = exrecords.read_answers(tree, kept, strict=strict)
    saddles = exrecords.read_saddles(tree, kept, strict=strict, answers=answers)
    index: dict | None = None
    if plan is not None:
        marks = {record.scan: exstatus.route_marks(
                     tree, document, record, answers, set())
                 for record in saddles}
        index = exstatus.ranked_index(
            tree, document, saddles, marks, (plan.grids or [], answers))
    return build_species_summary(
        tree, document, plan=plan, saddles=saddles, index=index)
