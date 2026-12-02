"""ORCA output parsing, the report model and the facts it prints: energies,
scans, frequencies, modes, bond orders, status, IRC and NEB paths, and the
summary a person reads."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    HERE,
    check,
    run_script,
)
from support.fixtures import (
    summary_plain,
    CREST_DONE_LOG,
    CREST_KILLED_LOG,
    MODE_FREQS,
    MODE_VECTORS,
    RING_BOAT,
    RING_CHAIR,
    SELECT_ATOMS,
    STABILITY_OUT,
    SYNTHETIC_OUTPUT,
    WATER_XYZ,
    XTB_OPT_LOG,
    _fill_dots,
    _geometry,
    feed_state,
    geometry_fixture,
    parser_for,
    job_cycle,
    report_job,
    state_fields,
    feed_line,
    feed_text,
)
import math
import os
from chemchi.core.job import Job
from chemchi.core.parser import JobState
from chemchi.core.liveness import Liveness
from pathlib import Path
from chemchi.core.report import STEP_ROWS
from array import array
from chemchi.core.status import attention
from chemchi.core.report import build_report
from chemchi.core.status import compute_status
from chemchi.core.orca_input import describe_spin
from chemchi.core.report import geometry_shown
from chemchi.core.orca_input import parse_input
from chemchi.core.report import render_plain
from chemchi.core.report import render_steps_plain
from chemchi.core.report import scan_profile
from chemchi.core.report import steps_rows

class _Job:
    def __init__(self, state):
        self.state = state


MAYER_OUT = """\
CARTESIAN COORDINATES (ANGSTROEM)
---------------------------------
  O      0.000000    0.000000    0.000000
  H      0.960000    0.000000    0.000000
  H     -0.240000    0.930000    0.000000

  Mayer bond orders larger than 0.100000
B(  0-O ,  1-H ) :   0.9963 B(  0-O ,  2-H ) :   0.9961 

"""


def _modes_block(freqs, vectors):
    """A VIBRATIONAL FREQUENCIES block and its NORMAL MODES block as ORCA
    prints them: six mode columns per sub-block, every coordinate repeated."""
    lines = ["VIBRATIONAL FREQUENCIES", "-----------------------", "",
             "Scaling factor for frequencies =  1.000000000  (already applied!)", ""]
    for i, f in enumerate(freqs):
        lines.append(f"{i:5d}:  {f:8.2f} cm**-1" + ("  ***imaginary mode***" if f < 0 else ""))
    lines += ["", "NORMAL MODES", "------------", "",
              "These modes are the Cartesian displacements weighted by the diagonal matrix",
              "M(i,i)=1/sqrt(m[i]) where m[i] is the mass of the displaced atom",
              "Thus, these vectors are normalized but *not* orthogonal", ""]
    n = len(freqs)
    for start in range(0, n, 6):
        cols = list(range(start, min(start + 6, n)))
        lines.append("            " + "".join(f"{c:11d}" for c in cols))
        for coord in range(n):
            lines.append(f"{coord:6d}     " + "".join(f"{vectors[c][coord]:11.6f}" for c in cols))
    lines += ["", ""]
    return "\n".join(lines) + "\n"


def _mode_job(root, stem, atoms=None, *, freqs=None, vectors=None, qm=None,  # noqa: PLR0913
              inp=None, xyz=None, written=None):
    """A parsed Job for the resolver tests: the geometry the log printed
    (`atoms` -- the QM block of a multilayer job), a final Hessian of `freqs`
    and `vectors`, the input `inp` with its coordinates file `xyz` (a name and
    the atoms in it), and the whole-system geometry `written` as `(atoms,
    source)`, standing in for what a refresh would have read from the file the
    job wrote or the input names. No terminal and no refresh, so the file
    geometry is exactly the one given."""
    from chemchi.core.geometry import FileGeometry

    where = Path(root) / stem
    where.mkdir(parents=True)
    if inp is not None:
        (where / f"{stem}.inp").write_text(inp)
    if xyz is not None:
        name, coords = xyz
        (where / name).write_text(
            f"{len(coords)}\n{name}\n"
            + "".join(f"{el} {x:.6f} {y:.6f} {z:.6f}\n" for el, x, y, z in coords))
    state = JobState(path=where, stem=stem)
    if atoms:
        feed_state(state, "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------")
        for el, x, y, z in atoms:
            feed_line(state, f"  {el:<2} {x:16.9f} {y:16.9f} {z:16.9f}")
        feed_line(state, "")
    if freqs:
        feed_state(state, _modes_block(list(freqs), vectors))
        feed_line(state, "")
    if qm is not None:
        state.orca.qm_atom_indices = set(qm)
    job = Job(where, stem, Path("/"), label=stem)
    job.state, job.parsed = state, True
    job.input = parse_input(inp) if inp is not None else None
    if written is not None:
        job.file_geometry = FileGeometry(list(written[0]), written[1])
    return job


def _fill_disc(frame, atom, radius):
    """`(inside, ring)` dots the atom owns, split at its rounded ring radius."""
    cx = int(round(frame.projected[atom][0]))
    cy = int(round(frame.projected[atom][1]))
    inside, ring = [], []
    for k in range(len(frame.owner)):
        if frame.owner[k] != atom:
            continue
        d = math.hypot(k % frame.dots_w - cx, k // frame.dots_w - cy)
        if d < radius - 1:
            inside.append(k)
        elif d <= radius:
            ring.append(k)
    return inside, ring, (cx, cy)


def _cell_dot_indices(frame, cell):
    """The inked dot indices of a cell."""
    row, col = cell // frame.width, cell % frame.width
    return [dy * frame.dots_w + dx
            for dy in range(row * 4, min(row * 4 + 4, frame.dots_h))
            for dx in range(col * 2, min(col * 2 + 2, frame.dots_w))
            if frame.ink[dy * frame.dots_w + dx]]


def _ink_mean(frame, dots):
    """The mean of a cell's inked dots in 8-bit sRGB, rounded to 8 bits."""
    n = len(dots)
    return tuple(int(round(sum(int(round(frame.colour[k][c])) for k in dots) / n))
                 for c in range(3))


def _nearest_tone(mean, tones):
    """The ladder tone nearest `mean`, in 8-bit RGB."""
    return min(tones, key=lambda tone: sum((m - t) ** 2 for m, t in zip(mean, tone)))


def test_a_multilayer_energy_is_the_total():
    print("\na multilayer energy is the total, not the high-level region")
    state = JobState(path=Path("/nonexistent"))
    job_cycle(state, 1)
    _geometry(state, 5)
    feed_state(state, """
FINAL SINGLE POINT ENERGY (L-QM2)     -266.681990679470
FINAL SINGLE POINT ENERGY (S-QM2)      -40.834442837800
FINAL SINGLE POINT ENERGY      -647.909099472771
FINAL SINGLE POINT ENERGY (QM/QM2)     -873.756647314441
""")
    check("the job's energy is the QM/QM2 total",
          state.final_energy == -873.756647314441, f"{state.final_energy}")
    check("and says which it is", state.final_energy_label == "QM/QM2")
    check("the plotted point carries the same", state.points[-1].energy == -873.756647314441)

    plain = JobState(path=Path("/nonexistent"))
    feed_line(plain, "FINAL SINGLE POINT ENERGY      -75.959340")
    check("an ordinary job's unlabelled energy is still read",
          plain.final_energy == -75.959340 and plain.final_energy_label is None)


def test_the_parser_reads_thermochemistry_per_temperature():
    # Two temperatures, as a job with a several-temperature %freq block prints
    # them. The barrier command only ever shows DIFFERENCES between two jobs,
    # so the per-temperature parse -- and that the entropy term is the product
    # ORCA prints (T*S) and not the entropy -- is pinned here; no command's
    # observable would show one job's own G, H, S and ZPE side by side.
    print("\nthe parser reads each temperature's thermochemistry")
    state = JobState(path=Path("/nonexistent"))
    feed_state(state, """
 THERMOCHEMISTRY AT 298.15K
 --------------------------
 Temperature         ...   298.15 K
Zero point energy                ...      0.02310887 Eh      14.50 kcal/mol
 Total Enthalpy                    ...    -75.93457827 Eh
 Final entropy term                ...      0.02052854 Eh     12.88 kcal/mol
 Final Gibbs free energy         ...    -75.95510681 Eh
 G-E(el)                           ...      0.00623168 Eh      3.91 kcal/mol

 THERMOCHEMISTRY AT 313.15K
 --------------------------
 Temperature         ...   313.15 K
Zero point energy                ...      0.02310887 Eh      14.50 kcal/mol
 Total Enthalpy                    ...    -75.93426030 Eh
 Final entropy term                ...      0.02264098 Eh     14.21 kcal/mol
 Final Gibbs free energy         ...    -75.95690128 Eh
 G-E(el)                           ...      0.00623168 Eh      3.91 kcal/mol
""")
    temps = [t.temperature for t in state.thermochemistry.entries]
    check("one entry per temperature", temps == [298.15, 313.15], f"{temps}")
    first = state.thermochemistry.entries[0]
    check("the first temperature's G, H, T*S and ZPE",
          (first.free_energy, first.enthalpy, first.entropy_term, first.zpe)
          == (-75.95510681, -75.93457827, 0.02052854, 0.02310887),
          f"{first}")
    check("the second temperature's G is its own",
          state.thermochemistry.entries[1].free_energy == -75.95690128,
          f"{state.thermochemistry.entries[1]}")
    check("the entropy term is the T*S product ORCA prints, not S",
          first.entropy_term > 0
          and abs(first.enthalpy - first.entropy_term - first.free_energy) < 1e-8,
          f"{first}")


def test_a_scan_is_keyed_by_step_and_cycle():
    print("\na scan is keyed by (step, cycle), not by the cycle ORCA restarts")
    state = JobState(path=Path("/nonexistent"))
    feed_state(state, """
There is 1 parameter to be scanned.
There will be   2 constrained geometry optimizations.
""")
    for step, value, cycles in ((1, 1.40, 2), (2, 1.50, 1)):
        feed_state(state, f"""
         *************************************************************
         *               RELAXED SURFACE SCAN STEP   {step}               *
         *                                                           *
         *                 Bond (130, 128)  :   {value:.8f}           *
         *************************************************************
""")
        for c in range(1, cycles + 1):
            job_cycle(state, c)
            _geometry(state, 3, x=10 * step + c)
            feed_line(state, f"FINAL SINGLE POINT ENERGY     -{100 + step + c / 10:.6f}")

    keys = [p.key for p in state.points]
    check("three distinct geometries, not two", keys == [(1, 1), (1, 2), (2, 1)], f"{keys}")
    check("one profile point per step", sorted(state.scan.points) == [1, 2])
    check("the profile point is the step's LAST geometry",
          state.scan.points[1].key == (1, 2))
    check("the scanned coordinate is read per step",
          state.scan.values == {1: 1.40, 2: 1.50} and state.scan.label == "Bond (130, 128)",
          f"{state.scan.label} {state.scan.values}")
    check("and the total step count", state.scan.total == 2)
    step2 = state.points[-1]
    atoms, shown = geometry_shown(_Job(state), step2)
    check("step 2's cycle 1 draws step 2's geometry, not step 1's",
          shown is step2 and atoms[0][1] == 21.0, f"x0 = {atoms[0][1]}")


def test_a_scan_step_stays_on_the_profile_between_its_cycles():
    print("\na scan step stays on the profile while its next cycle is printing")
    state = JobState(path=Path("/nonexistent"))
    feed_state(state, """
There is 1 parameter to be scanned.
There will be   2 constrained geometry optimizations.
""")
    counts = []
    for step in (1, 2):
        feed_state(state, f"""
         *************************************************************
         *               RELAXED SURFACE SCAN STEP   {step}               *
         *                                                           *
         *                 Bond (130, 128)  :   {1.3 + step / 10:.8f}           *
         *************************************************************
""")
        for cycle in (1, 2, 3):
            job_cycle(state, cycle)
            _geometry(state, 3, x=10 * step + cycle)
            # The coordinate block opens the new cycle's point, which has no
            # energy yet. The chart's profile must keep the step's last point
            # rather than letting the step fall out of it.
            counts.append(len(scan_profile(state)))
            if (step, cycle) == (2, 3):
                check("step 2 is still plotted while its third cycle has no "
                      "energy yet, against its last energized geometry",
                      [p.scan_step for p in scan_profile(state)] == [1, 2]
                      and state.scan.points[2].key == (2, 2),
                      f"{[(p.scan_step, p.key) for p in scan_profile(state)]}")
            feed_line(state, f"FINAL SINGLE POINT ENERGY     -{100 + step + cycle / 10:.6f}")
            counts.append(len(scan_profile(state)))
    check("the number of profile points never falls -- the chart never steps "
          "back while a cycle is being printed", counts == sorted(counts),
          f"{counts}")
    check("each step's profile point is its newest geometry with an energy",
          state.scan.points[1].key == (1, 3) and state.scan.points[2].key == (2, 3),
          f"{state.scan.points[1].key} {state.scan.points[2].key}")


def test_a_missing_geometry_is_labelled_not_borrowed_silently():
    print("\na geometry that was never printed is labelled")
    state = JobState(path=Path("/nonexistent"))
    job_cycle(state, 1)
    _geometry(state, 3)
    feed_line(state, "FINAL SINGLE POINT ENERGY     -100.0")
    job_cycle(state, 2)
    feed_line(state, "FINAL SINGLE POINT ENERGY     -100.1")
    first, second = state.points
    atoms, shown = geometry_shown(_Job(state), second)
    check("the point exists, with its energy", second.energy == -100.1 and not second.atoms)
    check("the pane is handed the geometry it really draws", shown is first and atoms is first.atoms)


def test_every_imaginary_frequency_is_kept():
    print("\nevery imaginary frequency is kept, with its value")
    state = JobState(path=Path("/nonexistent"))
    feed_state(state, """
VIBRATIONAL FREQUENCIES
-----------------------

Scaling factor for frequencies =  1.000000000  (already applied!)

     0:       0.00 cm**-1
     6:    -229.18 cm**-1  ***imaginary mode***
     7:     -10.30 cm**-1  ***imaginary mode***
     8:       8.88 cm**-1

------------
""")
    check("both modes, the small one included", state.imaginary_freqs == [-229.18, -10.30],
          f"{state.imaginary_freqs}")
    check("and the count agrees", state.n_imaginary == 2)
    check("every mode is kept too, zero and real ones included, in ORCA's order",
          state.frequencies == [0.0, -229.18, -10.30, 8.88], f"{state.frequencies}")


def test_a_numerical_hessian_reports_its_progress():
    print("\na numerical Hessian reports how many displaced gradients it has started")
    state = JobState(path=Path("/nonexistent"))
    feed_line(state, "                           ORCA NUMERICAL FREQUENCIES")
    check("the banner starts it at 0 with no total yet",
          state.orca.hessian_done == 0 and state.orca.hessian_total is None,
          f"{state.orca.hessian_done} {state.orca.hessian_total}")
    feed_line(state, "\t<< Calculating gradient on displaced geometry   3 (of 5) >>")
    check("the first displacement sets the total from its own (of N)",
          state.orca.hessian_done == 1 and state.orca.hessian_total == 5,
          f"{state.orca.hessian_done} {state.orca.hessian_total}")
    feed_line(state, "\t<< Calculating gradient on displaced geometry   1 (of 5) >>")
    check("a second distinct one advances the count", state.orca.hessian_done == 2,
          f"{state.orca.hessian_done}")
    feed_line(state, "\t<< Calculating gradient on displaced geometry   2 (of 5) >>")
    check("and a third", state.orca.hessian_done == 3, f"{state.orca.hessian_done}")
    feed_line(state, "\t<< Calculating gradient on displaced geometry   3 (of 5) >>")
    check("a repeated displacement is counted once", state.orca.hessian_done == 3,
          f"{state.orca.hessian_done}")
    feed_line(state, "VIBRATIONAL FREQUENCIES")
    check("the result block clears the progress",
          state.orca.hessian_done is None and state.orca.hessian_total is None,
          f"{state.orca.hessian_done} {state.orca.hessian_total}")
    feed_line(state, "                           ORCA NUMERICAL FREQUENCIES")
    feed_line(state, "\t<< Calculating gradient on displaced geometry   7 (of 9) >>")
    check("a second Hessian starts over with its own total",
          state.orca.hessian_done == 1 and state.orca.hessian_total == 9,
          f"{state.orca.hessian_done} {state.orca.hessian_total}")


def test_an_incomplete_numerical_hessian_is_flagged():
    print("\nan interrupted numerical Hessian is flagged as incomplete")
    state = JobState(path=Path("/nonexistent"), stem="job")
    feed_state(state, """
ORCA NUMERICAL FREQUENCIES
\t<< Calculating gradient on displaced geometry 1 (of 6) >>
\t<< Calculating gradient on displaced geometry 2 (of 6) >>
WARNING: It seems that the Numerical calculation ISN'T COMPLETE!
""")
    report = build_report(report_job(
        state, "! B97-3c NumFreq\n* xyz 0 1\nH 0 0 0\n*\n", Liveness(False, "process")))
    check("the parser records ORCA's incomplete warning",
          state.orca.numerical_incomplete is True)
    check("the report carries it", report.to_dict()["hessian_incomplete"] is True)
    check("and it is an attention flag",
          "hessian_incomplete" in {f["code"] for f in report.to_dict()["attention"]})
    check("with freq_missing silent: the more specific flag speaks",
          "freq_missing" not in {f["code"] for f in report.to_dict()["attention"]})


def test_the_steps_pane_shows_the_latest_cycle():
    print("\nthe geometry-steps pane shows the latest cycle")
    state = JobState(path=Path("/nonexistent"))
    for c in range(1, 11):
        job_cycle(state, c)
        feed_state(state, f"""
          Energy change      -0.0000038757            0.0000050000      NO
          RMS gradient        {0.01 / c:.10f}            0.0001000000      NO
          MAX gradient        0.0025000000            0.0003000000      NO
          RMS step            0.0020825435            0.0020000000      NO
          MAX step            0.0192646101            0.0040000000      YES
""")
    lines = render_steps_plain(steps_rows(state)).split("\n")
    check("one row per cycle, header and tolerances above",
          len(lines) == STEP_ROWS + 2, f"{len(lines)} lines")
    check("and the last row is the newest cycle", lines[-1].lstrip().startswith("10 "),
          lines[-1])


def test_the_input_names_charge_and_multiplicity():
    print("\nthe input names charge and multiplicity, in each syntax")
    job = parse_input("""
# a comment with * xyz 9 9 in it
! B3LYP def2-SVP OptTS Freq PAL8
* xyz -1 2
H 0 0 0
*
""")
    check("the * xyz line", (job.charge, job.mult) == (-1, 2), f"{job.charge} {job.mult}")
    check("run types split from the method",
          job.run_types == ["OptTS", "Freq"] and job.method == "B3LYP def2-SVP",
          f"{job.run_types} / {job.method}")
    check("PAL8 is the processor count", job.nprocs == 8)

    job = parse_input("! r2SCAN-3c Opt\n*xyzfile 0 3 geom.xyz\n")
    check("*xyzfile with no space", (job.charge, job.mult) == (0, 3))

    job = parse_input("! HF\n%coords\n  CTyp xyz\n  Charge 1\n  Mult 2\n  coords\n  end\nend\n")
    check("the %coords block", (job.charge, job.mult) == (1, 2))

    job = parse_input("""
! QM/XTB r2SCAN-3c Opt
%qmmm
  QMAtoms {0:5} end
  Charge_Total -1
  Mult_Total 1
end
%geom
  Scan
    B 0 1 = 1.0, 2.0, 5
  end
end
* xyz 0 1
*
""")
    check("a multilayer job carries the whole system's charge and multiplicity too",
          job.multilayer and job.layers == {"total": (-1, 1)} and (job.charge, job.mult) == (0, 1),
          f"{job.layers}")
    check("and a %geom Scan is a run type", "Scan" in job.run_types)
    check("the spin is named", describe_spin(-1, 2) == "charge -1 · doublet")


def test_the_basis_is_the_one_orca_reports():
    print("\nthe basis is the orbital basis ORCA reports, a composite method's included")
    state = JobState(path=Path("/nonexistent"))
    feed_state(state, """
----- Orbital basis set information -----
Your calculation utilizes the basis: def2-mTZVP
   Stefan Grimme, ...

----- AuxJ basis set information -----
Your calculation utilizes the auxiliary basis: def2-mTZVP/J
""")
    check("the orbital basis, and not the RI auxiliary one",
          state.orca.basis == "def2-mTZVP", f"{state.orca.basis}")

    job = report_job(state, "! B97-3c Opt\n* xyz 0 1\n*\n", Liveness(True, "process"))
    text = render_plain(build_report(job))
    check("and the summary names it alone",
          "basis  def2-mTZVP\n" in text and "/J" not in text, text)


def test_the_fast_path_reads_what_the_line_path_reads():
    print("\nfeed_text and chunked reads leave the state feed_line would")
    import tempfile
    from chemchi.core.parser import read_appended

    reference = JobState(path=Path("/nonexistent"))
    for line in SYNTHETIC_OUTPUT.split("\n")[:-1]:
        feed_line(reference, line)
    expected = state_fields(reference)
    check("the reference parse read what it should",
          reference.orca.basis == "def2-SVP" and reference.orca.qm_atom_indices == {0, 1, 2}
          and reference.final_energy == -80.0 and reference.imaginary_freqs == [-229.18]
          and len(reference.convergence_history) == 1 and len(reference.scf_iterations) == 2
          and reference.scan.values == {1: 1.0} and reference.normal_completion,
          f"{reference.orca.basis} {reference.orca.qm_atom_indices} {reference.final_energy} "
          f"{reference.imaginary_freqs} {len(reference.scf_iterations)}")

    whole = JobState(path=Path("/nonexistent"))
    feed_text(whole, SYNTHETIC_OUTPUT)
    differ = [k for k, v in state_fields(whole).items() if v != expected[k]]
    check("one feed_text of the whole output", not differ, f"{differ}")

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "job.out"
        out.write_text(SYNTHETIC_OUTPUT)
        for chunk in (1, 7, 64, 1 << 20):
            state = JobState(path=Path("/nonexistent"))
            read_appended(parser_for(state), out, chunk_bytes=chunk)
            got = state_fields(state)
            differ = [k for k, v in got.items() if k != "offset" and v != expected[k]]
            check(f"read in {chunk}-byte chunks", not differ and state.offset == out.stat().st_size,
                  f"{differ}")


def test_mayer_bond_orders_are_read():
    print("\nORCA's Mayer bond orders and link-atom count are read")
    line_state = JobState(path=Path("/nonexistent"))
    for line in MAYER_OUT.split("\n")[:-1]:
        feed_line(line_state, line)
    text_state = JobState(path=Path("/nonexistent"))
    feed_text(text_state, MAYER_OUT)
    for path, state in (("feed_line", line_state), ("feed_text", text_state)):
        check(f"{path} keeps the two pairs ORCA printed",
              state.points[-1].bond_orders == {(0, 1): 0.9963, (0, 2): 0.9961},
              f"{state.points[-1].bond_orders}")
        check(f"{path} closes the block at its blank line",
              parser_for(state)._in_mayer_block is False)

    rows = JobState(path=Path("/nonexistent"))
    feed_text(rows, 
        "  Mayer bond orders larger than 0.100000\n"
        "B(  0-O ,  1-H ) :   0.9963 B(  2-C ,  8-C ) :   0.8311 \n"
        "B(  5-C , 13-O ) :   0.2359 \n"
        "\n"
    )
    check("a second row's pair joins the first row's two",
          rows.points[-1].bond_orders == {(0, 1): 0.9963, (2, 8): 0.8311, (5, 13): 0.2359},
          f"{rows.points[-1].bond_orders}")

    link = JobState(path=Path("/nonexistent"))
    feed_line(link, "Number of link atoms                   ... 2")
    check("the link-atom count is read", link.orca.link_atoms == 2, f"{link.orca.link_atoms}")


def test_bond_orders_map_and_classify():
    print("\nbond orders map to the shown geometry and name the disagreements")
    import tempfile

    from chemchi.core.bondorders import (
        BondOrders, disagreements, for_point, order, read_wbo,
    )
    from chemchi.core.geometry import FileGeometry, bonds
    from chemchi.core.parser import GeometryPoint

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)

        wbo = d / "xtb_slurm.wbo"
        wbo.write_text("           2           1  0.96244885145753034     \n"
                       "           3           1  0.95\n")
        check("an xtb wbo maps 1-based pairs to 0-based with i < j",
              read_wbo(wbo, 3) == {(0, 1): 0.96244885145753034, (0, 2): 0.95},
              f"{read_wbo(wbo, 3)}")
        check("an index outside the geometry refuses the whole file",
              read_wbo(wbo, 2) is None, f"{read_wbo(wbo, 2)}")
        check("a missing file has no orders", read_wbo(d / "absent.wbo", 3) is None)
        bad = d / "bad.wbo"
        bad.write_text("1 2 not-a-number\n")
        check("a line that does not parse refuses the whole file",
              read_wbo(bad, 3) is None, f"{read_wbo(bad, 3)}")

        (d / "job.inp").write_text("! B97-3c\n* xyz 0 1\nH 0 0 0\n*\n")
        job = Job(d, "job", d.parent)
        atoms = [("C", float(k), 0.0, 0.0) for k in range(5)]
        point = GeometryPoint(None, 1, atoms=atoms,
                              bond_orders={(0, 1): 1.2, (0, 2): 0.9})
        job.state.orca.qm_atom_indices = {1, 3}
        job.state.orca.link_atoms = 1
        bo = for_point(job, point)
        check("a whole-system point maps the printed QM numbers through sorted(qm)",
              bo is not None and bo.source == "Mayer" and bo.orders == {(1, 3): 1.2}
              and bo.covered == frozenset({1, 3}),
              f"{bo.source} {bo.orders} {bo.covered}")
        check("order() answers for a covered pair and refuses an uncovered one",
              order(bo, 1, 3) == 1.2 and order(bo, 0, 1) is None,
              f"{order(bo, 1, 3)} {order(bo, 0, 1)}")

        subsystem = GeometryPoint(
            None, 1, atoms=[("C", float(k), 0.0, 0.0) for k in range(3)],
            bond_orders={(0, 1): 1.2, (0, 2): 0.9})
        sub_bo = for_point(job, subsystem)
        check("the subsystem point keeps the printed numbers and covers it whole",
              sub_bo.orders == {(0, 1): 1.2, (0, 2): 0.9}
              and sub_bo.covered == frozenset({0, 1, 2}),
              f"{sub_bo.orders} {sub_bo.covered}")

        job.state.orca.qm_atom_indices = None
        plain = for_point(job, point)
        check("a job with no QM layer keeps the raw orders and covers every atom",
              plain.orders == {(0, 1): 1.2, (0, 2): 0.9}
              and plain.covered == frozenset(range(5)),
              f"{plain.orders} {plain.covered}")

        xtb = Job(d, "xtb_slurm", d.parent, program="xtb")
        xtb.file_geometry = FileGeometry([("O", 0.0, 0.0, 0.0),
                                          ("H", 0.96, 0.0, 0.0),
                                          ("H", -0.24, 0.93, 0.0)], "xtbopt.xyz")
        xtb.state.result_geometry_file = "xtbopt.xyz"
        xtb.state.xtb.namespace = "xtb_slurm"
        xtb_bo = for_point(xtb, xtb.file_geometry)
        check("an xtb run's own result geometry reads its namespace's wbo",
              xtb_bo is not None and xtb_bo.source == "Wiberg"
              and xtb_bo.orders == {(0, 1): 0.96244885145753034, (0, 2): 0.95}
              and xtb_bo.covered == frozenset({0, 1, 2}),
              f"{xtb_bo.source} {xtb_bo.orders} {xtb_bo.covered}")
        check("a point with no printed block has no orders",
              for_point(job, GeometryPoint(None, 1, atoms=atoms)) is None)

    both = BondOrders("Mayer", {(0, 1): 0.9, (3, 4): 0.3, (1, 7): 0.25},
                      frozenset(range(10)))
    found = disagreements(SELECT_ATOMS, bonds(SELECT_ATOMS), both)
    rows = {(i, j): (distance, value, kind) for i, j, distance, value, kind in found}
    check("a distance bond at or above WEAK_BELOW is not named",
          (0, 1) not in rows, f"{rows.get((0, 1))}")
    check("a distance bond the block omits is weak at 0.0",
          rows.get((0, 2), (None, None, None))[1:] == (0.0, "weak"),
          f"{rows.get((0, 2))}")
    check("a distance bond below WEAK_BELOW is weak with its printed order",
          rows.get((3, 4), (None, None, None))[1:] == (0.3, "weak"),
          f"{rows.get((3, 4))}")
    partial = [row for row in found if row[4] == "partial"]
    check("an unbonded pair at PARTIAL_FROM is partial at its distance",
          len(partial) == 1 and partial[0][:2] == (1, 7)
          and abs(partial[0][2] - 3.5) < 1e-9 and partial[0][3:] == (0.25, "partial"),
          f"{partial}")
    check("the rows are sorted by (i, j)",
          [(i, j) for i, j, *_ in found] == sorted((i, j) for i, j, *_ in found),
          f"{[(i, j) for i, j, *_ in found]}")


def test_xtb_bond_orders_follow_the_namespace():
    print("\nan xtb run's wbo is named by its command line, not the job's stem")
    import tempfile

    from chemchi.core.bondorders import for_point

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "slurm-7.out").write_text(XTB_OPT_LOG)
        (d / "xtbopt.xyz").write_text(WATER_XYZ)
        (d / "wbo").write_text("           2           1  0.9\n")
        job = Job(d, "slurm-7", d.parent, program="xtb", log="slurm-7.out")
        job.refresh(Liveness(False, "process"))
        bo = for_point(job, job.file_geometry)
        check("a run whose command line named no namespace reads the plain wbo",
              bo is not None and bo.source == "Wiberg"
              and bo.orders == {(0, 1): 0.9} and bo.covered == frozenset({0, 1, 2}),
              f"{bo and (bo.source, bo.orders, bo.covered)}")

        job.state.xtb.namespace = "fast"
        (d / "fast.wbo").write_text("           3           1  0.7\n")
        fast = for_point(job, job.file_geometry)
        check("a run with a namespace reads <namespace>.wbo",
              fast is not None and fast.orders == {(0, 2): 0.7},
              f"{fast and fast.orders}")

        (d / "fast.wbo").unlink()
        check("a namespaced run does not fall back to the plain wbo",
              for_point(job, job.file_geometry) is None)


def test_normal_modes_are_parsed():
    print("\nan imaginary mode's printed displacement vector is read from NORMAL MODES")
    state = JobState(path=Path("/nonexistent"))
    feed_text(state, """\
VIBRATIONAL FREQUENCIES
-----------------------

Scaling factor for frequencies =  1.000000000  (already applied!)

    0:   -100.00 cm**-1  ***imaginary mode***
    1:     10.00 cm**-1
    2:     20.00 cm**-1
    3:     30.00 cm**-1
    4:     40.00 cm**-1
    5:     50.00 cm**-1

NORMAL MODES
------------

These modes are the Cartesian displacements weighted by the diagonal matrix
M(i,i)=1/sqrt(m[i]) where m[i] is the mass of the displaced atom
Thus, these vectors are normalized but *not* orthogonal

                  0          1          2          3          4          5
      0       0.100000   0.000000   0.000000   0.000000   0.000000   0.000000
      1       0.200000   0.000000   0.000000   0.000000   0.000000   0.000000
      2      -0.300000   0.000000   0.000000   0.000000   0.000000   0.000000
      3       0.400000   0.000000   0.000000   0.000000   0.000000   0.000000
      4      -0.500000   0.000000   0.000000   0.000000   0.000000   0.000000
      5       0.600000   0.000000   0.000000   0.000000   0.000000   0.000000

""")
    check("one imaginary mode is stored",
          state.modes is not None and len(state.modes) == 1, f"{state.modes}")
    check("with ORCA's own mode number and its signed frequency",
          state.modes is not None and state.modes[0].index == 0 and state.modes[0].cm1 == -100.0,
          f"{state.modes}")
    check("and the 3N printed values, coordinate-major",
          state.modes is not None
          and state.modes[0].vector == [0.1, 0.2, -0.3, 0.4, -0.5, 0.6],
          f"{state.modes[0].vector if state.modes else None}")


def test_normal_modes_keep_only_imaginary():
    print("\nonly the imaginary modes' columns of a NORMAL MODES block are kept")
    state = JobState(path=Path("/nonexistent"))
    feed_text(state, """\
VIBRATIONAL FREQUENCIES
-----------------------

Scaling factor for frequencies =  1.000000000  (already applied!)

    0:   -100.00 cm**-1  ***imaginary mode***
    1:    -50.00 cm**-1  ***imaginary mode***
    2:     20.00 cm**-1
    3:     30.00 cm**-1
    4:     40.00 cm**-1
    5:     50.00 cm**-1

NORMAL MODES
------------

These modes are the Cartesian displacements weighted by the diagonal matrix
M(i,i)=1/sqrt(m[i]) where m[i] is the mass of the displaced atom
Thus, these vectors are normalized but *not* orthogonal

                  0          1          2          3          4          5
      0       0.100000   0.000000   0.000000   0.000000   0.000000   0.000000
      1       0.200000   0.000000   0.000000   0.000000   0.000000   0.000000
      2      -0.300000   0.000000   0.000000   0.000000   0.000000   0.000000
      3       0.400000   0.000000   0.000000   0.000000   0.000000   0.000000
      4      -0.500000   0.000000   0.000000   0.000000   0.000000   0.000000
      5       0.600000   0.000000   0.000000   0.000000   0.000000   0.000000

""")
    check("both imaginary modes, and neither real one",
          state.modes is not None and [m.index for m in state.modes] == [0, 1], f"{state.modes}")


def test_normal_modes_take_the_last_block():
    print("\na later Hessian's NORMAL MODES block replaces the earlier one's")
    state = JobState(path=Path("/nonexistent"))
    feed_text(state, """\
VIBRATIONAL FREQUENCIES
-----------------------

Scaling factor for frequencies =  1.000000000  (already applied!)

    0:   -100.00 cm**-1  ***imaginary mode***
    1:     10.00 cm**-1
    2:     20.00 cm**-1
    3:     30.00 cm**-1
    4:     40.00 cm**-1
    5:     50.00 cm**-1

NORMAL MODES
------------

These modes are the Cartesian displacements weighted by the diagonal matrix
M(i,i)=1/sqrt(m[i]) where m[i] is the mass of the displaced atom
Thus, these vectors are normalized but *not* orthogonal

                  0          1          2          3          4          5
      0       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000
      1       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000
      2       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000
      3       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000
      4       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000
      5       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000

VIBRATIONAL FREQUENCIES
-----------------------

Scaling factor for frequencies =  1.000000000  (already applied!)

    0:     10.00 cm**-1
    1:     20.00 cm**-1
    2:   -200.00 cm**-1  ***imaginary mode***
    3:     30.00 cm**-1
    4:     40.00 cm**-1
    5:     50.00 cm**-1

NORMAL MODES
------------

These modes are the Cartesian displacements weighted by the diagonal matrix
M(i,i)=1/sqrt(m[i]) where m[i] is the mass of the displaced atom
Thus, these vectors are normalized but *not* orthogonal

                  0          1          2          3          4          5
      0       0.000000   0.000000   0.100000   0.000000   0.000000   0.000000
      1       0.000000   0.000000   0.200000   0.000000   0.000000   0.000000
      2       0.000000   0.000000   0.300000   0.000000   0.000000   0.000000
      3       0.000000   0.000000   0.400000   0.000000   0.000000   0.000000
      4       0.000000   0.000000   0.500000   0.000000   0.000000   0.000000
      5       0.000000   0.000000   0.600000   0.000000   0.000000   0.000000

""")
    check("only the second Hessian's mode 2 survives",
          state.modes is not None and state.modes[0].index == 2 and state.modes[0].cm1 == -200.0,
          f"{state.modes}")


def test_every_mode_of_a_final_block_is_kept():
    print("\nevery non-zero mode of a final Hessian is kept, packed")
    state = JobState(path=Path("/nonexistent"))
    feed_state(state, _modes_block(MODE_FREQS, MODE_VECTORS))
    feed_line(state, "")  # `feed_state` strips the fixture's trailing blank line
    check("every non-zero mode of the final block, by ORCA's index",
          state.normal_modes is not None
          and [m.index for m in state.normal_modes] == [3, 4, 5, 6, 7, 8],
          f"{state.normal_modes}")
    check("mode 5's printed vector, in a packed array",
          state.normal_modes is not None
          and state.normal_modes[2].vector
          == array("d", [0.0, 0.0, 0.4, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0])
          and state.normal_modes[2].vector.typecode == "d")
    check("while the imaginary mode stays a list in `modes`",
          state.modes is not None and [m.index for m in state.modes] == [3]
          and isinstance(state.modes[0].vector, list))

    interim = JobState(path=Path("/nonexistent"))
    feed_state(interim, "         *                GEOMETRY OPTIMIZATION CYCLE   3            *")
    feed_state(interim, _modes_block(MODE_FREQS, MODE_VECTORS))
    feed_line(interim, "")
    check("an intermediate Hessian's block keeps only the imaginary modes",
          interim.freqs_final is False and interim.normal_modes is None
          and interim.modes is not None and [m.index for m in interim.modes] == [3])

    second = dict(MODE_VECTORS)
    second[4] = [0.0, 0.0, 0.0, 0.0, 0.7, 0.0, 0.0, 0.0, 0.0]
    replaced = JobState(path=Path("/nonexistent"))
    feed_state(replaced, _modes_block(MODE_FREQS, MODE_VECTORS))
    feed_state(replaced, _modes_block(MODE_FREQS, second))
    feed_line(replaced, "")
    check("a later final block replaces the earlier one's modes",
          replaced.normal_modes is not None and replaced.normal_modes[1].vector[4] == 0.7)

    whole = JobState(path=Path("/nonexistent"))
    feed_text(whole, _modes_block(MODE_FREQS, MODE_VECTORS))
    check("feed_text keeps the same modes as feeding the lines",
          whole.normal_modes is not None and state.normal_modes is not None
          and [m.index for m in whole.normal_modes] == [m.index for m in state.normal_modes]
          and all(a.vector == b.vector for a, b in zip(whole.normal_modes, state.normal_modes)))

    lines = _modes_block(MODE_FREQS, MODE_VECTORS).split("\n")
    after = lines.index("NORMAL MODES")
    row4 = next(i for i, ln in enumerate(lines) if i > after and ln[:6].strip() == "4")
    partial = JobState(path=Path("/nonexistent"))
    feed_state(partial, "\n".join(lines[: row4 + 1]))
    feed_line(partial, "")
    check("a block cut off mid-print stores no modes",
          partial.normal_modes is None)


def test_modes_are_found_and_described():
    print("\nany mode of a final Hessian is found by ORCA's number and its atoms ranked")
    from chemchi.core import vibrations

    atoms3 = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    rnd = lambda rows: [(a, e, round(r, 4)) for a, e, r in rows]

    state = JobState(path=Path("/nonexistent"))
    feed_state(state, _modes_block(MODE_FREQS, MODE_VECTORS))
    feed_line(state, "")  # `feed_state` strips the fixture's trailing blank line

    check("real_modes lists the final Hessian's real modes lowest frequency first",
          [m.index for m in vibrations.real_modes(state)] == [5, 4, 7, 6, 8],
          f"{[m.index for m in vibrations.real_modes(state)]}")
    found = [vibrations.find_mode(state, i) for i in (3, 5)]
    check("find_mode returns ORCA's own mode, imaginary or real, and None otherwise",
          all(m is not None for m in found)
          and found[0].cm1 == -150.0 and found[1].cm1 == 50.0
          and vibrations.find_mode(state, 0) is None
          and vibrations.find_mode(state, 99) is None,
          f"{found}")
    check("participation ranks the imaginary mode's atoms largest first",
          rnd(vibrations.participation(atoms3, None, vibrations.find_mode(state, 3)))
          == [(2, "H", 1.0), (1, "H", 0.6667), (0, "O", 0.3333)])
    check("an atom the mode leaves still is dropped, not ranked last",
          rnd(vibrations.participation(atoms3, None, vibrations.find_mode(state, 5)))
          == [(0, "O", 1.0), (1, "H", 0.75)])
    check("equal displacements tie by atom index",
          rnd(vibrations.participation(atoms3, None, vibrations.find_mode(state, 8)))
          == [(0, "O", 1.0), (1, "H", 1.0), (2, "H", 1.0)])
    check("top keeps only the largest atom",
          rnd(vibrations.participation(atoms3, None, vibrations.find_mode(state, 3), top=1))
          == [(2, "H", 1.0)])
    check("available_text starts with the imaginary list, then the real range",
          vibrations.available_text(state) == "available: [3] imaginary; real: 5 modes, 4-8",
          f"{vibrations.available_text(state)!r}")

    interim = JobState(path=Path("/nonexistent"))
    feed_state(interim, "         *                GEOMETRY OPTIMIZATION CYCLE   3            *")
    feed_state(interim, _modes_block(MODE_FREQS, MODE_VECTORS))
    feed_line(interim, "")
    check("an intermediate Hessian offers no real mode",
          vibrations.real_modes(interim) == []
          and vibrations.find_mode(interim, 5) is None)


def test_measurements_follow_the_iupac_convention():
    print("\nmeasure: distances, angles and dihedrals by ORCA's 0-based atom numbers")
    from chemchi.core.geometry import describe_measurement, measure, parse_atom_list

    check("two atoms give their distance in angstroms",
          measure([("H", 0.0, 0.0, 0.0), ("H", 3.0, 4.0, 0.0)], (0, 1)) == ("distance", 5.0))

    kind, value = measure([("H", 1.0, 0.0, 0.0), ("H", 0.0, 0.0, 0.0), ("H", 0.0, 1.0, 0.0)], (0, 1, 2))
    check("three atoms give the angle at the middle one",
          kind == "angle" and round(value, 4) == 90.0, f"{kind} {value}")

    a, b, c = ("H", 1.0, 0.0, 0.0), ("H", 0.0, 0.0, 0.0), ("H", 0.0, 0.0, 1.0)
    check("a dihedral of 60 degrees stays positive",
          round(measure([a, b, c, ("H", 0.5, 0.8660254037844386, 1.0)], (0, 1, 2, 3))[1], 4) == 60.0)
    check("its eclipsed mirror is -120 degrees",
          round(measure([a, b, c, ("H", -0.5, -0.8660254037844386, 1.0)], (0, 1, 2, 3))[1], 4) == -120.0)
    check("measuring the same four atoms backwards leaves the sign",
          round(measure([a, b, c, ("H", 0.5, 0.8660254037844386, 1.0)], (3, 2, 1, 0))[1], 4) == 60.0)

    w = [("O", 0.2, 0.0, 0.0), ("H", 1.16, 0.0, 0.0), ("H", -0.04, 0.93, 0.0)]

    def refusal(indices):
        try:
            measure(w, indices)
        except ValueError as exc:
            return str(exc)
        return "<no error>"

    check("a count outside 2-4, an absent atom and a repeat are refused",
          refusal([0]) == "measure takes 2 to 4 atoms, got 1"
          and refusal([0, 5]) == "atom 5 is out of range: the geometry has 3 atoms (0-2)"
          and refusal([0, 0]) == "an atom is named twice"
          and refusal([0, 1, 2, 0, 1]) == "measure takes 2 to 4 atoms, got 5")

    check("a description names one atom by element, 2-4 by measurement",
          describe_measurement(w, [1, 0, 2]) == "angle 1-0-2: 104.5°"
          and describe_measurement(w, [0, 1]) == "distance 0-1: 0.960 Å"
          and describe_measurement(w, [2]) == "atom 2 H"
          and describe_measurement(w, [0, 9]) == "")

    def parse(text, n=None):
        try:
            return parse_atom_list(text, n)
        except ValueError as exc:
            return str(exc)

    check("an atom list is split on spaces and commas and bounded to four",
          parse("129, 55", 200) == (129, 55)
          and parse("  ", 3) == ()
          and parse("1 2 3 4 5", 200) == "at most 4 atoms: 2 measure a distance, 3 an angle, 4 a dihedral"
          and parse("a", 3) == "not an atom number: 'a'"
          and parse("1 1", 3) == "an atom is named twice"
          and parse("7", 3) == "atom 7 is out of range: the geometry has 3 atoms (0-2)")


def test_mode_offsets_fill_the_whole_structure():
    print("\na whole-structure mode moves its largest atom by MODE_AMPLITUDE_ANGSTROM")
    import math
    from chemchi.core import vibrations
    from chemchi.core.parser import NormalMode

    mode = NormalMode(index=0, cm1=-100.0, vector=[0.0, 0.0, 0.0, 3.0, 4.0, 0.0])
    atoms = [("H", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0)]
    offs = vibrations.offsets(atoms, None, mode)
    check("a mode over two atoms maps directly onto the two displayed atoms",
          offs is not None)
    length = math.sqrt(sum(c * c for c in offs[1])) if offs else 0.0
    check("the 3-4-0 atom travels MODE_AMPLITUDE_ANGSTROM",
          abs(length - vibrations.MODE_AMPLITUDE_ANGSTROM) < 1e-12, f"{length}")
    check("and the atom the mode does not move stays at zero",
          offs is not None and offs[0] == (0.0, 0.0, 0.0),
          f"{offs[0] if offs else None}")


def test_mode_offsets_map_onto_the_qm_subset():
    print("\na QM-layer mode lands on the displayed QM atoms, not the environment")
    import math
    from chemchi.core import vibrations
    from chemchi.core.parser import NormalMode

    atoms = [("H", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0),
             ("H", 2.0, 0.0, 0.0), ("H", 3.0, 0.0, 0.0)]
    mode = NormalMode(index=0, cm1=-100.0, vector=[3.0, 4.0, 0.0, 0.0, 0.0, 2.5])
    offs = vibrations.offsets(atoms, {1, 3}, mode)
    check("a two-atom mode maps through the two QM atoms of four",
          offs is not None)
    first = math.sqrt(sum(c * c for c in offs[1])) if offs else 0.0
    second = math.sqrt(sum(c * c for c in offs[3])) if offs else 0.0
    check("atom 1 carries the largest row at the amplitude and atom 3 the smaller one",
          abs(first - vibrations.MODE_AMPLITUDE_ANGSTROM) < 1e-12
          and 0.0 < second < vibrations.MODE_AMPLITUDE_ANGSTROM,
          f"{first} {second}")
    check("and the two environment atoms are unmoved",
          offs is not None and offs[0] == (0.0, 0.0, 0.0) and offs[2] == (0.0, 0.0, 0.0),
          f"{offs}")


def test_mode_offsets_refuse_a_mismatched_mode():
    print("\na mode matching neither the structure nor its QM subset is refused")
    from chemchi.core import vibrations
    from chemchi.core.parser import NormalMode

    mode = NormalMode(index=0, cm1=-100.0, vector=[1.0, 0.0, 0.0, 0.0, 1.0, 0.0])
    atoms = [("H", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0), ("H", 2.0, 0.0, 0.0)]
    check("three displayed atoms, no QM set, a two-atom mode: None",
          vibrations.offsets(atoms, None, mode) is None)


def test_the_sine_phase_displaces_atoms():
    print("\nthe sine phase starts at zero and displaces the atoms by the offsets")
    from chemchi.core import vibrations

    atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.5, 0.0, 0.0)]
    offs = [(0.0, 0.0, 0.0), (0.25, -0.5, 0.0)]
    check("sin at t=0 is zero", vibrations.phase_sine(0.0) == 0.0)
    check("at sine 1 the atoms land on atoms + offsets",
          vibrations.displaced(atoms, offs, 1.0)
          == [("O", 0.0, 0.0, 0.0), ("H", 0.75, -0.5, 0.0)],
          f"{vibrations.displaced(atoms, offs, 1.0)}")


def test_the_mode_geometry_falls_back_to_an_alternate():
    print("\na mode that misses the pane's geometry is drawn on the alternate")
    from chemchi.core import vibrations
    from chemchi.core.parser import NormalMode

    pane = [("H", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0)]
    alternate = [("H", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0),
                 ("H", 2.0, 0.0, 0.0), ("H", 3.0, 0.0, 0.0)]
    mode4 = NormalMode(index=0, cm1=-100.0, vector=[3.0, 4.0, 0.0, 0.0, 0.0, 2.5,
                                                     0.0, 0.0, 0.0, 0.0, 0.0, 1.0])
    mode2 = NormalMode(index=0, cm1=-100.0, vector=[3.0, 4.0, 0.0, 0.0, 0.0, 2.5])
    check("a four-atom mode takes the four-atom alternate over the two-atom pane",
          vibrations.mode_geometry([pane, alternate], None, mode4) == (alternate, None),
          f"{vibrations.mode_geometry([pane, alternate], None, mode4)}")
    check("with only the pane it is refused",
          vibrations.mode_geometry([pane], None, mode4) is None)
    check("and a two-atom mode still takes the pane",
          vibrations.mode_geometry([pane, alternate], None, mode2) == (pane, None),
          f"{vibrations.mode_geometry([pane, alternate], None, mode2)}")


def test_the_qm_map_needs_indices_that_fit():
    print("\nQM indices that run past the drawn structure do not map onto it")
    from chemchi.core import vibrations
    from chemchi.core.parser import NormalMode

    pane = [("H", float(i), 0.0, 0.0) for i in range(19)]
    alternate = [("H", float(i), 0.0, 0.0) for i in range(137)]
    mode = NormalMode(index=6, cm1=-379.28, vector=[0.01] * 51)
    qm = {61, 64, 120, 121, 122, 124, 125, 126, 128, 129, 130, 131, 132, 133, 134, 135, 136}
    check("a 17-index QM map running to 136 does not fit a 19-atom pane",
          vibrations.target_indices(19, 17, qm) is None,
          f"{vibrations.target_indices(19, 17, qm)}")
    check("so the mode is drawn on the 137-atom alternate instead",
          vibrations.mode_geometry([pane, alternate], qm, mode) == (alternate, qm),
          f"{vibrations.mode_geometry([pane, alternate], qm, mode)}")


def test_resolve_mode_names_the_structure_a_mode_is_drawn_on():
    print("\nresolve_mode returns the structure a mode is drawn on, or the refusal")
    import tempfile
    from chemchi.core import vibrations

    def hessian(n_modes, n_atoms, moving):
        """`(freqs, vectors)`: `n_modes` all-real frequencies -- one per mode,
        ORCA's own numbering -- of which `moving` carries a displacement
        pattern for `n_atoms`, the rest print nothing."""
        freqs = [float(i + 1) for i in range(n_modes)]
        vectors = {i: [0.0] * (3 * n_atoms) for i in range(n_modes)}
        vectors[moving] = [0.1] * (3 * n_atoms)
        return freqs, vectors

    atoms3 = [("C", float(i), 0.0, 0.0) for i in range(3)]
    atoms4 = [("C", float(i), 0.0, 0.0) for i in range(4)]
    atoms8 = [("C", float(i), 0.0, 0.0) for i in range(8)]
    f9, v9 = hessian(9, 3, 3)
    f12, v12 = hessian(12, 4, 11)
    f24, v24 = hessian(24, 8, 23)
    multilayer = ("! QM/XTB r2SCAN-3c Opt\n%qmmm\n  QMAtoms {5:7} end\nend\n"
                  "* xyzfile 0 1 start.xyz\n")

    with tempfile.TemporaryDirectory() as tmp:
        plain = _mode_job(tmp, "one", atoms3, freqs=f9, vectors=v9)
        got = vibrations.resolve_mode(plain, 3, atoms3)
        check("the structure the caller has in hand, when it holds the mode, comes back",
              isinstance(got, vibrations.ModeOnGeometry) and got.atoms == atoms3
              and got.mode.index == 3 and got.qm_atom_indices is None, f"{got}")

        multi = _mode_job(tmp, "multi", atoms3, freqs=f24, vectors=v24, qm={5, 6, 7},
                          inp=multilayer, xyz=("start.xyz", atoms8),
                          written=(atoms8, "job.multi.xyz"))
        got = vibrations.resolve_mode(multi, 23, atoms3)
        check("a caller's subsystem gives way to the geometry file the job wrote",
              isinstance(got, vibrations.ModeOnGeometry) and got.atoms == atoms8
              and got.qm_atom_indices == {5, 6, 7}, f"{got}")

        asked = vibrations.resolve_mode(multi, 23)
        check("asked with nothing, the whole system comes back with its QM indices",
              isinstance(asked, vibrations.ModeOnGeometry) and asked.atoms == atoms8
              and asked.qm_atom_indices == {5, 6, 7}, f"{asked}")

        fromfile = _mode_job(tmp, "fromfile", atoms3, freqs=f12, vectors=v12,
                             inp="! B97-3c Opt Freq\n* xyzfile 0 1 start.xyz\n",
                             xyz=("start.xyz", atoms4))
        got = vibrations.resolve_mode(fromfile, 11, atoms3)
        check("with no file the job wrote, the input's coordinates file holds it",
              isinstance(got, vibrations.ModeOnGeometry) and got.atoms == atoms4
              and got.qm_atom_indices is None, f"{got}")

        got = vibrations.resolve_mode(plain, 99)
        check("a mode number the job does not have is a refusal naming the ones it has",
              isinstance(got, vibrations.ModeRefusal) and got.kind == "no-such-mode"
              and got.message == "no mode 99 in this job; available: none imaginary; "
                                 "real: 9 modes, 0-8", f"{got}")

        loose = _mode_job(tmp, "loose", atoms3, freqs=f12, vectors=v12)
        got = vibrations.resolve_mode(loose, 11, atoms3)
        check("a mode no structure holds is a refusal naming the mode's atoms",
              isinstance(got, vibrations.ModeRefusal) and got.kind == "no-geometry"
              and got.message == "no geometry in this job holds mode 11 (4 atoms)", f"{got}")
        check("and asking with nothing refuses it the same way",
              vibrations.resolve_mode(loose, 11).message
              == "no geometry in this job holds mode 11 (4 atoms)")


def test_whole_system_point_is_the_logs_or_the_files():
    print("\nwhole_system_point returns the log's point, the file's geometry, or nothing")
    import tempfile
    from chemchi.core import vibrations

    atoms3 = [("C", float(i), 0.0, 0.0) for i in range(3)]
    atoms8 = [("C", float(i), 0.0, 0.0) for i in range(8)]
    multilayer = ("! QM/XTB r2SCAN-3c Opt\n%qmmm\n  QMAtoms {5:7} end\nend\n"
                  "* xyzfile 0 1 start.xyz\n")

    with tempfile.TemporaryDirectory() as tmp:
        plain = _mode_job(tmp, "plain", atoms3)
        check("the log's latest point when the job is not partial",
              vibrations.whole_system_point(plain) is plain.state.points[-1],
              f"{vibrations.whole_system_point(plain)}")

        # This job's log printed only the QM block of a multilayer job, so the
        # whole system is the file its input names, not the point it printed.
        multi = _mode_job(tmp, "multi", atoms3, qm={5, 6, 7}, inp=multilayer,
                          xyz=("start.xyz", atoms8),
                          written=(atoms8, "input geometry, start.xyz"))
        check("the file geometry when the log printed only a subsystem",
              vibrations.whole_system_point(multi) is multi.file_geometry,
              f"{vibrations.whole_system_point(multi)}")

        silent = _mode_job(tmp, "silent", written=(atoms8, "job.silent.xyz"))
        check("the file geometry when the log printed nothing",
              vibrations.whole_system_point(silent) is silent.file_geometry,
              f"{vibrations.whole_system_point(silent)}")

        empty = _mode_job(tmp, "empty")
        check("and nothing when there is neither",
              vibrations.whole_system_point(empty) is None,
              f"{vibrations.whole_system_point(empty)}")


def test_the_representations_are_cpk_vdw_and_wireframe():
    print("\nthe representations are VMD's three")
    from chemchi.core.geometry import REPRESENTATIONS, View

    check("cpk, vdW and wireframe; one list for the pane; the view starts CPK",
          REPRESENTATIONS == ("cpk", "vdw", "wireframe")
          and View().representation == "cpk")


def test_principal_axes_face_a_plane_on():
    print("\nprincipal axes: the small one is the plane normal, and views face-on")
    import math
    from chemchi.core.geometry import View, principal_axes, screen_positions, view_along

    normal = (1 / math.sqrt(3),) * 3
    u = (1 / math.sqrt(2), -1 / math.sqrt(2), 0.0)
    w = (1 / math.sqrt(6), 1 / math.sqrt(6), -2 / math.sqrt(6))
    coords = [tuple(1.4 * (math.cos(t) * u[i] + math.sin(t) * w[i]) for i in range(3))
              for t in (k * math.pi / 3 for k in range(6))]
    axes = principal_axes(coords)  # largest variance first
    smallest = axes[-1][0]
    dot = abs(sum(smallest[i] * normal[i] for i in range(3)))
    check("the smallest-variance axis is the plane normal", dot > 0.999, f"dot {dot}")

    n = len(coords)
    mean = [sum(p[i] for p in coords) / n for i in range(3)]
    covariance = [[sum((p[i] - mean[i]) * (p[j] - mean[j]) for p in coords) / n
                   for j in range(3)] for i in range(3)]
    ok = True
    for axis, variance in axes:
        for i in range(3):
            av = sum(covariance[i][j] * axis[j] for j in range(3))
            if abs(av - variance * axis[i]) > 1e-9:
                ok = False
    check("every axis satisfies A v = lambda v", ok)

    elev, azim = view_along(smallest)
    atoms = [("C",) + c for c in coords]
    positions = screen_positions(atoms, View(elev=elev, azim=azim), (300, 240))
    extent_x = max(p[0] for p in positions) - min(p[0] for p in positions)
    extent_y = max(p[1] for p in positions) - min(p[1] for p in positions)
    check("viewing along it is face-on: screen extents within 20%",
          abs(extent_x - extent_y) / max(extent_x, extent_y) < 0.2,
          f"{extent_x:.1f} vs {extent_y:.1f}")


def test_the_camera_tumbles_over_the_pole():
    print("\nthe camera turns smoothly over the pole instead of snapping upside down")
    from chemchi.core.geometry import camera_basis, camera_forward

    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    def cross(a, b):
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

    worst_step, worst_hand = 1.0, 0.0
    for azim in (-60, 30, 110):
        for pole in (90, 270):
            previous = camera_basis(pole - 10, azim)
            for elev in range(pole - 9, pole + 11):
                right, up = camera_basis(elev, azim)
                worst_step = min(worst_step, dot(right, previous[0]), dot(up, previous[1]))
                normal = cross(right, up)
                worst_hand = max(worst_hand, max(abs(n - f) for n, f in
                                                 zip(normal, camera_forward(elev, azim))))
                previous = (right, up)
    # One degree of elevation turns `up` by one degree: cos(1 deg) = 0.99985.
    check("right and up move by about a degree per degree, through both poles",
          worst_step > 0.999, f"worst dot {worst_step:.4f}")
    check("and stay right-handed there", worst_hand < 1e-9, f"{worst_hand:.2e}")


def test_human_bytes_rounds_into_the_next_unit():
    print("\nhuman_bytes: the printed figure never reads 1024")
    from chemchi.core.inventory import human_bytes

    check("1048575 bytes climbs to 1.0 MB instead of rounding to 1024.0 kB",
          [human_bytes(n) for n in (0, 1023, 1024, 1536, 1048575, 1048576)]
          == ["0 B", "1023 B", "1.0 kB", "1.5 kB", "1.0 MB", "1.0 MB"])


def test_the_view_is_not_mirrored():
    print("\nthe camera basis is right-handed: screen right really is right")
    from chemchi.core.geometry import camera_basis, camera_forward

    def cross(a, b):
        return (a[1] * b[2] - a[2] * b[1],
                a[2] * b[0] - a[0] * b[2],
                a[0] * b[1] - a[1] * b[0])

    for elev, azim in [(0, 0), (20, -60), (35, 110), (-40, 200)]:
        right, up = camera_basis(elev, azim)
        forward = camera_forward(elev, azim)
        normal = cross(right, up)
        check(f"cross(right, up) == forward at ({elev}, {azim})",
              max(abs(normal[i] - forward[i]) for i in range(3)) < 1e-9,
              f"{normal} vs {forward}")


def test_text_mode_draws_the_right_enantiomer():
    print("\ntext mode draws the molecule's own enantiomer, not its mirror")
    from chemchi.shared import geometry_text

    atoms = [("O", 0.0, 0.0, 0.0), ("N", 0.0, 1.0, 0.0), ("S", 0.0, 0.0, 1.0)]
    # Atoms are numbers now, so the enantiomer is read from where each
    # atom's dots are drawn.
    frame = geometry_text.render_dots(atoms, 21, 11,
                                      geometry_text.View(elev=0, azim=0,
                                                         show_labels=False))
    o, n, s = frame.projected
    check("with the eye on +x, +y is screen right: the N atom is right of the O",
          n[0] > o[0], f"O {o} N {n}")
    check("and +z is screen up: the S atom is above the O",
          s[1] < o[1], f"O {o} S {s}")


def test_the_selection_is_ringed_and_labelled():
    print("\npicked atoms are ringed and labelled, whatever the options say")
    from rich.color import ColorTriplet
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    w = [("O", 0.2, 0.0, 0.0), ("H", 1.16, 0.0, 0.0), ("H", -0.04, 0.93, 0.0)]

    def picked_frame(view):
        frame = geometry_text.render_dots(w, 40, 12, view)
        text = frame.to_text()
        labels = [span for span in text.spans
                  if span.style is not None and span.style.color is not None
                  and span.style.color.triplet == ColorTriplet(255, 255, 255)
                  and "2" in text.plain[span.start:span.end]]
        ring = {frame.colour[k] for k in range(len(frame.owner))
                if frame.colour[k] is not None and frame.ink[k]}
        return ring, labels

    ring, labels = picked_frame(View(selected=(2,), show_labels=False))
    check("a picked atom is ringed in the shared cyan and labelled, show_labels off",
          (0, 229, 255) in ring and bool(labels), f"{ring} {labels}")

    ring, labels = picked_frame(View(show_hydrogens=False, selected=(2,)))
    check("and it does so for a hidden hydrogen", (0, 229, 255) in ring and bool(labels),
          f"{ring} {labels}")

    ring, labels = picked_frame(View(selected=(7,)))
    check("a selection outside the geometry draws nothing", (0, 229, 255) not in ring,
          f"{ring} {labels}")


def test_a_group_is_drawn_tinted():
    print("\na group is tinted amber, and a pick wins its cell")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    W = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.9295, 0.0)]

    from chemchi.core.geometry import GROUP_RGB, GROUP_TINT

    def group_colours(frame, atom):
        return {frame.colour[k] for k in range(len(frame.owner))
                if frame.owner[k] == atom and frame.ink[k]}

    plain_frame = geometry_text.render_dots(W, 40, 12, View(show_labels=False))
    grouped_frame = geometry_text.render_dots(W, 40, 12,
                                              View(show_labels=False, group=frozenset({1})))
    untinted = group_colours(plain_frame, 1)
    tinted = group_colours(grouped_frame, 1)
    expected = {(c[0] * (1 - GROUP_TINT) + GROUP_RGB[0] * GROUP_TINT,
                 c[1] * (1 - GROUP_TINT) + GROUP_RGB[1] * GROUP_TINT,
                 c[2] * (1 - GROUP_TINT) + GROUP_RGB[2] * GROUP_TINT)
                for c in untinted}
    check("text mode mixes every dot the group atom owns toward GROUP_RGB",
          tinted == expected, f"{tinted} vs {expected}")

    picked_frame = geometry_text.render_dots(W, 40, 12, View(show_labels=False,
                                                             group=frozenset({1}),
                                                             selected=(1,)))
    cyan = 0
    mixed = []
    for row in range(picked_frame.height):
        for col in range(picked_frame.width):
            c = row * picked_frame.width + col
            if not picked_frame.cell_bits[c]:
                continue
            colours = set()
            for dy in range(row * 4, min(row * 4 + 4, picked_frame.dots_h)):
                for dx in range(col * 2, min(col * 2 + 2, picked_frame.dots_w)):
                    k = dy * picked_frame.dots_w + dx
                    if picked_frame.ink[k]:
                        colours.add(picked_frame.colour[k])
            if (0, 229, 255) in colours:
                cyan += 1
                if len(colours) > 1:
                    mixed.append((col, row))
    check("a pick's ring owns the cells it shares with a group atom, so its "
          "cyan is the only colour in them", cyan and not mixed,
          f"{cyan} cyan cells, mixed {mixed[:4]}")

    out_of_range = geometry_text.render(W, 40, 12, View(group=frozenset({7})))
    check("a group index outside the geometry draws nothing",
          out_of_range == geometry_text.render(W, 40, 12, View()),
          f"{out_of_range.plain!r}")


def test_a_light_background_redraws_the_molecule():
    print("\na light pane background darkens H")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    W = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.9295, 0.0)]

    from chemchi.core.geometry import element_color

    def atom_colour(frame, atom):
        return max((frame.colour[k] for k in range(len(frame.owner))
                    if frame.owner[k] == atom and frame.ink[k]
                    and frame.dots.kind[k] == geometry_text._RING),
                   key=sum)

    light_frame = geometry_text.render_dots(
        W, 40, 12, View(show_labels=False, background=(240, 240, 240)))
    light_h = atom_colour(light_frame, 1)
    check("a light background draws H near (112, 112, 112) rather than white",
          all(100 <= c <= 112.5 for c in light_h)
          and element_color("H", (240, 240, 240)) == (112, 112, 112),
          f"{light_h}")

    dark_frame = geometry_text.render_dots(W, 40, 12, View(show_labels=False))
    dark_h = atom_colour(dark_frame, 1)
    check("the default dark background keeps today's white H",
          all(240 <= c <= 255.0 for c in dark_h),
          f"{dark_h}")


def test_the_geometry_pane_has_one_home_for_its_visual_facts():  # noqa: C901
    print("\nP2: the pane's radii, colours and tints live once, in the core")
    import re
    from chemchi.core import geometry
    import chemchi.shared.geometry_text as text_renderer

    names = sorted(
        "BALL_SCALE BALL_BOND_RGB LABEL_RGB SELECTION_RGB SELECTION_RING_SCALE "
        "GROUP_RGB GROUP_TINT ENV_DESATURATE "
        "SEE_THROUGH_ALPHA DISTANCE_RGB LIGHT AMBIENT DIFFUSE SPECULAR SHININESS "
        "VIEWER HALF_VECTOR".split())
    source = Path(HERE).parent / "src" / "chemchi"
    assignments = []
    for path in sorted(source.rglob("*.py")):
        for line in path.read_text().splitlines():
            # A tuple assignment is a copy too, so read every name on the
            # left of the `=`, not just the first.
            found = re.match(r"([A-Z][A-Z0-9_]*(?: *, *[A-Z][A-Z0-9_]*)*) *=", line)
            if found:
                for name in re.split(r" *, *", found.group(1)):
                    if name in names:
                        assignments.append((name, path.name))
    check("each of the seventeen shared facts has exactly one assignment in src/chemchi, "
          "in core/geometry.py",
          sorted(name for name, _ in assignments) == names
          and all(where == "geometry.py" for _, where in assignments),
          f"{assignments}")

    definitions = []
    for path in sorted(source.rglob("*.py")):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if re.match(r"def (_atom_radius|atom_radius)\b", line):
                definitions.append((path.name, number))
    check("the atom-radius rule is one function, in core/geometry.py",
          len(definitions) == 1 and definitions[0][0] == "geometry.py",
          f"{definitions}")

    check("the renderer reads the same objects, not copies",
          text_renderer.ENV_DESATURATE is geometry.ENV_DESATURATE
          and text_renderer.DISTANCE_RGB is geometry.DISTANCE_RGB)

    lighting = ("LIGHT", "AMBIENT", "DIFFUSE", "SPECULAR", "SHININESS",
                "HALF_VECTOR")

    def reads(module, name):
        return (hasattr(geometry, name)
                and getattr(module, name, None) is getattr(geometry, name))

    # The renderer reads every lighting term it names from the core. The
    # viewer is not named by it: it consumes the eye only through HALF_VECTOR,
    # which it imports from the core (#187).
    unshared = [name for name in lighting if not reads(text_renderer, name)]
    check("the pane reads the shared lighting terms, not copies",
          not unshared, f"{unshared}")

    for path in sorted(source.rglob("*.py")):
        body = path.read_text()
        check(f"{path.name}: no dark-theme text palette of its own",
              not re.search(r"\bTEXT_ELEMENT_COLORS\b|\bQM_BOND_STYLE\b|\bENV_BOND_STYLE\b", body))


def test_text_atoms_are_outline_circles_sized_by_radius():
    print("\nan atom is a ring sized by its radius, and zoom doubles it")
    from chemchi.core.geometry import View, atom_radius
    from chemchi.shared import geometry_text

    atoms = [("C", 0.0, -1.2, 0.0), ("H", 0.0, 1.2, 0.0)]
    # Zoomed out half, so both rings stay inside the pane when the zoom
    # doubles -- at zoom 1 the frame already fills the pane.
    view = View(elev=0, azim=0, zoom=0.5, show_labels=False)
    frame = geometry_text.render_dots(atoms, 20, 10, view)
    check("both atoms are wide enough to measure a ring",
          min(atom_radius(atom[0], "cpk", False) * frame.scale for atom in atoms) >= 1.5)

    def owned(i):
        return [k for k in range(len(frame.owner)) if frame.owner[k] == i]

    def radius_of(f, i):
        # The renderer addresses dots from the rounded projected centre, so
        # the test measures a ring the same way.
        sx, sy = int(round(f.projected[i][0])), int(round(f.projected[i][1]))
        return max(math.hypot(k % f.dots_w - sx, k // f.dots_w - sy)
                   for k in range(len(f.owner)) if f.owner[k] == i)

    def maximum_radius(i):
        return radius_of(frame, i)

    carbon, hydrogen = len(owned(0)), len(owned(1))
    ratio = carbon / hydrogen
    expected = (atom_radius("C", "cpk") / atom_radius("H", "cpk")) ** 2
    check("the carbon's disc encloses (r_C / r_H)^2 times the hydrogen's area (+/-15%)",
          abs(ratio - expected) <= 0.15 * expected,
          f"{carbon} vs {hydrogen} dots = {ratio:.2f}, expected {expected:.2f}")
    r1, r2 = maximum_radius(0), maximum_radius(1)
    zoomed = geometry_text.render_dots(atoms, 20, 10, View(elev=0, azim=0, zoom=1.0,
                                                           show_labels=False))
    def zoomed_radius(i):
        return radius_of(zoomed, i)
    check("doubling the zoom doubles each ring's radius in dots (+/-1)",
          abs(zoomed_radius(0) - 2 * r1) <= 1 and abs(zoomed_radius(1) - 2 * r2) <= 1,
          f"C {r1:.1f} -> {zoomed_radius(0):.1f}, H {r2:.1f} -> {zoomed_radius(1):.1f}")


def test_text_draws_every_atom_as_braille_however_small():
    print("\nan atom of any size is braille dots, never a glyph")
    from chemchi.core.geometry import View, atom_radius
    from chemchi.shared import geometry_text

    lone = [("C", 0.0, 0.0, 0.0)]
    view = View(elev=0, azim=0, show_labels=False)
    frame = geometry_text.render_dots(lone, 2, 1, view)
    text = frame.to_text().plain
    radius = atom_radius("C", "cpk", False) * frame.scale
    owned = sum(1 for owner in frame.owner if owner == 0)
    check("a small atom is a ring of its own dots and no glyph",
          radius < 1.6 and "●" not in text and owned > 1
          and any(0x2800 < ord(ch) <= 0x28FF for ch in text),
          f"R {radius:.2f}, {owned} dots, {text!r}")

    tiny_view = View(elev=0, azim=0, zoom=0.25, show_labels=False)
    tiny = geometry_text.render_dots(lone, 2, 1, tiny_view)
    tiny_text = tiny.to_text().plain
    tiny_radius = atom_radius("C", "cpk", False) * tiny.scale
    check("an atom under one dot is that one dot, in its own colour, no glyph",
          tiny_radius < 1.0 and "●" not in tiny_text
          and sum(1 for owner in tiny.owner if owner == 0) == 1
          and sum(1 for ch in tiny_text if 0x2800 < ord(ch) <= 0x28FF) == 1,
          f"R {tiny_radius:.2f}, {tiny_text!r}")

    wire = [("C", 0.0, -1.5, 0.0), ("C", 0.0, 0.0, 0.0), ("C", 0.0, 3.5, 0.0)]
    bare = geometry_text.render(wire, 20, 10,
                                View(elev=0, azim=0, representation="wireframe",
                                     show_labels=False)).plain
    check("wireframe: a bonded atom draws only its bonds; an unbonded one a dot",
          "●" not in bare and any(0x2800 < ord(ch) <= 0x28FF for ch in bare),
          repr(bare))


def test_text_depth_hides_what_lies_behind():
    print("\na nearer atom's ring and inside win the dots; a bond behind it is not drawn")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    view = View(elev=0, azim=0, show_labels=False)
    atoms = [("C", 1.0, 0.0, 0.0), ("C", -1.0, 0.6, 0.0)]
    frame = geometry_text.render_dots(atoms, 24, 12, view)
    cx0, cy0 = frame.projected[0][0], frame.projected[0][1]
    cx1, cy1 = frame.projected[1][0], frame.projected[1][1]
    # The drawn radius, rounded to the tenth of a dot the renderer caches,
    # addressed from each rounded projected centre like the renderer does.
    reach = round(0.28 * 1.70 * frame.scale * 10.0) / 10.0

    def inside(k, cx, cy):
        sx, sy = int(round(cx)), int(round(cy))
        return math.hypot(k % frame.dots_w - sx, k // frame.dots_w - sy) <= reach

    shared = [k for k in range(len(frame.owner))
              if inside(k, cx0, cy0) and inside(k, cx1, cy1)]
    check("where the two rings overlap, the nearer carbon owns every dot",
          shared and all(frame.owner[k] == 0 for k in shared), f"{len(shared)} shared dots")

    swapped = geometry_text.render_dots([("C", -1.0, 0.0, 0.0), ("C", 1.0, 0.6, 0.0)],
                                        24, 12, view)
    cx0, cy0 = swapped.projected[0][0], swapped.projected[0][1]
    cx1, cy1 = swapped.projected[1][0], swapped.projected[1][1]
    shared = [k for k in range(len(swapped.owner))
              if inside(k, cx0, cy0) and inside(k, cx1, cy1)]
    check("swapping which carbon is near swaps which one owns them",
          shared and all(swapped.owner[k] == 1 for k in shared), f"{len(shared)} shared dots")

    def centre_cell(frame):
        sx, sy = frame.projected[0][0], frame.projected[0][1]
        return int(sx), int(sy)

    behind = [("C", 1.0, 0.0, 0.0),
              ("C", -1.0, 0.0, 0.7), ("C", -1.0, 0.0, -0.7)]
    frame = geometry_text.render_dots(behind, 24, 12, view)
    dx, dy = centre_cell(frame)
    inside_ring = round(0.28 * 1.70 * frame.scale * 10.0) / 10.0 - 1.0
    centre = (int(round(frame.projected[0][0])), int(round(frame.projected[0][1])))
    inside_dots = [k for k in range(len(frame.owner))
                   if math.hypot(k % frame.dots_w - centre[0],
                                 k // frame.dots_w - centre[1]) < inside_ring]
    check("a bond running behind a near atom sets no bond-stick dot inside its ring",
          inside_dots and all(frame.ink[k] for k in inside_dots)
          and all(frame.dots.kind[k] != geometry_text._STICK for k in inside_dots),
          f"{frame.dot_at(dx, dy)}, "
          f"{sum(1 for k in inside_dots if frame.dots.kind[k] == geometry_text._STICK)} "
          f"stick dots")

    front = [("C", 1.0, 0.0, 0.0),
             ("C", 2.0, 0.0, 0.7), ("C", 2.0, 0.0, -0.7)]
    frame = geometry_text.render_dots(front, 24, 12, view)
    dx, dy = centre_cell(frame)
    depth, ink, _colour, owner = frame.dot_at(dx, dy)
    check("the same bond in front of the atom is drawn there",
          ink != 0 and owner in (1, 2), f"{frame.dot_at(dx, dy)}")


def test_text_cells_keep_one_atom():  # noqa: C901
    print("\ntext mode: contested overlap cells keep all inked dots solid while "
          "the majority owner supplies the cell colour")
    from chemchi.core.geometry import View, element_color
    from chemchi.shared import geometry_text

    def cells(frame):
        """`{(col, row): ([(owner, depth, colour)], cell bits, cell colour)}` for inked cells."""
        out = {}
        for row in range(frame.height):
            for col in range(frame.width):
                c = row * frame.width + col
                if not frame.cell_bits[c]:
                    continue
                dots = []
                for dy in range(row * 4, min(row * 4 + 4, frame.dots_h)):
                    for dx in range(col * 2, min(col * 2 + 2, frame.dots_w)):
                        k = dy * frame.dots_w + dx
                        if frame.ink[k]:
                            dots.append((frame.owner[k], frame.dots.ink_depth[k], frame.colour[k]))
                out[(col, row)] = (dots, frame.cell_bits[c], frame.cell_colour[c])
        return out

    def majority_owner(dots):
        counts: dict[int, int] = {}
        nearest: dict[int, float] = {}
        for owner, depth, _c in dots:
            counts[owner] = counts.get(owner, 0) + 1
            if depth > nearest.get(owner, -math.inf):
                nearest[owner] = depth
        return max(counts, key=lambda o: (counts[o], nearest[o]))

    # An oxygen in front of a carbon, concentric in projection: overlap cells
    # stay fully inked (no black cutout ring eaten out of the carbon behind),
    # and cells dominated by carbon keep carbon's neutral grey.
    view = View(elev=0, azim=0, show_labels=False)
    atoms = [("O", 1.0, 0.0, 0.0), ("C", -1.0, 0.0, 0.0)]
    frame = geometry_text.render_dots(atoms, 26, 13, view)
    drawn = cells(frame)
    overlap_cells = [(pos, dots, bits) for pos, (dots, bits, _col) in drawn.items()
                     if len({o for o, _d, _c in dots}) > 1]
    check("overlap cells keep every inked dot of both spheres (no cutout bites eaten out of the back sphere)",
          overlap_cells
          and all(bin(bits).count("1") == len(dots) for _pos, dots, bits in overlap_cells)
          and any(bits == 0xFF for _pos, _dots, bits in overlap_cells),
          f"{[(p, b) for p, _d, b in overlap_cells[:5]]}")

    carbon = element_color("C", view.background)
    behind = [colour for dots, _bits, colour in drawn.values()
              if majority_owner(dots) == 1]
    check("cells dominated by the circle behind keep its neutral grey, never the front atom's red",
          behind
          and all(max(c) - min(c) <= 8 and max(c) <= carbon[0] + 8 for c in behind)
          and len(set(behind)) > 1,
          f"{sorted(set(behind))} vs {carbon}")
    kept = {0: 0, 1: 0}
    for dots, _bits, _colour in drawn.values():
        kept[majority_owner(dots)] += 1
    check("and both atoms win cells: neither sphere is lost",
          kept[0] > 0 and kept[1] > 0, f"{kept}")

    # On a real molecule every cell keeps valid step-8 truecolour RGB from its
    # majority owner.
    atoms = geometry_fixture()
    for representation in ("cpk", "vdw"):
        frame = geometry_text.render_dots(
            atoms, 100, 40, View(show_labels=False,
                                 representation=representation))
        drawn = cells(frame)
        off = []
        for (col, row), (_dots, _bits, colour) in drawn.items():
            if colour is None or any(ch not in range(0, 256) or (ch % 8 != 0 and ch != 255)
                                     for ch in colour):
                off.append((col, row, colour))
        check(f"{representation}: on 133 atoms every cell holds a valid step-8 truecolour RGB",
              not off, f"{off[:3]}")


def test_the_text_fill_inks_every_dot_inside_a_ring():
    print("\n#182: a filled atom inks every dot it owns inside its ring")
    from chemchi.core.geometry import View, atom_radius, bonds
    from chemchi.shared import geometry_text

    view = View(elev=0, azim=0, show_labels=False)
    frame = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 40, 20, view)
    radius = atom_radius("C", "cpk", False) * frame.scale
    inside, ring, _centre = _fill_disc(frame, 0, radius)
    check("a lone atom's inside dots are all inked",
          inside and all(frame.ink[k] for k in inside),
          f"{sum(1 for k in inside if frame.ink[k])} of {len(inside)}")

    atoms = geometry_fixture()
    bonded = set()
    for i, j in bonds(atoms):
        bonded.add(i)
        bonded.add(j)
    for representation in ("cpk", "vdw"):
        frame = geometry_text.render_dots(
            atoms, 100, 40, View(show_labels=False, representation=representation))
        uninked = []
        for i, (element, *_rest) in enumerate(atoms):
            r = atom_radius(element, representation, i in bonded)
            if r is None:
                continue
            inside, _ring, _centre = _fill_disc(frame, i, r * frame.scale)
            # A dot the one-owner rule left out of its cell keeps its owner
            # but loses its depth; the fill inks every dot the atom keeps.
            uninked.extend(k for k in inside
                           if frame.depth[k] != -math.inf and not frame.ink[k])
        check(f"{representation}: every owned dot inside every ring is inked",
              not uninked, f"{len(uninked)} uninked")


def test_every_fill_dot_sits_on_its_atoms_four_step_ladder():
    print("\nevery inked fill dot is a continuous hue-preserving diffuse shade of its "
          "owner's element colour, spanning shadow through lit plus specular")
    from chemchi.core.geometry import View, element_color
    from chemchi.shared import geometry_text

    atoms = geometry_fixture()
    for representation in ("cpk", "vdw"):
        frame = geometry_text.render_dots(
            atoms, 100, 40, View(show_labels=False,
                                 representation=representation))
        off = []
        has_shadow = has_mid = has_lit = has_spec = False
        for k in range(len(frame.owner)):
            if not frame.ink[k] or frame.dots.kind[k] != geometry_text._FILL:
                continue
            base = element_color(atoms[frame.owner[k]][0], frame.background)
            col = frame.colour[k]
            peak = max(base)
            ratio = max(col) / peak if peak else 0.0
            if not (0.0 < ratio <= 1.0 + 1e-6
                    and all(abs(c - b * ratio) <= 1e-3 for c, b in zip(col, base))):
                off.append((frame.owner[k], col, base))
            if ratio < 0.45:
                has_shadow = True
            elif ratio < 0.80:
                has_mid = True
            else:
                has_lit = True
            if frame.dots.spec[k] > 0.25:
                has_spec = True
        check(f"{representation}: every inked fill dot preserves its owner's hue",
              not off, f"{len(off)} off; first {off[:2]}")
        check(f"{representation}: the fixture's balls span shadow, mid, lit and specular",
              has_shadow and has_mid and has_lit and has_spec,
              f"shadow={has_shadow} mid={has_mid} lit={has_lit} spec={has_spec}")


def test_a_fill_dots_tone_follows_its_own_normal():
    print("\non a lone ball each dot's shading follows its surface normal, "
          "running smoothly across the ball with the specular highlight upper left")
    from chemchi.core.geometry import LIGHT, View, atom_radius, element_color
    from chemchi.shared import geometry_text

    view = View(elev=0, azim=0, show_labels=False)
    cells = (40, 20)
    # A lone atom at zoom 1 is far larger than nine dots, so zoom out until
    # its radius is twelve: a ball a person reads as a ball, not a speck.
    full = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], *cells, view)
    zoom = 12.0 / (atom_radius("C", "cpk", False) * full.scale)
    frame = geometry_text.render_dots(
        [("C", 0.0, 0.0, 0.0)], *cells,
        View(elev=0, azim=0, zoom=zoom, show_labels=False))
    radius = atom_radius("C", "cpk", False) * frame.scale
    check("the lone carbon is at least nine dots across", radius >= 9.0,
          f"{radius:.1f}")
    base = element_color("C", view.background)
    base_sum = sum(base)
    _inside, ring, (cx, cy) = _fill_disc(frame, 0, radius)
    fill = _fill_dots(frame, 0, geometry_text._FILL)
    luma_ratio = {k: sum(frame.colour[k]) / base_sum for k in fill}
    out_of_range = [(k, r) for k, r in luma_ratio.items() if not (0.15 <= r <= 1.0 + 1e-6)]
    check("every inside dot is continuously shaded in [0.15, 1.0] of base",
          not out_of_range and len({round(r, 3) for r in luma_ratio.values()}) >= 10,
          f"{len(out_of_range)} out; {len(set(luma_ratio.values()))} levels")
    ring_ratios = [sum(frame.colour[k]) / base_sum for k in ring]
    check("the ring shades smoothly with zero specular and wide dynamic range",
          ring and all(frame.dots.spec[k] == 0.0 for k in ring)
          and max(ring_ratios) > 0.85 and min(ring_ratios) < 0.45,
          f"min={min(ring_ratios):.2f} max={max(ring_ratios):.2f}")

    x_of = lambda k: k % frame.dots_w - cx
    y_of = lambda k: k // frame.dots_w - cy
    upper = [k for k in fill if x_of(k) <= -0.5 * radius and y_of(k) <= -0.5 * radius]
    lower = [k for k in fill if x_of(k) >= 0.5 * radius and y_of(k) >= 0.5 * radius]
    mean = lambda group: sum(luma_ratio[k] for k in group) / len(group)
    check("the dots nearest the light are brighter than those away from it",
          upper and lower and mean(upper) - mean(lower) >= 0.35,
          f"{mean(upper):.2f} vs {mean(lower):.2f}")

    lx, ly = LIGHT[0], -LIGHT[1]
    band = [k for k in fill
            if 0.45 * radius <= math.hypot(x_of(k), y_of(k)) <= 0.9 * radius]
    angle = {}
    for k in band:
        cos = ((x_of(k) * lx + y_of(k) * ly)
               / (math.hypot(x_of(k), y_of(k)) * math.hypot(lx, ly)))
        angle[k] = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
    means = []
    for low, high in ((0.0, 45.0), (45.0, 90.0), (90.0, 135.0), (135.0, 181.0)):
        group = [k for k in band if low <= angle[k] < high]
        means.append(sum(luma_ratio[k] for k in group) / len(group) if group else None)
    check("the shading falls smoothly in order across the ball, from the light away",
          all(value is not None for value in means)
          and all(a >= b - 0.05 for a, b in zip(means, means[1:]))
          and means[0] - means[-1] >= 0.35, f"{means}")

    specular = [k for k in fill if frame.dots.spec[k] > 0.25]
    check("a bright specular highlight shows, and covers a minority of the fill",
          specular and len(specular) < len(fill) / 4.0,
          f"{len(specular)} of {len(fill)}")
    check("and it sits in the upper left, where the light reflects",
          specular and all(y_of(k) < 0 for k in specular)
          and sum(x_of(k) for k in specular) / len(specular) < 0,
          f"{len(specular)} specular dots")


def test_a_ball_of_four_dots_is_still_shaded():
    print("\nthere is no size threshold: the smallest filled ball is shaded too")
    from chemchi.core.geometry import View, atom_radius
    from chemchi.shared import geometry_text

    view = View(elev=0, azim=0, show_labels=False)
    cells = (40, 20)
    full = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], *cells, view)
    zoom = 4.0 / (atom_radius("C", "cpk", False) * full.scale)
    frame = geometry_text.render_dots(
        [("C", 0.0, 0.0, 0.0)], *cells,
        View(elev=0, azim=0, zoom=zoom, show_labels=False))
    radius = atom_radius("C", "cpk", False) * frame.scale
    check("the lone ball is about four dots across", 3.5 <= radius <= 4.5,
          f"{radius:.1f}")
    colours = [frame.colour[k]
               for k in _fill_dots(frame, 0, geometry_text._FILL)]
    check("its fill is shaded across multiple brightness levels",
          len(colours) > 1 and len({round(sum(c), 1) for c in colours}) > 3,
          f"{len(set(colours))} tones")


def test_a_ball_at_the_panes_edge_is_shaded_too():
    print("\nan atom whose disc leaves the pane is shaded by the dot-buffer "
          "path as well as by the inlined one")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    view = View(elev=0, azim=0, zoom=2.0, show_labels=False)
    frame = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 8, 4, view)
    colours = [frame.colour[k]
               for k in _fill_dots(frame, 0, geometry_text._FILL)]
    check("the on-screen part of the ball is continuously shaded",
          len(colours) > 1 and len({round(sum(c), 1) for c in colours}) > 5,
          f"{len(set(colours))} tones")


def test_a_stretched_cell_keeps_the_light_upper_left():
    print("\na pane whose dots are not square keeps the light upper left")
    from chemchi.core.geometry import View, atom_radius, element_color
    from chemchi.shared import geometry_text

    for aspect in (0.6, 1.7):
        view = View(elev=0, azim=0, show_labels=False)
        full = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 40, 20, view,
                                         dot_aspect=aspect)
        zoom = 12.0 / (atom_radius("C", "cpk", False) * full.scale)
        frame = geometry_text.render_dots(
            [("C", 0.0, 0.0, 0.0)], 40, 20,
            View(elev=0, azim=0, zoom=zoom, show_labels=False),
            dot_aspect=aspect)
        radius = atom_radius("C", "cpk", False) * frame.scale
        base_sum = sum(element_color("C", view.background))
        fill = _fill_dots(frame, 0, geometry_text._FILL)
        ratios = {k: sum(frame.colour[k]) / base_sum for k in fill}
        cx = int(round(frame.projected[0][0]))
        cy = int(round(frame.projected[0][1]))
        x_of = lambda k: k % frame.dots_w - cx
        y_of = lambda k: k // frame.dots_w - cy
        upper = [k for k in fill if x_of(k) <= -0.5 * radius
                 and y_of(k) <= -0.5 * radius * aspect]
        lower = [k for k in fill if x_of(k) >= 0.5 * radius
                 and y_of(k) >= 0.5 * radius * aspect]
        mean = lambda group: sum(ratios[k] for k in group) / len(group)
        check(f"dot aspect {aspect}: its fill is continuously shaded",
              all(0.15 <= r <= 1.0 + 1e-6 for r in ratios.values()),
              f"min={min(ratios.values()):.2f} max={max(ratios.values()):.2f}")
        check(f"dot aspect {aspect}: the light still falls on the upper left",
              upper and lower and mean(upper) - mean(lower) >= 0.35,
              f"{mean(upper):.2f} vs {mean(lower):.2f}")


def test_the_text_fill_keeps_the_spheres_surface_depth():
    print("\n#182: a fill dot's depth is the sphere's surface there")
    from chemchi.core.geometry import View, atom_radius
    from chemchi.shared import geometry_text

    view = View(elev=0, azim=0, show_labels=False)
    frame = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 40, 20, view)
    r = atom_radius("C", "cpk", False)
    radius = round(r * frame.scale * 10.0) / 10.0
    atom_depth = frame.projected[0][2]
    inside, _ring, (cx, cy) = _fill_disc(frame, 0, radius)
    wrong = []
    for k in inside:
        d = math.hypot(k % frame.dots_w - cx, k // frame.dots_w - cy)
        expected = atom_depth + r * math.sqrt(max(0.0, 1.0 - (d / radius) ** 2))
        if abs(frame.depth[k] - expected) > 1e-6:
            wrong.append((frame.depth[k], expected))
    check("every fill dot keeps the surface depth, so occlusion still holds",
          inside and not wrong, f"{len(wrong)} wrong; {wrong[:3]}")


def test_an_atom_crossing_the_edge_fills_its_on_screen_inside():
    print("\n#182: an atom crossing the pane's border fills the part on screen")
    from chemchi.core.geometry import View, atom_radius
    from chemchi.shared import geometry_text

    view = View(elev=0, azim=0, show_labels=False, zoom=2.0)
    frame = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 8, 4, view)
    r = atom_radius("C", "cpk", False)
    radius = r * frame.scale
    cx = int(round(frame.projected[0][0]))
    cy = int(round(frame.projected[0][1]))
    on_screen = [k for k in range(len(frame.owner))
                 if frame.owner[k] == 0
                 and math.hypot(k % frame.dots_w - cx, k // frame.dots_w - cy)
                 < radius - 1]
    check("the disc does cross the pane's edge", on_screen, f"{len(on_screen)} dots")
    check("and the on-screen part of its inside is inked",
          all(frame.ink[k] for k in on_screen),
          f"{sum(1 for k in on_screen if frame.ink[k])} of {len(on_screen)}")


def test_the_text_fill_picking_answers_the_atom_drawn():
    print("\n#182: with filled atoms, every click answers an atom the cell draws")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    atoms = geometry_fixture()
    for representation in ("cpk", "vdw"):
        for elev, azim in ((20, -60), (0, 0), (60, 120)):
            frame = geometry_text.render_dots(
                atoms, 100, 40, View(elev=elev, azim=azim, show_labels=False,
                                     representation=representation))
            bad = []
            for row in range(frame.height):
                for col in range(frame.width):
                    cell = row * frame.width + col
                    if not frame.cell_bits[cell]:
                        continue
                    x0, y0 = col * 2, row * 4
                    centre = [(x0, y0 + 1), (x0 + 1, y0 + 1),
                              (x0, y0 + 2), (x0 + 1, y0 + 2)]
                    if not any(frame.ink[dy * frame.dots_w + dx]
                               for dx, dy in centre):
                        continue
                    picked = geometry_text.atom_at(frame, (col, row),
                                                   (frame.width, frame.height))
                    drawn = {frame.owner[dy * frame.dots_w + dx]
                             for dy in range(y0, y0 + 4)
                             for dx in range(x0, x0 + 2)
                             if frame.ink[dy * frame.dots_w + dx]}
                    if picked not in drawn:
                        bad.append((col, row, picked, drawn))
            check(f"{representation} at ({elev}, {azim}): every inked centre dot picks "
                  f"an atom the cell draws", not bad,
                  f"{len(bad)}; first {bad[:3]}")


def test_the_text_fill_inks_the_dots_it_covers_wherever_the_atom_sits():  # noqa: C901
    print("\n#182: a filled atom's dots carry the braille bit of where they are on "
          "screen, and every cell draws exactly the dots inked in it, with "
          "see-through off as well as on")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    def wrong_cells(frame):
        """Cells whose braille bits are not exactly their inked dots' bits,
        and dots whose bit is not the one their position on screen has."""
        braille_bits = (0x01, 0x02, 0x04, 0x40, 0x08, 0x10, 0x20, 0x80)
        bad_cells, bad_dots = [], []
        for row in range(frame.height):
            for col in range(frame.width):
                bits = 0
                for dy in range(row * 4, row * 4 + 4):
                    for dx in range(col * 2, col * 2 + 2):
                        k = dy * frame.dots_w + dx
                        if frame.ink[k]:
                            if frame.ink[k] != braille_bits[((dx & 1) << 2) | (dy & 3)]:
                                bad_dots.append((dx, dy))
                            bits |= frame.ink[k]
                if bits != frame.cell_bits[row * frame.width + col]:
                    bad_cells.append((col, row))
        return bad_cells, bad_dots

    # One atom, nudged so its centre falls on every dot column parity and
    # every row within a cell: the fill's bits are those of the screen.
    for shift in range(8):
        atoms = [("C", 0.05 * shift, 0.02 * shift, 0.0)]
        frame = geometry_text.render_dots(
            atoms, 20, 10, View(elev=0, azim=0, zoom=0.3, show_labels=False))
        cells, dots = wrong_cells(frame)
        check(f"a lone filled atom, centre shifted {shift}: every dot and cell is right",
              not cells and not dots, f"cells {cells[:3]} dots {dots[:3]}")

    atoms = geometry_fixture()
    qm = set(range(40))
    for representation in ("cpk", "vdw"):
        for see_through, subset in ((False, None), (False, qm), (True, qm)):
            frame = geometry_text.render_dots(
                atoms, 100, 40, View(show_labels=False, representation=representation,
                                     see_through=see_through), subset)
            cells, dots = wrong_cells(frame)
            check(f"{representation}, see-through {'on' if see_through else 'off'}, "
                  f"{'a QM subset' if subset else 'all QM'}: every cell draws exactly "
                  f"its inked dots", not cells and not dots,
                  f"{len(cells)} cells, {len(dots)} dots; first {cells[:2]} {dots[:2]}")


def test_the_text_fill_respects_the_pick_and_the_group():
    print("\n#182: a pick's ring and number stay readable over a fill, and a "
          "group's fill carries its tint")
    from chemchi.core.geometry import (
        GROUP_RGB, GROUP_TINT, LABEL_RGB, SELECTION_RGB, View,
    )
    from chemchi.shared import geometry_text

    atoms = geometry_fixture()
    picked = geometry_text.render_dots(
        atoms, 100, 40, View(show_labels=False, selected=(3,)))
    ring_cells = [cell for cell in range(picked.width * picked.height)
                  if picked.cell_depth[cell] == math.inf and picked.cell_bits[cell]]
    check("every cell of the pick's ring is SELECTION_RGB",
          ring_cells and all(picked.cell_colour[cell] == SELECTION_RGB
                             for cell in ring_cells),
          f"{len(ring_cells)} cells")
    label_style = geometry_text._style(LABEL_RGB, picked.background)
    numbered = [glyph for glyph in picked.glyphs.values() if glyph[0] == "3"]
    check("and its number is in LABEL_RGB",
          numbered and any(glyph[1] == label_style for glyph in numbered),
          f"{numbered[:1]}")

    group = frozenset({10, 11, 12})
    plain = geometry_text.render_dots(
        atoms, 100, 40, View(show_labels=False))
    frame = geometry_text.render_dots(
        atoms, 100, 40, View(show_labels=False, group=group))
    wrong = []
    for k in range(len(frame.owner)):
        if frame.owner[k] not in group or not frame.ink[k] or frame.dots.kind[k] != geometry_text._FILL:
            continue
        want = geometry_text._mix(plain.colour[k], GROUP_RGB, GROUP_TINT)
        if max(abs(a - b) for a, b in zip(frame.colour[k], want)) > 1e-6:
            wrong.append((frame.owner[k], frame.colour[k], want))
    check("a group atom's fill dots carry the group tint", not wrong,
          f"{len(wrong)}; {wrong[:3]}")


def test_every_cell_takes_the_ladder_tone_nearest_its_ink():
    print("\nevery cell combines its kept dots' diffuse mean and peak-weighted "
          "specular into step-8 truecolour (or fixed 16..255 in 256-colour mode)")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    atoms = geometry_fixture()
    group = frozenset({10, 11, 12})
    qm = set(range(40))
    for representation in ("cpk", "vdw"):
        for elev, azim in ((20, -60), (0, 0), (60, 120)):
            for see_through, subset, tint in (
                    (False, None, None),
                    (False, qm, None),
                    (False, qm, group),
                    (True, qm, None),
                    (True, qm, group)):
                frame = geometry_text.render_dots(
                    atoms, 100, 40,
                    View(elev=elev, azim=azim, show_labels=False,
                         representation=representation, see_through=see_through,
                         group=() if tint is None else tint), subset)
                checked, wrong = 0, []
                for cell in range(frame.width * frame.height):
                    if not frame.cell_bits[cell]:
                        continue
                    dots = _cell_dot_indices(frame, cell)
                    owners = {frame.owner[k] for k in dots}
                    if len(owners) != 1:
                        continue
                    owner = next(iter(owners))
                    is_stick_only = all(
                        frame.dots.kind[k] == geometry_text._STICK for k in dots)
                    is_foreign = any(
                        frame.dots.drawn_by[k] != owner for k in dots)
                    sr = sum(frame.colour[k][0] for k in dots)
                    sg = sum(frame.colour[k][1] for k in dots)
                    sb = sum(frame.colour[k][2] for k in dots)
                    sum_spec = sum(frame.dots.spec[k] for k in dots)
                    max_spec = max(frame.dots.spec[k] for k in dots)
                    want = geometry_text._cell_final_colour(
                        sr, sg, sb, sum_spec, max_spec, len(dots),
                        True, cell % frame.width,
                        cell // frame.width, is_stick_only, is_foreign)
                    got = frame.cell_colour[cell]
                    if got != want:
                        wrong.append((cell, got, want))
                    checked += 1
                check(f"{representation} at ({elev}, {azim}), see-through "
                      f"{'on' if see_through else 'off'}"
                      f"{', a QM subset' if subset else ''}"
                      f"{', with a group' if tint else ''}: every cell matches "
                      "diffuse+specular step-8 colour",
                      checked and not wrong,
                      f"{len(wrong)} of {checked}; first {wrong[:3]}")


def test_a_ghost_cell_keeps_its_ghosted_mix():
    print("\na cell holding a host stick's dot in front of a QM ball keeps "
          "its ghosted mean without specular overwrite")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    scene = [("C", -2.0, 0.0, 0.0),
             ("O", 2.0, -0.7, 0.0), ("O", 2.0, 0.7, 0.0)]
    frame256 = geometry_text.render_dots(
        scene, 50, 25, View(elev=0, azim=0, show_labels=False,
                            see_through=True), {0}, truecolour=False)
    frame_tc = geometry_text.render_dots(
        scene, 50, 25, View(elev=0, azim=0, show_labels=False,
                            see_through=True), {0}, truecolour=True)
    ghosts = []
    for cell in range(frame256.width * frame256.height):
        if not frame256.cell_bits[cell]:
            continue
        dots = _cell_dot_indices(frame256, cell)
        ghost = [k for k in dots
                 if frame256.dots.kind[k] == geometry_text._STICK
                 and frame256.dots.drawn_by[k] in (1, 2) and frame256.owner[k] == 0]
        behind = [k for k in dots
                  if frame256.dots.kind[k] == geometry_text._RING
                  and frame256.dots.drawn_by[k] == 0 and frame256.owner[k] == 0]
        if ghost and behind:
            ghosts.append((cell, [k for k in dots if frame256.owner[k] == 0]))
    wrong256 = [(cell, frame256.cell_colour[cell], _ink_mean(frame256, dots))
                for cell, dots in ghosts
                if max(abs(a - b) for a, b in zip(frame256.cell_colour[cell],
                                                  _ink_mean(frame256, dots))) > 1]
    check("in 256-colour mode a host stick crossing a QM ball keeps its exact clamped mean",
          ghosts and not wrong256, f"{len(ghosts)} cells; {wrong256[:3]}")
    wrong_tc = [(cell, frame_tc.cell_colour[cell], _ink_mean(frame_tc, dots))
                for cell, dots in ghosts
                if max(abs(a - b) for a, b in zip(frame_tc.cell_colour[cell],
                                                  _ink_mean(frame_tc, dots))) > 4]
    check("in truecolour mode it stays within step-8 rounding of its ghosted mean",
          ghosts and not wrong_tc, f"{len(ghosts)} cells; {wrong_tc[:3]}")
    red_tinted = [cell for cell, _dots in ghosts
                  if frame_tc.cell_colour[cell][0] > frame_tc.cell_colour[cell][1]]
    check("and the ghost carries the red host oxygen tint over neutral grey carbon",
          ghosts and len(red_tinted) == len(ghosts),
          f"{len(red_tinted)} of {len(ghosts)}")


def test_a_stick_only_cell_keeps_the_sticks_colour():
    print("\nin CPK a single-bond stick-only cell keeps its half-coloured shaded "
          "cylinder colour")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    pair = [("C", 0.0, -0.75, 0.0), ("O", 0.0, 0.75, 0.0)]
    frame = geometry_text.render_dots(
        pair, 40, 20, View(elev=0, azim=0, show_labels=False))
    sticks = []
    for cell in range(frame.width * frame.height):
        if not frame.cell_bits[cell]:
            continue
        dots = _cell_dot_indices(frame, cell)
        if dots and all(frame.dots.kind[k] == geometry_text._STICK for k in dots):
            sticks.append((cell, dots))
    wrong = []
    c_half = []
    o_half = []
    for cell, dots in sticks:
        owner = frame.owner[dots[0]]
        sr = sum(frame.colour[k][0] for k in dots)
        sg = sum(frame.colour[k][1] for k in dots)
        sb = sum(frame.colour[k][2] for k in dots)
        sum_spec = sum(frame.dots.spec[k] for k in dots)
        max_spec = max(frame.dots.spec[k] for k in dots)
        want = geometry_text._cell_final_colour(
            sr, sg, sb, sum_spec, max_spec, len(dots),
            True, cell % frame.width, cell // frame.width,
            True, False)
        if frame.cell_colour[cell] != want:
            wrong.append((cell, frame.cell_colour[cell], want))
        (c_half if owner == 0 else o_half).append(frame.cell_colour[cell])
    check("every bond-only cell matches its shaded stick dots",
          sticks and not wrong, f"{len(sticks)} cells; {wrong[:3]}")
    check("and the CPK bond is half-coloured (grey on C, reddish on O)",
          bool(c_half) and bool(o_half)
          and all(abs(c[0] - c[1]) <= 8 for c in c_half)
          and all(o[0] > o[1] + 20 for o in o_half),
          f"C={c_half[:2]} O={o_half[:2]}")


def test_lit_atom_ring_shades_by_light_direction():
    print("\nfilled atom 1-dot rings shade continuously by light direction with zero "
          "specular, while sub-1-dot specks stay base")
    from chemchi.core.geometry import View, atom_radius, element_color
    from chemchi.shared import geometry_text

    view = View(elev=0, azim=0, show_labels=False)
    cells = (40, 20)
    full = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], *cells, view)
    zoom = 12.0 / (atom_radius("C", "cpk", False) * full.scale)
    frame = geometry_text.render_dots(
        [("C", 0.0, 0.0, 0.0)], *cells,
        View(elev=0, azim=0, zoom=zoom, show_labels=False))
    radius = atom_radius("C", "cpk", False) * frame.scale
    check("lone carbon has radius >= 9 dots", radius >= 9.0, f"{radius:.1f}")
    base = element_color("C", view.background)
    base_sum = sum(base)
    _inside, ring, (cx, cy) = _fill_disc(frame, 0, radius)
    ring_luma = {k: sum(frame.colour[k]) / base_sum for k in ring}
    check("(a) every _RING dot has zero specular and stays within diffuse range",
          ring and all(frame.dots.spec[k] == 0.0 and 0.15 <= ring_luma[k] <= 1.0 + 1e-6
                       for k in ring),
          f"min={min(ring_luma.values()):.2f} max={max(ring_luma.values()):.2f}")

    upper_left = [ring_luma[k] for k in ring
                  if (k % frame.dots_w - cx) < -0.3 * radius
                  and (k // frame.dots_w - cy) < -0.3 * radius]
    lower_right = [ring_luma[k] for k in ring
                   if (k % frame.dots_w - cx) > 0.3 * radius
                   and (k // frame.dots_w - cy) > 0.3 * radius]
    check("(b) upper-left ring is bright and lower-right ring is dark",
          upper_left and lower_right and max(upper_left) > 0.85
          and min(lower_right) < 0.40
          and sum(upper_left) / len(upper_left) > sum(lower_right) / len(lower_right) + 0.35,
          f"ul={sum(upper_left) / len(upper_left):.2f} lr={sum(lower_right) / len(lower_right):.2f}")

    tiny = geometry_text.render_dots(
        [("C", 0.0, 0.0, 0.0)], 2, 1,
        View(elev=0, azim=0, zoom=0.25, show_labels=False))
    tiny_colours = [tiny.colour[k] for k in range(len(tiny.owner))
                    if tiny.owner[k] == 0 and tiny.ink[k]]
    check("(c) sub-1-dot speck retains base colour",
          atom_radius("C", "cpk", False) * tiny.scale < 1.0
          and tiny_colours == [base], f"{tiny_colours}")


def test_cell_space_bayer_dithering_smooths_transitions():
    print("\ntruecolour cells quantise smoothly to step-8, and 256-colour cells "
          "use deterministic hue-safe 2x2 Bayer dithering strictly in 16..255")
    from chemchi.core.geometry import GROUP_RGB, GROUP_TINT, View, atom_radius
    from chemchi.shared import geometry_text

    view = View(elev=0, azim=0, show_labels=False)
    full = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 60, 30, view)
    zoom = 24.0 / (atom_radius("C", "cpk", False) * full.scale)
    big_view = View(elev=0, azim=0, zoom=zoom, show_labels=False)
    frame = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 60, 30, big_view)
    frame_again = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 60, 30, big_view)
    check("(a) rendering twice is deterministic",
          frame.cell_colour == frame_again.cell_colour
          and frame.to_text().plain == frame_again.to_text().plain)

    tc_colours = [frame.cell_colour[c] for c in range(frame.width * frame.height)
                  if frame.cell_bits[c]]
    check("(b) truecolour cells quantise to step-8 with smooth continuous range",
          len(set(tc_colours)) >= 12
          and all(all(ch % 8 == 0 or ch == 255 for ch in col) for col in tc_colours),
          f"{len(set(tc_colours))} distinct tones")

    frame256 = geometry_text.render_dots(
        [("C", 0.0, 0.0, 0.0)], 60, 30, big_view, truecolour=False)
    flipped_hi = flipped_lo = 0
    bad_idx = []
    for cell in range(frame256.width * frame256.height):
        if not frame256.cell_bits[cell]:
            continue
        dots = _cell_dot_indices(frame256, cell)
        sr = sum(frame256.colour[k][0] for k in dots)
        sg = sum(frame256.colour[k][1] for k in dots)
        sb = sum(frame256.colour[k][2] for k in dots)
        sum_spec = sum(frame256.dots.spec[k] for k in dots)
        max_spec = max(frame256.dots.spec[k] for k in dots)
        got = frame256.cell_colour[cell]
        idx, qrgb = geometry_text._quant240(got)
        if not (16 <= idx <= 255):
            bad_idx.append((cell, idx, got))
        # Compare dithered quantised luminance against undithered quantisation
        undith = geometry_text._cell_final_colour(
            sr, sg, sb, sum_spec, max_spec, len(dots),
            False, 0, 0, True, False)
        _, q_undith = geometry_text._quant240(undith)
        if sum(qrgb) > sum(q_undith):
            flipped_hi += 1
        elif sum(qrgb) < sum(q_undith):
            flipped_lo += 1
    check("(c) 256-colour mode stays strictly in fixed indices 16..255",
          not bad_idx, f"{bad_idx[:3]}")
    check("(d) 2x2 Bayer dithering splits transition bands both upward and downward",
          flipped_hi > 0 and flipped_lo > 0,
          f"hi={flipped_hi}, lo={flipped_lo}")

    grouped = geometry_text.render_dots(
        [("C", 0.0, 0.0, 0.0)], 60, 30,
        View(elev=0, azim=0, zoom=zoom, show_labels=False,
             group=frozenset({0})))
    tinted_cells = [grouped.cell_colour[c] for c in range(grouped.width * grouped.height)
                    if grouped.cell_bits[c]]
    check("(e) grouped cells shift toward GROUP_RGB in step-8 truecolour",
          tinted_cells
          and all(all(ch % 8 == 0 or ch == 255 for ch in col) for col in tinted_cells)
          and any(col[0] > col[1] and col[2] > col[1] for col in tinted_cells),
          f"{tinted_cells[:3]} vs {GROUP_RGB} ({GROUP_TINT})")


def test_an_xtb_and_a_crest_report():
    print("\nan xtb or CREST run's report names its program and, for CREST, its ensemble")

    from chemchi.core.crestlog import CrestState, crest_input
    from chemchi.core.xtblog import XtbState, xtb_input

    now = 1_000_000.0
    P = Path("/nonexistent")

    def report_of(program, stem, state, inp, log=None, liveness=Liveness(False, "process")):  # noqa: PLR0913
        # `Job.refresh`'s derivation, without the disk: a fed state never
        # stat-ed its log, so `has_out` is set by hand.
        job = Job(P, stem, Path("/"), label="x", program=program, log=log)
        job.state = state
        job.input = inp
        job.liveness = liveness
        job.parsed = True
        job.state.has_out = True
        job.status = compute_status(job.state, job.liveness, now)
        job.flags = attention(job.state, job.input, job.status, now)
        job.wall_time_s = job.state.wall_time_s
        return build_report(job, now=now)

    opt_state = XtbState(path=P, stem="xtb")
    feed_text(opt_state, XTB_OPT_LOG)
    opt = report_of("xtb", "xtb", opt_state, xtb_input(opt_state), log="xtb.out")
    check("an xtb report is an xtb run, with its cycles and its one imaginary mode",
          opt.program == "xtb"
          and opt.run_types == ["Opt", "Freq", "VeryTightOpt"]
          and opt.method == "GFN2-xTB ALPB(water)"
          and opt.charge == -1 and opt.mult == 2 and opt.nprocs == 4
          and opt.cycle == 3 and opt.max_cycles == 200
          and opt.energy_eh == -5.085021281017
          and abs(opt.delta_kj_mol - (-39.3825)) < 1e-3
          and opt.imaginary_freqs == [-183.34]
          and opt.conformers is None,
          f"{opt.program} {opt.run_types} {opt.method} {opt.charge} {opt.mult} "
          f"{opt.nprocs} {opt.cycle} {opt.max_cycles} {opt.energy_eh} "
          f"{opt.delta_kj_mol} {opt.imaginary_freqs} {opt.conformers}")

    check("its summary says xtb in the run row",
          summary_plain(opt).split("\n") == [
              "status   finished · 0:01:02",
              "run      xtb · Opt + Freq · VeryTightOpt",
              "level    GFN2-xTB",
              "solvent  ALPB(water)",
              "system   charge -1 · doublet",
              "threads  4",
              "result   converged at cycle 3/200",
              "imag     1 imaginary: -183.3 cm⁻¹",
              "energy   -5.085021 Eh",
              "! 1 imaginary frequency after a minimum search",
          ],
          summary_plain(opt))

    check("show's run line speaks for the program too",
          "xtb · Opt Freq VeryTightOpt  GFN2-xTB ALPB(water)"
          in render_plain(opt).split("\n"),
          render_plain(opt))

    done_state = CrestState(path=P, stem="crest")
    feed_text(done_state, CREST_DONE_LOG)
    done = report_of("crest", "crest", done_state, crest_input(done_state), log="crest.out")
    check("a finished CREST report carries the conformer count and the lowest energy",
          done.program == "crest" and done.conformers == 3
          and done.energy_eh == -12.51234
          and done.energy_label == "lowest conformer"
          and done.run_types == ["Conformers", "NCI"]
          and done._path_summary == "ensemble   3 conformers",
          f"{done.program} {done.conformers} {done.energy_eh} {done.energy_label} "
          f"{done.run_types} {done._path_summary!r}")

    check("its summary names CREST and the ensemble",
          summary_plain(done).split("\n") == [
              "status   finished · 1:02:03",
              "run      CREST · Conformers + NCI",
              "level    GFN2-xTB",
              "solvent  ALPB(water)",
              "system   charge +1 · singlet",
              "threads  8",
              "path     ensemble   3 conformers",
              "energy   -12.512340 Eh (lowest conformer)",
          ],
          summary_plain(done))

    killed_state = CrestState(path=P, stem="crest")
    feed_text(killed_state, CREST_KILLED_LOG)
    killed = report_of("crest", "crest", killed_state, crest_input(killed_state),
                       log="crest.out", liveness=Liveness(True, "process"))
    check("a running CREST report shows the stage it is in",
          killed._path_progress == "MTD iteration 2 · 1/6 MTDs"
          and killed.status == "running",
          f"{killed._path_progress!r} {killed.status}")

    no_log_state = XtbState(path=P, stem="xtb")
    no_log = report_of("xtb", "xtb", no_log_state, None)
    run_row = next(line for line in summary_plain(no_log).split("\n")
                   if line.startswith("run"))
    check("a run with no log says so in the run row",
          run_row == "run      xtb · no log found", run_row)


def test_scans_read_less():
    print("\none process-table read per scan, and discovery remembers what it read")
    import tempfile
    from chemchi.core import discovery, liveness

    calls = []

    def stub():
        calls.append(1)
        return []

    real = liveness._orca_entries
    liveness._orca_entries = stub
    try:
        liveness.ProcessProbe().snapshot()
        check("a process snapshot walks the process table once", len(calls) == 1,
              f"{len(calls)}")
        calls.clear()
        liveness.SlurmProbe()._processes()
        check("a SLURM probe's local fallback walks it once too", len(calls) == 1,
              f"{len(calls)}")
    finally:
        liveness._orca_entries = real

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "job.inp"
        first = b"! B97-3c\n* xyz 0 1\n*\n"
        path.write_bytes(first)
        st = path.stat()
        check("an ORCA input is recognized",
              discovery.looks_like_orca_input(path) is True)
        # Same length as the first write, so the cache key (which holds the
        # size) is the one already remembered.
        path.write_bytes(b"x" * (len(first) - 1) + b"\n")
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        check("its answer is remembered for the same path, inode, size and mtime",
              discovery.looks_like_orca_input(path) is True)
        path.write_text("hello\n")
        check("a changed file is read again",
              discovery.looks_like_orca_input(path) is False)

    names = ["crest.out", "xtbopt.log", "run.xtbopt.log", "slurm-12.out",
             "job.property.txt", "notes.md"]
    answers = [discovery._is_candidate_log(name, set()) for name in names]
    check("the suffix tuple gives the candidate rule the same answers",
          answers == [True, False, False, True, False, False], f"{answers}")


def test_a_ring_shape_is_read():
    print("\nring shapes: the six-rings of the bond graph and the chairs among them")
    from chemchi.core.rings import is_chair, shape_changes, six_rings

    ring = (0, 1, 2, 3, 4, 5)
    check("six_rings reads the one ring in ring order, and the chair is a chair",
          six_rings(RING_CHAIR) == [ring] and is_chair(RING_CHAIR, ring) is True,
          f"{six_rings(RING_CHAIR)} {is_chair(RING_CHAIR, ring)}")
    check("the boat is not a chair", is_chair(RING_BOAT, ring) is False,
          f"{is_chair(RING_BOAT, ring)}")
    check("the chair-to-boat change is named once, and an unchanged ring is not",
          shape_changes(RING_CHAIR, RING_BOAT) == [(ring, True, False)]
          and shape_changes(RING_CHAIR, RING_CHAIR) == [],
          f"{shape_changes(RING_CHAIR, RING_BOAT)} {shape_changes(RING_CHAIR, RING_CHAIR)}")

def test_the_stability_facts_read_the_same_in_any_chunks():
    print("\nthe stability, <S**2> and spin facts of a running job read the same "
          "however its output arrives")
    # A running job is read in whatever pieces it has written, a block cut in
    # two included; only the parser's own record can show that every split
    # gives the facts one line-by-line read gives, so the test reads it.
    from chemchi.core.parser import Parser

    def facts(*chunks, by_line=False):
        parser = Parser(state=JobState(path=Path("/nonexistent")))
        for chunk in chunks:
            if by_line:
                for line in chunk.splitlines():
                    parser.feed_line(line)
            else:
                parser.feed_text(chunk)
        return parser.state.wavefunction

    whole = facts(STABILITY_OUT, by_line=True)
    check("the line-by-line read holds both analyses, <S**2> and both spin blocks",
          [(a.stable, a.lowest_eh, a.energy_eh) for a in whole.analyses]
          == [(False, -0.06, -100.0), (True, 0.03, -100.016)]
          and whole.s2 == 0.7515 and whole.s2_ideal == 0.0
          and whole.spin["mulliken"] == [(0, "O", 0.13), (1, "H", 0.45), (2, "H", -0.74)]
          and whole.spin["loewdin"][2] == (2, "H", -0.6), f"{whole}")
    lines = STABILITY_OUT.splitlines(keepends=True)
    differing = [cut for cut in range(1, len(lines))
                 if facts("".join(lines[:cut]), "".join(lines[cut:])) != whole]
    check("every split into two appended chunks reads the same", differing == [],
          f"cuts {differing}")

    # Without the final-integration line an analysis takes the SCF rows of a
    # job still in its first cycle.
    rows_only = "".join(line for line in lines
                        if not line.startswith("Total energy after final integration"))
    plain = facts(rows_only)
    check("with only SCF rows each analysis takes the last row before it",
          [a.energy_eh for a in plain.analyses] == [-99.999, -100.01],
          f"{[a.energy_eh for a in plain.analyses]}")


def test_parser_cache_xtb_and_discovery_edge_cases():
    print("\nregression: empty xtb scan, in-place cache overwrite, symlink loop in discovery, "
          "unterminated feed_text and short NORMAL MODES row")
    import os, tempfile

    from chemchi.core import cache, xtblog
    from chemchi.core.discovery import Listing
    from chemchi.core.parser import Parser, update_job

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        # #3: empty/missing xtbscan.log must not crash attach_scan
        xs = xtblog.XtbState(path=root, stem="scan")
        xtblog.attach_scan(xs)
        check("attach_scan on missing xtbscan.log leaves scan empty", xs.scan.points == {})

        # #9: in-place overwrite (> job.out, same inode, larger size) invalidates cache
        job_dir = root / "rerun"
        job_dir.mkdir()
        out = job_dir / "job.out"
        out.write_text("FINAL SINGLE POINT ENERGY     -10.0\n", encoding="utf-8")
        old_xdg = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(root / "xdg_cache")
        try:
            p1 = Parser(JobState(path=job_dir, stem="job"))
            update_job(p1)
            saved = cache.save(p1)
            check("cache.save writes an entry", saved)
            with open(out, "w", encoding="utf-8") as handle:
                handle.write("FINAL SINGLE POINT ENERGY     -20.0\n" + "x" * 100 + "\n")
            p2 = Parser(JobState(path=job_dir, stem="job"))
            check("in-place overwrite with same inode and larger size misses cache",
                  not cache.restore(p2))
        finally:
            if old_xdg is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = old_xdg

        # #14: symlink loop in a job directory does not hide the folder
        loop_dir = root / "with_loop"
        loop_dir.mkdir()
        (loop_dir / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
        os.symlink("self_loop", loop_dir / "self_loop")
        refs = Listing(root).refresh()
        check("symlink loop does not hide sibling job.inp",
              any(r.path == loop_dir for r in refs), f"{refs}")

        # #18: feed_text without trailing newline terminates; short NORMAL MODES row does not crash
        p3 = Parser(JobState(path=root, stem="nt"))
        p3.feed_text("FINAL SINGLE POINT ENERGY     -1.25")
        check("feed_text without trailing newline parses without looping",
              p3.state.final_energy == -1.25 and p3.state.lines_seen == 1)
        p4 = Parser(JobState(path=root, stem="short"))
        p4.feed_text(
            "VIBRATIONAL FREQUENCIES\n"
            "  0:     -100.00 cm**-1\n"
            "  1:      200.00 cm**-1\n"
            "  2:      300.00 cm**-1\n\n"
            "NORMAL MODES\n"
            "                  0          1          2\n"
            "      0       0.500000\n\n"
        )
        check("short NORMAL MODES row does not raise IndexError",
              p4.state.modes is None)


BLACK_BOX_TESTS = []

SLOW_TESTS = []

def test_each_convergence_table_is_filed_under_its_own_cycle():
    print("\nan optimisation's convergence table is filed under the cycle that "
          "printed it, cycle 1's included")
    # ORCA's cycle 1 table has no Energy change row; every later one has all
    # five. Each cycle's RMS gradient is its cycle number in thousandths.
    state = JobState(path=Path("/nonexistent"))
    for cycle in (1, 2, 3):
        job_cycle(state, cycle)
        rows = [] if cycle == 1 else [
            f"          Energy change      -0.000{cycle}00000   0.0000050000      NO"]
        rows += [f"          RMS gradient        0.00{cycle}0000000   0.0001000000      NO",
                 "          MAX gradient        0.0090000000   0.0003000000      NO",
                 "          RMS step            0.0100000000   0.0020000000      NO",
                 "          MAX step            0.0500000000   0.0040000000      NO"]
        feed_state(state, "\n".join(rows))
    steps = [(step.cycle, step.rms_grad) for step in state.convergence_history]
    check("three steps, cycles 1-3, each with its own RMS gradient",
          steps == [(1, 0.001), (2, 0.002), (3, 0.003)], f"{steps}")


TESTS = [
    "test_a_multilayer_energy_is_the_total",
    "test_the_stability_facts_read_the_same_in_any_chunks",
    "test_the_parser_reads_thermochemistry_per_temperature",
    "test_a_scan_is_keyed_by_step_and_cycle",
    "test_a_scan_step_stays_on_the_profile_between_its_cycles",
    "test_a_missing_geometry_is_labelled_not_borrowed_silently",
    "test_every_imaginary_frequency_is_kept",
    "test_a_numerical_hessian_reports_its_progress",
    "test_an_incomplete_numerical_hessian_is_flagged",
    "test_the_steps_pane_shows_the_latest_cycle",
    "test_the_input_names_charge_and_multiplicity",
    "test_the_basis_is_the_one_orca_reports",
    "test_the_fast_path_reads_what_the_line_path_reads",
    "test_mayer_bond_orders_are_read",
    "test_bond_orders_map_and_classify",
    "test_xtb_bond_orders_follow_the_namespace",
    "test_normal_modes_are_parsed",
    "test_normal_modes_keep_only_imaginary",
    "test_normal_modes_take_the_last_block",
    "test_every_mode_of_a_final_block_is_kept",
    "test_modes_are_found_and_described",
    "test_measurements_follow_the_iupac_convention",
    "test_mode_offsets_fill_the_whole_structure",
    "test_mode_offsets_map_onto_the_qm_subset",
    "test_mode_offsets_refuse_a_mismatched_mode",
    "test_the_sine_phase_displaces_atoms",
    "test_the_mode_geometry_falls_back_to_an_alternate",
    "test_the_qm_map_needs_indices_that_fit",
    "test_resolve_mode_names_the_structure_a_mode_is_drawn_on",
    "test_whole_system_point_is_the_logs_or_the_files",
    "test_the_representations_are_cpk_vdw_and_wireframe",
    "test_principal_axes_face_a_plane_on",
    "test_the_camera_tumbles_over_the_pole",
    "test_human_bytes_rounds_into_the_next_unit",
    "test_the_view_is_not_mirrored",
    "test_text_mode_draws_the_right_enantiomer",
    "test_the_selection_is_ringed_and_labelled",
    "test_a_group_is_drawn_tinted",
    "test_a_light_background_redraws_the_molecule",
    "test_the_geometry_pane_has_one_home_for_its_visual_facts",
    "test_text_atoms_are_outline_circles_sized_by_radius",
    "test_text_draws_every_atom_as_braille_however_small",
    "test_text_depth_hides_what_lies_behind",
    "test_text_cells_keep_one_atom",
    "test_the_text_fill_inks_every_dot_inside_a_ring",
    "test_every_fill_dot_sits_on_its_atoms_four_step_ladder",
    "test_a_fill_dots_tone_follows_its_own_normal",
    "test_a_ball_of_four_dots_is_still_shaded",
    "test_a_ball_at_the_panes_edge_is_shaded_too",
    "test_a_stretched_cell_keeps_the_light_upper_left",
    "test_the_text_fill_keeps_the_spheres_surface_depth",
    "test_an_atom_crossing_the_edge_fills_its_on_screen_inside",
    "test_the_text_fill_picking_answers_the_atom_drawn",
    "test_the_text_fill_inks_the_dots_it_covers_wherever_the_atom_sits",
    "test_the_text_fill_respects_the_pick_and_the_group",
    "test_every_cell_takes_the_ladder_tone_nearest_its_ink",
    "test_a_ghost_cell_keeps_its_ghosted_mix",
    "test_a_stick_only_cell_keeps_the_sticks_colour",
    "test_lit_atom_ring_shades_by_light_direction",
    "test_cell_space_bayer_dithering_smooths_transitions",
    "test_an_xtb_and_a_crest_report",
    "test_scans_read_less",
    "test_a_ring_shape_is_read",
    "test_each_convergence_table_is_filed_under_its_own_cycle",
    "test_parser_cache_xtb_and_discovery_edge_cases",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(),
                              FAILURES, SLOW_TESTS))
