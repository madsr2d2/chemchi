"""`PotGraph`: a pot read once and queried in memory. Routing, Target matching
and frontier scoring run on graphs built from parts, with no folder on disk;
one test pins that a real pot's queries read each Reaction folder once.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.fixtures import (run_chemchi, write_candidates_doc, write_plan_doc,
                              write_reference_doc)
from support.runner import FAILURES, check, run_script, suite_tmpdir

_PG_A = "sp_000000000000000a"
_PG_B = "sp_000000000000000b"
_PG_C = "sp_000000000000000c"
_PG_D = "sp_000000000000000d"
_PG_X = "sp_00000000000000e1"
_PG_Y = "sp_00000000000000e2"


def _pg_key(formula="C3H6O", charge=0, solvent="water"):
    from chemchi.core.pot_graph import LayerKey

    return LayerKey(formula, charge, 1, "GFN2-xTB", solvent)


def _pg_node(sp_id, energy, folder, *, formula="C3H6O", smiles=None):
    from chemchi.core.pot_graph import SpeciesNode

    return SpeciesNode(id=sp_id, formula=formula, charge=0, mult=1,
                       smiles=smiles, inchikey_fixed_h=None, fragments=(),
                       energy_eh=energy, geometry=None, folders=(folder,))


def _pg_edge(folder, scan, ends, energies):
    """A saddle `ends = (rc, pc)` with `energies = (ts, rc, pc)` in Eh."""
    from chemchi.core.pot_graph import ReactionEdge

    ts, rc_e, pc_e = energies
    return ReactionEdge(folder=folder, scan=scan, job=None, ts=None,
                        rc_species=ends[0], pc_species=ends[1],
                        ts_energy_eh=ts, rc_energy_eh=rc_e, pc_energy_eh=pc_e,
                        imaginary_cm1=-500.0,
                        changes={"formed": [], "broken": []},
                        rc_geometry=None, pc_geometry=None)


def _pg_layer(key, folder, nodes, edges):
    """A one-folder layer starting at its first node."""
    from chemchi.core.pot_graph import FolderStart, PotLayer

    start = nodes[0]
    return PotLayer(key=key, start_ref=folder, start_species_id=start.id,
                    start_energy_eh=start.energy_eh,
                    nodes={node.id: node for node in nodes}, edges=tuple(edges),
                    folders=(folder,),
                    folder_starts={folder: FolderStart(start.id, start.energy_eh)})


def _pg_graph(layers, transitions=(), target=None):
    from chemchi.core.pot_graph import PotGraph
    from chemchi.core.pot_manifest import PotManifest

    manifest = PotManifest(schema=2, name="mem",
                           prep_edges=[tr.edge for tr in transitions],
                           target=target)
    return PotGraph.in_memory(manifest, layers, transitions)


def _pg_isomer_layer():
    """Start A at -10 Eh; A-B-C over two low saddles, A-C over one high
    saddle; D held but unconnected."""
    nodes = [_pg_node(_PG_A, -10.0, "s1"), _pg_node(_PG_B, -10.01, "s1"),
             _pg_node(_PG_C, -10.02, "s1"), _pg_node(_PG_D, -9.99, "s1")]
    edges = [_pg_edge("s1", "ab", (_PG_A, _PG_B), (-9.95, -10.0, -10.01)),
             _pg_edge("s1", "bc", (_PG_B, _PG_C), (-9.96, -10.01, -10.02)),
             _pg_edge("s1", "ac", (_PG_A, _PG_C), (-9.90, -10.0, -10.02))]
    return _pg_layer(_pg_key(), "s1", nodes, edges)


def test_a_route_takes_the_lowest_highest_saddle_before_the_shortest():
    print("\npot graph: a route ranks the two-step path under a 131 kJ saddle "
          "before the one-step path over a 263 kJ one")
    from chemchi.core.pot_route import find_pot_routes

    routed = find_pot_routes(_pg_graph([_pg_isomer_layer()]), ".", _PG_C)
    routes = routed["routes"]
    scans = [[step["scan"] for step in r["segments"][0]["steps"]] for r in routes]
    heights = [round(r["headline_kj"], 2) for r in routes]
    check("both routes, the two-step one first",
          scans == [["ab", "bc"], ["ac"]], scans)
    check("headlines are the highest saddle above the start (0.05 and 0.10 Eh)",
          heights == [131.27, 262.55], heights)
    check("the route starts at the layer's start",
          routed["start"]["species_id"] == _PG_A and routed["start"]["ref"] == "s1",
          routed["start"])

    unconnected = find_pot_routes(_pg_graph([_pg_isomer_layer()]), ".", _PG_D)
    check("a species no saddle reaches has no route",
          unconnected["connected"] is False and unconnected["routes"] == [],
          unconnected)


def _pg_prep_pot(with_edge=True):
    """Layer 1 reaches B; a deprotonation of B starts layer 2 at X, whose one
    saddle reaches Y."""
    from chemchi.core.pot_graph import Endpoint, PrepTransition
    from chemchi.core.pot_manifest import PrepEdge

    first = _pg_isomer_layer()
    second_key = _pg_key(formula="C3H5O", charge=-1)
    second = _pg_layer(second_key, "s2",
                       [_pg_node(_PG_X, -15.0, "s2", formula="C3H5O"),
                        _pg_node(_PG_Y, -15.01, "s2", formula="C3H5O")],
                       [_pg_edge("s2", "xy", (_PG_X, _PG_Y), (-14.98, -15.0, -15.01))])
    transitions = []
    if with_edge:
        transitions = [PrepTransition(
            PrepEdge(kind="deprotonate", parent="s1/b.xyz", child="s2", job="dep"),
            Endpoint("s1/b.xyz", _PG_B, "C3H6O", 0, 1, -10.01),
            Endpoint("s2", _PG_X, "C3H5O", -1, 1, -15.0),
            first.key, second_key)]
    return _pg_graph([first, second], transitions)


def test_a_route_crosses_layers_only_by_a_declared_preparation_edge():
    print("\npot graph: a route into another layer runs through its preparation "
          "edge, and finds none without it")
    from chemchi.core.pot_route import find_pot_routes

    routed = find_pot_routes(_pg_prep_pot(), ".", _PG_Y)
    best = routed["routes"][0]
    check("the route starts upstream, at the first layer's start",
          routed["start"]["species_id"] == _PG_A, routed["start"])
    check("it is two segments joined by the deprotonation",
          best["via_prep"] is True
          and [p["kind"] for p in best["prep_steps"]] == ["deprotonate"]
          and [s["end_species_id"] for s in best["segments"]] == [_PG_B, _PG_Y],
          best)
    check("the second segment's height is above the edge's child (0.02 Eh)",
          round(best["segments"][1]["max_height_kj"], 2) == 52.51,
          best["segments"][1]["max_height_kj"])

    alone = find_pot_routes(_pg_prep_pot(with_edge=False), ".", _PG_Y)
    check("with no preparation edge the route stays in the second layer, "
          "from its own start",
          alone["start"]["species_id"] == _PG_X
          and [r["via_prep"] for r in alone["routes"]] == [False], alone)


def _pg_species_id(smiles):
    from chemchi.build import structure
    from chemchi.core import pot_species

    elements, bonds, charge, mult, _canonical = structure.smiles_species(smiles)
    return pot_species.species_id(
        pot_species.species_of(elements, bonds), charge, mult)


def test_a_smiles_target_is_found_and_ranked_by_its_route():
    print("\npot graph: a SMILES Target matches its species and reports the route "
          "height to it; a pot at two levels is refused")
    from chemchi.core.pot_manifest import PotError, Target
    from chemchi.core.pot_target import query_pot_target, target_status_summary

    ethanol = _pg_species_id("CCO")
    nodes = [_pg_node(_PG_A, -10.0, "s1", formula="C2H6O"),
             _pg_node(ethanol, -10.03, "s1", formula="C2H6O", smiles="CCO")]
    layer = _pg_layer(_pg_key(formula="C2H6O"), "s1", nodes,
                      [_pg_edge("s1", "ae", (_PG_A, ethanol), (-9.97, -10.0, -10.03))])
    target = Target(kind="smiles", value="CCO", mult=1)
    found = query_pot_target(_pg_graph([layer], target=target))
    rows = found["target_species"]
    check("one species matches, the one the SMILES names",
          [r["species_id"] for r in rows] == [ethanol], rows)
    check("it is connected at 0.03 Eh above the start",
          rows[0]["connected"] is True and round(rows[0]["route_height_kj"], 2) == 78.76,
          rows[0])
    check("both species were searched", found["searched"] == 2, found["searched"])

    gas = _pg_layer(_pg_key(formula="C2H6O", solvent=None), "s2",
                    [_pg_node(_PG_B, -9.0, "s2", formula="C2H6O")], [])
    mixed = _pg_graph([layer, gas], target=target)
    try:
        query_pot_target(mixed)
        refused = ""
    except PotError as exc:
        refused = str(exc)
    check("a composition at two solvents is refused, naming both",
          "method/solvent mismatch in C2H6O" in refused
          and "GFN2-xTB/gas (s2)" in refused and "GFN2-xTB/water (s1)" in refused,
          refused)
    summary = target_status_summary(mixed)
    check("the status summary reports such a Target as not reached",
          summary is not None and summary["reached"] is False, summary)


def test_the_frontier_scores_open_branched_and_unreached_species():
    print("\npot graph: the frontier keeps the open species, marks a preparation "
          "parent branched and an unconnected one unreached")
    from chemchi.core.pot_frontier import pot_frontier

    graph = _pg_prep_pot()
    shown = pot_frontier(graph)
    check("counts: C and Y open, B branched, D unreached",
          shown["counts"]["open"] == 2 and shown["counts"]["branched"] == 1
          and shown["counts"]["unreached"] == 1, shown["counts"])
    open_rows = [(r["species_id"], r["height_kj"], r["delta_e_kj"])
                 for r in shown["frontier"]]
    check("open rows by barrier: Y over 52.5 kJ, then C over 131.3 kJ",
          open_rows == [(_PG_Y, 52.5, -26.3), (_PG_C, 131.3, -52.5)], open_rows)

    everything = pot_frontier(graph, show_all=True)
    statuses = {r["species_id"]: r["status"] for r in everything["frontier"]}
    check("every species has its status",
          statuses == {_PG_A: "start", _PG_B: "branched", _PG_C: "open",
                       _PG_D: "unreached", _PG_X: "start", _PG_Y: "open"},
          statuses)
    capped = pot_frontier(graph, ceiling=100.0)
    check("a ceiling hides the open species above it",
          [r["species_id"] for r in capped["frontier"]] == [_PG_Y],
          capped["frontier"])


def _pg_write_xyz(path, atoms, energy):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{len(atoms)}\nenergy: {energy:.6f}\n"
                    + "".join(f"{el} {x:.6f} {y:.6f} {z:.6f}\n"
                              for el, x, y, z in atoms))


def _pg_explore(folder, atoms, energy):
    """A planned one-partner Reaction folder holding no saddle."""
    from chemchi.core.geometry import bonds

    _pg_write_xyz(folder / "partners" / "A" / "job.xyz", atoms, energy)
    (folder / "partners" / "A" / "job.inp").write_text(
        "! XTB Opt\n* xyzfile 0 1 job.xyz\n")
    write_candidates_doc(folder, {
        "partners": [{"label": "A", "job": "partners/A",
                      "elements": [a[0] for a in atoms],
                      "bonds": [list(p) for p in bonds(atoms)]}],
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 3},
        "region": None, "source": {"kind": "enumerated"},
        "solvent": "water", "ceiling": 150.0, "starts": 1,
        "candidates": [{"rank": 1, "changes": [], "products": []}]})
    write_plan_doc(folder, {"solvent": "water", "ceiling": 150.0,
                            "starts": 1, "pool": {}, "poses": [],
                            "aligned": [], "grids": [], "conformers": 1,
                            "crest": {}})
    write_reference_doc(folder, {"level": "GFN2-xTB", "solvent": "water",
                                 "partners": [{"label": "A", "job": "pools/A",
                                               "source": "etkdg",
                                               "energy_eh": energy}],
                                 "energy_eh": energy})


def test_each_pot_query_reads_each_reaction_folder_once():
    """Reading economy is the point of the graph and no output shows it: every
    query prints the same document however often it reads a folder, so this
    counts the species-summary reads of each query in this process."""
    print("\npot graph: status, frontier, target and route each read every "
          "Reaction folder's species summary once")
    from chemchi.core.pot_folder import ReactionFolder

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    peroxide = [("O", 0.0, 0.0, 0.0), ("O", 1.45, 0.0, 0.0),
                ("H", -0.3, 0.9, 0.0), ("H", 1.75, -0.9, 0.3)]
    reads = {}
    original = ReactionFolder.species

    def counted(self):
        key = self.tree.resolve().name
        reads[key] = reads.get(key, 0) + 1
        return original(self)

    with tempfile.TemporaryDirectory() as tmp:
        pot = Path(tmp) / "pot"
        _pg_explore(pot / "s1", water, -5.0)
        _pg_explore(pot / "s2", peroxide, -9.0)
        (pot / "pot.json").write_text(json.dumps({
            "schema": 2, "name": "once", "conditions": None,
            "target": {"kind": "smiles", "value": "OO", "mult": 1},
            "jobs": [],
            "prep_edges": [{"kind": "add_partner",
                            "parent": "s1/partners/A/job.xyz", "child": "s2",
                            "job": None, "note": ""}]}))
        ReactionFolder.species = counted
        try:
            for argv in (["pot", "status", str(pot)],
                         ["pot", "frontier", str(pot), "--all"],
                         ["pot", "target", str(pot)],
                         ["pot", "route", str(pot), "--to", str(pot / "s2")]):
                reads.clear()
                code, out, err = run_chemchi(["--root", tmp, *argv, "--json"])
                check(f"`{argv[0]} {argv[1]}` reads s1 and s2 once each",
                      code == 0 and reads == {"s1": 1, "s2": 1},
                      (code, reads, err[-400:]))
        finally:
            ReactionFolder.species = original


def test_target_status_ignores_zero_step_starting_species():
    print("\ntarget: a step starting from the Target does not count as reached at 0.0 kJ")
    from chemchi.core.pot_graph import PotGraph
    from chemchi.core.pot_target import target_status_summary

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    with tempfile.TemporaryDirectory() as tmp:
        pot = Path(tmp) / "pot"
        _pg_explore(pot / "s1", water, -5.0)
        (pot / "pot.json").write_text(json.dumps({
            "schema": 2, "name": "autocat", "conditions": None,
            "target": {"kind": "smiles", "value": "O", "mult": 1},
            "jobs": [], "prep_edges": []}))
        summary = target_status_summary(PotGraph.load(pot))
        check("starting from the Target is not reported as reached at 0.0 kJ",
              summary is not None and not summary["reached"]
              and summary["best_height_kj"] is None,
              f"{summary}")


def _pg_shifted(atoms, dx):
    return [(el, x + dx, y, z) for el, x, y, z in atoms]


def test_target_distinguishes_regeneration_from_net_autocatalytic_production():
    print("\ntarget: 1-eq Target regeneration is flagged and excluded from reached/best, "
          "while 2-eq net autocatalytic production counts as reached")
    from chemchi.cli.commands._pot_lines import target_lines
    from chemchi.core import pot_species
    from chemchi.core.pot_graph import Endpoint, PotGraph, PrepTransition, SpeciesNode
    from chemchi.core.pot_manifest import PotManifest, PrepEdge, Target
    from chemchi.core.pot_target import query_pot_target, target_status_summary

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    h2 = [("H", 0.0, 0.0, 0.0), ("H", 0.74, 0.0, 0.0)]
    o2 = [("O", 0.0, 0.0, 0.0), ("O", 1.21, 0.0, 0.0)]

    # Layer 1 starts with 1 eq Target (H2O) + H2 -> adduct (0 eq H2O).
    start_1eq = [*water, *_pg_shifted(h2, 5.0)]
    adduct_atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0),
                    ("H", -0.24, 0.93, 0.0), ("H", 0.0, 0.0, 1.0),
                    ("H", 0.0, 0.0, -1.0)]
    sp_start = pot_species.species_id_of_atoms(start_1eq, 0, 1)
    sp_adduct = pot_species.species_id_of_atoms(adduct_atoms, 0, 1)

    # Layer 2 adds O2 to the adduct, giving:
    # - regen_1eq (1 eq H2O + O2 + H2, low barrier +52.5 kJ) -> regenerated!
    # - net_2eq (2 eq H2O + O, higher barrier +131.3 kJ) -> net gain!
    child_start = [*adduct_atoms, *_pg_shifted(o2, 6.0)]
    regen_1eq = [*water, *_pg_shifted(h2, 5.0), *_pg_shifted(o2, 10.0)]
    net_2eq = [*water, *_pg_shifted(water, 5.0), ("O", 10.0, 0.0, 0.0)]
    sp_child = pot_species.species_id_of_atoms(child_start, 0, 1)
    sp_regen = pot_species.species_id_of_atoms(regen_1eq, 0, 1)
    sp_net2 = pot_species.species_id_of_atoms(net_2eq, 0, 1)

    k1 = _pg_key(formula="H4O")
    k2 = _pg_key(formula="H4O3")
    l1 = _pg_layer(
        k1, "s1",
        [SpeciesNode(sp_start, "H4O", 0, 1, "O.[H][H]", None,
                     ({"smiles": "O"}, {"smiles": "[H][H]"}), -10.0, "g_start", ("s1",)),
         SpeciesNode(sp_adduct, "H4O", 0, 1, None, None, (), -10.01, "g_add", ("s1",))],
        [_pg_edge("s1", "a", (sp_start, sp_adduct), (-9.98, -10.0, -10.01))],
    )
    l2_regen_only = _pg_layer(
        k2, "s2",
        [SpeciesNode(sp_child, "H4O3", 0, 1, None, None, (), -20.0, "g_child", ("s2",)),
         SpeciesNode(sp_regen, "H4O3", 0, 1, "O.O=O.[H][H]", None,
                     ({"smiles": "O"}, {"smiles": "O=O"}, {"smiles": "[H][H]"}),
                     -20.02, "g_regen", ("s2",))],
        [_pg_edge("s2", "r", (sp_child, sp_regen), (-19.98, -20.0, -20.02))],
    )
    l2_with_net2 = _pg_layer(
        k2, "s2",
        [SpeciesNode(sp_child, "H4O3", 0, 1, None, None, (), -20.0, "g_child", ("s2",)),
         SpeciesNode(sp_regen, "H4O3", 0, 1, "O.O=O.[H][H]", None,
                     ({"smiles": "O"}, {"smiles": "O=O"}, {"smiles": "[H][H]"}),
                     -20.02, "g_regen", ("s2",)),
         SpeciesNode(sp_net2, "H4O3", 0, 1, "O.O.[O]", None,
                     ({"smiles": "O"}, {"smiles": "O"}, {"smiles": "[O]"}),
                     -20.05, "g_net2", ("s2",))],
        [_pg_edge("s2", "r", (sp_child, sp_regen), (-19.98, -20.0, -20.02)),
         _pg_edge("s2", "n", (sp_child, sp_net2), (-19.95, -20.0, -20.05))],
    )
    tr = PrepTransition(
        PrepEdge(kind="add_partner", parent="g_add", child="s2"),
        Endpoint("g_add", sp_adduct, "H4O", 0, 1, -10.01),
        Endpoint("s2", sp_child, "H4O3", 0, 1, -20.0),
        k1, k2,
    )
    atoms_map = {
        "g_start": start_1eq, "g_add": adduct_atoms,
        "g_child": child_start, "g_regen": regen_1eq, "g_net2": net_2eq,
    }
    target = Target(kind="smiles", value="O", mult=1)

    g_regen = PotGraph.in_memory(
        PotManifest(schema=2, name="regen", prep_edges=[tr.edge], target=target),
        [l1, l2_regen_only], [tr], atoms=atoms_map)
    found_regen = query_pot_target(g_regen)
    by_id = {r["species_id"]: r for r in found_regen["target_species"]}
    check("1-eq regeneration row is marked regenerated=True",
          by_id[sp_regen]["connected"] is True
          and by_id[sp_regen]["regenerated"] is True
          and by_id[sp_regen]["match_count"] == 1, by_id[sp_regen])
    summary_regen = target_status_summary(g_regen)
    check("1-eq regeneration alone is excluded from reached/best",
          summary_regen is not None and summary_regen["reached"] is False
          and summary_regen["best_height_kj"] is None, summary_regen)
    rendered = "\n".join(target_lines(found_regen))
    check("pot target text labels the regenerated row",
          "regenerated (target-seeded)" in rendered, rendered)

    g_net2 = PotGraph.in_memory(
        PotManifest(schema=2, name="autocat2", prep_edges=[tr.edge], target=target),
        [l1, l2_with_net2], [tr], atoms=atoms_map)
    found_net2 = query_pot_target(g_net2)
    by_id2 = {r["species_id"]: r for r in found_net2["target_species"]}
    check("2-eq production has regenerated=False and ranks ahead of 1-eq regen",
          by_id2[sp_net2]["regenerated"] is False
          and by_id2[sp_net2]["match_count"] == 2
          and by_id2[sp_regen]["regenerated"] is True
          and found_net2["target_species"][0]["species_id"] == sp_net2,
          found_net2["target_species"])
    summary_net2 = target_status_summary(g_net2)
    check("2-eq net autocatalytic production counts as reached and sets best",
          summary_net2 is not None and summary_net2["reached"] is True
          and summary_net2["best_species_id"] == sp_net2
          and round(summary_net2["best_height_kj"], 2) == 131.27, summary_net2)


def test_pot_branch_strips_spectators_and_records_prep_edge():
    print("\npot branch: extracts a frontier species, strips spectators, writes a "
          "partner draft and records the prep edge in pot.json")
    from chemchi.core.geometry import read_xyz
    from chemchi.core.pot_graph import PotGraph

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    peroxide = [("O", 5.0, 0.0, 0.0), ("O", 6.45, 0.0, 0.0),
                ("H", 4.7, 0.9, 0.0), ("H", 6.75, -0.9, 0.3)]
    both = [*water, *peroxide]

    with tempfile.TemporaryDirectory() as tmp:
        pot = Path(tmp) / "pot"
        _pg_explore(pot / "step01", both, -14.0)
        (pot / "pot.json").write_text(json.dumps({
            "schema": 2, "name": "branch_test",
            "conditions": {"solvent": "water", "temperature_k": 298.15,
                           "medium": "neutral", "ph": 7.0, "reagents": [],
                           "acid_ref": None, "base_ref": None, "ref_pka": None},
            "target": None, "jobs": [], "prep_edges": []}))
        sp_both = next(iter(PotGraph.load(pot).layers.values())).start_species_id

        code, out, err = run_chemchi([
            "--root", tmp, "pot", "branch", str(pot), sp_both, "step02",
            "--partner", "A", "--strip-spectators", "--json",
        ])
        check("pot branch exits 0", code == 0, (code, out, err))
        doc = json.loads(out)
        check("stripped H2O and extracted H2O2 (4 atoms)",
              doc["stripped"] == ["H2O"]
              and doc["draft"]["formula"] == "H2O2"
              and doc["draft"]["atoms"] == 4
              and doc["edge"]["kind"] == "drop_fragment"
              and doc["edge"]["child"] == "step02/partners/A"
              and doc["edge_added"] is True, doc)

        draft_xyz = pot / "step02" / "partners" / "A" / "job.xyz"
        draft_inp = pot / "step02" / "partners" / "A" / "job.inp"
        check("partner draft files exist with 4 atoms and provenance header",
              draft_xyz.is_file() and draft_inp.is_file()
              and len(read_xyz(draft_xyz)) == 4
              and "step01/partners/A/job.xyz" in draft_inp.read_text(),
              (draft_xyz.is_file(), draft_inp.read_text() if draft_inp.is_file() else ""))

        code_s, out_s, err_s = run_chemchi([
            "--root", tmp, "pot", "status", str(pot), "--json",
        ])
        status = json.loads(out_s)
        check("pot status reports the recorded drop_fragment prep edge",
              code_s == 0 and len(status["prep_edges"]) == 1
              and status["prep_edges"][0]["kind"] == "drop_fragment"
              and status["prep_edges"][0]["child"] == "step02/partners/A",
              (code_s, status.get("prep_edges"), err_s))

        # Refusing an already-existing partner directory without mutating pot.json
        code_dup, _out_dup, err_dup = run_chemchi([
            "--root", tmp, "pot", "branch", str(pot), sp_both, "step02",
            "--partner", "A", "--strip-spectators",
        ])
        check("branching into an existing partner dir is refused",
              code_dup != 0 and "exists" in err_dup, (code_dup, err_dup))

        # Empty keywords must fail before creating any directory on disk
        code_kw, _out_kw, err_kw = run_chemchi([
            "--root", tmp, "pot", "branch", str(pot), sp_both, "step03",
            "--partner", "A", "--keywords", "   ",
        ])
        check("empty keywords is refused without creating step03",
              code_kw != 0 and "empty" in err_kw and not (pot / "step03").exists(),
              (code_kw, err_kw, (pot / "step03").exists()))

        # Once step02 has step.json with parent pointing back to step01, pot
        # status keeps one prep edge rather than duplicating declared + derived.
        from chemchi.core.geometry import bonds
        h2o2_atoms = read_xyz(draft_xyz)
        write_candidates_doc(pot / "step02", {
            "partners": [{"label": "A", "job": "partners/A",
                          "elements": [a[0] for a in h2o2_atoms],
                          "bonds": [list(p) for p in bonds(h2o2_atoms)]}],
            "bounds": {"max_form": 2, "max_break": 2, "max_changes": 3},
            "region": None, "source": {"kind": "enumerated"},
            "solvent": "water", "ceiling": 150.0, "starts": 1,
            "candidates": [{"rank": 1, "changes": [], "products": []}],
            "parent": {"step": "../step01", "species": sp_both}})
        write_plan_doc(pot / "step02", {
            "solvent": "water", "ceiling": 150.0, "starts": 1,
            "pool": {}, "poses": [], "aligned": [], "grids": [],
            "conformers": 1, "crest": {}})
        write_reference_doc(pot / "step02", {
            "level": "GFN2-xTB", "solvent": "water",
            "partners": [{"label": "A", "job": "pools/A",
                          "source": "etkdg", "energy_eh": -9.0}],
            "energy_eh": -9.0})
        code_s2, out_s2, err_s2 = run_chemchi([
            "--root", tmp, "pot", "status", str(pot), "--json",
        ])
        status2 = json.loads(out_s2)
        check("step02 with parent does not duplicate the recorded prep edge",
              code_s2 == 0 and len(status2["prep_edges"]) == 1,
              (code_s2, status2.get("prep_edges"), err_s2))

        # Pure spectator species refused cleanly when --strip-spectators leaves no atoms
        _pg_explore(pot / "step_water", water, -5.0)
        sp_water = next(
            layer.start_species_id
            for layer in PotGraph.load(pot).layers.values()
            if "step_water" in layer.folders
        )
        code_w, _out_w, err_w = run_chemchi([
            "--root", tmp, "pot", "branch", str(pot), sp_water, "step_empty",
            "--partner", "A", "--strip-spectators",
        ])
        check("stripping all atoms is refused without creating step_empty",
              code_w != 0 and "no atoms" in err_w and not (pot / "step_empty").exists(),
              (code_w, err_w, (pot / "step_empty").exists()))


def test_pot_branch_adjusts_charge_for_charged_spectators_and_refuses_ambiguous():
    print("\npot branch: stripping charged spectators adjusts charge and refuses ambiguous charge")
    from chemchi.core.pot_branch import BranchOptions, branch_species
    from chemchi.core.pot_graph import PotGraph
    from chemchi.core.pot_manifest import PotError

    with tempfile.TemporaryDirectory() as tmp:
        pot = Path(tmp) / "pot"
        run_chemchi(["--root", tmp, "pot", "init", str(pot), "--solvent", "water"])
        run_chemchi([
            "--root", tmp, "pot", "conditions", str(pot),
            "--reagent", "chloride=[Cl-]",
        ])
        # Neutral ion pair: NH4+ + Cl- (total charge 0, mult 1)
        nh4 = [("N", 0.0, 0.0, 0.0), ("H", 1.02, 0.0, 0.0),
               ("H", -0.34, 0.96, 0.0), ("H", -0.34, -0.48, 0.83),
               ("H", -0.34, -0.48, -0.83)]
        cl_anion = [("Cl", 6.0, 0.0, 0.0)]
        ion_pair = [*nh4, *cl_anion]
        _pg_explore(pot / "step01", ion_pair, -15.0)
        graph = PotGraph.load(pot)
        sp_pair = next(iter(graph.layers.values())).start_species_id

        res = branch_species(
            pot, tmp, sp_pair, "step02",
            BranchOptions(partner="A", strip_spectators=True),
        )
        check("stripping [Cl-] from neutral NH4+·Cl- yields charge +1 draft",
              res["stripped"] == ["Cl"] and res["draft"]["charge"] == 1
              and res["draft"]["mult"] == 1 and res["draft"]["atoms"] == 5,
              res)

        # Adding a second spectator with same connectivity but opposite charge makes it ambiguous
        run_chemchi([
            "--root", tmp, "pot", "conditions", str(pot),
            "--reagent", "chloronium=[Cl+]",
        ])
        err_msg = ""
        try:
            branch_species(
                pot, tmp, sp_pair, "step03",
                BranchOptions(partner="A", strip_spectators=True),
            )
        except PotError as exc:
            err_msg = str(exc)
        check("ambiguous stripped spectator charge raises PotError asking for --charge",
              "--charge" in err_msg and not (pot / "step03").exists(),
              err_msg)

        # Explicit --charge overrides ambiguity
        res_explicit = branch_species(
            pot, tmp, sp_pair, "step03",
            BranchOptions(partner="A", strip_spectators=True, charge=1),
        )
        check("explicit --charge succeeds despite ambiguous spectator charge",
              res_explicit["draft"]["charge"] == 1, res_explicit)


def test_pot_branch_bimolecular_partner_edge_routes_and_deduplicates():
    print("\npot branch: step/partners/A edge resolves to bimolecular step start without duplicate")
    from chemchi.core.geometry import bonds
    from chemchi.core.pot_branch import BranchOptions, branch_species
    from chemchi.core.pot_graph import PotGraph
    from chemchi.core.pot_route import find_pot_routes

    with tempfile.TemporaryDirectory() as tmp:
        pot = Path(tmp) / "pot"
        run_chemchi(["--root", tmp, "pot", "init", str(pot), "--solvent", "water"])
        h2 = [("H", 0.0, 0.0, 0.0), ("H", 0.74, 0.0, 0.0)]
        o2 = [("O", 0.0, 0.0, 0.0), ("O", 1.21, 0.0, 0.0)]
        h2o2 = [("O", 0.0, 0.0, 0.0), ("O", 1.45, 0.0, 0.0),
                ("H", -0.3, 0.9, 0.0), ("H", 1.75, -0.9, 0.0)]
        _pg_explore(pot / "step01", h2, -1.0)
        sp_h2 = next(iter(PotGraph.load(pot).layers.values())).start_species_id

        # Branch BEFORE step02 has step.json -> records child="step02/partners/A"
        branch_species(pot, tmp, sp_h2, "step02", BranchOptions(partner="A"))
        # Add partner B (O2) and finish step02 as bimolecular (H2 + O2 -> H2O2)
        b_dir = pot / "step02" / "partners" / "B"
        b_dir.mkdir(parents=True, exist_ok=True)
        _pg_write_xyz(b_dir / "job.xyz", o2, -5.0)
        (b_dir / "job.inp").write_text("! XTB\n* xyzfile 0 1 job.xyz\n", encoding="utf-8")
        pair_atoms = [*h2, *_pg_shifted(o2, 5.0)]
        write_candidates_doc(pot / "step02", {
            "partners": [
                {"label": "A", "job": "partners/A", "formula": "H2",
                 "elements": [a[0] for a in h2], "bonds": [list(p) for p in bonds(h2)]},
                {"label": "B", "job": "partners/B", "formula": "O2",
                 "elements": [a[0] for a in o2], "bonds": [list(p) for p in bonds(o2)]},
            ],
            "bounds": {"max_form": 2, "max_break": 2, "max_changes": 3},
            "region": None, "source": {"kind": "enumerated"},
            "solvent": "water", "ceiling": 150.0, "starts": 1,
            "candidates": [{"rank": 1, "changes": [], "products": []}],
            "parent": {"step": "../step01", "species": sp_h2},
        })
        write_plan_doc(pot / "step02", {
            "solvent": "water", "ceiling": 150.0, "starts": 1,
            "pool": {}, "poses": [], "aligned": [], "grids": [],
            "conformers": 1, "crest": {},
        })
        write_reference_doc(pot / "step02", {
            "level": "GFN2-xTB", "solvent": "water",
            "partners": [
                {"label": "A", "job": "pools/A", "source": "etkdg", "energy_eh": -1.0},
                {"label": "B", "job": "pools/B", "source": "etkdg", "energy_eh": -5.0},
            ],
            "energy_eh": -6.0,
        })
        # Add a verified saddle H2 + O2 -> H2O2 in step02
        _pg_write_xyz(pot / "step02" / "rc.xyz", pair_atoms, -6.0)
        _pg_write_xyz(pot / "step02" / "pc.xyz", h2o2, -6.05)
        from chemchi.core.pot_species import species_id_of_atoms
        sp_pair = species_id_of_atoms(pair_atoms, 0, 1)
        sp_prod = species_id_of_atoms(h2o2, 0, 1)
        (pot / "step02" / "species.json").write_text(json.dumps({
            "schema": 2,
            "layer": {"formula": "H2O2", "charge": 0, "mult": 1,
                      "method": "GFN2-xTB", "solvent": "water"},
            "start": {"species_id": sp_pair, "energy_eh": -6.0, "ref": "step02"},
            "species": [
                {"id": sp_pair, "formula": "H2O2", "charge": 0, "mult": 1,
                 "smiles": "[H][H].O=O", "inchikey_fixed_h": None,
                 "energy_eh": -6.0, "geometry": "rc.xyz",
                 "fragments": [{"smiles": "[H][H]"}, {"smiles": "O=O"}], "quality": []},
                {"id": sp_prod, "formula": "H2O2", "charge": 0, "mult": 1,
                 "smiles": "OO", "inchikey_fixed_h": None,
                 "energy_eh": -6.05, "geometry": "pc.xyz",
                 "fragments": [{"smiles": "OO"}], "quality": []},
            ],
            "edges": [
                {"scan": "s0", "job": "s0/full", "ts": 1,
                 "rc_species": sp_pair, "pc_species": sp_prod,
                 "ts_energy_eh": -5.97, "rc_energy_eh": -6.0, "pc_energy_eh": -6.05,
                 "imaginary_cm1": -300.0,
                 "changes": {"formed": [], "broken": []}, "quality": []},
            ],
        }), encoding="utf-8")

        graph = PotGraph.load(pot)
        check("bimolecular step02 has exactly 1 deduplicated prep transition",
              len(graph.transitions) == 1
              and graph.transitions[0].child.species_id == sp_pair,
              graph.transitions)
        routed = find_pot_routes(graph, tmp, sp_prod)
        check("pot route reaches bimolecular product from step01 through partners/A edge",
              routed["connected"] is True and len(routed["routes"]) >= 1
              and routed["routes"][0]["via_prep"] is True,
              routed)


def test_target_regeneration_across_add_partner_and_drop_fragment():
    print("\ntarget: regeneration tracks add_partner (regeneration) and drop_fragment (net synthesis)")
    from chemchi.core import pot_species
    from chemchi.core.pot_graph import Endpoint, PotGraph, PrepTransition, SpeciesNode
    from chemchi.core.pot_manifest import PotManifest, PrepEdge, Target
    from chemchi.core.pot_target import query_pot_target

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    h2 = [("H", 0.0, 0.0, 0.0), ("H", 0.74, 0.0, 0.0)]
    o2 = [("O", 0.0, 0.0, 0.0), ("O", 1.21, 0.0, 0.0)]
    h2o2 = [("O", 0.0, 0.0, 0.0), ("O", 1.45, 0.0, 0.0),
            ("H", -0.3, 0.9, 0.0), ("H", 1.75, -0.9, 0.0)]

    # Case 1: Target (H2O) added via add_partner, then carried through reaction -> regenerated=True
    s1_a = h2
    s1_b = [*h2]
    s2_start = [*h2, *_pg_shifted(water, 5.0)]
    s2_prod = [*h2, *_pg_shifted(water, 6.0)]
    # Distinct connectivity for s2_prod that still holds 1 H2O: H2O + O2 (after adding O2+H2O)
    s2_start = [*h2, *_pg_shifted(water, 5.0), *_pg_shifted(o2, 10.0)]
    s2_prod = [*h2o2, *_pg_shifted(water, 6.0)]
    sp_s1 = pot_species.species_id_of_atoms(s1_a, 0, 1)
    sp_s2_start = pot_species.species_id_of_atoms(s2_start, 0, 1)
    sp_s2_prod = pot_species.species_id_of_atoms(s2_prod, 0, 1)

    k1 = _pg_key(formula="H2")
    k2 = _pg_key(formula="H4O3")
    l1 = _pg_layer(k1, "s1", [SpeciesNode(sp_s1, "H2", 0, 1, "[H][H]", None,
                                          ({"smiles": "[H][H]"},), -1.0, "g1", ("s1",))], [])
    l2 = _pg_layer(
        k2, "s2",
        [SpeciesNode(sp_s2_start, "H4O3", 0, 1, "[H][H].O.O=O", None,
                     ({"smiles": "[H][H]"}, {"smiles": "O"}, {"smiles": "O=O"}),
                     -10.0, "g2s", ("s2",)),
         SpeciesNode(sp_s2_prod, "H4O3", 0, 1, "OO.O", None,
                     ({"smiles": "OO"}, {"smiles": "O"}),
                     -10.05, "g2p", ("s2",))],
        [_pg_edge("s2", "a", (sp_s2_start, sp_s2_prod), (-9.97, -10.0, -10.05))],
    )
    tr_add = PrepTransition(
        PrepEdge(kind="add_partner", parent="g1", child="s2"),
        Endpoint("g1", sp_s1, "H2", 0, 1, -1.0),
        Endpoint("s2", sp_s2_start, "H4O3", 0, 1, -10.0),
        k1, k2,
    )
    g_add = PotGraph.in_memory(
        PotManifest(schema=2, name="addt", prep_edges=[tr_add.edge],
                    target=Target(kind="smiles", value="O", mult=1)),
        [l1, l2], [tr_add],
        atoms={"g1": s1_b, "g2s": s2_start, "g2p": s2_prod},
    )
    rows_add = {r["species_id"]: r for r in query_pot_target(g_add)["target_species"]}
    check("Target added via add_partner and carried through reaction is regenerated=True",
          rows_add[sp_s2_prod]["connected"] is True
          and rows_add[sp_s2_prod]["regenerated"] is True,
          rows_add[sp_s2_prod])

    # Case 2: Target (H2O) present in s1, dropped via drop_fragment, then synthesized in s2 -> regenerated=False
    d1_start = [*h2o2, *_pg_shifted(water, 6.0)]
    d2_start = h2o2
    d2_prod = [*water, ("O", 5.0, 0.0, 0.0)]
    sp_d1 = pot_species.species_id_of_atoms(d1_start, 0, 1)
    sp_d2_s = pot_species.species_id_of_atoms(d2_start, 0, 1)
    sp_d2_p = pot_species.species_id_of_atoms(d2_prod, 0, 1)

    kd1 = _pg_key(formula="H4O3")
    kd2 = _pg_key(formula="H2O2")
    ld1 = _pg_layer(kd1, "d1", [
        SpeciesNode(sp_d1, "H4O3", 0, 1, "OO.O", None,
                    ({"smiles": "OO"}, {"smiles": "O"}), -10.0, "gd1", ("d1",)),
    ], [])
    ld2 = _pg_layer(kd2, "d2", [
        SpeciesNode(sp_d2_s, "H2O2", 0, 1, "OO", None,
                    ({"smiles": "OO"},), -6.0, "gd2s", ("d2",)),
        SpeciesNode(sp_d2_p, "H2O2", 0, 1, "O.[O]", None,
                    ({"smiles": "O"}, {"smiles": "[O]"}), -6.02, "gd2p", ("d2",)),
    ], [_pg_edge("d2", "b", (sp_d2_s, sp_d2_p), (-5.97, -6.0, -6.02))])
    tr_drop = PrepTransition(
        PrepEdge(kind="drop_fragment", parent="gd1", child="d2"),
        Endpoint("gd1", sp_d1, "H4O3", 0, 1, -10.0),
        Endpoint("d2", sp_d2_s, "H2O2", 0, 1, -6.0),
        kd1, kd2,
    )
    g_drop = PotGraph.in_memory(
        PotManifest(schema=2, name="dropt", prep_edges=[tr_drop.edge],
                    target=Target(kind="smiles", value="O", mult=1)),
        [ld1, ld2], [tr_drop],
        atoms={"gd1": d1_start, "gd2s": d2_start, "gd2p": d2_prod},
    )
    rows_drop = {r["species_id"]: r for r in query_pot_target(g_drop)["target_species"]}
    check("Target dropped via drop_fragment then synthesized in s2 is regenerated=False",
          rows_drop[sp_d2_p]["connected"] is True
          and rows_drop[sp_d2_p]["regenerated"] is False,
          rows_drop[sp_d2_p])


def test_smiles_fragment_matching_on_radical_layers_and_ion_pairs():
    print("\ntarget: SMILES fragment matching works on radical layers and rejects wrong-charge ion pairs")
    from chemchi.core import pot_species
    from chemchi.core.pot_graph import LayerKey, PotGraph, SpeciesNode
    from chemchi.core.pot_manifest import PotManifest, Target
    from chemchi.core.pot_target import query_pot_target

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    h_rad = [("H", 5.0, 0.0, 0.0)]
    rad_pair = [*water, *h_rad]
    sp_rad = pot_species.species_id_of_atoms(rad_pair, 0, 2)

    kr = LayerKey("H3O", 0, 2, "GFN2-xTB", "water")
    lr = _pg_layer(kr, "s_rad", [
        SpeciesNode(sp_rad, "H3O", 0, 2, "O.[H]", None,
                    ({"smiles": "O"}, {"smiles": "[H]"}), -10.0, "g_rad", ("s_rad",)),
    ], [])
    g_rad = PotGraph.in_memory(
        PotManifest(schema=2, name="radpot",
                    target=Target(kind="smiles", value="O", mult=1)),
        [lr], [], atoms={"g_rad": rad_pair},
    )
    found_rad = query_pot_target(g_rad)
    check("singlet H2O fragment matches inside doublet (mult=2) radical layer",
          len(found_rad["target_species"]) == 1
          and found_rad["target_species"][0]["species_id"] == sp_rad
          and found_rad["target_species"][0]["fragment"] == "O",
          found_rad["target_species"])

    # Ion pair [Cl+].[Cl-] (net charge 0, perceived SMILES present) must NOT match neutral [Cl]
    ion_atoms = [("Cl", 0.0, 0.0, 0.0), ("Cl", 5.0, 0.0, 0.0)]
    sp_ion = pot_species.species_id_of_atoms(ion_atoms, 0, 1)
    ki = LayerKey("Cl2", 0, 1, "GFN2-xTB", "water")
    li = _pg_layer(ki, "s_ion", [
        SpeciesNode(sp_ion, "Cl2", 0, 1, "[Cl+].[Cl-]", None,
                    ({"smiles": "[Cl+]"}, {"smiles": "[Cl-]"}),
                    -20.0, "g_ion", ("s_ion",)),
    ], [])
    g_ion = PotGraph.in_memory(
        PotManifest(schema=2, name="ionpot",
                    target=Target(kind="smiles", value="[Cl]", mult=2)),
        [li], [], atoms={"g_ion": ion_atoms},
    )
    found_ion = query_pot_target(g_ion)
    check("ion pair [Cl+].[Cl-] with perceived SMILES does not false-match neutral [Cl]",
          found_ion["target_species"] == [],
          found_ion["target_species"])


BLACK_BOX_TESTS = []
SLOW_TESTS = []
TESTS = [
    "test_a_route_takes_the_lowest_highest_saddle_before_the_shortest",
    "test_a_route_crosses_layers_only_by_a_declared_preparation_edge",
    "test_a_smiles_target_is_found_and_ranked_by_its_route",
    "test_the_frontier_scores_open_branched_and_unreached_species",
    "test_each_pot_query_reads_each_reaction_folder_once",
    "test_target_status_ignores_zero_step_starting_species",
    "test_target_distinguishes_regeneration_from_net_autocatalytic_production",
    "test_pot_branch_strips_spectators_and_records_prep_edge",
    "test_pot_branch_adjusts_charge_for_charged_spectators_and_refuses_ambiguous",
    "test_pot_branch_bimolecular_partner_edge_routes_and_deduplicates",
    "test_target_regeneration_across_add_partner_and_drop_fragment",
    "test_smiles_fragment_matching_on_radical_layers_and_ion_pairs",
]

if __name__ == "__main__":
    with suite_tmpdir():
        sys.exit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, slow=SLOW_TESTS))
