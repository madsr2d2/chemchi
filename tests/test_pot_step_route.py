"""The explore route and TS stage: routes, saddles, guesses, IRCs,
crest searches, docking outcomes and the table they report."""
import math
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    child_environment,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    without_guess_dedup,
    record_section,
    write_grid_section,
    pool_record_doc,
    BENCH_IRC_OUT,
    BENCH_MAPPED_ETHANE_354,
    BENCH_TS_MODE,
    CREST_CONFORMERS_XYZ,
    CREST_DONE_LOG,
    CREST_HEAD,
    CREST_KILLED_LOG,
    CREST_RUNNING_LOG,
    DONE,
    MODE_FREQS,
    MODE_VECTORS,
    RING_BOAT,
    RING_CHAIR,
    SELECT_ATOMS,
    WATER_XYZ,
    XTBOPT_RINGS,
    XTB_BANNER,
    XTB_FAIL_LOG,
    XTB_OPT_LOG,
    _CHANGES_SHAPES,
    _CONVERGED,
    _CYCLE,
    _HYDRIDE_EC,
    _MAXITER_TEXT,
    _OPT_FREQ,
    _RADIUS_C,
    _RADIUS_H,
    _Tree,
    _barrier_jobs,
    _built_once,
    _change_jobs,
    _crest_copies_prepared,
    _crest_plan,
    _cursor_row_key,
    _derive,
    _derive_job,
    _displace_job,
    _explore_binaries,
    _explore_chain_env,
    _explore_entry,
    _flexible_route_folder,
    _explore_folder,
    _fake_orca,
    _fake_program,
    _finish_scan,
    _finished_one_crest,
    _finished_supplied_search,
    _first_pass_over,
    _follows_pass_tree,
    _freq_job,
    _freqs,
    _geom_lines,
    _given_reaction_route,
    _hydride_set,
    _normal_modes,
    _one_candidate,
    _one_molecule_flexible_folder,
    _one_molecule_route_prepared,
    _one_molecule_ts,
    _opt,
    _plan_folder,
    _plan_two_flexible,
    _pool_atoms,
    _pool_document,
    _prepare_crest,
    _propose_enumerate,
    _proton_entry,
    _push_lengths,
    _push_lines,
    _route_env,
    _route_folder,
    _route_plan,
    _route_plan_run,
    _route_prepare,
    _bridged_h_atoms,
    _hh_pair_atoms,
    _route_saddle,
    _route_table_folder,
    _route_ts,
    _scan,
    _screen_folder,
    _select_jobs,
    _settle,
    _smiles_run,
    _stamp,
    _until,
    _water_job,
    _with_prepared_crest,
    bench_arm_standins,
    bench_frame,
    bench_irc10,
    bench_opt,
    bench_pair_at,
    bench_pair_atoms,
    bench_ts,
    pot_step_route,
    multilayer_job,
    new_smiles_job,
    one_molecule_plan,
    partner_drafts,
    route_xtb,
    run_json,
    run_chemchi,
    screen_env,
    screen_standin,
    xtbopt_frame,
    candidates_doc,
    plan_doc,
    reference_doc,
    write_candidates_doc,
    write_plan_doc,
)


def bench_neb_below_its_ts(prepared, job, images):
    """Give a prepared TS job an NEB-TS output whose MEP trajectory's last
    image has `images[-1]` Eh, as a real NEB-TS prints before the TS
    optimisation that follows it (#342). The job's final single point stays
    the TS's."""
    from pathlib import Path

    job = Path(prepared) / job
    atoms = bench_pair_atoms(2.10)
    body = "".join(f"{element} {x:.6f} {y:.6f} {z:.6f}\n"
                   for element, x, y, z in atoms)
    (job / "job_MEP_trj.xyz").write_text("".join(
        f"{len(atoms)}\nE {energy:.6f} image {index}\n{body}"
        for index, energy in enumerate(images)))
    output = (job / "job.out").read_text()
    if "job_MEP_trj.xyz" in output:
        return
    (job / "job.out").write_text(
        "Optim.  Iteration  CI   E(CI)-E(0)   max(|Fp|)   RMS(Fp)    dS"
        "     max(|FCI|)   RMS(FCI)\n"
        "  LBFGS    14      4    0.064973    0.020692   0.001725  24.0491"
        "    0.017823    0.002398\n"
        "Current trajectory will be written to      .... job_MEP_trj.xyz\n"
        + output)



def _explore_docker(root, atoms):
    """The docking job's prepared output: one guest at `atoms`."""
    from pathlib import Path

    job = Path(root)
    job.mkdir(parents=True, exist_ok=True)
    frame = bench_frame(atoms, "2 Eopt=-10.0100000000 (Eh) "
                                "Einter=-5.000000 (kcal/mol)")
    (job / "job.docker.xyz").write_text(bench_frame(atoms, "-10.0100000000"))
    (job / "job.docker.struc1.all.optimized.xyz").write_text(frame)
    (job / "job.docker.struc1.all.preoptimized.xyz").write_text(frame)
    (job / "job.out").write_text(
        "Number of structures read from file  1\n"
        "Docking approach                     independent\n"
        "All preoptimized structures saved to:      "
        "job.docker.struc1.all.preoptimized.xyz\n"
        "All optimized structures saved to  :      "
        "job.docker.struc1.all.optimized.xyz\n"
        "LOWEST INTERACTION ENERGY: -5.000000 kcal/mol (structure 2)\n"
        "The lowest energy structure was 1, with energy -10.010000.\n"
        "Docked structures saved to    job.docker.xyz\n"
        "                             ****ORCA TERMINATED NORMALLY****\n")
    return job


def _explore_ts_outputs(prepared, rank, second=True, ts_energy=-74.99,  # noqa: PLR0913
                        imaginary=-150.0, barriered=True, product=None,
                        ec="ec-1", rc=None):
    """The stand-in outputs of one Candidate's TS tier: the NEB-TS, its IRC,
    and the two endpoints, as `bench_arm_prepare` writes them. `product`
    gives the PC's geometry and `rc` the RC's when the set needs its own."""
    from pathlib import Path

    base = Path(prepared) / f"c{rank}" / ec
    atoms = bench_pair_atoms(1.52)
    modes = (tuple(imaginary) if isinstance(imaginary, (tuple, list))
             else (imaginary,))
    amplitudes = {index: BENCH_TS_MODE[6]
                  for index in range(6, 6 + len(modes))}
    bench_ts(prepared, f"c{rank}/{ec}/ts",
              atoms, imaginary=modes, amplitudes=amplitudes,
              energy=ts_energy)
    # A real NEB-TS's path peaks near its TS and ends far below it, so a reading
    # that takes a job's last row is wrong here too (#344).
    bench_neb_below_its_ts(prepared, f"c{rank}/{ec}/ts",
                            (ts_energy - 0.03, ts_energy, ts_energy - 0.05))
    (base / "ts" / "job.hess").write_text(
        "$hessian\n  3\n  0.1 0.0 0.0\n  0.0 0.1 0.0\n  0.0 0.0 0.1\n$end\n")
    bench_irc10(prepared, f"c{rank}/{ec}/ts/irc",
                 (2.10, 2.00, 1.90, 1.80, 1.60, 1.40, 1.20, 1.00), pair=(0, 5))
    bench_opt(prepared, f"c{rank}/{ec}/ts/RC",
               rc or bench_pair_atoms(2.10))
    pc = list(product or bench_pair_atoms(1.52))
    if second and product is None:
        pc[1], pc[2] = ("H", 0.0, 0.45, 0.0), ("H", 0.0, -0.45, 0.0)
    bench_opt(prepared, f"c{rank}/{ec}/ts/PC", pc)



def _explore_target(second=True, broken=False):
    """The Target complex's geometry: the carbons at a bond's length, and --
    when the set forms H1-H2 too -- those two hydrogens together. With
    `broken`, H2 also leaves C0: two hydrogens bond and one C-H bond breaks."""
    atoms = list(bench_pair_atoms(1.40))
    if second:
        atoms[1], atoms[2] = ("H", 0.0, 0.45, 0.0), ("H", 0.0, -0.45, 0.0)
    if broken:
        atoms[1], atoms[2] = ("H", 0.0, 0.9, 0.0), ("H", 0.0, 1.7, 0.0)
    return atoms


def _explore_ts_folder(root, items, source=None):
    """A Reaction folder ready for `--ts`: the screen run, the push run, and
    each item's TS outputs. `items` carries `second`, `broken`, `target`,
    `push`, and optional `ts` (ts_energy, imaginary) per Candidate."""
    entries = []
    for item in items:
        entry = _explore_entry(item.get("second", True), f"c{item['rank']}")
        if item.get("broken"):
            entry["bonds"].append({"atoms": [1, 3], "state": "broken"})
        entries.append({**item, "entry": entry})
    folder, prepared_entries = _explore_folder(root, entries, None, source=source)
    prepared = root / "prepared"
    _explore_docker(prepared / "dock", bench_pair_atoms(2.00))
    for item in prepared_entries:
        base = f"c{item['rank']}/ec-1"
        atoms = bench_pair_atoms(2.00)
        bench_opt(prepared, f"{base}/opt", atoms)
        for step in range(1, 6):
            bench_opt(prepared, f"{base}/align/s{step}", atoms)
        bench_opt(prepared, f"{base}/aligned-constrained", atoms)
        bench_opt(prepared, f"{base}/aligned", atoms,
                   energy=item.get("aligned_energy", -75.0))
        for step in range(1, 7):
            bench_opt(prepared, f"{base}/push/s{step}", atoms,
                       energy=-75.0 + item["push"][step - 1])
        bench_opt(prepared, f"{base}/target", item["target"])
    standins = bench_arm_standins(root)
    screen = screen_standin(root, {
        "C|0|0": {"energy": -15.0}, "CC|0|0": {"energy": -30.0},
        "CCO|0|0": {"energy": -29.84}})
    with screen_env(root):
        pot_step_route(root, folder, "--screen", "--solvent", "none",
                 "--xtb", str(screen), "--cores", "1")
    with _explore_chain_env(root, folder, prepared):
        pot_step_route(root, folder, "--push", *_explore_binaries(root, standins),
                 "--cores", "1")
    for item in prepared_entries:
        if item.get("ts"):
            _explore_ts_outputs(prepared, item["rank"],
                                item.get("second", True), **item["ts"])
            modes = item["ts"].get("imaginary", -150.0)
            first = modes[0] if isinstance(modes, (tuple, list)) else modes
            if float(first) < 0:
                # A NEB-TS that fails the gate is followed by the push
                # fallback. Without this output the stand-in would exit with
                # no output, and the chain would name the fallback crashed
                # (#321) rather than failing its gate.
                bench_ts(prepared, f"c{item['rank']}/ec-1/push/ts",
                          bench_pair_atoms(1.52), imaginary=(-20.0,))
    return folder, prepared, standins


import contextlib
import json
import os
import subprocess
import sys
import tempfile
from chemchi.core import pot_records as exrecords, pot_step_route as exroute, pot_status as exstatus
from chemchi.core import pot_runtime as exruntime
from chemchi.core import pot_shared as exshared
from chemchi.core.units import EH_TO_KJ_PER_MOL

_NUMFREQ_INPUT = "! B97-3c NumFreq\n* xyz 0 1\nO 0 0 0\n*\n"


_NUMFREQ_OUT = (
    "                           ORCA NUMERICAL FREQUENCIES\n"
    "Number of displacements        ... 5 - 0\n"
    "\t<< Calculating gradient on displaced geometry   3 (of 5) >>\n"
    "\t<< Calculating gradient on displaced geometry   1 (of 5) >>\n"
    "\t<< Calculating gradient on displaced geometry   2 (of 5) >>\n"
)


def _multilayer_share_job(root, stem, vector, qm_spec="{5:7}", qm_line="5 6 7",  # noqa: PLR0913
                          n_atoms=8):
    """A QM/XTB frequency job whose mode 0 is `vector` (coordinate-major, as
    ORCA prints it) and whose log printed only a three-atom QM block."""
    d = root / stem
    d.mkdir(parents=True)
    (d / "job.inp").write_text(
        "! QM/XTB r2SCAN-3c Opt Freq PAL8\n%maxcore 4000\n%qmmm\n"
        f"  QMAtoms {qm_spec} end\n  Charge_Total 0\n  Mult_Total 1\nend\n"
        "* xyzfile 0 1 start.xyz\n")
    (d / "start.xyz").write_text(
        f"{n_atoms}\nstart\n" + "".join(f"C {i * 1.5:.1f} 0.0 0.0\n" for i in range(n_atoms)))
    # ORCA prints one frequency per mode, three per atom: the fixture gives
    # the block exactly as many as the printed mode has coordinates.
    n_freqs = len(vector)
    (d / "job.out").write_text(
        f"QM1 Subsystem                    ...  {qm_line}\n"
        "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
        "  O      0.000000    0.000000    0.000000\n"
        "  H      0.960000    0.000000    0.000000\n"
        "  H     -0.240000    0.930000    0.000000\n"
        "\n" + _freqs([-500.0] + [float(i) for i in range(1, n_freqs)])
        + _normal_modes({0: vector}) + DONE + "\n")
    return d


def _neb_ts_fixture(root):
    """The `derive --neb-ts` fixture: a converged reactant and product (their
    latest printed geometries are `_coords(1/10)` and `_coords(3/10)`), a
    finished scan whose input already carries a `%neb` block, and a
    like-template of the same system with one too."""
    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    for name, cycles in (("reactant", 1), ("product", 3)):
        d = root / name
        d.mkdir()
        (d / "job.inp").write_text("! XTB Opt\n* xyz 0 1\n" + G + "*\n")
        (d / "job.out").write_text(_opt(cycles, [-80.0] * cycles) + _CONVERGED + "\n"
                                   + DONE + "\n")
    scan = root / "scan"
    scan.mkdir()
    (scan / "job.inp").write_text(
        "! XTB Opt\n%neb\n  NEB_End_XYZFile \"old.xyz\"\nend\n%geom\n  Scan\n"
        "    B 0 1 = 1.0, 2.0, 3\n  end\n  MaxIter 200\nend\n* xyz 0 1\n" + G + "*\n")
    (scan / "job.out").write_text(_scan([(1.0, -80.000), (1.5, -79.990), (2.0, -79.995)]))
    template = root / "template"
    template.mkdir()
    (template / "job.inp").write_text(
        "! XTB NEB-TS\n%neb\n  NEB_End_XYZFile \"other.xyz\"\n  NImages 8\nend\n"
        "* xyz 0 1\n" + G + "*\n")
    return G


def _proton_irc_ends():
    """The c9 reactant and product geometries: C0-H1 and no C0-C5 at one
    end, C0-C5 and C5-H1 with no C0-H1 at the other."""
    reactant = bench_pair_at(3.00)
    product = bench_pair_at(1.52)
    product[1] = ("H", 2.20, 0.0, 0.0)
    return reactant, product


def _proton_route_prepare(root, folder, plan, modes):
    """The ORCA and xtb outputs the c9 grid needs, with IRC ends that match
    the c9 set."""

    prepared = _route_prepare(root, folder, plan, modes)
    reactant, product = _proton_irc_ends()
    for grid in plan["grids"]:
        name = exshared.scan_folder_name(grid)
        irc = prepared / "grids" / name / "irc"
        irc.mkdir(parents=True, exist_ok=True)
        (irc / "job.out").write_text(BENCH_IRC_OUT)
        (irc / "job_IRC_F_trj.xyz").write_text(
            bench_frame(product, "IRC forward")
            + bench_frame(reactant, "IRC forward"))
        (irc / "job_IRC_B_trj.xyz").write_text(
            bench_frame(reactant, "IRC backward")
            + bench_frame(product, "IRC backward"))
        for side, atoms, energy in (("F", reactant, -20.0),
                                    ("B", product, -20.0)):
            (irc / f"min{side}.xtbopt.xyz").write_text(
                bench_frame(atoms, f"energy: {energy:.10f} gnorm: 0.001"))
    return prepared


_COMBINED_XTB = r'''import json, os, shutil, sys
if "--version" in sys.argv:
    print("   * xtb version 6.7.1 (fake, combined)")
    sys.exit(0)
if "dock" in sys.argv[1:]:
    print("   * xtb-docking algorithm 6.7.1 (fake, combined)", flush=True)
    host = open("host.xyz").read().splitlines()
    guest = open("guest.xyz").read().splitlines()
    atoms = host[2:2 + int(host[0])] + guest[2:2 + int(guest[0])]
    open("final_structures.xyz", "w").write(
        f"{len(atoms)}\n-41.0000000000\n" + "\n".join(atoms) + "\n")
    print("normal termination of xtb", flush=True)
    sys.exit(0)
geometry = next(arg for arg in sys.argv[1:] if arg.endswith(".xyz"))
lines = open(geometry).read().splitlines()
key = lines[1].strip()
results = json.load(open(os.environ["FAKE_XTB_RESULTS"]))
answer = results.get(key, {"energy": -40.0})
print(f"          :: TOTAL ENERGY               {answer['energy']} Eh", flush=True)
if answer.get("converged", True):
    print("GEOMETRY OPTIMIZATION CONVERGED", flush=True)
count = int(lines[0])
open("xtbopt.xyz", "w").write(f"{count}\n\n" + "\n".join(lines[2:2 + count]) + "\n")
print("normal termination of xtb", flush=True)
sys.exit(0)
'''


def _combined_xtb(root, results):
    from pathlib import Path

    script = Path(root) / "combined-xtb"
    script.write_text(f"#!{sys.executable}\n" + _COMBINED_XTB)
    script.chmod(0o755)
    (Path(root) / "combined-results.json").write_text(json.dumps(results))
    return script


@contextlib.contextmanager
def _combined_env(root):
    from pathlib import Path

    saved = {key: os.environ.get(key)
             for key in ("FAKE_XTB_RESULTS", "FAKE_XTB_CALLS")}
    os.environ["FAKE_XTB_RESULTS"] = str(Path(root) / "combined-results.json")
    os.environ["FAKE_XTB_CALLS"] = str(Path(root) / "combined-calls.log")
    try:
        yield Path(root) / "combined-calls.log"
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _a_second_tier_leaves_the_folder(tier, *flags):
    """Run a writing tier while this process stands in for a live route, and
    return its exit, its output and the files it changed."""
    import hashlib
    from pathlib import Path

    def snapshot(folder):
        return {str(path.relative_to(folder)): hashlib.sha1(path.read_bytes()).hexdigest()
                for path in sorted(Path(folder).rglob("*")) if path.is_file()}

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, standins, xtb = _one_candidate(root)
        exruntime.write_route_pid(folder)
        before = snapshot(folder)
        code, out, err = pot_step_route(root, folder, tier, *flags,
                                  "--orca", str(standins["orca"]),
                                  "--xtb", str(xtb),
                                  "--crest", str(standins["crest"]),
                                  "--cores", "1")
        after = snapshot(folder)
        exruntime.clear_route_pid(folder)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    return code, out + err, changed


def _fixture_searched(root, name, items, source=None, extra=("--ts",)):
    """A shared tree whose real `--ts` (with `extra`) has already run: the
    state a test only reads."""
    def build(where):
        folder, prepared, standins = _explore_ts_folder(where, items, source)
        with _explore_chain_env(where, folder, prepared):
            code, out, err = pot_step_route(where, folder, *extra,
                                      *_explore_binaries(where, standins),
                                      "--cores", "1")
        if code != 0:
            raise AssertionError(
                f"fixture {name}: --ts exited {code}: {(out + err)[:400]}")

    return _built_once(name, build, root)


def _gate_items():
    """One Candidate whose TS hits, and one whose NEB-TS fails the gate. The
    failing one has the higher push peak, so a smaller --top leaves it out."""
    return [
        {"rank": 1, "second": True, "target": _explore_target(True),
         "push": [0.0, 0.004, 0.003, 0.002, 0.001, 0.0005],
         "ts": {"ts_energy": -74.99}},
        {"rank": 2, "second": False, "target": _explore_target(False),
         "push": [0.0, 0.006, 0.004, 0.002, 0.001, 0.0005],
         "ts": {"ts_energy": -74.98, "imaginary": -20.0}},
    ]


def _grid_with_guess(folder, scan, guess=(0, 0), above=False):
    """A finished grid whose bottleneck path gave a guess: the state a
    status or funnel test only reads."""
    import json

    _finish_scan(folder, scan)
    path = folder / "grids" / exshared.scan_folder_name(scan) / "grid.json"
    document = json.loads(path.read_text())
    document["guess"] = list(guess)
    document["guess_energy"] = -20.0
    document["above_ceiling"] = above
    path.write_text(json.dumps(document) + "\n")
    return path


def _push_atoms(path):
    """An .xyz's atoms as (element, x, y, z), read here so a start is measured
    where the test can see it."""
    lines = path.read_text().splitlines()
    count = int(lines[0])
    return [(parts[0], float(parts[1]), float(parts[2]), float(parts[3]))
            for parts in (line.split() for line in lines[2:2 + count])]


def test_barrier_reports_the_electronic_barrier():
    print("\nbarrier prints the forward and reverse electronic barriers of three jobs")
    from chemchi.core.units import EH_TO_KJ_PER_MOL

    ts, rc, pc = -76.100, -76.120, -76.090
    with _Tree() as t:
        _barrier_jobs(t.root, ts=ts, rc=rc, pc=pc)
        forward = (ts - rc) * EH_TO_KJ_PER_MOL
        reverse = (ts - pc) * EH_TO_KJ_PER_MOL
        code, out, err = t.run("barrier", "sp_ts", "sp_rc", "sp_pc")
        check("it exits 0", code == 0, out + err)
        check("the text names the forward barrier and its value",
              "forward" in out and f"{forward:+.2f}" in out, out)
        check("the text names the reverse barrier and its value",
              "reverse" in out and f"{reverse:+.2f}" in out, out)

        code, doc, err = t.json("barrier", "sp_ts", "sp_rc", "sp_pc")
        check("the JSON carries both barriers",
              code == 0 and doc is not None
              and abs(doc["barrier"]["forward_kj_mol"] - forward) < 0.01
              and abs(doc["barrier"]["reverse_kj_mol"] - reverse) < 0.01,
              f"{code} {doc} {err}")
        check("the JSON names the three jobs and their energies",
              doc is not None
              and abs(doc["single_points"]["ts"]["energy_eh"] - ts) < 1e-9
              and abs(doc["single_points"]["rc"]["energy_eh"] - rc) < 1e-9
              and abs(doc["single_points"]["pc"]["energy_eh"] - pc) < 1e-9,
              f"{doc}")


def test_barrier_reports_the_free_energy_barrier():
    print("\nbarrier reports the free-energy barrier, its dH and T*dS")
    from chemchi.core.units import EH_TO_KJ_PER_MOL

    with _Tree() as t:
        _barrier_jobs(t.root, ts=-76.112, rc=-76.126, pc=-76.095)
        _freq_job(t.root, "f_ts", -76.100, [(298.15, 0.020, -76.080, 0.010, -76.090)],
                  freqs=[-500.0, 100.0, 200.0])
        _freq_job(t.root, "f_rc", -76.120, [(298.15, 0.020, -76.101, 0.008, -76.109)])
        _freq_job(t.root, "f_pc", -76.090, [(298.15, 0.020, -76.070, 0.010, -76.080)])
        args = ["barrier", "sp_ts", "sp_rc", "sp_pc",
                "--ts-freq", "f_ts", "--rc-freq", "f_rc", "--pc-freq", "f_pc"]
        code, out, err = t.run(*args)
        check("it exits 0", code == 0, out + err)
        check("the text names the free-energy barrier",
              "G(TS)-G(RC)" in out and "G(TS)-G(PC)" in out, out)
        check("the text names dH and T*dS separately",
              "H(TS)-H(RC)" in out and "T*dS" in out, out)
        check("the text gives the temperature and the standard state, and why it is zero",
              "298.15" in out and "1 atm" in out and "+0.00 kJ/mol" in out
              and "one species" in out, out)

        code, doc, err = t.json(*args)
        # The 1 atm -> 1 M change is dn * RT ln(RT/p); RC, TS and PC are one
        # species each, so dn = 0 and the free-energy barrier is the composite
        # difference alone.
        std = 0.0
        check("the JSON gives the composite forward and reverse free energy",
              code == 0 and doc is not None
              and abs(doc["barrier"]["forward_g_kj_mol"] - (0.013 * EH_TO_KJ_PER_MOL + std)) < 0.1
              and abs(doc["barrier"]["reverse_g_kj_mol"] - (-0.017 * EH_TO_KJ_PER_MOL + std)) < 0.1,
              f"{code} {doc} {err}")
        check("the standard-state term is named",
              doc is not None and abs(doc["barrier"]["standard_state_kj_mol"] - std) < 0.05,
              f"{doc}")
        check("dH and T*dS are the geometry tier's own differences",
              doc is not None
              and abs(doc["barrier"]["forward_h_kj_mol"] - 0.021 * EH_TO_KJ_PER_MOL) < 0.05
              and abs(doc["barrier"]["forward_t_s_kj_mol"] - 0.002 * EH_TO_KJ_PER_MOL) < 0.05
              and abs(doc["barrier"]["reverse_t_s_kj_mol"]) < 0.05,
              f"{doc}")
        check("the temperature is the jobs' own",
              doc is not None and doc["barrier"]["temperature_k"] == 298.15, f"{doc}")
        check("the geometry jobs' own thermochemistry is reported",
              doc is not None
              and abs(doc["geometry"]["ts"]["free_energy_eh"] - (-76.090)) < 1e-9
              and abs(doc["geometry"]["ts"]["enthalpy_eh"] - (-76.080)) < 1e-9
              and abs(doc["geometry"]["ts"]["entropy_term_eh"] - 0.010) < 1e-9
              and abs(doc["geometry"]["ts"]["zpe_eh"] - 0.020) < 1e-9,
              f"{doc}")


def test_barrier_reports_the_wigner_coefficient_and_rates():
    print("\nbarrier reports the Wigner coefficient and both TST rates")
    import math

    from chemchi.core.units import EH_TO_KJ_PER_MOL

    with _Tree() as t:
        _barrier_jobs(t.root, ts=-76.112, rc=-76.126, pc=-76.095)
        _freq_job(t.root, "f_ts", -76.100, [(298.15, 0.020, -76.080, 0.010, -76.090)],
                  freqs=[-500.0, 100.0, 200.0])
        _freq_job(t.root, "f_rc", -76.120, [(298.15, 0.020, -76.101, 0.008, -76.109)])
        _freq_job(t.root, "f_pc", -76.090, [(298.15, 0.020, -76.070, 0.010, -76.080)])
        args = ["barrier", "sp_ts", "sp_rc", "sp_pc",
                "--ts-freq", "f_ts", "--rc-freq", "f_rc", "--pc-freq", "f_pc"]
        code, out, err = t.run(*args)
        check("it exits 0", code == 0, out + err)
        check("the text names the Wigner coefficient",
              "Wigner" in out and "kappa" in out, out)

        code, doc, err = t.json(*args)
        # A 500 cm-1 imaginary mode at 298.15 K, by hand:
        # kappa = 1 + (1/24)(h c nu / k_B T)^2 = 1 + (1/24)(2.4128)^2 = 1.2426
        check("kappa matches the Wigner formula",
              code == 0 and doc is not None
              and abs(doc["barrier"]["wigner_kappa"] - 1.2426) < 0.001,
              f"{code} {doc} {err}")
        check("the TS imaginary frequency is named",
              doc is not None and doc["barrier"]["imaginary_frequency_cm1"] == -500.0,
              f"{doc}")
        # The Eyring rate from the displayed composite barrier, by hand:
        # dG_forward = 0.013 Eh, with no standard-state term between
        # one-species endpoints; k = (k_B T / h) exp(-dG/RT).
        kb, h, r = 1.380649e-23, 6.62607015e-34, 8.314462618
        dg_j = 0.013 * EH_TO_KJ_PER_MOL * 1000.0
        k_uncorrected = kb * 298.15 / h * math.exp(-dg_j / (r * 298.15))
        check("the uncorrected rate is the Eyring rate",
              doc is not None
              and abs(doc["barrier"]["forward_rate_s"] - k_uncorrected) / k_uncorrected < 0.02,
              f"{doc and doc['barrier'].get('forward_rate_s')} vs {k_uncorrected}")
        check("the Wigner rate is kappa times the uncorrected one",
              doc is not None
              and abs(doc["barrier"]["forward_rate_wigner_s"]
                      / doc["barrier"]["forward_rate_s"]
                      - doc["barrier"]["wigner_kappa"]) < 1e-6,
              f"{doc}")
        check("both directions carry both rates",
              doc is not None and doc["barrier"]["reverse_rate_s"] > 0
              and doc["barrier"]["reverse_rate_wigner_s"] > 0, f"{doc}")


def test_barrier_refuses_a_ts_without_one_imaginary_frequency():
    print("\nbarrier refuses a transition state without exactly one imaginary mode")
    with _Tree() as t:
        _barrier_jobs(t.root)
        _freq_job(t.root, "f_rc", -76.120, [(298.15, 0.020, -76.101, 0.008, -76.109)])
        _freq_job(t.root, "f_pc", -76.090, [(298.15, 0.020, -76.070, 0.010, -76.080)])
        # A "TS" whose frequency block has no imaginary mode, and one with two.
        _freq_job(t.root, "f_ts_clean", -76.100, [(298.15, 0.020, -76.080, 0.010, -76.090)],
                  freqs=[100.0, 200.0, 300.0])
        _freq_job(t.root, "f_ts_two", -76.100, [(298.15, 0.020, -76.080, 0.010, -76.090)],
                  freqs=[-500.0, -100.0, 200.0])
        for name in ("f_ts_clean", "f_ts_two"):
            code, out, err = t.run("barrier", "sp_ts", "sp_rc", "sp_pc",
                                   "--ts-freq", name, "--rc-freq", "f_rc", "--pc-freq", "f_pc")
            check(f"{name} is refused, saying why",
                  code == 2 and "imaginary" in err, f"{code} {out} {err}")


def test_a_numerical_hessian_job_reports_progress():
    print("\nshow reports a numerical Hessian's displaced-gradient progress, then drops it at the result")
    with _Tree() as t:
        # Local to this test: `_tree`'s job count is pinned by
        # test_ls_lists_every_job_boundedly.
        d = t.root / "numfreq_running"
        d.mkdir()
        (d / "job.inp").write_text(_NUMFREQ_INPUT)
        (d / "job.out").write_text(_NUMFREQ_OUT)
        code, doc, err = run_json(["--root", str(t.root), "--liveness", "mtime", "--no-cache",
                                "show", "numfreq_running", "--json"])
        check("the job's report carries the count, the total and report schema 7",
              code == 0 and doc.get("schema") == 1 and doc["job"]["schema"] == 7
              and doc["job"]["hessian_done"] == 3 and doc["job"]["hessian_total"] == 5,
              err or str(doc.get("job", {}).get("hessian_done")))
        code, out, err = run_chemchi(["--root", str(t.root), "--liveness", "mtime", "--no-cache",
                                   "show", "numfreq_running"])
        check("show's text names the gradient count",
              code == 0 and "Hessian    3/5 gradients" in out, out + err)
        code, doc, err = run_json(["--root", str(t.root), "--liveness", "mtime", "--no-cache",
                                "show", "opt_done", "--json"])
        check("a job whose Hessian printed its result carries no progress",
              code == 0 and doc["job"]["hessian_done"] is None
              and doc["job"]["hessian_total"] is None, err)


def test_only_orca_inputs_are_jobs():
    print("\nonly a .inp that reads as ORCA's is a job")
    import tempfile
    from pathlib import Path
    from chemchi.core.discovery import discover, stems_in

    # A `!`/`%`/`*` line is ORCA's; CREST and xtb use `$constrain ... $end`.
    inputs = {
        "orca/job.inp": "! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n",
        "indented/job.inp": "   ! B97-3c SP\n",
        "blockonly/job.inp": "%pal nprocs 4 end\n",
        "commented/job.inp": "# a comment\n$metadyn\n  atoms: 1-3\n$end\n",
        "empty/job.inp": "",
        "crest/fixhost.inp": "$constrain\n  atoms: 1-130\n  force constant=0.05\n$end\n",
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in inputs.items():
            path = root / rel
            path.parent.mkdir(parents=True)
            path.write_text(text)
        labels = [r.label for r in discover(root)]
        check("discover keeps only the three inputs that read as ORCA's",
              labels == ["blockonly", "indented", "orca"], f"{labels}")
        stems = stems_in(root / "crest")
        check("a CREST constraint file is not a stem", stems == [], f"{stems}")
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache", "ls"])
        listed = doc["jobs"] if doc else None
        check("ls lists exactly those three jobs",
              listed is not None and [j["label"] for j in listed] == ["blockonly", "indented", "orca"],
              f"{code} {listed if listed is not None else err}")


def test_ls_lists_every_job_boundedly():
    print("\nls: one line per job, bounded, with a JSON twin")
    with _Tree() as t:
        code, out, err = t.run("ls")
        lines = out.strip().split("\n")
        check("exit 1, because one listed job failed", code == 1, f"{code} {err}")
        check("a header and one line per job", len(lines) == 1 + 10, f"{len(lines)}\n{out}")
        check("the failed job carries its flag", any("broken" in ln and "! failed" in ln for ln in lines), out)
        check("the MaxIter job reads finished with its flag, not converged",
              any("opt_maxiter" in ln and ln.startswith("finished") and "opt_not_converged" in ln
                  for ln in lines), out)
        code, out, err = t.run("ls", "--max-lines", "4")
        lines = out.strip().split("\n")
        check("--max-lines holds, and the cut says so", len(lines) == 4 and "more lines" in lines[-1], out)
        code, doc, err = t.json("ls")
        check("--json parses and carries the schema", doc is not None and doc.get("schema") == 1, err)
        check("without crash lines or criteria per job",
              doc is not None and all("crash_lines" not in j and "criteria" not in j for j in doc["jobs"]))
        code, doc, err = t.json("ls", "--attention")
        check("--attention keeps only flagged jobs",
              doc is not None and doc["jobs"] and all(j["attention"] for j in doc["jobs"]))
        code, doc, err = t.json("ls", "--status", "running")
        check("--status filters", doc is not None and [j["label"] for j in doc["jobs"]] == ["scan_running"],
              f"{doc and [j['label'] for j in doc['jobs']]}")
        code, out, err = t.run("ls", "--status", "bogus")
        check("an unknown status is a usage error", code == 2, err)


def test_ls_prints_labels_an_agent_can_pass_back():
    print("\nls prints labels whole: the label is the handle the other commands take")
    import tempfile
    from pathlib import Path

    label = ("reaction_with_a_long_descriptive_name/geometry_b973c-xtb_with_implicit_solvent"
             "/ts/optts_freq_tight_attempt2")
    saved = os.environ.get("COLUMNS")
    try:
        os.environ["COLUMNS"] = "120"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job_dir = root / label
            job_dir.mkdir(parents=True)
            (job_dir / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nH 0 0 0\n*\n")
            argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
            code, out, err = run_chemchi([*argv, "ls"])
            check("the whole 107-character label is printed", label in out,
                  f"{code} {out[:300]} {err[:200]}")
            check("ls shortens nothing", "…" not in out, out[:300])
            code, out, err = run_chemchi([*argv, "show", label])
            check("show takes the label ls printed", code == 0, f"{code} {out[:200]} {err[:200]}")
    finally:
        if saved is None:
            os.environ.pop("COLUMNS", None)
        else:
            os.environ["COLUMNS"] = saved


def test_freqs_and_its_mode_agree_on_a_starting_hessian():
    print("\nfreqs and freqs --mode agree on an OptTS that stopped at MaxIter (#297)")
    import tempfile
    from pathlib import Path

    # An OptTS with Calc_Hess prints its starting Hessian's frequencies in
    # cycle 1, and none after an optimisation that never converged.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job_dir = root / "ts_maxiter"
        job_dir.mkdir()
        (job_dir / "job.inp").write_text(
            "! B97-3c OptTS Freq\n%geom\n  Calc_Hess true\n  MaxIter 3\nend\n"
            "* xyz 0 1\nO 0 0 0\n*\n")
        cycles = _opt(3, [-80.00, -80.10, -80.20], converged=False).split("\n")
        first = cycles.index(_CYCLE.format(n=2))
        (job_dir / "job.out").write_text(
            "\n".join(cycles[:first]) + "\n"
            + _freqs(MODE_FREQS) + _normal_modes(MODE_VECTORS)
            + "\n".join(cycles[first:]) + _MAXITER_TEXT + "\n" + DONE + "\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "freqs", "ts_maxiter"])
        lines = out.strip().split("\n")
        check("freqs names the block as the starting Hessian's, not the result",
              code in (0, 1) and lines[0] == "no frequencies of the result: the block "
              "printed is the starting Hessian's (cycle 1)"
              and "9 modes (3 zero, 1 imaginary)" in lines[1], f"{code} {out} {err}")
        code, doc, err = run_json([*argv, "freqs", "ts_maxiter"])
        check("and its JSON gives the job no frequencies, naming the cycle",
              doc is not None and doc["imaginary"] is None and doc["n_modes"] is None
              and doc["lowest_real"] is None and doc["freq_cycle"] == 1, f"{doc} {err}")
        code, out, err = run_chemchi([*argv, "freqs", "ts_maxiter", "--mode", "3"])
        check("freqs --mode refuses the same block, saying why",
              code == 2 and "the starting Hessian's (cycle 1), not the result" in err,
              f"{code} {out} {err}")

        done = root / "ts_final"
        done.mkdir()
        (done / "job.inp").write_text(_OPT_FREQ)
        (done / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs(MODE_FREQS) + _normal_modes(MODE_VECTORS) + DONE + "\n")
        code, doc, err = run_json([*argv, "freqs", "ts_final"])
        check("a final block's JSON names no cycle",
              doc is not None and doc["freq_cycle"] is None and doc["n_modes"] == 9,
              f"{doc} {err}")


def test_freqs_mode_reports_the_host_share():
    print("\nfreqs --mode gives a multilayer mode's squared displacement by region")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        n_atoms, qm = 8, {5, 6, 7}
        # QM atoms 5, 6 and 7 move (1, 0, 0); the five host atoms (0.3, 0, 0).
        # Squared: the QM region holds 3.00 of 3.45; by plain length it would
        # hold 3.0 of 4.5, so the two definitions differ by more than 10 points.
        vector = [0.0] * (3 * n_atoms)
        for atom in qm:
            vector[3 * atom] = 1.0
        for atom in range(n_atoms):
            if atom not in qm:
                vector[3 * atom] = 0.3
        squares = [vector[3 * i] ** 2 + vector[3 * i + 1] ** 2 + vector[3 * i + 2] ** 2
                   for i in range(n_atoms)]
        total = sum(squares)
        qm_expected = sum(s for i, s in enumerate(squares) if i in qm) / total
        plain_total = sum(abs(vector[3 * i]) for i in range(n_atoms))
        plain_qm = sum(abs(vector[3 * i]) for i in qm) / plain_total
        check("the fixture separates the squared share from the plain-length one",
              abs(qm_expected - plain_qm) > 0.10,
              f"squared {qm_expected:.4f} plain {plain_qm:.4f}")
        _multilayer_share_job(root, "multi_share", vector)
        # A mode printed only on the QM block: three atoms of the eight-atom
        # system, the shape ORCA prints for a partial Hessian.
        _multilayer_share_job(root, "qm_only", [0.1] * 9)
        # The same with the whole system's xyz gone: the mode is then drawn on
        # the printed three-atom block, which is still not the system. The QM
        # region is put at the end, the middle and the start of the atom list:
        # at the start, nothing left but the input says the system is larger.
        noxyz = {"qm_only_noxyz": ("{5:7}", "5 6 7"),
                 "qm_middle_noxyz": ("{2:4}", "2 3 4"),
                 "qm_first_noxyz": ("{0:2}", "0 1 2")}
        for stem, (spec, line_qm) in noxyz.items():
            (_multilayer_share_job(root, stem, [0.1] * 9, qm_spec=spec, qm_line=line_qm)
             / "start.xyz").unlink()
        # Every atom in the QM region: one region holds the whole mode.
        _multilayer_share_job(root, "all_qm", [0.2] * (3 * n_atoms),
                              qm_spec="{0:7}", qm_line="0 1 2 3 4 5 6 7")
        _displace_job(root)

        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, out, err = run_chemchi([*argv, "freqs", "multi_share", "--mode", "0"])
        line = f"share  QM region {round(qm_expected * 100)} % · host {100 - round(qm_expected * 100)} %"
        check("the text line gives each region's rounded percentage",
              code == 0 and line in out, f"{code} {out} {err}")

        code, doc, err = run_json([*argv, "freqs", "multi_share", "--mode", "0"])
        share = (doc or {}).get("mode", {}).get("share") or {}
        check("--json gives the fractions, summing to one",
              code == 0 and abs(share.get("qm_region", -1) - qm_expected) < 1e-4
              and abs(share.get("qm_region", 0) + share.get("host", 0) - 1) < 1e-4,
              f"{code} {doc} {err}")

        code, out_top, err = run_chemchi([*argv, "freqs", "multi_share", "--mode", "0",
                                       "--top", "1"])
        code2, doc_top, err2 = run_json([*argv, "freqs", "multi_share", "--mode", "0", "--top", "1"])
        check("--top changes the atoms listed, not the share",
              code == code2 == 0 and line in out_top
              and (doc_top or {}).get("mode", {}).get("share") == doc["mode"]["share"]
              and len(doc_top["mode"]["atoms"]) == 1,
              f"{out_top} {doc_top} {err} {err2}")

        code, out, err = run_chemchi([*argv, "freqs", "all_qm", "--mode", "0"])
        code2, doc, err2 = run_json([*argv, "freqs", "all_qm", "--mode", "0"])
        check("a QM region that is every atom takes the whole share",
              code == code2 == 0 and "share  QM region 100 % · host 0 %" in out
              and doc["mode"]["share"] == {"qm_region": 1.0, "host": 0.0},
              f"{out} {doc} {err} {err2}")

        code, out, err = run_chemchi([*argv, "freqs", "modes_all", "--mode", "3"])
        code2, doc, err2 = run_json([*argv, "freqs", "modes_all", "--mode", "3"])
        check("a single-level job has a null share and no share line",
              code == code2 == 0 and "share" not in out
              and doc["mode"]["share"] is None
              and out.strip().endswith("over the largest one's"),
              f"{out} {doc} {err} {err2}")

        code, out, err = run_chemchi([*argv, "freqs", "qm_only", "--mode", "0"])
        code2, doc, err2 = run_json([*argv, "freqs", "qm_only", "--mode", "0"])
        check("a mode printed on the QM block alone has a null share and says why",
              code == code2 == 0 and doc["mode"]["share"] is None
              and "share  not known: the mode is printed on the QM region only" in out,
              f"{out} {doc} {err} {err2}")

        for stem, (spec, _) in noxyz.items():
            code, out, err = run_chemchi([*argv, "freqs", stem, "--mode", "0"])
            code2, doc, err2 = run_json([*argv, "freqs", stem, "--mode", "0"])
            check(f"and so when it is drawn on that block for want of the system's xyz (QMAtoms {spec})",
                  code == code2 == 0 and doc["mode"]["share"] is None
                  and "share  not known: the mode is printed on the QM region only" in out,
                  f"{out} {doc} {err} {err2}")


def test_displace_drafts_a_checked_job():  # noqa: PLR0915
    print("\ndisplace --draft: a new checked job from the displaced geometry, shown in the TUI")
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.core.geometry import read_xyz

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _displace_job(root)
            argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

            product = root / "product"
            code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                       "--draft", str(product)])
            draft_input = ((product / "job.inp").read_text()
                           if (product / "job.inp").exists() else "")
            atoms = read_xyz(product / "job.xyz") if (product / "job.xyz").exists() else None
            atoms_ok = atoms is not None and len(atoms) == 3 and all(
                a[0] == e[0] and all(abs(x - y) < 1e-6 for x, y in zip(a[1:], e[1:]))
                for a, e in zip(atoms, [("O", 0.2418343, 0.0, 0.0),
                                        ("H", 1.16, -0.3333333, 0.0),
                                        ("H", -0.04, 0.93, 0.5)]))
            check("--draft writes job.inp and the displaced job.xyz and reports the check",
                  code == 0 and out.splitlines() == [
                      f"wrote draft {product}: job.inp, job.xyz (3 atoms)",
                      "0 error(s), 0 warning(s) · 3 atoms, 10 electrons, "
                      "charge 0, multiplicity 1"] and atoms_ok,
                  f"{code} {out!r} {err!r} {atoms!r}")

            lines = draft_input.splitlines()
            check("the draft keeps the source's ! line and names the displaced xyz",
                  lines[:1] == ["# chemchi draft: modes_all · cycle 2 · mode 3 "
                                "(-150.00 cm-1) · direction + · amplitude 0.5 Å"]
                  and any(line == "! B97-3c Opt Freq PAL4" for line in lines)
                  and any(line.startswith("* xyzfile 0 1 job.xyz") for line in lines),
                  repr(draft_input))

            kw = root / "product_kw"
            code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                       "--keywords", "! B97-3c TightOpt",
                                       "--draft", str(kw)])
            kw_lines = (kw / "job.inp").read_text().splitlines() if kw.exists() else []
            check("--keywords replaces the draft's ! line",
                  code == 0 and "! B97-3c TightOpt" in kw_lines
                  and not any(line.startswith("! B97-3c Opt Freq") for line in kw_lines),
                  f"{code} {out!r} {err!r} {kw_lines!r}")

            noopt = root / "product_noopt"
            code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                       "--keywords", "! B97-3c Freq",
                                       "--draft", str(noopt)])
            check("a keyword line with no optimizer is refused before writing",
                  code == 2 and "needs an optimization on the ! line" in err
                  and not noopt.exists(),
                  f"{code} {out!r} {err!r}")

            before = (product / "job.inp").read_text()
            code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                       "--draft", str(product)])
            check("an existing draft directory is refused and left untouched",
                  code == 2 and "a draft never goes into an existing directory" in err
                  and (product / "job.inp").read_text() == before,
                  f"{code} {out!r} {err!r}")

            code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                       "-o", str(root / "x.xyz"), "--draft", str(root / "y")])
            check("-o and --draft are a mutually exclusive pair",
                  code == 2 and not (root / "x.xyz").exists() and not (root / "y").exists(),
                  f"{code} {out!r} {err!r}")

            code, doc, err = run_json([*argv, "displace", "modes_all", "--mode", "3",
                                    "--no-focus", "--draft", str(root / "product_json")])
            check("--json reports the mode, atoms and the draft block",
                  code == 0 and doc is not None and doc.get("schema") == 1
                  and doc.get("mode") == {"index": 3, "cm1": -150.0}
                  and doc.get("direction") == "+" and doc.get("amplitude") == 0.5
                  and len(doc.get("atoms", [])) == 3
                  and doc.get("written") == str(root / "product_json" / "job.xyz")
                  and doc.get("draft") == {
                      "directory": str(root / "product_json"),
                      "input": str(root / "product_json" / "job.inp"),
                      "warnings": [],
                      "inhess": None,
                      "check": {"errors": [], "warnings": []},
                      "focus_queued": False},
                  f"{code} {doc} {err}")

            bad = root / "modes_bad"
            bad.mkdir()
            (bad / "job.inp").write_text("! B97-3c Opt Freq\n* xyz 0 2\nO 0 0 0\n*\n")
            (bad / "job.out").write_text(
                _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
                + _freqs(MODE_FREQS) + _normal_modes(MODE_VECTORS) + DONE + "\n")
            bad_product = root / "bad_product"
            code, out, err = run_chemchi([*argv, "displace", "modes_bad", "--mode", "3",
                                       "--draft", str(bad_product)])
            check("a draft whose input fails the check is kept and exits 1",
                  code == 1 and (bad_product / "job.inp").is_file()
                  and (bad_product / "job.xyz").is_file()
                  and "error: 10 electrons cannot have multiplicity 2: "
                      "it needs an odd number" in out,
                  f"{code} {out!r} {err!r}")

            steer.write_json(steer.view_path(), {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": str(root.resolve()), "updated_unix_s": _time.time(),
                "job": None, "geometry": None, "mode": None, "focus": None,
            })
            focus_path = steer.focus_path(os.getpid())
            focus_path.unlink(missing_ok=True)
            code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                       "--no-focus", "--draft", str(root / "product_nofocus")])
            check("--no-focus writes no focus request",
                  code == 0 and not focus_path.exists(),
                  f"{code} {out!r} {err!r}")

            code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                       "--draft", str(root / "product_focus")])
            focus = steer.read_json(focus_path)
            check("a live TUI whose root holds the draft is asked to show it",
                  code == 0
                  and out.splitlines()[-1] == f"queued for the TUI (pid {os.getpid()})"
                  and focus is not None
                  and focus["file"] == str((root / "product_focus" / "job.inp").resolve()),
                  f"{code} {out!r} {err!r} {focus}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_compare_reports_the_rmsd_and_movers():  # noqa: PLR0915
    print("\ncompare: the RMSD, the max displacement and the atoms that moved most")
    import tempfile
    from pathlib import Path

    def geo_job(root, name, atoms):
        d = root / name
        d.mkdir()
        (d / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n"
                                   + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms)
                                   + "*\n")
        (d / "job.out").write_text(
            "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
            + "".join(f"  {el}  {x:.6f}  {y:.6f}  {z:.6f}\n" for el, x, y, z in atoms)
            + "FINAL SINGLE POINT ENERGY     -76.000000000000\n"
            + "                             ****ORCA TERMINATED NORMALLY****\n")
        return d

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        geo_job(root, "a", [("O", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0), ("H", 0.0, 1.0, 0.0)])
        geo_job(root, "b", [("O", 0.0, 0.0, 0.0), ("H", 1.0, 1.0, 0.0), ("H", 0.0, 1.0, 0.0)])
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "compare", "a", "b"])
        check("compare prints the RMSD, the max displacement and the top movers",
              code == 0 and "RMSD 0.5774 Å" in out and "max 1.0000 Å at atom 1 H" in out
              and "1.0000" in out,
              f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*argv, "compare", "a", "b"])
        check("--json carries the RMSD, the max and the movers",
              code == 0 and doc is not None and abs(doc["rmsd"] - 0.5774) < 1e-4
              and doc["max"] == 1.0
              and doc["atoms"] == [{"atom": 1, "element": "H", "displacement": 1.0},
                                   {"atom": 0, "element": "O", "displacement": 0.0},
                                   {"atom": 2, "element": "H", "displacement": 0.0}]
              and doc["a"]["label"] == "a" and doc["b"]["label"] == "b",
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([*argv, "compare", "a", "b", "--top", "1"])
        check("--top bounds the movers",
              code == 0 and "atom 0" not in out and "atom 1" in out,
              f"{code} {out!r} {err!r}")

        b_atoms = [("O", 0.0, 0.0, 0.0), ("H", 1.0, 1.0, 0.0), ("H", 0.0, 1.0, 0.0)]

        def write_xyz(path, atoms):
            path.write_text(f"{len(atoms)}\nfile side\n"
                            + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms))
            return path

        def molfile(atoms, second=None):
            def record(atoms):
                lines = ["file side", "  chemchi", "",
                         f"{len(atoms):3d}{0:3d}  0  0  0  0  0  0  0  0999 V2000"]
                lines += [f"{x:10.4f}{y:10.4f}{z:10.4f} {el:<3} 0  0  0  0  0  0  0  0  0  0  0  0"
                          for el, x, y, z in atoms]
                lines.append("M  END")
                return "\n".join(lines)
            text = record(atoms) + "\n$$$$\n"
            return text + (record(second) + "\n$$$$\n" if second is not None else "")

        b_xyz = write_xyz(root / "b.xyz", b_atoms)

        code_jj, job_text, err_jj = run_chemchi([*argv, "compare", "a", "b"])
        code_af, af_text, err_af = run_chemchi([*argv, "compare", "a", str(b_xyz)])
        code_fa, fa_text, err_fa = run_chemchi([*argv, "compare", str(b_xyz), "a"])
        check("a structure file as either side reports the job's RMSD and movers",
              code_jj == code_af == code_fa == 0
              and af_text.splitlines()[1:] == job_text.splitlines()[1:]
              and fa_text.splitlines()[1:] == job_text.splitlines()[1:],
              f"{code_jj}/{code_af}/{code_fa} {job_text!r} {af_text!r} {fa_text!r} "
              f"{err_jj!r} {err_af!r} {err_fa!r}")
        header = af_text.splitlines()[0] if af_text else ""
        check("the header names the file once, with no cycle/step parenthetical",
              header.endswith(f" vs {b_xyz}")
              and af_text.count(str(b_xyz)) == 1 and f"{b_xyz} (" not in af_text,
              f"{af_text!r}")

        code_jj, job_doc, err_jj = run_json([*argv, "compare", "a", "b"])
        code_af, af_doc, err_af = run_json([*argv, "compare", "a", str(b_xyz)])
        check("--json keeps the document's keys and gives a file side a file's point",
              code_jj == code_af == 0 and af_doc is not None
              and set(af_doc) == {"schema", "a", "b", "rmsd", "max", "atoms"}
              and af_doc["schema"] == 1
              and af_doc["a"] == job_doc["a"]
              and af_doc["b"] == {"label": str(b_xyz),
                                  "point": {"scan_step": None, "cycle": 0,
                                            "energy_eh": None, "energy_label": None,
                                            "source": str(b_xyz)}}
              and af_doc["rmsd"] == job_doc["rmsd"] and af_doc["max"] == job_doc["max"]
              and af_doc["atoms"] == job_doc["atoms"],
              f"{code_jj}/{code_af} {af_doc} {job_doc} {err_jj!r} {err_af!r}")

        code_ff, ff_text, err_ff = run_chemchi([*argv, "compare", str(b_xyz), str(b_xyz)])
        check("compare FILE FILE works with two .xyz sides",
              code_ff == 0 and "RMSD 0.0000 Å" in ff_text
              and ff_text.splitlines()[0] == f"{b_xyz} vs {b_xyz}",
              f"{code_ff} {ff_text!r} {err_ff!r}")

        b_mol = root / "b.mol"
        b_mol.write_text(molfile(b_atoms))
        b_sdf = root / "b.sdf"
        b_sdf.write_text(molfile(b_atoms, second=[("O", 0.0, 0.0, 0.0),
                                                  ("H", 1.0, 0.0, 0.0)]))
        code_mol, mol_doc, err_mol = run_json([*argv, "compare", "a", str(b_mol)])
        code_sdf, sdf_doc, err_sdf = run_json([*argv, "compare", "a", str(b_sdf)])
        check("a V2000 .mol or .sdf side is read, taking the sdf's first record",
              code_mol == code_sdf == 0 and mol_doc is not None and sdf_doc is not None
              and mol_doc["rmsd"] == job_doc["rmsd"] == sdf_doc["rmsd"]
              and mol_doc["b"]["point"]["source"] == str(b_mol)
              and sdf_doc["b"]["point"]["source"] == str(b_sdf)
              and len(sdf_doc["atoms"]) == 3 and sdf_doc["max"] == 1.0,
              f"{code_mol}/{code_sdf} {mol_doc} {sdf_doc} {err_mol!r} {err_sdf!r}")

        code_mm, mm_text, err_mm = run_chemchi([*argv, "compare", str(b_mol), str(b_sdf)])
        check("compare FILE FILE works with two V2000 molfile sides",
              code_mm == 0 and mm_text.splitlines()[0] == f"{b_mol} vs {b_sdf}"
              and mm_text.splitlines()[1:] == ff_text.splitlines()[1:],
              f"{code_mm} {mm_text!r} {err_mm!r} {ff_text!r}")

        geo_job(root, "c", [("O", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0)])
        code, out, err = run_chemchi([*argv, "compare", "a", "c"])
        check("a mismatched atom count is refused, with both counts",
              code == 2 and "3 atoms" in err and "2 atoms" in err, f"{code} {out!r} {err!r}")

        c_xyz = write_xyz(root / "c.xyz", [("O", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0)])
        code, out, err = run_chemchi([*argv, "compare", "a", str(c_xyz)])
        check("a mismatched atom count names the file as the mismatched side",
              code == 2 and "3 atoms" in err and "2 atoms" in err
              and str(c_xyz) in err and "a has 3 atoms" in err,
              f"{code} {out!r} {err!r}")

        wrong = []
        for flag in ("--a-cycle", "--a-step", "--a-point",
                     "--b-cycle", "--b-step", "--b-point"):
            sides = [str(b_xyz), "b"] if flag.startswith("--a-") else ["a", str(b_xyz)]
            code, out, err = run_chemchi([*argv, "compare", *sides, flag, "0"])
            if not (code == 2 and flag in err and str(b_xyz) in err):
                wrong.append((flag, code, out, err))
        check("a file side refuses every cycle/step/point selection, naming the flag and the file",
              not wrong, f"{wrong}")

        code, out, err = run_chemchi([*argv, "compare", "a", str(b_xyz), "--a-cycle", "9"])
        check("a selection on a job side still resolves through the job",
              code == 2 and "cycle 9" in err and "structure file" not in err,
              f"{code} {out!r} {err!r}")

        garbage = root / "garbage.xyz"
        garbage.write_text("not an xyz file\n")
        code, out, err = run_chemchi([*argv, "compare", "a", str(garbage)])
        check("an unreadable structure file keeps today's resolution error",
              code == 2 and err == f"chemchi: {garbage.resolve()} is not a job's input or log\n",
              f"{code} {out!r} {err!r}")

        txt = write_xyz(root / "b.txt", b_atoms)
        code, out, err = run_chemchi([*argv, "compare", "a", str(txt)])
        check("only the structure suffixes are read: a readable .txt is not a file side",
              code == 2 and err == f"chemchi: {txt.resolve()} is not a job's input or log\n",
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi(["compare", "--help"])
        check("compare --help says either side may be a job or a structure file",
              code == 0 and out.count("structure file") == 2, f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "compare", "a", "b", "--a-cycle", "9"])
        check("a side can name a geometry the job does not hold",
              code == 2 and "cycle 9" in err, f"{code} {out!r} {err!r}")


def test_geom_atoms_prints_a_subset():
    print("\ngeom --atoms prints only the atoms named, by ORCA's numbers")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        _water_job(Path(tmp))
        argv = ["--root", tmp, "--liveness", "mtime", "--no-cache"]
        multilayer_job(Path(tmp) / "tree")
        margv = ["--root", str(Path(tmp) / "tree"), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "geom", "water", "--atoms", "0,2"])
        lines = out.strip().split("\n")
        check("--atoms keeps only the atoms named, still as XYZ",
              code == 0 and len(lines) == 4 and lines[0] == "2"
              and lines[1].endswith(" · atoms 0,2"),
              f"{code} {(out + err)!r}")

        check("the rows are the atoms selected, in geometry order",
              len(lines) > 3 and lines[2].startswith("O ") and lines[3].startswith("H "),
              f"{lines!r}")

        code, doc, err = run_json([*argv, "geom", "water", "--atoms", "0:1"])
        check("--json adds their ORCA indices",
              doc is not None and doc["indices"] == [0, 1] and doc["region"] == "all"
              and len(doc["atoms"]) == 2,
              f"{code} {doc} {err}")

        code, doc, err = run_json([*argv, "geom", "water", "--atoms", "5"])
        check("an atom outside the geometry is refused with its size",
              code == 2 and "atom 5 is out of range: the geometry has 3 atoms (0-2)" in err,
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([*argv, "geom", "water"])
        lines = out.strip().split("\n")
        code_j, doc, err_j = run_json([*argv, "geom", "water"])
        check("without --atoms the whole geometry and no indices key",
              code == 0 and len(lines) == 5 and lines[0] == "3"
              and code_j == 0 and doc is not None and "indices" not in doc,
              f"{code}/{code_j} {len(lines)} {doc} {err} {err_j}")

        code, doc, err = run_json([*margv, "geom", "multi", "--region", "qm", "--atoms", "0,6:7"])
        check("with --region qm, --atoms keeps those of them in the QM region",
              doc is not None and doc["indices"] == [6, 7] and doc["region"] == "qm"
              and len(doc["atoms"]) == 2,
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([*margv, "geom", "multi", "--region", "qm", "--atoms", "0"])
        check("--atoms that names no QM atom is refused",
              code == 2 and "none of the atoms 0 is in the QM region" in err,
              f"{code} {(out + err)!r}")


def test_wait_reports_without_blocking():
    print("\nwait --report: one poll, one line per job, never blocks or exits 4")
    import tempfile
    import time as _time
    from pathlib import Path

    with _Tree() as t:
        started = _time.monotonic()
        code, out, err = t.run("wait", "scan_running", "scan_done", "--report",
                               "--interval", "30")
        elapsed = _time.monotonic() - started
        lines = out.strip().split("\n")
        check("--report returns at once with one line per job, exit 0",
              code == 0 and elapsed < 5 and len(lines) == 2
              and any("scan_running" in line for line in lines)
              and any("scan_done" in line for line in lines),
              f"{code} {elapsed:.2f}s {out!r} {err!r}")

        code, doc, err = t.json("wait", "scan_running", "scan_done", "--report",
                                "--interval", "30")
        check("its document is exactly until/met/jobs, met empty and until null",
              code == 0 and doc is not None
              and set(doc) == {"schema", "until", "met", "jobs"}
              and doc["until"] is None and doc["met"] == []
              and {j["label"] for j in doc["jobs"]} == {"scan_running", "scan_done"},
              f"{code} {doc} {err}")

        code, out, err = t.run("wait", "scan_running", "scan_done", "--report",
                               "--until", "done")
        running_line = next(line for line in out.splitlines() if "scan_running" in line)
        done_line = next(line for line in out.splitlines() if "scan_done" in line)
        check("--report --until says on each line whether that job meets it, exit 0",
              code == 0 and "does not meet --until done" in running_line
              and "meets --until done" in done_line,
              f"{code} {out!r} {err!r}")
        code, doc, err = t.json("wait", "scan_running", "scan_done", "--report",
                                "--until", "done")
        check("and `met` holds only the finished job",
              code == 0 and doc is not None and doc["met"] == ["scan_done"]
              and doc["until"] == "done", f"{code} {doc} {err}")

        code, out, err = t.run("wait", "broken", "--report")
        check("--report on a failed job exits 1", code == 1, f"{code} {out!r} {err!r}")
        code, out, err = t.run("wait", "scan_running")
        check("neither --until nor --report exits 2", code == 2, f"{code} {out!r} {err!r}")
        code, out, err = t.run("wait", "scan_running", "--report", "--until", "change")
        check("--report --until change exits 2: one poll cannot see a change",
              code == 2 and "change" in err and "--report" in err,
              f"{code} {out!r} {err!r}")

    with tempfile.TemporaryDirectory(prefix="chemchi_report_crest_") as tmp:
        root = Path(tmp)
        search = root / "search"
        search.mkdir()
        (search / "crest.out").write_text(CREST_RUNNING_LOG)
        (search / "mol.xyz").write_text(WATER_XYZ)
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                   "wait", "search", "--report"])
        check("a running CREST search's report line carries its stage and MTD progress",
              code == 0 and "MTD iteration 2" in out and "MTDs" in out,
              f"{code} {out!r} {err!r}")


def test_input_reports_the_setup():
    print("\ninput: solvation, QM/active groups, constraints and the Hessian source")
    import tempfile
    from pathlib import Path
    atoms = ("O 0 0 0\nH 0 0 1\nH 0 1 0\nH 1 0 0\n")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "setup"
        d.mkdir()
        (d / "job.inp").write_text(
            "! QM/XTB B97-3c ddCOSMO(Water) OptTS Freq TightSCF\n"
            "%qmmm\n"
            "QMATOMS { 0 1 }\n"
            "ActiveAtoms { 0 1 2 3 }\n"
            "END\n"
            "%geom\n"
            "  Constraints\n"
            "    { C 0:1 C }\n"
            "  end\n"
            "  Calc_Hess true\n"
            "end\n"
            "* xyz 0 1\n" + atoms + "*\n")
        code, doc, err = run_json(["--root", str(d), "--liveness", "mtime", "--no-cache",
                                "input", str(d), "--json"])
        check("the solvation model and the solvent in its parentheses",
              doc is not None
              and doc["input"]["solvation"] == {"model": "ddCOSMO", "solvent": "Water"},
              f"{doc} {err}")
        check("the QM/active groups under their canonical names",
              doc is not None
              and doc["input"]["regions"] == {"QMAtoms": [0, 1], "ActiveAtoms": [0, 1, 2, 3]},
              f"{doc} {err}")
        check("the constraint is the range it freezes",
              doc is not None and doc["input"]["constraints"] == [[0, 1]], f"{doc} {err}")
        check("a Calc_Hess seed is named as such",
              doc is not None and doc["input"]["hessian"] == {"kind": "Calc_Hess", "value": True},
              f"{doc} {err}")
        code, out, err = run_chemchi(["--root", str(d), "--liveness", "mtime", "--no-cache",
                                   "input", str(d)])
        check("the text shows the same facts",
              code == 0 and "ddCOSMO(Water)" in out and "frozen" in out
              and "Calc_Hess" in out, out + err)

        second = Path(tmp) / "inhess"
        second.mkdir()
        (second / "job.inp").write_text(
            "! QM/XTB B97-3c OptTS Freq\n"
            "%geom\n"
            "  inhess Read\n"
            '  InHessName "job.hess"\n'
            "end\n"
            "* xyz 0 1\n" + atoms + "*\n")
        code, doc, err = run_json(["--root", str(second), "--liveness", "mtime", "--no-cache",
                                "input", str(second), "--json"])
        check("an inhess read reports its mode and its InHessName file",
              doc is not None
              and doc["input"]["hessian"] == {"kind": "inhess", "mode": "Read", "file": "job.hess"},
              f"{doc} {err}")


def test_notes_prints_the_leading_comments():
    print("\nnotes: the input's own comments before its first keyword")
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as root:
        base = Path(root)
        B = "! B97-3c Opt\n* xyz 0 1\nO 0 0 0\nO 1.4 0 0\n*\n"
        for name, text in (("n", "# Ring-closure TS search\n# QM region: atoms 0:5\n" + B),
                           ("gap", "\n# Ring-closure TS search\n\n#   seed: scan step 7\n" + B),
                           ("bare", B)):
            (base / name).mkdir()
            (base / name / "job.inp").write_text(text)
        (base / "noinp").mkdir()
        (base / "noinp" / "job.out").write_text("x\n")
        argv = ["--root", root, "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "notes", "n"])
        check("the comments come back without their #, in order",
              code == 0 and out == "Ring-closure TS search\nQM region: atoms 0:5\n",
              f"{code} {out!r} {err}")
        code, doc, err = run_json([*argv, "notes", "n"])
        check("the JSON names the input file and carries the same notes",
              doc is not None and doc["input"] == "job.inp"
              and doc["notes"] == "Ring-closure TS search\nQM region: atoms 0:5",
              f"{doc} {err}")
        code, doc, err = run_json([*argv, "notes", "gap"])
        check("a blank line between comments is kept",
              doc is not None and doc["notes"] == "Ring-closure TS search\n\nseed: scan step 7",
              f"{doc} {err}")
        code, out, err = run_chemchi([*argv, "notes", "bare"])
        check("an input with no leading comments says so",
              code == 0 and out == "job.inp: no leading notes\n",
              f"{code} {out!r} {err}")
        (base / "cj").mkdir()
        (base / "cj" / "job.toml").write_text(
            '# chemchi crest job: src · conformer 1\ninput = "job.xyz"\n'
            'runtype = "imtd-gc"\n')
        (base / "cj" / "job.xyz").write_text("2\n\nO 0 0 0\nH 0.96 0 0\n")
        (base / "xj").mkdir()
        (base / "xj" / "job.xtb").write_text("# a cheap pre-optimisation\nxtb job.xyz --opt\n")
        (base / "xj" / "job.xyz").write_text("2\n\nO 0 0 0\nH 0.96 0 0\n")
        code, out, err = run_chemchi([*argv, "notes", "cj"])
        check("a CREST job.toml's leading comments come back too",
              code == 0 and out == "chemchi crest job: src · conformer 1\n",
              f"{code} {out!r} {err}")
        code, doc, err = run_json([*argv, "notes", "cj"])
        check("and the JSON names job.toml",
              doc is not None and doc["input"] == "job.toml"
              and doc["notes"] == "chemchi crest job: src · conformer 1",
              f"{doc} {err}")
        code, out, err = run_chemchi([*argv, "notes", "xj"])
        check("an xtb job's leading comments come back too",
              code == 0 and out == "a cheap pre-optimisation\n",
              f"{code} {out!r} {err}")

        code, out, err = run_chemchi([*argv, "notes", "noinp"])
        check("a job with no readable input is refused with exit 2",
              code == 2 and "no readable input" in err,
              f"{code} {out!r} {err}")


def test_a_full_history_names_its_oldest_geometry_kept():
    print("\npast the kept history, the baseline is named the oldest geometry kept")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.core.parser import HISTORY_LEN
    from chemchi.core.units import EH_TO_KJ_PER_MOL
    from chemchi.tui.app import MonitorApp

    n = HISTORY_LEN + 10
    energies = [-80.0 - 0.001 * k for k in range(1, n + 1)]

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(220, 50)) as pilot:
            chart = app.query_one("#chart")
            deadline = _time.monotonic() + 20
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and chart._points) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            await pilot.pause(0.3)
            title = app.query_one("#geometry").border_title
            # The first geometry kept is cycle 11: cycles 1-10 fell out of
            # the history, so the chart plots against cycle 11, not cycle 1.
            de = (energies[-1] - energies[10]) * EH_TO_KJ_PER_MOL
            check("the border names the oldest geometry kept, with the chart's own height",
                  f"· cycle {n} · {energies[-1]:.6f} Eh · {de:+.1f} kJ/mol "
                  "from the oldest geometry kept" in title
                  and "first geometry" not in title, repr(title))
            geom = (steer.current_view() or {}).get("geometry") or {}
            check("and the document names the same baseline",
                  geom.get("dE_from") == "the oldest geometry kept"
                  and round(geom.get("dE_kj_mol") or 0.0, 1) == round(de, 1), f"{geom}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "opt"
        d.mkdir(parents=True)
        (d / "job.inp").write_text("! B97-3c Opt\n%maxcore 1000\n* xyz 0 1\n"
                                   "O 0 0 0\nH 0.96 0 0\nH -0.24 0.93 0\n*\n")
        (d / "job.out").write_text(_opt(n, energies) + "\n" + DONE + "\n")
        asyncio.run(drive(root))


def test_each_job_opens_in_its_defaults():
    print("\nevery job opens in its display defaults, multilayer see-through")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path


    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)) and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            qmx_job = next(j for j in app.jobs if j.label == "qmx")
            water_job = next(j for j in app.jobs if j.label == "water")

            async def show(job):
                app._select_label(job.label)
                deadline = _time.monotonic() + 3
                while pane.session.job is not job and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                await pilot.pause(0.2)

            async def press(key):
                pane.focus()
                await pilot.press(key)
                await pilot.pause(0.2)

            # Qmx carries only an input, but its `%qmmm` block makes it
            # multilayer.
            await show(qmx_job)
            check("the multilayer job opens CPK and see-through",
                  pane.representation == "cpk"
                  and pane.see_through is True
                  and "see-through" in pane.border_title,
                  f"{pane.representation} {pane.see_through} {pane.border_title!r}")

            check("the multilayer job opens with atom labels off", pane.show_labels is False,
                  f"{pane.show_labels}")
            await press("l")
            check("l turns the atom labels on until the next job", pane.show_labels is True,
                  f"{pane.show_labels}")

            await press("x")
            await press("v")
            check("x and v change it until the next job: see-through off, vdW",
                  pane.see_through is False and pane.representation == "vdw",
                  f"{pane.see_through} {pane.representation}")

            await show(water_job)
            check("the single-level job opens CPK without see-through",
                  pane.representation == "cpk"
                  and pane.see_through is False,
                  f"{pane.representation} {pane.see_through} {pane.border_title!r}")

            check("the single-level job opens with atom labels off again", pane.show_labels is False,
                  f"{pane.show_labels}")

            await show(qmx_job)
            check("and going back to the multilayer job restores its defaults",
                  pane.see_through is True and pane.representation == "cpk",
                  f"{pane.see_through} {pane.representation} {pane.border_title!r}")

            check("and the defaults include atom labels off again", pane.show_labels is False,
                  f"{pane.show_labels}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        qmx = root / "qmx"
        qmx.mkdir(parents=True)
        atoms_text = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)
        (qmx / "job.inp").write_text(
            "! QM/XTB B97-3c\n%qmmm\n  QMAtoms {0:3} end\n  Charge_Total 0\n"
            "  Mult_Total 1\nend\n* xyz 0 1\n" + atoms_text + "*\n")
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_deleting_a_job_removes_its_row_live():  # noqa: PLR0915
    print("\ndeleting a job's directory drops its row and bookkeeping on the "
          "next scan, moves the selection to its neighbour and clears the "
          "panes")
    import asyncio
    import shutil
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            geometry = app.query_one("#geometry")

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.status_known for j in app.jobs))
            await pilot.pause(0.3)
            keys = lambda: [row.key.value for row in table.ordered_rows]

            app._select_label("two")
            await pilot.pause(0.2)
            check("the panes show the job about to be deleted",
                  app.selected_label == "two" and geometry.border_subtitle == "two",
                  f"{app.selected_label!r} {geometry.border_subtitle!r}")

            shutil.rmtree(root / "two")
            app.refresh_all()
            await until(lambda: "two" not in [j.label for j in app.jobs])
            await pilot.pause(0.2)

            check("the deleted job leaves the list and its row, and the panes "
                  "move to its neighbour rather than keep drawing it",
                  [j.label for j in app.jobs] == ["one", "three"]
                  and "two" not in keys()
                  and app.selected_label == "one"
                  and geometry.border_subtitle == "one",
                  f"{[j.label for j in app.jobs]} {keys()} "
                  f"{app.selected_label!r} {geometry.border_subtitle!r}")
            check("the deleted job's record and status fact are dropped",
                  app.jobs_list.status_fact("two") is None,
                  f"{app.jobs_list.status_fact('two')!r}")
            check("the old id-keyed report and cache-offset maps are gone",
                  not hasattr(app, "_reports") and not hasattr(app, "_cached_offsets"),
                  f"{hasattr(app, '_reports')} {hasattr(app, '_cached_offsets')}")

            app._select_label("three")
            await pilot.pause(0.1)
            (root / "one" / "job.inp").unlink()  # the directory survives
            app.refresh_all()
            await until(lambda: "one" not in [j.label for j in app.jobs])
            await pilot.pause(0.2)
            check("deleting another job's input removes it while its "
                  "directory may stay, and leaves the selection where it was",
                  app.selected_label == "three" and geometry.border_subtitle == "three",
                  f"{app.selected_label!r} {geometry.border_subtitle!r}")

            shutil.rmtree(root / "three")
            app.refresh_all()
            await until(lambda: not app.jobs)
            await pilot.pause(0.2)
            check("deleting the last job leaves the placeholder, not stale geometry",
                  app.jobs == [] and app.selected_label is None
                  and geometry.border_subtitle == ""
                  and app._rendered_text.get("summary") == "No job selected",
                  f"{app.jobs} {app.selected_label!r} "
                  f"{geometry.border_subtitle!r} "
                  f"{app._rendered_text.get('summary')!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name in ("one", "two", "three"):
                _water_job(root, name)
            # The first Job's files are the newest, so the list opens on
            # "one" as this test's neighbour rule expects; what it asserts is
            # unchanged.
            stamp = _time.time()
            for n, name in enumerate(("one", "two", "three")):
                for path in (root / name).glob("*"):
                    os.utime(path, (stamp - n, stamp - n))
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_b_does_not_leave_the_agents_mode_running():
    print("\nb stops a mode the agent started when no mode ran before the focus")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            cli = lambda *a: run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", *a])
            title = lambda: geometry.border_title

            async def until(cond, seconds):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.1)
                return cond()

            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)
                       and geometry.session.job is not None
                       and geometry.session.job.label == "modes_all") and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            code, out, err = cli("focus", "modes_all", "--atoms", "1,0", "--mode", "5",
                                 "--timeout", "0")
            check("focus starts the agent's mode 5 on the selected atoms",
                  code == 0 and await until(
                      lambda: geometry.mode_index == 5 and geometry.session.selection == (1, 0), 3),
                  f"{code} {geometry.mode_index} {geometry.session.selection} {out!r} {err!r}")

            await pilot.press("b")
            await pilot.pause(0.4)
            check("b stops the agent's mode: no mode, no selection, no cm-1 in the title",
                  geometry.mode_index is None and geometry.session.selection == ()
                  and "cm-1" not in title(),
                  f"{geometry.mode_index} {geometry.session.selection} {title()!r}")

            geometry.focus()
            await pilot.press("i")
            await pilot.pause(0.2)
            person = geometry.mode_index
            code, out, err = cli("focus", "modes_all", "--mode", "5", "--timeout", "0")
            check("with the person's own mode 3 running, focus starts mode 5",
                  person == 3 and code == 0 and await until(
                      lambda: geometry.mode_index == 5, 3),
                  f"{person} {code} {geometry.mode_index} {out!r} {err!r}")

            await pilot.press("b")
            await pilot.pause(0.4)
            check("b returns to the person's own mode 3, title and all",
                  geometry.mode_index == 3
                  and "mode 3 -150.0 cm-1 (1/1)" in title(),
                  f"{geometry.mode_index} {title()!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            job_dir = root / "modes_all"
            job_dir.mkdir()
            (job_dir / "job.inp").write_text(_OPT_FREQ)
            (job_dir / "job.out").write_text(
                _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
                + _freqs(MODE_FREQS) + _normal_modes(MODE_VECTORS) + DONE + "\n")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_edit_sets_an_angle():
    print("\nedit: set an angle about its vertex, with the refusals that matter")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    RING2 = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 0.75, 1.3, 0.0),
             ("H", 2.0, -0.9, 0.0)]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        out = root / "out"
        out.mkdir()
        for name, atoms in (("f", F), ("r", RING2)):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(
                "! B97-3c Opt\n* xyz 0 1\n"
                + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms) + "*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out_text, err = run_chemchi([*argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                                        "-o", str(out / "a.xyz")])
        check("setting an angle names the value, the moved side and the contact",
              code == 0 and out_text.splitlines() == [
                  "set angle 0-1-3 to 90.0° (was 116.6°)",
                  "moved 2 of 5 atoms, the 3 side; --move 0 moves the other 2",
                  "closest new contact: 2 H-3 O 2.003 Å",
                  f"wrote {out / 'a.xyz'} (5 atoms)"],
              f"{code} {(out_text + err)!r}")

        atoms = read_xyz(out / "a.xyz")
        check("the angle is set without changing the arm's bond lengths",
              atoms is not None and (atoms[3][0],) + tuple(round(v, 6) for v in atoms[3][1:])
              == ("O", 1.5, 1.118034, 0.0),
              f"{atoms}")

        code, doc, err = run_json([*argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                                "-o", str(out / "b.xyz")])
        check("--json reports the set angle and the side that stayed",
              doc is not None and code == 0
              and doc["edit"] == {"kind": "set-angle", "atoms": [0, 1, 3], "value": 90.0}
              and doc["before"] == 116.5651 and doc["after"] == 90.0
              and doc["fixed_side"] == 2,
              f"{code} {doc} {err}")

        code, out_text, err = run_chemchi([*argv, "edit", "f", "--set-angle", "3", "1", "4", "100",
                                        "-o", str(out / "c.xyz")])
        check("a vertex not bonded to its arm names the bond angle it can set instead",
              code == 2 and "the angle 3-1-4 is not a bond angle: 1 is not bonded to 4 "
                            "(1.50 Å); the bond angle of these atoms is 1-3-4, now 90.0°" in err
              and not (out / "c.xyz").exists(),
              f"{code} {(out_text + err)!r}")

        code, out_text, err = run_chemchi([*argv, "edit", "r", "--set-angle", "0", "1", "3", "100",
                                        "-o", str(out / "d.xyz")])
        check("an angle whose fixed arm is in a ring says so",
              code == 0 and out_text.splitlines()[1]
              == "moved 1 of 4 atoms, the 3 side; the 0 side is in a ring and cannot move",
              f"{code} {(out_text + err)!r}")


def test_edit_drafts_a_job():
    print("\nedit --draft: a new checked job, shown in the person's TUI, in one command")
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import steer

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    G = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("O", 2.1, 1.2, 0.0),
         ("O", 2.1, -1.9, 0.0), ("H", -0.5, 0.9, 0.0), ("H", -0.5, -0.9, 0.0)]

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        # The whole body steers a TUI of this process: its state must not be
        # the person's own.
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name, atoms, chg in (("f", F, 1), ("g", G, 1), ("bad", F, 2)):
                d = root / name
                d.mkdir()
                (d / "job.inp").write_text(
                    f"! B97-3c Opt\n* xyz 0 {chg}\n"
                    + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms) + "*\n")
            argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

            code, out_text, err = run_chemchi([
                *argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                "--draft", str(root / "f_edit1")])
            check("--draft writes the new job, the edit's lines and the check's",
                  code == 0 and out_text.splitlines() == [
                      "set angle 0-1-3 to 90.0° (was 116.6°)",
                      "moved 2 of 5 atoms, the 3 side; --move 0 moves the other 2",
                      "closest new contact: 2 H-3 O 2.003 Å",
                      f"wrote draft {root / 'f_edit1'}: job.inp, job.xyz (5 atoms)",
                      "0 error(s), 0 warning(s) · 5 atoms, 22 electrons, "
                      "charge 0, multiplicity 1"],
                  f"{code} {(out_text + err)!r}")

            draft_input = (root / "f_edit1" / "job.inp").read_text()
            check("the draft's input is the job's, its geometry line pointing at the new XYZ",
                  draft_input == "# chemchi draft: f · input geometry · set angle 0-1-3 to 90.0° "
                                 "(was 116.6°)\n! B97-3c Opt\n* xyzfile 0 1 job.xyz\n",
                  repr(draft_input))

            code, out_text, err = run_chemchi([*argv, "measure", str(root / "f_edit1"), "0", "1", "3"])
            check("the draft measures as a job of its own",
                  code == 0 and out_text.splitlines()[0].startswith(
                      "angle 0-1-3: 90.0° (C-C-O) · f_edit1"),
                  f"{code} {(out_text + err)!r}")

            code, doc, err = run_json([
                *argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                "--draft", str(root / "f_edit2")])
            check("--json reports the draft, its geometry and its check",
                  doc is not None and code == 0
                  and doc["written"] == str(root / "f_edit2" / "job.xyz")
                  and doc["draft"] == {
                      "directory": str(root / "f_edit2"),
                      "input": str(root / "f_edit2" / "job.inp"),
                      "warnings": [],
                      "check": {"errors": [], "warnings": []},
                      "focus_queued": False},
                  f"{code} {doc} {err}")

            code, out_text, err = run_chemchi([
                *argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                "--draft", str(root / "f_edit1")])
            check("an existing draft directory is refused and left untouched",
                  code == 2
                  and "exists: a draft never goes into an existing directory" in err
                  and (root / "f_edit1" / "job.inp").read_text() == draft_input,
                  f"{code} {(out_text + err)!r}")

            code_a, _, err_a = run_chemchi([
                *argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                "-o", "x.xyz", "--draft", "y"])
            code_b, _, err_b = run_chemchi([*argv, "edit", "f", "--set-angle", "0", "1", "3", "90"])
            check("-o and --draft are a required, mutually exclusive pair",
                  code_a == 2 and code_b == 2,
                  f"{code_a} {err_a!r} {code_b} {err_b!r}")

            code, out_text, err = run_chemchi([
                *argv, "edit", "g", "--rotate-bond", "0", "1", "180",
                "--draft", str(root / "g_edit1")])
            check("a refused new bond creates no draft directory",
                  code == 2 and not (root / "g_edit1").exists(),
                  f"{code} {(out_text + err)!r}")

            code, out_text, err = run_chemchi([
                *argv, "edit", "bad", "--set-distance", "0", "1", "2.0",
                "--draft", str(root / "bad_edit1")])
            check("a draft whose input fails the check is kept and exits 1",
                  code == 1 and (root / "bad_edit1" / "job.inp").exists()
                  and "error: 22 electrons cannot have multiplicity 2: "
                      "it needs an odd number" in out_text,
                  f"{code} {(out_text + err)!r}")

            steer.write_json(steer.view_path(), {
                "schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                "root": str(root.resolve()), "updated_unix_s": _time.time(),
                "job": {"label": "f", "file": str(root / "f" / "job.inp")},
                "geometry": {"shown": "input geometry", "following": True, "args": []},
                "atoms_shown": 5, "mode": None,
                "selection": [0, 1, 3],
                "selection_atoms": [{"atom": 0, "element": "C"}, {"atom": 1, "element": "C"},
                                    {"atom": 3, "element": "O"}],
                "measurement": {"kind": "angle", "value": 116.5651, "unit": "degree"},
                "as_measure": f"chemchi measure {root / 'f' / 'job.inp'} 0 1 3",
                "as_xyz": f"chemchi geom {root / 'f' / 'job.inp'}",
                "focus": None,
            })
            code, out_text, err = run_chemchi([
                *argv, "edit", "f", "--set-angle", "0", "1", "3", "90",
                "--draft", str(root / "f_edit3")])
            focus = steer.read_json(steer.focus_path(os.getpid()))
            check("a live TUI whose root holds the draft is asked to show it",
                  code == 0
                  and out_text.splitlines()[-1] == f"queued for the TUI (pid {os.getpid()})"
                  and focus is not None
                  and focus["file"] == str((root / "f_edit3" / "job.inp").resolve())
                  and focus["atoms"] == [0, 1, 3],
                  f"{code} {(out_text + err)!r} {focus}")
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_a_draft_carries_its_provenance_not_its_sources_note():
    print("\nderive: a draft keeps its source's Provenance lines, never its Note (#115)")
    import tempfile
    from pathlib import Path

    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    SOURCE = ("# what the source's job is for\n"
              "# and a second line of it\n"
              "# chemchi draft: parent · cycle 1\n"
              "# chemchi replace: older still\n"
              "! B97-3c Opt\n"
              "# below the keywords, so not header\n"
              "* xyz 0 1\n" + G + "*\n")
    BARE = "! B97-3c Opt\n* xyz 0 1\n" + G + "*\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, body in (("src", SOURCE), ("bare", BARE)):
            (root / name).mkdir()
            (root / name / "job.inp").write_text(body)
        tpl = root / "tpl"
        tpl.mkdir()
        (tpl / "job.inp").write_text("# the template's own note\n# chemchi new: seed.xyz\n"
                                     "! B97-3c Opt\n* xyz 0 1\n" + G + "*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "derive", "src", "--keywords", "! B97-3c Freq",
                                   "--no-focus", "--draft", str(root / "d1")])
        written = (root / "d1" / "job.inp").read_text()
        check("the draft starts with its own Provenance line, the source's two in order, "
              "then the keywords",
              code == 0 and written.splitlines()[:5] == [
                  "# chemchi draft: src · input geometry",
                  "# chemchi draft: parent · cycle 1",
                  "# chemchi replace: older still",
                  "! B97-3c Freq",
                  "# below the keywords, so not header"],
              f"{code} {(out + err)!r} {written!r}")
        check("no Note line of the source survives",
              "what the source's job is for" not in written
              and "a second line of it" not in written,
              repr(written))
        check("a comment below the keywords is not header and stays where it was",
              written.splitlines().index("# below the keywords, so not header")
              == written.splitlines().index("! B97-3c Freq") + 1,
              repr(written))

        code, out, err = run_chemchi([*argv, "notes", str(root / "d1")])
        check("notes prints the Provenance lines, and nothing of the source's Note",
              code == 0 and out == ("chemchi draft: src · input geometry\n"
                                    "chemchi draft: parent · cycle 1\n"
                                    "chemchi replace: older still\n"),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "derive", "src", "--keywords", "! B97-3c Freq",
                                   "--note", "own purpose", "--no-focus",
                                   "--draft", str(root / "d2")])
        written = (root / "d2" / "job.inp").read_text()
        check("--note's line stands after the Provenance lines and before the keywords",
              code == 0 and written.splitlines()[:5] == [
                  "# chemchi draft: src · input geometry",
                  "# chemchi draft: parent · cycle 1",
                  "# chemchi replace: older still",
                  "# own purpose",
                  "! B97-3c Freq"],
              f"{code} {(out + err)!r} {written!r}")
        code, out, err = run_chemchi([*argv, "notes", str(root / "d2")])
        check("notes prints the job's own Note with its Provenance lines",
              code == 0 and out.startswith("chemchi draft: src · input geometry\n")
              and "own purpose\n" in out
              and "what the source's job is for" not in out,
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "derive", "bare", "--keywords", "! B97-3c Freq",
                                   "--note", "parent purpose", "--no-focus",
                                   "--draft", str(root / "p1")])
        code, out, err = run_chemchi([*argv, "derive", str(root / "p1"),
                                   "--keywords", "! B97-3c Opt", "--no-focus",
                                   "--draft", str(root / "p2")])
        lines = (root / "p2" / "job.inp").read_text().splitlines()
        provenance = [line for line in lines if line.startswith("# chemchi draft:")]
        check("a draft of a draft carries two Provenance lines and no parent purpose",
              code == 0 and provenance == ["# chemchi draft: p1 · input geometry, job.xyz",
                                           "# chemchi draft: bare · input geometry"]
              and "parent purpose" not in "\n".join(lines),
              f"{code} {provenance} {lines!r} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "derive", "src", "--like", "tpl",
                                   "--note", "own note", "--no-focus",
                                   "--draft", str(root / "d3")])
        check("--like carries neither the template's nor the source's header, only the new note",
              code == 0 and (root / "d3" / "job.inp").read_text()
              == ("# chemchi draft: src · input geometry · input of tpl\n"
                  "# own note\n! B97-3c Opt\n* xyzfile 0 1 job.xyz\n"),
              f"{code} {(out + err)!r} {(root / 'd3' / 'job.inp').read_text()!r}")


def test_derive_writes_an_neb_ts_job():
    print("\nderive --neb-ts: an NEB-TS job whose end is another job's geometry (#113)")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _neb_ts_fixture(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "derive", "reactant", "--neb-ts", "product",
                                   "--keywords", "! XTB NEB-TS", "--no-focus",
                                   "--draft", str(root / "neb")])
        draft = root / "neb"
        check("exit 0 writes the input, the reactant's XYZ and product.xyz",
              code == 0 and sorted(p.name for p in draft.iterdir())
              == ["job.inp", "job.xyz", "product.xyz"], f"{code} {(out + err)!r}")
        written = (draft / "job.inp").read_text()
        check("exactly one %neb block, naming product.xyz, just before the geometry line",
              written.count("%neb") == 1
              and '%neb\n  NEB_End_XYZFile "product.xyz"\nend\n* xyzfile 0 1 job.xyz' in written,
              repr(written))
        check("the text names the product job and the end file",
              "NEB-TS" in out and "product.xyz" in out and "product" in out, f"{out!r}")
        reactant = read_xyz(draft / "job.xyz")
        product = read_xyz(draft / "product.xyz")
        check("the draft's XYZ is the reactant's addressed geometry, product.xyz the product's",
              reactant is not None and product is not None
              and round(reactant[0][1], 6) == 0.1 and round(product[0][1], 6) == 0.3,
              f"{reactant} {product}")

        code, doc, err = run_json([*argv, "derive", "reactant", "--neb-ts", "product",
                                "--keywords", "! XTB NEB-TS", "--no-focus",
                                "--draft", str(root / "neb_json")])
        check("--json carries the end file and the product job, as --irc carries its own",
              code == 0 and doc is not None
              and doc["draft"]["neb"] == {"end_file": "product.xyz", "job": "product"},
              f"{code} {doc} {err}")
        code, doc, err = run_json([*argv, "ls"])
        check("ls lists the draft as a job of the root",
              code == 0 and "neb" in [j["label"] for j in doc["jobs"]],
              f"{code} {doc} {err}")
        code, out, err = run_chemchi([*argv, "geom", str(draft)])
        check("geom prints the reactant's geometry",
              code == 0 and "  0.10000000 " in out, f"{code} {out!r} {err}")
        code, out, err = run_chemchi([*argv, "check", str(draft)])
        check("check on the draft exits 0: the end file it names is there and is its system",
              code == 0 and "0 error(s)" in out, f"{code} {out!r} {err}")

        code, out, err = run_chemchi([*argv, "derive", "scan", "--step", "3", "--like", "template",
                                   "--neb-ts", "product", "--keywords", "! XTB NEB-TS",
                                   "--no-focus", "--draft", str(root / "like")])
        written = (root / "like" / "job.inp").read_text()
        like_xyz = read_xyz(root / "like" / "job.xyz")
        check("a source or template with a %neb block ends with one block, the new one",
              code == 0 and written.count("%neb") == 1
              and 'NEB_End_XYZFile "product.xyz"' in written
              and "old.xyz" not in written and "other.xyz" not in written,
              f"{code} {(out + err)!r} {written!r}")
        check("--step writes that step's geometry and no Scan block",
              like_xyz is not None and round(like_xyz[0][1], 6) == 2.0
              and "Scan" not in written and "%geom" not in written,
              f"{like_xyz} {written!r}")


def test_derive_neb_ts_refusals():
    print("\nderive --neb-ts: what it refuses, and the NEB run types it accepts (#113)")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        G = _neb_ts_fixture(root)
        # No output: the end's geometry is the one its input carries, so a
        # two-atom product and a scrambled one are exactly that.
        for name, atoms in (("short", "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\n"),
                            ("scrambled", "H 0.0 0.0 0.0\nO 1.06 0.0 0.0\nH -0.14 0.93 0.0\n")):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text("! XTB Opt\n* xyz 0 1\n" + atoms + "*\n")
        still = root / "still"
        still.mkdir()
        (still / "job.inp").write_text("! XTB Opt\n* xyzfile 0 1 nothing.xyz\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        made = 0

        def refuses(label, extra, message):
            nonlocal made
            made += 1
            target = root / f"r{made}"
            code, out, err = run_chemchi([*argv, *extra, "--draft", str(target)])
            check(label, code == 2 and not target.exists() and message in err,
                  f"{code} {out!r} {err!r}")

        refuses("a product of another atom count is refused, naming both",
                ["derive", "reactant", "--neb-ts", "short", "--keywords", "! XTB NEB-TS",
                 "--no-focus"],
                "--neb-ts short: its geometry has 2 atoms and the reactant reactant has 3")
        refuses("an element out of order is refused, naming the first such atom",
                ["derive", "reactant", "--neb-ts", "scrambled", "--keywords", "! XTB NEB-TS",
                 "--no-focus"],
                "--neb-ts scrambled: atom 0 is H there and O in the reactant")
        refuses("a product that is no job is refused",
                ["derive", "reactant", "--neb-ts", "nowhere", "--keywords", "! XTB NEB-TS",
                 "--no-focus"], "no job matches 'nowhere'")
        refuses("a product with no geometry is refused",
                ["derive", "reactant", "--neb-ts", "still", "--keywords", "! XTB NEB-TS",
                 "--no-focus"], "no coordinates printed yet")
        refuses("keywords with no NEB run type are refused",
                ["derive", "reactant", "--neb-ts", "product", "--keywords", "! XTB Opt",
                 "--no-focus"], "an NEB-TS job needs NEB on the ! line")
        # The draft is named after the --like template's input: one named
        # `product.inp` would write its geometry to the end file's name.
        named = root / "named"
        named.mkdir()
        (named / "product.inp").write_text("! XTB NEB-TS\n* xyz 0 1\n" + G + "*\n")
        refuses("a --like template whose input is named product is refused",
                ["derive", "reactant", "--like", "named/product.inp", "--neb-ts", "product",
                 "--no-focus"], "would be product.xyz too")
        refuses("and so is the source's own ! line when --keywords is absent",
                ["derive", "reactant", "--neb-ts", "product", "--no-focus"],
                "an NEB-TS job needs NEB on the ! line")
        refuses("--single-point is refused",
                ["derive", "reactant", "--neb-ts", "product", "--keywords", "! XTB NEB-TS",
                 "--single-point", "--no-focus"], "--neb-ts and --single-point")
        refuses("--irc is refused",
                ["derive", "reactant", "--neb-ts", "product", "--keywords", "! XTB IRC NEB-TS",
                 "--irc", "--no-focus"], "--neb-ts and --irc")
        for flag, values in (("--scan-distance", ["0", "1", "2", "5"]),
                             ("--scan-angle", ["0", "1", "2", "180", "5"]),
                             ("--scan-dihedral", ["0", "1", "2", "3", "180", "5"])):
            refuses(f"{flag} is refused",
                    ["derive", "reactant", "--neb-ts", "product", "--keywords", "! XTB NEB-TS",
                     flag, *values, "--no-focus"], "--neb-ts and a --scan-*")

        seed = (root / "reactant" / "job.inp").read_text()
        code, out, err = run_chemchi([*argv, "derive", "reactant", "--neb-ts", "product",
                                   "--keywords", "! XTB NEB-TS", "--replace", "--yes",
                                   "--no-focus"])
        check("--replace is refused, naming the reason, and the seed is unchanged",
              code == 2 and "not --replace" in err
              and (root / "reactant" / "job.inp").read_text() == seed, f"{code} {out!r} {err!r}")
        code, out, err = run_chemchi([*argv, "derive", "reactant", "--neb-ts", "product",
                                   "--crest", "ancopt", "--method", "gfn2", "--no-focus",
                                   "--draft", str(root / "rcrest")])
        check("--neb-ts with --crest is refused as an ORCA flag",
              code == 2 and "--neb-ts" in err and not (root / "rcrest").exists(),
              f"{code} {out!r} {err!r}")

        accepted = ("NEB", "NEB-CI", "NEB-TS", "ZOOM-NEB-TS", "FAST-NEB-TS")
        results = {}
        for keyword in accepted:
            code, out, err = run_chemchi([*argv, "derive", "reactant", "--neb-ts", "product",
                                       "--keywords", f"! XTB {keyword}", "--no-focus",
                                       "--draft", str(root / f"k-{keyword}")])
            results[keyword] = (code, out, err)
        check("NEB, NEB-CI, NEB-TS, ZOOM-NEB-TS and FAST-NEB-TS are all accepted",
              all(code == 0 and (root / f"k-{keyword}" / "job.inp").is_file()
                  for keyword, (code, _, _) in results.items()),
              f"{ {k: v[0] for k, v in results.items()} }")
        check("and none of those drafts says its keywords run no NEB",
              not any("runs no NEB" in (out + err) for _, out, err in results.values()),
              f"{ {k: (v[1] + v[2]) for k, v in results.items()} }")

        code, out, err = run_chemchi([*argv, "derive", "template", "--neb-ts", "product",
                                   "--no-focus", "--draft", str(root / "k-own")])
        check("a source whose own ! line runs a NEB type needs no --keywords",
              code == 0 and "runs no NEB" not in out, f"{code} {out!r} {err!r}")


def test_derive_neb_ts_warns_about_an_unconverged_end():
    print("\nderive --neb-ts: an end that is not a converged optimisation is warned (#113)")
    import tempfile
    from pathlib import Path


    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"

    def opt_job(root, name, cycles, converged):
        d = root / name
        d.mkdir()
        (d / "job.inp").write_text("! XTB Opt\n* xyz 0 1\n" + G + "*\n")
        tail = (_CONVERGED + "\n") if converged else (_MAXITER_TEXT + "\n")
        (d / "job.out").write_text(_opt(cycles, [-80.0] * cycles) + tail + DONE + "\n")
        return d

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        opt_job(root, "loose_reactant", 1, converged=False)
        opt_job(root, "loose_product", 3, converged=False)
        opt_job(root, "tight_reactant", 1, converged=True)
        opt_job(root, "tight_product", 3, converged=True)
        crest = root / "crest"
        crest.mkdir()
        (crest / "job.toml").write_text('input = "job.xyz"\nruntype = "ancopt"\n'
                                        'method = "gfn2"\n')
        (crest / "job.xyz").write_text("3\n\n" + G)
        (crest / "job.out").write_text(
            CREST_HEAD.split("Version")[0]
            + " Command line input:\n $ crest job.toml\n\n"
            "> Optimized geometry written to crest_opt.xyz\n\n"
            " CREST terminated normally.\n")
        (crest / "crest_opt.xyz").write_text("3\n\n" + G)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "derive", "loose_reactant", "--neb-ts",
                                   "loose_product", "--keywords", "! XTB NEB-TS",
                                   "--no-focus", "--draft", str(root / "loose")])
        warnings = [line for line in out.splitlines() if line.startswith("warning:")]
        check("an unconverged end warns once for the reactant and once for the product, "
              "naming the end and the job, and the draft is still written",
              code == 0 and (root / "loose" / "job.inp").is_file() and len(warnings) == 2
              and "the NEB's reactant loose_reactant is not a converged optimisation" in warnings[0]
              and "the NEB's product loose_product is not a converged optimisation" in warnings[1],
              f"{code} {warnings!r} {err!r}")

        code, out, err = run_chemchi([*argv, "derive", "tight_reactant", "--neb-ts",
                                   "tight_product", "--keywords", "! XTB NEB-TS",
                                   "--no-focus", "--draft", str(root / "tight")])
        check("two converged optimisations give no such warning",
              code == 0 and not any("converged optimisation" in line
                                    for line in out.splitlines()),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "derive", "crest", "--neb-ts", "tight_product",
                                   "--keywords", "! XTB NEB-TS", "--no-focus",
                                   "--draft", str(root / "from_crest")])
        check("neither does a finished CREST job's conformer as the reactant",
              code == 0 and not any("converged optimisation" in line
                                    for line in out.splitlines()),
              f"{code} {out!r} {err!r}")


def test_derive_writes_an_neb_ts_image_count_and_guess():
    print("\nderive --neb-ts: an image count and a TS guess (#170)")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _neb_ts_fixture(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        # The reaction workflow's guess: the reactant's own geometry, saved
        # from `chemchi geom`.
        code, out, err = run_chemchi([*argv, "geom", "reactant"])
        guess = root / "guess.xyz"
        guess.write_text(out)
        code, out, err = run_chemchi([*argv, "derive", "reactant", "--neb-ts", "product",
                                   "--neb-images", "8", "--neb-ts-guess", str(guess),
                                   "--keywords", "! XTB NEB-TS Freq", "--no-focus",
                                   "--draft", str(root / "asked")])
        draft = root / "asked"
        check("exit 0 writes job.inp, the geometries and the copied guess",
              code == 0 and sorted(p.name for p in draft.iterdir())
              == ["job.inp", "job.xyz", "product.xyz", "tsguess.xyz"],
              f"{code} {(out + err)!r}")
        written = (draft / "job.inp").read_text()
        check("the %neb block holds the end file, NImages 8 and TS \"tsguess.xyz\"",
              code == 0 and '%neb\n  NEB_End_XYZFile "product.xyz"\n  NImages 8\n'
                            '  TS "tsguess.xyz"\nend\n* xyzfile 0 1 job.xyz' in written,
              repr(written))
        copied = read_xyz(draft / "tsguess.xyz")
        check("tsguess.xyz holds the guess's first record",
              copied is not None and len(copied) == 3
              and round(copied[0][1], 6) == 0.1, f"{copied}")
        code, out, err = run_chemchi([*argv, "check", str(draft)])
        check("check accepts the draft", code == 0 and "0 error(s)" in out,
              f"{code} {out!r} {err!r}")
        code, doc, err = run_json([*argv, "derive", "reactant", "--neb-ts", "product",
                                "--neb-images", "8", "--neb-ts-guess", str(guess),
                                "--keywords", "! XTB NEB-TS Freq", "--no-focus",
                                "--draft", str(root / "asked_json")])
        check("the draft's JSON neb document is the same one as without the flags",
              code == 0 and doc is not None
              and doc["draft"]["neb"] == {"end_file": "product.xyz", "job": "product"},
              f"{code} {doc} {err}")

        # A hand-written guess: an empty comment line and trailing blank lines.
        handwritten = root / "handwritten.xyz"
        handwritten.write_text("3\n\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n\n\n")
        code, out, err = run_chemchi([*argv, "derive", "reactant", "--neb-ts", "product",
                                   "--neb-ts-guess", str(handwritten),
                                   "--keywords", "! XTB NEB-TS", "--no-focus",
                                   "--draft", str(root / "hand")])
        written = (root / "hand" / "job.inp").read_text()
        check("a hand-written .xyz with an empty comment and trailing blanks is accepted",
              code == 0 and 'TS "tsguess.xyz"' in written and "NImages" not in written
              and (root / "hand" / "tsguess.xyz").is_file(), f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "derive", "reactant", "--neb-ts", "product",
                                   "--neb-images", "6", "--keywords", "! XTB NEB-TS",
                                   "--no-focus", "--draft", str(root / "images_only")])
        written = (root / "images_only" / "job.inp").read_text()
        check("--neb-images alone writes NImages and no TS line",
              code == 0 and "NImages 6" in written and "  TS " not in written
              and not (root / "images_only" / "tsguess.xyz").exists(),
              f"{code} {(out + err)!r} {written!r}")


def test_derive_neb_ts_refuses_a_bad_guess():
    print("\nderive --neb-ts: a guess or image count it refuses (#170)")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        G = _neb_ts_fixture(root)
        (root / "short.xyz").write_text("2\n\nO 0 0 0\nH 1.0 0 0\n")
        (root / "scrambled.xyz").write_text(
            "3\n\nH 0.0 0.0 0.0\nO 1.06 0.0 0.0\nH -0.14 0.93 0.0\n")
        (root / "guess.txt").write_text("3\n\n" + G)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        made = 0

        def refuses(label, extra, message):
            nonlocal made
            made += 1
            target = root / f"g{made}"
            code, out, err = run_chemchi([*argv, *extra, "--draft", str(target)])
            check(label, code == 2 and not target.exists() and message in err,
                  f"{code} {out!r} {err!r}")

        refuses("a guess with another atom count is refused, naming both counts",
                ["derive", "reactant", "--neb-ts", "product", "--neb-ts-guess",
                 str(root / "short.xyz"), "--keywords", "! XTB NEB-TS", "--no-focus"],
                "the guess has 2 atoms and the reactant reactant has 3")
        refuses("a guess whose element order differs is refused",
                ["derive", "reactant", "--neb-ts", "product", "--neb-ts-guess",
                 str(root / "scrambled.xyz"), "--keywords", "! XTB NEB-TS", "--no-focus"],
                "atom 0 is H there and O in the reactant")
        refuses("a guess that does not exist is refused, naming the file",
                ["derive", "reactant", "--neb-ts", "product", "--neb-ts-guess",
                 str(root / "nowhere.xyz"), "--keywords", "! XTB NEB-TS", "--no-focus"],
                "nowhere.xyz: the file does not exist or is not an XYZ file")
        refuses("a guess that is not an .xyz is refused, naming the file",
                ["derive", "reactant", "--neb-ts", "product", "--neb-ts-guess",
                 str(root / "guess.txt"), "--keywords", "! XTB NEB-TS", "--no-focus"],
                "guess.txt: the TS guess must be an .xyz file")
        refuses("--neb-images 0 is refused",
                ["derive", "reactant", "--neb-ts", "product", "--neb-images", "0",
                 "--keywords", "! XTB NEB-TS", "--no-focus"],
                "--neb-images must be 1 or more, got 0")
        refuses("a negative image count is refused",
                ["derive", "reactant", "--neb-ts", "product", "--neb-images", "-2",
                 "--keywords", "! XTB NEB-TS", "--no-focus"],
                "--neb-images must be 1 or more, got -2")
        refuses("--neb-images without --neb-ts is refused, naming --neb-ts",
                ["derive", "reactant", "--neb-images", "8", "--keywords", "! XTB Opt",
                 "--no-focus"], "--neb-ts")
        refuses("--neb-ts-guess without --neb-ts is refused, naming --neb-ts",
                ["derive", "reactant", "--neb-ts-guess", str(root / "short.xyz"),
                 "--keywords", "! XTB Opt", "--no-focus"], "--neb-ts")

        # A --like template named `tsguess` would write its own geometry to the
        # guess's name, so the draft would overwrite it.
        named_guess = root / "named_guess"
        named_guess.mkdir()
        (named_guess / "tsguess.inp").write_text("! XTB NEB-TS\n* xyz 0 1\n" + G + "*\n")
        okay = root / "okay.xyz"
        okay.write_text("3\n\n" + G)
        refuses("a --like template whose input is named tsguess is refused",
                ["derive", "reactant", "--like", "named_guess/tsguess.inp",
                 "--neb-ts", "product", "--neb-ts-guess", str(okay), "--no-focus"],
                "would be tsguess.xyz too")


def test_check_reads_the_neb_ts_guess():
    print("\ncheck: the TS guess a %neb block names (#170)")
    import tempfile
    from pathlib import Path

    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    SMALL = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\n"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cases = {
            "missing": f'! B97-3c NEB-TS\n%neb\n  TS "g.xyz"\nend\n* xyz 0 1\n{G}*\n',
            "count": f'! B97-3c NEB-TS\n%neb\n  TS "g.xyz"\nend\n* xyz 0 1\n{SMALL}*\n',
            "elem": f'! B97-3c NEB-TS\n%neb\n  TS "g.xyz"\nend\n* xyz 0 1\n{G}*\n',
            "ok": f'! B97-3c NEB-TS\n%neb\n  NImages 8\n  TS "g.xyz"\nend\n* xyz 0 1\n{G}*\n',
            "ts_mode": ("! B97-3c OptTS Freq\n%geom\n  TS_Mode {B 0 1}\nend\n"
                        f"* xyz 0 1\n{G}*\n"),
            "no_neb": f"! B97-3c OptTS Freq\n* xyz 0 1\n{G}*\n",
            "inline": ('! B97-3c NEB-TS\n%neb NEB_End_XYZFile "product.xyz" '
                       f'TS "g.xyz" end\n* xyz 0 1\n{SMALL}*\n'),
        }
        for name, body in cases.items():
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(body)
        for name in ("count", "ok", "inline"):
            (root / name / "g.xyz").write_text("3\n\n" + G)
        (root / "elem" / "g.xyz").write_text(
            "3\n\nH 0.0 0.0 0.0\nO 1.06 0.0 0.0\nH -0.14 0.93 0.0\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, doc, err = run_json([*argv, "check", "missing"])
        check("a missing TS guess is an error and check exits 1",
              code == 1 and doc is not None
              and any(f["code"] == "neb_ts_guess" and "does not exist" in f["message"]
                      for f in doc["errors"]), f"{code} {doc} {err}")

        code, doc, err = run_json([*argv, "check", "count"])
        check("a TS guess of another atom count is an error naming both counts",
              code == 1 and doc is not None
              and any(f["code"] == "neb_ts_guess"
                      and f["message"] == "g.xyz: the NEB TS guess has 3 atoms and "
                                          "the input's geometry 2" for f in doc["errors"]),
              f"{code} {doc} {err}")

        code, doc, err = run_json([*argv, "check", "elem"])
        check("an element out of order is an error naming the first such atom",
              code == 1 and doc is not None
              and any(f["code"] == "neb_ts_guess"
                      and f["message"] == "g.xyz: atom 0 is H there and O in the "
                                          "input's geometry" for f in doc["errors"]),
              f"{code} {doc} {err}")

        code, doc, err = run_json([*argv, "check", "ok"])
        check("the same atoms in the same order give no TS-guess finding",
              code == 0 and doc is not None
              and not any(f["code"] == "neb_ts_guess"
                          for f in doc["errors"] + doc["warnings"]),
              f"{code} {doc} {err}")

        for name in ("ts_mode", "no_neb"):
            code, doc, err = run_json([*argv, "check", name])
            check(f"{name}: no TS-guess finding",
                  code == 0 and doc is not None
                  and not any(f["code"] == "neb_ts_guess"
                              for f in doc["errors"] + doc["warnings"]),
                  f"{code} {doc} {err}")

        code, doc, err = run_json([*argv, "check", "inline"])
        check("a TS line beside the block's other settings is read too",
              code == 1 and doc is not None
              and any(f["code"] == "neb_ts_guess"
                      and f["message"] == "g.xyz: the NEB TS guess has 3 atoms and "
                                          "the input's geometry 2" for f in doc["errors"]),
              f"{code} {doc} {err}")


def test_an_irc_from_an_neb_ts_drops_the_neb_block():
    print("\nderive: a draft whose ! line runs no NEB or IRC drops that block")
    import tempfile
    from pathlib import Path

    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        neb = root / "neb"
        neb.mkdir()
        (neb / "job.inp").write_text(
            '! XTB NEB-TS Freq\n%neb\n  NEB_End_XYZFile "product.xyz"\n  NImages 8\n'
            '  TS "tsguess.xyz"\nend\n* xyz 0 1\n' + G + "*\n")
        for name in ("product.xyz", "tsguess.xyz"):
            (neb / name).write_text("3\n\n" + G)
        (neb / "job.hess").write_text("hessian\n")
        (neb / "job.out").write_text("")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "derive", "neb", "--irc", "--keywords",
                                   "! XTB IRC", "--no-focus", "--draft", str(root / "irc")])
        written = (root / "irc" / "job.inp").read_text()
        check("an IRC from an NEB-TS job keeps no %neb block, and says so",
              code == 0 and "%neb" not in written and written.count("%irc") == 1
              and "the source's %neb block was dropped: its keywords run no NEB" in out
              and "product.xyz" not in out + written and "tsguess.xyz" not in out + written,
              f"{code} {out!r} {err!r} {written!r}")
        code, out, err = run_chemchi([*argv, "check", "irc"])
        check("and the IRC draft passes check", code == 0, f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "derive", "irc", "--keywords", "! XTB Opt Freq",
                                   "--inhess", "neb", "--no-focus", "--draft", str(root / "rc")])
        written = (root / "rc" / "job.inp").read_text()
        check("an optimisation from the IRC keeps no %irc block, and says so",
              code == 0 and "%irc" not in written and "Hess_Filename" not in written
              and "the source's %irc block was dropped: its keywords run no IRC" in out,
              f"{code} {out!r} {err!r} {written!r}")
        code, out, err = run_chemchi([*argv, "check", "rc"])
        check("and the optimisation draft passes check", code == 0, f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*argv, "derive", "neb", "--no-focus",
                                   "--draft", str(root / "again")])
        written = (root / "again" / "job.inp").read_text()
        check("a draft whose own ! line still runs the NEB keeps its %neb block",
              written.count("%neb") == 1 and "dropped" not in out,
              f"{code} {out!r} {err!r} {written!r}")


def test_check_reports_an_unbalanced_block():
    print("\ncheck: an end that closes no block, and a block left open")
    import tempfile
    from pathlib import Path

    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cases = {
            "stray": ("! B97-3c Freq\n%maxcore 4000\n\n  MaxIter 200\nend\n"
                      "* xyzfile -1 1 job.xyz\n", "job.xyz"),
            "open_at_star": ("! B97-3c Opt\n%geom\n  MaxIter 9\n* xyz 0 1\n" + G + "*\n", None),
            "open_at_end": ("! B97-3c Opt\n* xyz 0 1\n" + G + "*\n%geom\n  MaxIter 9\n", None),
        }
        for name, (body, xyz) in cases.items():
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(body)
            if xyz:
                (d / "job.xyz").write_text("3\n\n" + G)
            code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                    "check", name])
            check(f"{name}: check exits 1 with an unbalanced_block error",
                  code == 1 and doc is not None
                  and any(f["code"] == "unbalanced_block" for f in doc["errors"]),
                  f"{code} {doc} {err}")
            code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                       "check", name])
            check(f"{name}: the text names the error too",
                  code == 1 and "error: " in out and "no block" in out or "still open" in out,
                  f"{code} {out!r} {err!r}")
            code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                       "run", name, "--dry-run"])
            check(f"{name}: run --dry-run exits 2 and starts nothing",
                  code == 2, f"{code} {out!r} {err!r}")

        balanced = {
            "constraints": ("! B97-3c Opt\n%geom\n  Constraints\n    { C 0:1 C }\n  end\n"
                            "  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\nend\n* xyz 0 1\n"
                            + G + "*\n"),
            "one_line": ("! B97-3c Opt\n%pal nprocs 2 end\n%maxcore 3000\n%moinp \"a.gbw\"\n"
                         "%base \"x\"\n* xyz 0 1\n" + G + "*\n"),
            "upper": "! B97-3c Opt\n%GEOM MaxIter 3 END # done\n* xyz 0 1\n" + G + "*\n",
            "basis": ("! B97-3c Opt\n%basis\n  NewGTO H \"def2-SVP\" end\nend\n* xyz 0 1\n"
                      + G + "*\n"),
            "compound": ("! B97-3c Opt\n%compound\n  New_Step\n    Opt\n  end\nend\n* xyz 0 1\n"
                         + G + "*\n"),
            "after_geom": ("! B97-3c Opt\n* xyz 0 1\n" + G + "*\n%geom\n  MaxIter 9\nend\n"),
            "unknown_block": ("! B97-3c Opt\n%futureblock\n  key value\nend\n* xyz 0 1\n"
                              + G + "*\n"),
            "unknown_setting": "! B97-3c Opt\n%futuresetting 3\n* xyz 0 1\n" + G + "*\n",
            # An `end` on the opener line that closes a list inside the block,
            # not the block: its own `end` comes later (ORCA ran this form).
            "qmmm_opener": ("! QM/XTB B97-3c Opt\n%QMMM QMATOMS {0 1} END\n  Charge_medium 0\n"
                            "  Mult_medium 1\nEND\n* xyz 0 1\n" + G + "*\n"),
            "geom_opener": ("! B97-3c Opt\n%geom Constraints {B 0 1 C} end\n  MaxIter 100\nend\n"
                            "* xyz 0 1\n" + G + "*\n"),
            # A compound script's steps hold their own `!` and `*` lines.
            "compound_steps": ("%compound\n  New_Step\n    ! B97-3c Opt\n    * xyz 0 1\n" + G
                               + "    *\n  Step_End\n  New_Step\n    ! B97-3c Freq\n"
                               "  Step_End\nEnd\n"),
        }
        for name, body in balanced.items():
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(body)
            code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                    "check", name])
            check(f"{name}: no unbalanced_block and the exit code the input earns",
                  doc is not None and not any(f["code"] == "unbalanced_block"
                                              for f in doc["errors"])
                  and code == (1 if doc["errors"] else 0),
                  f"{code} {doc} {err}")

        coords = root / "coords"
        coords.mkdir()
        (coords / "job.inp").write_text(
            "! B97-3c\n%coords\n  CTyp xyz\n  Charge 0\n  Mult 1\n  coords\n" + G + "  end\n"
            "end\n")
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                "check", "coords"])
        check("a %coords geometry with its nested coords ... end is balanced",
              doc is not None and not any(f["code"] == "unbalanced_block"
                                          for f in doc["errors"]),
              f"{code} {doc} {err}")


def test_check_counts_the_seed_hessian_of_an_optimization():
    print("\ncheck: the seed Hessian is counted only when the job optimizes")
    import tempfile
    from pathlib import Path

    G = "* xyz 0 1\nO 0 0 0\nO 1.4 0 0\n*\n"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, body in (
                ("scan", "! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\n"
                         "  Calc_Hess true\nend\n" + G),
                ("recalc", "! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\n"
                           "  Recalc_Hess 5\nend\n" + G),
                ("freq", "! B97-3c NumFreq\n%geom\n  Calc_Hess true\n  NumHess true\nend\n" + G),
                ("tight", "! B97-3c TightOpt NumFreq\n%geom\n  Calc_Hess true\n"
                          "  NumHess true\nend\n" + G)):
            d = root / name
            d.mkdir()
            (d / "job.inp").write_text(body)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "check", "scan"])
        check("a scan that keeps Calc_Hess warns and still exits 0",
              code == 0 and "warning: a relaxed scan keeps Calc_Hess or Recalc_Hess" in out,
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "check", "recalc"])
        check("a scan that keeps Recalc_Hess warns too",
              code == 0 and "warning: a relaxed scan keeps Calc_Hess or Recalc_Hess" in out,
              f"{code} {(out + err)!r}")

        code, doc, err = run_json([*argv, "check", "scan"])
        check("the scan warning has its own code",
              doc is not None and any(w["code"] == "scan_hessian" for w in doc["warnings"]),
              f"{code} {doc} {err}")

        code, doc, err = run_json([*argv, "check", "freq"])
        check("a frequency-only job counts no seed Hessian",
              doc is not None and doc["seed_hessian_displacements"] is None
              and doc["final_hessian_displacements"] == 12 and doc["warnings"] == [],
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([*argv, "check", "freq"])
        check("and its text names no seed",
              code == 0 and "seed about" not in out, f"{code} {(out + err)!r}")

        code, doc, err = run_json([*argv, "check", "tight"])
        check("an optimization with the same %geom counts the seed and the final",
              doc is not None and doc["seed_hessian_displacements"] == 6
              and doc["final_hessian_displacements"] == 12,
              f"{code} {doc} {err}")


def test_select_saves_and_lists_named_groups():
    print("\nselect: named groups live per job under the state directory, never in the job")
    import tempfile
    from pathlib import Path

    old_state = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "jobs"
        root.mkdir()
        sel, _ = _select_jobs(root)
        os.environ["XDG_STATE_HOME"] = str(Path(tmp) / "state")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        try:
            code, out, err = run_chemchi([*argv, "select", "sel", "--list"])
            check("a job with nothing saved says so",
                  code == 0 and out.strip() == "no saved selections for sel", f"{code} {out!r} {err!r}")

            code, out, err = run_chemchi([*argv, "select", "sel", "--atoms", "7:9", "--save", "guest"])
            check("saving a group prints its name", code == 0 and "saved      guest" in out,
                  f"{code} {out!r} {err!r}")
            code, out, err = run_chemchi([*argv, "select", "sel", "--atoms", "7:9", "--save", "guest"])
            check("saving the same name again says it replaced it",
                  code == 0 and "saved      guest (replaced)" in out, f"{code} {out!r} {err!r}")

            code, out, err = run_chemchi([*argv, "select", "sel", "--list"])
            check("--list names the group, its size and its ranges",
                  code == 0 and any(line.startswith("guest") and "3 atoms {7:9}" in line
                                    for line in out.splitlines()), f"{code} {out!r} {err!r}")

            code, doc, err = run_json([*argv, "select", "sel", "--name", "guest", "--hydrogens"])
            check("a saved group is a step like any other",
                  code == 0 and doc is not None and doc["atoms"] == [7, 8, 9], f"{code} {doc and doc.get('atoms')} {err!r}")

            code, out, err = run_chemchi([*argv, "select", "sel", "--delete", "guest"])
            check("--delete prints what it deleted", code == 0 and out.strip() == "deleted guest",
                  f"{code} {out!r} {err!r}")
            code, out, err = run_chemchi([*argv, "select", "sel", "--name", "guest"])
            check("a deleted name is refused, naming the job",
                  code == 2 and "no selection named guest for sel" in err, f"{code} {out!r} {err!r}")
            run_chemchi([*argv, "select", "sel", "--atoms", "7:9", "--save", "again"])
            code, out, err = run_chemchi([*argv, "select", "sel", "--delete", "again", "--max-lines", "0"])
            check("--max-lines does not cut what --delete prints",
                  code == 0 and out.strip() == "deleted again", f"{code} {out!r} {err!r}")
            code, out, err = run_chemchi([*argv, "select", "sel", "--list", "--atoms", "1"])
            check("--list takes no selection steps",
                  code == 2 and "--list and --delete take no selection steps" in err,
                  f"{code} {out!r} {err!r}")
            check("nothing was written into the job directory",
                  sorted(p.name for p in sel.iterdir()) == ["job.inp"],
                  f"{sorted(p.name for p in sel.iterdir())}")
        finally:
            if old_state is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = old_state


def test_run_starts_orca_only_when_it_should():  # noqa: C901, PLR0912, PLR0915
    print("\nrun: starts the fake ORCA only after the checks, and can be told not to")
    import tempfile
    from pathlib import Path

    from chemchi.core import runner

    started = []
    saved = {k: os.environ.get(k) for k in ("PATH", "XDG_STATE_HOME")}
    with tempfile.TemporaryDirectory(prefix="chemchi_cli_run_") as tmp:
        root = Path(tmp)
        try:
            # A state home of its own: `run` must not queue a focus into any
            # TUI that happens to be live on this machine.
            os.environ["XDG_STATE_HOME"] = str(root / "state")
            fake = _fake_orca(root / "orca_bin")
            water = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"

            def draft(name, first="", pal="", mult=1):
                d = root / name
                d.mkdir()
                (d / "job.inp").write_text(
                    first + pal + f"! B97-3c Opt\n* xyz 0 {mult}\n" + water + "*\n")
                return d

            draft("water")
            draft("fresh")
            draft("bad", mult=2)
            draft("fails", first="# FAKE_FAIL\n")
            draft("wide", pal="%pal nprocs 4 end\n")
            base = ["--root", str(root), "--liveness", "process", "--no-cache"]

            def run(*argv, local=True):
                return run_chemchi([*base, "run", *argv, "--orca", str(fake),
                                 "--settle", "0.5", *(["--local"] if local else [])])

            def pid_of(text):
                first = text.splitlines()[0] if text else ""
                return int(first.split("pid ", 1)[1].split(",", 1)[0]) if "pid " in first else 0

            code, out, err = run("water")
            pid = pid_of(out)
            started.append(pid)
            try:
                comm = Path(f"/proc/{pid}/comm").read_text().strip()
            except OSError:
                comm = ""
            check("run water starts the fake ORCA detached, on its own input",
                  code == 0 and (out.splitlines() or [""])[0].startswith("started water: pid ")
                  and comm == "orca"
                  and "fake ORCA running job.inp" in (root / "water" / "job.out").read_text(),
                  f"{code} {out!r} {err!r} comm={comm!r}")

            code, doc, err = run_json([*base, "show", "water"])
            check("show sees the started job running",
                  code == 0 and (doc or {}).get("job", {}).get("status") == "running",
                  f"{code} {doc} {err!r}")

            code, out, err = run("water")
            check("a second run is refused while the first is alive",
                  code == 2 and "water is already running" in err, f"{code} {out!r} {err!r}")

            runner.stop_tree([pid], 2.0)
            code, out, err = run("water")
            refused = code == 2 and "job.out exists: --rerun moves it to job.out.1 and runs again" in err
            code2, out2, err2 = run("water", "--rerun")
            pid2 = pid_of(out2)
            started.append(pid2)
            check("the old output is refused until --rerun, which keeps it as job.out.1",
                  refused and code2 == 0
                  and "fake ORCA running job.inp" in (root / "water" / "job.out.1").read_text()
                  and (root / "water" / "job.out").exists(),
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r}")
            if pid2:
                runner.stop_tree([pid2], 2.0)

            code, out, err = run("fresh", "--dry-run")
            check("--dry-run says what would run, and writes nothing",
                  code == 0
                  and (out.strip().splitlines() or [""])[-1]
                  == f"would start: {fake.resolve()} job.inp in {root.resolve() / 'fresh'}"
                  and not (root / "fresh" / "job.out").exists()
                  and runner.driver_pids(root / "fresh", "job") == [],
                  f"{code} {out!r} {err!r}")

            code, out, err = run("bad")
            check("an input error is printed, and no ORCA is started",
                  code == 2
                  and "error: 10 electrons cannot have multiplicity 2: it needs an odd number" in out
                  and not (root / "bad" / "job.out").exists(),
                  f"{code} {out!r} {err!r}")

            code, out, err = run("fails")
            check("an ORCA that dies at once is reported with its tail and exit 1",
                  code == 1 and "ORCA finished by error termination in SCF" in out
                  and "ORCA exited with status 1 within 0.5 s" in err,
                  f"{code} {out!r} {err!r}")

            no_path = root / "no_path"
            no_path.mkdir()
            os.environ["PATH"] = str(no_path)
            try:
                code, out, err = run("wide")
            finally:
                if saved["PATH"] is None:
                    os.environ.pop("PATH", None)
                else:
                    os.environ["PATH"] = saved["PATH"]
            check("nprocs above 1 without mpirun on PATH is refused",
                  code == 2 and "nprocs 4 needs mpirun on PATH" in err
                  and not (root / "wide" / "job.out").exists(),
                  f"{code} {out!r} {err!r}")

            slurm_bin = root / "slurm_bin"
            slurm_bin.mkdir()
            (slurm_bin / "squeue").write_text("#!/bin/sh\nexit 0\n")
            (slurm_bin / "squeue").chmod(0o755)
            (slurm_bin / "sinfo").write_text("#!/bin/sh\necho node01\necho node02\n")
            (slurm_bin / "sinfo").chmod(0o755)
            os.environ["PATH"] = str(slurm_bin)
            try:
                code, out, err = run("fresh", local=False)
                without_local = code == 2 and "is not one of SLURM's nodes" in err
                code2, out2, err2 = run("fresh", "--local", "--dry-run")
            finally:
                if saved["PATH"] is None:
                    os.environ.pop("PATH", None)
                else:
                    os.environ["PATH"] = saved["PATH"]
            check("a login node is refused unless --local",
                  without_local and code2 == 0,
                  f"{code} {out!r} {err!r} | {code2} {out2!r} {err2!r}")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            still = [p for p in started if p and runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_the_old_class_route_is_gone():
    print("\nthe class source is gone: --class is unrecognized, and no file names "
          "it or reaction.md")
    import re
    import subprocess
    from pathlib import Path

    code, out, err = run_chemchi(["pot", "propose", "partners/A", "partners/B", "--class",
                               "addition"])
    check("chemchi propose --class is an unrecognized argument",
          code == 2 and "unrecognized arguments" in (out + err),
          f"exit {code} {(out + err)[:300]}")
    root = Path(__file__).resolve().parents[1]
    pages = ["README.md", "CONTRIBUTING.md",
             *sorted(f"docs/{page.name}" for page in (root / "docs").glob("*.md"))]
    grep = subprocess.run(
        ["grep", "-rn", "--", "--class\\|reaction\\.md", "src/chemchi",
         "docs/skill-evals", *pages], cwd=root, capture_output=True, text=True,
        env=child_environment())
    keep = [line for line in grep.stdout.splitlines()
            if not re.search(r"docs/skill-evals/benchmark/.*record\.(md|json):", line)
            and "__pycache__" not in line]
    check("no file names --class or reaction.md", not keep, f"{keep[:5]}")


def test_a_job_knows_its_program_and_log():
    print("\na job carries its program and the file that stands for it")
    import tempfile
    from pathlib import Path
    from chemchi.core import cache
    from chemchi.core.discovery import JobRef
    from chemchi.core.job import Job
    from chemchi.core.dispatch import new_parser

    with tempfile.TemporaryDirectory() as tmp:
        P = Path(tmp)
        (P / "job.inp").write_text("! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n")
        job = Job.from_ref(JobRef(P, "job", "x"), P)
        check("a ref's program and log reach the job's state, and ORCA's file is its input",
              job.state.program == "orca" and job.file == P / "job.inp"
              and job.out_path == P / "job.out",
              f"{job.state.program} {job.file} {job.out_path}")

        logless = new_parser(P, "x", "xtb")
        check("a state with no log is neither saved to nor restored from the cache",
              cache.save(logless) is False and cache.restore(logless) is False)

        job = Job(P, "job", P)
        job.parsed = True
        job.state.cycle = 5
        job.set_log("job.out")
        check("set_log names a newly found log and drops what was parsed for the old one",
              job.state.log_name == "job.out" and job.parsed is False and job.state.cycle == 0,
              f"{job.state.log_name} {job.parsed} {job.state.cycle}")


def test_a_directory_names_its_runs():  # noqa: PLR0915
    print("\na directory names the xtb and CREST runs it holds")
    import os
    import tempfile
    import time
    from pathlib import Path
    from chemchi.core.discovery import other_runs, probe_log

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "xtb_opt.out").write_text(XTB_OPT_LOG)
        (d / "xtb_fail.out").write_text(XTB_FAIL_LOG)
        (d / "crest.out").write_text(CREST_DONE_LOG)
        (d / "orca.out").write_text(
            "                                 * O   R   C   A *\n" + XTB_BANNER)
        (d / "crest_xtb.out").write_text(CREST_HEAD + "   * xtb version 6.7.1\n")
        got = (probe_log(d / "xtb_opt.out"), probe_log(d / "xtb_fail.out"),
               probe_log(d / "crest.out"), probe_log(d / "orca.out"),
               probe_log(d / "crest_xtb.out"))
        check("a log is told by its banner, and an xtb one by its namespace",
              got == (("xtb", None), ("xtb", "fast"), ("crest", None),
                      (None, None), ("crest", None)),
              f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "crest.out").write_text(CREST_DONE_LOG)
        (d / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        (d / "wbo").write_text("")
        (d / "xtbrestart").write_text("")
        got = other_runs(d, os.listdir(d), [])
        check("a CREST log under any name is the directory's one CREST run",
              got == [("crest", "crest", "crest.out", None)], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "slurm-123.out").write_text(XTB_OPT_LOG)
        (d / "xtbopt.xyz").write_text(WATER_XYZ)
        (d / ".xtboptok").write_text("")
        got = other_runs(d, os.listdir(d), [])
        check("an xtb log named by SLURM is the directory's xtb run",
              got == [("xtb", "slurm-123", "slurm-123.out", None)], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / ".fast.xtboptok").write_text("")
        (d / "fast.xtbopt.xyz").write_text(WATER_XYZ)
        (d / "xtbopt.xyz").write_text(WATER_XYZ)
        got = other_runs(d, os.listdir(d), [])
        check("without a log, xtb's fixed-name files give one run per namespace",
              got == [("xtb", "fast", None, None), ("xtb", "xtb", None, None)], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text("! XTB Opt\n* xyz 0 1\nH 0 0 0\n*\n")
        (d / "job.out").write_text(XTB_OPT_LOG)
        (d / "xtbrestart").write_text("")
        got = other_runs(d, os.listdir(d), ["job"])
        check("an ORCA job's .out is never probed and its files give no run",
              got == [], f"{got}")

    script = 'cd "$(dirname "$0")"\n/opt/crest/crest mol.xyz --gfnff > crest.out 2>&1\n'
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "run.sh").write_text(script)
        (d / "mol.xyz").write_text(WATER_XYZ)
        with_coord = other_runs(d, os.listdir(d), [])
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "run.sh").write_text(script)
        without_coord = other_runs(d, os.listdir(d), [])
    check("a launcher naming a program and an existing structure is a not-run job",
          with_coord == [("crest", "crest", None, None)] and without_coord == [],
          f"{with_coord} {without_coord}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        now = time.time()
        (d / "old.out").write_text(CREST_KILLED_LOG)
        os.utime(d / "old.out", (now - 100, now - 100))
        (d / "new.out").write_text(CREST_DONE_LOG)
        os.utime(d / "new.out", (now, now))
        got = other_runs(d, os.listdir(d), [])
        check("the newest CREST log is the run, an older one is ignored",
              got == [("crest", "new", "new.out", None)], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "run.log").write_text(XTB_OPT_LOG)
        got = other_runs(d, os.listdir(d), ["run"])
        check("a run whose stem is an ORCA stem gains its program",
              got == [("xtb", "run.xtb", "run.log", None)], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "xtb.out").write_text("")
        got = other_runs(d, os.listdir(d), [])
        check("an empty candidate log alone is no run", got == [], f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "xtbopt.log").write_text(XTB_OPT_LOG)
        got = other_runs(d, os.listdir(d), [])
        check("xtbopt.log is a program file, never a log",
              got == [("xtb", "xtb", None, None)], f"{got}")


def test_new_smiles_reports_a_preferred_tautomer():
    print("\nnew --smiles: RDKit's canonical tautomer is reported when it differs")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = _smiles_run(root)
        code, doc, err = run_json([*run, "--smiles", "C[C@@H](N)C(=O)O",
                                "--draft", str(root / "alanine"), "--no-focus"])
        check("alanine reports no tautomer change",
              code == 0 and doc is not None and doc["molecule"]["tautomer"] is None,
              f"{code} {doc} {err!r}")
        code, doc, err = run_json([*run, "--smiles", "Oc1ccccn1",
                                "--draft", str(root / "pyridone"), "--no-focus"])
        check("2-hydroxypyridine reports RDKit's canonical tautomer, the pyridone",
              code == 0 and doc is not None
              and doc["molecule"]["tautomer"] == "O=c1cccc[nH]1",
              f"{code} {doc} {err!r}")
        code, enol, err = run_json([*run, "--smiles", "C=CO",
                                 "--draft", str(root / "enol"), "--no-focus"])
        code2, enol_h, err2 = run_json([*run, "--smiles", "[H]OC([H])=C([H])[H]",
                                     "--draft", str(root / "enol-h"),
                                     "--no-focus"])
        check("an enol written with explicit hydrogens builds, and reports the "
              "tautomer the implicit-H form reports",
              code == 0 and code2 == 0 and enol is not None and enol_h is not None
              and enol["molecule"]["tautomer"] == "CC=O"
              and enol_h["molecule"]["tautomer"] == enol["molecule"]["tautomer"],
              f"{code} {code2} {enol} {enol_h} {err!r} {err2!r}")
        code, doc, err = run_json([*run, "--smiles",
                                "[H]O/C(=C(\\[H])C([H])([H])[H])C([H])([H])[H]",
                                "--draft", str(root / "enol-h-e"), "--no-focus"])
        check("a second explicit-H enol, with its E double bond, builds as well",
              code == 0 and doc is not None, f"{code} {doc} {err!r}")
        code, doc, err = run_json([*run, "--smiles", "[2H]OC([H])=C([H])[H]",
                                "--draft", str(root / "enol-d"), "--no-focus"])
        check("a deuterated enol reports the same tautomer",
              code == 0 and doc is not None
              and doc["molecule"]["tautomer"] == "CC=O",
              f"{code} {doc} {err!r}")


def test_changes_reports_the_bonds_between_two_geometries():
    print("\n#273: changes reports the bonds A's and B's geometries form and break")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _change_jobs(root, _CHANGES_SHAPES)
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                "changes", "complex", "hydrate"])
        check("the complex to the hydrate forms O0-C3 and H1-O6 and breaks O0-H1",
              failed is None and code == 0 and doc is not None
              and doc["formed"] == [[0, 3], [1, 6]]
              and doc["broken"] == [[0, 1]],
              f"{failed or ''} exit {code} {doc} {err.strip()[:200]}")
        check("A and B are named as they were given, and no set was compared",
              doc is not None and doc["a"] == "complex" and doc["b"] == "hydrate"
              and doc["against"] is None, f"{doc}")
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "changes", "complex", "hydrate"])
        check("the text lists each bond with its 0-based atom and element",
              code == 0 and out.splitlines() == ["formed  O0–C3, H1–O6",
                                                 "broken  O0–H1"],
              f"{code} {out!r} {err!r}")
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "changes", "hydrate", "hydrate"])
        check("an unchanged system prints `none` for both lists",
              code == 0 and out.splitlines() == ["formed  none", "broken  none"],
              f"{code} {out!r} {err!r}")


def test_the_pruned_count_counts_candidates():
    print("\n#404: the printed refusal count is Candidates, not "
          "symmetry-equivalent change sets")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "C=C"), ("B", "O")])
        code, out, err = _propose_enumerate(
            root, "--atoms", "a0 a1 b0", "--max-form", "1",
            "--max-break", "0", "--max-changes", "1")
        path = root / "step.json"
        document = (candidates_doc(path.parent) if path.is_file() else None)
        check("both symmetry images of the refused set make no Candidate",
              failed is None and code == 0 and document is not None
              and document["candidates"] == [],
              f"{failed} exit {code} "
              f"{(document or {}).get('candidates')}")
        check("the text prints pruned: 1 charge-separated, not 2",
              "candidates: 0" in out and "pruned: 1 charge-separated" in out,
              f"{out!r}")


def test_the_route_finds_the_c9_hydration_saddle():
    print("\n#419: the c9 hydration Candidate's Coordinate grid finds its "
          "own saddle")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        modes = {exshared.scan_folder_name(grid): "interior"
                 for grid in plan["grids"]}
        prepared = _proton_route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = pot_step_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        saddles = exrecords.read_saddles(folder)
        own = [record for record in saddles if record.verified]
        document = candidates_doc(folder)
        row = exstatus.read_status(folder, document)["candidates"][0]
        check("the route exits 0 and records a verified grid saddle",
              code == 0 and any(record.kind == "grid"
                                for record in own),
              f"{code} {[(r.kind, r.verified) for r in saddles]} "
              f"{(out + err)[-500:]}")
        check("the saddle's reaction is the c9 set",
              any(record.reaction is not None
                  and sorted(tuple(sorted(pair)) for pair in
                             record.reaction["formed"]) == [("C", "C"), ("C", "H")]
                  and sorted(tuple(sorted(pair)) for pair in
                             record.reaction["broken"]) == [("C", "H")]
                  for record in own),
              f"{[record.reaction for record in own]}")
        check("the Candidate's stage is hit", row["stage"] == "hit",
              f"{row}")


def test_a_flexible_one_molecule_route_reaches_hit_from_crest_a():
    print("\n#331: a flexible one-molecule folder plans from pools/A with no "
          "dock/ or conf/, and its stand-in route reaches hit")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_flexible_folder(root)
        _finished_one_crest(folder)
        standins = bench_arm_standins(root)
        code, out, err = one_molecule_plan(
            root, folder, "--crest", str(standins["crest"]))
        plan = (plan_doc(folder)
                if (plan_doc(folder) is not None) else {})
        check("the plan exits 0, reuses pools/A and writes its pool key",
              code == 0 and "pools/A: reused" in out
              and plan.get("pool") == {"A": {"source": "crest"}},
              f"{code} {out!r} {(err or '')[-500:]}")
        check("it writes neither dock/ nor an ETKDG ensemble",
              not (folder / "dock").exists()
              and not (folder / "pools" / "A" / "1").exists(),
              f"{sorted(path.name for path in folder.iterdir())}")
        prepared, name = _one_molecule_route_prepared(root, folder, plan)
        code, out, err = _one_molecule_ts(
            root, folder, prepared, name, "--crest", str(standins["crest"]))
        code2, status, err2 = run_json(["--root", str(root), "--liveness", "mtime",
                                     "--no-cache", "pot", "status", str(folder)])
        check("the stand-in route exits 0 and writes a verified saddle",
              code == 0 and "verified: 1" in out,
              f"{code} {(out + err)[-600:]}")
        check("--status reads the Candidate as hit",
              code2 == 0 and status is not None
              and status["candidates"][0]["stage"] == "hit",
              f"{code2} {status and status['candidates'][0]} "
              f"{(err2 or '')[:300]}")


def test_a_flexible_molecules_first_crest_search_asks_and_names_its_pool():
    print("\n#331: a flexible one-molecule plan stops without --crest-ok A, "
          "then runs the search, prints its pool line and writes the one-entry "
          "reference at pools/A's lowest")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_flexible_folder(root)
        standins = bench_arm_standins(root)
        code, out, err = one_molecule_plan(
            root, folder, "--crest", str(standins["crest"]))
        text = out + err
        check("the first plan stops with #382's consent refusal",
              code == 2 and "pools/A (" in text and "needs consent" in text
              and "--crest-ok A" in text,
              f"{code} {text[-500:]}")
        check("the refused plan starts and writes nothing",
              not (folder / "pools").exists()
              and not (plan_doc(folder) is not None),
              f"{sorted(path.name for path in folder.iterdir())}")
        _prepare_crest(root, "A", conformers=2)
        crest = _crest_copies_prepared(root)
        with _with_prepared_crest(root, root / "prepared"):
            code, out, err = one_molecule_plan(
                root, folder, "--crest", str(crest), "--crest-ok", "A")
        plan = (plan_doc(folder)
                if (plan_doc(folder) is not None) else {})
        check("with consent the search runs and the plan says what it found",
              code == 0 and "pools/A: ran · 2 conformers" in out
              and plan.get("pool") == {"A": {"source": "crest"}},
              f"{code} {out!r} {(err or '')[-500:]}")
        raw = (folder / "pools" / "A" /
               "crest_conformers.xyz").read_text().splitlines()
        energies, index = [], 0
        while index < len(raw):
            count = int(raw[index])
            energies.append(float(raw[index + 1].split()[0]))
            index += count + 2
        lowest = min(energies)
        reference = (reference_doc(folder)
                     if (reference_doc(folder) is not None) else {})
        check("the reference holds one entry at pools/A's lowest energy",
              [{key: value for key, value in entry.items() if key != "identity"}
               for entry in reference.get("partners") or []] == [{
                  "label": "A", "job": "pools/A", "source": "crest",
                  "energy_eh": lowest}]
              and reference.get("energy_eh") == lowest,
              f"{reference}")
        code2, text, err2 = pot_step_route(root, folder, "--status")
        check("--status prints the search's own line",
              code2 == 0 and "pools/A: ran · 2 conformers" in text,
              f"{code2} {text!r} {(err2 or '')[:200]}")
        # A second plan reuses the search and its line says so.
        code3, out3, err3 = one_molecule_plan(
            root, folder, "--crest", str(crest))
        check("a second plan reuses pools/A and prints the reuse line",
              code3 == 0 and "pools/A: reused · 2 conformers" in out3,
              f"{code3} {out3!r} {(err3 or '')[-400:]}")


def test_a_supplied_pool_names_the_runtype_its_toml_states():
    print("\n#397: a search whose whole identity cannot be read still names "
          "the runtype its job.toml states, and the record says why")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_flexible_folder(root)
        source = _finished_supplied_search(root, folder, conformers=2)
        toml = (source / "job.toml").read_text().replace(
            'input = "job.xyz"', 'input = "start.xyz"')
        (source / "job.toml").write_text(toml)
        code, out, err = one_molecule_plan(root, folder, "--pool", str(source))
        record = pool_record_doc(folder, "A") or {}
        text = out + err
        check("the line still names nci-mtd, from the folder's own job.toml",
              code == 0 and "(nci-mtd, not this plan's search)" in text,
              f"{code} {text[-500:]}")
        check("the record says the identity itself could not be read",
              (record.get("inputs") or {}).get("identity") == "unreadable"
              and "does not read job.xyz" in str(
                  (record.get("inputs") or {}).get("identity_reason")),
              f"{record}")


def test_the_route_runs_a_saddle_end_to_end():
    print("\n#358: --ts on a planned folder runs a scan, the full OptTS, "
          "the gate, one IRC and both ends, and --status holds the saddle")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan):
                 ("interior" if exshared.scan_folder_name(scan) == name else "last")
                 for scan in plan["grids"]}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = pot_step_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        tree = folder / "grids" / name
        record = record_section(tree, "saddle")
        check("the route exits 0 and writes one saddle",
              code == 0 and record["scan"] == name
              and record["verified"] is True,
              f"{code} {record} {(out + err)[:500]}")
        check("the full OptTS ran with no TS-active stage, the gate passed and one IRC ran",
              not (tree / "ts-active").exists()
              and (tree / "full" / "job.out").is_file()
              and (tree / "irc" / "job.out").is_file()
              and record["imaginary"] == -460.0,
              f"{sorted(p.name for p in tree.iterdir())}")
        check("both ends were minimised and their reaction was read",
              (tree / "irc" / "minF.xtbopt.xyz").is_file()
              and (tree / "irc" / "minB.xtbopt.xyz").is_file()
              and record["reaction"] is not None,
              f"{record.get('reaction')}")
        code, status, err = run_json(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "pot", "status", str(folder)])
        saddles = (status or {}).get("saddles") or []
        check("--status --json names the saddle and its reaction",
              code == 0 and len(saddles) == 1
              and saddles[0]["scan"] == name
              and saddles[0]["reaction"] == record["reaction"],
              f"{code} {saddles} {err[-300:]}")


def test_a_shared_grid_answers_to_the_lower_rank():
    print("\n#358: a shared pose and bond scans once, and its OptTS answers "
          "to the lower rank's atoms and set")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        shared = next(grid for grid in plan["grids"]
                      if grid["drivers"] == [[0, 5]])
        check("the shared grid answers to the lower rank",
              shared["answer"] == 1 and shared["atoms"] == [0, 5],
              f"{shared}")
        modes = {exshared.scan_folder_name(scan): "last" for scan in plan["grids"]}
        modes[exshared.scan_folder_name(shared)] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = pot_step_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        name = exshared.scan_folder_name(shared)
        answer = record_section(folder / "grids" / name, "answer")
        check("the shared grid's full OptTS ran once",
              code == 0 and (folder / "grids" / name / "full" / "job.out").is_file(),
              f"{code} {(out + err)[:300]}")
        check("the scan's recorded answer stays the lower rank",
              answer["answer"] == 1 and answer["atoms"] == [0, 5], f"{answer}")


def test_the_full_stage_starts_from_the_grids_top_frame():
    print("\n#358: the full OptTS starts from the grid's top frame, with no "
          "TS-active stage before it")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = pot_step_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        guess = _push_atoms(folder / "grids" / name / "full" / "guess.xyz")
        grid = json.loads((folder / "grids" / name / "grid.json").read_text())
        profile = exroute.read_scan_profile(
            folder / "grids" / name / "xtbscan.log")
        top = profile[grid["guess"][1]][1]
        check("the full stage ran from the grid's top frame",
              code == 0 and not (folder / "grids" / name / "ts-active").exists()
              and "TS_Active_Atoms" not in
              (folder / "grids" / name / "full" / "job.inp").read_text()
              and all(abs(one[axis] - float(two[axis])) < 1e-6
                      for one, two in zip(guess, top)
                      for axis in (1, 2, 3)),
              f"{code} {(out + err)[:400]}")


@without_guess_dedup()
def test_two_guesses_reaching_one_saddle_get_one_irc():
    print("\n#358: two guesses within 0.4 kJ/mol and 5 cm-1 get one IRC; a "
          "third outside them gets its own")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _flexible_route_folder(root, 3, 3)
        plan = plan_doc(folder)
        # Three starts give the first Candidate three grids, one guess each.
        names = [exshared.scan_folder_name(scan) for scan in plan["grids"]
                 if scan["answer"] == 1]
        modes = {name: "interior" for name in names}
        first, second, third = names[0], names[1], names[2]
        prepared = _route_prepare(root, folder, plan, modes, full={
            first: (-75.0, -460.0),
            # 0.0001 Eh is 0.26 kJ/mol and 3 cm-1 away: one saddle.
            second: (-75.0001, -463.0),
            # 0.0002 Eh is 0.53 kJ/mol away: another saddle.
            third: (-75.0002, -460.0),
        })
        with _route_env(root, folder, prepared, modes):
            code, out, err = pot_step_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        ircs = [name for name in names if (folder / "grids" / name / "irc").is_dir()]
        saddles = exrecords.read_saddles(folder)
        check("three guesses within the rule's distance are two saddles",
              code == 0 and len(saddles) == 2
              and saddles[0].imaginary == -460.0,
              f"{code} {[(s.scan, s.imaginary) for s in saddles]} "
              f"{(out + err)[:400]}")
        check("only the two distinct saddles ran an IRC",
              len(ircs) == 2, f"{ircs}")


def test_a_refused_job_ends_only_its_guess():
    print("\n#358: a refused OptTS job ends its own guess; every other guess runs")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None)
        names = [exshared.scan_folder_name(scan) for scan in plan["grids"]]
        modes = {name: "interior" for name in names}
        prepared = _route_prepare(root, folder, plan, modes)
        # The first guess's full input is already there and unreadable: `run`
        # refuses it and no other guess may stop.
        bad = folder / "grids" / names[0] / "full"
        bad.mkdir(parents=True, exist_ok=True)
        (bad / "job.inp").write_text("! XTB OptTS Freq\n")
        with _route_env(root, folder, prepared, modes):
            code, out, err = pot_step_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        other = folder / "grids" / names[1] / "full" / "job.out"
        check("the refused guess is named and the other guess finished",
              code == 0 and "refused" in (out + err)
              and other.is_file() and other.read_text().strip(),
              f"{code} {(out + err)[-500:]}")
        check("the other guess's saddle was kept", bool(exrecords.read_saddles(folder)),
              f"{exrecords.read_saddles(folder)}")


def test_the_route_runs_jobs_at_the_core_budget():  # noqa: PLR0915
    print("\n#431: --cores 8 never runs more than eight threads at once and splits "
          "a stage's cores between its jobs; --cores 1 runs one with no %pal")
    import json
    import os
    import tempfile
    from pathlib import Path

    overlap = r'''import json, os, re, shutil, sys, time
args = sys.argv[1:]
log = os.environ["ROUTE_OVERLAP"]
text = open(args[0]).read() if args and os.path.isfile(args[0]) else ""
match = re.search(r"%pal\s+nprocs\s+(\d+)", text)
nprocs = int(match.group(1)) if match else 1
record = {
    "argv": args,
    "nprocs": nprocs,
    "omp": os.environ.get("OMP_NUM_THREADS"),
    "mkl": os.environ.get("MKL_NUM_THREADS"),
    "openblas": os.environ.get("OPENBLAS_NUM_THREADS"),
    "ompi_binding": os.environ.get("OMPI_MCA_hwloc_base_binding_policy"),
    "kmp_blocktime": os.environ.get("KMP_BLOCKTIME"),
}
with open(log, "a") as handle:
    handle.write(json.dumps({"event": "start", **record}) + "\n")
time.sleep(0.25)
tree = os.environ.get("CHEMCHI_TEST_TREE")
prepared = os.environ.get("CHEMCHI_TEST_PREPARED")
relative = os.path.relpath(os.getcwd(), tree) if tree else ""
source = os.path.join(prepared, relative) if prepared else ""
if source and os.path.isdir(source):
    for name in os.listdir(source):
        path = os.path.join(source, name)
        if name in ("job.inp", "job.xyz") or not os.path.isfile(path):
            continue
        shutil.copy2(path, name)
with open(log, "a") as handle:
    handle.write(json.dumps({"event": "end", **record}) + "\n")
sys.exit(0)
'''
    def peak(log, count=lambda event: 1):
        """The most jobs, or with `count` the most cores, running at once."""
        active = high = 0
        for line in log.read_text().splitlines():
            event = json.loads(line)
            active += count(event) if event["event"] == "start" else -count(event)
            high = max(high, active)
        return high

    def nprocs(event):
        return int(event["nprocs"])

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None)
        names = [exshared.scan_folder_name(scan) for scan in plan["grids"]]
        modes = {name: "interior" for name in names}
        prepared = _route_prepare(root, folder, plan, modes)
        orca = root / "overlap-orca"
        orca.write_text(f"#!{sys.executable}\n" + overlap)
        orca.chmod(0o755)
        for number in range(10):
            (root / f"orca_{number}").write_text("")
        (root / "bin").mkdir(exist_ok=True)
        mpirun = root / "bin" / "mpirun"
        mpirun.write_text("#!/bin/sh\n")
        mpirun.chmod(0o755)
        saved_path = os.environ.get("PATH")
        os.environ["PATH"] = str(root / "bin") + os.pathsep + (saved_path or "")
        try:
            with _route_env(root, folder, prepared, modes):
                os.environ["ROUTE_OVERLAP"] = str(root / "overlap.jsonl")
                code, out, err = pot_step_route(root, folder, "--ts",
                                          "--orca", str(orca),
                                          "--xtb", str(xtb),
                                          "--crest", str(standins["crest"]),
                                          "--cores", "8")
            events = [json.loads(line) for line in
                      (root / "overlap.jsonl").read_text().splitlines()]
            starts = [event for event in events if event["event"] == "start"]
            samples = [(folder / "grids" / name / "full" / "job.inp").read_text()
                       for name in names]
            log = root / "overlap.jsonl"
            check("the 8-core run never holds more than eight cores, and runs "
                  "jobs side by side",
                  code == 0 and peak(log, nprocs) <= 8 and peak(log) >= 2,
                  f"{code} cores {peak(log, nprocs)} jobs {peak(log)} "
                  f"{(out + err)[:300]}")
            # Two grids' full OptTS stage on 8 cores: two workers of
            # 8 // 2 = 4 MPI ranks each (ADR 0074), each rank pinned to
            # one OpenMP/BLAS thread and OpenMPI binding=none.
            check("the two grids' full OptTS ran at %pal nprocs 4 with "
                  "1 thread per MPI rank and OpenMPI binding=none",
                  len(samples) == 2
                  and all("%pal nprocs 4 end" in sample for sample in samples)
                  and sum(1 for event in starts if event["nprocs"] == 4) >= 2
                  and all(event["omp"] == "1" and event["mkl"] == "1"
                          and event["openblas"] == "1"
                          and event["ompi_binding"] == "none"
                          and event["kmp_blocktime"] is None
                          for event in starts),
                  f"{starts} {samples[0][:200]}")
        finally:
            if saved_path is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = saved_path
        # A lone core: no %pal and one thread.
        folder2, plan2, standins2, xtb2 = _route_folder(
            root / "one", [{"rank": 1, "entry": _explore_entry(False),
                            "product": {"smiles": "CC", "charge": 0,
                                        "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name2 = exshared.scan_folder_name(plan2["grids"][0])
        modes2 = {name2: "interior"}
        prepared2 = _route_prepare(root / "one", folder2, plan2, modes2)
        with _route_env(root / "one", folder2, prepared2, modes2):
            os.environ["ROUTE_OVERLAP"] = str(root / "one" / "overlap.jsonl")
            code2, out2, err2 = pot_step_route(root / "one", folder2, "--ts",
                                         "--orca", str(orca),
                                         "--xtb", str(xtb2),
                                         "--crest", str(standins2["crest"]),
                                         "--cores", "1")
        sample2 = (folder2 / "grids" / name2 / "full" / "job.inp").read_text()
        events2 = [json.loads(line) for line in
                   (root / "one" / "overlap.jsonl").read_text().splitlines()]
        starts2 = [event for event in events2 if event["event"] == "start"]
        check("a lone core runs one thread and no %pal",
              code2 == 0 and "%pal" not in sample2
              and all(event["omp"] == "1" for event in starts2),
              f"{code2} {[event['omp'] for event in starts2]} {sample2[:200]}")


def test_a_charged_pair_carries_its_charge_through_the_route():
    print("\n#358: scans, both OptTS stages, the IRC and the ends carry the "
          "pair's charge and multiplicity")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        for name, charge, mult in (("A", -1, 2), ("B", 0, 1)):
            path = folder / "partners" / name / "job.inp"
            path.write_text(path.read_text().replace("* xyz 0 1",
                                                     f"* xyz {charge} {mult}"))
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        calls = root / "route-xtb-calls.log"
        with _route_env(root, folder, prepared, modes):
            code, out, err = pot_step_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        scan = (folder / "grids" / name / "job.xtb").read_text()
        stage = (folder / "grids" / name / "full" / "job.inp").read_text()
        irc = (folder / "grids" / name / "irc" / "job.inp").read_text()
        end = next((line for line in calls.read_text().splitlines()
                    if line.startswith("endF.xyz")), "")
        check("the scan carries --chrg -1 --uhf 1",
              code == 0 and "--chrg -1" in scan and "--uhf 1" in scan,
              f"{code} {scan} {(out + err)[:300]}")
        check("both OptTS stages and the IRC name -1 2",
              "* xyzfile -1 2" in stage and "* xyzfile -1 2" in irc,
              f"{stage[:200]} {irc[:200]}")
        check("the end minimisation carries --chrg -1 --uhf 1",
              end and "--chrg -1" in end and "--uhf 1" in end, end)


def test_explore_reference_refuses_an_unconverged_partner():
    print("\n#342: an unconverged partner writes no reference.json, says why, "
          "and the next --plan tries again")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)], reference=False)
        xtb = _combined_xtb(root, {"C|0|0": {"energy": -25.0,
                                             "converged": False}})
        standins = bench_arm_standins(root)
        with _combined_env(root):
            with _route_env(root, folder, root):
                code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("the plan says the partner did not converge",
              code == 0 and "did not converge" in out + err,
              f"{code} {(out + err)[-300:]}")
        check("an unconverged partner writes no reference.json",
              not (reference_doc(folder) is not None),
              f"{sorted(path.name for path in folder.iterdir())}")
        converged = _combined_xtb(root, {"C|0|0": {"energy": -25.0}})
        with _combined_env(root):
            with _route_env(root, folder, root):
                code, out, err = _route_plan_run(root, folder, standins,
                                                 converged)
        check("the next call tries again and makes the reference",
              code == 0 and (reference_doc(folder) is not None),
              f"{code} {(out + err)[-300:]}")


def test_explore_reference_not_ready_says_why():
    print("\n#338: a pool with no conformer yet leaves no reference and says "
          "why, naming the pool")
    import tempfile
    from pathlib import Path
    from chemchi.core.pot_plan import _ReferenceNotReady, _make_reference

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "reaction"
        (folder / "partners").mkdir(parents=True)
        for smiles, name in (("OCc1ccccc1", "partners/A"), ("C", "partners/B")):
            written = new_smiles_job(folder, smiles, name)
            assert written[0] == 0, (name, written)
        document = {"partners": [
            {"label": "A", "job": "partners/A", "smiles": "OCc1ccccc1"},
            {"label": "B", "job": "partners/B", "smiles": "C"}],
            "solvent": None}
        arm = exruntime.Arm(None, exruntime.step_environment())
        env = arm.check_env(folder)
        try:
            _make_reference(folder, document, {"xtb": "/bin/false"}, env,
                            {"A": "crest", "B": "rigid"})
            message = None
        except _ReferenceNotReady as exc:
            message = str(exc)
        check("a pool with no recorded conformer says which pool it is",
              message is not None and "pools/A" in message,
              f"{message}")
        check("no reference is written",
              not (reference_doc(folder) is not None),
              f"{sorted(path.name for path in folder.iterdir())}")


def test_the_orca_inputs_are_the_measured_ones():
    print("\n#358: the full OptTS and IRC inputs are the pinned forms")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        scan = plan["grids"][0]
        name = exshared.scan_folder_name(scan)
        modes = {exshared.scan_folder_name(item): "last"
                 for item in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        base = folder / "grids" / name
        expected_full = (
            "! XTB OptTS Freq\n"
            "%geom\n"
            "  Calc_Hess true\n"
            "  MaxIter 160\n"
            "  Recalc_Hess 40\n"
            "end\n"
            "* xyzfile 0 1 guess.xyz\n")
        expected_irc = (
            "! XTB IRC\n"
            "%irc\n"
            "  MaxIter 10\n"
            "  Direction Both\n"
            "  InitHess Read\n"
            '  Hess_Filename "../full/job.hess"\n'
            "  DE_Init_Displ 0.1\n"
            "end\n"
            "* xyzfile 0 1 ../full/ts.xyz\n")
        check("no TS-active input is written",
              code == 0 and not (base / "ts-active").exists(),
              f"{code} {sorted(p.name for p in base.iterdir())}")
        check("full OptTS pins the measured input",
              code == 0
              and (base / "full" / "job.inp").read_text() == expected_full,
              (base / "full" / "job.inp").read_text())
        check("the IRC pins the measured input",
              code == 0
              and (base / "irc" / "job.inp").read_text() == expected_irc,
              (base / "irc" / "job.inp").read_text())


def test_no_irc_then_ts_runs_the_irc():
    print("\n#358: a plain --ts after --no-irc runs the missing IRC")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb,
                                       "--no-irc")
            first = record_section(folder / "grids" / name, "saddle")
            code2, out2, err2 = _route_ts(root, folder, standins, xtb)
        second = record_section(folder / "grids" / name, "saddle")
        check("after --no-irc, a plain --ts runs the IRC",
              code == 0 and code2 == 0
              and (folder / "grids" / name / "irc" / "job.out").is_file()
              and first["verified"] is False and second["verified"] is True,
              f"{code} {code2} {first['verified']} {second['verified']}")


def test_ts_then_no_irc_keeps_the_verified_saddle():
    print("\n#358: a later --no-irc leaves a verified saddle verified")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
            first = record_section(folder / "grids" / name, "saddle")
            code2, out2, err2 = _route_ts(root, folder, standins, xtb,
                                          "--no-irc")
        second = record_section(folder / "grids" / name, "saddle")
        check("a later --no-irc leaves a verified saddle verified",
              code == 0 and code2 == 0 and first["verified"] is True
              and second["verified"] is True,
              f"{code} {code2} {first['verified']} {second['verified']}")


def _kick_hess_text(vectors: dict[int, tuple[float, float, float]]) -> str:
    """Minimal 10-atom ORCA job.hess with one negative mode for kick tests."""
    rows = []
    for atom in range(10):
        dx, dy, dz = vectors.get(atom, (0.0, 0.0, 0.0))
        rows.append(f"{3 * atom} {dx}")
        rows.append(f"{3 * atom + 1} {dy}")
        rows.append(f"{3 * atom + 2} {dz}")
    return (
        "$orca_hessian_file\n"
        "$vibrational_frequencies\n1\n0 -460.0\n"
        "$normal_modes\n# synthetic comment before dimensions\n30 1\n"
        "# synthetic comment before mode columns\n0\n"
        + "\n".join(rows) + "\n$end\n"
    )


def test_kick_irc_verifies_without_orca():
    print("\n#672: default --irc kick verifies distinct xtb endpoints without ORCA IRC")
    import tempfile
    from pathlib import Path
    from chemchi.core import pot_quality

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        # Displace C0 and C5 along x so +kick brings them closer and -kick pulls them apart.
        (prepared / "grids" / name / "full" / "job.hess").write_text(
            _kick_hess_text({0: (0.5, 0.0, 0.0), 5: (-0.5, 0.0, 0.0)}))
        irc_prep = prepared / "grids" / name / "irc"
        (irc_prep / "minF.xtbopt.xyz").write_text(
            exshared.scan_xyz(bench_pair_at(1.50),
                              "energy: -20.0100000000 gnorm: 0.001"))
        (irc_prep / "minB.xtbopt.xyz").write_text(
            exshared.scan_xyz(bench_pair_at(3.50),
                              "energy: -20.0200000000 gnorm: 0.001"))
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        saddle = record_section(folder / "grids" / name, "saddle")
        irc = folder / "grids" / name / "irc"
        quality = pot_quality.saddle_quality(folder, saddle)
        short = pot_quality.short_irc_directions(irc / "job.out", saddle["energy_eh"])
        check("kick verifies saddle via xtb --opt without invoking ORCA IRC",
              code == 0 and saddle["verified"] is True
              and not (irc / "job.out").is_file()
              and (irc / "endF.xyz").is_file() and (irc / "endB.xyz").is_file()
              and (irc / "minF.xtbopt.xyz").is_file()
              and (irc / "minB.xtbopt.xyz").is_file()
              and quality == [] and short == [],
              f"code={code} verified={saddle['verified']} job_out={(irc / 'job.out').is_file()} "
              f"quality={quality} short={short} out={out} err={err}")


def test_kick_irc_falls_back_to_orca_when_ends_collapse():
    print("\n#672: --irc kick falls back to ORCA IRC when both ends collapse to one species")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        # Rigid translation along z leaves both ends with identical bonds -> NO_CHANGE -> fallback.
        (prepared / "grids" / name / "full" / "job.hess").write_text(
            _kick_hess_text({i: (0.0, 0.0, 0.5) for i in range(10)}))
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb, "--irc", "kick")
        saddle = record_section(folder / "grids" / name, "saddle")
        irc = folder / "grids" / name / "irc"
        check("kick falls back to ORCA IRC on collapsed ends and verifies",
              code == 0 and saddle["verified"] is True
              and (irc / "job.out").is_file(),
              f"code={code} verified={saddle['verified']} job_out={(irc / 'job.out').is_file()} "
              f"out={out} err={err}")


def test_irc_orca_skips_kick():
    print("\n#672: --irc orca runs ORCA IRC directly even when job.hess has an imaginary mode")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        (prepared / "grids" / name / "full" / "job.hess").write_text(
            _kick_hess_text({0: (0.5, 0.0, 0.0), 5: (-0.5, 0.0, 0.0)}))
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb, "--irc", "orca")
        saddle = record_section(folder / "grids" / name, "saddle")
        irc = folder / "grids" / name / "irc"
        check("--irc orca invokes ORCA IRC directly",
              code == 0 and saddle["verified"] is True
              and (irc / "job.out").is_file(),
              f"code={code} verified={saddle['verified']} job_out={(irc / 'job.out').is_file()} "
              f"out={out} err={err}")


def test_irc_cli_flags():
    print("\n#672: --irc is refused with --no-irc, --plan-only, and invalid choices")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        c1, _o1, e1 = _route_ts(root, folder, standins, xtb, "--no-irc", "--irc", "kick")
        c2, _o2, e2 = _route_ts(root, folder, standins, xtb, "--no-irc", "--irc", "orca")
        c3, _o3, e3 = _route_ts(root, folder, standins, xtb, "--plan-only", "--irc", "orca")
        c4, _o4, e4 = _route_ts(root, folder, standins, xtb, "--irc", "bogus")
        check("--irc refused with --no-irc, --plan-only, and bogus choice",
              c1 != 0 and "--no-irc" in e1
              and c2 != 0 and "--no-irc" in e2
              and c3 != 0 and "--plan-only" in e3
              and c4 != 0,
              f"codes={(c1, c2, c3, c4)} errs={(e1, e2, e3, e4)}")


def test_a_saddle_with_two_imaginary_modes_is_not_verified():
    print("\na full OptTS with a second, soft imaginary mode runs its IRC, and "
          "its saddle is not verified")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes,
                                  full={name: (-75.0, (-326.4, -5.6))})
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        record = record_section(folder / "grids" / name, "saddle") or {}
        check("the IRC ran and the saddle names both modes",
              code == 0 and (folder / "grids" / name / "irc" / "job.out").is_file()
              and record.get("imaginary_modes") == [-326.4, -5.6],
              f"{code} {record} {(out + err)[-400:]}")
        check("the saddle is not verified", record.get("verified") is False,
              f"{record}")
        check("the run says why", "2 imaginary modes" in out + err,
              (out + err)[-600:])


def _stalled_irc_output():
    """An IRC output whose two paths stay within a fraction of a kJ/mol of
    the route stand-in's full OptTS energy (-74.998 Eh), the forward one at
    MaxIter."""
    rows = "\n".join(f"    {i}     {-74.998 - 0.00002 * (i + 1):.6f}   "
                     "-0.010000    0.010000  0.001000" for i in range(2))
    banner = ("         *************************************************************\n"
              "         *                          {} IRC                      *\n"
              "         *************************************************************\n\n"
              "Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)\n"
              "Convergence thresholds                0.002000  0.000500\n")
    return (banner.format("FORWARD") + rows + "\n\n"
            "         *  MAXIMUM NUMBER OF ITERATIONS REACHED - STOPPING IRC RUN  *\n\n"
            + banner.format("BACKWARD") + rows + "\n\n"
            "                             ****ORCA TERMINATED NORMALLY****\n"
            "TOTAL RUN TIME: 0 days 0 hours 0 minutes 0 seconds 0 msec\n")


def test_a_retry_that_stalls_again_is_not_retried_twice():
    print("\nan IRC whose tight retry stalls too runs no third time; the "
          "verdict is the retry's and its flag stands")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        for part in ("irc-first", "irc"):
            job = bench_irc10(prepared, f"grids/{name}/{part}", (1.80,) * 7)
            (job / "job.out").write_text(_stalled_irc_output())

        def irc_runs():
            calls = (root / "orca-calls.log").read_text().splitlines()
            return [line for line in calls if line.split("|")[1:2]
                    and line.split("|")[1].endswith(f"{name}/irc")]

        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
            first = irc_runs()
            code2, out2, err2 = _route_ts(root, folder, standins, xtb)
        scan = folder / "grids" / name
        check("the IRC runs twice, and a second --ts starts no third",
              code == 0 and code2 == 0 and len(first) == 2
              and irc_runs() == first, f"{code} {code2} {irc_runs()}")
        record = record_section(scan, "saddle") or {}
        check("the verdict is the stalled retry's: no change",
              (record.get("reaction") or {}) == {"formed": [], "broken": []},
              f"{record}")
        check("the IRC that stands still reads as stalled",
              "MaxIter 100" in (scan / "irc" / "job.inp").read_text()
              and "DE_Init_Displ 2.0" in (scan / "irc" / "job.inp").read_text()
              and "MAXIMUM NUMBER" in (scan / "irc" / "job.out").read_text(),
              f"{record}")


def test_an_irc_at_its_step_cap_far_below_the_ts_is_not_retried():
    print("\nan IRC that reaches its 10-step cap well below its TS is the "
          "design, not a stall: it runs once and its ends give the verdict")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        out_path = prepared / "grids" / name / "irc" / "job.out"
        text = out_path.read_text()
        marker = "         *                          BACKWARD IRC"
        out_path.write_text(text.replace(marker, (
            "         *  MAXIMUM NUMBER OF ITERATIONS REACHED - STOPPING IRC RUN  *\n\n"
            "         *************************************************************\n"
            + marker), 1))
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        scan = folder / "grids" / name
        calls = (root / "orca-calls.log").read_text().splitlines()
        irc_runs = [line for line in calls if line.split("|")[1:2]
                    and line.split("|")[1].endswith(f"{name}/irc")]
        record = record_section(scan, "saddle") or {}
        check("the IRC runs once and nothing steps aside",
              code == 0 and len(irc_runs) == 1 and not (scan / "irc-short").exists()
              and "MAXIMUM NUMBER" in (scan / "irc" / "job.out").read_text(),
              f"{code} {irc_runs} {(out + err)[-400:]}")
        check("its saddle is verified from the capped ends",
              record.get("verified") is True, f"{record}")


def test_a_short_irc_is_retried_once_with_tight_thresholds():
    print("\nan IRC that stalls at MaxIter a fraction of a kJ/mol below its TS "
          "runs once more with tight thresholds, and the verdict is the retry's")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        # The first IRC: both paths stay at the TS geometry and within a
        # fraction of a kJ/mol of the full OptTS's energy (-74.998 Eh), the
        # forward one at MaxIter. Its ends alone would show no change.
        first = bench_irc10(prepared, f"grids/{name}/irc-first", (1.80,) * 7)
        (first / "job.out").write_text(_stalled_irc_output())
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        scan = folder / "grids" / name
        calls = (root / "orca-calls.log").read_text().splitlines()
        irc_runs = [line for line in calls
                    if line.split("|")[1:2] and line.split("|")[1].endswith(f"{name}/irc")]
        retry = (scan / "irc" / "job.inp").read_text() if (scan / "irc" / "job.inp").is_file() else ""
        lines = [line.strip() for line in retry.splitlines()]
        check("the short IRC steps aside and the IRC runs twice",
              code == 0 and "MAXIMUM NUMBER" in (
                  (scan / "irc-short" / "job.out").read_text()
                  if (scan / "irc-short" / "job.out").is_file() else "")
              and len(irc_runs) == 2,
              f"{code} {irc_runs} {(out + err)[-400:]}")
        check("the retry runs 100 cycles with tight thresholds and larger kick",
              "MaxIter 100" in lines and "TolMaxG 1e-4" in lines
              and "TolRMSG 3e-5" in lines and "Direction Both" in lines
              and "DE_Init_Displ 2.0" in lines, retry)
        record = record_section(scan, "saddle") or {}
        check("the verdict is the retry's: verified, breaking the C-C bond",
              record.get("verified") is True
              and (record.get("reaction") or {}).get("broken") == [["C", "C"]],
              f"{record}")
        check("the run says the IRC was retried", "tight thresholds" in out + err,
              (out + err)[-600:])
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        again = (root / "orca-calls.log").read_text().splitlines()
        check("a second --ts starts no third IRC", code == 0 and again == calls,
              f"{code} {again[len(calls):]}")


def test_a_one_sided_short_irc_retries_only_that_direction():
    print("\nan IRC with only one short direction retries that direction alone "
          "and keeps the resolved side's end from irc-short")
    import tempfile
    from pathlib import Path
    from chemchi.core.pot_quality import saddle_quality

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        # First IRC: forward stalls (< 4 kJ/mol), backward descends cleanly (~26 kJ/mol).
        banner = ("         *************************************************************\n"
                  "         *                          {} IRC                      *\n"
                  "         *************************************************************\n\n"
                  "Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)\n"
                  "Convergence thresholds                0.002000  0.000500\n")
        short_rows = "    0     -74.998020   -0.010000    0.010000  0.001000\n"
        deep_rows = "    0     -75.008000   -6.275000    0.000100  0.000020\n"
        first = bench_irc10(prepared, f"grids/{name}/irc-first", (1.80,) * 7)
        (first / "job.out").write_text(
            banner.format("FORWARD") + short_rows + "\n"
            + banner.format("BACKWARD") + deep_rows + "\n"
            "                             ****ORCA TERMINATED NORMALLY****\n"
            "TOTAL RUN TIME: 0 days 0 hours 0 minutes 0 seconds 0 msec\n")
        # Keep the dissociated B end on irc-first and remove B end from the
        # retry's prepared irc so the route must take B from irc-short.
        for side_file in ("job_IRC_B.xyz", "job_IRC_B_trj.xyz"):
            src = prepared / "grids" / name / "irc" / side_file
            if src.is_file():
                (first / side_file).write_text(src.read_text())
                src.unlink()
        (prepared / "grids" / name / "irc" / "job.out").write_text(
            banner.format("FORWARD") + deep_rows + "\n"
            "                             ****ORCA TERMINATED NORMALLY****\n"
            "TOTAL RUN TIME: 0 days 0 hours 0 minutes 0 seconds 0 msec\n")

        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        scan = folder / "grids" / name
        retry_lines = [line.strip() for line in (scan / "irc" / "job.inp").read_text().splitlines()]
        record = record_section(scan, "saddle") or {}
        flags = saddle_quality(folder, record)
        check("the retry requests only Direction Forward",
              code == 0 and "Direction Forward" in retry_lines
              and "MaxIter 100" in retry_lines and "DE_Init_Displ 2.0" in retry_lines,
              f"{code} {retry_lines} {(out + err)[-400:]}")
        check("the verdict combines F from irc and B from irc-short with no quality flags",
              record.get("verified") is True
              and (record.get("reaction") or {}).get("broken") == [["C", "C"]]
              and flags == [],
              f"{record} {flags}")


def test_wait_orca_job_stops_early_when_should_stop_triggers():
    print("\n_wait_orca_job polls in chunks and issues Stop once should_stop triggers")
    from types import SimpleNamespace
    from pathlib import Path
    from chemchi.core import chain
    from chemchi.core.pot_shared import TIMEOUT
    from chemchi.core.pot_step_route import _wait_orca_job

    steps = []
    checks = 0
    original = chain.execute

    def fake_execute(arm, tree, env, step):
        steps.append(step)
        if isinstance(step, chain.Wait):
            return SimpleNamespace(returncode=TIMEOUT, stdout="", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def should_stop():
        nonlocal checks
        checks += 1
        return checks >= 2

    chain.execute = fake_execute
    try:
        failure = _wait_orca_job(None, Path("."), {}, "grids/s/irc", should_stop)
    finally:
        chain.execute = original
    check("two Wait chunks ran, then Stop ended the job cleanly with failure=None",
          failure is None and len(steps) == 3
          and isinstance(steps[0], chain.Wait)
          and isinstance(steps[1], chain.Wait)
          and isinstance(steps[2], chain.Stop)
          and steps[2].job == "grids/s/irc",
          f"{failure} {steps}")


def test_only_a_first_step_prints_a_partners_height():
    print("\n#451: pot status prints a partners-relative height for a First "
          "step only; a Later step and a Not connected saddle print their "
          "IRC-local barrier and their state")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        _route_saddle(folder, "p1-0-5", bench_pair_atoms(2.10),
                      bench_pair_atoms(1.40), energy=-75.0)
        _route_saddle(folder, "p2-0-5", bench_pair_atoms(1.40),
                      _bridged_h_atoms(), energy=-75.0002)
        _route_saddle(folder, "p3-0-5", _hh_pair_atoms(),
                      _hh_pair_atoms(second_pair=True), energy=-75.0004)
        exrecords.write_plan(folder, _route_plan())
        code, out, err = pot_step_route(root, folder, "--status")
        lines = out.splitlines()

        def shown(start):
            return any(line.startswith(start) for line in lines)

        check("the First step keeps its height and barrier",
              shown("ts-00  p1-0-5  height +40.00 kJ/mol  barrier +30.00 kJ/mol"),
              f"{code} {out[-800:]} {err[-200:]}")
        check("the Later step prints its mark and barrier, no height",
              shown("ts-02  p2-0-5  Later step  barrier +30.00 kJ/mol  c1"), out[-800:])
        check("the Not connected saddle prints its mark and barrier, no height",
              shown("ts-01  p3-0-5  Not connected  barrier +30.00 kJ/mol  c1"),
              out[-800:])


def test_an_irc_end_far_below_partners_is_not_a_first_step():
    print("\n#495: a saddle whose reactant-graph IRC end sits far below the "
          "separated partners' reference energy is not a first step")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        # Reference separated partners at -75.05 Eh.
        exrecords.write_reference(folder, exrecords.Reference(
            level="GFN2-xTB", solvent="water",
            partners=[{"label": "A", "energy_eh": -37.525},
                      {"label": "B", "energy_eh": -37.525}],
            energy_eh=-75.05))
        # p1-0-5: physical RC at -75.055 Eh (-13.1 kJ/mol vs reference) -> first step.
        r1 = _route_saddle(folder, "p1-0-5", bench_pair_atoms(2.10),
                           bench_pair_atoms(1.40), energy=-75.035,
                           height=39.4, barrier=52.5)
        r1["rc_energy_eh"] = -75.055
        write_grid_section(folder, "p1-0-5", **{"saddle": r1})
        # p2-0-5: RC matches partners' graph but sits at -75.20 Eh (-393.8 kJ/mol
        # below reference) -> NOT a first step, no height, Not connected.
        r2 = _route_saddle(folder, "p2-0-5", bench_pair_atoms(2.10),
                           _hh_pair_atoms(), energy=-75.030,
                           height=52.5, barrier=446.3)
        r2["rc_energy_eh"] = -75.20
        write_grid_section(folder, "p2-0-5", **{"saddle": r2})
        saddles = exrecords.read_saddles(folder)
        by_scan = {s.scan: s for s in saddles}
        m1 = exstatus.route_marks(folder, document, by_scan["p1-0-5"])
        m2 = exstatus.route_marks(folder, document, by_scan["p2-0-5"])
        states = exstatus.route_states(folder, document, saddles)
        check("physical RC within tolerance stays first_step",
              m1["first_step"] is True and states.get("p1-0-5") == "first",
              f"{m1} {states}")
        check("RC hundreds of kJ/mol below reference is not first_step",
              m2["first_step"] is False and states.get("p2-0-5") == "not connected",
              f"{m2} {states}")
        exrecords.write_plan(folder, _route_plan())
        code, out, err = pot_step_route(root, folder, "--status")
        lines = out.splitlines()
        check("pot status prints the good first step's height and the bogus "
              "end's barrier with no height",
              any(line.startswith("ts-00  p1-0-5  height +39.40 kJ/mol")
                  for line in lines)
              and any(line.startswith("ts-01  p2-0-5  Not connected  barrier "
                                      "+446.30 kJ/mol") for line in lines),
              f"{code} {out[-800:]} {err[-200:]}")
        index = exstatus.ranked_index(
            folder, document, saddles,
            {"p1-0-5": m1, "p2-0-5": m2},
            (_route_plan()["grids"], {}))
        check("ranked index ranks only the genuine first step",
              [r["scan"] for r in index["ranked"]] == ["p1-0-5"]
              and [r["scan"] for r in index["not_connected"]] == ["p2-0-5"],
              f"{json.dumps(index)}")


def test_a_reaction_and_its_reverse_are_one_group():
    print("\n#358: the same reaction read both ways is one table row")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        one = _route_saddle(folder, "p1-0-5", bench_pair_atoms(2.10),
                            bench_pair_atoms(1.40), energy=-75.0)
        two = _route_saddle(folder, "p2-0-5", bench_pair_atoms(1.40),
                            bench_pair_atoms(2.10), energy=-75.01)
        groups = exstatus.route_groups(folder, document, [one, two])
        check("one reaction read both ways is one row of the table",
              len(groups["reactions"]) == 1,
              f"{len(groups['reactions'])} reactions")


def test_ts_early_stops_on_dry_tail_and_resumes_with_no_early_stop():
    print("\n#662: pot ts early-stops on a dry tail after a hit (not on 0 basins) and resumes with --no-early-stop")
    import json
    import tempfile
    from pathlib import Path
    from unittest import mock

    from chemchi.core import pot_step_route as exroute
    from chemchi.core.pot_shared import scan_folder_name

    total = 25
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": rank, "entry": _explore_entry(False, f"c{rank}"),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}
                   for rank in range(1, total + 1)],
            poses=[bench_pair_at(2.0)])
        names = {scan_folder_name(grid) for grid in plan["grids"]}
        first_name = scan_folder_name(plan["grids"][0])
        check("the plan grids one Driver set per Candidate, under a ceiling",
              len({grid["answer"] for grid in plan["grids"]}) == total
              and plan["ceiling"] is not None,
              f"{len(plan['grids'])} grids, ceiling {plan['ceiling']}")
        # 1) A dry prefix with 0 basins must NOT early-stop (regression: explore-9 R36/R37).
        with _route_env(root, folder, root / "prepared",
                        modes={name: "first" for name in names}):
            code0, out0, err0 = pot_step_route(
                root, folder, "--ts", "--json", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        doc0 = json.loads(out0) if code0 == 0 else {}
        check("0-basin dry prefix runs all Driver sets without early stopping",
              code0 == 0 and "early_stopped" not in doc0
              and doc0.get("scans") == len(names),
              f"{code0} scans={doc0.get('scans')} early_stopped={doc0.get('early_stopped')} {err0[-300:]}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": rank, "entry": _explore_entry(False, f"c{rank}"),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}
                   for rank in range(1, total + 1)],
            poses=[bench_pair_at(2.0)])
        names = {scan_folder_name(grid) for grid in plan["grids"]}
        first_name = scan_folder_name(plan["grids"][0])
        # 2) Once set 0 finds a basin, 20 dry sets trigger early stop at 21 of 25.
        from chemchi.core.graph import Graph
        basin_graph = Graph(("C", "C"), {0: {1: 1}, 1: {0: 1}})

        def fake_low(self, name, reactants):
            return basin_graph if name == first_name else None

        with mock.patch.object(exroute._RouteRun, "_low_first_step_graph", fake_low), \
             _route_env(root, folder, root / "prepared",
                        modes={name: "first" for name in names}):
            code, out, err = pot_step_route(
                root, folder, "--ts", "--json", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        document = json.loads(out) if code == 0 else {}
        check("dry-tail run after 1 basin early-stops at 21 of 25 Driver sets",
              code == 0
              and document.get("early_stopped") == {
                  "ran": 21, "total": total, "basins": 1, "dry": 20}
              and any("early stop: ran 21 of 25 Driver sets" in note
                      for note in document.get("notes") or []),
              f"{code} scans={document.get('scans')} "
              f"early_stopped={document.get('early_stopped')} "
              f"notes={document.get('notes')} {err[-300:]}")
        with mock.patch.object(exroute._RouteRun, "_low_first_step_graph", fake_low), \
             _route_env(root, folder, root / "prepared",
                        modes={name: "first" for name in names}):
            code2, out2, err2 = pot_step_route(
                root, folder, "--ts", "--no-early-stop", "--json",
                "--orca", str(standins["orca"]), "--xtb", str(xtb),
                "--crest", str(standins["crest"]), "--cores", "1")
        document2 = json.loads(out2) if code2 == 0 else {}
        check("--no-early-stop resumes and runs all remaining Driver sets",
              code2 == 0 and "early_stopped" not in document2
              and document2.get("scans") == len(names),
              f"{code2} scans={document2.get('scans')} expected={len(names)} "
              f"keys={list(document2)} {err2[-300:]}")


def test_a_lower_pass_in_a_later_run_is_one_saddle():
    print("\n#358: a lower pass in a later run is the same saddle, with one IRC")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _flexible_route_folder(root, 2, 2)
        firsts = {entry["name"] for entry in plan["aligned"]
                  if entry["conformers"]["B"] == 1}
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--starts", "1")
        planned = [item for item in plan["grids"]
                   if item["start"] in firsts and item["answer"] == 1]
        exrecords.write_plan(folder, {**plan, "grids": planned})
        first = exshared.scan_folder_name(planned[0])
        modes = {exshared.scan_folder_name(item): "last"
                 for item in plan["grids"]}
        modes[first] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            t_code, t_out, t_err = _route_ts(root, folder, standins, xtb)
        other = exshared.scan_folder_name(
            next(item for item in plan["grids"]
                 if item["start"] not in firsts and item["answer"] == 1))
        modes[other] = "interior"
        prepared = _route_prepare(root, folder, plan, modes,
                                  full={other: (-75.0 - 0.1 / 2625.5, -461.0)})
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--starts", "2")
            t2_code, t2_out, t2_err = _route_ts(root, folder, standins, xtb)
        saddles = exrecords.read_saddles(folder)
        check("the second guess of one saddle gets no second IRC",
              t_code == 0 and code == 0 and t2_code == 0
              and not (folder / "grids" / other / "irc").exists(),
              f"{[s.scan for s in saddles]} {(t_out + t_err + t2_out + t2_err)[-300:]}")
        check("the table counts one saddle", len(saddles) == 1,
              f"{len(saddles)} saddles")


def test_a_merged_ts_stays_readable_in_pot_status():
    print("\n#345: a merged TS keeps both jobs and every folded mode in "
          "pot status")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None)
        names = [exshared.scan_folder_name(scan) for scan in plan["grids"]]
        check("the plan holds two grids, one per Candidate", len(names) >= 2,
              f"{names}")
        if len(names) < 2:
            return
        modes = {name: "interior" for name in names}
        # Every full OptTS is one saddle: equal optimised energies and the
        # same stiff mode. Each also has a soft imaginary mode, so a matched
        # pass carries two modes and the folded line must keep both.
        full = {name: (-75.0, (-460.0, -20.0)) for name in names}
        prepared = _route_prepare(root, folder, plan, modes, full=full)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        saddles = exrecords.read_saddles(folder)
        passes = exrecords.read_passes(folder)
        _code, text, _err = pot_step_route(root, folder, "--status")
        kept = saddles[0].scan if saddles else None
        folded = next((name for name, _record in passes if name != kept), None)
        check("the guesses wrote one saddle", code == 0 and len(saddles) == 1,
              f"{code} {[s.scan for s in saddles]} {(out + err)[-400:]}")
        check("pot status names both TS jobs",
              kept is not None and f"grids/{kept}/full" in text
              and folded is not None and f"grids/{folded}/full" in text,
              f"kept {kept} folded {folded} {text[:400]}")
        line = next((line for line in text.splitlines()
                     if "merged into" in line and folded is not None
                     and f"grids/{folded}/full" in line), "")
        check("a line names the folded job and every one of its modes",
              folded is not None and f"grids/{kept}/full" in line
              and "-460.00" in line and "-20.00" in line,
              line or text[-600:])


@without_guess_dedup()
def test_a_folded_ts_is_named_under_the_saddle_it_merged_into():
    print("\n#345: a pass within the merge thresholds of two kept saddles is "
          "named under the one the merge kept, never both")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _flexible_route_folder(root, 4, 4)
        plan = plan_doc(folder)
        names = [exshared.scan_folder_name(scan) for scan in plan["grids"]
                 if scan["answer"] == 1]
        modes = {name: "interior" for name in names}
        # 0.25 kJ/mol apart: the merge keeps the first and fourth passes and
        # folds the second and third into the first, though each is also
        # within 0.25 of the other.
        step = 0.25 / EH_TO_KJ_PER_MOL
        offsets = [0.0, 1.0, 1.0, 2.0]
        full = {name: (-75.0 + offsets[index] * step, (-460.0, -20.0))
                for index, name in enumerate(names)}
        prepared = _route_prepare(root, folder, plan, modes, full=full)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        saddles = exrecords.read_saddles(folder)
        passes = exrecords.read_passes(folder)
        kept = {record.scan for record in saddles}
        folded = [name for name, _record in passes if name not in kept]
        ordered = [name for name, _value in sorted(full.items(),
                                                   key=lambda item: item[1][0])]
        _code, text, _err = pot_step_route(root, folder, "--status")
        lines = [line for line in text.splitlines() if "merged into" in line]
        check("the run keeps two saddles and folds the other two passes",
              code == 0 and len(saddles) == 2 and len(folded) == 2,
              f"{code} {[s.scan for s in saddles]} {folded} "
              f"{(out + err)[-400:]}")
        check("each folded pass is named on exactly one line",
              len(lines) == 2
              and all(sum(f"grids/{name}/full" in line for line in lines) == 1
                      for name in folded),
              f"{lines}")
        between = ordered[1] if len(ordered) > 1 else None
        check("the pass between two kept saddles names the lower one",
              between is not None and any(
                  f"grids/{between}/full" in line
                  and f"grids/{ordered[0]}/full" in line for line in lines),
              f"{between} {ordered[:2]} {lines}")


def test_no_tier_writes_a_step_view():
    print("\n--plan-only and pot ts write no reactions.md and no ts/: pot "
          "status is the only way to read a step")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        xtb = route_xtb(root)
        standins = bench_arm_standins(root)

        def views():
            return [name for name in ("reactions.md", "ts")
                    if (folder / name).exists()]

        with _route_env(root, folder, root):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("--plan-only writes no view",
              code == 0 and views() == [], f"{code} {views()} {err[-300:]}")
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_ts(root, folder, standins, xtb)
        check("pot ts writes no view and names none it wrote",
              code == 0 and views() == [] and "reactions.md" not in out + err,
              f"{code} {views()} {(out + err)[-300:]}")


def test_the_funnel_reads_the_route():
    print("\n#358: the funnel's text and counts are the route's records")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None)
        names = [exshared.scan_folder_name(scan) for scan in plan["grids"]]
        # Hand-made records: two grids, two guesses, one gate pass, two
        # saddles, one verified.
        for scan in plan["grids"]:
            _grid_with_guess(folder, scan)
        for name in names:
            (folder / "grids" / name / "full").mkdir(parents=True, exist_ok=True)
        write_grid_section(folder, names[0], **{"pass": {}})
        document = candidates_doc(folder)
        _route_saddle(folder, names[0], bench_pair_atoms(2.10),
                      bench_pair_atoms(1.40))
        _route_saddle(folder, names[1], bench_pair_atoms(1.80),
                      bench_pair_atoms(1.30), verified=False)
        funnel = exstatus.route_funnel(folder, document, plan)
        check("the counts are Candidates 2, one coordinate for the two grids, "
              "grids 2, guesses 2, under the ceiling 2, gate passed 1, "
              "saddles 2, verified 1",
              funnel == {"candidates": 2, "coordinates": 1, "grids": 2,
                         "under_ceiling": 2, "aligned": 2,
                         "guesses": 2, "gate_passed": 1, "saddles": 2,
                         "verified": 1},
              f"{funnel}")


def test_the_route_adds_little_between_jobs():
    print("\n#368: 40 or more stand-in scans at --cores 2 leave a median gap under 2 s")
    import statistics
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Six Aligned ECs of one Candidate are six grids, each a coordinate
        # grid of several xtb scans, run at --cores 2.
        folder, plan, standins, xtb = _flexible_route_folder(root, 6, 6)
        plan = plan_doc(folder)
        plan = {**plan, "grids": [item for item in plan["grids"]
                                  if item["answer"] == 1]}
        exrecords.write_plan(folder, plan)
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        firsts = [exshared.scan_folder_name(scan) for scan in plan["grids"]][:3]
        for number, name in enumerate(firsts):
            modes[name] = "interior"
        prepared = _route_prepare(
            root, folder, plan, modes,
            full={name: (-75.0 - 1.0 * number / 2625.5, -460.0 - 10 * number)
                  for number, name in enumerate(firsts)})
        # --cores 2 gives ORCA `%pal nprocs 2`, which `chemchi run` refuses
        # with no mpirun on PATH, as on CI: a stand-in lets the jobs start.
        (root / "bin").mkdir(exist_ok=True)
        mpirun = root / "bin" / "mpirun"
        mpirun.write_text("#!/bin/sh\n")
        mpirun.chmod(0o755)
        saved_path = os.environ.get("PATH")
        os.environ["PATH"] = str(root / "bin") + os.pathsep + (saved_path or "")
        try:
            with _route_env(root, folder, prepared, modes):
                code, out, err = pot_step_route(root, folder, "--ts",
                                          "--orca", str(standins["orca"]),
                                          "--xtb", str(xtb),
                                          "--crest", str(standins["crest"]),
                                          "--cores", "2")
        finally:
            if saved_path is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = saved_path
        rows = sorted((json.loads(line) for line in
                       (folder / "timings.jsonl").read_text().splitlines()),
                      key=lambda row: row["start"])
        scans = [row for row in rows if row["kind"] == "scan"]
        check("forty or more scans ran", code == 0 and len(scans) >= 40,
              f"{code} {len(scans)} {(out + err)[:300]}")
        # The gap is what chemchi adds before a job starts: from the latest
        # end of a job that finished before it to its own start, whatever
        # that job's kind (#368: "between one job's end and the next job's
        # start on the same slot"). Comparing only same-kind neighbours
        # would count the other stage's job in between as a gap.
        for kind in ("scan", "full", "irc"):
            gaps = []
            for row in rows:
                if row["kind"] != kind:
                    continue
                ended = [other["end"] for other in rows
                         if other is not row and other["end"] <= row["start"]]
                if ended:
                    gaps.append(row["start"] - max(ended))
            median = statistics.median(gaps) if gaps else 0.0
            check(f"the median gap before a {kind} job is under 2 s",
                  len(gaps) >= 2 and median < 2.0,
                  f"{len(gaps)} gaps, median {median} {gaps[:10]}")


def test_status_is_quick_on_a_large_route():
    print("\n#368: --status on 200 saddles starts no more than five processes")
    import tempfile
    from pathlib import Path
    from unittest import mock

    from chemchi.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        write_plan_doc(folder, _route_plan())
        for index in range(200):
            scan = f"p1-{index}-{index + 1}"
            write_grid_section(folder, scan, saddle={
                "scan": scan, "kind": "grid", "answer": 1,
                "job": f"grids/{scan}/full", "energy_eh": -75.0 + index * 1e-4,
                "imaginary": -400.0 - index, "imaginary_modes": [-400.0],
                "height_kj": 40.0, "verified": True, "no_irc": False,
                "reaction": {"formed": [], "broken": []},
                "ends": None, "rc_energy_eh": None, "pc_energy_eh": None,
                "barrier_kj": None})
        started = []
        real = chain.subprocess.Popen

        def counted(*args, **kwargs):
            started.append(args[0] if args else kwargs.get("args"))
            return real(*args, **kwargs)

        with mock.patch.object(chain.subprocess, "Popen", counted):
            code, status, err = run_json([
                "--root", str(root), "--liveness", "mtime", "--no-cache",
                "pot", "status", str(folder)])
        check("--status names the 200 saddles",
              code == 0 and len(status.get("saddles") or []) == 200,
              f"{code} {len(status.get('saddles') or [])} {err[-300:]}")
        check("it starts no more than five processes itself",
              len(started) <= 5, f"{len(started)} {started[:8]}")


def test_status_returns_each_of_many_grids_under_its_own_candidate():
    print("\n#558: --status on 210 starts puts each grid under its own "
          "Candidate, and opens each start's record at most once")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        base = document["candidates"][0]
        document["candidates"] = [
            {**json.loads(json.dumps(base)), "rank": rank,
             "changes": [{"kind": "formed", "atoms": [["A", 0], ["B", rank]]}]}
            for rank in range(1, 21)]
        write_candidates_doc(folder, document)
        # Candidate k holds k starts and k grids: 210 in all, so a grid placed
        # under any other Candidate changes that Candidate's count.
        aligned, grids = [], []
        for rank in range(1, 21):
            for number in range(rank):
                start = f"s{rank:02d}-a{number + 1}b1-{rank * 100 + number:08x}"
                directory = folder / "starts" / start
                directory.mkdir(parents=True)
                (directory / "start.json").write_text(json.dumps({
                    "schema": 1, "name": start}))
                aligned.append({"name": start, "answer": rank,
                                "strained": False})
                grids.append({
                    "name": f"{start}-g-{number:08x}", "start": start,
                    "answer": rank, "drivers": [[0, rank]],
                    "axes": [{"atoms": [0, rank], "kind": "approach",
                              "begin": 2.0, "end": 1.82, "points": 2,
                              "driver": 0}],
                    "atoms": [0, rank], "changes": [], "consequences": [],
                    "set": document["candidates"][rank - 1]["changes"]})
        plan = {"candidates": [], "solvent": None,
                "ceiling": 250.0, "starts": 2, "pool": {}, "poses": [],
                "aligned": aligned, "grids": grids, "conformers": None,
                "crest": {}}
        exrecords.write_plan(folder, plan)
        opened: dict = {}
        real_read_text = Path.read_text
        real_read_bytes = Path.read_bytes

        def counted_text(self, *args, **kwargs):
            if "aligned" in self.parts:
                opened[str(self)] = opened.get(str(self), 0) + 1
            return real_read_text(self, *args, **kwargs)

        def counted_bytes(self, *args, **kwargs):
            if "aligned" in self.parts:
                opened[str(self)] = opened.get(str(self), 0) + 1
            return real_read_bytes(self, *args, **kwargs)

        Path.read_text, Path.read_bytes = counted_text, counted_bytes
        started = time.time()
        try:
            code, status, err = run_json([
                "--root", str(root), "--liveness", "mtime", "--no-cache",
                "pot", "status", str(folder), "--all"])
        finally:
            Path.read_text, Path.read_bytes = real_read_text, real_read_bytes
        took = time.time() - started
        print(f"  --status on 210 starts: {took:.2f} s")
        rows = {row["rank"]: row for row in (status or {}).get("candidates") or []}
        check("each Candidate's row counts exactly its own grids",
              code == 0 and len(rows) == 20
              and all(rows[rank]["grids"] == rank for rank in rows),
              f"{code} {[(r, rows[r]['grids']) for r in sorted(rows)]} "
              f"{err[-200:]}")
        check("status counts 210 starts and 210 grids",
              (status or {}).get("plan", {}).get("aligned") == 210
              and (status or {}).get("funnel", {}).get("aligned") == 210
              and (status or {}).get("plan", {}).get("grids") == 210,
              f"{(status or {}).get('plan')} {(status or {}).get('funnel')}")
        check("status opens each start's record at most once",
              all(count <= 1 for count in opened.values()),
              f"{[(path, count) for path, count in opened.items() if count > 1][:3]}")


def test_a_replan_drops_the_starts_and_grids_of_a_gone_candidate():
    print("\n#558: a grid's records filter by the plan that now stands: a "
          "Candidate the document no longer names has no start or grid in the "
          "plan, status or --ts, though its folders remain")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _flexible_route_folder(
            root, 3, 2, smiles=("C=O", "OCCC"))
        owners = sorted({grid["answer"] for grid in plan["grids"]})
        check("the first plan holds grids of several Candidates",
              len(owners) >= 2, f"{owners}")
        kept = owners[0]
        old_names = {entry["name"] for entry in plan["aligned"]
                     if entry["answer"] != kept}
        document = candidates_doc(folder)
        document["candidates"] = [candidate for candidate in
                                  document["candidates"]
                                  if candidate["rank"] == kept]
        write_candidates_doc(folder, document)
        code, out, err = _route_plan_run(root, folder, standins, xtb,
                                         "--starts", "2")
        narrowed = plan_doc(folder)
        check("the narrower plan holds only the kept Candidate's starts and "
              "grids",
              code == 0 and narrowed["aligned"]
              and {entry["answer"] for entry in narrowed["aligned"]} == {kept}
              and {grid["answer"] for grid in narrowed["grids"]} == {kept},
              f"{code} {sorted({e['answer'] for e in narrowed['aligned']})} "
              f"{(out + err)[-300:]}")
        check("the gone Candidate's start folders remain on disk",
              all((folder / "starts" / name).is_dir() for name in old_names),
              f"{sorted(old_names)[:3]}")
        code, status, err = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        listed = {grid["name"] for grid in (status or {}).get("grids") or []}
        check("--status lists only the kept Candidate's grids",
              code == 0 and listed == {exshared.scan_folder_name(grid)
                                       for grid in narrowed["grids"]},
              f"{code} {sorted(listed)[:4]} {err[-200:]}")
        modes = {exshared.scan_folder_name(grid): "last"
                 for grid in narrowed["grids"]}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        ran = {path.name for path in (folder / "grids").iterdir()}
        check("--ts runs only the kept Candidate's grids",
              code == 0 and ran == set(modes), f"{code} {sorted(ran)[:4]} "
              f"{(out + err)[-200:]}")


def test_status_starts_no_process_with_crest_searches():
    print("\n#314: --status reads a CREST search's own output and starts no "
          "process")
    import re
    import tempfile
    from pathlib import Path
    from unittest import mock

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 7, 3)
        code, out, err = _crest_plan(root, folder)
        # Change each search's own log after the plan: only a fresh file read
        # can report these values, and the plan's stored record cannot (#314).
        wanted = {}
        for name, conformers, lowest in (("A", 11, -13.25), ("B", 5, -14.5)):
            path = folder / "pools" / name / "job.out"
            text = path.read_text().replace("-12.51000", f"{lowest:.5f}")
            text = re.sub(r"(number of unique conformers for further calc\s+)\d+",
                          rf"\g<1>{conformers}", text)
            path.write_text(text)
            wanted[name] = (conformers, lowest)
        started = []

        def refused(*args, **kwargs):
            started.append(args[0] if args else kwargs.get("args"))
            raise AssertionError("--status started a process: "
                                 f"{started}")

        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache",
                "pot", "status", str(folder)]
        with mock.patch.object(subprocess, "run", refused), \
                mock.patch.object(subprocess, "Popen", refused):
            code, status, err = run_json(argv)
        crest = (status or {}).get("crest") or {}
        check("--status exits 0 and starts no process",
              code == 0 and not started,
              f"{code} {started[:4]} {err[-300:]}")
        check("it reports each search's own conformer count and lowest energy",
              all(name in crest
                  and crest[name]["conformers"] == conformers
                  and abs(crest[name]["lowest_eh"] - lowest) < 1e-9
                  for name, (conformers, lowest) in wanted.items()),
              f"{crest} wanted {wanted}")


def test_a_guess_merged_into_another_candidates_saddle_is_not_gate_failed():
    print("\n#379: a Candidate whose guess merged reads its saddle, not gate "
          "failed")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None)
        names = [exshared.scan_folder_name(scan) for scan in plan["grids"]]
        one, two = names[0], names[1]
        modes = {one: "interior", two: "interior"}
        full = {one: (-75.0, -460.0), two: (-75.0001, -460.5)}
        prepared = _route_prepare(root, folder, plan, modes, full=full)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        document = candidates_doc(folder)
        rows = {row["rank"]: row
                for row in exstatus.read_status(folder, document)["candidates"]}
        check("the Candidate reads the merged saddle",
              code == 0 and rows[1]["saddles"] == 1,
              f"{code} {[(r['rank'], r['stage'], r['saddles']) for r in rows.values()]}")
        check("it does not read gate failed",
              rows[1]["stage"] != "gate failed",
              f"{[(r['rank'], r['stage']) for r in rows.values()]}")


def test_a_finished_full_optts_with_a_gate_failure_reads_gate_failed():
    print("\na finished full OptTS that failed the gate reads gate failed")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        for item in plan["grids"]:
            _finish_scan(folder, item)
        full = folder / "grids" / name / "full"
        full.mkdir(parents=True)
        (full / "job.out").write_text("****ORCA TERMINATED NORMALLY****\n")
        document = candidates_doc(folder)
        rows = {row["rank"]: row["stage"]
                for row in exstatus.read_status(folder, document)["candidates"]}
        check("a finished full OptTS that failed the gate reads gate failed",
              rows[1] == "gate failed", f"{rows}")


def test_a_running_optts_is_not_job_failed():
    print("\n#379: an OptTS whose output is still growing reads running")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        for item in plan["grids"]:
            _finish_scan(folder, item)
        active = folder / "grids" / name / "full"
        active.mkdir(parents=True)
        (active / "job.out").write_text("GEOMETRY OPTIMIZATION CYCLE 3\n")
        from chemchi.core import runner
        runner.write_pidfile(active, "job", os.getpid(), "orca")
        document = candidates_doc(folder)
        rows = {row["rank"]: row["stage"]
                for row in exstatus.read_status(folder, document)["candidates"]}
        check("an OptTS with output still growing reads running, not job "
              "failed", rows[1] == "running", f"{rows}")


def test_a_gone_candidate_is_not_answered_by_its_old_rank():
    print("\n#379: a saddle whose set has left the document answers to no "
          "Candidate and stays in pot status")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entries = [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}]
        folder, plan, standins, xtb = _route_folder(
            root, entries, poses=[bench_pair_at(2.0)])
        scan = plan["grids"][0]
        name = exshared.scan_folder_name(scan)
        document = candidates_doc(folder)
        recorded_set = document["candidates"][0]["changes"]
        other = json.loads(json.dumps(document["candidates"][0]))
        other["changes"] = [{"bond": [0, 1], "kind": "forming"}]
        document["candidates"] = [other]
        write_grid_section(folder, name, answer={
            "answer": 1, "atoms": scan["atoms"], "changes": scan["changes"],
            "set": recorded_set})
        rank = exrecords.scan_answer_rank(document, scan,
                                                  exrecords.read_answers(folder))
        check("a saddle whose set has gone answers to no Candidate",
              rank is None, f"{rank}")
        record = _route_saddle(folder, name, bench_pair_atoms(2.10),
                               bench_pair_atoms(1.40))
        record["kind"] = "grid"
        write_grid_section(folder, name, saddle=record)
        write_candidates_doc(folder, document)
        code_status, status, err_status = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        check("its saddle stays in pot status under no Candidate",
              code_status == 0
              and [(row["scan"], row["candidate"]) for row in status["ranked"]]
              == [(name, None)], f"{code_status} {status and status['ranked']} "
              f"{err_status[-200:]}")


def _status_with_a_lower_ceiling(root, folder, standins, xtb):
    arms = ["--orca", str(standins["orca"]), "--xtb", str(xtb),
            "--crest", str(standins["crest"]), "--cores", "1"]
    with _route_env(root, folder, root / "prepared"):
        code, out, err = pot_step_route(root, folder, "--plan", "--ceiling",
                                        "250", *arms)
        assert code == 0, (out + err)[-400:]
        code, document, err = pot_step_route(root, folder, "--status", "--json",
                                            *arms)
        assert code == 0, (document + err)[-400:]
        text_code, text, text_err = pot_step_route(root, folder, "--status",
                                                  *arms)
    return json.loads(document), text, text_code != 0 or bool(text_err)





def test_a_killed_optts_reads_job_failed():
    from pathlib import Path
    print("\n#380: a killed OptTS with no process and no error line reads "
          "job failed")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        for scan in plan["grids"]:
            name = exshared.scan_folder_name(scan)
            _finish_scan(folder, scan)
            (folder / "grids" / name / "full").mkdir(exist_ok=True)
            (folder / "grids" / name / "full" / "job.out").write_text(
                "                                 * O   R   C   A *\n"
                "GEOMETRY OPTIMIZATION CYCLE   3\n")
            os.utime(folder / "grids" / name / "full" / "job.out",
                     (1, 1))
        document = candidates_doc(folder)
        row = exstatus.read_status(folder, document)["candidates"][0]
        check("a killed OptTS, no process, isn't running",
              row["stage"] == "job failed", f"stage {row['stage']}")


def test_a_second_ts_leaves_the_first_routes_record():
    """One route owns a folder's jobs: a second --ts refuses, and the first's
    route.pid survives (#358, review 5)."""
    from pathlib import Path
    print("\n#358 review 5: a second --ts refuses while one runs")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, standins, xtb = _one_candidate(root)
        exruntime.write_route_pid(folder)   # this process stands in for a live route
        before = (folder / "route.pid").read_text()
        code, out, err = pot_step_route(root, folder, "--ts",
                                  "--orca", str(standins["orca"]),
                                  "--xtb", str(xtb),
                                  "--crest", str(standins["crest"]),
                                  "--cores", "1")
        check("the second --ts exits non-zero and names the running one",
              code != 0 and "another pot ts is running" in out + err,
              f"{code} {(out + err)[-300:]}")
        check("the first route's record is untouched",
              (folder / "route.pid").read_text() == before
              and not (folder / "route.stopped").exists(),
              (folder / "route.pid").read_text())
        exruntime.clear_route_pid(folder)


def test_a_stop_marker_beats_a_fresh_file_under_mtime():
    """A stopped xtb job with no log reads stopped under mtime even while its
    files are fresh: file age isn't a live process (#358, gate 65, review 5)."""
    from pathlib import Path
    from chemchi.core import runner
    print("\n#358 review 5: a stopped no-log job under mtime")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "xjob"
        job.mkdir()
        (job / "start.xyz").write_text("2\n\nH 0 0 0\nH 0 0 0.74\n")
        (job / "job.xtb").write_text("xtb start.xyz --opt\n")
        # The job file predates the run's files, so the fresh file below is
        # this run's, and mtime liveness reads it as running.
        old = __import__("time").time() - 30
        os.utime(job / "start.xyz", (old, old))
        os.utime(job / "job.xtb", (old, old))
        # A run's fixed-name files carry its stem as namespace.
        (job / "job.xtbrestart").write_text("restart\n")
        runner.stopped_marker_path(job, "job").write_text("")
        code, document, err = run_json(["--root", str(root), "--liveness", "mtime",
                                     "--no-cache", "show", "xjob/job.xtb"])
        status = (document or {}).get("job", {}).get("status")
        check("the stopped job reads stopped under mtime",
              status == "stopped", f"{status} {err[-200:]}")


def test_a_second_tier_changes_nothing_while_a_route_runs():
    """One route owns a folder: a second --ts that would replan, or a --plan,
    refuses before it writes anything (#358, gate 71, review 6)."""
    print("\n#358 review 6: a replanning tier refuses before writing")
    for tier, flags in (("--ts", ("--starts", "1")), ("--ts", ("--starts", "4")),
                        ("--ts", ("--ceiling", "40")), ("--plan", ())):
        code, text, changed = _a_second_tier_leaves_the_folder(tier, *flags)
        label = " ".join((tier,) + flags)
        check(f"{label} refuses while a route runs",
              code != 0 and "another pot ts is running" in text,
              f"{code} {text[-300:]}")
        check(f"{label} changes nothing in the folder", not changed,
              f"changed: {changed}")


def test_a_guess_waiting_for_its_full_optts_is_not_gate_failed():
    from pathlib import Path
    print("\n#381: a guess waiting for its full OptTS reads running while "
          "the route lives, and stopped after it has gone")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _one_candidate(root)
        for scan in plan["grids"]:
            name = exshared.scan_folder_name(scan)
            _finish_scan(folder, scan)
            (folder / "grids" / name / "full").mkdir(exist_ok=True)
            (folder / "grids" / name / "full" / "job.inp").write_text(
                "! OptTS\n")
        document = candidates_doc(folder)
        exruntime.write_route_pid(folder)
        alive = exstatus.read_status(folder, document)["candidates"][0]
        (folder / "route.pid").unlink()
        gone = exstatus.read_status(folder, document)["candidates"][0]
        check("while the route lives, the waiting guess reads running",
              alive["stage"] == "running", f"stage {alive['stage']}")
        check("after the route is gone, the waiting guess reads stopped",
              gone["stage"] == "stopped", f"stage {gone['stage']}")


@without_guess_dedup()
def test_lowering_starts_keeps_a_found_ts():
    print("\n#367: --starts 3 then --starts 1 keeps the third start's saddle")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _flexible_route_folder(root, 3, 3)
        widened = plan_doc(folder)
        thirds = {entry["name"] for entry in widened["aligned"]
                  if entry["conformers"]["B"] == 3}
        third = next(exshared.scan_folder_name(scan) for scan in widened["grids"]
                     if scan["start"] in thirds and scan["answer"] == 1)
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in widened["grids"]}
        modes[third] = "interior"
        prepared = _route_prepare(root, folder, widened, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        check("the third start's saddle is found",
              code == 0 and record_section(folder / "grids" / third, "saddle") is not None,
              f"{code} {(out + err)[-300:]}")
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                         "--starts", "1")
            code, out, err = _route_ts(root, folder, standins, xtb)
        code_status, status, err_status = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        check("--starts 1 keeps the saddle in pot status",
              code == 0 and code_status == 0
              and third in [saddle["scan"] for saddle in status["saddles"]],
              f"{code} {(out + err)[-300:]} {err_status[-200:]}")


def test_an_open_exploration_starts_at_two():
    print("\n#369: open exploration stores two starts, as a known reaction does")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, out, err = _propose_enumerate(root)
        document = (candidates_doc(root)
                    if code == 0 else None)
        check("an open enumeration stores starts 2",
              failed is None and document is not None
              and document["source"] == {"kind": "enumerated"}
              and document["starts"] == 2,
              f"{failed or ''} exit {code} "
              f"{document and document.get('starts')} {(out + err)[:300]}")


def test_a_known_reaction_reports_its_hit():
    print("\n#369: a saddle whose IRC is the mapped set's reaction reads as a "
          "hit; another reaction beside it isn't")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        document["source"] = {"kind": "mapped", "value": "a mapped reaction"}
        document["ceiling"] = None
        write_candidates_doc(folder, document)
        _route_saddle(folder, "p1-0-5", bench_pair_atoms(2.10),
                      bench_pair_atoms(1.40), energy=-75.0)
        other = list(bench_pair_atoms(1.40))
        other[1] = ("H", 1.40, 1.09, 0.0)
        _route_saddle(folder, "p2-0-5", bench_pair_atoms(1.80), other,
                      energy=-75.0002)
        groups = exstatus.route_groups(folder, document,
                                      exrecords.read_saddles(folder))
        hits = [group for group in groups["reactions"] if group["hit"]]
        others = [group for group in groups["reactions"] if not group["hit"]]
        check("the set's own reaction is a hit", len(hits) == 1, f"{groups}")
        check("another reaction is not a hit", len(others) == 1, f"{groups}")


def test_a_mapped_reaction_has_no_ceiling_on_the_route():
    print("\n#369: a mapped reaction has no ceiling on --plan and --ts; the "
          "screen alone decides")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        document, standins, xtb = _given_reaction_route(
            root, lambda folder: _propose_enumerate(
                folder, "--mapped", BENCH_MAPPED_ETHANE_354))
        plan = plan_doc(root)
        modes = {"__none__": "last"}
        with _route_env(root, root, root / "prepared", modes):
            code, out, err = pot_step_route(root, root, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        check("the mapped document stores no ceiling",
              document["ceiling"] is None, f"{document.get('ceiling')}")
        check("the plan's ceiling is null and the TS tier runs",
              plan["ceiling"] is None and code == 0,
              f"{plan['ceiling']} {code} {(out + err)[:400]}")


def test_explore_refuses_top():
    print("\n#352: --top is an unknown argument")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _screen_folder(root, [{"smiles": "CO", "charge": 0,
                                        "unpaired": 0}])
        code, out, err = pot_step_route(root, folder, "--ts", "--top", "1")
        check("--top is refused as an unknown argument",
              code == 2 and "--top" in (out + err), f"exit {code} {out + err!r}")




def test_the_stand_in_neb_ts_ends_below_its_ts():
    print("\n#344: the stand-in NEB-TS has a real path's shape: its last row is "
          "not its TS, so a reading of the last row cannot pass by accident")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _explore_ts_outputs(root, 1)
        job = root / "c1" / "ec-1" / "ts"
        code, shown, _err = run_chemchi(["show", str(job), "--json"])
        energy = json.loads(shown)["job"]["energy_eh"]
        code2, scan, _err = run_chemchi(["energies", str(job), "--json"])
        rows = [row["energy_eh"] for row in json.loads(scan)["rows"]]
        check("show and energies read the job", code == 0 and code2 == 0 and rows,
              f"{code} {code2} {rows}")
        check("the path's last image lies well below the TS",
              rows and rows[-1] < energy - 0.04, f"{rows} TS {energy}")
        check("the path's peak is an interior image, so the chain goes on",
              rows and max(rows) not in (rows[0], rows[-1]), f"{rows}")


def test_a_one_molecule_set_is_read_on_its_own_atoms():
    print("\n#398: a one-molecule set resolves onto the atoms it names, never "
          "onto a closer symmetry image of them")
    import math

    from chemchi.core import graph as graphs, pool

    # Benzene: a six-fold graph symmetry, so the set's para pair (0, 3) has
    # the image (1, 4), and an elliptical conformer puts that image closer.
    elements = ["C"] * 6 + ["H"] * 6
    bonds = [[i, (i + 1) % 6] for i in range(6)] + [[i, 6 + i] for i in range(6)]
    document = {"schema": 2,
                "partners": [{"label": "A", "job": "A", "smiles": "",
                              "elements": elements, "bonds": bonds}],
                "changes": [{"atoms": [["A", 0], ["A", 3]],
                             "classes": [0, 3], "kind": "formed"}],
                "source": {"kind": "given"}, "resolved": None}

    def ring(radius_x, radius_y):
        atoms = []
        for number in range(6):
            angle = math.radians(60 * number)
            atoms.append(("C", radius_x * math.cos(angle),
                          radius_y * math.sin(angle), 0.0))
        for number in range(6):
            angle = math.radians(60 * number)
            x = radius_x * math.cos(angle)
            y = radius_y * math.sin(angle)
            length = math.hypot(x, y)
            atoms.append(("H", x + 1.08 * x / length, y + 1.08 * y / length,
                          0.0))
        return atoms

    pose = ring(1.45, 1.30)
    named = math.dist(pose[0][1:], pose[3][1:])
    image = math.dist(pose[1][1:], pose[4][1:])
    found = pool.resolve(document, pose)
    check("the closer image really is (1, 4)", image < named,
          f"{image} !< {named}")
    check("the set keeps the atoms it names",
          found is not None and found.changes == ((0, 3),), f"{found}")
    check("its score is that pair's distance, not the image's",
          found is not None and abs(found.score - named) < 1e-9,
          f"{found and found.score} vs {named}")
    broken = graphs.graph(elements, [(i, j, "") for i, j in bonds[:-1]])
    check("a pose whose graph differs is no member of the pool",
          not graphs.identity_isomorphism(
              graphs.graph(elements, [(i, j, "") for i, j in bonds]), broken))


def test_pool_scoring_starts_no_process():
    print("\n#348: scoring a pool runs in process, whatever the pool's size")
    import os
    import subprocess
    from unittest import mock

    from chemchi.core import pool

    documents = [_pool_document() for _ in range(27)]
    poses = [pool.Pose(index, tuple(_pool_atoms(1.8 + 0.005 * index,
                                                 1.9 + 0.005 * (index % 5))),
                       -10.0 - 0.0001 * index)
             for index in range(1, 49)]
    with mock.patch.object(subprocess, "Popen",
                           side_effect=AssertionError("the scorer started a process")), \
            mock.patch.object(subprocess, "run",
                              side_effect=AssertionError("the scorer started a process")), \
            mock.patch.object(os, "fork",
                              side_effect=AssertionError("the scorer started a process")), \
            mock.patch.object(os, "posix_spawn",
                              side_effect=AssertionError("the scorer started a process")):
        shortlists = [pool.shortlist(document, poses, 3) for document in documents]
    check("every Candidate's shortlist was scored with no process started",
          len(shortlists) == 27 and all(len(found) == 3 for found in shortlists),
          [len(found) for found in shortlists])


def test_derive_writes_a_constraints_block():
    print("\n#275: derive --constrain writes a %geom Constraints group with target values")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _derive_job(root, "src")
        code, out, err = _derive(root, "src", "--constrain", "0", "1", "1.5",
                                 "--constrain", "0", "2", "2.0",
                                 "--keywords", "! XTB Opt", "--draft", str(root / "d"),
                                 "--no-focus")
        lines = _geom_lines(root / "d" / "job.inp") if code == 0 else []
        check("the draft's %geom holds both { B ... C } lines and the source's MaxIter",
              code == 0 and lines == ["%geom", "Constraints", "{ B 0 1 1.500 C }",
                                      "{ B 0 2 2.000 C }", "end", "MaxIter 400", "end"],
              f"exit {code} {lines} {(out + err).strip()[:200]}")
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "check", str(root / "d")])
        check("chemchi check accepts the constrained draft",
              code == 0 and "0 error(s)" in out, f"exit {code} {out[-200:]}")

        code, plain, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                  "derive", "src", "--keywords", "! XTB Opt",
                                  "--draft", str(root / "plain"), "--no-focus"])
        code, constrained, err = run_json(["--root", str(root), "--liveness", "mtime",
                                        "--no-cache", "derive", "src", "--constrain",
                                        "0", "1", "1.5", "--keywords", "! XTB Opt",
                                        "--draft", str(root / "c2"), "--no-focus"])
        check("derive --json's keys are the same with and without --constrain",
              plain is not None and constrained is not None and list(plain) == list(constrained),
              f"{list(plain) if plain else None} {list(constrained) if constrained else None}")


def test_derive_replaces_a_constraints_group():
    print("\n#275: a source's own Constraints group is replaced, not added to")
    import tempfile
    from pathlib import Path

    source = ("# chemchi new: smiles O\n"
              "%geom\n"
              "  Constraints\n"
              "    { B 0 1 9.000 C }\n"
              "  end\n"
              "  MaxIter 400\n"
              "end\n"
              "! XTB Opt\n"
              "* xyzfile 0 1 job.xyz\n")
    nested = ("# chemchi new: smiles O\n"
              "%geom Constraints\n"
              "    { B 0 1 9.000 C }\n"
              "  end\n"
              "! XTB Opt\n"
              "* xyzfile 0 1 job.xyz\n")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _derive_job(root, "src", inp=source)
        _derive_job(root, "nested", inp=nested)
        for name in ("src", "nested"):
            code, out, err = _derive(root, name, "--constrain", "0", "2", "2.0",
                                     "--draft", str(root / f"{name}-d"), "--no-focus")
            lines = _geom_lines(root / f"{name}-d" / "job.inp") if code == 0 else []
            check(f"{name}: the draft holds exactly the new constraints",
                  code == 0 and lines.count("{ B 0 2 2.000 C }") == 1
                  and "{ B 0 1 9.000 C }" not in lines,
                  f"exit {code} {lines} {(out + err).strip()[:200]}")


def test_derive_replaces_a_one_line_constraints_group():
    print("\n#283: a one-line Constraints group is replaced, and the %geom around "
          "it stays")
    import tempfile
    from pathlib import Path

    sources = {
        "one-line": ("# chemchi new: smiles O\n"
                     "%geom\n"
                     "  Constraints { B 0 1 C } end\n"
                     "  MaxIter 400\n"
                     "end\n"
                     "! XTB Opt\n"
                     "* xyzfile 0 1 job.xyz\n"),
        "between": ("# chemchi new: smiles O\n"
                    "%geom\n"
                    "  MaxIter 400\n"
                    "  Constraints { B 0 1 C } end\n"
                    "  Calc_Hess true\n"
                    "end\n"
                    "! XTB Opt\n"
                    "* xyzfile 0 1 job.xyz\n"),
        "no group": ("# chemchi new: smiles O\n"
                     "%geom\n"
                     "  MaxIter 400\n"
                     "end\n"
                     "! XTB Opt\n"
                     "* xyzfile 0 1 job.xyz\n"),
        # The opener form on one line, and a one-line group whose line also
        # closes %geom (review 2).
        "opener one-line": ("# chemchi new: smiles O\n"
                            "%geom Constraints { B 0 1 C } end\n"
                            "  MaxIter 400\n"
                            "end\n"
                            "! XTB Opt\n"
                            "* xyzfile 0 1 job.xyz\n"),
        "closing line": ("# chemchi new: smiles O\n"
                         "%geom\n"
                         "  MaxIter 400\n"
                         "  Constraints { B 0 1 C } end end\n"
                         "! XTB Opt\n"
                         "* xyzfile 0 1 job.xyz\n"),
    }
    expected = {
        "one-line": ["%geom", "Constraints", "{ B 0 2 1.500 C }", "end",
                     "MaxIter 400", "end"],
        "between": ["%geom", "Constraints", "{ B 0 2 1.500 C }", "end",
                    "MaxIter 400", "Calc_Hess true", "end"],
        "no group": ["%geom", "Constraints", "{ B 0 2 1.500 C }", "end",
                     "MaxIter 400", "end"],
        "opener one-line": ["%geom", "Constraints", "{ B 0 2 1.500 C }", "end",
                            "MaxIter 400", "end"],
        "closing line": ["%geom", "Constraints", "{ B 0 2 1.500 C }", "end",
                         "MaxIter 400", "end"],
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, source in sources.items():
            _derive_job(root, name, inp=source)
            code, out, err = _derive(root, name, "--constrain", "0", "2", "1.5",
                                     "--draft", str(root / f"{name}-d"), "--no-focus")
            lines = _geom_lines(root / f"{name}-d" / "job.inp") if code == 0 else []
            check(f"{name}: the new group replaces the old one and every other "
                  f"%geom line stays",
                  code == 0 and lines == expected[name], f"exit {code} {lines}")
            code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", "check", str(root / f"{name}-d")])
            check(f"{name}: chemchi check accepts the constrained draft",
                  code == 0 and "0 error(s)" in out, f"exit {code} {out[-200:]}")


def test_derive_push_starts_from_s_not_prev():
    print("\n#287: a push measures its start in --push-start, and keeps the "
          "source's geometry")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _hydride_set(root)
        if failed is None:
            formed, formed_start, broken, broken_start = _push_lengths(root)
            moved = [list(atom) for atom in _HYDRIDE_EC]
            moved[5][1] = 3.2   # the transferring H, 0.3 A from its EC place
            (root / "shapes" / "moved.xyz").write_text(
                f"{len(moved)}\n\n"
                + "".join(f"{element} {x:.6f} {y:.6f} {z:.6f}\n"
                          for element, x, y, z in moved))
            code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", "new",
                                       str(root / "shapes" / "moved.xyz"),
                                       "--charge", "-1", "--mult", "1",
                                       "--draft", str(root / "moved"), "--no-focus"])
            check("the moved EC draft is written", code == 0,
                  f"exit {code} {(out + err).strip()[:200]}")
            code, out, err = _derive(
                root, "moved", "--from-set", str(root / "ec.json"),
                "--stage", "target", "--push", "2/6", "--push-start", "ec",
                "--keywords", "! XTB Opt", "--draft", str(root / "p2"), "--no-focus")
            lines = _geom_lines(root / "p2" / "job.inp") if code == 0 else []
            sum_fc = _RADIUS_H + _RADIUS_C
            expected = _push_lines(formed, (formed_start, broken_start), broken,
                                   (sum_fc * 1.0, sum_fc * 1.6), 2, 6)
            check("the values interpolate from S's lengths, not PREV's",
                  code == 0 and lines == expected,
                  f"exit {code} {lines} expected {expected}")
            geometry = _push_atoms(root / "p2" / "job.xyz") if code == 0 else []
            source = _push_atoms(root / "moved" / "job.xyz")
            check("the draft's coordinates are PREV's, so the step starts from "
                  "the step before it",
                  len(geometry) == len(source)
                  and all(abs(one[1] - other[1]) < 1e-6
                          and abs(one[2] - other[2]) < 1e-6
                          and abs(one[3] - other[3]) < 1e-6
                          for one, other in zip(geometry, source)),
                  f"{geometry[5]} {source[5]}")
        else:
            for label in ("the moved EC draft is written",
                          "the values interpolate from S",
                          "the draft's coordinates are PREV's"):
                check(label, False, failed)


def test_derive_push_takes_an_ec_that_lists_b_first():
    print("\n#287: a push starts from an encounter complex whose atoms list B "
          "before A, as a docking may write it")
    import json
    import math
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _hydride_set(root)
        # The same complex with formaldehyde's four atoms first: the partner
        # numbering is still A then B, the EC's is not.
        swapped = _HYDRIDE_EC[5:] + _HYDRIDE_EC[:5]
        (root / "shapes" / "swapped.xyz").write_text(
            f"{len(swapped)}\n\n"
            + "".join(f"{element} {x:.6f} {y:.6f} {z:.6f}\n"
                      for element, x, y, z in swapped))
        for argv in (["new", str(root / "shapes" / "swapped.xyz"), "--charge", "-1",
                      "--mult", "1", "--draft", str(root / "swapped"), "--no-focus"],
                     ["pot", "propose", "--resolve", "swapped", "--set", str(root / "set.json"),
                      "--out", str(root / "swapped.json")]):
            if failed is None:
                code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                           "--no-cache", *argv])
                if code != 0:
                    failed = f"{argv[0]}: exit {code} {(out + err).strip()}"
        if failed is None:
            formed, broken = json.loads(
                (root / "swapped.json").read_text())["resolved"]["changes"]
            start = (math.dist(swapped[formed[0]][1:], swapped[formed[1]][1:]),
                     math.dist(swapped[broken[0]][1:], swapped[broken[1]][1:]))
            sum_fc = _RADIUS_H + _RADIUS_C
            expected = _push_lines(formed, start, broken, (sum_fc * 1.0, sum_fc * 1.6),
                                   1, 6)
            code, out, err = _derive(
                root, "swapped", "--from-set", str(root / "swapped.json"),
                "--stage", "target", "--push", "1/6", "--push-start", "swapped",
                "--keywords", "! XTB Opt", "--draft", str(root / "p1"), "--no-focus")
            lines = _geom_lines(root / "p1" / "job.inp") if code == 0 else []
            check("step 1/6 from a B-first EC interpolates from that EC's lengths",
                  code == 0 and lines == expected,
                  f"exit {code} {lines} expected {expected} {(out + err).strip()[:200]}")
        else:
            check("step 1/6 from a B-first EC", False, failed)


def test_derive_push_holds_a_broken_bond_past_its_target():
    print("\n#284: a broken bond that starts past its target is held at its start; "
          "the formed bond still walks")
    import math
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _hydride_set(root)
        if failed is None:
            formed, _formed_start, broken, _broken_start = _push_lengths(root)
            # The start: the EC with the broken bond's H moved 2.0 A out along
            # x, past the broken target of 1.6 x its sum (1.712 A).
            far = [list(atom) for atom in _HYDRIDE_EC]
            mover = broken[0] if far[broken[0]][0] == "H" else broken[1]
            anchor = broken[1] if mover == broken[0] else broken[0]
            far[mover][1] = far[anchor][1] - 2.0
            far[mover][2] = far[anchor][2]
            far[mover][3] = far[anchor][3]
            (root / "shapes" / "far.xyz").write_text(
                f"{len(far)}\n\n"
                + "".join(f"{element} {x:.6f} {y:.6f} {z:.6f}\n"
                          for element, x, y, z in far))
            code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                       "--no-cache", "new", str(root / "shapes" / "far.xyz"),
                                       "--charge", "-1", "--mult", "1",
                                       "--draft", str(root / "far"), "--no-focus"])
            if code != 0:
                failed = f"far: exit {code} {(out + err).strip()}"
        if failed is None:
            sum_fc = _RADIUS_H + _RADIUS_C
            formed_start = math.dist(far[formed[0]][1:], far[formed[1]][1:])
            broken_start = math.dist(far[broken[0]][1:], far[broken[1]][1:])
            for step in (1, 6):
                code, out, err = _derive(
                    root, "far", "--from-set", str(root / "ec.json"),
                    "--stage", "target", "--push", f"{step}/6", "--push-start", "far",
                    "--keywords", "! XTB Opt", "--draft", str(root / f"p{step}"),
                    "--no-focus")
                lines = _geom_lines(root / f"p{step}" / "job.inp") if code == 0 else []
                # The broken bond's target is its start, 2.000 A, at every step.
                expected = _push_lines(formed, (formed_start, broken_start), broken,
                                       (sum_fc * 1.0, broken_start), step, 6)
                check(f"step {step}/6 holds the broken bond at {broken_start:.3f} A "
                      f"and walks the formed one",
                      code == 0 and lines == expected,
                      f"exit {code} {lines} expected {expected} "
                      f"{(out + err).strip()[:200]}")
        else:
            check("a broken bond past its target is held", False, failed)


def test_connectivity_names_a_ring_that_left_its_chair():
    print("\nconnectivity: a six-ring that flipped out of its chair")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ring = root / "ring"
        ring.mkdir()
        (ring / "xtb.out").write_text(XTB_OPT_LOG)
        (ring / "xtbopt.log").write_text(XTBOPT_RINGS)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, text, err = run_chemchi([*argv, "connectivity", "ring"])
        lines = text.splitlines()
        check("the ring is named with its formula, second to last before the bond rule",
              code == 0 and len(lines) >= 2
              and lines[-2] == "ring 0-1-2-3-4-5 (C6): heuristic chair reading changed "
                             "(conformer warning): yes -> no",
              f"{code} {text!r} {err!r}")

        code, doc, err = run_json([*argv, "connectivity", "ring"])
        check("--json carries the ring's atoms and its two readings",
              code == 0 and doc is not None
              and doc["rings"] == [{"atoms": [0, 1, 2, 3, 4, 5],
                                    "before": "heuristic chair reading: yes",
                                    "after": "heuristic chair reading: no"}],
              f"{code} {doc} {err!r}")


def _hydrogenated_ring(ring):
    """`ring` with two hydrogens on every carbon, 1.09 A out and 0.8 A up or
    down from the radial direction: 18 atoms with 18 bonds."""
    atoms = list(ring)
    for _, x, y, z in ring:
        reach = math.hypot(x, y) or 1.0
        for sign in (1.0, -1.0):
            vx, vy, vz = x / reach, y / reach, sign * 0.8
            length = math.hypot(vx, vy, vz)
            atoms.append(("H", x + 1.09 * vx / length,
                          y + 1.09 * vy / length, z + 1.09 * vz / length))
    return atoms


def _xtbopt_job(root, name, frames):
    """A `name` job under `root` whose xtb optimisation steps are `frames`."""
    folder = root / name
    folder.mkdir()
    (folder / "xtb.out").write_text(XTB_OPT_LOG)
    (folder / "xtbopt.log").write_text(frames)


def test_connectivity_labels_chair_reading_changes_as_conformer_warnings():
    print("\nconnectivity: a chair reading change is a conformer warning, not a bond change")
    import tempfile
    from pathlib import Path

    forward = ("ring 0-1-2-3-4-5 (C6): heuristic chair reading changed "
               "(conformer warning): yes -> no")
    reverse = ("ring 0-1-2-3-4-5 (C6): heuristic chair reading changed "
               "(conformer warning): no -> yes")
    forward_json = {"atoms": [0, 1, 2, 3, 4, 5],
                    "before": "heuristic chair reading: yes",
                    "after": "heuristic chair reading: no"}
    reverse_json = {"atoms": [0, 1, 2, 3, 4, 5],
                    "before": "heuristic chair reading: no",
                    "after": "heuristic chair reading: yes"}

    chair = _hydrogenated_ring(RING_CHAIR)
    boat = _hydrogenated_ring(RING_BOAT)
    forward_frames = (xtbopt_frame(chair, -5.07) + xtbopt_frame(chair, -5.08)
                      + xtbopt_frame(boat, -5.085))
    back_frames = (xtbopt_frame(boat, -5.07) + xtbopt_frame(chair, -5.08)
                   + xtbopt_frame(chair, -5.085))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _xtbopt_job(root, "ring", forward_frames)
        _xtbopt_job(root, "back", back_frames)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, text, err = run_chemchi([*argv, "connectivity", "ring"])
        lines = text.splitlines()
        check("the default comparison labels the chair-to-boat change as a warning, "
              "with no bond change",
              code == 0 and lines[:2] == [
                  "first printed geometry -> cycle 3: no bond formed or broken (18 bonds)",
                  forward], f"{code} {text!r} {err!r}")

        code, doc, err = run_json([*argv, "connectivity", "ring"])
        check("--json changes only the strings and reports no bond formed or broken",
              code == 0 and doc is not None and doc["bonds"] == 18
              and doc["formed"] == [] and doc["broken"] == []
              and doc["rings"] == [forward_json], f"{code} {doc} {err!r}")

        code, text, err = run_chemchi([*argv, "connectivity", "back"])
        lines = text.splitlines()
        check("the reverse comparison prints the reverse warning",
              code == 0 and forward not in text
              and lines[:2] == [
                  "first printed geometry -> cycle 3: no bond formed or broken (18 bonds)",
                  reverse], f"{code} {text!r} {err!r}")

        code, doc, err = run_json([*argv, "connectivity", "back", "--cycle", "2"])
        check("an addressed reverse --cycle 2 reports boat -> chair",
              code == 0 and doc is not None and doc["rings"] == [reverse_json],
              f"{code} {doc} {err!r}")

        code, doc, err = run_json([*argv, "connectivity", "ring", "--cycle", "1"])
        check("an unchanged addressed --cycle 1 has no ring entry",
              code == 0 and doc is not None and doc["rings"] == [],
              f"{code} {doc} {err!r}")
        code, text, err = run_chemchi([*argv, "connectivity", "ring", "--cycle", "1"])
        check("an unchanged addressed --cycle 1 prints no ring line",
              code == 0 and not any(line.startswith("ring ") for line in text.splitlines()),
              f"{code} {text!r} {err!r}")

        code, text, err = run_chemchi([*argv, "connectivity", "ring", "--list"])
        lines = text.splitlines()
        ring_at = next((k for k, line in enumerate(lines)
                        if line.startswith("ring 0-1-2-3-4-5 ")), None)
        current_at = next((k for k, line in enumerate(lines)
                           if line.startswith("current bonds (18):")), None)
        footer_at = next((k for k, line in enumerate(lines)
                          if line.startswith("bonds: under 1.2 ")), None)
        first_at = next((k for k, line in enumerate(lines)
                         if line == "first printed geometry -> cycle 3: "
                                    "no bond formed or broken (18 bonds)"), None)
        check("--list keeps the warning after the bond summary and before the "
              "current bonds and the bond-rule footer",
              code == 0 and ring_at is not None and first_at is not None
              and current_at is not None and footer_at is not None
              and first_at < ring_at < current_at and ring_at < footer_at,
              f"{code} {lines!r} {err!r}")

        # A non-ring C-H bond that breaks in the same comparison is named too.
        detached = list(boat)
        detached[6] = ("H", 5.0, 0.0, 0.0)
        mixed = root / "mixed"
        mixed.mkdir()
        (mixed / "xtb.out").write_text(XTB_OPT_LOG)
        (mixed / "xtbopt.log").write_text(xtbopt_frame(chair, -5.07)
                                          + xtbopt_frame(detached, -5.08)
                                          + xtbopt_frame(detached, -5.085))
        code, text, err = run_chemchi([*argv, "connectivity", "mixed"])
        lines = text.splitlines()
        check("a broken non-ring bond and a chair warning are both reported",
              code == 0
              and "first printed geometry -> cycle 3: 0 bonds formed, 1 broken" in lines
              and forward in lines, f"{code} {text!r} {err!r}")
        code, doc, err = run_json([*argv, "connectivity", "mixed"])
        check("--json reports one broken bond beside the ring warning",
              code == 0 and doc is not None and doc["bonds"] == 17
              and len(doc["broken"]) == 1 and doc["rings"] == [forward_json],
              f"{code} {doc} {err!r}")


def test_ring_reading_warning_preserves_its_scope_and_keys():
    print("\nconnectivity: the ring warning keeps its keys, schema and limits")
    import math
    import tempfile
    from pathlib import Path

    from chemchi.cli.constants import SCHEMA
    from chemchi.core import rings
    from chemchi.core.report import REPORT_SCHEMA

    ring = (0, 1, 2, 3, 4, 5)
    check("the ring is canonical: smallest atom first, toward its smaller neighbour",
          rings.six_rings(RING_CHAIR) == [ring], f"{rings.six_rings(RING_CHAIR)}")
    check("an unchanged chair names no change", rings.shape_changes(RING_CHAIR, RING_CHAIR) == [],
          f"{rings.shape_changes(RING_CHAIR, RING_CHAIR)}")

    inverted = [("C", x, y, -z) for _, x, y, z in RING_CHAIR]
    check("a chair mirrored through z keeps the reading and names no change",
          rings.is_chair(RING_CHAIR, ring) is True
          and rings.is_chair(inverted, ring) is True
          and rings.shape_changes(RING_CHAIR, inverted) == [],
          f"{rings.is_chair(inverted, ring)} {rings.shape_changes(RING_CHAIR, inverted)}")

    planar = [("C", x, y, 0.0) for _, x, y, _ in RING_BOAT]
    check("a boat flattened to the plane is not a chair and names no change",
          rings.is_chair(RING_BOAT, ring) is False
          and rings.is_chair(planar, ring) is False
          and rings.shape_changes(RING_BOAT, planar) == [],
          f"{rings.is_chair(RING_BOAT, ring)} {rings.is_chair(planar, ring)} "
          f"{rings.shape_changes(RING_BOAT, planar)}")

    # One C-C bond stretched past 1.2 x the two covalent radii: the ring is no
    # longer a six-cycle in the after geometry, so it is a broken bond only.
    # Atom 1 is swung outward and up, which also takes the reading off a chair.
    opened = list(RING_CHAIR)
    _, bx, by, bz = RING_CHAIR[1]
    opened[1] = ("C", bx, by + 0.7, bz + 0.5)
    cutoff = 1.2 * (0.76 + 0.76)
    check("the stretched ring edge is past the bond cutoff and the other edges are not",
          math.dist(opened[0][1:], opened[1][1:]) > cutoff
          and all(math.dist(opened[k][1:], opened[(k + 1) % 6][1:]) < cutoff
                  for k in (1, 2, 3, 4, 5))
          and rings.is_chair(opened, ring) is False,
          f"{math.dist(opened[0][1:], opened[1][1:]):.3f} cutoff {cutoff:.3f} "
          f"{rings.is_chair(opened, ring)}")
    check("a broken ring edge is not a shape change",
          rings.shape_changes(RING_CHAIR, opened) == [],
          f"{rings.shape_changes(RING_CHAIR, opened)}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        forward = root / "ring"
        forward.mkdir()
        (forward / "xtb.out").write_text(XTB_OPT_LOG)
        (forward / "xtbopt.log").write_text(XTBOPT_RINGS)
        broken = root / "opened"
        broken.mkdir()
        (broken / "xtb.out").write_text(XTB_OPT_LOG)
        (broken / "xtbopt.log").write_text(
            xtbopt_frame(RING_CHAIR, -5.07) + xtbopt_frame(opened, -5.08)
            + xtbopt_frame(opened, -5.085))
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, doc, err = run_json([*argv, "connectivity", "ring"])
        entry = doc["rings"][0] if code == 0 and doc else None
        check("a nonempty ring entry carries exactly atoms, before and after",
              code == 0 and doc is not None and entry is not None
              and set(entry) == {"atoms", "before", "after"}
              and entry["atoms"] == [0, 1, 2, 3, 4, 5],
              f"{code} {doc} {err!r}")
        check("the connectivity document keeps its schema and REPORT_SCHEMA is untouched",
              code == 0 and doc is not None and doc["schema"] == SCHEMA
              and REPORT_SCHEMA == 7, f"{code} {doc} REPORT_SCHEMA {REPORT_SCHEMA}")

        code, doc, err = run_json([*argv, "connectivity", "opened"])
        check("a ring opening reports the broken bond and no ring warning",
              code == 0 and doc is not None and doc["bonds"] == 5
              and len(doc["broken"]) == 1 and doc["rings"] == [],
              f"{code} {doc} {err!r}")


def test_an_xtb_optimisation_keeps_its_frames_as_it_grows():
    print("\na growing xtb optimisation keeps each cycle's own frame")
    import tempfile
    from pathlib import Path

    from chemchi.core import cache
    from chemchi.core.job import Job
    from chemchi.core.liveness import Liveness

    def same(got, want):
        """`got`'s [element, x, y, z] rows against `want`'s atoms, within 1e-6."""
        return (len(got) == len(want)
                and all(row[0] == atom[0]
                        and all(abs(a - b) <= 1e-6 for a, b in zip(row[1:], atom[1:]))
                        for row, atom in zip(got, want)))

    # Cycles 1-2 only, and the two frames the first refresh can see.
    cut = XTB_OPT_LOG.index("........................................................................\n"
                             ".............................. CYCLE    3")
    head, tail = XTB_OPT_LOG[:cut], XTB_OPT_LOG[cut:]
    first_frames = xtbopt_frame(RING_CHAIR, -5.07) + xtbopt_frame(RING_CHAIR, -5.08)

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "xtb.out").write_text(head)
        (d / "xtbopt.log").write_text(first_frames)
        job = Job(d, "xtb", d, program="xtb", log="xtb.out")
        job.refresh(Liveness(True, "process"))
        first = [(p.cycle, len(p.atoms)) for p in job.state.points]

        (d / "xtb.out").write_text(head + tail)
        with (d / "xtbopt.log").open("a") as f:
            f.write(xtbopt_frame(RING_BOAT, -5.085))
        job.refresh(Liveness(False, "process"))
        by_cycle = {p.cycle: p.atoms for p in job.state.points}
        check("cycle 3 takes frame 2 and cycle 1 keeps frame 0 as the log grows",
              first == [(1, 6), (2, 6)]
              and same(by_cycle.get(3, []), RING_BOAT)
              and same(by_cycle.get(1, []), RING_CHAIR),
              f"{first} {by_cycle}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ring = root / "ring"
        ring.mkdir()
        (ring / "xtb.out").write_text(head)
        (ring / "xtbopt.log").write_text(first_frames)
        argv = ["--root", str(root), "--liveness", "mtime"]

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            code, _out, err = run_chemchi([*argv, "show", "ring"])
            entry = cache.entry_path(ring / "xtb.out")
            cached = code == 0 and err == "" and entry.exists()

            (ring / "xtb.out").write_text(head + tail)
            with (ring / "xtbopt.log").open("a") as f:
                f.write(xtbopt_frame(RING_BOAT, -5.085))

            code, doc, err = run_json([*argv, "connectivity", "ring"])
            check("a cycle read after a cached parse is its own frame: the ring left its chair",
                  cached and code == 0 and doc is not None
                  and doc["rings"] == [{"atoms": [0, 1, 2, 3, 4, 5],
                                        "before": "heuristic chair reading: yes",
                                        "after": "heuristic chair reading: no"}],
                  f"{cached} {code} {doc} {err!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_a_renamed_run_carries_its_job_file():
    print("\na run discovery renamed still reports the stem its job file is named by")
    import tempfile
    from pathlib import Path

    from chemchi.core.discovery import refs_in

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pair = root / "pair"
        pair.mkdir()
        (pair / "opt.xyz").write_text(WATER_XYZ)
        (pair / "opt.crest").write_text("crest opt.xyz --gfn2\n")
        (pair / "opt.xtb").write_text("xtb opt.xyz --opt --chrg 0 --uhf 0\n")

        refs = refs_in(pair, root)
        by_label = {ref.label: ref for ref in refs}
        xtb = by_label.get("pair/opt.xtb")
        crest = by_label.get("pair/opt")
        detail = f"{[(r.label, r.stem, r.program, r.job_stem) for r in refs]}"
        check("the colliding xtb run is renamed and carries opt as its job-file stem",
              xtb is not None and xtb.stem == "opt.xtb"
              and xtb.program == "xtb" and xtb.job_stem == "opt", detail)
        check("the CREST run keeps the plain stem and reports the same job-file stem",
              crest is not None and crest.stem == "opt" and crest.program == "crest"
              and crest.job_stem == "opt", detail)


def test_the_runner_starts_and_stops_xtb_and_crest():  # noqa: PLR0915
    print("\nthe runner: finding, starting and stopping xtb and CREST")
    import tempfile
    from pathlib import Path

    from chemchi.core import liveness, runner

    started = []
    saved = {k: os.environ.get(k)
             for k in ("PATH", "CHEMCHI_XTB", "CHEMCHI_CREST", "OMP_STACKSIZE")}
    with tempfile.TemporaryDirectory(prefix="chemchi_program_") as tmp:
        root = Path(tmp)
        try:
            fake_xtb = _fake_program(root / "xtb_bin", "xtb")
            fake_crest = _fake_program(root / "crest_bin", "crest")
            found = runner.find_program("xtb", str(fake_xtb))
            silent = root / "silent"
            silent.mkdir()
            (silent / "xtb").write_text("#!/bin/sh\nexit 0\n")
            (silent / "xtb").chmod(0o755)
            try:
                runner.find_program("xtb", str(silent / "xtb"))
                not_xtb = ""
            except runner.RunError as exc:
                not_xtb = str(exc)
            empty = root / "empty_path"
            empty.mkdir()
            os.environ.pop("CHEMCHI_CREST", None)
            os.environ["PATH"] = str(empty)
            try:
                runner.find_program("crest")
                missing = ""
            except runner.RunError as exc:
                missing = str(exc)
            finally:
                if saved["PATH"] is None:
                    os.environ.pop("PATH", None)
                else:
                    os.environ["PATH"] = saved["PATH"]
            check("find_program resolves an explicit xtb, refuses a stand-in whose "
                  "--version says nothing, and names what to pass when crest is "
                  "not on PATH",
                  found == fake_xtb.resolve()
                  and "is not xtb: its --version does not say so" in not_xtb
                  and missing == "crest not found: pass --crest PATH or set CHEMCHI_CREST",
                  f"found={found} not_xtb={not_xtb!r} missing={missing!r}")

            d = root / "job"
            d.mkdir()
            os.environ.pop("OMP_STACKSIZE", None)
            pid, code, tail = runner.start_program(
                fake_xtb, d, "job", ["xtb", "job.xyz", "--opt", "-P", "4"], 0.5)
            started.append(pid)
            try:
                comm = Path(f"/proc/{pid}/comm").read_text().strip()
            except OSError:
                comm = ""
            out = (d / "job.out").read_text()
            check("start_program leaves xtb detached and running, with the "
                  "environment and its command in job.out",
                  code is None and runner.alive(pid) and comm == "xtb"
                  and "program call               : xtb job.xyz --opt -P 4" in out
                  and "ENV OMP_NUM_THREADS=4" in out
                  and "ENV OMP_STACKSIZE=4G" in out,
                  f"code={code} alive={runner.alive(pid)} comm={comm!r} "
                  f"tail={tail!r} out={out!r}")

            pidfile = runner.pidfile_path(d, "job", "xtb")
            runner.write_pidfile(d, "job", pid, "xtb")
            pids_before = runner.program_pids(d, "xtb", "job.xyz")
            alive_before = liveness.recorded_alive(d, "job", "xtb")
            stopped, killed = runner.stop_tree([pid], 2.0)
            pids_after = runner.program_pids(d, "xtb", "job.xyz")
            alive_after = liveness.recorded_alive(d, "job", "xtb")
            check("program_pids finds xtb by its coordinate, the pidfile is "
                  "job.xtb.pid, and stop_tree ends both",
                  pids_before == [pid] and pidfile == d / "job.xtb.pid"
                  and pidfile.exists() and alive_before is True
                  and pids_after == [] and alive_after is False,
                  f"before={pids_before}/{alive_before} pidfile={pidfile} "
                  f"stopped={stopped} killed={killed} "
                  f"after={pids_after}/{alive_after}")

            c = root / "crest_job"
            c.mkdir()
            os.environ.pop("OMP_STACKSIZE", None)
            pid_c, code_c, tail_c = runner.start_program(
                fake_crest, c, "job", ["crest", "job.xyz", "--gfnff", "-T", "2"], 0.5)
            started.append(pid_c)
            try:
                comm_c = Path(f"/proc/{pid_c}/comm").read_text().strip()
            except OSError:
                comm_c = ""
            out_c = (c / "job.out").read_text()
            runner.write_pidfile(c, "job", pid_c, "crest")
            pids_before_c = runner.program_pids(c, "crest", "job.xyz")
            runner.stop_tree([pid_c], 2.0)
            pids_after_c = runner.program_pids(c, "crest", "job.xyz")
            alive_c = liveness.recorded_alive(c, "job", "crest")
            check("the same holds for CREST: -T 2 becomes OMP_NUM_THREADS, and "
                  "its tree stops too",
                  code_c is None and comm_c == "crest"
                  and "ENV OMP_NUM_THREADS=2" in out_c
                  and pids_before_c == [pid_c] and pids_after_c == []
                  and alive_c is False,
                  f"code={code_c} comm={comm_c!r} before={pids_before_c} "
                  f"after={pids_after_c} alive={alive_c} tail={tail_c!r} "
                  f"out={out_c!r}")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            still = [p for p in started if p and runner.alive(p)]
            if still:
                runner.stop_tree(still, 1.0)


def test_run_reports_a_quick_finish():
    print("\nrun: a program that exits 0 inside --settle and reads finished exits 0")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory(prefix="chemchi_cli_quick_") as tmp:
        root = Path(tmp)
        fake = _fake_program(root / "crest_bin", "crest")
        (root / "water.xyz").write_text(WATER_XYZ)
        base = ["--root", str(root), "--liveness", "process", "--no-cache"]
        run_chemchi([*base, "new", str(root / "water.xyz"), "--charge", "0", "--mult", "1",
                  "--draft", str(root / "src"), "--no-focus"])
        for name in ("done", "quiet", "done_json"):
            run_chemchi([*base, "derive", "src", "--crest", "ancopt", "--method", "gfnff",
                      "--threads", "2", "--draft", str(root / name), "--no-focus"])
        for name, marker in (("done", "FAKE_DONE"), ("quiet", "FAKE_QUIET"),
                             ("done_json", "FAKE_DONE")):
            toml = root / name / "job.toml"
            toml.write_text(toml.read_text() + f"# {marker}\n")

        def run(name):
            return run_chemchi([*base, "run", name, "--crest", str(fake),
                             "--settle", "2", "--no-focus"])

        code, out, err = run("done")
        check("a CREST run that finishes inside --settle exits 0 and says so",
              code == 0 and "crest finished within 2 s: chemchi show " in out,
              f"{code} {out!r} {err!r}")

        code, out, err = run("quiet")
        check("an exit 0 without the termination line still exits 1 and says so",
              code == 1 and "crest exited with status 0 within 2 s" in err,
              f"{code} {out!r} {err!r}")

        code, doc, err = run_json([*base, "run", "done_json", "--crest", str(fake),
                                "--settle", "2", "--no-focus"])
        check("--json keeps its document and reports the exit status",
              code == 0 and (doc or {}).get("exited") == 0,
              f"{code} {doc} {err!r}")

        fake_orca = _fake_orca(root / "orca_bin")
        (root / "orca_done").mkdir()
        water = "\n".join(WATER_XYZ.splitlines()[2:])
        (root / "orca_done" / "job.inp").write_text(
            "! B97-3c SP\n# FAKE_DONE\n* xyz 0 1\n" + water + "\n*\n")

        code, out, err = run_chemchi([*base, "run", "orca_done", "--orca", str(fake_orca),
                                   "--settle", "2", "--no-focus"])
        check("an ORCA run that finishes inside --settle exits 0 and says so",
              code == 0 and "ORCA finished within 2 s: chemchi show " in out,
              f"{code} {out!r} {err!r}")


def test_the_cheap_status_pins_its_documented_exceptions():
    print("\nthe cheap status: where it may differ from a full read, pinned")
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core.cheap import CheapStatus
    from chemchi.core.job import Job
    from chemchi.core.liveness import Liveness
    from chemchi.core.status import Status

    tail = 256
    filler = "an ordinary line before the tail\n" * 60

    def full_status(directory, stem, program, log_name, liveness, now):  # noqa: PLR0913
        job = Job(directory, stem, directory.parent, label=stem, program=program,
                  log=log_name)
        job.refresh(liveness, now=now, quiet_after=1800.0)
        return job.status

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        now = _time.time()

        # An ORCA crash marker before the tail, a normal termination in it.
        d = base / "orca"
        d.mkdir()
        (d / "job.out").write_text(
            filler + "ORCA finished by error termination in SCF\n" + filler
            + "****ORCA TERMINATED NORMALLY****\n")
        dead = Liveness(False, "test")
        cheap = CheapStatus().status(d, "job", "orca", "job.out", dead, now=now,
                                     quiet_after=1800.0, tail_bytes=tail)
        full = full_status(d, "job", "orca", "job.out", dead, now)
        check("an ORCA crash before the tail reads finished cheaply and failed in full",
              cheap is Status.FINISHED and full is Status.FAILED,
              f"cheap {cheap} full {full}")

        # A CREST interrupt before the tail, its abnormal line inside it.
        d = base / "crest"
        d.mkdir()
        (d / "crest.out").write_text(
            filler + " recieved SIGTERM, trying to terminate CREST...\n"
            + filler + " CREST terminated abnormally.\n")
        cheap = CheapStatus().status(d, "crest", "crest", "crest.out", dead,
                                     now=now, quiet_after=1800.0, tail_bytes=tail)
        full = full_status(d, "crest", "crest", "crest.out", dead, now)
        check("a CREST interrupt before the tail reads failed cheaply and stopped in full",
              cheap is Status.FAILED and full is Status.STOPPED,
              f"cheap {cheap} full {full}")

        # A live job is never given a cheap status: its Phase, convergence
        # and summary need the full read.
        d = base / "alive"
        d.mkdir()
        (d / "job.out").write_text(filler + "****ORCA TERMINATED NORMALLY****\n")
        cheap = CheapStatus().status(
            d, "job", "orca", "job.out", Liveness(True, "test"), now=now,
            quiet_after=1800.0, tail_bytes=tail)
        check("a Job the liveness says is alive needs a full read",
              cheap is None, f"{cheap}")


def test_a_finishing_running_job_raises_its_event():
    print("\nthe scan: a running Job read in full raises its event when it finishes")
    import asyncio
    import time as _time

    from chemchi.tui.app import MonitorApp

    async def drive(t, hook_file):
        app = MonitorApp(t.root, liveness="test", notify_mode="off",
                         on_event=f'echo "$CHEMCHI_JOB $CHEMCHI_STATUS" >> "{hook_file}"')
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            check("the never-opened running Job shows run first",
                  app.jobs_list.status_fact("scan_running")[1] == "running",
                  f"{app.jobs_list.status_fact('scan_running')}")
            with open(t.dirs["scan_running"] / "job.out", "a") as f:
                f.write(DONE + "\n")
            t.live(set())
            deadline = _time.monotonic() + 8
            while _time.monotonic() < deadline and not (
                    app.jobs_list.status_fact("scan_running")[1] == "finished"
                    and hook_file.exists()):
                await pilot.pause(0.1)
            check("its row reads finished within a tick",
                  app.jobs_list.status_fact("scan_running")[1] == "finished",
                  f"{app.jobs_list.status_fact('scan_running')}")
            fired = hook_file.read_text() if hook_file.exists() else ""
            check("the --on-event hook receives its status event",
                  "scan_running finished" in fired, repr(fired))

    with _Tree() as t:
        asyncio.run(drive(t, t.root.parent / "finish_hook.log"))


def test_a_running_job_is_never_released_and_still_raises_its_event():
    print("\nthe TUI's memory: a running Job keeps its state and its events")
    import asyncio
    import time as _time

    from chemchi.tui.app import MonitorApp

    async def drive(t, hook_file):
        app = MonitorApp(t.root, liveness="test", notify_mode="off",
                         on_event=f'echo "$CHEMCHI_JOB $CHEMCHI_STATUS" >> "{hook_file}"')
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            running = next(job for job in app.jobs if job.label == "scan_running")
            app._select_label("scan_running")
            check("the running Job is read in full when opened", await _until(
                lambda: running.parsed, 8, pilot), "")
            app._select_label("opt_done")
            await pilot.pause(1.0)
            check("moving away does not release the running Job", running.parsed,
                  f"parsed={running.parsed}")

            with open(t.dirs["scan_running"] / "job.out", "a") as f:
                f.write(DONE + "\n")
            t.live(set())
            deadline = _time.monotonic() + 8
            while _time.monotonic() < deadline and not hook_file.exists():
                await pilot.pause(0.1)
            fired = hook_file.read_text() if hook_file.exists() else ""
            check("it still raises its status event when it finishes",
                  "scan_running finished" in fired, repr(fired))

    with _Tree() as t:
        asyncio.run(drive(t, t.root.parent / "running_hook.log"))


def test_a_job_left_while_quiet_is_released_with_its_entry():
    print("\nthe TUI's memory: a Job left while quiet is released, its entry written")
    import asyncio
    import time as _time

    from chemchi.core import cache
    from chemchi.tui.app import MonitorApp

    async def drive(t):
        # Liveness from file ages, as on a login node: a stopped Job is quiet.
        app = MonitorApp(t.root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            quiet = next(job for job in app.jobs if job.label == "zz_quiet")
            app._select_label("zz_quiet")
            check("the quiet Job is read in full when opened", await _until(
                lambda: quiet.parsed, 8, pilot), "")
            check("the quiet Job is read in full when opened",
                  quiet.parsed and quiet.status.value == "quiet",
                  f"parsed={quiet.parsed} status={quiet.status.value}")

            app._select_label("opt_done")
            entry = cache.entry_path(quiet.out_path)

            def released() -> bool:
                app.refresh_all()
                return entry.exists() and quiet.state.offset == 0
            # The memory a full state holds has no observable but the state
            # itself: a released Job's fresh state has read nothing.
            ok = await _until(released, 8, pilot)
            check("moving away writes its cache entry and drops its full state", ok,
                  f"entry={entry.exists()} offset={quiet.state.offset}")

    with _Tree() as t:
        quiet_dir = t.root / "zz_quiet"
        quiet_dir.mkdir()
        (quiet_dir / "job.inp").write_text(_OPT_FREQ)
        out = quiet_dir / "job.out"
        out.write_text(_opt(3, [-1.0, -1.1, -1.2], converged=False) + "\n")
        stamp = _time.time() - 4000
        os.utime(out, (stamp, stamp))
        asyncio.run(drive(t))


def test_a_job_that_starts_later_does_not_pull_the_cursor():
    print("\nthe start: a Job that starts running after the first pass does not "
          "move the cursor (#212, #217)")
    import asyncio
    import time as _time

    from chemchi.tui.app import MonitorApp

    async def drive(t):
        _follows_pass_tree(t)
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            check("the first pass ends", await _first_pass_over(app, pilot), "")
            # Name the Job the test measures from on any branch: this rule is
            # #217's, while what this case pins is that a later start does not
            # pull the cursor.
            app._select_label("scan_running")
            await pilot.pause(0.2)
            now = _time.time()
            # It starts running now; its log was terminated, so cut it back to
            # a run still in progress.
            out = t.dirs["opt_maxiter"] / "job.out"
            out.write_text(out.read_text().replace(DONE, ""))
            _stamp(out, 1)
            t.live({t.dirs["scan_running"], t.dirs["opt_maxiter"]},
                    {t.dirs["scan_running"]: now - 600,
                     t.dirs["opt_maxiter"]: now - 10})
            app.refresh_all()
            seen = await _until(
                lambda: (app.jobs_list.status_fact("opt_maxiter") or ("", ""))[1]
                == "running", 10, pilot)
            await pilot.pause(0.3)
            check("the later-started running Job is seen running",
                  seen, f"{app.jobs_list.status_fact('opt_maxiter')!r}")
            check("and it does not pull the cursor from scan_running",
                  app.selected_label == "scan_running" and _cursor_row_key(app) == "scan_running",
                  f"{app.selected_label!r} {_cursor_row_key(app)!r}")

    with _Tree() as t:
        asyncio.run(drive(t))


def test_a_released_job_keeps_naming_its_log():
    print("\nthe TUI's memory: a released Job's row still names its log")
    import asyncio

    from chemchi.tui import app as app_module
    from chemchi.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            done = next(job for job in app.jobs if job.label == "opt_done")
            app._select_label("opt_done")
            check("opt_done is read in full when opened", await _until(
                lambda: done.parsed, 8, pilot), "")
            check("the opened Job's row names its log",
                  app.jobs_list.shown_files().get("opt_done") == "job.out",
                  f"{app.jobs_list.shown_files().get('opt_done')!r}")
            # Opening opt_maxiter asks for the one pass that releases opt_done.
            app._select_label("opt_maxiter")
            check("opening opt_maxiter releases opt_done", await _until(
                lambda: not done.parsed, 8, pilot), "")
            await pilot.pause(0.3)
            check("after the release its row still names its log",
                  app.jobs_list.shown_files().get("opt_done") == "job.out",
                  f"{app.jobs_list.shown_files().get('opt_done')!r}")

    # No tick between the release and the look, so a later cheap status
    # cannot put the log name back.
    real = app_module.REFRESH_SECONDS
    app_module.REFRESH_SECONDS = 3600.0
    try:
        with _Tree() as t:
            asyncio.run(drive(t))
    finally:
        app_module.REFRESH_SECONDS = real


def test_a_folder_counts_no_flags():
    print("\nthe folder rows: a flagged Job adds no kind to its folder's count")
    import asyncio

    from chemchi.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            app.jobs_list.open_all_folders()
            app._rebuild_rows()
            await pilot.pause(0.3)
            visible = {row.key for row in app.jobs_list.visible_rows}
            check("both folders are rows on screen, so neither is a missing cell",
                  {"dir:opt_maxiter", "dir:scan_done"} <= visible,
                  f"{sorted(key for key in visible if key.startswith('dir:'))}")
            check("unopened, neither folder shows a kind or a count",
                  app.jobs_list.folder_facts().get("dir:opt_maxiter") is None
                  and app.jobs_list.folder_facts().get("dir:scan_done") is None,
                  f"{app.jobs_list.folder_facts()}")
            app._select_label("opt_maxiter")
            maxiter = next(job for job in app.jobs if job.label == "opt_maxiter")
            check("opt_maxiter is read in full when opened", await _until(
                lambda: maxiter.parsed, 8, pilot), "")
            check("opened, a flagged finished Job still adds no kind to its folder",
                  app.jobs_list.folder_fact("opt_maxiter") is None
                  and app.jobs_list.folder_fact("scan_done") is None,
                  f"{app.jobs_list.folder_fact('opt_maxiter')!r} "
                  f"{app.jobs_list.folder_fact('scan_done')!r}")

    with _Tree() as t:
        asyncio.run(drive(t))


def test_start1_skipped_when_start0_verifies_below_ceiling_and_runs_when_start0_fails():
    print("\nroute: start 1+ skipped on verified start 0 below ceiling, runs on failed start 0")
    from pathlib import Path
    from chemchi.core import pot_records as exrecords
    from chemchi.core import pot_runtime as exruntime
    from chemchi.core import pot_status as exstatus
    from chemchi.core import pot_step_route as exroute
    from chemchi.core.candidates import as_candidates

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        doc = as_candidates({
            "schema": 1,
            "partners": [{"label": "A", "elements": ["C", "O"],
                          "bonds": [[0, 1]], "smiles": "C=O"}],
            "candidates": [
                {"rank": 1, "changes": [], "products": []},
                {"rank": 2, "changes": [], "products": []},
            ],
        })
        grids = [
            {"name": f"c{r}_s{s}", "folder": f"c{r}_s{s}", "answer": r,
             "start": f"s{s}", "axes": [{"points": 5}], "atoms": [0, 1],
             "changes": [], "consequences": []}
            for r in (1, 2) for s in (1, 2)
        ]
        ref = exrecords.Reference(
            level="GFN2-xTB", solvent="water", energy_eh=-20.0, partners=[])

        def make_run(no_early_stop: bool) -> tuple[exroute._RouteRun, list[str]]:
            plan = exrecords.Plan(
                candidates=[], solvent="water", ceiling=150.0, starts=2,
                pool={}, poses=[], aligned=[], grids=grids,
                conformers=None, crest={})
            run = exroute._RouteRun(exroute.RouteInputs(
                arm=exruntime.Arm(None, {}), tree=tree, env={},
                document=doc, plan=plan, binaries={}, cores=2,
                no_early_stop=no_early_stop))
            run.entries = list(grids)
            run.reference = ref
            ran_grids: list[str] = []

            def fake_grid(entry):
                name = entry["folder"]
                ran_grids.append(name)
                folder = tree / "grids" / name
                folder.mkdir(parents=True, exist_ok=True)
                exrecords.update_grid(
                    folder, name=name, start=entry["start"],
                    computed=5, not_computed=0, e_stop=None, rows=[],
                    guess=[0, 2], above_ceiling=False, guesses=[],
                    failed=False, failure=None)
                run.grid_data[name] = {
                    "computed": 5, "not_computed": 0, "e_stop": None,
                    "guesses": [{"point": [0, 2], "barrier": 80.0,
                                 "above_ceiling": False}],
                    "guess": [0, 2], "path": [], "above_ceiling": False,
                    "failed": False,
                }

            def fake_stages(name, _threads, _budget, **_kwargs):
                # c1_s1 verifies a first-class saddle below ceiling; c2_s1 fails.
                if name == "c1_s1":
                    irc = tree / "grids" / "c1_s1" / "irc"
                    irc.mkdir(parents=True, exist_ok=True)
                    (irc / "minF.xtbopt.xyz").write_text(
                        "2\nenergy: -20.0\nC 0 0 0\nO 0 0 1.2\n")
                    (irc / "minB.xtbopt.xyz").write_text(
                        "2\nenergy: -20.01\nC 0 0 0\nO 0 0 3.0\n")
                    exrecords.update_grid(
                        tree / "grids" / "c1_s1",
                        saddle={
                            "scan": "c1_s1", "kind": "grid", "answer": 1,
                            "job": "grids/c1_s1/full", "energy_eh": -19.97,
                            "imaginary": -450.0, "imaginary_modes": [-450.0],
                            "height_kj": 78.8, "verified": True,
                            "no_irc": False,
                            "reaction": {"formed": [], "broken": [["C", "O"]]},
                            "ends": {"rc": "grids/c1_s1/irc/minF.xtbopt",
                                     "pc": "grids/c1_s1/irc/minB.xtbopt"},
                            "rc_energy_eh": -20.0, "pc_energy_eh": -20.01,
                            "barrier_kj": 78.8,
                        })

            run.run_grid = fake_grid  # type: ignore[method-assign]
            run.run_stages = fake_stages  # type: ignore[method-assign]
            return run, ran_grids

        run, ran = make_run(no_early_stop=False)
        run._run_groups(run._driver_groups())
        run._note_skipped_starts()
        check("verified start 0 skips start 1 while failed start 0 still launches start 1",
              set(ran) == {"c1_s1", "c2_s1", "c2_s2"}
              and run.skipped_extra_starts == 1 and run.total_extra_starts == 2
              and any("conditional starts: skipped 1 of 2" in n
                      and "--no-early-stop" in n for n in run.notes),
              f"ran={ran} skipped={run.skipped_extra_starts}/{run.total_extra_starts} notes={run.notes}")

        facts = {f["name"]: f for f in exstatus.grid_facts(tree, grids, 150.0)}
        check("pot status marks c1_s2 skipped and c2_s2 not skipped",
              facts["c1_s2"].get("skipped") is True
              and "skipped" not in facts["c2_s2"],
              f"{facts}")

        run_all, ran_all = make_run(no_early_stop=True)
        run_all._run_groups(run_all._driver_groups())
        check("--no-early-stop launches start 1 even after verified start 0",
              set(ran_all) == {"c1_s1", "c1_s2", "c2_s1", "c2_s2"},
              f"ran_all={ran_all}")


def test_full_attempts_capped_at_four_with_long_donor_and_distinct_guesses():
    print("\nroute: full attempts capped at 4, preserving long-donor and deduplicating guesses")
    import threading
    from pathlib import Path
    from chemchi.core import pot_records as exrecords
    from chemchi.core import pot_shared as exshared
    from chemchi.core import pot_step_route as exroute

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)

        # 1) Hydrogen grid: 2 primary attempts reserve attempts 3-4 for long-donor.
        h_folder = tree / "grids" / "hgrid"
        h_folder.mkdir(parents=True)
        (h_folder / "attempt-1" / "irc").mkdir(parents=True)
        (h_folder / "attempt-2" / "irc").mkdir(parents=True)
        own = [{"base": h_folder, "point": [0, i], "above_ceiling": False, "barrier": 50.0}
               for i in range(4)]
        ld_dir = h_folder / exroute.LONG_DONOR
        ld = [{"base": ld_dir, "point": [1, i], "above_ceiling": False, "barrier": 60.0}
              for i in range(3)]
        exrecords.update_grid(h_folder, attempts=[
            {"attempt": 1, "guess": exroute.guess_key(own[0])},
            {"attempt": 2, "guess": exroute.guess_key(own[1])},
        ])
        run = object.__new__(exroute._RouteRun)
        run.tree = tree
        run.stop = threading.Event()
        run.notes = []
        run.passes = []
        run.merged_into = {}
        run.long_donor_done = set()
        run.entries = [{
            "name": "hgrid", "folder": "hgrid",
            "axes": [{"begin": 2.4, "end": 1.0, "donor": {"begin": 1.0, "end": 1.8}}],
        }]
        run.guesses = {"hgrid": own}
        # Fresh hydrogen grid with 4 primary guesses queues only attempts 1-2.
        h_fresh = tree / "grids" / "hfresh"
        h_fresh.mkdir(parents=True)
        run.entries.append({
            "name": "hfresh", "folder": "hfresh",
            "axes": [{"begin": 2.4, "end": 1.0, "donor": {"begin": 1.0, "end": 1.8}}],
        })
        fresh_own = [{"base": h_fresh, "point": [0, i], "above_ceiling": False, "barrier": 50.0}
                     for i in range(4)]
        q_fresh = run._attempt_queue("hfresh", h_fresh, fresh_own)
        check("fresh hydrogen grid queues at most 2 primary guesses before long-donor",
              [num for num, _ in q_fresh] == [1, 2], f"q_fresh={q_fresh}")

        check("hydrogen grid stops primary guesses after 2 attempts so long-donor fits in cap",
              not run._has_next_guess("hgrid")
              and run._attempt_queue("hgrid", h_folder, own) == []
              and run._wants_long_donor("hgrid"),
              f"has_next={run._has_next_guess('hgrid')} queue={run._attempt_queue('hgrid', h_folder, own)}")

        run.guesses["hgrid"] = [*own, *ld]
        q_ld = run._attempt_queue("hgrid", h_folder, run.guesses["hgrid"])
        check("long-donor gets attempt 3 only (capped at 3 total)",
              [num for num, _ in q_ld] == [3]
              and all(exroute.guess_key(g)["scan"] == exroute.LONG_DONOR for _, g in q_ld),
              f"q_ld={q_ld}")

        exrecords.update_grid(h_folder, attempts=[
            {"attempt": 1, "guess": exroute.guess_key(own[0])},
            {"attempt": 2, "guess": exroute.guess_key(own[1])},
            {"attempt": 3, "guess": exroute.guess_key(ld[0])},
        ])
        check("at 3 attempts, queue is empty and long-donor will not re-enter",
              run._attempt_queue("hgrid", h_folder, run.guesses["hgrid"]) == []
              and not run._has_next_guess("hgrid")
              and not run._wants_long_donor("hgrid"),
              f"queue={run._attempt_queue('hgrid', h_folder, run.guesses['hgrid'])}")

        # 2) Non-hydrogen grid: duplicate guesses deduplicated and capped at 3.
        nh_folder = tree / "grids" / "nhgrid"
        nh_folder.mkdir(parents=True)
        run.entries.append({"name": "nhgrid", "folder": "nhgrid", "axes": [{"begin": 2.5, "end": 1.5}]})
        nh_guesses = [
            {"base": nh_folder, "point": [0, 0], "above_ceiling": False, "atoms": []},
            {"base": nh_folder, "point": [0, 0], "above_ceiling": False, "atoms": []},
            {"base": nh_folder, "point": [0, 1], "above_ceiling": False, "atoms": []},
            {"base": nh_folder, "point": [0, 2], "above_ceiling": False, "atoms": []},
            {"base": nh_folder, "point": [0, 3], "above_ceiling": False, "atoms": []},
            {"base": nh_folder, "point": [0, 4], "above_ceiling": False, "atoms": []},
        ]
        q_nh = run._attempt_queue("nhgrid", nh_folder, nh_guesses)
        check("duplicate guess keys are deduplicated and capped at 3",
              [num for num, _ in q_nh] == [1, 2, 3]
              and [g["point"] for _, g in q_nh] == [[0, 0], [0, 1], [0, 2]],
              f"q_nh={q_nh}")

        # 3) _run_attempt with more=False at attempt 3 stops cleanly without moving attempt 3.
        run._full_stage = lambda *_a, **_k: (None, False)  # type: ignore[method-assign]
        stopped = run._run_attempt(
            run.entries[1], nh_folder, 3, nh_guesses[2], False, 1,
            exshared.CoreBudget(1), 1)
        check("_run_attempt at attempt 3 with more=False stops cleanly",
              stopped == "done" and not (nh_folder / "attempt-3").is_dir(),
              f"stopped={stopped}")


def test_long_donor_resume_respects_cap_and_verified_find():
    print("\nroute: long-donor/ resume still respects 4-attempt cap and verified FIND")
    import tempfile
    import threading
    from pathlib import Path
    from chemchi.core import pot_records as exrecords
    from chemchi.core import pot_step_route as exroute

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        h_folder = tree / "grids" / "hgrid"
        ld_dir = h_folder / exroute.LONG_DONOR
        ld_dir.mkdir(parents=True)
        own = [{"base": h_folder, "point": [0, i], "above_ceiling": False, "barrier": 50.0}
               for i in range(4)]
        ld = [{"base": ld_dir, "point": [1, i], "above_ceiling": False, "barrier": 60.0}
              for i in range(2)]
        exrecords.update_grid(h_folder, attempts=[
            {"attempt": 1, "guess": exroute.guess_key(own[0])},
            {"attempt": 2, "guess": exroute.guess_key(own[1])},
            {"attempt": 3, "guess": exroute.guess_key(ld[0])},
            {"attempt": 4, "guess": exroute.guess_key(ld[1])},
        ])
        run = object.__new__(exroute._RouteRun)
        run.tree = tree
        run.stop = threading.Event()
        run.notes = []
        run.passes = []
        run.merged_into = {}
        run.long_donor_done = set()
        run.entries = [{
            "name": "hgrid", "folder": "hgrid", "start": "s1",
            "axes": [{"begin": 2.4, "end": 1.0, "donor": {"begin": 1.0, "end": 1.8}}],
        }]
        run.guesses = {"hgrid": [*own, *ld]}
        run.starts = {"s1": exroute._Begin((("C", 0.0, 0.0, 0.0),), "s1")}
        run._scan_grid = lambda *_a: ([{"base": ld_dir, "point": [2, 2], "above_ceiling": False}], {})  # type: ignore[method-assign]
        check("long-donor/ dir does not bypass 4-attempt cap in _wants_long_donor",
              not run._wants_long_donor("hgrid"))
        check("_long_donor_scan returns False when 4 attempts are already tried",
              not run._long_donor_scan("hgrid"))
        exrecords.update_grid(h_folder, attempts=[
            {"attempt": 1, "guess": exroute.guess_key(own[0])},
            {"attempt": 2, "guess": exroute.guess_key(own[1])},
        ])
        run._saddle_reading = lambda _name: exroute.FIND  # type: ignore[method-assign]
        check("long-donor/ dir does not bypass verified FIND saddle",
              not run._wants_long_donor("hgrid"))


def test_route_stop_safety_and_shared_row_pool():
    print("\nroute: run_child/_irc_ends/_finish stop safety and shared row_pool")
    import tempfile
    import threading
    from pathlib import Path
    from chemchi.core import pot_shared as exshared
    from chemchi.core import pot_step_route as exroute

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        run = object.__new__(exroute._RouteRun)
        run.tree = tree
        run.stop = threading.Event()
        run.active = set()
        run.active_lock = threading.Lock()
        run.started_jobs = set()
        run.started_lock = threading.Lock()
        run.scan_env = {}
        run.env = {}
        run.notes = []
        run.row_pool = None
        run.arm = None  # type: ignore[assignment]

        # 1) run_child refuses immediately when stop is already set.
        run.stop.set()
        raised = False
        try:
            run.run_child(["echo", "hi"], tree)
        except OSError:
            raised = True
        check("run_child raises OSError and leaves active empty when stop is set",
              raised and not run.active)

        # 2) _irc_ends returns None immediately when stop is set.
        irc_dir = tree / "irc"
        irc_dir.mkdir()
        (irc_dir / "job.inp").write_text("! IRC\n")
        check("_irc_ends returns None when stop is set",
              run._irc_ends("g1", irc_dir, None, 1, exshared.CoreBudget(1)) is None)

        # 3) _finish terminates processes still registered in self.active.
        class _FakeProc:
            def __init__(self):
                self.terminated = False

            def terminate(self):
                self.terminated = True

        proc = _FakeProc()
        run.active.add(proc)
        run._finish()
        check("_finish terminates active xtb children on stop",
              proc.terminated)

        # 4) _map_grids provides one shared row_pool across all grids and clears it.
        seen_pools: list[int] = []
        pool_lock = threading.Lock()

        def probe(item):
            pool = run._require_row_pool()
            with pool_lock:
                seen_pools.append(id(pool))
            return item

        out = run._map_grids(probe, ["g1", "g2", "g3"], workers=2)
        check("_map_grids shares one row_pool across all grids and clears it after",
              out == ["g1", "g2", "g3"] and len(set(seen_pools)) == 1
              and run.row_pool is None,
              f"out={out} pools={seen_pools} after={run.row_pool}")


def test_multifragment_partner_h_bonded_complex_is_first_step():
    print("\npot route: multi-fragment partner splits into components so H-bonded reactant complex is first-step")
    import tempfile
    from pathlib import Path
    from chemchi.core import pot_records as precords
    from chemchi.core import pot_species as exspecies
    from chemchi.core import pot_status as exstatus

    doc = {
        "schema": 1,
        "partners": [
            {"label": "A", "elements": ["H", "H", "Cl", "Cl"],
             "bonds": [[0, 1], [2, 3]], "role": "substrate"},
            {"label": "B", "elements": ["H", "Cl"],
             "bonds": [[0, 1]], "role": "reagent"},
        ],
        "candidates": [],
    }
    reactants = exspecies.reactant_species(doc)
    check("reactant_species splits multi-fragment partner A into 3 total molecules",
          len(reactants.molecules) == 3, repr(reactants.molecules))

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        irc = tree / "grids" / "g1" / "irc"
        irc.mkdir(parents=True)
        (irc / "minF.xtbopt.xyz").write_text(
            "6\n\n"
            "H 0.0 0.0 0.0\nH 0.74 0.0 0.0\n"
            "Cl 5.0 0.0 0.0\nCl 6.98 0.0 0.0\n"
            "H 0.0 5.0 0.0\nCl 1.27 5.0 0.0\n"
        )
        (irc / "minB.xtbopt.xyz").write_text(
            "6\n\n"
            "H 0.0 0.0 0.0\nCl 1.27 0.0 0.0\n"
            "H 5.0 0.0 0.0\nCl 6.27 0.0 0.0\n"
            "H 0.0 5.0 0.0\nCl 0.0 6.27 0.0\n"
        )
        ref_e = -10.0000
        rc_e = ref_e - 0.0057
        pc_e = ref_e - 0.0340
        saddle = {
            "scan": "g1",
            "job": "grids/g1/full",
            "verified": True,
            "energy_eh": ref_e + 0.015,
            "rc_energy_eh": rc_e,
            "pc_energy_eh": pc_e,
            "barrier_kj": (ref_e + 0.015 - rc_e) * 2625.5,
            "height_kj": 0.015 * 2625.5,
            "ends": {"rc": "grids/g1/irc/minF.xtbopt", "pc": "grids/g1/irc/minB.xtbopt"},
            "reaction": {"formed": [["H", "Cl"]], "broken": [["Cl", "Cl"]]},
        }
        ref = precords.Reference(level="GFN2-xTB", solvent="water",
                                 partners=[], energy_eh=ref_e)
        states = exstatus.route_states(tree, doc, [saddle], reference=ref)
        marks = exstatus.route_marks(tree, doc, saddle, reference=ref)
        check("exothermic H-bonded reactant complex of multi-fragment partner is first-step",
              states.get("g1") == "first" and marks["first_step"] is True,
              f"states={states} marks={marks}")


def test_order_by_diagonal_sorts_low_barrier_2d_and_1d_grids_first():
    print("\ndiagonal screen: _order_by_diagonal sorts 2D and 1D grids by peak energy")
    import tempfile
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from unittest import mock

    from chemchi.core import pot_records as exrecords, pot_runtime as exruntime, pot_step_route as exroute
    from chemchi.core.pool import Pose

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        doc = {"candidates": [
            {"rank": r, "changes": [], "products": []} for r in (1, 2, 3)
        ]}
        plan = exrecords.Plan(
            candidates=[], solvent=None, ceiling=150.0, starts=1,
            pool={}, poses=[], aligned=[], grids=[], conformers=None, crest={})
        run = exroute._RouteRun(exroute.RouteInputs(
            arm=exruntime.Arm(None, {}), tree=tree, env={}, document=doc,
            plan=plan, binaries={"xtb": "xtb"}, cores=2))
        run.starts = {"s1": Pose("s1", [("C", 0.0, 0.0, 0.0)], None)}
        ax = {"atoms": [0, 0], "kind": "approach", "begin": 2.5, "end": 1.7, "points": 3}
        groups = [
            [{"folder": "g-high-2d", "name": "g-high-2d", "start": "s1", "answer": 1, "axes": [ax, ax], "drivers": [[0, 0], [0, 0]], "atoms": [0], "changes": []}],
            [{"folder": "g-mid-1d", "name": "g-mid-1d", "start": "s1", "answer": 2, "axes": [ax], "drivers": [[0, 0]], "atoms": [0], "changes": []}],
            [{"folder": "g-low-2d", "name": "g-low-2d", "start": "s1", "answer": 3, "axes": [ax, ax], "drivers": [[0, 0], [0, 0]], "atoms": [0], "changes": []}],
        ]
        energies = {"g-high-2d": -9.9, "g-mid-1d": -10.0, "g-low-2d": -10.2}

        def fake_axis(_self, _folder, _axis, atoms, *_rest):
            return [(energies["g-mid-1d"], atoms)], None

        def fake_diag(self, folder, axes, atoms, points):
            name = folder.parent.name
            return [(energies[name], atoms)], None

        with mock.patch.object(exroute._RouteRun, "_run_axis", fake_axis), \
             mock.patch.object(exroute._RouteRun, "_run_diagonal", fake_diag), \
             ThreadPoolExecutor(max_workers=2) as pool:
            ordered = run._order_by_diagonal(groups, pool)
        check("low-peak 2D, mid-peak 1D, high-peak 2D order",
              [g[0]["folder"] for g in ordered] == ["g-low-2d", "g-mid-1d", "g-high-2d"],
              f"{[g[0]['folder'] for g in ordered]}")


def test_stageable_screens_guesses_above_max_stage_guess_kj():
    print("\nscreening: _stageable rejects >MAX_STAGE_GUESS_KJ unless --no-early-stop")
    from chemchi.core import pot_records as exrecords, pot_runtime as exruntime, pot_step_route as exroute

    doc = {"candidates": []}
    plan = exrecords.Plan(
        candidates=[], solvent=None, ceiling=1000.0, starts=1,
        pool={}, poses=[], aligned=[], grids=[], conformers=None, crest={})
    run = exroute._RouteRun(exroute.RouteInputs(
        arm=exruntime.Arm(None, {}), tree=".", env={}, document=doc,
        plan=plan, binaries={}, cores=1, no_early_stop=False))
    high_guess = [{"barrier": 650.0, "above_ceiling": False}]
    ok_guess = [{"barrier": 450.0, "above_ceiling": False}]
    check("_stageable screens >600 kJ/mol guess and allows <=600 kJ/mol",
          not run._stageable("g1", high_guess) and run._stageable("g2", ok_guess))
    run_all = exroute._RouteRun(exroute.RouteInputs(
        arm=exruntime.Arm(None, {}), tree=".", env={}, document=doc,
        plan=plan, binaries={}, cores=1, no_early_stop=True))
    check("--no-early-stop bypasses 600 kJ/mol screening cap",
          run_all._stageable("g1", high_guess))


def test_pre_optts_deduplicates_duplicate_guess_and_converged_ts():
    print("\ndedup: duplicate guesses and converged TSs skip ORCA OptTS")
    import tempfile
    from pathlib import Path
    from chemchi.core import pot_records as exrecords, pot_runtime as exruntime, pot_shared as exshared, pot_step_route as exroute

    base_atoms = [
        ("C", 0.0, 0.0, 0.0),
        ("C", 1.5, 0.0, 0.0),
        ("O", 2.8, 0.5, 0.0),
        ("H", 0.7, 1.0, 0.0),
        ("H", 1.5, -1.0, 0.0),
    ]
    # Rigidly rotated (90 deg in xy) + translated + swapped H indices.
    perm_rot_atoms = [
        ("C", 10.0, 5.0, 0.0),
        ("C", 10.0, 6.5, 0.0),
        ("O", 9.5, 7.8, 0.0),
        ("H", 11.0, 6.5, 0.0),
        ("H", 9.0, 5.7, 0.0),
    ]
    distinct_atoms = [
        ("C", 0.0, 0.0, 0.0),
        ("C", 1.5, 0.0, 0.0),
        ("O", 2.8, 0.5, 0.0),
        ("H", 2.3, 1.3, 0.0),
        ("H", 1.5, -1.0, 0.0),
    ]
    ts_atoms = [
        ("C", 0.0, 0.0, 0.0),
        ("C", 1.5, 0.0, 0.0),
        ("O", 2.5, 1.2, 0.0),
        ("H", 1.2, 1.1, 0.0),
        ("H", 1.5, -1.0, 0.0),
    ]

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for name in ("g0", "g1", "g2", "g3", "g4"):
            (tree / "grids" / name).mkdir(parents=True)
        # Seed an existing converged TS on g0.
        (tree / "grids" / "g0" / "full").mkdir(parents=True)
        (tree / "grids" / "g0" / "full" / "ts.xyz").write_text(
            exshared.scan_xyz(ts_atoms, "converged TS"))
        exrecords.update_grid(
            tree / "grids" / "g0",
            name="g0",
            saddle={
                "scan": "g0", "kind": "grid", "answer": 1,
                "job": "grids/g0/full", "energy_eh": -10.500,
                "imaginary": -420.0, "imaginary_modes": [-420.0],
                "verified": True, "no_irc": False,
            })

        # Mark g4 as resuming an already-started full OptTS.
        (tree / "grids" / "g4" / "full").mkdir(parents=True)
        (tree / "grids" / "g4" / "full" / "job.inp").write_text("! XTB OptTS Freq\n")

        doc = {"candidates": [{"rank": 1, "changes": [], "products": []}]}
        plan = exrecords.Plan(
            candidates=[], solvent=None, ceiling=150.0, starts=1,
            pool={}, poses=[], aligned=[], grids=[], conformers=None, crest={})
        run = exroute._RouteRun(exroute.RouteInputs(
            arm=exruntime.Arm(None, {}), tree=tree, env={}, document=doc,
            plan=plan, binaries={}, cores=1, no_early_stop=False))
        run.entries = [
            {"folder": name, "name": name, "answer": 1, "axes": [], "changes": []}
            for name in ("g0", "g1", "g2", "g3", "g4")
        ]
        run._seed_seen_saddles()

        launched: list[tuple[str, list]] = []

        def fake_full(name, _grid, _folder, atoms, _attempt, _threads, _budget):
            launched.append((name, atoms))
            return None, False

        run._full_stage = fake_full  # type: ignore[method-assign]
        run.guesses = {
            "g1": [{"point": [0, 0], "energy": -10.0, "barrier": 50.0,
                    "above_ceiling": False, "atoms": base_atoms,
                    "base": tree / "grids" / "g1"}],
            "g2": [
                {"point": [0, 0], "energy": -10.001, "barrier": 50.0,
                 "above_ceiling": False, "atoms": perm_rot_atoms,
                 "base": tree / "grids" / "g2"},
                {"point": [0, 1], "energy": -10.0, "barrier": 50.0,
                 "above_ceiling": False, "atoms": distinct_atoms,
                 "base": tree / "grids" / "g2"},
            ],
            "g3": [{"point": [0, 0], "energy": -10.499, "barrier": 50.0,
                    "above_ceiling": False, "atoms": ts_atoms,
                    "base": tree / "grids" / "g3"}],
            "g4": [{"point": [0, 0], "energy": -10.0, "barrier": 50.0,
                    "above_ceiling": False, "atoms": base_atoms,
                    "base": tree / "grids" / "g4"}],
        }

        run.run_stages("g1")
        run.run_stages("g2")
        run.run_stages("g3")
        run.run_stages("g4")

        check("g1 launches OptTS once",
              sum(1 for nm, _ in launched if nm == "g1") == 1,
              f"launched={[nm for nm, _ in launched]}")
        check("g2 skips rotated/permuted duplicate and advances to distinct second guess",
              [(nm, atoms) for nm, atoms in launched if nm == "g2"]
              == [("g2", distinct_atoms)],
              f"launched={launched}")
        check("g3 matching seeded converged TS skips OptTS",
              all(nm != "g3" for nm, _ in launched),
              f"launched={[nm for nm, _ in launched]}")
        check("g4 resuming existing full/job.inp is not skipped",
              sum(1 for nm, _ in launched if nm == "g4") == 1,
              f"launched={[nm for nm, _ in launched]}")
        # Same geometry as g1 but >5 kJ/mol higher energy must not be skipped.
        (tree / "grids" / "g5").mkdir(parents=True)
        run.entries.append({"folder": "g5", "name": "g5", "answer": 1, "axes": [], "changes": []})
        run.guesses["g5"] = [{"point": [0, 0], "energy": -9.995, "barrier": 50.0,
                              "above_ceiling": False, "atoms": base_atoms,
                              "base": tree / "grids" / "g5"}]
        run.run_stages("g5")
        check("g5 with identical geometry but >5 kJ/mol energy delta runs OptTS",
              sum(1 for nm, _ in launched if nm == "g5") == 1,
              f"launched={[nm for nm, _ in launched]}")


def test_pre_optts_preserves_distinct_transferred_h_positions():
    print("\ndedup: identical heavy skeleton with distinct transferred-H positions both run")
    import tempfile
    from pathlib import Path
    from chemchi.core import pot_records as exrecords, pot_runtime as exruntime, pot_step_route as exroute

    heavy = [
        ("C", 0.0, 0.0, 0.0),
        ("C", 1.5, 0.0, 0.0),
        ("C", 3.0, 0.0, 0.0),
        ("O", 4.3, 0.4, 0.0),
    ]
    h_at_c1 = [*heavy, ("H", 0.4, 1.1, 0.0)]
    h_at_c3 = [*heavy, ("H", 2.9, 1.1, 0.0)]
    h_at_o4 = [*heavy, ("H", 4.2, 1.4, 0.0)]

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for name in ("g1", "g2", "g3"):
            (tree / "grids" / name).mkdir(parents=True)
        doc = {"candidates": [{"rank": 1, "changes": [], "products": []}]}
        plan = exrecords.Plan(
            candidates=[], solvent=None, ceiling=150.0, starts=1,
            pool={}, poses=[], aligned=[], grids=[], conformers=None, crest={})
        run = exroute._RouteRun(exroute.RouteInputs(
            arm=exruntime.Arm(None, {}), tree=tree, env={}, document=doc,
            plan=plan, binaries={}, cores=1, no_early_stop=False))
        run.entries = [
            {"folder": name, "name": name, "answer": 1, "axes": [], "changes": []}
            for name in ("g1", "g2", "g3")
        ]
        launched: list[str] = []
        run._full_stage = lambda name, *_a, **_k: (launched.append(name) or None, False)  # type: ignore[method-assign]
        run.guesses = {
            "g1": [{"point": [0, 0], "energy": -10.0, "barrier": 50.0,
                    "above_ceiling": False, "atoms": h_at_c1,
                    "base": tree / "grids" / "g1"}],
            "g2": [{"point": [0, 0], "energy": -10.0, "barrier": 50.0,
                    "above_ceiling": False, "atoms": h_at_c3,
                    "base": tree / "grids" / "g2"}],
            "g3": [{"point": [0, 0], "energy": -10.0, "barrier": 50.0,
                    "above_ceiling": False, "atoms": h_at_o4,
                    "base": tree / "grids" / "g3"}],
        }
        for name in ("g1", "g2", "g3"):
            run.run_stages(name)
        check("all three distinct H-transfer positions launch OptTS",
              launched == ["g1", "g2", "g3"],
              f"launched={launched}")


def test_pre_optts_dedup_bypassed_by_no_early_stop():
    print("\ndedup: --no-early-stop bypasses pre-OptTS guess deduplication")
    import tempfile
    from pathlib import Path
    from chemchi.core import pot_records as exrecords, pot_runtime as exruntime, pot_step_route as exroute

    atoms = [
        ("C", 0.0, 0.0, 0.0),
        ("O", 1.4, 0.0, 0.0),
        ("H", 0.7, 0.9, 0.0),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for name in ("g1", "g2"):
            (tree / "grids" / name).mkdir(parents=True)
        doc = {"candidates": [{"rank": 1, "changes": [], "products": []}]}
        plan = exrecords.Plan(
            candidates=[], solvent=None, ceiling=150.0, starts=1,
            pool={}, poses=[], aligned=[], grids=[], conformers=None, crest={})
        run = exroute._RouteRun(exroute.RouteInputs(
            arm=exruntime.Arm(None, {}), tree=tree, env={}, document=doc,
            plan=plan, binaries={}, cores=1, no_early_stop=True))
        run.entries = [
            {"folder": name, "name": name, "answer": 1, "axes": [], "changes": []}
            for name in ("g1", "g2")
        ]
        launched: list[str] = []
        run._full_stage = lambda name, *_a, **_k: (launched.append(name) or None, False)  # type: ignore[method-assign]
        run.guesses = {
            "g1": [{"point": [0, 0], "energy": -10.0, "barrier": 50.0,
                    "above_ceiling": False, "atoms": atoms,
                    "base": tree / "grids" / "g1"}],
            "g2": [{"point": [0, 0], "energy": -10.0, "barrier": 50.0,
                    "above_ceiling": False, "atoms": atoms,
                    "base": tree / "grids" / "g2"}],
        }
        run.run_stages("g1")
        run.run_stages("g2")
        check("both identical guesses run OptTS under --no-early-stop",
              launched == ["g1", "g2"],
              f"launched={launched}")


def test_continuous_queue_defers_optts_retries_extra_guesses_and_long_donor():
    print("\nroute: _ContinuousQueue defers unconverged retries, extra guesses and long-donor behind first-pass Driver sets")
    import tempfile
    from pathlib import Path
    from chemchi.core import pot_records as exrecords, pot_runtime as exruntime, pot_step_route as exroute

    atoms = [("C", 0.0, 0.0, 0.0), ("O", 1.4, 0.0, 0.0), ("H", 0.7, 0.9, 0.0)]
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for name in ("g1", "g2", "g3"):
            (tree / "grids" / name).mkdir(parents=True)
        doc = {"candidates": [
            {"rank": r, "changes": [], "products": []} for r in (1, 2, 3)
        ]}
        plan = exrecords.Plan(
            candidates=[], solvent=None, ceiling=150.0, starts=1,
            pool={}, poses=[], aligned=[], grids=[], conformers=None, crest={})
        run = exroute._RouteRun(exroute.RouteInputs(
            arm=exruntime.Arm(None, {}), tree=tree, env={}, document=doc,
            plan=plan, binaries={}, cores=1, no_early_stop=True))
        run.entries = [
            {"folder": "g1", "name": "g1", "answer": 1, "start": "s1",
             "axes": [{"begin": 2.4, "end": 1.0,
                       "donor": {"begin": 1.0, "end": 1.8}}],
             "changes": []},
            {"folder": "g2", "name": "g2", "answer": 2, "start": "s1",
             "axes": [{"begin": 2.4, "end": 1.0}], "changes": []},
            {"folder": "g3", "name": "g3", "answer": 3, "start": "s1",
             "axes": [{"begin": 2.4, "end": 1.0}], "changes": []},
        ]
        events: list[tuple] = []
        readings: dict[str, str] = {}

        def fake_grid(entry):
            name = entry["folder"]
            events.append(("scan", name))
            folder = tree / "grids" / name
            guesses = [
                {"base": folder, "point": [0, 0], "energy": -10.0,
                 "barrier": 50.0, "above_ceiling": False, "atoms": atoms},
            ]
            if name in ("g1", "g2"):
                guesses.append(
                    {"base": folder, "point": [0, 1], "energy": -9.99,
                     "barrier": 55.0, "above_ceiling": False, "atoms": atoms})
            run.grid_data[name] = {"guesses": guesses}

        pass_results = {
            ("g2", 1): (-10.0, [{"cm1": -450.0}], [{"cm1": -450.0}], [(0, 1)]),
            ("g3", 1): (-10.1, [{"cm1": -460.0}], [{"cm1": -460.0}], [(0, 1)]),
        }

        def fake_full(name, _grid, _folder, _atoms, attempt, _threads,
                      _budget, defer_retry=False):
            events.append(("optts", name, attempt, defer_retry))
            if name == "g1" and attempt == 1 and defer_retry:
                return "retry", False
            return pass_results.get((name, attempt)), False

        def fake_irc(rec, _threads, _budget):
            events.append(("irc", rec.scan, rec.attempt))
            run.irc_attempted.add((rec.scan, rec.attempt))
            readings[rec.scan] = (exroute.NO_CHANGE if rec.scan == "g2"
                                  else exroute.FIND)

        def fake_long_donor(name):
            events.append(("long_donor", name))
            ld_dir = tree / "grids" / name / exroute.LONG_DONOR
            ld_dir.mkdir(parents=True, exist_ok=True)
            run.guesses[name] = [
                *run.guesses[name],
                {"base": ld_dir, "point": [1, 0], "energy": -9.98,
                 "barrier": 60.0, "above_ceiling": False, "atoms": atoms},
            ]
            return True

        run.run_grid = fake_grid  # type: ignore[method-assign]
        run._full_stage = fake_full  # type: ignore[method-assign]
        run.run_irc = fake_irc  # type: ignore[method-assign]
        run._long_donor_scan = fake_long_donor  # type: ignore[method-assign]
        run._saddle_reading = lambda name: readings.get(name, "")  # type: ignore[method-assign]

        run._run_groups(run._driver_groups())

        expected = [
            ("scan", "g1"),
            ("optts", "g1", 1, True),
            ("scan", "g2"),
            ("optts", "g2", 1, True),
            ("irc", "g2", 1),
            ("scan", "g3"),
            ("optts", "g3", 1, True),
            ("irc", "g3", 1),
            ("optts", "g1", 1, False),
            ("optts", "g1", 2, False),
            ("optts", "g2", 2, False),
            ("long_donor", "g1"),
            ("optts", "g1", 3, False),
        ]
        check("first-pass scans, 1st-attempt OptTS and IRC run ahead of retries, extra guesses and long-donor",
              events == expected,
              f"got={events}\nexpected={expected}")


def test_continuous_queue_defers_resumed_retry_behind_unseen_driver_set():
    print("\nroute: _ContinuousQueue defers resumed retry/attempt-2 grids behind unseen Driver sets")
    import tempfile
    from pathlib import Path
    from chemchi.core import pot_records as exrecords, pot_runtime as exruntime, pot_step_route as exroute

    atoms = [("C", 0.0, 0.0, 0.0), ("O", 1.4, 0.0, 0.0)]
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        g1 = tree / "grids" / "g1"
        g2 = tree / "grids" / "g2"
        (g1 / exroute.UNCONVERGED).mkdir(parents=True)
        g2.mkdir(parents=True)
        doc = {"candidates": [
            {"rank": 1, "changes": [], "products": []},
            {"rank": 2, "changes": [], "products": []},
        ]}
        plan = exrecords.Plan(
            candidates=[], solvent=None, ceiling=150.0, starts=1,
            pool={}, poses=[], aligned=[], grids=[], conformers=None, crest={})
        run = exroute._RouteRun(exroute.RouteInputs(
            arm=exruntime.Arm(None, {}), tree=tree, env={}, document=doc,
            plan=plan, binaries={}, cores=1, no_early_stop=True))
        run.entries = [
            {"folder": "g1", "name": "g1", "answer": 1, "start": "s1",
             "axes": [{"begin": 2.4, "end": 1.0}], "changes": []},
            {"folder": "g2", "name": "g2", "answer": 2, "start": "s1",
             "axes": [{"begin": 2.4, "end": 1.0}], "changes": []},
        ]
        events: list[tuple] = []

        def fake_grid(entry):
            name = entry["folder"]
            events.append(("scan", name))
            folder = tree / "grids" / name
            run.grid_data[name] = {"guesses": [
                {"base": folder, "point": [0, 0], "energy": -10.0,
                 "barrier": 50.0, "above_ceiling": False, "atoms": atoms},
            ]}

        def fake_full(name, _grid, _folder, _atoms, attempt, _threads,
                      _budget, defer_retry=False):
            events.append(("optts", name, attempt, defer_retry))
            return None, False

        run.run_grid = fake_grid  # type: ignore[method-assign]
        run._full_stage = fake_full  # type: ignore[method-assign]

        run._run_groups(run._driver_groups())

        expected = [
            ("scan", "g1"),
            ("scan", "g2"),
            ("optts", "g2", 1, True),
            ("optts", "g1", 1, False),
        ]
        check("resumed full-unconverged retry runs after unseen Driver set's scan and 1st OptTS",
              events == expected,
              f"got={events}\nexpected={expected}")


def test_full_stage_defers_unconverged_retry_then_runs_it_on_resume():
    print("\nroute: _full_stage defers unconverged retry on first pass and runs it when allow_retry is enabled")
    import tempfile
    from pathlib import Path
    from chemchi.core import pot_records as exrecords, pot_runtime as exruntime, pot_shared as exshared, pot_step_route as exroute

    unconverged_out = (
        "*                GEOMETRY OPTIMIZATION CYCLE   1            *\n"
        "---------------------------------\n"
        "CARTESIAN COORDINATES (ANGSTROEM)\n"
        "---------------------------------\n"
        "  C      0.000000      0.000000      0.000000\n"
        "  O      1.550000      0.000000      0.000000\n"
        "\n"
        "FINAL SINGLE POINT ENERGY     -19.950000000\n"
        "          RMS gradient        0.0010000000   0.0001000000      NO\n"
        "          MAX gradient        0.0090000000   0.0003000000      NO\n"
        "          RMS step            0.0100000000   0.0020000000      NO\n"
        "          MAX step            0.0500000000   0.0040000000      NO\n"
        "The optimization has not yet converged - more geometry cycles are needed\n"
        "                             ****ORCA TERMINATED NORMALLY****\n"
    )
    atoms = [("C", 0.0, 0.0, 0.0), ("O", 1.4, 0.0, 0.0)]
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        folder = tree / "grids" / "g1"
        folder.mkdir(parents=True)
        doc = {"candidates": [{"rank": 1, "changes": [], "products": []}]}
        plan = exrecords.Plan(
            candidates=[], solvent=None, ceiling=150.0, starts=1,
            pool={}, poses=[], aligned=[], grids=[], conformers=None, crest={})
        run = exroute._RouteRun(exroute.RouteInputs(
            arm=exruntime.Arm(None, {}), tree=tree, env={}, document=doc,
            plan=plan, binaries={}, cores=1, no_early_stop=True))
        run.reference = exrecords.Reference(
            energy_eh=-20.0, level="xtb", solvent=None, partners={})
        grid = {"folder": "g1", "name": "g1", "answer": 1, "axes": [],
                "changes": []}
        run.entries = [grid]
        budget = exshared.CoreBudget(1)
        run_calls: list[str] = []

        def fake_run_full(_name, full, _threads, _budget, _stop_check=None):
            inp = (full / "job.inp").read_text()
            run_calls.append("retry" if f"MaxIter {exroute.RETRY_MAX_ITER}" in inp
                             else "first")
            if not (full / "job.out").is_file():
                (full / "job.out").write_text(unconverged_out)
            return None

        run._run_full = fake_run_full  # type: ignore[method-assign]
        run._read_passed = lambda *_a: None  # type: ignore[method-assign]

        passed1, stopped1 = run._full_stage(
            "g1", grid, folder, atoms, 1, 1, budget, defer_retry=True)
        check("defer_retry=True returns ('retry', False) without moving full/",
              passed1 == "retry" and stopped1 is False
              and not (folder / exroute.UNCONVERGED).is_dir(),
              f"passed1={passed1} stopped1={stopped1}")

        passed2, stopped2 = run._full_stage(
            "g1", grid, folder, atoms, 1, 1, budget, defer_retry=False)
        check("defer_retry=False moves full/ to full-unconverged/ and runs retry",
              passed2 is None and stopped2 is False
              and (folder / exroute.UNCONVERGED / "job.inp").is_file()
              and f"MaxIter {exroute.RETRY_MAX_ITER}" in (folder / "full" / "job.inp").read_text()
              and run_calls[-1] == "retry",
              f"passed2={passed2} stopped2={stopped2} calls={run_calls}")


BLACK_BOX_TESTS = [
    'test_a_numerical_hessian_job_reports_progress',
    'test_ls_lists_every_job_boundedly',
    'test_ls_prints_labels_an_agent_can_pass_back',
    'test_freqs_and_its_mode_agree_on_a_starting_hessian',
    'test_freqs_mode_reports_the_host_share',
    'test_compare_reports_the_rmsd_and_movers',
    'test_geom_atoms_prints_a_subset',
    'test_wait_reports_without_blocking',
    'test_input_reports_the_setup',
    'test_notes_prints_the_leading_comments',
    'test_a_draft_carries_its_provenance_not_its_sources_note',
    'test_derive_neb_ts_refusals',
    'test_derive_neb_ts_warns_about_an_unconverged_end',
    'test_derive_neb_ts_refuses_a_bad_guess',
    'test_check_reads_the_neb_ts_guess',
    'test_an_irc_from_an_neb_ts_drops_the_neb_block',
    'test_check_reports_an_unbalanced_block',
    'test_check_counts_the_seed_hessian_of_an_optimization',
    'test_barrier_refuses_a_ts_without_one_imaginary_frequency',
    'test_select_saves_and_lists_named_groups',
    'test_the_old_class_route_is_gone',
    'test_new_smiles_reports_a_preferred_tautomer',
    'test_the_pruned_count_counts_candidates',
    'test_changes_reports_the_bonds_between_two_geometries',
    'test_derive_writes_a_constraints_block',
    'test_derive_replaces_a_constraints_group',
    'test_derive_push_starts_from_s_not_prev',
    'test_derive_push_takes_an_ec_that_lists_b_first',
    'test_derive_push_holds_a_broken_bond_past_its_target',
    'test_explore_reference_refuses_an_unconverged_partner',
    'test_no_tier_writes_a_step_view',
    'test_an_open_exploration_starts_at_two',
    'test_a_mapped_reaction_has_no_ceiling_on_the_route',
    'test_explore_refuses_top',
    'test_the_stand_in_neb_ts_ends_below_its_ts',
    'test_connectivity_names_a_ring_that_left_its_chair',
    'test_connectivity_labels_chair_reading_changes_as_conformer_warnings',
    'test_run_reports_a_quick_finish',
    'test_derive_replaces_a_one_line_constraints_group',
]

SLOW_TESTS = [
    "test_a_lower_pass_in_a_later_run_is_one_saddle",
    "test_the_route_adds_little_between_jobs",
    "test_explore_refuses_top",
    "test_a_folded_ts_is_named_under_the_saddle_it_merged_into",
    "test_two_guesses_reaching_one_saddle_get_one_irc",
    "test_lowering_starts_keeps_a_found_ts",
]

TESTS = [
    "test_a_numerical_hessian_job_reports_progress",
    "test_only_orca_inputs_are_jobs",
    "test_ls_lists_every_job_boundedly",
    "test_ls_prints_labels_an_agent_can_pass_back",
    "test_freqs_and_its_mode_agree_on_a_starting_hessian",
    "test_freqs_mode_reports_the_host_share",
    "test_displace_drafts_a_checked_job",
    "test_compare_reports_the_rmsd_and_movers",
    "test_geom_atoms_prints_a_subset",
    "test_wait_reports_without_blocking",
    "test_input_reports_the_setup",
    "test_notes_prints_the_leading_comments",
    "test_the_cheap_status_pins_its_documented_exceptions",
    "test_a_finishing_running_job_raises_its_event",
    "test_a_running_job_is_never_released_and_still_raises_its_event",
    "test_a_job_left_while_quiet_is_released_with_its_entry",
    "test_a_job_that_starts_later_does_not_pull_the_cursor",
    "test_a_released_job_keeps_naming_its_log",
    "test_a_folder_counts_no_flags",
    "test_a_full_history_names_its_oldest_geometry_kept",
    "test_each_job_opens_in_its_defaults",
    "test_deleting_a_job_removes_its_row_live",
    "test_b_does_not_leave_the_agents_mode_running",
    "test_edit_sets_an_angle",
    "test_edit_drafts_a_job",
    "test_a_draft_carries_its_provenance_not_its_sources_note",
    "test_derive_writes_an_neb_ts_job",
    "test_derive_neb_ts_refusals",
    "test_derive_neb_ts_warns_about_an_unconverged_end",
    "test_derive_writes_an_neb_ts_image_count_and_guess",
    "test_derive_neb_ts_refuses_a_bad_guess",
    "test_check_reads_the_neb_ts_guess",
    "test_an_irc_from_an_neb_ts_drops_the_neb_block",
    "test_check_reports_an_unbalanced_block",
    "test_check_counts_the_seed_hessian_of_an_optimization",
    "test_barrier_reports_the_electronic_barrier",
    "test_barrier_reports_the_free_energy_barrier",
    "test_barrier_reports_the_wigner_coefficient_and_rates",
    "test_barrier_refuses_a_ts_without_one_imaginary_frequency",
    "test_select_saves_and_lists_named_groups",
    "test_run_starts_orca_only_when_it_should",
    "test_the_old_class_route_is_gone",
    "test_a_job_knows_its_program_and_log",
    "test_a_directory_names_its_runs",
    "test_new_smiles_reports_a_preferred_tautomer",
    "test_the_pruned_count_counts_candidates",
    "test_changes_reports_the_bonds_between_two_geometries",
    "test_a_one_molecule_set_is_read_on_its_own_atoms",
    "test_pool_scoring_starts_no_process",
    "test_derive_writes_a_constraints_block",
    "test_derive_replaces_a_constraints_group",
    "test_derive_push_starts_from_s_not_prev",
    "test_derive_push_takes_an_ec_that_lists_b_first",
    "test_derive_push_holds_a_broken_bond_past_its_target",
    "test_explore_reference_refuses_an_unconverged_partner",
    "test_explore_reference_not_ready_says_why",
    "test_the_orca_inputs_are_the_measured_ones",
    "test_no_irc_then_ts_runs_the_irc",
    "test_ts_then_no_irc_keeps_the_verified_saddle",
    "test_kick_irc_verifies_without_orca",
    "test_kick_irc_falls_back_to_orca_when_ends_collapse",
    "test_irc_orca_skips_kick",
    "test_irc_cli_flags",
    "test_a_saddle_with_two_imaginary_modes_is_not_verified",
    "test_a_short_irc_is_retried_once_with_tight_thresholds",
    "test_a_one_sided_short_irc_retries_only_that_direction",
    "test_wait_orca_job_stops_early_when_should_stop_triggers",
    "test_an_irc_at_its_step_cap_far_below_the_ts_is_not_retried",
    "test_a_retry_that_stalls_again_is_not_retried_twice",
    "test_only_a_first_step_prints_a_partners_height",
    "test_an_irc_end_far_below_partners_is_not_a_first_step",
    "test_a_reaction_and_its_reverse_are_one_group",
    "test_start1_skipped_when_start0_verifies_below_ceiling_and_runs_when_start0_fails",
    "test_full_attempts_capped_at_four_with_long_donor_and_distinct_guesses",
    "test_ts_early_stops_on_dry_tail_and_resumes_with_no_early_stop",
    "test_a_lower_pass_in_a_later_run_is_one_saddle",
    "test_a_merged_ts_stays_readable_in_pot_status",
    "test_a_folded_ts_is_named_under_the_saddle_it_merged_into",
    "test_no_tier_writes_a_step_view",
    "test_a_flexible_one_molecule_route_reaches_hit_from_crest_a",
    "test_a_flexible_molecules_first_crest_search_asks_and_names_its_pool",
    "test_a_supplied_pool_names_the_runtype_its_toml_states",
    "test_the_route_runs_a_saddle_end_to_end",
    "test_the_route_finds_the_c9_hydration_saddle",
    "test_a_shared_grid_answers_to_the_lower_rank",
    "test_the_full_stage_starts_from_the_grids_top_frame",
    "test_two_guesses_reaching_one_saddle_get_one_irc",
    "test_a_refused_job_ends_only_its_guess",
    "test_the_route_runs_jobs_at_the_core_budget",
    "test_a_charged_pair_carries_its_charge_through_the_route",
    "test_the_funnel_reads_the_route",
    "test_the_route_adds_little_between_jobs",
    "test_status_is_quick_on_a_large_route",
    "test_status_returns_each_of_many_grids_under_its_own_candidate",
    "test_a_replan_drops_the_starts_and_grids_of_a_gone_candidate",
    "test_status_starts_no_process_with_crest_searches",
    "test_lowering_starts_keeps_a_found_ts",
    "test_a_guess_merged_into_another_candidates_saddle_is_not_gate_failed",
    "test_a_finished_full_optts_with_a_gate_failure_reads_gate_failed",
    "test_a_running_optts_is_not_job_failed",
    "test_a_gone_candidate_is_not_answered_by_its_old_rank",
    "test_a_killed_optts_reads_job_failed",
    "test_a_second_tier_changes_nothing_while_a_route_runs",
    "test_a_second_ts_leaves_the_first_routes_record",
    "test_a_stop_marker_beats_a_fresh_file_under_mtime",
    "test_a_guess_waiting_for_its_full_optts_is_not_gate_failed",
    "test_an_open_exploration_starts_at_two",
    "test_a_known_reaction_reports_its_hit",
    "test_a_mapped_reaction_has_no_ceiling_on_the_route",
    "test_explore_refuses_top",
    "test_the_stand_in_neb_ts_ends_below_its_ts",
    "test_connectivity_names_a_ring_that_left_its_chair",
    "test_connectivity_labels_chair_reading_changes_as_conformer_warnings",
    "test_ring_reading_warning_preserves_its_scope_and_keys",
    "test_an_xtb_optimisation_keeps_its_frames_as_it_grows",
    "test_a_renamed_run_carries_its_job_file",
    "test_the_runner_starts_and_stops_xtb_and_crest",
    "test_run_reports_a_quick_finish",
    "test_derive_replaces_a_one_line_constraints_group",
    "test_long_donor_resume_respects_cap_and_verified_find",
    "test_route_stop_safety_and_shared_row_pool",
    "test_multifragment_partner_h_bonded_complex_is_first_step",
    "test_order_by_diagonal_sorts_low_barrier_2d_and_1d_grids_first",
    "test_stageable_screens_guesses_above_max_stage_guess_kj",
    "test_pre_optts_deduplicates_duplicate_guess_and_converged_ts",
    "test_pre_optts_preserves_distinct_transferred_h_positions",
    "test_pre_optts_dedup_bypassed_by_no_early_stop",
    "test_continuous_queue_defers_optts_retries_extra_guesses_and_long_donor",
    "test_continuous_queue_defers_resumed_retry_behind_unseen_driver_set",
    "test_full_stage_defers_unconverged_retry_then_runs_it_on_resume",
]


if __name__ == "__main__":
    # A worker keeps the suite's shared temporary folder it was handed:
    # a second private one here would hide every fixture another worker
    # built.
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
