"""Barrierless association/dissociation detection, recording, and graph/route
integration for monotonic downhill scans with no saddle point."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    run_script,
    suite_tmpdir,
)
import json
import tempfile
from pathlib import Path

SLOW_TESTS: list[str] = []


def _reactant_atoms() -> list[tuple[str, float, float, float]]:
    """Separated CH2O + NH3 (C0-O1, C0-H2, C0-H3; N4-H5, N4-H6, N4-H7),
    C0...N4 at 3.20 A."""
    return [
        ("C", 0.00, 0.00, 0.00),
        ("O", 0.00, 1.22, 0.00),
        ("H", -0.94, -0.58, 0.00),
        ("H", 0.94, -0.58, 0.00),
        ("N", 0.00, 0.00, 3.20),
        ("H", 0.00, 0.95, 3.55),
        ("H", 0.82, -0.47, 3.55),
        ("H", -0.82, -0.47, 3.55),
    ]


def _adduct_atoms() -> list[tuple[str, float, float, float]]:
    """Zwitterionic adduct [O-]CH2-[NH3+] with C0-N4 formed at 1.48 A."""
    return [
        ("C", 0.00, 0.00, 0.00),
        ("O", 0.00, 1.32, -0.35),
        ("H", -0.94, -0.52, -0.35),
        ("H", 0.94, -0.52, -0.35),
        ("N", 0.00, 0.00, 1.48),
        ("H", 0.00, 0.95, 1.85),
        ("H", 0.82, -0.47, 1.85),
        ("H", -0.82, -0.47, 1.85),
    ]


def _hemiaminal_atoms() -> list[tuple[str, float, float, float]]:
    """Hemiaminal HO-CH2-NH2 with H5 transferred from N4 to O1."""
    return [
        ("C", 0.00, 0.00, 0.00),
        ("O", 0.00, 1.36, -0.30),
        ("H", -0.94, -0.52, -0.35),
        ("H", 0.94, -0.52, -0.35),
        ("N", 0.00, 0.00, 1.46),
        ("H", 0.00, 1.98, 0.44),
        ("H", 0.82, -0.47, 1.85),
        ("H", -0.82, -0.47, 1.85),
    ]


def _interp_atoms(
    start: list[tuple[str, float, float, float]],
    end: list[tuple[str, float, float, float]],
    frac: float,
) -> list[tuple[str, float, float, float]]:
    return [
        (el, x0 + (x1 - x0) * frac, y0 + (y1 - y0) * frac, z0 + (z1 - z0) * frac)
        for (el, x0, y0, z0), (_, x1, y1, z1) in zip(start, end)
    ]


def _write_bl_xyz(path: Path, atoms: list[tuple[str, float, float, float]], comment: str) -> None:
    lines = [str(len(atoms)), comment]
    for el, x, y, z in atoms:
        lines.append(f"{el:2s} {x:12.6f} {y:12.6f} {z:12.6f}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")


def _write_frames(path: Path, frames: list[tuple[str, list[tuple[str, float, float, float]]]]) -> None:
    chunks = []
    for comment, atoms in frames:
        lines = [str(len(atoms)), comment]
        for el, x, y, z in atoms:
            lines.append(f"{el:2s} {x:12.6f} {y:12.6f} {z:12.6f}")
        chunks.append("\n".join(lines))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(chunks) + "\n")


def _setup_bimolecular_step(
    step_dir: Path,
    ref_energy_eh: float = -10.0,
    solvent: str | None = "water",
) -> tuple[dict, dict]:
    """Create a minimal valid two-partner step folder with one 1D approach
    grid for C0-N4 formation."""
    from chemchi.core import consent, pot_aligned, pot_grid, pot_records
    from chemchi.core.geometry import bonds

    rc = _reactant_atoms()
    a_atoms = rc[:4]
    b_atoms = rc[4:]
    for label, atoms in (("A", a_atoms), ("B", b_atoms)):
        pdir = step_dir / "partners" / label
        pdir.mkdir(parents=True, exist_ok=True)
        _write_bl_xyz(pdir / "job.xyz", atoms, f"partner {label}")
        (pdir / "job.inp").write_text("! XTB\n* xyzfile 0 1 job.xyz\n")

    change = {"kind": "formed", "atoms": [["A", 0], ["B", 0]]}
    partners = [
        {"label": "A", "job": "partners/A", "smiles": "C=O",
         "elements": [a[0] for a in a_atoms],
         "bonds": [list(b) for b in bonds(a_atoms)]},
        {"label": "B", "job": "partners/B", "smiles": "N",
         "elements": [a[0] for a in b_atoms],
         "bonds": [list(b) for b in bonds(b_atoms)]},
    ]
    doc = {
        "partners": partners,
        "bounds": {},
        "region": None,
        "source": {"kind": "enumerated"},
        "solvent": solvent,
        "ceiling": 150.0,
        "starts": 1,
        "candidates": [{"rank": 1, "changes": [change], "products": []}],
        "consent": consent.block(supplied=["solvent", "ceiling", "starts"]),
    }
    pot_records.write_candidates(step_dir, doc)

    start_name = "s1"
    start_dir = step_dir / pot_aligned.START_FOLDER / start_name
    start_dir.mkdir(parents=True, exist_ok=True)
    _write_bl_xyz(start_dir / pot_aligned.RELAXED, rc, "aligned start")
    (start_dir / "start.json").write_text(json.dumps({
        "schema": 1, "name": start_name, "signature": "sig",
        "input_hash": "h", "conformers": {"A": 0, "B": 0},
        "image": 0, "fit_cost": 0.0, "strained": False,
        "forming": [{"atoms": [0, 4], "target": 1.75, "distance": 3.20}],
        "energy_eh": ref_energy_eh, "pairs": [[0, 4]],
    }) + "\n")

    grid_name = "s1-g-00000001"
    axes = [{
        "atoms": [0, 4], "kind": "approach", "begin": 3.20, "end": 1.48,
        "points": 5, "driver": 0,
    }]
    grid = {
        "name": grid_name, "start": start_name, "answer": 1,
        "drivers": [[0, 4]], "axes": axes, "atoms": [0, 4],
        "changes": [{"bond": [0, 4], "kind": "formed"}],
        "consequences": [], "set": [change],
    }
    plan = pot_records.Plan(
        candidates=pot_records.candidate_signatures(doc),
        solvent=solvent, ceiling=150.0, starts=1,
        pool={"A": {"source": "rigid"}, "B": {"source": "rigid"}},
        poses=[], aligned=[{"name": start_name, "answer": 1, "signature": "sig",
                            "conformers": {"A": 0, "B": 0}, "image": 0,
                            "fit_cost": 0.0, "strained": False,
                            "forming": [], "energy_eh": ref_energy_eh,
                            "pairs": [[0, 4]]}],
        grids=[grid], conformers=None, crest={},
    )
    pot_records.write_plan(step_dir, plan)
    ref = pot_records.Reference(
        level="GFN2-xTB", solvent=solvent,
        partners=[
            {"label": "A", "job": "partners/A", "source": "rigid",
             "identity": "idA", "energy_eh": ref_energy_eh / 2},
            {"label": "B", "job": "partners/B", "source": "rigid",
             "identity": "idB", "energy_eh": ref_energy_eh / 2},
        ],
        energy_eh=ref_energy_eh,
    )
    pot_records.write_reference(step_dir, ref)
    assert pot_grid.BARRIERLESS_TOLERANCE_KJ == 5.0
    return doc, grid


def _make_fake_xtb_runner(
    scan_energies: list[float],
    min_atoms: list[tuple[str, float, float, float]],
    min_energy_eh: float,
):
    """Return a fake `_RouteRun.run_child` simulating xtb scan and `--opt tight`."""
    rc = _reactant_atoms()
    adduct = _adduct_atoms()

    def run_child(command: list, cwd: Path | str, env: dict | None = None) -> str:
        folder = Path(cwd)
        if "--input" in command and "scan.inp" in command:
            n = len(scan_energies)
            frames = [
                (f"energy: {e:.10f}", _interp_atoms(rc, adduct, i / max(1, n - 1)))
                for i, e in enumerate(scan_energies)
            ]
            _write_frames(folder / "xtbscan.log", frames)
            return "normal termination of xtb\n"
        if "--opt" in command and "tight" in command:
            ns_idx = command.index("--namespace")
            ns = command[ns_idx + 1]
            _write_bl_xyz(folder / f"{ns}.xtbopt.xyz", min_atoms,
                       f"energy: {min_energy_eh:.10f}")
            return "normal termination of xtb\n"
        return "abnormal termination of xtb\n"

    return run_child


def test_barrierless_endpoint_detection():
    print("\nbarrierless: pure grid endpoint detection on 1D and 2D surfaces")
    from chemchi.core import pot_grid
    from chemchi.core.units import EH_TO_KJ_PER_MOL

    ref = -10.0
    kj = 1.0 / EH_TO_KJ_PER_MOL

    # Monotonic downhill 1D scan reaching product at columns 3 and 4.
    downhill = [[ref, ref - 2 * kj, ref - 8 * kj, ref - 15 * kj, ref - 20 * kj]]
    pt = pot_grid.barrierless_endpoint(downhill, {(0, 3), (0, 4)}, ref)
    check("1D monotonic downhill returns lowest-energy product-region point",
          pt == (0, 4), f"got {pt}")

    # Small ripple (+3 kJ/mol <= 5 kJ/mol tolerance) still qualifies.
    ripple = [[ref, ref + 3 * kj, ref - 5 * kj, ref - 15 * kj]]
    check("small ripple within 5 kJ/mol tolerance still qualifies",
          pot_grid.barrierless_endpoint(ripple, {(0, 3)}, ref) == (0, 3),
          "")

    # Barrier (+10 kJ/mol > 5 kJ/mol) blocks the path.
    barriered = [[ref, ref + 10 * kj, ref - 5 * kj, ref - 15 * kj]]
    check("rise above 5 kJ/mol tolerance returns None",
          pot_grid.barrierless_endpoint(barriered, {(0, 3)}, ref) is None,
          "")

    # Strained start (+10 kJ/mol above reference) does not qualify even if downhill.
    strained = [[ref + 10 * kj, ref + 2 * kj, ref - 10 * kj]]
    check("start above reference + tolerance returns None",
          pot_grid.barrierless_endpoint(strained, {(0, 2)}, ref) is None,
          "")

    # Strongly bound EC (-20 kJ/mol) with +15 kJ/mol rise above EC (still below ref)
    # is a real barrier from the EC, so it must NOT qualify as barrierless.
    bound_ec = [[ref - 20 * kj, ref - 5 * kj, ref - 25 * kj]]
    check("rise > 5 kJ/mol above EC start returns None",
          pot_grid.barrierless_endpoint(bound_ec, {(0, 2)}, ref) is None,
          "")

    # 2D grid with downhill path around a high corner.
    grid2d = [
        [ref, ref + 20 * kj, ref + 30 * kj],
        [ref - 3 * kj, ref - 6 * kj, ref + 20 * kj],
        [ref - 4 * kj, ref - 10 * kj, ref - 18 * kj],
    ]
    check("2D grid finds downhill path to product region",
          pot_grid.barrierless_endpoint(grid2d, {(2, 2)}, ref) == (2, 2),
          "")

    # Empty product region or only (0, 0) returns None.
    check("empty product region returns None",
          pot_grid.barrierless_endpoint(downhill, set(), ref) is None, "")
    check("product region containing only (0, 0) returns None",
          pot_grid.barrierless_endpoint(downhill, {(0, 0)}, ref) is None, "")


def _add_downstream_pt_saddle(step_dir: Path, adduct_e: float, hemi_e: float,
                              pt_ts_e: float) -> None:
    """Write a verified proton-transfer TS from the adduct to the hemiaminal."""
    from chemchi.core import pot_records

    pt_grid = step_dir / "grids" / "g-pt"
    _write_bl_xyz(pt_grid / "irc" / "minF.xtbopt.xyz", _adduct_atoms(),
               f"energy: {adduct_e:.10f}")
    _write_bl_xyz(pt_grid / "irc" / "minB.xtbopt.xyz", _hemiaminal_atoms(),
               f"energy: {hemi_e:.10f}")
    pot_records.write_saddle(
        step_dir,
        {"folder": "g-pt", "name": "g-pt"},
        {
            "scan": "g-pt", "kind": "grid", "answer": 1,
            "job": "grids/g-pt/full", "energy_eh": pt_ts_e,
            "imaginary": -950.0, "imaginary_modes": [-950.0],
            "height_kj": 35.0, "verified": True, "no_irc": False,
            "reaction": {"formed": [["H", "O"]], "broken": [["H", "N"]]},
            "ends": {"rc": "grids/g-pt/irc/minF.xtbopt",
                     "pc": "grids/g-pt/irc/minB.xtbopt"},
            "rc_energy_eh": adduct_e, "pc_energy_eh": hemi_e,
            "barrier_kj": 60.0,
        },
        pot_records.read_reference(step_dir),
    )


def test_downhill_scan_records_barrierless_edge_and_connects_downstream():
    print("\nbarrierless: monotonic downhill scan records edge and connects frontier/route/target")
    from chemchi.cli.commands import _pot_lines, _pot_step
    from chemchi.core import (
        pot_folder,
        pot_frontier,
        pot_graph,
        pot_manifest,
        pot_records,
        pot_route,
        pot_runtime,
        pot_step_route,
        pot_target,
    )
    from chemchi.core.units import EH_TO_KJ_PER_MOL

    ref_e = -10.0
    kj = 1.0 / EH_TO_KJ_PER_MOL
    adduct_e = ref_e - 25.0 * kj
    hemi_e = ref_e - 40.0 * kj
    pt_ts_e = ref_e + 35.0 * kj

    with tempfile.TemporaryDirectory() as tmp:
        pot_dir = Path(tmp) / "pot"
        pot_dir.mkdir()
        pot_manifest.init_manifest(pot_dir, name="barrierless-test")
        step_dir = pot_dir / "step1"
        doc, grid = _setup_bimolecular_step(step_dir, ref_energy_eh=ref_e)
        plan = pot_records.read_plan(step_dir)
        assert plan is not None

        run = pot_step_route._RouteRun(pot_step_route.RouteInputs(
            arm=pot_runtime.Arm(None, {}),
            tree=step_dir, env={}, document=doc, plan=plan,
            binaries={"xtb": Path("xtb"), "orca": Path("orca")},
            cores=1, no_early_stop=True,
        ))
        run.run_child = _make_fake_xtb_runner(  # type: ignore[method-assign]
            [ref_e, ref_e - 4 * kj, ref_e - 10 * kj, ref_e - 18 * kj, ref_e - 24 * kj],
            _adduct_atoms(),
            adduct_e,
        )
        run.run()

        saddles = pot_folder.ReactionFolder.open(step_dir, doc).write_species()
        check("one verified barrierless saddle recorded",
              len(saddles) == 1
              and saddles[0].kind == "barrierless"
              and saddles[0].verified is True
              and saddles[0].job is None
              and saddles[0].imaginary is None
              and saddles[0].barrier_kj == 0.0
              and saddles[0].height_kj == 0.0,
              f"saddles={saddles}")

        report = pot_folder.ReactionFolder.open(step_dir, doc).status()
        cand_row = report.counts["candidates"][0]
        saddle_lines = report.saddle_lines()
        check("pot status reports candidate stage 'barrierless', 0 guesses, and _ts_text 'barrierless'",
              cand_row["stage"] == "barrierless"
              and cand_row["guesses"] == 0
              and _pot_step._ts_text(cand_row) == "barrierless",
              f"cand_row={cand_row}")
        check("pot status saddle line prints 'barrierless'",
              len(saddle_lines) == 1 and "barrierless" in saddle_lines[0],
              f"saddle_lines={saddle_lines}")

        summary = pot_folder.ReactionFolder.open(step_dir, doc).species()
        non_start = [row for row in summary["species"] if not row["is_start"]]
        check("species.json records barrierless edge and reachable adduct at 0.0 kJ/mol",
              len(summary["edges"]) == 1
              and summary["edges"][0]["kind"] == "barrierless"
              and summary["edges"][0]["height_kj"] == 0.0
              and len(non_start) == 1
              and non_start[0]["reachable"] is True
              and non_start[0]["min_height_kj"] == 0.0,
              f"edges={summary['edges']} non_start={non_start}")

        _add_downstream_pt_saddle(step_dir, adduct_e, hemi_e, pt_ts_e)
        pot_folder.ReactionFolder.open(step_dir, doc).write_species()

        pot_target.store_pot_target(pot_dir, smiles="NC(O)")
        graph = pot_graph.PotGraph.load(pot_dir)
        fdoc = pot_frontier.pot_frontier(graph)
        open_rows = [r for r in fdoc["frontier"] if r["status"] == "open"]
        check("pot frontier marks adduct (0.0) and downstream hemiaminal (35.0) open",
              len(open_rows) == 2
              and sorted(r["height_kj"] for r in open_rows) == [0.0, 35.0],
              f"open_rows={[(r['smiles'], r['height_kj'], r['status']) for r in open_rows]}")

        matched = pot_target.query_pot_target(graph)["target_species"]
        check("pot target marks downstream hemiaminal connected at 35.0 kJ/mol",
              len(matched) == 1
              and matched[0]["connected"] is True
              and abs(matched[0]["route_height_kj"] - 35.0) < 0.2,
              f"matched={matched}")

        rdoc = pot_route.find_pot_routes(graph, pot_dir, matched[0]["species_id"])
        steps = rdoc["routes"][0]["segments"][0]["steps"]
        rendered = "\n".join(_pot_lines.route_lines(rdoc))
        check("pot route connects via barrierless step then TS step",
              rdoc["connected"] is True
              and len(steps) == 2
              and steps[0]["kind"] == "barrierless"
              and abs(steps[0]["ts_above_start_kj"]) < 1e-6
              and steps[1]["kind"] == "grid"
              and abs(rdoc["routes"][0]["headline_kj"] - 35.0) < 0.2,
              f"steps={steps}")
        check("pot route text labels barrierless step clearly without 'imag ?'",
              "barrierless" in rendered and "imag ?" not in rendered
              and "imag -950.0 cm-1" in rendered,
              f"rendered:\n{rendered}")

        shifted_ref = pot_records.Reference(
            level="GFN2-xTB", solvent="water",
            partners=[
                {"label": "A", "job": "partners/A", "source": "rigid",
                 "identity": "idA2", "energy_eh": (adduct_e - 10 * kj) / 2},
                {"label": "B", "job": "partners/B", "source": "rigid",
                 "identity": "idB2", "energy_eh": (adduct_e - 10 * kj) / 2},
            ],
            energy_eh=adduct_e - 10 * kj,
        )
        pot_records.remeasure_grids(step_dir, shifted_ref)
        remeasured = pot_records.grid_saddle(step_dir, grid["name"])
        check("remeasure_grids updates barrierless height_kj, barrier_kj, and rc_energy_eh",
              remeasured is not None
              and abs(remeasured["height_kj"] - 10.0) < 1e-3
              and abs(remeasured["barrier_kj"] - 10.0) < 1e-3
              and abs(remeasured["rc_energy_eh"] - (adduct_e - 10 * kj)) < 1e-9,
              f"remeasured={remeasured}")


def test_non_reactive_or_uphill_scan_records_no_barrierless_edge():
    print("\nbarrierless: unchanged connectivity or uphill scan records no edge")
    from chemchi.core import pot_records, pot_runtime, pot_step_route
    from chemchi.core.units import EH_TO_KJ_PER_MOL

    ref_e = -10.0
    kj = 1.0 / EH_TO_KJ_PER_MOL

    cases = [
        ("minimised endpoint relaxes back to reactants (no bond change)",
         [ref_e, ref_e - 4 * kj, ref_e - 10 * kj, ref_e - 15 * kj, ref_e - 20 * kj],
         _reactant_atoms(), ref_e - 21 * kj),
        ("scan rises above 5 kJ/mol tolerance without a saddle",
         [ref_e, ref_e + 12 * kj, ref_e + 8 * kj, ref_e - 5 * kj, ref_e - 15 * kj],
         _adduct_atoms(), ref_e - 16 * kj),
        ("minimised endpoint energy jumps above 5 kJ/mol tolerance",
         [ref_e, ref_e - 2 * kj, ref_e - 5 * kj, ref_e - 8 * kj, ref_e - 10 * kj],
         _adduct_atoms(), ref_e + 12 * kj),
    ]

    for label, scan_energies, min_atoms, min_energy in cases:
        with tempfile.TemporaryDirectory() as tmp:
            step_dir = Path(tmp) / "step"
            doc, _grid = _setup_bimolecular_step(step_dir, ref_energy_eh=ref_e)
            plan = pot_records.read_plan(step_dir)
            assert plan is not None
            run = pot_step_route._RouteRun(pot_step_route.RouteInputs(
                arm=pot_runtime.Arm(None, {}),
                tree=step_dir, env={}, document=doc, plan=plan,
                binaries={"xtb": Path("xtb"), "orca": Path("orca")},
                cores=1, no_early_stop=True,
            ))
            run.run_child = _make_fake_xtb_runner(  # type: ignore[method-assign]
                scan_energies, min_atoms, min_energy)
            # Suppress OptTS for the uphill case (simulating no saddle found).
            run._full_stage = lambda *_a, **_k: (None, False)  # type: ignore[method-assign]
            run.run()
            saddles = pot_records.read_saddles(step_dir)
            check(f"no barrierless edge when {label}",
                  len(saddles) == 0, f"saddles={saddles}")


TESTS = [
    "test_barrierless_endpoint_detection",
    "test_downhill_scan_records_barrierless_edge_and_connects_downstream",
    "test_non_reactive_or_uphill_scan_records_no_barrierless_edge",
]

BLACK_BOX_TESTS: list[str] = []


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
