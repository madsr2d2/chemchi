"""Minimax route query over a loaded pot (`pot route`).

Routes run inside a `PotGraph`'s layers, through verified reaction edges, and
cross between layers only by declared preparation edges, which carry no
barrier, so a route never silently teleports across an unverified tautomer or
invents a chemical potential.
"""
from __future__ import annotations

import heapq
import re
from dataclasses import dataclass
from pathlib import Path

from . import pot_manifest as pmanifest
from .pot_graph import Endpoint, LayerKey, PotGraph, PotLayer, PrepTransition, ReactionEdge
from .pot_manifest import POT_SCHEMA, PotError
from .units import EH_TO_KJ_PER_MOL

MAX_LAYER_ROUTES = 10
MAX_ROUTE_STEPS = 12
MAX_PREP_HOPS = 6

_SPECIES_ID_RE = re.compile(r"^sp_[0-9a-f]{16}$")

Step = tuple[str, str, ReactionEdge]
Adjacency = dict[str, list[tuple[str, ReactionEdge]]]


@dataclass(frozen=True)
class RouteState:
    """Where a route stands: its layer, the reference it entered by, its
    species and that species' energy."""

    layer: LayerKey
    ref: str
    species_id: str
    energy_eh: float | None


def _resolve_target_ref(graph: PotGraph, root: Path | str,
                        to_ref: str) -> tuple[str, Endpoint, LayerKey]:
    """Resolve `pot route --to` as either a species id (`sp_<16hex>`) or a
    geometry/job reference (`PATH[:POINT]`)."""
    stripped = to_ref.strip()
    if _SPECIES_ID_RE.match(stripped):
        for key, layer in graph.layers.items():
            node = layer.nodes.get(stripped)
            if node is not None:
                return stripped, Endpoint(stripped, stripped, node.formula,
                                          node.charge, node.mult,
                                          node.energy_eh), key
        raise PotError(
            f"{stripped}: species id not found in any step layer of this pot")
    norm_to = pmanifest.relative_ref(graph.pot_dir, to_ref, base=root)
    tgt_info, tgt_layer = graph.resolve_endpoint(norm_to)
    if tgt_layer is None or not tgt_info.species_id:
        raise PotError(
            f"{to_ref}: target does not match any step layer in this pot")
    return norm_to, tgt_info, tgt_layer


def _best_pair_edges(edges: tuple[ReactionEdge, ...]) -> dict[tuple[str, str], ReactionEdge]:
    """Keep the lowest-TS-energy saddle per undirected species pair `{u, v}`
    for clean simple-path enumeration."""
    best: dict[tuple[str, str], ReactionEdge] = {}
    for edge in edges:
        u, v = edge.rc_species, edge.pc_species
        pair = (u, v) if u <= v else (v, u)
        prior = best.get(pair)
        if prior is None:
            best[pair] = edge
            continue
        cur_e = edge.ts_energy_eh
        old_e = prior.ts_energy_eh
        if cur_e is not None and (old_e is None or cur_e < old_e):
            best[pair] = edge
    return best


def _layer_adjacency(best_edges: dict[tuple[str, str], ReactionEdge]) -> Adjacency:
    adj: Adjacency = {}
    for (u, v), edge in best_edges.items():
        adj.setdefault(u, []).append((v, edge))
        adj.setdefault(v, []).append((u, edge))
    for neighbours in adj.values():
        neighbours.sort(key=lambda item: (
            item[1].ts_energy_eh is None,
            item[1].ts_energy_eh or 0.0,
            item[0],
        ))
    return adj


def _orient_step(edge: ReactionEdge, from_sp: str, to_sp: str,
                 start_energy: float | None, layer: PotLayer) -> dict:
    """Orient one reaction edge along `from_sp -> to_sp` and compute heights."""
    forward = edge.rc_species == from_sp
    ts_e = edge.ts_energy_eh
    from_e = edge.rc_energy_eh if forward else edge.pc_energy_eh
    raw_changes = edge.changes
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
    from_node = layer.nodes.get(from_sp)
    to_node = layer.nodes.get(to_sp)
    return {
        "folder": edge.folder,
        "scan": edge.scan,
        "kind": edge.kind,
        "job": edge.job,
        "ts": edge.ts,
        "from_species": from_sp,
        "to_species": to_sp,
        "from_formula": from_node.formula if from_node else None,
        "to_formula": to_node.formula if to_node else None,
        "from_smiles": from_node.smiles if from_node else None,
        "to_smiles": to_node.smiles if to_node else None,
        "ts_energy_eh": ts_e,
        "ts_above_start_kj": ts_above,
        "local_barrier_kj": local_barrier,
        "imaginary_cm1": edge.imaginary_cm1,
        "changes": changes,
        "quality": list(edge.quality),
    }


def _build_segment(layer: PotLayer, start: tuple[str, str, float | None],
                   target_id: str, edge_seq: list[Step]) -> dict:
    start_ref, start_id, start_energy = start
    steps = [_orient_step(edge, u, v, start_energy, layer)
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
        "layer": layer.key.as_dict(),
        "start_ref": start_ref,
        "start_species_id": start_id,
        "start_energy_eh": start_energy,
        "end_species_id": target_id,
        "max_height_kj": max_height,
        "steps": steps,
    }


def _reconstruct_path(
    parent: dict[str, tuple[str, ReactionEdge]],
    start_id: str,
    target_id: str,
) -> list[Step]:
    seq: list[Step] = []
    cur = target_id
    while cur != start_id:
        prev, edge = parent[cur]
        seq.append((prev, cur, edge))
        cur = prev
    seq.reverse()
    return seq


def _minimax_dijkstra_tree(
    adj: Adjacency,
    start_id: str,
    target_id: str | None = None,
) -> dict[str, tuple[str, ReactionEdge]]:
    """Single-source minimax Dijkstra parent tree minimizing the maximum
    `ts_energy_eh` along each path (stops early when `target_id` is popped)."""
    heap: list[tuple[float, int, str]] = [(-float("inf"), 0, start_id)]
    best_cost: dict[str, tuple[float, int]] = {start_id: (-float("inf"), 0)}
    parent: dict[str, tuple[str, ReactionEdge]] = {}
    while heap:
        cost, length, here = heapq.heappop(heap)
        if (cost, length) > best_cost.get(here, (float("inf"), 10**9)):
            continue
        if target_id is not None and here == target_id:
            break
        for nxt, edge in adj.get(here, ()):
            ts_e = edge.ts_energy_eh
            weight = float(ts_e) if ts_e is not None else float("inf")
            cand_cost = weight if cost == -float("inf") else max(cost, weight)
            cand_key = (cand_cost, length + 1)
            if cand_key < best_cost.get(nxt, (float("inf"), 10**9)):
                best_cost[nxt] = cand_key
                parent[nxt] = (here, edge)
                heapq.heappush(heap, (cand_cost, length + 1, nxt))
    return parent


def _minimax_dijkstra_path(adj: Adjacency, start_id: str,
                           target_id: str) -> list[Step] | None:
    """Exact minimax path from `start_id` to `target_id` minimizing the maximum
    `ts_energy_eh` along the path."""
    if start_id == target_id:
        return []
    parent = _minimax_dijkstra_tree(adj, start_id, target_id=target_id)
    if target_id not in parent:
        return None
    return _reconstruct_path(parent, start_id, target_id)


def minimax_layer_routes(
    layer: PotLayer,
    start: tuple[str, str, float | None],
) -> dict[str, dict]:
    """Single-source minimax route segment from `start` to every reachable
    species in `layer`, keyed by species id."""
    _start_ref, start_id, _start_energy = start
    adj = _layer_adjacency(_best_pair_edges(layer.edges))
    parent = _minimax_dijkstra_tree(adj, start_id)
    routes: dict[str, dict] = {start_id: _build_segment(layer, start, start_id, [])}
    for sp_id in parent:
        seq = _reconstruct_path(parent, start_id, sp_id)
        routes[sp_id] = _build_segment(layer, start, sp_id, seq)
    return routes


def _enumerate_simple_paths(adj: Adjacency, start_id: str, target_id: str,
                            limit: int) -> list[list[Step]]:
    """Enumerate distinct simple species paths from `start_id` to `target_id`,
    bounded by `MAX_ROUTE_STEPS` and `limit` raw candidates."""
    found: list[list[Step]] = []
    visited = {start_id}
    path: list[Step] = []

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


def find_layer_routes(layer: PotLayer, start: tuple[str, str, float | None],
                      target_id: str, *,
                      max_routes: int = MAX_LAYER_ROUTES) -> list[dict]:
    """Find connected within-layer verified reaction routes from `start`
    `(start_ref, start_id, start_energy)` to `target_id`, ranked cheapest-first
    by minimax highest TS above start."""
    _start_ref, start_id, _start_energy = start
    if start_id == target_id:
        return [_build_segment(layer, start, target_id, [])]
    adj = _layer_adjacency(_best_pair_edges(layer.edges))
    optimal = _minimax_dijkstra_path(adj, start_id, target_id)
    if optimal is None:
        return []
    if max_routes == 1:
        return [_build_segment(layer, start, target_id, optimal)]
    raw_paths = _enumerate_simple_paths(adj, start_id, target_id,
                                        limit=max_routes * 5)
    seen: set[tuple[str, ...]] = set()
    segments: list[dict] = []
    for seq in [optimal, *raw_paths]:
        sig = tuple(f"{u}->{v}:{e.folder}:{e.scan}" for u, v, e in seq)
        if sig in seen:
            continue
        seen.add(sig)
        segments.append(_build_segment(layer, start, target_id, seq))
    segments.sort(key=_segment_sort_key)
    return segments[:max_routes]


def _prep_record(tr: PrepTransition) -> dict:
    return {
        "kind": tr.edge.kind,
        "parent": tr.edge.parent,
        "child": tr.edge.child,
        "parent_species_id": tr.parent.species_id,
        "child_species_id": tr.child.species_id,
        "parent_energy_eh": tr.parent.energy_eh,
        "child_energy_eh": tr.child.energy_eh,
        "job": tr.edge.job,
        "note": tr.edge.note,
    }


def _matching_preps(transitions: tuple[PrepTransition, ...], cur_layer: LayerKey,
                    used: set[int]) -> list[tuple[int, PrepTransition]]:
    return [
        (idx, tr) for idx, tr in enumerate(transitions)
        if idx not in used and tr.parent_layer == cur_layer
        and tr.child_layer is not None
        and tr.parent.species_id and tr.child.species_id
    ]


def _chain_prep_routes(graph: PotGraph, source: RouteState,
                       target: tuple[LayerKey, str]) -> list[dict]:
    """Find multi-segment routes alternating within-layer reaction segments
    with non-barrier preparation edges from `source` to `target`."""
    layers = graph.layers
    transitions = graph.transitions
    tgt_layer, tgt_sp = target
    results: list[dict] = []

    def search(state: RouteState, segs: list[dict], preps: list[dict],
               used: set[int]) -> None:
        if len(results) >= MAX_LAYER_ROUTES:
            return
        start = (state.ref, state.species_id, state.energy_eh)
        if state.layer == tgt_layer and preps:
            for final in find_layer_routes(layers[state.layer], start, tgt_sp,
                                           max_routes=2):
                results.append({
                    "via_prep": True, "headline_kj": None,
                    "segments": [*segs, final], "prep_steps": list(preps),
                })
            return
        if len(preps) >= MAX_PREP_HOPS or state.layer not in layers:
            return
        layer = layers[state.layer]
        for idx, tr in _matching_preps(transitions, state.layer, used):
            assert tr.parent.species_id and tr.child.species_id and tr.child_layer
            reach = find_layer_routes(layer, start, tr.parent.species_id,
                                      max_routes=1)
            if not reach:
                continue
            next_e = (tr.child.energy_eh if tr.child.energy_eh is not None
                      else layers[tr.child_layer].start_energy_eh)
            used.add(idx)
            search(RouteState(tr.child_layer, tr.edge.child, tr.child.species_id, next_e),
                   [*segs, reach[0]], [*preps, _prep_record(tr)], used)
            used.remove(idx)

    search(source, [], [], set())
    results.sort(key=lambda r: (
        len(r["prep_steps"]),
        sum(len(s["steps"]) for s in r["segments"]),
    ))
    return results[:MAX_LAYER_ROUTES]


def _upstream_start(graph: PotGraph, target_layer: LayerKey) -> RouteState:
    """Walk upstream preparation edges from `target_layer` to the pot's
    earliest entry layer leading into it, or `target_layer` itself, and
    stand at that layer's start."""
    cur = target_layer
    seen = {cur}
    while True:
        incoming = [tr for tr in graph.transitions
                    if tr.child_layer == cur and tr.parent_layer is not None
                    and tr.parent_layer not in seen]
        if not incoming:
            break
        nxt = incoming[0].parent_layer
        assert nxt is not None
        cur = nxt
        seen.add(cur)
    layer = graph.layers[cur]
    return RouteState(cur, layer.start_ref, layer.start_species_id,
                      layer.start_energy_eh)


def _endpoint_summary(info: Endpoint, key: LayerKey | None) -> dict:
    return {**info.as_dict(), "layer": key.as_dict() if key is not None else None}


def _routes_between(graph: PotGraph, source: RouteState, target_layer: LayerKey,
                    target_species_id: str) -> list[dict]:
    """Routes from `source` to the target, cheapest first: within one layer
    when they share it and connect, else through preparation edges."""
    routes: list[dict] = []
    if source.layer == target_layer:
        segs = find_layer_routes(
            graph.layers[target_layer],
            (source.ref, source.species_id, source.energy_eh), target_species_id)
        routes = [{"via_prep": False, "headline_kj": seg["max_height_kj"],
                   "segments": [seg], "prep_steps": []} for seg in segs]
    if not routes:
        routes = _chain_prep_routes(graph, source, (target_layer, target_species_id))
    return routes


def route_to_species(graph: PotGraph, target_layer: LayerKey,
                     target_species_id: str) -> list[dict]:
    """Connected routes from the pot's default start to
    `(target_layer, target_species_id)`, cheapest first."""
    return _routes_between(graph, _upstream_start(graph, target_layer),
                           target_layer, target_species_id)


def _explicit_start(graph: PotGraph, root: Path | str,
                    from_ref: str) -> tuple[RouteState, dict]:
    norm_from = pmanifest.relative_ref(graph.pot_dir, from_ref, base=root)
    src_info, src_layer = graph.resolve_endpoint(norm_from)
    if src_layer is None or not src_info.species_id:
        raise PotError(
            f"{from_ref}: start does not match any step layer in this pot")
    src_e = (src_info.energy_eh if src_info.energy_eh is not None
             else graph.layers[src_layer].start_energy_eh)
    summary = {**_endpoint_summary(src_info, src_layer), "ref": norm_from,
               "energy_eh": src_e}
    return RouteState(src_layer, norm_from, src_info.species_id, src_e), summary


def _default_start(graph: PotGraph, target_layer: LayerKey) -> tuple[RouteState, dict]:
    source = _upstream_start(graph, target_layer)
    layer = graph.layers[source.layer]
    node = layer.nodes.get(source.species_id)
    return source, {
        "ref": source.ref,
        "species_id": source.species_id,
        "formula": (node.formula if node else None) or layer.key.formula,
        "charge": layer.key.charge,
        "mult": layer.key.mult,
        "energy_eh": source.energy_eh,
        "layer": layer.key.as_dict(),
    }


def find_pot_routes(graph: PotGraph, root: Path | str, to_ref: str,
                    from_ref: str | None = None) -> dict:
    """Connected routes in the pot to `to_ref` (optionally from `from_ref`),
    strictly read-only."""
    graph.require_one_level_per_composition()
    if not graph.layers:
        raise PotError("the pot holds no step to route over")
    norm_to, tgt_info, tgt_layer = _resolve_target_ref(graph, root, to_ref)
    assert tgt_info.species_id is not None
    if from_ref is not None:
        source, start_summary = _explicit_start(graph, root, from_ref)
    else:
        source, start_summary = _default_start(graph, tgt_layer)
    routes = _routes_between(graph, source, tgt_layer, tgt_info.species_id)
    ranked_routes = [{**route, "rank": idx} for idx, route in enumerate(routes, 1)]
    return {
        "schema": POT_SCHEMA,
        "name": graph.name,
        "folder": str(graph.pot_dir),
        "target": _endpoint_summary(tgt_info, tgt_layer) | {"ref": norm_to},
        "start": start_summary,
        "connected": bool(ranked_routes),
        "routes": ranked_routes,
    }
