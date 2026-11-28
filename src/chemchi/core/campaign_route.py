"""Cross-folder layered species graph and minimax route query (`campaign route`).

Composes every `explore` member's species summary (`species.json`) into layers
strictly partitioned by `(formula, charge, mult, method, solvent)`, keeping
verified reaction edges inside one layer and preparation edges (`protonate`,
`deprotonate`, `tautomerize`, `add_partner`, `drop_fragment`, `supplied`)
strictly non-barrier so routes never silently teleport across an unverified
tautomer or invent a chemical potential.
"""
from __future__ import annotations

import heapq
import re
from pathlib import Path

from . import campaign_manifest as cmanifest
from . import campaign_provenance as cprov
from . import explore_network as exnetwork
from . import explore_records as exrecords
from .campaign_manifest import CAMPAIGN_SCHEMA, CampaignError, Member, PrepEdge
from .units import EH_TO_KJ_PER_MOL

MAX_LAYER_ROUTES = 10
MAX_ROUTE_STEPS = 12
MAX_PREP_HOPS = 6

_SPECIES_ID_RE = re.compile(r"^sp_[0-9a-f]{16}$")


def _resolve_target_ref(camp: Path, root: Path | str, to_ref: str,
                        layers: dict[tuple, dict],
                        folder_to_layer: dict[str, tuple]) -> tuple[str, dict, tuple]:
    """Resolve `campaign route --to` as either a species id (`sp_<16hex>`) or a
    geometry/job reference (`PATH[:POINT]`)."""
    stripped = to_ref.strip()
    if _SPECIES_ID_RE.match(stripped):
        for lkey, lgraph in layers.items():
            node = lgraph["nodes"].get(stripped)
            if node is not None:
                return stripped, {
                    "ref": stripped,
                    "species_id": stripped,
                    "formula": node["formula"],
                    "charge": node["charge"],
                    "mult": node["mult"],
                    "energy_eh": node["energy_eh"],
                }, lkey
        raise CampaignError(
            f"{stripped}: species id not found in any explore layer of this campaign")
    norm_to = cmanifest.relative_ref(camp, to_ref, base=root)
    tgt_info, tgt_layer = _resolve_endpoint_layer(
        camp, norm_to, layers, folder_to_layer)
    if tgt_layer is None or not tgt_info.get("species_id"):
        raise CampaignError(
            f"{to_ref}: target does not match any explore layer in this campaign")
    return norm_to, tgt_info, tgt_layer


def _layer_tuple(layer: dict) -> tuple:
    return (layer["formula"], layer["charge"], layer["mult"],
            layer["method"], layer["solvent"])


def _layer_dict(key: tuple) -> dict:
    return {
        "formula": key[0],
        "charge": key[1],
        "mult": key[2],
        "method": key[3],
        "solvent": key[4],
    }


def _check_explore_mismatches(explore_summaries: list[tuple[Member, dict]]) -> None:
    """Refuse any `(formula, charge, mult)` composition that appears with more
    than one `(method, solvent)` among explore members."""
    by_comp: dict[tuple, dict[tuple, list[str]]] = {}
    for member, summary in explore_summaries:
        layer = summary["layer"]
        ckey = (layer["formula"], layer["charge"], layer["mult"])
        ms = (layer["method"], layer["solvent"])
        by_comp.setdefault(ckey, {}).setdefault(ms, []).append(member.path)
    for ckey, levels in sorted(by_comp.items(), key=lambda item: str(item[0])):
        if len(levels) > 1:
            parts = [
                f"{ms[0]}/{ms[1] or 'gas'} ({', '.join(paths)})"
                for ms, paths in sorted(
                    levels.items(),
                    key=lambda item: (str(item[0][0] or ""), str(item[0][1] or "")))
            ]
            raise CampaignError(
                f"method/solvent mismatch in {ckey[0]} "
                f"(charge {ckey[1]}, mult {ckey[2]}): " + " vs ".join(parts)
                + "; campaign route never mixes levels or solvents on one scale")


def _join_rel(folder: str, child: str | None) -> str | None:
    if not child:
        return None
    return f"{folder.rstrip('/')}/{child}" if folder not in ("", ".") else child


def _merge_species_node(nodes: dict[str, dict], folder: str, row: dict) -> None:
    sp_id = row["id"]
    geom = _join_rel(folder, row.get("geometry"))
    existing = nodes.get(sp_id)
    if existing is None:
        nodes[sp_id] = {
            "id": sp_id,
            "formula": row["formula"],
            "charge": row["charge"],
            "mult": row["mult"],
            "smiles": row["smiles"],
            "inchikey_fixed_h": row["inchikey_fixed_h"],
            "fragments": row["fragments"],
            "energy_eh": row["energy_eh"],
            "geometry": geom,
            "folders": [folder],
        }
        return
    if folder not in existing["folders"]:
        existing["folders"].append(folder)
    if existing["smiles"] is None and row["smiles"] is not None:
        existing["smiles"] = row["smiles"]
        existing["inchikey_fixed_h"] = row["inchikey_fixed_h"]
    new_e = row["energy_eh"]
    if new_e is not None and (existing["energy_eh"] is None or new_e < existing["energy_eh"]):
        existing["energy_eh"] = new_e
        if geom is not None:
            existing["geometry"] = geom


def build_layers(camp: Path,
                 members: list[Member]) -> tuple[dict[tuple, dict], dict[str, tuple]]:
    """Load every explore member's summary, enforce strict level/solvent
    consistency, and compose per-layer species graphs."""
    explore_summaries: list[tuple[Member, dict]] = []
    for member in members:
        resolved = camp / member.path
        if not resolved.exists() or not resolved.is_dir():
            raise CampaignError(f"{member.path}: member folder is missing or moved")
        if member.kind != "explore":
            cprov.classify_member(resolved)
            continue
        doc = exrecords.read_candidates(resolved / "candidates.json")
        summary = exnetwork.species_summary_for(resolved, doc, strict=True)
        explore_summaries.append((member, summary))

    _check_explore_mismatches(explore_summaries)

    layers: dict[tuple, dict] = {}
    folder_to_layer: dict[str, tuple] = {}
    for member, summary in explore_summaries:
        lkey = _layer_tuple(summary["layer"])
        folder_to_layer[member.path] = lkey
        entry = layers.get(lkey)
        if entry is None:
            entry = {
                "key": lkey,
                "layer": _layer_dict(lkey),
                "start_ref": member.path,
                "start_species_id": summary["start"]["species_id"],
                "start_energy_eh": summary["start"]["energy_eh"],
                "nodes": {},
                "edges": [],
                "folders": [],
                "folder_starts": {},
            }
            layers[lkey] = entry
        entry["folders"].append(member.path)
        entry["folder_starts"][member.path] = {
            "species_id": summary["start"]["species_id"],
            "energy_eh": summary["start"]["energy_eh"],
        }
        for row in summary["species"]:
            _merge_species_node(entry["nodes"], member.path, row)
        for edge in summary["edges"]:
            if edge.get("same_graph") or edge["rc_species"] == edge["pc_species"]:
                continue
            entry["edges"].append({
                "folder": member.path,
                "scan": edge["scan"],
                "job": _join_rel(member.path, edge.get("job")),
                "ts": edge.get("ts"),
                "rc_species": edge["rc_species"],
                "pc_species": edge["pc_species"],
                "ts_energy_eh": edge.get("ts_energy_eh"),
                "rc_energy_eh": edge.get("rc_energy_eh"),
                "pc_energy_eh": edge.get("pc_energy_eh"),
                "imaginary_cm1": edge.get("imaginary_cm1"),
                "changes": edge.get("changes") or {"formed": [], "broken": []},
                "rc_geometry": _join_rel(member.path, edge.get("rc_geometry")),
                "pc_geometry": _join_rel(member.path, edge.get("pc_geometry")),
                "quality": list(edge.get("quality") or ()),
            })
    return layers, folder_to_layer


def _best_pair_edges(edges: list[dict]) -> dict[tuple[str, str], dict]:
    """Keep the lowest-TS-energy saddle per undirected species pair `{u, v}`
    for clean simple-path enumeration."""
    best: dict[tuple[str, str], dict] = {}
    for edge in edges:
        u, v = edge["rc_species"], edge["pc_species"]
        pair = (u, v) if u <= v else (v, u)
        prior = best.get(pair)
        if prior is None:
            best[pair] = edge
            continue
        cur_e = edge.get("ts_energy_eh")
        old_e = prior.get("ts_energy_eh")
        if cur_e is not None and (old_e is None or cur_e < old_e):
            best[pair] = edge
    return best


def _layer_adjacency(best_edges: dict[tuple[str, str], dict]) -> dict[str, list[tuple[str, dict]]]:
    adj: dict[str, list[tuple[str, dict]]] = {}
    for (u, v), edge in best_edges.items():
        adj.setdefault(u, []).append((v, edge))
        adj.setdefault(v, []).append((u, edge))
    for neighbours in adj.values():
        neighbours.sort(key=lambda item: (
            item[1].get("ts_energy_eh") is None,
            item[1].get("ts_energy_eh") or 0.0,
            item[0],
        ))
    return adj


def _orient_step(edge: dict, from_sp: str, to_sp: str,
                 start_energy: float | None, nodes: dict[str, dict]) -> dict:
    """Orient one reaction edge along `from_sp -> to_sp` and compute heights."""
    forward = edge["rc_species"] == from_sp
    ts_e = edge.get("ts_energy_eh")
    from_e = edge.get("rc_energy_eh") if forward else edge.get("pc_energy_eh")
    raw_changes = edge.get("changes") or {"formed": [], "broken": []}
    changes = (raw_changes if forward else {
        "formed": raw_changes.get("broken", []),
        "broken": raw_changes.get("formed", []),
    })
    ts_above = (
        (ts_e - start_energy) * EH_TO_KJ_PER_MOL
        if ts_e is not None and start_energy is not None else None
    )
    local_barrier = (
        (ts_e - from_e) * EH_TO_KJ_PER_MOL
        if ts_e is not None and from_e is not None else None
    )
    from_node = nodes.get(from_sp) or {}
    to_node = nodes.get(to_sp) or {}
    return {
        "folder": edge["folder"],
        "scan": edge["scan"],
        "job": edge["job"],
        "ts": edge["ts"],
        "from_species": from_sp,
        "to_species": to_sp,
        "from_formula": from_node.get("formula"),
        "to_formula": to_node.get("formula"),
        "from_smiles": from_node.get("smiles"),
        "to_smiles": to_node.get("smiles"),
        "ts_energy_eh": ts_e,
        "ts_above_start_kj": ts_above,
        "local_barrier_kj": local_barrier,
        "imaginary_cm1": edge.get("imaginary_cm1"),
        "changes": changes,
        "quality": list(edge.get("quality") or ()),
    }


def _build_segment(layer_graph: dict,
                   start: tuple[str, str, float | None],
                   target_id: str,
                   edge_seq: list[tuple[str, str, dict]]) -> dict:
    start_ref, start_id, start_energy = start
    nodes = layer_graph["nodes"]
    steps = [_orient_step(edge, u, v, start_energy, nodes)
             for u, v, edge in edge_seq]
    heights = [s["ts_above_start_kj"] for s in steps
               if s["ts_above_start_kj"] is not None]
    if not steps:
        max_height: float | None = 0.0 if start_energy is not None else None
    elif len(heights) == len(steps):
        max_height = max(heights)
    else:
        max_height = None
    return {
        "layer": layer_graph["layer"],
        "start_ref": start_ref,
        "start_species_id": start_id,
        "start_energy_eh": start_energy,
        "end_species_id": target_id,
        "max_height_kj": max_height,
        "steps": steps,
    }


def _minimax_dijkstra_path(adj: dict[str, list[tuple[str, dict]]],
                           start_id: str,
                           target_id: str) -> list[tuple[str, str, dict]] | None:
    """Exact minimax path from `start_id` to `target_id` minimizing the maximum
    `ts_energy_eh` along the path."""
    if start_id == target_id:
        return []
    heap: list[tuple[float, int, str]] = [(-float("inf"), 0, start_id)]
    best_cost: dict[str, tuple[float, int]] = {start_id: (-float("inf"), 0)}
    parent: dict[str, tuple[str, dict]] = {}
    while heap:
        cost, length, here = heapq.heappop(heap)
        if (cost, length) > best_cost.get(here, (float("inf"), 10**9)):
            continue
        if here == target_id:
            seq: list[tuple[str, str, dict]] = []
            cur = target_id
            while cur != start_id:
                prev, edge = parent[cur]
                seq.append((prev, cur, edge))
                cur = prev
            seq.reverse()
            return seq
        for nxt, edge in adj.get(here, ()):
            ts_e = edge.get("ts_energy_eh")
            weight = float(ts_e) if ts_e is not None else float("inf")
            cand_cost = weight if cost == -float("inf") else max(cost, weight)
            cand_key = (cand_cost, length + 1)
            if cand_key < best_cost.get(nxt, (float("inf"), 10**9)):
                best_cost[nxt] = cand_key
                parent[nxt] = (here, edge)
                heapq.heappush(heap, (cand_cost, length + 1, nxt))
    return None


def _enumerate_simple_paths(adj: dict[str, list[tuple[str, dict]]],
                            start_id: str, target_id: str,
                            limit: int) -> list[list[tuple[str, str, dict]]]:
    """Enumerate distinct simple species paths from `start_id` to `target_id`,
    bounded by `MAX_ROUTE_STEPS` and `limit` raw candidates."""
    found: list[list[tuple[str, str, dict]]] = []
    visited = {start_id}
    path: list[tuple[str, str, dict]] = []

    def dfs(here: str) -> None:
        if len(found) >= limit:
            return
        if here == target_id:
            found.append(list(path))
            return
        if len(path) >= MAX_ROUTE_STEPS:
            return
        for nxt, edge in adj.get(here, ()):
            if nxt in visited:
                continue
            visited.add(nxt)
            path.append((here, nxt, edge))
            dfs(nxt)
            path.pop()
            visited.remove(nxt)

    dfs(start_id)
    return found


def _segment_sort_key(seg: dict) -> tuple:
    ts_energies = [s["ts_energy_eh"] for s in seg["steps"]
                   if s["ts_energy_eh"] is not None]
    max_ts = max(ts_energies) if ts_energies else float("inf")
    mh = seg["max_height_kj"]
    return (
        mh is None,
        mh or 0.0,
        max_ts,
        len(seg["steps"]),
        tuple(s["scan"] or "" for s in seg["steps"]),
    )


def find_layer_routes(layer_graph: dict,
                      start: tuple[str, str, float | None],
                      target_id: str,
                      *, max_routes: int = MAX_LAYER_ROUTES) -> list[dict]:
    """Find connected within-layer verified reaction routes from `start`
    `(start_ref, start_id, start_energy)` to `target_id`, ranked cheapest-first
    by minimax highest TS above start."""
    _start_ref, start_id, _start_energy = start
    if start_id == target_id:
        return [_build_segment(layer_graph, start, target_id, [])]
    adj = _layer_adjacency(_best_pair_edges(layer_graph["edges"]))
    optimal = _minimax_dijkstra_path(adj, start_id, target_id)
    if optimal is None:
        return []
    raw_paths = _enumerate_simple_paths(adj, start_id, target_id,
                                        limit=max_routes * 5)
    seen: set[tuple[str, ...]] = set()
    segments: list[dict] = []
    for seq in [optimal, *raw_paths]:
        sig = tuple(f"{u}->{v}:{e['folder']}:{e['scan']}" for u, v, e in seq)
        if sig in seen:
            continue
        seen.add(sig)
        segments.append(_build_segment(layer_graph, start, target_id, seq))
    segments.sort(key=_segment_sort_key)
    return segments[:max_routes]


def _resolve_endpoint_layer(camp: Path, ref: str, layers: dict[tuple, dict],
                            folder_to_layer: dict[str, tuple]) -> tuple[dict, tuple | None]:
    """Inspect `ref` and identify which composition layer it belongs to,
    reusing already-loaded explore-member start facts when `ref` points
    directly at an explore folder."""
    path_part, point = cmanifest.split_ref(ref)
    resolved = (camp / path_part).resolve()
    if point is None:
        for folder, lkey in folder_to_layer.items():
            if resolved == (camp / folder).resolve():
                lgraph = layers[lkey]
                layer = lgraph["layer"]
                fstart = lgraph["folder_starts"][folder]
                return {
                    "ref": ref,
                    "species_id": fstart["species_id"],
                    "formula": layer["formula"],
                    "charge": layer["charge"],
                    "mult": layer["mult"],
                    "energy_eh": fstart["energy_eh"],
                }, lkey
    info = cprov.inspect_endpoint(camp, ref)
    # Direct match by enclosing explore folder.
    for folder, lkey in folder_to_layer.items():
        f_resolved = (camp / folder).resolve()
        if resolved == f_resolved or f_resolved in resolved.parents:
            return info, lkey
    # Fallback: match by species_id present in a layer, else by (formula, charge, mult).
    sp_id = info.get("species_id")
    for lkey, lgraph in layers.items():
        if sp_id and sp_id in lgraph["nodes"]:
            return info, lkey
    comp = (info.get("formula"), info.get("charge"), info.get("mult"))
    for lkey in layers:
        if lkey[:3] == comp:
            return info, lkey
    return info, None


def resolve_prep_transitions(camp: Path, prep_edges: list[PrepEdge],
                             layers: dict[tuple, dict],
                             folder_to_layer: dict[str, tuple]) -> list[dict]:
    """Resolve every declared preparation edge to its endpoint species,
    energies, and layers."""
    resolved_list: list[dict] = []
    for edge in prep_edges:
        p_info, p_layer = _resolve_endpoint_layer(
            camp, edge.parent, layers, folder_to_layer)
        c_info, c_layer = _resolve_endpoint_layer(
            camp, edge.child, layers, folder_to_layer)
        resolved_list.append({
            "kind": edge.kind,
            "parent": edge.parent,
            "child": edge.child,
            "job": edge.job,
            "note": edge.note,
            "parent_species_id": p_info["species_id"],
            "child_species_id": c_info["species_id"],
            "parent_energy_eh": p_info["energy_eh"],
            "child_energy_eh": c_info["energy_eh"],
            "parent_layer": p_layer,
            "child_layer": c_layer,
        })
    return resolved_list


def _prep_record(tr: dict) -> dict:
    return {
        "kind": tr["kind"],
        "parent": tr["parent"],
        "child": tr["child"],
        "parent_species_id": tr["parent_species_id"],
        "child_species_id": tr["child_species_id"],
        "parent_energy_eh": tr["parent_energy_eh"],
        "child_energy_eh": tr["child_energy_eh"],
        "job": tr["job"],
        "note": tr["note"],
    }


def _matching_preps(transitions: list[dict], cur_layer: tuple,
                    used: set[int]) -> list[tuple[int, dict]]:
    return [
        (idx, tr) for idx, tr in enumerate(transitions)
        if idx not in used and tr["parent_layer"] == cur_layer
        and tr["child_layer"] is not None
        and tr["parent_species_id"] and tr["child_species_id"]
    ]


def _chain_prep_routes(layers: dict[tuple, dict], transitions: list[dict],
                       source: tuple[tuple, str, str, float | None],
                       target: tuple[tuple, str]) -> list[dict]:
    """Find multi-segment routes alternating within-layer reaction segments
    with non-barrier preparation edges from `source` to `target`."""
    tgt_layer, tgt_sp = target
    results: list[dict] = []

    def search(state: tuple[tuple, str, str, float | None],
               segs: list[dict], preps: list[dict], used: set[int]) -> None:
        if len(results) >= MAX_LAYER_ROUTES:
            return
        cur_layer, cur_ref, cur_sp, cur_e = state
        if cur_layer == tgt_layer and preps:
            final_segs = find_layer_routes(
                layers[cur_layer], (cur_ref, cur_sp, cur_e), tgt_sp, max_routes=2)
            for final in final_segs:
                results.append({
                    "via_prep": True, "headline_kj": None,
                    "segments": [*segs, final], "prep_steps": list(preps),
                })
            return
        if len(preps) >= MAX_PREP_HOPS or cur_layer not in layers:
            return
        lgraph = layers[cur_layer]
        for idx, tr in _matching_preps(transitions, cur_layer, used):
            reach = find_layer_routes(
                lgraph, (cur_ref, cur_sp, cur_e), tr["parent_species_id"],
                max_routes=1)
            if not reach:
                continue
            next_layer = tr["child_layer"]
            next_e = (tr["child_energy_eh"] if tr["child_energy_eh"] is not None
                      else layers[next_layer]["start_energy_eh"])
            used.add(idx)
            search((next_layer, tr["child"], tr["child_species_id"], next_e),
                   [*segs, reach[0]], [*preps, _prep_record(tr)], used)
            used.remove(idx)

    search(source, [], [], set())
    results.sort(key=lambda r: (
        len(r["prep_steps"]),
        sum(len(s["steps"]) for s in r["segments"]),
    ))
    return results[:MAX_LAYER_ROUTES]


def _upstream_start(target_layer: tuple, layers: dict[tuple, dict],
                    transitions: list[dict]) -> tuple[tuple, str, str, float | None]:
    """Walk upstream `prep_edges` from `target_layer` to find the campaign's
    earliest entry layer leading into `target_layer`, or `target_layer` itself."""
    cur = target_layer
    seen = {cur}
    while True:
        incoming = [tr for tr in transitions
                    if tr["child_layer"] == cur and tr["parent_layer"] is not None
                    and tr["parent_layer"] not in seen]
        if not incoming:
            break
        cur = incoming[0]["parent_layer"]
        seen.add(cur)
    lg = layers[cur]
    return cur, lg["start_ref"], lg["start_species_id"], lg["start_energy_eh"]


def _format_endpoint_summary(ref: str, info: dict, lkey: tuple | None) -> dict:
    return {
        "ref": ref,
        "species_id": info.get("species_id"),
        "formula": info.get("formula"),
        "charge": info.get("charge"),
        "mult": info.get("mult"),
        "energy_eh": info.get("energy_eh"),
        "layer": _layer_dict(lkey) if lkey is not None else None,
    }


def route_to_species(layers: dict[tuple, dict],
                     transitions: list[dict],
                     target_layer: tuple,
                     target_species_id: str) -> list[dict]:
    """Find connected routes from the campaign's default start to
    `(target_layer, target_species_id)`, cheapest first."""
    source = _upstream_start(target_layer, layers, transitions)
    routes: list[dict] = []
    if source[0] == target_layer:
        segs = find_layer_routes(
            layers[target_layer], source[1:], target_species_id)
        routes = [
            {
                "via_prep": False,
                "headline_kj": seg["max_height_kj"],
                "segments": [seg],
                "prep_steps": [],
            }
            for seg in segs
        ]
    if not routes:
        routes = _chain_prep_routes(
            layers, transitions, source, (target_layer, target_species_id))
    return routes


def find_campaign_routes(campaign_dir: Path | str, root: Path | str,
                         to_ref: str,
                         from_ref: str | None = None) -> dict:
    """Query connected routes in `campaign_dir` to `to_ref` (optionally from
    `from_ref`), strictly read-only."""
    camp = Path(campaign_dir)
    manifest = cmanifest.read_manifest(camp)
    layers, folder_to_layer = build_layers(camp, manifest.members)
    if not layers:
        raise CampaignError("campaign holds no explore folders to route over")

    norm_to, tgt_info, tgt_layer = _resolve_target_ref(
        camp, root, to_ref, layers, folder_to_layer)

    transitions = resolve_prep_transitions(
        camp, manifest.prep_edges, layers, folder_to_layer)

    if from_ref is not None:
        norm_from = cmanifest.relative_ref(camp, from_ref, base=root)
        src_info, src_layer = _resolve_endpoint_layer(
            camp, norm_from, layers, folder_to_layer)
        if src_layer is None or not src_info.get("species_id"):
            raise CampaignError(
                f"{from_ref}: start does not match any explore layer in this campaign")
        src_sp = src_info["species_id"]
        src_e = (src_info["energy_eh"]
                 if src_info["energy_eh"] is not None
                 else layers[src_layer]["start_energy_eh"])
        start_summary = _format_endpoint_summary(norm_from, {**src_info, "energy_eh": src_e}, src_layer)
        explicit_source = (src_layer, norm_from, src_sp, src_e)
    else:
        src_layer, src_ref, src_sp, src_e = _upstream_start(
            tgt_layer, layers, transitions)
        src_node = layers[src_layer]["nodes"].get(src_sp) or {}
        start_summary = {
            "ref": src_ref,
            "species_id": src_sp,
            "formula": src_node.get("formula") or layers[src_layer]["layer"]["formula"],
            "charge": layers[src_layer]["layer"]["charge"],
            "mult": layers[src_layer]["layer"]["mult"],
            "energy_eh": src_e,
            "layer": layers[src_layer]["layer"],
        }
        explicit_source = (src_layer, src_ref, src_sp, src_e)

    routes: list[dict] = []
    if explicit_source[0] == tgt_layer:
        segs = find_layer_routes(
            layers[tgt_layer], explicit_source[1:], tgt_info["species_id"])
        routes = [
            {
                "via_prep": False,
                "headline_kj": seg["max_height_kj"],
                "segments": [seg],
                "prep_steps": [],
            }
            for seg in segs
        ]
    if not routes:
        routes = _chain_prep_routes(
            layers, transitions, explicit_source,
            (tgt_layer, tgt_info["species_id"]))

    ranked_routes = [{**route, "rank": idx} for idx, route in enumerate(routes, 1)]
    return {
        "schema": CAMPAIGN_SCHEMA,
        "name": manifest.name,
        "folder": str(camp),
        "target": _format_endpoint_summary(norm_to, tgt_info, tgt_layer),
        "start": start_summary,
        "connected": bool(ranked_routes),
        "routes": ranked_routes,
    }
