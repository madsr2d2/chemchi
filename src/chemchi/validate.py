"""The parser on a real tree, and the check that every marker reaches it.

    python -m chemchi.validate [ROOT]

`MARKER_CASES` is the part with a verdict (exit 1 if any marker line is not
read); the rest prints what the parser made of every job under ROOT, for a
person to compare against the outputs themselves."""
from __future__ import annotations

import sys
from pathlib import Path

from .core.discovery import discover
from .core.job import Job
from .core.liveness import lookup, make_probe, running_orca_cwds
from .core.parser import JobState, Parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    root = Path(argv[0] if argv else ".").resolve()
    running_cwds = running_orca_cwds()
    probe = make_probe("auto")
    jobs = discover(root)
    snapshot = probe.snapshot([ref.path for ref in jobs])
    print(f"discover found {len(jobs)} jobs under {root}\n")
    for ref in jobs:
        job = Job.from_ref(ref, root)
        job.refresh(lookup(snapshot, probe, ref.path, ref.stem,
                           program=job.state.program))
        state = job.state
        print(f"--- {ref.label} ({ref.stem}) ---")
        print(f"  status: {job.status.value}  (liveness: {job.liveness.source})")
        for flag in job.flags:
            print(f"  ! {flag.code}: {flag.message}")
        print(f"  bytes read: {state.offset}  cycle: {state.cycle}  "
              f"convergence steps: {len(state.convergence_history)}  "
              f"eigenvalue readings: {len(state.eigen_history)}")
        print(f"  final_energy: {state.final_energy} ({state.final_energy_label})  "
              f"n_imaginary: {state.n_imaginary}  wall_time_s: {state.wall_time_s}")
        print(f"  normal_completion: {state.normal_completion}  opt_converged: {state.opt_converged}  "
              f"opt_maxiter_reached: {state.opt_maxiter_reached}  "
              f"qm2_errors: {state.orca.qm2_error_count}")
        print()

    print("running orca* cwds detected on this machine:")
    for cwd, started in running_cwds.items():
        print(f"  {cwd}  (started {started:.0f})")

    print("\n--- prefilter coverage ---")
    return 1 if check_markers() else 0


# One line per marker `feed_line` reads, and the field it must land in (the
# predicate gets the record and the parser, for the flags only the parser holds). The
# parser runs its patterns behind literal prefilters (`_RARE_MARKERS_RE`,
# `_CONV_HINT_RE`), so a pattern whose literal is missing from its prefilter
# would simply stop matching -- silently, and only on real output. This is the
# check that says so: it drives the whole path, prefilter included, rather
# than inspecting the regexes.
MARKER_CASES = [
    ("         *              GEOMETRY OPTIMIZATION CYCLE   7            *",
     lambda s, p: s.cycle == 7),
    ("        Hessian has     1 negative eigenvalue",
     lambda s, p: list(s.eigen_history)[-1][1] == 1),
    ("There was an error in the QM2 calculation",
     lambda s, p: s.orca.qm2_error_count == 1),
    ("ORCA finished by error termination in SCF",
     lambda s, p: s.crashed_marker),
    ("Aborting the run", lambda s, p: s.crashed_marker),
    ("TERMINATING THE RUN", lambda s, p: s.crashed_marker),
    ("[file orca_main/run.cpp, line 1557]: ORCA finished with error return - aborting the run",
     lambda s, p: s.crashed_marker),
    ("DOCKER: All geometry optimizations failed,", lambda s, p: s.crashed_marker),
    ("GSTEP: could not impose initial constraints", lambda s, p: s.crashed_marker),
    ("        It seems like the topology was considered broken",
     lambda s, p: s.docker.topology_broken),
    ("                 ****ORCA TERMINATED NORMALLY****",
     lambda s, p: s.normal_completion),
    ("      ***        THE OPTIMIZATION HAS CONVERGED     ***",
     lambda s, p: s.opt_converged),
    ("Final structured saved to        :             job.solvator.xyz",
     lambda s, p: s.result_geometry_file == "job.solvator.xyz"),
    ("All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz",
     lambda s, p: s.result_geometry_file == "job.docker.struc1.all.optimized.xyz"),
    ("All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz",
     lambda s, p: s.docker.poses_file == "job.docker.struc1.all.optimized.xyz"),
    ("LOWEST INTERACTION ENERGY:  -4.968825 kcal/mol (structure 3)",
     lambda s, p: s.docker.lowest_ie_kcal == -4.968825 and s.docker.lowest_structure == 3),
    ("Number of structures read from file  3",
     lambda s, p: s.docker.guest_count == 3),
    ("Docking approach                     independent",
     lambda s, p: s.docker.approach == "independent"),
    ("The lowest energy structure was 3, with energy -15.404034.",
     lambda s, p: s.docker.docked_guest == 3),
    ("Final charge and multiplicity .... (-1 , 1)",
     lambda s, p: s.docker.charges == [(-1, 1)]),
    ("Docked structures saved to    job.docker.xyz",
     lambda s, p: s.result_geometry_file == "job.docker.xyz"),
    ("       The optimization did not converge but reached the maximum ",
     lambda s, p: s.opt_maxiter_reached),
    ("       The optimization did not converge but reached the maximum number of",
     lambda s, p: s.opt_maxiter_reached),
    ("ERROR: GBW-File job_im4.gbw not found", lambda s, p: s.neb.lost_image == 4),
    ("                    *** OPTIMIZATION RUN DONE ***",
     lambda s, p: s.opt_converged),
    ("FINAL SINGLE POINT ENERGY      -647.909099472771",
     lambda s, p: s.final_energy == -647.909099472771),
    ("FINAL SINGLE POINT ENERGY (QM/QM2)     -873.756647314441",
     lambda s, p: s.final_energy == -873.756647314441 and s.final_energy_label == "QM/QM2"),
    (" THERMOCHEMISTRY AT 298.15K",
     lambda s, p: s.thermochemistry.entries and s.thermochemistry.entries[-1].temperature == 298.15),
    ("Zero point energy                ...      0.02310887 Eh      14.50 kcal/mol",
     lambda s, p: s.thermochemistry.entries[-1].zpe == 0.02310887),
    ("Total Enthalpy                    ...    -75.93457827 Eh",
     lambda s, p: s.thermochemistry.entries[-1].enthalpy == -75.93457827),
    ("Total enthalpy                    ...    -75.93457827 Eh ",
     lambda s, p: s.thermochemistry.entries[-1].enthalpy == -75.93457827),
    ("Final entropy term                ...      0.02052854 Eh     12.88 kcal/mol",
     lambda s, p: s.thermochemistry.entries[-1].entropy_term == 0.02052854),
    ("Final Gibbs free energy         ...    -75.95510681 Eh",
     lambda s, p: s.thermochemistry.entries[-1].free_energy == -75.95510681),
    ("         *               RELAXED SURFACE SCAN STEP   3               *",
     lambda s, p: s.scan.step == 3),
    ("There will be   15 constrained geometry optimizations.",
     lambda s, p: s.scan.total == 15),
    ("There is 1 parameter to be scanned.",
     lambda s, p: s.scan.params == 1),
    ("Max. no of cycles        MaxIter  .... 200",
     lambda s, p: s.max_cycles == 200),
    ("----- Orbital basis set information -----",
     lambda s, p: p._in_orbital_basis),
    ("TOTAL RUN TIME: 0 days 1 hours 2 minutes 3 seconds 456 msec",
     lambda s, p: s.wall_time_s == 3723.456),
    ("QM1 Subsystem      ...  128 129 130",
     lambda s, p: s.orca.qm_atom_indices == {128, 129, 130}),
    ("          Energy change      -0.0000038757            0.0000050000      NO",
     lambda s, p: p._pending_step.get("energy_change") == (-3.8757e-06, 5e-06, False)),
    ("          RMS gradient        0.0004500000            0.0001000000      NO",
     lambda s, p: p._pending_step.get("rms_grad") == (0.00045, 0.0001, False)),
    ("          MAX gradient        0.0025000000            0.0003000000      NO",
     lambda s, p: p._pending_step.get("max_grad") == (0.0025, 0.0003, False)),
    ("          RMS step            0.0020825435            0.0020000000      NO",
     lambda s, p: p._pending_step.get("rms_step") == (0.0020825435, 0.002, False)),
    ("          MAX step            0.0192646101            0.0040000000      YES",
     # A table's MAX step row closes its step into the history.
     lambda s, p: bool(s.convergence_history)
     and (s.convergence_history[-1].max_step, s.convergence_history[-1].max_step_tol,
          s.convergence_history[-1].max_step_conv) == (0.0192646101, 0.004, True)),
    ("NORMAL MODES", lambda s, p: p._in_modes_block),
    ("                           ORCA NUMERICAL FREQUENCIES",
     lambda s, p: s.orca.hessian_done == 0 and s.orca.hessian_total is None),
    ("\t<< Calculating gradient on displaced geometry   3 (of 5) >>",
     lambda s, p: s.orca.hessian_done == 1 and s.orca.hessian_total == 5),
    ("WARNING: It seems that the Numerical calculation ISN'T COMPLETE!",
     lambda s, p: s.orca.numerical_incomplete),
    ("       The gradient convergence is overachieved with ",
     lambda s, p: p._pending_converged_reason == "gradient overachieved"),
    ("       The step convergence is overachieved with ",
     lambda s, p: p._pending_converged_reason == "step overachieved"),
    ("       Everything but the energy has converged. However, the energy",
     lambda s, p: p._pending_converged_reason == "energy nearly converged"),
    ("         *                          FORWARD IRC                      *",
     lambda s, p: s.irc.direction == "forward"),
    ("Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)  B(O 0,H 1)",
     lambda s, p: p._in_irc_rows and s.irc.monitors == ["B(O 0,H 1)"]),
    ("         *  MAXIMUM NUMBER OF ITERATIONS REACHED - STOPPING IRC RUN  *",
     lambda s, p: len(s.irc.maxiter) == 1),
    ("Storing forward trajectory in       .... job_IRC_F_trj.xyz",
     lambda s, p: s.irc.files == {"forward": "job_IRC_F_trj.xyz"}),
    ("Optim.  Iteration  CI   E(CI)-E(0)   max(|Fp|)   RMS(Fp)    dS",
     lambda s, p: p._in_neb_rows and p._neb_phase == "CI"),
    ("Current trajectory will be written to    ....  job_MEP_trj.xyz",
     lambda s, p: s.neb.file == "job_MEP_trj.xyz"),
    ("Number of link atoms                   ... 2",
     lambda s, p: s.orca.link_atoms == 2),
    ("  Mayer bond orders larger than 0.100000",
     lambda s, p: p._in_mayer_block),
    ("----------------------------------------D-I-I-S--------------------------------------------",
     lambda s, p: s.orca.phase == "SCF"),
    ("---------------------------------------S-O-S-C-F--------------------------------------",
     lambda s, p: s.orca.phase == "SCF"),
    ("SCF SETTINGS", lambda s, p: s.orca.phase == "SCF"),
    ("Number of Triples that are to be computed   ...      1487",
     lambda s, p: s.orca.phase == "DLPNO triples"),
    ("                               WAVEFUNCTION STABILITY ANALYSIS",
     lambda s, p: len(s.wavefunction.analyses) == 1 and p._in_stability),
    ("Total energy after final integration           :   -614.382495703 Eh",
     lambda s, p: p._scf_energy == -614.382495703),
    ("Expectation value of <S**2>     :     0.751518",
     lambda s, p: s.wavefunction.s2 == 0.751518),
    ("Ideal value S*(S+1) for S=0.0   :     0.000000",
     lambda s, p: s.wavefunction.s2_ideal == 0.0),
    ("MULLIKEN ATOMIC CHARGES AND SPIN POPULATIONS",
     lambda s, p: p._spin_kind == "mulliken"),
    ("LOEWDIN ATOMIC CHARGES AND SPIN POPULATIONS",
     lambda s, p: p._spin_kind == "loewdin"),
]


def check_markers() -> int:
    # Both paths: `feed_line` behind the per-line prefilters, and `feed_text`,
    # whose whole-chunk scan is one more prefilter that must admit the line.
    failures = 0
    for line, holds in MARKER_CASES:
        for path, feed in (("feed_line", lambda p: p.feed_line(line)),
                           ("feed_text", lambda p: p.feed_text(line + "\n"))):
            parser = Parser(state=JobState(path=Path("/nonexistent"), stem="job"))
            feed(parser)
            if not holds(parser.state, parser):
                failures += 1
                print(f"  FAIL not read past the prefilter by {path}: {line.strip()!r}")
    label = "all read" if not failures else f"{failures} NOT READ"
    print(f"marker lines reaching their parser ({len(MARKER_CASES)} cases): {label}")
    return failures


if __name__ == "__main__":
    sys.exit(main())
