"""Core operations and job facts: bond rules, selections, edits, drafts,
the job model, xtb and CREST runs, input text, the pair session and the
environment file."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    child_environment,
    run_script,
)
from support.fixtures import (
    summary_plain,
    CREST_CONFORMERS_MORE_XYZ,
    CREST_CONFORMERS_XYZ,
    CREST_DONE_LOG,
    CREST_HEAD,
    CREST_KILLED_LOG,
    CREST_RUNNING_LOG,
    CREST_TOML_OPT_LOG,
    DIMER_QMXTB_INP,
    MEASURED_TS_FREQ_INPUT,
    MOVE_ATOMS,
    SELECT_ATOMS,
    SYNTHETIC_OUTPUT,
    WATER_XYZ,
    XTB_ERROR_LOG,
    XTB_FAIL_LOG,
    XTB_OPT_LOG,
    _MAXITER,
    _OLD,
    _TERMINATED,
    _fed,
    _freq_block,
    _geometry,
    _session_job,
    feed_state,
    job_cycle,
    multilayer_job,
    report_job,
    state_fields,
    feed_line,
    feed_text,
)
import os
import sys
from chemchi.core.job import InputText
from chemchi.core.job import Job
from chemchi.core.report import JobReport
from chemchi.core.parser import JobState
from chemchi.core.liveness import Liveness
from pathlib import Path
from chemchi.core.report import REPORT_SCHEMA
from chemchi.core.status import Status
from chemchi.core.status import attention
from chemchi.core.report import build_report
from chemchi.core.status import compute_status
from chemchi.core.report import geometry_shown
from chemchi.core.report import render_plain
from chemchi.core.report import render_summary_markup
from chemchi.core.report import status_style
from chemchi.core.report import summary_lines

CREST_SEGV_LOG = CREST_HEAD + '''
 ======================================
 |  Multilevel Ensemble Optimization  |
 ======================================
Program received signal SIGSEGV: Segmentation fault - invalid memory reference.

Backtrace for this error:
 recieved SIGTERM, trying to terminate CREST...
'''


CREST_INTERRUPTED_LOG = CREST_HEAD + ''' recieved SIGINT, trying to terminate CREST...
 CREST terminated abnormally.
'''


def _plateau(state, cycles=20, rms=4.5e-4):
    for c in range(1, cycles + 1):
        job_cycle(state, c)
        feed_state(state, f"""
          Energy change      -0.0000038757            0.0000050000      NO
          RMS gradient        {rms if rms else 0.01 / c:.10f}            0.0001000000      NO
          MAX gradient        0.0025000000            0.0003000000      NO
          RMS step            0.0020825435            0.0020000000      NO
          MAX step            0.0192646101            0.0040000000      NO
""")


def _codes(state, inp, liveness, now=1_000_000.0):
    return [f.code for f in report_job(state, inp, liveness, now).flags]


_MULTILAYER_INPUT = """
! QM/XTB r2SCAN-3c OptTS Freq PAL8
%maxcore 4000
%qmmm
  QMAtoms {0:2} end
  Charge_Total -1
  Mult_Total 1
end
* xyz 0 1
*
"""


def test_attention_flags():  # noqa: PLR0915
    print("\nevery attention flag fires on its case and only on it")
    alive, gone, unknown = Liveness(True, "process"), Liveness(False, "process"), Liveness(None, "mtime")
    opt, optts = "! B97-3c Opt Freq\n* xyz 0 1\n*\n", "! B97-3c OptTS Freq\n* xyz 0 1\n*\n"
    plain = "! B97-3c Opt\n* xyz 0 1\n*\n"

    codes = _codes(_fed("ORCA finished by error termination in SCF\n"), opt, gone)
    check("failed", codes == ["failed"], f"{codes}")
    flag = report_job(_fed("ORCA finished by error termination in SCF\n"), opt, gone).flags[0]
    check("and it quotes the error line", "error termination in SCF" in flag.message, flag.message)
    check("stopped", _codes(_fed("x\n"), opt, gone) == ["stopped"])
    check("not stopped while alive", _codes(_fed("x\n"), opt, alive) == [])

    state = JobState(path=Path("/nonexistent"))
    _plateau(state)
    check("a plateaued live Job carries no flags",
          _codes(state, opt, alive) == [], f"{_codes(state, opt, alive)}")

    check("quiet", _codes(_fed("x\n", mtime_age=_OLD), opt, unknown) == ["quiet"])
    check("not quiet while fresh", _codes(_fed("x\n", mtime_age=5), opt, unknown) == [])

    state = _fed(f"{_MAXITER}\n{_TERMINATED}")
    check("opt_not_converged", _codes(state, plain, gone) == ["opt_not_converged"],
          f"{_codes(state, plain, gone)}")
    state = _fed(f"      ***        THE OPTIMIZATION HAS CONVERGED     ***\n{_TERMINATED}")
    check("a converged optimization has none", _codes(state, plain, gone) == [])
    state = _fed(f"""
         *               RELAXED SURFACE SCAN STEP   4               *
         *************************************************************
{_MAXITER}
         *               RELAXED SURFACE SCAN STEP   5               *
         *************************************************************
      ***        THE OPTIMIZATION HAS CONVERGED     ***
{_TERMINATED}""")
    job = report_job(state, plain, gone)
    check("a scan step that hit MaxIter is flagged though later steps converged",
          [f.code for f in job.flags] == ["opt_not_converged"] and "step 4" in job.flags[0].message,
          f"{[(f.code, f.message) for f in job.flags]}")

    running_ts = "        Hessian has     2 negative eigenvalues\n"
    check("ts_hessian", _codes(_fed(running_ts), optts, alive) == ["ts_hessian"])
    check("a TS Hessian with one negative eigenvalue has none",
          _codes(_fed("        Hessian has     1 negative eigenvalue\n"), optts, alive) == [])
    check("a minimum search's Hessian is not a TS's business", _codes(_fed(running_ts), opt, alive) == [])
    ended = _fed(f"{running_ts}{_MAXITER}\n{_TERMINATED}")
    check("a TS search that ended at MaxIter with no final frequencies is judged by its Hessian",
          _codes(ended, optts, gone) == ["opt_not_converged", "ts_hessian", "freq_missing"],
          f"{_codes(ended, optts, gone)}")
    judged = _fed(f"{running_ts}      ***        THE OPTIMIZATION HAS CONVERGED     ***\n"
                  f"{_freq_block([0.0, -300.0, 50.0])}\n{_TERMINATED}")
    check("but a final frequency block supersedes the Hessian", _codes(judged, optts, gone) == [])

    two = _fed(f"{_freq_block([0.0, -300.0, -20.0, 50.0])}\n{_TERMINATED}")
    one = _fed(f"{_freq_block([0.0, -300.0, 50.0])}\n{_TERMINATED}")
    none = _fed(f"{_freq_block([0.0, 50.0])}\n{_TERMINATED}")
    check("ts_imaginary", _codes(two, optts, gone) == ["ts_imaginary"], f"{_codes(two, optts, gone)}")
    check("a TS with exactly one imaginary mode has none", _codes(one, optts, gone) == [])
    check("a TS with none is flagged", _codes(none, optts, gone) == ["ts_imaginary"])
    check("minimum_imaginary", _codes(one, opt, gone) == ["minimum_imaginary"])
    check("a minimum with none has none", _codes(none, opt, gone) == [])
    check("a small imaginary mode is not excused",
          _codes(_fed(f"{_freq_block([-5.0, 50.0])}\n{_TERMINATED}"), opt, gone) == ["minimum_imaginary"])
    check("without a readable input, no run-type flags", _codes(two, None, gone) == [])
    state = JobState(path=Path("/nonexistent"))
    job_cycle(state, 1)
    feed_state(state, _freq_block([-300.0, -40.0, -20.0, 50.0]))
    job_cycle(state, 2)
    state.has_out = True
    check("an intermediate Hessian's frequencies are not flagged", _codes(state, optts, gone) == ["stopped"],
          f"{_codes(state, optts, gone)}")
    check("and are labelled with their cycle", state.freq_cycle == 1 and not state.freqs_final
          and "Hessian at cycle 1" in render_plain(build_report(report_job(state, optts, gone))))

    check("qm2_errors", _codes(_fed(f"There was an error in the QM2 calculation\n{_TERMINATED}"), plain, gone)
          == ["qm2_errors"])
    scan_head = "There will be   3 constrained geometry optimizations.\n"
    step = "         *               RELAXED SURFACE SCAN STEP   {}               *\n"
    short = _fed(scan_head + step.format(1) + _TERMINATED)
    whole = _fed(scan_head + step.format(1) + step.format(2) + step.format(3) + _TERMINATED)
    check("scan_incomplete: a scan that terminated normally short of its last step",
          _codes(short, plain, gone) == ["scan_incomplete"], f"{_codes(short, plain, gone)}")
    check("a scan that reached its last step has none", _codes(whole, plain, gone) == [])
    check("a clean finished optimization has no flags at all",
          _codes(_fed(f"      ***        THE OPTIMIZATION HAS CONVERGED     ***\n{_freq_block([0.0, 40.0])}\n{_TERMINATED}"),
                 opt, gone) == [])


def test_a_finished_freq_job_with_no_result_is_flagged():
    print("\na finished job that asked for frequencies and produced none says so")
    alive, gone = Liveness(True, "process"), Liveness(False, "process")
    opt_freq = "! B97-3c Opt Freq\n* xyz 0 1\n*\n"
    state = _fed(f"        Hessian has     1 negative eigenvalue\n"
                 f"      *** OPTIMIZATION RUN DONE ***\n{_TERMINATED}")
    job = report_job(state, MEASURED_TS_FREQ_INPUT, gone)
    check("the measured shape: a finished OptTS Freq with no frequency block",
          [f.code for f in job.flags] == ["freq_missing"],
          f"{[(f.code, f.message) for f in job.flags]}")
    message = job.flags[0].message if job.flags else ""
    check("the message says the negative-eigenvalue count is the optimizer's, not a result",
          "negative-eigenvalue count is the optimizer's" in message
          and "not a frequency result" in message, message or f"{[f.code for f in job.flags]}")

    anfreq = "! B97-3c ANFREQ\n* xyz 0 1\n*\n"
    check("a finished ANFREQ job with no frequency block is flagged too",
          _codes(state, anfreq, gone) == ["freq_missing"], f"{_codes(state, anfreq, gone)}")

    plain = _codes(state, "! B97-3c OptTS\n* xyz 0 1\n*\n", gone)
    check("a plain OptTS that did not ask for frequencies raises nothing",
          plain == [], f"{plain}")

    finished = _fed(f"      ***        THE OPTIMIZATION HAS CONVERGED     ***\n"
                    f"{_freq_block([0.0, 40.0])}\n{_TERMINATED}")
    check("a finished Opt Freq with a final frequency block raises nothing",
          _codes(finished, opt_freq, gone) == [], f"{_codes(finished, opt_freq, gone)}")

    mid = JobState(path=Path("/nonexistent"))
    job_cycle(mid, 1)
    feed_state(mid, _freq_block([0.0, -300.0, 50.0]))
    job_cycle(mid, 2)
    feed_state(mid, _TERMINATED)
    mid.has_out, mid.mtime = True, 1_000_000.0
    check("a frequency block computed mid-optimization is not a result: the flag stays on",
          _codes(mid, opt_freq, gone) == ["freq_missing"], f"{_codes(mid, opt_freq, gone)}")
    feed_state(mid, "      ***        THE OPTIMIZATION HAS CONVERGED     ***")
    feed_state(mid, _freq_block([0.0, 50.0]))
    check("an intermediate block and a final one is a result: no flag",
          _codes(mid, opt_freq, gone) == [], f"{_codes(mid, opt_freq, gone)}")

    running = _fed("x\n")
    check("a running Freq job is not judged before it ends",
          _codes(running, opt_freq, alive) == [], f"{_codes(running, opt_freq, alive)}")
    stopped = _fed("x\n")
    check("a stopped Freq job says only that it stopped",
          _codes(stopped, opt_freq, gone) == ["stopped"], f"{_codes(stopped, opt_freq, gone)}")
    failed = _fed("ORCA finished by error termination in SCF\n")
    check("a failed Freq job says only that it failed",
          _codes(failed, opt_freq, gone) == ["failed"], f"{_codes(failed, opt_freq, gone)}")

    from chemchi.core.dispatch import new_parser
    for program in ("xtb", "crest"):
        other = new_parser(Path("/nonexistent"), "x", program=program).state
        other.has_out, other.normal_completion = True, True
        check(f"a finished {program} run never carries an ORCA flag",
              _codes(other, opt_freq, gone) == [], f"{_codes(other, opt_freq, gone)}")

    incomplete = _fed("ORCA NUMERICAL FREQUENCIES\n"
                      "WARNING: It seems that the Numerical calculation ISN'T COMPLETE!\n"
                      f"{_TERMINATED}")
    numfreq = "! B97-3c NumFreq\n* xyz 0 1\n*\n"
    check("an incomplete numerical Hessian raises hessian_incomplete, not freq_missing",
          _codes(incomplete, numfreq, gone) == ["hessian_incomplete"],
          f"{_codes(incomplete, numfreq, gone)}")


def test_orca_says_why_it_converged():
    print("\nwhen ORCA converges on its relaxed rule, the report names which one")
    B = "         *              GEOMETRY OPTIMIZATION CYCLE   5            *"
    B6 = "         *              GEOMETRY OPTIMIZATION CYCLE   6            *"
    H = "      ***        THE OPTIMIZATION HAS CONVERGED     ***"

    first = JobState(path=Path("/nonexistent"), stem="job")
    feed_state(first, B)
    feed_state(first, "       The step convergence is overachieved with ")
    feed_state(first, H)
    check("the step overachievement is named",
          first.opt_converged_reason == "step overachieved", f"{first.opt_converged_reason}")

    state = JobState(path=Path("/nonexistent"), stem="job")
    feed_state(state, B)
    feed_state(state, "       Everything but the energy has converged. However, the energy")
    feed_state(state, H)
    check("the energy-only convergence is named",
          state.opt_converged_reason == "energy nearly converged", f"{state.opt_converged_reason}")

    state = JobState(path=Path("/nonexistent"), stem="job")
    feed_state(state, B)
    feed_state(state, "       The gradient convergence is overachieved with ")
    feed_state(state, H)
    check("the gradient overachievement is named",
          state.opt_converged_reason == "gradient overachieved", f"{state.opt_converged_reason}")

    state = JobState(path=Path("/nonexistent"), stem="job")
    feed_state(state, B)
    feed_state(state, "       The step convergence is overachieved with ")
    feed_state(state, B6)
    feed_state(state, H)
    check("a reason from an earlier cycle is not carried over",
          state.opt_converged is True and state.opt_converged_reason is None,
          f"{state.opt_converged} {state.opt_converged_reason}")

    report = build_report(report_job(first, "! B97-3c Opt\n* xyz 0 1\n*\n",
                                      Liveness(False, "process")))
    check("the text report names the rule",
          "optimization converged (on ORCA's relaxed rule: step overachieved)" in render_plain(report))
    check("and the JSON contract does not change", not any("reason" in k for k in report.to_dict()))


def test_the_summary_rows():
    print("\nthe summary rows label what the job is, one fact per line")
    from rich.text import Text

    # Built by hand, every field given: the plain lines below are the
    # plan's hand-derived ones, so a change in `summary_lines` that reshuffles
    # or drops a row has to be meant.
    finished = JobReport(
        schema=REPORT_SCHEMA, label="computational/x/ts/optts_bridge",
        path="/roots/x/ts/optts_bridge/optts_bridge.out", stem="optts_bridge",
        run_types=["OptTS", "Freq", "TightOpt"],
        method="QM/XTB B97-3c ddCOSMO(Water) TightSCF", basis="def2-mTZVP",
        charge=0, mult=1, layers={"total": {"charge": 0, "mult": 1}}, multilayer=True,
        n_atoms=137, n_qm_atoms=21, nprocs=None, maxcore_mb=None,
        status="finished", liveness_source=None, sched_id=None,
        cycle=88, max_cycles=400, scan_step=None, scan_total=None, scan_coordinate=None,
        wall_time_s=4598, last_output_age_s=670000, opt_converged=True,
        opt_maxiter_reached=False, hessian_done=None, hessian_total=None,
        criteria=None, negative_eigenvalues=None,
        imaginary_freqs=[-490.3, -9.8], freq_cycle=None, energy_eh=-1011.288478,
        energy_label="QM/QM2", delta_kj_mol=None, scan_max_kj_mol=None, scan_max_at=None,
        qm2_errors=0, crash_lines=[],
        attention=[{"code": "ts_imaginary",
                    "message": "2 imaginary frequencies (a TS wants 1)"}],
        _input_read=True, _liveness_note=None, _converged_reason="gradient overachieved",
        _path_summary=None, _path_progress=None,
    )
    running = JobReport(
        schema=REPORT_SCHEMA, label="a/b/c", path="/roots/a/b/c/job.out", stem="job",
        run_types=["Opt"], method="B97-3c", basis=None, charge=0, mult=1,
        layers={}, multilayer=False, n_atoms=3, n_qm_atoms=None,
        nprocs=None, maxcore_mb=None, status="running", liveness_source=None, sched_id=None,
        cycle=6, max_cycles=200, scan_step=None, scan_total=None, scan_coordinate=None,
        wall_time_s=723, last_output_age_s=4, opt_converged=False,
        opt_maxiter_reached=False, hessian_done=None, hessian_total=None,
        criteria=None, negative_eigenvalues=None,
        imaginary_freqs=None, freq_cycle=None, energy_eh=-76.1, energy_label=None,
        delta_kj_mol=None, scan_max_kj_mol=None, scan_max_at=None, qm2_errors=0,
        crash_lines=[], attention=[],
        _input_read=True, _liveness_note=None, _converged_reason=None,
        _path_summary=None, _path_progress=None,
    )

    finished_plain = [
        "status   finished · 1:16:38",
        "run      OptTS + Freq · TightOpt",
        "level    QM/XTB · B97-3c / def2-mTZVP",
        "solvent  ddCOSMO(Water)",
        "system   137 atoms · charge 0 · singlet",
        "QM       21 atoms · charge 0 · singlet",
        "result   converged at cycle 88/400 (relaxed rule)",
        "imag     2 imaginary: -490.3, -9.8 cm⁻¹",
        "energy   -1011.288478 Eh (QM/QM2)",
        "! 2 imaginary frequencies (a TS wants 1)",
    ]
    running_plain = [
        "status   running · 0:12:03 · output <1 min ago",
        "run      Opt",
        "level    B97-3c",
        "system   3 atoms · charge 0 · singlet",
        "progress cycle 6/200",
        "energy   -76.100000 Eh",
    ]
    check("a finished multilayer job renders its 10 rows exactly",
          summary_plain(finished).split("\n") == finished_plain,
          summary_plain(finished))
    check("a running job renders its 6 rows exactly",
          summary_plain(running).split("\n") == running_plain,
          summary_plain(running))

    both = [(finished, finished_plain), (running, running_plain)]
    stripped, status_styles = [], []
    for report, _ in both:
        markup = render_summary_markup(report).split("\n")
        stripped.append([Text.from_markup(line).plain for line in markup])
        status_styles.append([str(span.style) for span in Text.from_markup(markup[0]).spans])
    check("and the markup strips back to the plain rows, with the status styled",
          stripped == [plain for _, plain in both]
          and all(status_style(report) in styles
                  for (report, _), styles in zip(both, status_styles)),
          f"{stripped} / {status_styles}")


def test_the_summary_and_show_report_hessian_progress():
    print("\na numerical Hessian's gradient count is in the summary and in show")
    import dataclasses

    report = JobReport(
        schema=REPORT_SCHEMA, label="a/b/freq", path="/roots/a/b/freq/job.out", stem="job",
        run_types=["NumFreq"], method="B97-3c", basis=None, charge=0, mult=1,
        layers={}, multilayer=False, n_atoms=3, n_qm_atoms=None,
        nprocs=None, maxcore_mb=None, status="running", liveness_source="process", sched_id=None,
        cycle=None, max_cycles=None, scan_step=None, scan_total=None, scan_coordinate=None,
        wall_time_s=300, last_output_age_s=2, opt_converged=False, opt_maxiter_reached=False,
        hessian_done=250, hessian_total=822,
        criteria=None, negative_eigenvalues=None, imaginary_freqs=None, freq_cycle=None,
        energy_eh=None, energy_label=None, delta_kj_mol=None, scan_max_kj_mol=None,
        scan_max_at=None, qm2_errors=0, crash_lines=[], attention=[],
        _input_read=True, _liveness_note=None, _converged_reason=None,
        _path_summary=None, _path_progress=None,
    )
    check("the summary has a hessian row",
          "hessian  250/822 gradients" in summary_plain(report).split("\n"),
          summary_plain(report))
    check("and show prints the same fact",
          "Hessian    250/822 gradients" in render_plain(report).split("\n"),
          render_plain(report))
    empty = dataclasses.replace(report, hessian_done=None, hessian_total=None)
    check("with no numerical Hessian neither renders a gradients line",
          not any("gradients" in line for line in summary_plain(empty).split("\n"))
          and not any("gradients" in line for line in render_plain(empty).split("\n")),
          summary_plain(empty))


def test_a_scan_summary_names_the_step_not_the_cycle():
    print("\na finished scan's result row names the scan step, not the last step's cycle")
    import dataclasses

    # The real case: a 15-step relaxed scan whose last step converged at its
    # own cycle 27. "converged at cycle 27/200" read as if the whole job had.
    scan = JobReport(
        schema=REPORT_SCHEMA, label="x/scan_anion", path="/roots/x/scan_anion/job.out",
        stem="job", run_types=["Opt", "Scan", "TightOpt"], method="B97-3c", basis=None,
        charge=-1, mult=1, layers={}, multilayer=False, n_atoms=17, n_qm_atoms=None,
        nprocs=None, maxcore_mb=None, status="finished", liveness_source=None,
        sched_id=None, cycle=27, max_cycles=200, scan_step=15, scan_total=15,
        scan_coordinate=None, wall_time_s=3510, last_output_age_s=None,
        opt_converged=True, opt_maxiter_reached=False,
        hessian_done=None, hessian_total=None, criteria=None,
        negative_eigenvalues=None, imaginary_freqs=None, freq_cycle=None,
        energy_eh=None, energy_label=None, delta_kj_mol=None, scan_max_kj_mol=None,
        scan_max_at=None, qm2_errors=0, crash_lines=[], attention=[],
        _converged_reason="gradient overachieved",
    )
    rows = [line for line in summary_plain(scan).split("\n")
            if line.startswith("result")]
    stopped = dataclasses.replace(scan, status="stopped", scan_step=4, opt_converged=False)
    stopped_rows = [line for line in summary_plain(stopped).split("\n")
                    if line.startswith("result")]
    check("the result is the scan step, with the last step's convergence after it",
          rows == ["result   scan step 15/15 · last step converged"]
          and stopped_rows == ["result   scan step 4/15"],
          f"{rows} {stopped_rows}")


def test_report_keys_are_stable():
    print("\nthe report's JSON keys are a contract")
    keys = set(build_report(report_job(JobState(path=Path("/nonexistent")), None,
                                        Liveness(False, "process"))).to_dict())
    expected = {
        "schema", "label", "path", "stem", "program", "conformers",
        "run_types", "method", "basis", "charge", "mult", "layers", "multilayer",
        "n_atoms", "n_qm_atoms", "nprocs", "maxcore_mb",
        "status", "liveness_source", "sched_id", "cycle", "max_cycles",
        "scan_step", "scan_total", "scan_coordinate", "wall_time_s", "last_output_age_s",
        "opt_converged", "opt_maxiter_reached",
        "hessian_done", "hessian_total", "hessian_incomplete",
        "xtbexe_set",
        "criteria", "negative_eigenvalues", "imaginary_freqs", "freq_cycle", "energy_eh", "energy_label",
        "delta_kj_mol", "scan_max_kj_mol", "scan_max_at", "qm2_errors", "crash_lines", "attention",
        "phase",
    }
    check(f"the key set of schema {REPORT_SCHEMA} is unchanged (change it deliberately: "
          "bump REPORT_SCHEMA and edit this set)", keys == expected,
          f"added {sorted(keys - expected)}, removed {sorted(expected - keys)}")
    check("and the schema is in the document", REPORT_SCHEMA == 7)


def test_the_last_result_file_orca_names_wins():
    print("\nthe last file an ORCA job says it saved wins")
    state = JobState(path=Path("/nonexistent"))
    feed_state(state, "All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz")
    check("an ORCA-DOCKER pose set is read from its saved-to line",
          state.result_geometry_file == "job.docker.struc1.all.optimized.xyz",
          f"{state.result_geometry_file}")

    state = JobState(path=Path("/nonexistent"))
    feed_state(state, """
All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz
All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz
Docked structures saved to    job.docker.xyz
""")
    check("the last saved-to line wins, so the docked complex is read",
          state.result_geometry_file == "job.docker.xyz",
          f"{state.result_geometry_file}")

    state = JobState(path=Path("/nonexistent"))
    feed_state(state, """
All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz
All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz
LOWEST INTERACTION ENERGY: -14.621521 kcal/mol (structure 1)
Docked structures saved to    job.docker.xyz
""")
    check("the optimized pose set is kept beside the docked complex",
          state.docker.poses_file == "job.docker.struc1.all.optimized.xyz"
          and state.result_geometry_file == "job.docker.xyz",
          f"{state.docker.poses_file} {state.result_geometry_file}")
    check("the lowest interaction energy and ORCA's structure number are read",
          state.docker.lowest_ie_kcal == -14.621521 and state.docker.lowest_structure == 1,
          f"{state.docker.lowest_ie_kcal} {state.docker.lowest_structure}")

    state = JobState(path=Path("/nonexistent"))
    feed_state(state, "Final structured saved to        :             job.solvator.xyz")
    check("SOLVATOR's line is unchanged",
          state.result_geometry_file == "job.solvator.xyz",
          f"{state.result_geometry_file}")


def test_a_job_that_prints_no_geometry_shows_the_one_it_wrote():
    print("\na job that prints no coordinates shows the file it wrote, or its input, and says which")
    import os
    import tempfile
    from chemchi.core.report import describe_point

    def xyz(path, atoms):
        path.write_text(f"{len(atoms)}\ncomment\n" + "".join(f"{e} {x} 0.0 0.0\n" for e, x in atoms))

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text("! XTB ALPB(Water) SOLVATOR\n* xyzfile 0 1 start.xyz\n")
        xyz(d / "start.xyz", [("O", 0.0), ("H", 0.96), ("H", -0.24)])
        xyz(d / "job.solvator.xyz", [("O", 0.0), ("H", 0.96), ("H", -0.24), ("O", 3.0), ("H", 3.9), ("H", 2.7)])
        # What SOLVATOR prints: no coordinate block, one line naming the file.
        (d / "job.out").write_text("                       * ORCA Solvator *\n"
                                   "Final structured saved to        :             job.solvator.xyz\n"
                                   "		****ORCA-SOLVATOR TERMINATED NORMALLY****\n"
                                   f"{_TERMINATED}\n")
        job = Job(d, "job", d.parent)
        gone = Liveness(False, "process")
        job.refresh(gone)
        atoms, shown = geometry_shown(job, None)
        check("the file the log names is drawn", len(atoms) == 6 and describe_point(shown) == "job.solvator.xyz",
              f"{len(atoms)} {describe_point(shown)!r}")
        check("and counted in the summary", build_report(job).n_atoms == 6)
        first = job.file_geometry
        job.refresh(gone)
        check("an unchanged file is the same object, so the pane does not redraw",
              job.file_geometry is first)

        os.remove(d / "job.solvator.xyz")
        job.refresh(gone)
        atoms, shown = geometry_shown(job, None)
        check("without it, the input's *xyzfile, named as the input",
              len(atoms) == 3 and describe_point(shown) == "input geometry, start.xyz", describe_point(shown))

        (d / "job.inp").write_text("! XTB SP\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\n*\n")
        job.refresh(gone)
        atoms, shown = geometry_shown(job, None)
        check("an inline * xyz block is the input geometry too",
              len(atoms) == 2 and describe_point(shown) == "input geometry", describe_point(shown))

        with open(d / "job.out", "a") as f:
            f.write("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
                    "  O      0.000000    0.000000    0.000000\n\n")
        job.refresh(gone)
        atoms, shown = geometry_shown(job, None)
        check("a printed geometry always wins", len(atoms) == 1 and job.file_geometry is None
              and not describe_point(shown).startswith("input"), f"{len(atoms)} {describe_point(shown)!r}")


def test_a_subsystem_geometry_is_shown_as_the_whole_system():
    print("\na multilayer log's subsystem geometry is shown as the whole system")
    import tempfile
    from chemchi.core.report import describe_point

    gone = Liveness(False, "process")
    with tempfile.TemporaryDirectory() as tmp:
        d = multilayer_job(Path(tmp))
        job = Job(d, "job", d.parent)
        job.refresh(gone)
        check("a multilayer job whose log printed only its QM block is partial",
              job.geometry_is_partial() is True, f"{job.geometry_is_partial()}")
        check("its whole system is read from the input *xyzfile, named as the input",
              len(job.file_geometry.atoms) == 8
              and job.file_geometry.source == "input geometry, start.xyz",
              f"{len(job.file_geometry.atoms)} {job.file_geometry.source!r}")

        atoms, shown = geometry_shown(job, None)
        check("following the job shows the whole system too",
              len(atoms) == 8 and describe_point(shown) == "input geometry, start.xyz",
              f"{len(atoms)} {describe_point(shown)!r}")
        check("so does an explicitly selected printed point",
              len(geometry_shown(job, job.state.points[0])[0]) == 8,
              f"{len(geometry_shown(job, job.state.points[0])[0])}")

        plain = Path(tmp) / "plain"
        plain.mkdir()
        (plain / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\n*\n")
        (plain / "job.out").write_text(
            "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
            "  O      0.000000    0.000000    0.000000\n"
            "\n"
            "                             ****ORCA TERMINATED NORMALLY****\n")
        job2 = Job(plain, "job", plain.parent)
        job2.refresh(gone)
        check("a job with no QM region is not partial, and its printed block wins",
              job2.geometry_is_partial() is False
              and len(geometry_shown(job2, None)[0]) == 1,
              f"{job2.geometry_is_partial()} {len(geometry_shown(job2, None)[0])}")


def test_the_summary_counts_the_whole_system():
    print("\nthe summary counts the whole system, not only the block the log printed")
    import tempfile
    from chemchi.core.geometry import xyz_atom_count

    def xyz(path, n):
        path.write_text(f"{n}\nc\n" + "".join(f"C {i * 1.5} 0.0 0.0\n" for i in range(n)))

    gone = Liveness(False, "process")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text(
            "! QM/XTB r2SCAN-3c Opt PAL8\n%maxcore 4000\n%qmmm\n"
            "  QMAtoms {0:2} end\n  Charge_Total 0\n  Mult_Total 1\nend\n"
            "* xyzfile 0 1 start.xyz\n")
        out = ("QM1 Subsystem                    ...  0 1 2\n"
               "CARTESIAN COORDINATES (ANGSTROEM)\n"
               "---------------------------------\n"
               "  O      0.000000    0.000000    0.000000\n"
               "  H      0.960000    0.000000    0.000000\n"
               "  H     -0.240000    0.930000    0.000000\n"
               "\n"
               "                             ****ORCA TERMINATED NORMALLY****\n")
        (d / "job.out").write_text(out)
        xyz(d / "start.xyz", 8)
        job = Job(d, "job", d.parent)
        job.refresh(gone)
        report = build_report(job)

        check("the input *xyzfile's own count is taken over the printed QM block",
              report.n_atoms == 8, f"{report.n_atoms}")
        check("while the QM count stays the log's", report.n_qm_atoms == 3)
        check("so the summary says both", "(3 of 8 atoms)" in render_plain(report))

        xyz(d / "start.xyz", 10)
        job.refresh(gone)
        check("a rewritten input file is re-read, not served from the cache",
              build_report(job).n_atoms == 10)

        (d / "hello.xyz").write_text("hello\n")
        (d / "zero.xyz").write_text("0\n")
        check("the count is the first line alone, and only when it names an atom",
              xyz_atom_count(d / "start.xyz") == 10
              and xyz_atom_count(d / "missing.xyz") is None
              and xyz_atom_count(d / "hello.xyz") is None
              and xyz_atom_count(d / "zero.xyz") is None)

        d2 = d / "second"
        d2.mkdir()
        (d2 / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\n*\n")
        (d2 / "job.out").write_text(out.split("\n", 1)[1])
        job2 = Job(d2, "job", d2.parent)
        job2.refresh(gone)
        check("a log that prints the whole system still beats the input's one atom",
              build_report(job2).n_atoms == 3, f"{build_report(job2).n_atoms}")


def test_an_input_names_its_qm_region():
    print("\nan input names the QM region the pane draws before the output does")
    import tempfile

    gone = Liveness(None, "mtime")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text(DIMER_QMXTB_INP)
        job = Job(d, "job", d.parent)
        job.refresh(gone)
        check("the input's last QMAtoms group is the region",
              job.qm_region() == {0, 1, 2}, f"{job.qm_region()}")
        first = job.qm_region()
        job.refresh(gone)
        check("an unchanged input keeps the same set object, so the pane does not redraw",
              job.qm_region() is first)

        check("and the QM count reaches the report",
              build_report(job).n_qm_atoms == 3, f"{build_report(job).n_qm_atoms}")

        (d / "job.inp").write_text(DIMER_QMXTB_INP.replace(
            "%qmmm\n  QMAtoms {0:2} end\n  ActiveAtoms {0:5} end\n"
            "  Charge_Total 0\n  Mult_Total 1\nend\n", ""))
        job.refresh(gone)
        check("an input without a %qmmm block names no QM region",
              job.qm_region() is None, f"{job.qm_region()}")


def test_the_summary_shows_the_input():
    print("\nthe summary shows the frozen atoms, coordinates and resources the input sets up")
    import tempfile

    gone = Liveness(None, "mtime")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text(DIMER_QMXTB_INP)
        job = Job(d, "job", d.parent)
        job.refresh(gone)
        expected = ("status   not run · -\n"
                    "run      Opt\n"
                    "level    QM/XTB · B97-3c\n"
                    "system   6 atoms · charge 0 · singlet\n"
                    "QM       3 atoms · charge 0 · singlet\n"
                    "frozen   3 atoms\n"
                    "coords   xyz\n"
                    "procs    4 · 2000 MB/core")
        shown = summary_plain(build_report(job))
        check("an input-only job's summary is the input's own setup",
              shown == expected, f"{shown!r}")

        (d / "job.out").write_text("")
        job.refresh(gone)
        keys = [key for key, _ in summary_lines(build_report(job))]
        check("once a log exists, the resources row stays and the regions row is gone",
              "procs" in keys and "regions" not in keys and not {"frozen", "coords"} & set(keys),
              f"{keys} (status {job.status.value})")


def test_a_crest_run_says_its_progress_once():
    print("\na live CREST run says its stage once, not in both the path and progress rows")
    from chemchi.core.crestlog import CrestState, crest_input

    P = Path("/nonexistent")
    state = CrestState(path=P, stem="crest")
    feed_text(state, CREST_KILLED_LOG)
    job = Job(P, "crest", Path("/"), label="x", program="crest", log="crest.out")
    job.state = state
    job.input = crest_input(state)
    job.liveness = Liveness(True, "process")
    job.parsed = True
    state.has_out = True
    job.status = compute_status(state, job.liveness, None)
    job.flags = attention(state, job.input, job.status, None)
    job.wall_time_s = state.wall_time_s
    report = build_report(job)
    keys = [key for key, _ in summary_lines(report)]
    check("a live CREST run has a path row and no repeated progress row",
          report._path_progress is not None
          and report._path_progress in (report._path_summary or "")
          and "path" in keys and "progress" not in keys,
          f"{keys} from {report._path_summary!r} and {report._path_progress!r}")


def test_the_steer_files_name_one_live_tui():
    print("\nthe steer files name the one live TUI on this host")
    import subprocess
    import tempfile
    from chemchi.core import steer
    from chemchi.core.geometry import FileGeometry
    from chemchi.core.parser import GeometryPoint
    from chemchi.core.paths import PathPoint

    saved = {name: os.environ.get(name) for name in ("XDG_STATE_HOME", "HOME")}
    try:
        dead = subprocess.Popen([sys.executable, "-c", "pass"], env=child_environment())
        dead.wait()
        dead = dead.pid
        me, parent = os.getpid(), os.getppid()
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as home:
            os.environ["XDG_STATE_HOME"] = tmp
            under_xdg = steer.state_dir() == Path(tmp) / "chemchi"
            os.environ["XDG_STATE_HOME"] = ""
            os.environ["HOME"] = home
            check("the state directory follows XDG_STATE_HOME, falling back to ~/.local/state",
                  under_xdg and steer.state_dir() == Path(home) / ".local" / "state" / "chemchi",
                  f"{under_xdg} {steer.state_dir()}")

            os.environ["XDG_STATE_HOME"] = tmp
            p = steer.state_dir() / "probe.json"
            steer.write_json(p, {"a": 1})
            check("a document round-trips atomically, with no temporary file left",
                  steer.read_json(p) == {"a": 1} and sorted(os.listdir(p.parent)) == [p.name],
                  f"{sorted(os.listdir(p.parent))}")

            bad = steer.state_dir() / "bad.json"
            bad.write_text("not json")
            array = steer.state_dir() / "array.json"
            array.write_text("[1]")
            check("a malformed, non-object or missing file reads as None",
                  steer.read_json(bad) is None and steer.read_json(array) is None
                  and steer.read_json(steer.state_dir() / "missing.json") is None)

            check("a live pid answers alive, a finished one does not",
                  steer.alive(me) is True and steer.alive(dead) is False)

            steer.write_json(steer.view_path(me), {"pid": me, "updated_unix_s": 100.0})
            steer.write_json(steer.view_path(parent), {"pid": parent, "updated_unix_s": 200.0})
            steer.write_json(steer.view_path(dead), {"pid": dead, "updated_unix_s": 300.0})
            otherhost = steer.state_dir() / f"view-otherhost-{me}.json"
            steer.write_json(otherhost, {"pid": me, "updated_unix_s": 400.0})
            pids = [doc["pid"] for doc in steer.live_views()]
            check("only this host's live views count, the newest first",
                  pids == [parent, me] and steer.current_view()["pid"] == parent, f"{pids}")

            steer.write_json(steer.focus_path(me), {"id": "x"})
            check("a focus request is claimed by rename, so exactly one reader gets it",
                  steer.take_focus(me) == {"id": "x"}
                  and steer.focus_path(me).exists() is False
                  and steer.take_focus(me) is None)

            steer.write_json(steer.focus_path(dead), {})
            check("remove_stale takes a dead pid's two files and leaves the live ones",
                  steer.remove_stale() == 2
                  and not steer.view_path(dead).exists()
                  and not steer.focus_path(dead).exists()
                  and steer.view_path(me).exists()
                  and steer.view_path(parent).exists()
                  and otherhost.exists())

            irc = PathPoint(kind="irc", index=-2, label="IRC backward 1",
                            energy=None, de_kj_mol=0.0, atoms=[])
            scan = GeometryPoint(scan_step=3, cycle=7)
            check("geometry_address uses geom's own flags for what the pane shows",
                  steer.geometry_address(irc, False) == ["--point", "-2"]
                  and steer.geometry_address(scan, False) == ["--step", "3", "--cycle", "7"]
                  and steer.geometry_address(scan, True) == []
                  and steer.geometry_address(GeometryPoint(scan_step=None, cycle=4), False)
                  == ["--cycle", "4"]
                  and steer.geometry_address(FileGeometry([], "input geometry"), False) == []
                  and steer.geometry_address(None, False) == [])
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def test_steering_writes_a_focus_request():
    print("\nthe steering module writes a focus request beside the code that takes one")
    import tempfile
    from chemchi.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["XDG_STATE_HOME"] = tmp
            view = {"pid": os.getpid(), "root": str(Path(tmp) / "root")}
            file = Path(tmp) / "root" / "water_edit1" / "job.inp"
            request_id = steer.write_focus(view, file, atoms=(2, 3), point=4, mode=7,
                                           group=(2, 3, 4))
            taken = steer.take_focus(os.getpid())
            check("the written request carries today's keys and values",
                  taken is not None
                  and sorted(taken) == sorted(["schema", "id", "file", "point", "step",
                                               "cycle", "mode", "atoms", "group",
                                               "requested_unix_s"])
                  and taken["schema"] == steer.STEER_SCHEMA
                  and taken["id"] == request_id
                  and taken["file"] == str(file)
                  and taken["atoms"] == [2, 3] and taken["group"] == [2, 3, 4]
                  and taken["point"] == 4 and taken["step"] is None and taken["cycle"] is None
                  and taken["mode"] == 7
                  and isinstance(taken["requested_unix_s"], float),
                  f"{taken}")
    finally:
        if saved is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = saved


def test_a_check_result_renders_itself():
    print("\na check result renders its document form and its text lines once")
    from chemchi.core.inputcheck import Finding, InputCheck

    result = InputCheck(
        atoms=5, electrons=22, charge=0, mult=1,
        errors=[Finding("parity", "multiplicity 3 is impossible with 22 electrons")],
        warnings=[Finding("nprocs", "nprocs 64 is more than this machine's 8 CPUs")],
        seed_hessian_displacements=15, final_hessian_displacements=30)
    check("the document form is errors then warnings, each a code and a message",
          result.document() == {
              "errors": [{"code": "parity",
                          "message": "multiplicity 3 is impossible with 22 electrons"}],
              "warnings": [{"code": "nprocs",
                            "message": "nprocs 64 is more than this machine's 8 CPUs"}],
          },
          f"{result.document()}")
    check("the lines are one per finding then the summary with both Hessian counts",
          result.lines() == [
              "error: multiplicity 3 is impossible with 22 electrons",
              "warning: nprocs 64 is more than this machine's 8 CPUs",
              "1 error(s), 1 warning(s) · 5 atoms, 22 electrons, charge 0, multiplicity 1 "
              "· numerical Hessian seed about 15, final about 30 displaced gradients",
          ],
          f"{result.lines()}")

    unread = InputCheck(
        atoms=None, electrons=None, charge=None, mult=None, errors=[],
        warnings=[Finding("geometry_not_read",
                          "a %coords geometry is not read: the atom checks are skipped")])
    check("a check whose atoms were not read says so, with no Hessian counts",
          unread.lines() == [
              "warning: a %coords geometry is not read: the atom checks are skipped",
              "0 error(s), 1 warning(s) · atoms not read",
          ]
          and unread.document() == {
              "errors": [],
              "warnings": [{"code": "geometry_not_read",
                            "message": "a %coords geometry is not read: "
                                       "the atom checks are skipped"}],
          },
          f"{unread.lines()} {unread.document()}")


def test_finishing_a_written_draft():  # noqa: PLR0915
    print("\na written draft is loaded, checked and queued for a live TUI in one call")
    import tempfile
    from chemchi.core import steer
    from chemchi.core.draft import (
        FocusIntent, finish_draft, write_draft, write_replace,
    )

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    source = ("! B97-3c Opt\n* xyz 0 1\n"
              + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in F) + "*\n")

    saved = os.environ.get("XDG_STATE_HOME")
    try:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as state:
            os.environ["XDG_STATE_HOME"] = state
            root = Path(tmp)
            (root / "f").mkdir()
            (root / "f" / "job.inp").write_text(source)
            job = Job(root / "f", "job", root)
            job.refresh(Liveness(None, "mtime"))
            pid = os.getpid()

            def loader(path):
                p = Path(path)
                loaded = Job(p.parent, p.stem, root)
                loaded.refresh(Liveness(None, "mtime"))
                return loaded

            def tui(watching):
                steer.write_json(steer.view_path(pid),
                                 {"pid": pid, "root": str(watching), "updated_unix_s": 1.0})

            draft = write_draft(job, F, root / "f_edit1", "f · latest")

            outcome = finish_draft(draft, loader, FocusIntent())
            check("with no TUI the draft is loaded and checked, nothing queued",
                  outcome.job.label == "f_edit1" and outcome.findings.errors == []
                  and outcome.findings.atoms == 5 and outcome.findings.electrons == 22
                  and outcome.queued is False and outcome.tui_pid is None
                  and not steer.focus_path(pid).exists(),
                  f"{outcome}")

            tui(root)
            outcome = finish_draft(draft, loader, FocusIntent())
            taken = steer.take_focus(pid)
            check("a TUI whose root holds the draft is queued its resolved input",
                  outcome.queued is True and outcome.tui_pid == pid and taken is not None
                  and taken["file"] == str((root / "f_edit1" / "job.inp").resolve())
                  and taken["atoms"] == [] and taken["group"] is None,
                  f"{outcome} {taken}")

            tui(root / "elsewhere")
            outcome = finish_draft(draft, loader, FocusIntent())
            check("a TUI whose root does not hold the draft is not queued",
                  outcome.queued is False and outcome.tui_pid is None
                  and not steer.focus_path(pid).exists(),
                  f"{outcome}")

            tui(root)
            outcome = finish_draft(draft, loader, None)
            check("intent none queues nothing even when the TUI watches the draft",
                  outcome.queued is False and not steer.focus_path(pid).exists(),
                  f"{outcome}")

            outcome = finish_draft(draft, loader, FocusIntent(atoms=(2, 4)))
            taken = steer.take_focus(pid)
            check("the picked atoms are carried into the request",
                  outcome.queued and taken is not None
                  and taken["atoms"] == [2, 4] and taken["group"] is None,
                  f"{outcome} {taken}")

            outcome = finish_draft(draft, loader, FocusIntent(group=(0, 1, 2)))
            taken = steer.take_focus(pid)
            check("the group is carried into the request",
                  outcome.queued and taken is not None
                  and taken["group"] == [0, 1, 2] and taken["atoms"] == [],
                  f"{outcome} {taken}")

            (root / "bad").mkdir()
            (root / "bad" / "job.inp").write_text("! B97-3c Opt\n* xyz 5 1\n"
                                                  + "".join(f"{el} {x} {y} {z}\n"
                                                            for el, x, y, z in F) + "*\n")
            bad_job = Job(root / "bad", "job", root)
            bad_job.refresh(Liveness(None, "mtime"))
            bad = write_draft(bad_job, F, root / "bad_edit1", "bad")
            outcome = finish_draft(bad, loader, FocusIntent())
            check("a draft with a check error returns its findings and keeps its files",
                  [f.code for f in outcome.findings.errors] == ["parity"]
                  and outcome.job.label == "bad_edit1"
                  and (root / "bad_edit1" / "job.inp").is_file(),
                  f"{outcome.findings}")
            steer.take_focus(pid)  # the bad draft queued one too; drain it

            replaced = write_replace(job, F, "f · replace")
            outcome = finish_draft(replaced, loader, None)
            check("a replaced seed is loaded and checked, and queues nothing",
                  outcome.job.label == "f" and outcome.findings.errors == []
                  and outcome.findings.atoms == 5 and outcome.queued is False
                  and not steer.focus_path(pid).exists(),
                  f"{outcome}")
    finally:
        if saved is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = saved


def test_a_followed_path_point_is_addressed():
    print("\na path point the pane follows is still addressed by its own flag")
    from chemchi.core import steer
    from chemchi.core.geometry import FileGeometry
    from chemchi.core.parser import GeometryPoint
    from chemchi.core.paths import PathPoint

    check("following a path still names the point the pane draws",
          steer.geometry_address(
              PathPoint(kind="irc", index=0, label="IRC TS", energy=None,
                        de_kj_mol=0.0, atoms=[]), True) == ["--point", "0"])
    check("following an optimization cycle has no address: the default is what is drawn",
          steer.geometry_address(GeometryPoint(scan_step=None, cycle=4), True) == [])
    check("a file geometry has nothing to address",
          steer.geometry_address(FileGeometry([], "input geometry"), False) == [])


def test_supplied_bond_mol_adapter_preserves_its_contract():  # noqa: PLR0915
    print("\nthe RDKit adapter builds exactly the atoms and bonds it is given")
    import copy
    import os
    import tempfile

    from rdkit import Chem
    from rdkit.Chem import rdDetermineBonds

    from chemchi.build import BuildError
    from chemchi.build.molecule import supplied_bond_mol

    with tempfile.TemporaryFile() as captured:
        saved_stderr = os.dup(2)
        os.dup2(captured.fileno(), 2)
        try:
            symbols = ["O", "H", "H", "C"]
            pairs = [(1, 0), (0, 2)]
            coordinates = [(0.0, 0.0, 0.0), (0.96, 0.0, 0.0), (-0.24, 0.93, 0.0),
                           (5.0, 5.0, 5.0)]
            given = copy.deepcopy((symbols, pairs, coordinates))
            mol = supplied_bond_mol(symbols, pairs, coordinates)
            check("atoms keep their symbols and order",
                  [a.GetSymbol() for a in mol.GetAtoms()] == ["O", "H", "H", "C"])
            check("the edge set is exactly the supplied pairs, single bonds",
                  sorted(tuple(sorted((b.GetBeginAtomIdx(), b.GetEndAtomIdx())))
                         for b in mol.GetBonds()) == [(0, 1), (0, 2)]
                  and all(b.GetBondType() == Chem.BondType.SINGLE for b in mol.GetBonds()))
            conformer = mol.GetConformer()
            check("the conformer is 3D and holds the coordinates to 1e-12",
                  conformer.Is3D() and mol.GetNumConformers() == 1
                  and all(abs(conformer.GetAtomPosition(i)[axis] - coordinates[i][axis]) < 1e-12
                          for i in range(4) for axis in range(3)))
            check("every atom is explicit: no implicit H, the lone carbon stays C",
                  all(a.GetNoImplicit() and a.GetNumImplicitHs() == 0 for a in mol.GetAtoms())
                  and mol.GetAtomWithIdx(3).GetTotalNumHs() == 0
                  and mol.GetAtomWithIdx(3).GetDegree() == 0)
            check("two fragments: the water and the lone carbon",
                  len(Chem.GetMolFrags(mol)) == 2)
            check("without coordinates there is no conformer",
                  supplied_bond_mol(["C", "C"], [(0, 1)]).GetNumConformers() == 0)
            check("the caller's lists are unchanged", (symbols, pairs, coordinates) == given)

            penta = supplied_bond_mol(["C"] + ["H"] * 5, [(0, k) for k in range(1, 6)])
            check("the molecule is unsanitised: five bonds to a carbon are accepted",
                  penta.GetAtomWithIdx(0).GetDegree() == 5
                  and penta.GetAtomWithIdx(0).GetValence(Chem.ValenceType.EXPLICIT) == 5)
            empty = supplied_bond_mol([], [])
            check("empty input gives an empty molecule with no conformer",
                  empty.GetNumAtoms() == 0 and empty.GetNumBonds() == 0
                  and empty.GetNumConformers() == 0)

            # The initialisation the docstring states is what each operation needs.
            ring = supplied_bond_mol(["C"] * 6 + ["H"] * 6,
                                     [(k, (k + 1) % 6) for k in range(6)]
                                     + [(k, 6 + k) for k in range(6)])
            info = ring.GetRingInfo()
            check("ring queries work on the returned molecule",
                  info.NumRings() == 1 and sorted(info.AtomRings()[0]) == [0, 1, 2, 3, 4, 5]
                  and info.IsAtomInRingOfSize(0, 6) and not info.IsAtomInRingOfSize(6, 6))
            ethene = supplied_bond_mol(["C", "C", "H", "H", "H", "H"],
                                       [(0, 1), (0, 2), (0, 3), (1, 4), (1, 5)])
            ethene.AddConformer(Chem.Conformer(ethene.GetNumAtoms()), assignId=True)
            rdDetermineBonds.DetermineBondOrders(ethene, charge=0, embedChiral=False)
            Chem.SanitizeMol(ethene)
            check("DetermineBondOrders on the returned molecule (the products path) finds C=C",
                  ethene.GetBondBetweenAtoms(0, 1).GetBondType() == Chem.BondType.DOUBLE
                  and Chem.MolToSmiles(ethene) == "[H]C([H])=C([H])[H]")
            water = supplied_bond_mol(symbols[:3], pairs, coordinates[:3])
            rdDetermineBonds.DetermineBondOrders(water, charge=0)
            Chem.SanitizeMol(water)
            check("DetermineBondOrders with the supplied coordinates (the ensemble path) keeps water",
                  Chem.MolToSmiles(water) == "[H]O[H]"
                  and [a.GetSymbol() for a in water.GetAtoms()] == ["O", "H", "H"])

            # The supplied pairs, not the distances, are the connectivity.
            far = supplied_bond_mol(["C", "C", "H", "H"], [(0, 1)],
                                    [(0.0, 0.0, 0.0), (5.0, 0.0, 0.0),
                                     (10.0, 0.0, 0.0), (11.0, 0.0, 0.0)])
            check("two atoms 5 Å apart supplied as bonded are bonded; two 1.0 Å apart supplied apart are not",
                  [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in far.GetBonds()] == [(0, 1)])

            heavy = supplied_bond_mol(["Ra", "Cl", "Cl", "U", "Og"], [(0, 1), (0, 2)])
            check("an element past Rn that RDKit knows is accepted, in order",
                  [a.GetSymbol() for a in heavy.GetAtoms()] == ["Ra", "Cl", "Cl", "U", "Og"]
                  and heavy.GetNumBonds() == 2)

            cases = [
                ("unknown element", (["C", "Xx"], [(0, 1)]), "Xx"),
                ("a symbol past the periodic table's last element", (["C", "Uue"], []), "Uue"),
                ("a symbol in the wrong case", (["C", "CL"], []), "CL"),
                ("index out of range", (["C", "C"], [(0, 2)]), "outside"),
                ("negative index", (["C", "C"], [(-1, 1)]), "outside"),
                ("self-bond", (["C", "C"], [(1, 1)]), "itself"),
                ("duplicate bond", (["C", "C"], [(0, 1), (0, 1)]), "twice"),
                ("duplicate bond, other orientation", (["C", "C"], [(0, 1), (1, 0)]), "twice"),
                ("coordinates of another length", None, "coordinates"),
            ]
            outcomes = []
            for name, arguments, word in cases:
                try:
                    if arguments is None:
                        supplied_bond_mol(["C", "C"], [], [(0.0, 0.0, 0.0)])
                    else:
                        supplied_bond_mol(*arguments)
                except BuildError as error:
                    outcomes.append((name, word in str(error)))
                else:
                    outcomes.append((name, False))
        finally:
            os.dup2(saved_stderr, 2)
            os.close(saved_stderr)
        captured.seek(0)
        noise = captured.read().decode(errors="replace")
    check("every error case raises a BuildError naming it",
          all(ok for _name, ok in outcomes) and len(outcomes) == len(cases), f"{outcomes}")
    check("nothing wrote to standard error", noise == "", noise[:300])


def test_formula_uses_atom_inventory_and_hill_order():
    print("\na formula counts the atoms given, in true Hill order, and the commands print it so")
    import tempfile
    from pathlib import Path

    from chemchi.core.selection import formula
    from support.fixtures import partner_drafts, propose_product, run_json, run_chemchi

    def inventory(*symbols):
        return [(symbol, 0.0, 0.0, 0.0) for symbol in symbols]

    cases = [
        ("the empty inventory", [], ""),
        ("hydrogen bromide, no carbon: alphabetical", ["Br", "H"], "BrH"),
        ("water", ["H", "H", "O"], "H2O"),
        ("sodium chloride, no carbon", ["Cl", "Na"], "ClNa"),
        ("a methyl radical inventory: no inferred hydrogens, no radical mark",
         ["C", "H", "H", "H"], "CH3"),
        ("an unknown symbol is kept and counted", ["C", "Xx", "H", "H", "Xx"], "CH2Xx2"),
        ("carbon, then hydrogen, then the rest alphabetically",
         ["C", "C", "H", "O", "N", "S"], "C2HNOS"),
        ("two disconnected fragments counted together (CH4 and H2O)",
         ["C", "H", "H", "H", "H", "O", "H", "H"], "CH6O"),
        ("a charged job's inventory has no charge suffix", ["N", "H", "H", "H", "H"], "H4N"),
    ]
    for name, symbols, expected in cases:
        got = formula(inventory(*symbols), range(len(symbols)))
        check(f"{name}: {expected!r}", got == expected, f"{got!r}")
    methanol = inventory("C", "H", "H", "H", "O", "H")
    check("a subset counts the selected atoms only",
          formula(methanol, {4, 5}) == "HO" and formula(methanol, {0, 4}) == "CO",
          f"{formula(methanol, {4, 5})!r} {formula(methanol, {0, 4})!r}")
    check("with no selection every atom is counted",
          formula(inventory("O", "H", "H")) == "H2O", f"{formula(inventory('O', 'H', 'H'))!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "hbr").mkdir()
        (root / "hbr" / "job.inp").write_text("! B97-3c\n* xyz 0 1\nH 0 0 0\nBr 1.41 0 0\n*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, doc, err = run_json([*argv, "select", "hbr", "--atoms", "0,1"])
        check("select --json names a no-carbon pick BrH",
              code == 0 and doc is not None and doc["formula"] == "BrH", f"{code} {doc} {err!r}")
        code, out, err = run_chemchi([*argv, "select", "hbr", "--atoms", "0,1"])
        check("select's text line names it BrH too",
              code == 0 and out.splitlines()[0].startswith("2 atoms BrH \u00b7 "),
              f"{code} {out[:200]!r} {err!r}")

        (root / "ammonium").mkdir()
        (root / "ammonium" / "job.inp").write_text(
            "! B97-3c\n* xyz 1 1\nN 0 0 0\nH 0.6 0.6 0.6\nH -0.6 -0.6 0.6\n"
            "H -0.6 0.6 -0.6\nH 0.6 -0.6 -0.6\n*\n")
        code, doc, err = run_json([*argv, "select", "ammonium", "--atoms", "0,1,2,3,4"])
        check("a charged job's pick has no charge suffix in its formula",
              code == 0 and doc is not None and doc["formula"] == "H4N", f"{code} {doc} {err!r}")

        partners = Path(tmp) / "partners"
        partners.mkdir()
        failed = partner_drafts(partners, [("A", "Br"), ("B", "O")])
        code, out, err = propose_product(partners, "O")
        check("propose --product refuses a product of another formula, both in true Hill order",
              failed is None and code == 2
              and "the product's formula is H2O, the partners' is BrH3O" in (out + err),
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")


def test_ring_migration_preserves_all_cycle_contracts():  # noqa: C901, PLR0915
    print("\nthe ring queries keep every cycle contract: six-cycles beyond a ring basis, "
          "ties, spiro joins, the eight-atom cutoff")
    from rdkit import Chem
    from rdkit.Chem import AllChem

    from chemchi.build.molecule import supplied_bond_mol
    from chemchi.core.geometry import bonds
    from chemchi.core.rings import six_rings
    from chemchi.core.selection import (SelectionError, adjacency, ring_bonds, ring_system,
                                        small_ring, smallest_ring)

    def embedded(count, pairs):
        """Atoms of a 3D embedding of the carbon graph `pairs`, and its SSSR size;
        the embedding is only a source of coordinates, and must read back as `pairs`."""
        mol = supplied_bond_mol(["C"] * count, pairs)
        params = AllChem.ETKDGv3()
        params.randomSeed = 7
        conformer = mol.GetConformer(AllChem.EmbedMolecule(mol, params))
        atoms = [("C", *conformer.GetAtomPosition(i)) for i in range(count)]
        read = bonds(atoms) == sorted(tuple(sorted(pair)) for pair in pairs)
        return atoms, len(Chem.GetSSSR(mol)), read

    def error(call):
        try:
            call()
        except SelectionError as raised:
            return str(raised)
        return None

    def cycle(count):
        return [(i, (i + 1) % count) for i in range(count)]

    def sort(pairs):
        return sorted(tuple(sorted(pair)) for pair in pairs)

    decalin = [*cycle(6), (5, 6), (6, 7), (7, 8), (8, 9), (9, 0)]
    atoms, basis, read = embedded(10, decalin)
    adj = adjacency(10, decalin)
    check("fused (decalin-like): the two six-rings, once each", read
          and six_rings(atoms) == [(0, 1, 2, 3, 4, 5), (0, 5, 6, 7, 8, 9)],
          f"{read} {six_rings(atoms)}")
    check("fused: every bond is a ring bond, and one ring system holds all ten atoms",
          ring_bonds(adj) == set(sort(decalin)) and ring_system(adj, 3) == frozenset(range(10)),
          f"{sorted(ring_bonds(adj))}")
    check("equal-shortest rings through one atom: the first neighbour's ring wins the tie",
          smallest_ring(adj, 0) == frozenset({0, 1, 2, 3, 4, 5})
          and smallest_ring(adj, 7) == frozenset({0, 5, 6, 7, 8, 9})
          and small_ring(adj, 0, 5) == frozenset({0, 1, 2, 3, 4, 5}),
          f"{sorted(smallest_ring(adj, 0))} {sorted(small_ring(adj, 0, 5) or [])}")
    pentagon = [*cycle(6), (5, 6), (6, 7), (7, 8), (8, 0)]
    check("a strictly smaller ring through a later neighbour replaces the first (5 over 6)",
          smallest_ring(adjacency(9, pentagon), 0) == frozenset({0, 5, 6, 7, 8}))

    spiro = [*cycle(6), (0, 6), (6, 7), (7, 8), (8, 9), (9, 10), (10, 0)]
    atoms, basis, read = embedded(11, spiro)
    adj = adjacency(11, spiro)
    check("spiro[5.5]: the two six-rings meeting at one atom", read
          and six_rings(atoms) == [(0, 1, 2, 3, 4, 5), (0, 6, 7, 8, 9, 10)],
          f"{read} {six_rings(atoms)}")
    check("spiro: a ring system crosses the spiro join, so one atom reaches all eleven",
          ring_system(adj, 3) == frozenset(range(11)) and ring_system(adj, 9) == frozenset(range(11)))
    tailed = adjacency(12, [*spiro, (3, 11)])
    check("a tail on a ring is no ring bond, and its atom is in no ring",
          ring_bonds(tailed) == set(sort(spiro))
          and error(lambda: ring_system(tailed, 11)) == "atom 11 is in no ring"
          and error(lambda: smallest_ring(tailed, 11)) == "atom 11 is in no ring",
          f"{sorted(ring_bonds(tailed))}")

    norbornane = [(0, 1), (1, 2), (2, 3), (0, 4), (4, 5), (5, 3), (0, 6), (6, 3)]
    atoms, basis, read = embedded(7, norbornane)
    adj = adjacency(7, norbornane)
    check("bridged (norbornane-like): its one six-cycle", read
          and six_rings(atoms) == [(0, 1, 2, 3, 5, 4)], f"{read} {six_rings(atoms)}")
    check("bridged: the smallest ring through a bond or atom is a five-ring",
          small_ring(adj, 0, 1) == frozenset({0, 1, 2, 3, 6})
          and smallest_ring(adj, 1) == frozenset({0, 1, 2, 3, 6})
          and smallest_ring(adj, 4) == frozenset({0, 3, 4, 5, 6}))

    octane = [(0, 1), (1, 2), (2, 3), (0, 4), (4, 5), (5, 3), (0, 6), (6, 7), (7, 3)]
    atoms, basis, read = embedded(8, octane)
    check("bicyclo[2.2.2]octane: three six-cycles, though a ring basis holds two", read
          and six_rings(atoms) == [(0, 1, 2, 3, 5, 4), (0, 1, 2, 3, 7, 6), (0, 4, 5, 3, 7, 6)]
          and basis == 2, f"{read} {six_rings(atoms)} basis {basis}")

    cyclobutane_pair = [(0, 1), (1, 2), (2, 3), (3, 0), (3, 4), (4, 5), (5, 0)]
    atoms, basis, read = embedded(6, cyclobutane_pair)
    check("bicyclo[2.2.0]hexane: the outer six-cycle is in no ring basis (two four-rings)", read
          and six_rings(atoms) == [(0, 1, 2, 3, 4, 5)] and basis == 2,
          f"{read} {six_rings(atoms)} basis {basis}")

    chorded = [*cycle(6), (0, 3)]
    atoms, basis, read = embedded(6, chorded)
    adj = adjacency(6, chorded)
    check("chorded six-ring: the outer six-cycle is found beside the two four-rings", read
          and six_rings(atoms) == [(0, 1, 2, 3, 4, 5)], f"{read} {six_rings(atoms)}")
    check("chorded: the chord's smallest ring is the first four-ring, and atom 4's is the other",
          small_ring(adj, 0, 3) == frozenset({0, 1, 2, 3})
          and smallest_ring(adj, 0) == frozenset({0, 1, 2, 3})
          and smallest_ring(adj, 4) == frozenset({0, 3, 4, 5}))

    verdicts = []
    for count in (8, 9, 12):
        ring = adjacency(count, cycle(count))
        found = small_ring(ring, 0, 1)
        verdicts.append((count, None if found is None else len(found),
                         smallest_ring(ring, 0) == frozenset(range(count)),
                         ring_bonds(ring) == set(sort(cycle(count)))))
    check("the eight-atom cutoff: an 8-ring is a small ring, a 9- and a 12-ring are not; "
          "the other queries have no cutoff",
          verdicts == [(8, 8, True, True), (9, None, True, True), (12, None, True, True)],
          f"{verdicts}")

    import random

    def connected_without(count, pairs, left_out):
        """Whether the two ends of `left_out` still meet with that bond removed."""
        seen, stack = {left_out[0]}, [left_out[0]]
        rest = [pair for pair in pairs if pair != left_out]
        while stack:
            here = stack.pop()
            for one, other in rest:
                for near, far in ((one, other), (other, one)):
                    if near == here and far not in seen:
                        seen.add(far)
                        stack.append(far)
        return left_out[1] in seen

    random.seed(5)
    wrong = []
    for _trial in range(400):
        count = random.randint(2, 30)
        pairs = sorted({tuple(sorted(random.sample(range(count), 2)))
                        for _ in range(random.randint(0, 2 * count))})
        expected = {pair for pair in pairs if connected_without(count, pairs, pair)}
        if ring_bonds(adjacency(count, pairs)) != expected:
            wrong.append((count, pairs))
    check("ring_bonds equals an independent 'its ends still meet without it' test on 400 random graphs",
          wrong == [], f"{wrong[:1]}")

    chain = [(i, i + 1) for i in range(4)]
    atoms, basis, read = embedded(5, chain)
    adj = adjacency(5, chain)
    check("an acyclic chain has no six-ring, no ring bond, and no ring through an atom", read
          and six_rings(atoms) == [] and ring_bonds(adj) == set()
          and error(lambda: smallest_ring(adj, 2)) == "atom 2 is in no ring"
          and error(lambda: ring_system(adj, 2)) == "atom 2 is in no ring")


def test_the_covalent_bond_rule():
    print("\nbonds come from the two covalent radii, and only from them")
    from chemchi.core.geometry import ATOMIC_NUMBERS, COVALENT_RADII, bonds

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    HH = [("H", 0.0, 0.0, 0.0), ("H", 0.9, 0.0, 0.0), ("H", 5.0, 0.0, 0.0),
          ("H", 6.1, 0.0, 0.0), ("O", 5.0, 1.39, 0.0), ("O", 6.1, 1.41, 0.0)]
    check("an atom and a hydrogen bond under 1.2 × their covalent radii, so a hydrogen bond is not one",
          bonds(F) == [(0, 1), (0, 2), (1, 3), (3, 4)], f"{bonds(F)}")
    check("two hydrogens closer than 1.0 Å are bonded, and an O-H at 1.39 Å is not",
          bonds(HH) == [(0, 1), (4, 5)], f"{bonds(HH)}")
    check("the atomic numbers run H through Rn in periodic-table order",
          ATOMIC_NUMBERS["H"] == 1 and ATOMIC_NUMBERS["C"] == 6
          and ATOMIC_NUMBERS["O"] == 8 and ATOMIC_NUMBERS["K"] == 19
          and ATOMIC_NUMBERS["Rn"] == 86 and len(ATOMIC_NUMBERS) == 86,
          f"{len(ATOMIC_NUMBERS)} elements")
    check("the fixture bonds under 1.2 × the sum of the two covalent radii",
          bonds(SELECT_ATOMS) == [(0, 1), (0, 2), (0, 3), (1, 2), (3, 4), (3, 6),
                                  (4, 5), (7, 8), (7, 9)],
          f"{bonds(SELECT_ATOMS)}")
    check("an O-H at 1.6 Å is a hydrogen bond, not a bond: the O-H limit is 1.164 Å",
          bonds([("O", 0.0, 0.0, 0.0), ("H", 1.6, 0.0, 0.0)]) == [])
    check("a metal-ligand pair bonds: Fe-N at 2.0 Å is under 1.2 × (1.32 + 0.71)",
          bonds([("Fe", 0.0, 0.0, 0.0), ("N", 2.0, 0.0, 0.0)]) == [(0, 1)])
    check("an element outside the table takes part in no bond",
          bonds([("Xx", 0.0, 0.0, 0.0), ("C", 1.0, 0.0, 0.0)]) == [])
    check("two hydrogens bond under 1.0 Å, not at 1.0 Å or past it",
          bonds([("H", 0.0, 0.0, 0.0), ("H", 0.74, 0.0, 0.0)]) == [(0, 1)]
          and bonds([("H", 0.0, 0.0, 0.0), ("H", 0.75, 0.0, 0.0)]) == [(0, 1)]
          and bonds([("H", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0)]) == [])
    check("the radii table covers the periodic table, with Cordero's values",
          set(COVALENT_RADII) == set(ATOMIC_NUMBERS)
          and COVALENT_RADII["C"] == 0.76 and COVALENT_RADII["H"] == 0.31
          and COVALENT_RADII["Fe"] == 1.32 and COVALENT_RADII["Cs"] == 2.44)
    _bond_search_against_the_oracle()


def _oracle_bonds(atoms):
    """The rule written out in the test: every pair, the test's own radii for
    the elements it uses, 1.2 × their sum, two hydrogens under 1.0 Å, strict."""
    import math

    radii = {"H": 0.31, "C": 0.76, "O": 0.66, "V": 1.53}
    found = []
    for i in range(len(atoms)):
        for j in range(i + 1, len(atoms)):
            (one, *p), (other, *q) = atoms[i], atoms[j]
            if one not in radii or other not in radii:
                continue
            limit = 1.0 if one == other == "H" else 1.2 * (radii[one] + radii[other])
            if math.dist(p, q) < limit:
                found.append((i, j))
    return found


def _bond_search_against_the_oracle():
    """The bond search finds exactly the pairs the rule names, at every
    boundary; `test_the_covalent_bond_rule` runs it."""
    import random

    from chemchi.core.geometry import bonds

    def pair(a, b, d, along=(1.0, 0.0, 0.0), at=(0.0, 0.0, 0.0)):
        return [(a, *at), (b, *(at[k] + d * along[k] for k in range(3)))]

    cases = []
    for d in (0.7439, 0.744, 0.999, 1.0, 1.001):
        cases.append((f"H-H at {d} Å", pair("H", "H", d)))
    # C-H limit 1.2 × (0.76 + 0.31) = 1.284 Å; O-H 1.2 × (0.66 + 0.31) = 1.164 Å;
    # V-C 1.2 × (1.53 + 0.76) = 2.748 Å.
    for one, other, limit in (("C", "H", 1.284), ("O", "H", 1.164), ("V", "C", 2.748)):
        for d in (limit - 1e-6, limit + 1e-6):
            cases.append((f"{one}-{other} at {d:.6f} Å", pair(one, other, d)))
    cases.append(("an unknown element beside everything",
                  [("Xx", 0.0, 0.0, 0.0), ("H", 0.5, 0.0, 0.0), ("C", 0.0, 0.8, 0.0),
                   ("O", 0.0, 0.0, 0.9), ("Xx", 0.3, 0.3, 0.3)]))
    cases.append(("negative coordinates", pair("C", "H", 1.1, at=(-3.2, -0.05, -7.4))
                  + pair("H", "H", 0.9, at=(-2.0, -2.0, -2.0))))
    # Two hydrogens 0.9 Å apart that the 0.744 Å grid cell put two cells apart.
    cases.append(("H-only pair across a cell boundary, along x",
                  [("H", 0.70, 0.0, 0.0), ("H", 1.60, 0.0, 0.0)]))
    cases.append(("H-only pair across a cell boundary, on a diagonal",
                  [("H", 0.70, 0.10, 0.0), ("H", 1.50, 0.512, 0.0)]))
    cases.append(("the same pair in negative coordinates",
                  [("H", -1.60, 0.0, 0.0), ("H", -0.70, 0.0, 0.0)]))
    cases.append(("only two hydrogens, 0.9 Å apart", pair("H", "H", 0.9)))
    cases.append(("no atoms", []))
    for name, atoms in cases:
        got, want = bonds(atoms), _oracle_bonds(atoms)
        check(f"{name}: the bonds are the oracle's", got == want, f"{got} != {want}")

    # Many atoms of the elements the oracle knows, plus an unknown one, in a box
    # small enough that bonds, near misses and cell edges all occur.
    rng = random.Random(473)
    for trial in range(30):
        atoms = [(rng.choice(["H", "H", "H", "C", "O", "V", "Xx"]),
                  rng.uniform(-3.0, 3.0), rng.uniform(-3.0, 3.0), rng.uniform(-3.0, 3.0))
                 for _ in range(60)]
        got, want = bonds(atoms), _oracle_bonds(atoms)
        check(f"random geometry {trial}: the bonds are the oracle's", got == want,
              f"{sorted(set(got) ^ set(want))}")
    hydrogens = [("H", rng.uniform(-2.0, 2.0), rng.uniform(-2.0, 2.0), rng.uniform(-2.0, 2.0))
                 for _ in range(150)]
    got, want = bonds(hydrogens), _oracle_bonds(hydrogens)
    check("150 hydrogens alone: the bonds are the oracle's, and there are some",
          got == want and len(want) > 20, f"{len(got)} vs {len(want)}")


def test_atom_ranges_read_and_write():
    print("\nthe selection core reads and writes ORCA's atom ranges")
    from chemchi.core.selection import (SelectionError, cli_ranges, format_ranges,
                                        orca_ranges, parse_ranges)

    def message(call):
        try:
            call()
        except ValueError as error:
            return str(error)
        return None

    check("a range error is a ValueError, the CLI's UsageError source",
          issubclass(SelectionError, ValueError))
    check("a run of two or more consecutive numbers is written as a:b",
          format_ranges([0, 1, 2, 3, 5, 7, 8, 9]) == "0:3 5 7:9"
          and format_ranges([4, 5]) == "4:5" and format_ranges([]) == "")
    check("ORCA wraps the ranges in braces; the CLI joins them with commas",
          orca_ranges({9, 0, 1}) == "{0:1 9}" and cli_ranges([0, 1, 2, 5]) == "0:2,5")
    check("braces, commas and whitespace all separate the same tokens",
          parse_ranges("{0:3 5}", 10) == parse_ranges("0:3,5", 10)
          == frozenset({0, 1, 2, 3, 5}))
    check("a backwards range reads the same as its forward form",
          parse_ranges("3:1", 10) == frozenset({1, 2, 3}))
    check("an atom past the end of the geometry is refused by number",
          message(lambda: parse_ranges("0:12", 10))
          == "atom 10 is out of range: the geometry has 10 atoms (0-9)")
    check("a word that is neither an atom nor a range names itself",
          message(lambda: parse_ranges("1 x", 10)) == "not an atom number or range: 'x'")
    check("a spec that names nothing says so",
          message(lambda: parse_ranges(" ", 10)) == "no atoms given")


def test_selection_walks_the_bond_graph():
    print("\nthe selection core walks the bond graph in both directions")
    from chemchi.core.geometry import bonds
    from chemchi.core.selection import (SelectionError, adjacency, grow, hydrogens,
                                        invert, molecule, shrink, side, within,
                                        within_molecules)

    def message(call):
        try:
            call()
        except SelectionError as error:
            return str(error)
        return None

    adj = adjacency(10, bonds(SELECT_ATOMS))
    check("adjacency lists every bond from both ends, ascending",
          adj == [[1, 2, 3], [0, 2], [0, 1], [0, 4, 6], [3, 5], [4], [3],
                  [8, 9], [7], [7]], f"{adj}")

    check("a molecule is every atom reachable from any selected one",
          molecule(adj, {5}) == frozenset(range(7))
          and molecule(adj, {8}) == frozenset({7, 8, 9})
          and molecule(adj, ()) == frozenset())
    sel = frozenset({4})
    check("grow adds each atom's neighbours once per step and leaves its input alone",
          grow(adj, sel) == frozenset({3, 4, 5})
          and grow(adj, sel, 2) == frozenset({0, 3, 4, 5, 6}) and sel == frozenset({4}))
    check("shrink drops the atoms with a neighbour outside the set",
          shrink(adj, frozenset({0, 3, 4, 5, 6})) == frozenset({3, 4, 5, 6}))

    check("a bond's side is what j reaches from it once the bond is gone",
          side(SELECT_ATOMS, adj, 0, 3) == frozenset({3, 4, 5, 6})
          and side(SELECT_ATOMS, adj, 3, 0) == frozenset({0, 1, 2}))
    check("a bond in a ring has no side to take",
          message(lambda: side(SELECT_ATOMS, adj, 0, 1)) == "the bond 0-1 is in a ring")
    check("a side needs a bond, and the refusal names the distance",
          message(lambda: side(SELECT_ATOMS, adj, 0, 4))
          == "atoms 0 and 4 are not bonded: 2.36 Å apart")

    check("hydrogens adds the H atoms bonded to the selection",
          hydrogens(SELECT_ATOMS, adj, {3, 4}) == frozenset({3, 4, 5, 6}))
    check("within R takes every atom at most R from a selected atom",
          within(SELECT_ATOMS, {7}, 3.6) == frozenset({1, 7, 8, 9}))
    check("within_molecules then takes the whole molecules that were touched",
          within_molecules(SELECT_ATOMS, adj, {7}, 3.6) == frozenset(range(10)))
    check("invert is every atom the geometry has that the set does not",
          invert(10, {7, 8, 9}) == frozenset(range(7)))

    cut = adjacency(10, bonds(SELECT_ATOMS), cut=[(3, 0)])
    check("a cut bond removes the pair from both neighbour lists",
          molecule(cut, {5}) == frozenset({3, 4, 5, 6}))


def test_selection_rings_and_cuts():
    print("\nthe selection core names rings, cut bonds and what a group holds")
    from chemchi.core.geometry import bonds
    from chemchi.core.selection import (NON_METALS, SelectionError, adjacency,
                                        clean_cuts, cuts, electrons, formula,
                                        is_metal, pieces, ring_bonds, ring_system,
                                        smallest_ring)

    def message(call):
        try:
            call()
        except SelectionError as error:
            return str(error)
        return None

    def cut_rows(found):
        return [(c.inside, c.outside, round(c.distance, 3), c.reasons) for c in found]

    adj = adjacency(10, bonds(SELECT_ATOMS))

    check("NON_METALS holds 24 elements; every other table element is a metal",
          len(NON_METALS) == 24 and "S" in NON_METALS and "Fe" not in NON_METALS
          and is_metal("Fe") and not is_metal("Xx"))
    check("a ring bond is a bond that is not a bridge",
          ring_bonds(adj) == {(0, 1), (0, 2), (1, 2)}, f"{sorted(ring_bonds(adj))}")
    check("the smallest ring through an atom is the first shortest cycle found",
          smallest_ring(adj, 0) == frozenset({0, 1, 2})
          and smallest_ring(adj, 1) == frozenset({0, 1, 2}))
    check("a ring system is every atom reachable through ring bonds alone",
          ring_system(adj, 1) == frozenset({0, 1, 2}))
    check("an atom in no ring is refused by number, for both ring walks",
          message(lambda: smallest_ring(adj, 3)) == "atom 3 is in no ring"
          and message(lambda: ring_system(adj, 3)) == "atom 3 is in no ring")

    found = cuts(SELECT_ATOMS, adj, {0, 1, 2})
    check("a group whose one cut is clean keeps it",
          cut_rows(found) == [(0, 3, 1.5, ())] and found[0].clean
          and not found[0].reasons, f"{cut_rows(found)}")
    check("a cut into a ring carries its reasons in the order they are checked",
          cut_rows(cuts(SELECT_ATOMS, adj, {0, 3}))
          == [(0, 1, 1.5, ("ring",)), (0, 2, 1.501, ("ring",)),
              (3, 4, 1.82, ("not_cc",)), (3, 6, 1.118, ("hydrogen",))])
    check("a cut to a sulfur and a cut to a hydrogen are named too",
          cut_rows(cuts(SELECT_ATOMS, adj, {0, 1, 2, 3}))
          == [(3, 4, 1.82, ("not_cc",)), (3, 6, 1.118, ("hydrogen",))])
    check("clean_cuts grows until every cut bond is clean",
          clean_cuts(SELECT_ATOMS, adj, {0, 1, 2, 3}) == frozenset(range(7))
          and clean_cuts(SELECT_ATOMS, adj, {0, 1, 2}) == frozenset({0, 1, 2}))

    B = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 1.5, 1.5, 0.0),
         ("C", 0.0, 1.5, 0.0), ("C", 3.0, 0.0, 0.0), ("C", 3.0, 1.5, 0.0),
         ("C", -1.5, 0.0, 0.0)]
    badj = adjacency(7, bonds(B))
    check("two fused squares: the smallest ring is one square, the ring system both",
          smallest_ring(badj, 0) == frozenset({0, 1, 2, 3})
          and ring_system(badj, 0) == frozenset({0, 1, 2, 3, 4, 5}))
    check("the tail bond is the only bridge of the fused squares",
          ring_bonds(badj) == {(0, 1), (0, 3), (1, 2), (1, 4), (2, 3), (2, 5), (4, 5)},
          f"{sorted(ring_bonds(badj))}")

    two = [("C", 0.0, 0.0, 0.0), ("C", 1.34, 0.0, 0.0)]
    check("a C-C cut under 1.45 Å is short: a double or aromatic bond",
          cut_rows(cuts(two, adjacency(2, bonds(two)), {0}))
          == [(0, 1, 1.34, ("short",))])
    metal = [("Fe", 0.0, 0.0, 0.0), ("N", 2.0, 0.0, 0.0)]
    check("a metal end makes a cut unclean whatever the other end is",
          cut_rows(cuts(metal, adjacency(2, bonds(metal)), {1}))
          == [(1, 0, 2.0, ("metal",))])

    check("formula is Hill order, a count of one is unwritten, empty for none",
          formula(SELECT_ATOMS, range(7)) == "C4H2S"
          and formula(SELECT_ATOMS, {7, 8, 9}) == "H2O"
          and formula(SELECT_ATOMS, {0, 1, 2, 3}) == "C4"
          and formula(SELECT_ATOMS, ()) == "")
    check("electrons adds the neutral atoms and one cap per cut bond",
          electrons(SELECT_ATOMS, {0, 1, 2}, 1) == 19
          and electrons(SELECT_ATOMS, {0, 1, 2, 3}, 2) == 26
          and electrons(SELECT_ATOMS, {7, 8, 9}, 0) == 10
          and electrons([("Xx", 0.0, 0.0, 0.0)], {0}, 0) is None)
    check("pieces counts the connected components the selected atoms make",
          pieces(adj, {0, 1, 2, 7}) == 2 and pieces(adj, ()) == 0)

    chain = [("C", 1.5 * k, 0.0, 0.0) for k in range(2000)]
    try:
        chain_rings = ring_bonds(adjacency(len(chain), bonds(chain)))
    except RecursionError:
        chain_rings = None
    check("a 2000-atom chain has no ring and the bridge search does not recurse",
          chain_rings == set())


def test_a_macrocycle_bond_is_not_a_ring_cut():
    print("\na cut is a ring cut only when the ring through it is small")
    import math

    from chemchi.core.geometry import bonds
    from chemchi.core.selection import (SMALL_RING, adjacency, clean_cuts, cuts,
                                        small_ring)

    def ngon(n):
        radius = 1.5 / (2 * math.sin(math.pi / n))
        return [("C", radius * math.cos(2 * math.pi * k / n),
                 radius * math.sin(2 * math.pi * k / n), 0.0) for k in range(n)]

    def rows(found):
        return [(c.inside, c.outside, c.reasons) for c in found]

    adj6, adj8 = adjacency(6, bonds(ngon(6))), adjacency(8, bonds(ngon(8)))
    n9, n12 = ngon(9), ngon(12)
    adj9, adj12 = adjacency(9, bonds(n9)), adjacency(12, bonds(n12))

    check("the small-ring limit is eight atoms",
          SMALL_RING == 8)
    check("the smallest ring through the bond is the whole ring up to eight atoms",
          small_ring(adj6, 0, 1) == frozenset(range(6))
          and small_ring(adj8, 0, 1) == frozenset(range(8))
          and small_ring(adj9, 0, 1) is None
          and small_ring(adj12, 0, 1) is None)

    macro = cuts(n12, adj12, {0})
    check("a macrocycle's backbone bond is not a ring cut",
          rows(macro) == [(0, 1, ()), (0, 11, ())]
          and all(abs(c.distance - 1.5) < 1e-9 for c in macro)
          and all(c.clean for c in macro), f"{rows(macro)}")
    check("an eight-membered ring is a ring cut, a nine-membered one is not",
          rows(cuts(ngon(8), adj8, {0})) == [(0, 1, ("ring",)), (0, 7, ("ring",))]
          and rows(cuts(n9, adj9, {0})) == [(0, 1, ()), (0, 8, ())])

    pendant = ngon(6) + [("C", 3.0, 0.0, 0.0)]
    padj = adjacency(7, bonds(pendant))
    check("the hexagon-plus-pendant fixture has the seven bonds of the plan",
          bonds(pendant) == [(0, 1), (0, 5), (0, 6), (1, 2), (2, 3), (3, 4), (4, 5)],
          f"{bonds(pendant)}")
    check("clean_cuts takes the small ring through a cut, not the whole macrocycle",
          clean_cuts(pendant, padj, {0}) == frozenset(range(6))
          and clean_cuts(n12, adj12, {0}) == frozenset({0}),
          f"{sorted(clean_cuts(pendant, padj, {0}))} "
          f"{sorted(clean_cuts(n12, adj12, {0}))}")


def test_named_selections_are_kept_per_job():
    print("\nnamed selections live under the state directory, per job")
    import tempfile
    from chemchi.core import named

    saved = os.environ.get("XDG_STATE_HOME")
    try:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as job_dir:
            os.environ["XDG_STATE_HOME"] = tmp
            key = named.job_key(Path(job_dir), "job")
            path = named.store_path(key)

            check("the first save of a name is not a replacement, the second is",
                  named.save(key, "guest", {7, 8, 9}, SELECT_ATOMS) is False
                  and named.save(key, "guest", {7, 8, 9}, SELECT_ATOMS) is True)

            store = named.load_all(key)
            guest = store.get("guest")
            check("a selection round-trips with its atoms ascending and its geometry's shape",
                  guest is not None and guest.atoms == (7, 8, 9) and guest.n_atoms == 10
                  and guest.fingerprint == named.fingerprint(SELECT_ATOMS))
            check("the store is one file under $XDG_STATE_HOME/chemchi/selections",
                  path.parent == Path(tmp) / "chemchi" / "selections"
                  and path.suffix == ".json" and path.exists(), f"{path}")
            check("nothing is written into the job the key names",
                  os.listdir(job_dir) == [], f"{os.listdir(job_dir)}")
            check("another job's key sees no selections",
                  named.load_all(named.job_key(Path(job_dir), "other")) == {})

            changed = list(SELECT_ATOMS)
            changed[4] = ("O", -1.5, -1.82, 0.0)
            check("a selection is stale on another atom count and on other elements",
                  guest is not None
                  and named.stale(guest, SELECT_ATOMS) is None
                  and named.stale(guest, SELECT_ATOMS[:9])
                  == "saved for a geometry of 10 atoms; this one has 9"
                  and named.stale(guest, changed)
                  == "saved for a geometry with other elements")

            def message(call):
                try:
                    call()
                except ValueError as error:
                    return str(error)
                return None

            check("a name with a space and an empty selection are refused, by message",
                  message(lambda: named.save(key, "bad name", {0}, SELECT_ATOMS))
                  == "not a selection name: 'bad name' (letters, digits, _ . -, at most 40)"
                  and message(lambda: named.save(key, "x", frozenset(), SELECT_ATOMS))
                  == "nothing selected: nothing to save")

            check("deleting names the selection once, then says it is not there",
                  named.delete(key, "guest") is True and named.delete(key, "guest") is False)

            path.write_text('{"schema": 2, "selections": {}}')
            check("a store of another schema reads as nothing", named.load_all(key) == {})
            path.write_text('{"schema": 1, "selections": {"good": {"atoms": [1],'
                            ' "n_atoms": 2, "fingerprint": "abc", "saved_unix_s": 1.0},'
                            ' "bad": 1}}')
            found = named.load_all(key)
            check("a malformed entry is skipped, not the whole store",
                  list(found) == ["good"] and found["good"].atoms == (1,))

            path.write_text("not json")
            check("a store that is not JSON reads as nothing", named.load_all(key) == {})
    finally:
        if saved is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = saved


def test_edits_move_one_side_and_report_contacts():
    print("\nan edit moves one side rigidly and reports the contacts it makes")
    from chemchi.core.edit import (EditError, bond_changes, rotate_bond,
                                   set_dihedral, set_distance)
    from chemchi.core.geometry import measure

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    G = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("O", 2.1, 1.2, 0.0),
         ("O", 2.1, -1.9, 0.0), ("H", -0.5, 0.9, 0.0), ("H", -0.5, -0.9, 0.0)]
    RING = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 0.75, 1.3, 0.0)]

    def coord(atoms, index):
        element, x, y, z = atoms[index]
        return element, round(x, 6), round(y, 6), round(z, 6)

    def contact(result):
        if result.closest is None:
            return None
        distance, a, b = result.closest
        return round(distance, 4), a, b

    ninety = rotate_bond(F, 0, 1, 90.0)
    check("rotate_bond turns the smaller side and names both sides",
          ninety.moved == [0, 2] and ninety.fixed == 1 and ninety.mover == 0
          and ninety.fixed_side == 3
          and coord(ninety.atoms, 2) == ("H", -0.5, 0.0, -1.0)
          and [coord(ninety.atoms, k) for k in (0, 1, 3, 4)]
          == [coord(F, k) for k in (0, 1, 3, 4)])

    turned = rotate_bond(F, 0, 1, 90.0, move=1)
    check("every dihedral across the bond grows by the angle, whichever side moves",
          round(measure(F, [2, 0, 1, 3])[1], 6) == 0.0
          and round(measure(ninety.atoms, [2, 0, 1, 3])[1], 6) == 90.0
          and turned.moved == [1, 3, 4]
          and coord(turned.atoms, 3) == ("O", 2.0, 0.0, 1.0)
          and coord(turned.atoms, 4) == ("H", 2.0, -1.0, 1.0)
          and round(measure(turned.atoms, [2, 0, 1, 3])[1], 6) == 90.0)

    check("a rotation that forms no bond still reports the closest new contact",
          ninety.new_bonds == [] and contact(ninety) == (2.8723, 2, 3))

    torsion = set_dihedral(F, 2, 0, 1, 3, -60.0)
    check("set_dihedral turns the bond by the difference to its target",
          torsion.moved == [0, 2] and round(torsion.before, 6) == 0.0
          and round(torsion.after, 6) == -60.0
          and coord(torsion.atoms, 2) == ("H", -0.5, 0.5, 0.866025))

    stretched = set_distance(F, 0, 1, 2.0)
    check("set_distance slides one side along the line between the atoms",
          stretched.moved == [0, 2] and round(stretched.before, 6) == 1.5
          and round(stretched.after, 6) == 2.0
          and coord(stretched.atoms, 0) == ("C", -0.5, 0.0, 0.0)
          and coord(stretched.atoms, 2) == ("H", -1.0, 1.0, 0.0))

    flipped = rotate_bond(F, 1, 3, 180.0)
    check("a half turn about the other bond moves only its far side",
          flipped.moved == [3, 4] and coord(flipped.atoms, 4) == ("H", 2.0, 1.0, -1.0)
          and contact(flipped) == (2.4495, 0, 4))

    g_flipped = rotate_bond(G, 0, 1, 180.0)
    check("a rotation that forms a bond says which, and where the sides nearly touch",
          g_flipped.moved == [1, 2] and coord(g_flipped.atoms, 2) == ("O", 2.1, -1.2, 0.0)
          and [(a, b, round(d, 4)) for a, b, d in g_flipped.new_bonds] == [(2, 3, 0.7)]
          and contact(g_flipped) == (0.7, 2, 3))

    g_quarter = rotate_bond(G, 0, 1, 90.0)
    check("a quarter turn of the same bond forms nothing and misses further out",
          coord(g_quarter.atoms, 2) == ("O", 2.1, 0.0, 1.2)
          and g_quarter.new_bonds == []
          and contact(g_quarter) == (2.2472, 2, 3))

    pulled = set_distance(G, 2, 3, 2.5)
    check("a distance across separate fragments pulls one of them along the line",
          pulled.moved == [3] and round(pulled.before, 6) == 3.1
          and round(pulled.after, 6) == 2.5
          and coord(pulled.atoms, 3) == ("O", 2.1, -1.3, 0.0)
          and [(a, b, round(d, 4)) for a, b, d in pulled.new_bonds] == [(1, 3, 1.4318)]
          and pulled.closest is None)

    calls = [lambda: rotate_bond(F, 0, 3, 10),
             lambda: rotate_bond(F, 0, 1, 10, move=4),
             lambda: set_dihedral(F, 3, 0, 1, 2, 10),
             lambda: set_distance(F, 2, 3, 2.0),
             lambda: set_distance(F, 0, 1, 0),
             lambda: rotate_bond(RING, 0, 1, 10)]
    expected = ["atoms 0 and 3 are not bonded: 2.24 Å apart",
                "--move takes 0 or 1, the atoms of the edited bond",
                "atoms 3 and 2 must lie on opposite sides of the bond 0-1",
                "atoms 2 and 3 are 2.50 Å apart in one connected fragment: moving either would bend it",
                "a distance must be positive",
                "the bond 0-1 is in a ring: both sides stay connected, so neither can move alone"]
    messages = []
    for call in calls:
        try:
            call()
        except EditError as error:
            messages.append(str(error))
        else:
            messages.append(None)
    check("an impossible edit is refused with the reason",
          messages == expected, f"{messages}")

    formed, broken, bonds_after = bond_changes(G, g_flipped.atoms)
    check("bond_changes names the bond a change formed with both distances",
          [(a, b, round(d0, 4), round(d1, 4)) for a, b, d0, d1 in formed]
          == [(2, 3, 3.1, 0.7)]
          and broken == [] and bonds_after == 5)


def _oracle_maps(one_labels, one_edges, other_labels, other_edges):
    """Every bijection of the nodes of one literal graph onto another that keeps
    labels and edge labels, by trying all permutations. An edge dict maps a
    sorted node pair to its label; a missing pair is no bond."""
    import itertools

    n = len(one_labels)
    found = []
    for image in itertools.permutations(range(n)):
        if any(one_labels[i] != other_labels[image[i]] for i in range(n)):
            continue
        if all(one_edges.get((i, j)) == other_edges.get((min(image[i], image[j]),
                                                         max(image[i], image[j])))
               for i in range(n) for j in range(i + 1, n)):
            found.append(list(image))
    return found


def _literal_graphs():
    """Small graphs by hand, as (labels, edge dict): the key is a sorted node
    pair and the value the edge label."""
    cube = {(i, j): "" for i in range(8) for j in range(i + 1, 8) if bin(i ^ j).count("1") == 1}
    k33 = {(i, j): "" for i in range(3) for j in range(3, 6)}
    ring6 = {(i, i + 1): "" for i in range(5)} | {(0, 5): ""}
    triangle_and_square = {(0, 1): "", (1, 2): "", (0, 2): "", (3, 4): "", (4, 5): "",
                           (5, 6): "", (3, 6): ""}
    square = {(0, 1): "broken", (1, 2): "kept", (2, 3): "kept", (0, 3): "kept"}
    chords = {(0, 1): "formed", (1, 2): "kept", (2, 3): "broken", (0, 3): "kept", (0, 2): "kept"}
    waters = {(0, 1): "", (0, 2): "", (3, 4): "", (3, 5): ""}
    return {
        "cube": (["C"] * 8, cube), "K3,3": (["C"] * 6, k33), "C6": (["C"] * 6, ring6),
        "a triangle and a four-ring": (["C"] * 7, triangle_and_square),
        "a four-ring with one broken bond": (["C"] * 4, square),
        "a four-ring with a formed, a broken and a kept chord": (["C"] * 4, chords),
        "an N in a four-ring with one broken bond": (["C", "C", "N", "C"], square),
        "two waters": (["O", "H", "H", "O", "H", "H"], waters),
    }


def _built(graph, labels, edges):
    return graph.graph(labels, [(i, j, label) for (i, j), label in edges.items()])


def _orbits_of_oracle(labels, edges):
    group = _oracle_maps(labels, edges, labels, edges)
    return [min(image[i] for image in group) for i in range(len(labels))], group


def _graph_orbits_match_the_oracle(graph, graphs):
    wrong = []
    for name, (labels, edges) in graphs.items():
        want, _group = _orbits_of_oracle(labels, edges)
        got = graph.orbits(_built(graph, labels, edges))
        if got != want:
            wrong.append(f"{name}: {got} not {want}")
    return wrong


def _graph_automorphisms_match_the_oracle(graph, graphs):
    wrong = []
    for name, (labels, edges) in graphs.items():
        _orbits, group = _orbits_of_oracle(labels, edges)
        built = _built(graph, labels, edges)
        n = len(labels)
        fixed_sets = [(), (0,), (n - 1,), (0, 1), (1, n - 1)]
        for fixed in fixed_sets:
            for first in range(n):
                for second in range(n):
                    want = any(image[first] == second and all(image[f] == f for f in fixed)
                               for image in group)
                    if graph.automorphism(built, first, second, fixed) != want:
                        wrong.append(f"{name} {first}->{second} fixing {fixed}: not {want}")
    return wrong


def _graph_mappings_match_the_oracle(graph, graphs):
    wrong = []
    for name, (labels, edges) in graphs.items():
        n = len(labels)
        shift = [(i + 2) % n for i in range(n)]
        other_labels = [labels[shift.index(i)] for i in range(n)]
        other_edges = {(min(shift[i], shift[j]), max(shift[i], shift[j])): label
                       for (i, j), label in edges.items()}
        one = _built(graph, labels, edges)
        other = _built(graph, other_labels, other_edges)
        got = list(graph.mappings(one, other))
        want = _oracle_maps(labels, edges, other_labels, other_edges)
        if sorted(got) != sorted(want) or len(got) != len(want):
            wrong.append(f"{name}: {len(got)} mappings, {len(want)} by brute force")
        if graph.mapping(one, other) not in want:
            wrong.append(f"{name}: mapping() is not a valid isomorphism")
    return wrong


def test_graph_migration_preserves_mappings_and_orbits():
    print("\nthe graph module keeps its orbits, its mappings and their order: "
          "RDKit replaces none of them")
    from chemchi.core import graph

    graphs = _literal_graphs()
    check("orbits equal the brute-force automorphism orbits, named by the smallest node, on "
          "cube, K3,3, a six-ring, a triangle with a four-ring, labelled and coloured rings, "
          "two waters", not (wrong := _graph_orbits_match_the_oracle(graph, graphs)), str(wrong))
    labels, edges = graphs["a triangle and a four-ring"]
    classes = graph.colours(labels, [(i, j, label) for (i, j), label in edges.items()])
    check("a triangle and a disjoint four-ring: every node has degree 2, so one refinement "
          "class, and two orbits",
          len(set(classes)) == 1 and graph.orbits(_built(graph, labels, edges)) == [0, 0, 0, 3, 3, 3, 3],
          f"{classes}")
    check("one broken bond among kept ones splits a four-ring's orbits to [0, 0, 2, 2]; "
          "the plain ring is [0, 0, 0, 0]",
          graph.orbits(_built(graph, *graphs["a four-ring with one broken bond"])) == [0, 0, 2, 2]
          and graph.orbits(graph.graph(["C"] * 4, [(0, 1, ""), (1, 2, ""), (2, 3, ""), (0, 3, "")]))
          == [0, 0, 0, 0])
    benzene = graph.graph(["C"] * 6 + ["H"] * 6,
                          [(i, (i + 1) % 6, "") for i in range(6)] + [(i, i + 6, "") for i in range(6)])
    check("C6H6: carbons are one orbit and hydrogens another",
          graph.orbits(benzene) == [0] * 6 + [6] * 6, str(graph.orbits(benzene)))
    check("an automorphism between two nodes, with and without fixed nodes, matches brute force",
          not (wrong := _graph_automorphisms_match_the_oracle(graph, graphs)), "; ".join(wrong[:3]))
    check("every mapping is a valid isomorphism, the mapping set equals the brute-force set, "
          "and mapping() is one of them",
          not (wrong := _graph_mappings_match_the_oracle(graph, graphs)), "; ".join(wrong[:3]))

    prism = graph.graph(["C"] * 6, [(0, 1, ""), (1, 2, ""), (0, 2, ""), (3, 4, ""), (4, 5, ""),
                                    (3, 5, ""), (0, 3, ""), (1, 4, ""), (2, 5, "")])
    k33 = graph.graph(["C"] * 6, [(i, j, "") for i in range(3) for j in range(3, 6)])
    check("a prism and K3,3 are both 3-regular, one refinement class each, and no isomorphism",
          graph.mapping(prism, k33) is None and list(graph.mappings(prism, k33)) == [])
    one = graph.graph(["C"] * 4, [(0, 1, "formed"), (2, 3, "")])
    check("an edge label is part of the match: formed against broken has none",
          graph.mapping(one, graph.graph(["C"] * 4, [(0, 1, "broken"), (2, 3, "")])) is None)

    ring = graph.graph(["C"] * 6, [(i, (i + 1) % 6, "") for i in range(6)])
    ring_first_five = [[0, 1, 2, 3, 4, 5], [0, 5, 4, 3, 2, 1], [1, 0, 5, 4, 3, 2],
                       [1, 2, 3, 4, 5, 0], [2, 1, 0, 5, 4, 3]]
    check("the first five mappings of a six-ring onto itself come by node order, then the "
          "other's index: the order the callers' tie-breaks see",
          list(graph.mappings(ring, ring, limit=5)) == ring_first_five)
    single = graph.graph(["C"] * 4, [(1, 3, "broken")])
    bonded = graph.graph(["C"] * 4, [(2, 3, "broken")])
    in_order = [[0, 2, 1, 3], [1, 2, 0, 3], [0, 3, 1, 2], [1, 3, 0, 2]]
    check("a bond's two ends come first (class size, then degree, then index), so the order is "
          "(m1, m3, m0, m2), not index order",
          list(graph.mappings(single, bonded)) == in_order, str(list(graph.mappings(single, bonded))))
    check("the limit cuts that order at the first mappings, and a limit of 0 yields none",
          list(graph.mappings(single, bonded, limit=2)) == in_order[:2]
          and list(graph.mappings(single, bonded, limit=0)) == [])
    cube_labels, cube_edges = graphs["cube"]
    cube = _built(graph, cube_labels, cube_edges)
    group = sorted(_oracle_maps(cube_labels, cube_edges, cube_labels, cube_edges))
    check("48 cube automorphisms, and under a limit of 10 the first ten in node order",
          len(group) == 48 and list(graph.mappings(cube, cube)) == group
          and list(graph.mappings(cube, cube, limit=10)) == group[:10])
    check("a graph with one node order is the identity; another order of the same graph is not",
          graph.identity_isomorphism(ring, ring)
          and graph.mapping(ring, ring) == list(range(6))
          and not graph.identity_isomorphism(
              single, graph.graph(["C"] * 4, [(2, 3, "broken")]))
          and not graph.identity_isomorphism(graph.graph(["C", "H"], []), graph.graph(["H", "C"], []))
          and not graph.identity_isomorphism(
              graph.graph(["C"] * 2, [(0, 1, "kept")]), graph.graph(["C"] * 2, [(0, 1, "formed")])))


def _the_edits_turn_in_closed_form(close, atoms):
    import math

    from chemchi.core.edit import EditError, rotate_bond, set_angle, set_dihedral

    # The seams: the same turn through the three edits, in closed form.
    phi = math.radians(-170.0)
    D = [("H", -0.5, 1.0, 0.0), ("C", 0.0, 0.0, 0.0), ("O", 1.5, 0.0, 0.0),
         ("N", 2.0, math.cos(phi), math.sin(phi))]
    wrapped = set_dihedral(D, 0, 1, 2, 3, 170.0)
    check("a dihedral from -170 to 170 turns the short way, -20 degrees across -180",
          close(wrapped.atoms[3], (2.0, math.cos(math.radians(170.0)), math.sin(math.radians(170.0))))
          and wrapped.moved == [2, 3] and round(wrapped.after, 6) == 170.0,
          str(wrapped.atoms[3]))
    check("the atoms on the fixed side stay put", wrapped.atoms[:3] == D[:3])
    spun = rotate_bond(D, 1, 2, 90.0)
    check("rotate_bond turns the moving arm by +90 about the bond",
          close(spun.atoms[3], (2.0, math.cos(phi + math.pi / 2), math.sin(phi + math.pi / 2))),
          str(spun.atoms[3]))
    A = [("O", 1.3, 0.0, 0.0), ("H", 2.3, 0.0, 0.0), ("C", 0.0, 0.0, 0.0),
         ("N", 0.0, 1.4, 0.0), ("H", 0.0, 2.4, 0.0)]
    opened = set_angle(A, 0, 2, 3, 120.0)
    check("set_angle turns the C arm from 90 to 120 about the vertex, in the plane",
          opened.moved == [3, 4]
          and close(opened.atoms[3], (1.4 * math.cos(math.radians(120.0)), 1.4 * math.sin(math.radians(120.0)), 0.0))
          and close(opened.atoms[4], (2.4 * math.cos(math.radians(120.0)), 2.4 * math.sin(math.radians(120.0)), 0.0))
          and opened.atoms[:3] == A[:3],
          str(opened.atoms[3:]))
    RING = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 0.75, 1.3, 0.0)]
    try:
        rotate_bond(RING, 0, 1, 30.0)
        refused = ""
    except EditError as error:
        refused = str(error)
    check("a ring bond is refused", "ring" in refused, refused)
    try:
        rotate_bond(atoms, 0, 5, 30.0)
        refused = ""
    except EditError as error:
        refused = str(error)
    check("a pair that is not a bond is refused", refused == "atoms 0 and 5 are not bonded: 2.29 Å apart", refused)


def test_rotation_migration_preserves_subset_and_sign():
    print("\nthe turn of an edit keeps its subset, its handedness and its coordinates")
    import copy

    from chemchi.core.edit import _turn

    # Atom 0 is the origin; no other atom is on the z axis or on the x axis.
    ATOMS = [("C", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.5), ("N", 0.0, 2.0, -1.0),
             ("O", -1.5, 0.5, 2.0), ("S", 3.0, 1.0, 1.0), ("F", 0.5, -1.0, -2.0)]
    MOVED = [3, 1, 2]
    ORIGIN = (0.0, 0.0, 0.0)

    def close(got, want):
        return all(abs(a - b) <= 1e-10 for a, b in zip(got[1:], want))

    def turned(origin, axis, degrees, moved=MOVED):
        before = copy.deepcopy(ATOMS)
        out = _turn(ATOMS, moved, origin, axis, degrees)
        assert ATOMS == before
        return out

    def agrees(out, expected):
        return (len(out) == len(ATOMS)
                and all(o[0] == a[0] for o, a in zip(out, ATOMS))
                and all(close(out[i], want) for i, want in expected.items()))

    # +90 degrees about +z maps (x, y, z) to (-y, x, z): written out by hand.
    z_quarter = {1: (0.0, 1.0, 0.5), 2: (-2.0, 0.0, -1.0), 3: (-0.5, -1.5, 2.0)}
    out = turned(ORIGIN, (0.0, 0.0, 1.0), 90.0)
    check("+90 about +z: (1,0,.5) -> (0,1,.5), (0,2,-1) -> (-2,0,-1), (-1.5,.5,2) -> (-.5,-1.5,2)",
          agrees(out, z_quarter), str(out[1:4]))
    check("a non-unit axis (0,0,2) turns the same", agrees(turned(ORIGIN, (0.0, 0.0, 2.0), 90.0), z_quarter))
    check("-270 degrees is +90", agrees(turned(ORIGIN, (0.0, 0.0, 1.0), -270.0), z_quarter))
    check("450 degrees is +90", agrees(turned(ORIGIN, (0.0, 0.0, 1.0), 450.0), z_quarter))
    check("a reversed axis (0,0,-3) turns -90 the way +z turns +90",
          agrees(turned(ORIGIN, (0.0, 0.0, -3.0), -90.0), z_quarter))
    check("-90 about +z maps (x, y, z) to (y, -x, z)",
          agrees(turned(ORIGIN, (0.0, 0.0, 1.0), -90.0),
                 {1: (0.0, -1.0, 0.5), 2: (2.0, 0.0, -1.0), 3: (0.5, 1.5, 2.0)}))
    check("180 about z maps (x, y, z) to (-x, -y, z)",
          agrees(turned(ORIGIN, (0.0, 0.0, 1.0), 180.0),
                 {1: (-1.0, 0.0, 0.5), 2: (0.0, -2.0, -1.0), 3: (1.5, -0.5, 2.0)}))
    check("-180 equals +180", agrees(turned(ORIGIN, (0.0, 0.0, 1.0), -180.0),
                                      {1: (-1.0, 0.0, 0.5), 2: (0.0, -2.0, -1.0), 3: (1.5, -0.5, 2.0)}))
    check("360 degrees is the identity",
          agrees(turned(ORIGIN, (0.0, 0.0, 1.0), 360.0), {i: ATOMS[i][1:] for i in range(6)}))
    check("+90 about +x maps (x, y, z) to (x, -z, y)",
          agrees(turned(ORIGIN, (4.0, 0.0, 0.0), 90.0),
                 {1: (1.0, -0.5, 0.0), 2: (0.0, 1.0, 2.0), 3: (-1.5, -2.0, 0.5)}))
    # An origin off the axis: p' = origin + R (p - origin).
    check("+90 about z through (1,1,0)",
          agrees(turned((1.0, 1.0, 0.0), (0.0, 0.0, 1.0), 90.0),
                 {1: (2.0, 1.0, 0.5), 2: (0.0, 0.0, -1.0), 3: (1.5, -1.5, 2.0)}))

    out = turned(ORIGIN, (0.0, 0.0, 1.0), 90.0)
    check("only the moved atoms change; the others are the same objects",
          all(out[i] is ATOMS[i] for i in (0, 4, 5)) and all(out[i] != ATOMS[i] for i in MOVED))
    check("the result is a new list and the input keeps its values",
          out is not ATOMS and ATOMS[1] == ("H", 1.0, 0.0, 0.5))
    check("no atom moved leaves every atom as it was",
          all(a is b for a, b in zip(_turn(ATOMS, [], ORIGIN, (0.0, 0.0, 1.0), 90.0), ATOMS)))
    check("atoms on the axis do not move",
          _turn([("C", 0.0, 0.0, 3.0)], [0], ORIGIN, (0.0, 0.0, 5.0), 77.0) == [("C", 0.0, 0.0, 3.0)])

    _the_edits_turn_in_closed_form(close, ATOMS)


def test_set_angle_turns_one_arm():
    print("\nset_angle turns one arm about the vertex and keeps every bond length")
    from chemchi.core.edit import (EditError, selection_problem, set_angle, set_dihedral,
                                   set_distance, set_text, set_value)
    from chemchi.core.geometry import measure

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    RING = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 0.75, 1.3, 0.0)]
    RING2 = RING + [("H", 2.0, -0.9, 0.0)]
    LINE = [("C", 0.0, 0.0, 0.0), ("C", 1.2, 0.0, 0.0), ("H", 2.2, 0.0, 0.0)]

    def coord(atoms, index):
        element, x, y, z = atoms[index]
        return element, round(x, 6), round(y, 6), round(z, 6)

    def contact(result):
        if result.closest is None:
            return None
        distance, a, b = result.closest
        return round(distance, 4), a, b

    def message(call):
        try:
            call()
        except EditError as error:
            return str(error)
        return None

    wide = set_angle(F, 0, 1, 3, 90.0)
    check("set_angle turns C's arm when the two arms tie, naming both sides",
          wide.moved == [3, 4] and wide.fixed == 0 and wide.mover == 3
          and wide.fixed_side == 2
          and round(wide.before, 6) == 116.565051
          and round(wide.after, 6) == 90.0)

    check("the moving arm turns rigidly and the fixed atoms stay put",
          coord(wide.atoms, 3) == ("O", 1.5, 1.118034, 0.0)
          and coord(wide.atoms, 4) == ("H", 1.5, 1.118034, 1.0)
          and [coord(wide.atoms, k) for k in (0, 1, 2)]
          == [coord(F, k) for k in (0, 1, 2)])

    check("the arm's bond lengths are kept and the new contacts reported",
          round(measure(wide.atoms, [1, 3])[1], 6) == 1.118034
          and round(measure(wide.atoms, [3, 4])[1], 6) == 1.0
          and wide.new_bonds == [] and contact(wide) == (2.0035, 2, 3))

    moved_a = set_angle(F, 0, 1, 3, 90.0, move=0)
    check("move=0 turns A's arm instead, by the same angle",
          moved_a.moved == [0, 2]
          and coord(moved_a.atoms, 0) == ("C", 0.158359, 0.67082, 0.0)
          and coord(moved_a.atoms, 2) == ("H", 0.158359, 1.788854, 0.0)
          and round(moved_a.after, 6) == 90.0
          and contact(moved_a) == (2.0035, 2, 3))

    check("a vertex not bonded to an outer atom is refused with the bond angle when one exists",
          message(lambda: set_angle(F, 3, 1, 4, 100.0))
          == "the angle 3-1-4 is not a bond angle: 1 is not bonded to 4 (1.50 Å); "
             "the bond angle of these atoms is 1-3-4, now 90.0°")

    check("the hint is left out when the three atoms hold no bond angle",
          message(lambda: set_angle(F, 0, 1, 4, 100.0))
          == "the angle 0-1-4 is not a bond angle: 1 is not bonded to 4 (1.50 Å)")

    ring_arm = set_angle(RING2, 0, 1, 3, 100.0)
    check("an arm whose bond is in a ring stays put and the other moves alone",
          ring_arm.moved == [3] and ring_arm.fixed_side is None
          and round(ring_arm.after, 6) == 100.0
          and message(lambda: set_angle(RING2, 0, 1, 3, 100.0, move=0))
          == "the bond 1-0 is in a ring: both sides stay connected, so neither can move alone")

    check("both arms in a ring is refused",
          message(lambda: set_angle(RING, 0, 1, 2, 70.0))
          == "the bonds 1-0 and 1-2 are both in a ring: neither arm can move alone")

    check("three atoms in a line have no plane to turn in",
          message(lambda: set_angle(LINE, 0, 1, 2, 120.0))
          == "the angle 0-1-2 is 180.0°: its atoms are in a line, "
             "so the plane to turn in is undefined")

    check("a target outside (0, 180) or a foreign move atom is refused",
          message(lambda: set_angle(F, 0, 1, 3, 180.0))
          == "an angle must lie strictly between 0 and 180 degrees"
          and message(lambda: set_angle(F, 0, 1, 3, 0.0))
          == "an angle must lie strictly between 0 and 180 degrees"
          and message(lambda: set_angle(F, 0, 1, 3, 90.0, move=2))
          == "--move takes 0 or 3, the outer atoms of the angle")

    check("set_value dispatches on the count to distance, angle and dihedral",
          set_value(F, (0, 1), 2.0).atoms == set_distance(F, 0, 1, 2.0).atoms
          and set_value(F, (0, 1, 3), 90.0).atoms == set_angle(F, 0, 1, 3, 90.0).atoms
          and round(set_value(F, (2, 0, 1, 3), -60.0).after, 6) == -60.0
          and message(lambda: set_value(F, (0,), 1.0))
          == "pick 2, 3 or 4 atoms: a distance, an angle or a dihedral")

    check("selection_problem names what set_value would refuse and nothing else",
          selection_problem(F, (3, 1, 4))
          == "the angle 3-1-4 is not a bond angle: 1 is not bonded to 4 (1.50 Å); "
             "the bond angle of these atoms is 1-3-4, now 90.0°"
          and selection_problem(F, (0, 1, 3)) is None
          and selection_problem(F, (2, 4))
          == "atoms 2 and 4 are 2.69 Å apart in one connected fragment: "
             "moving either would bend it"
          and selection_problem(F, (0,)) is None
          and selection_problem(F, (0, 99)) is None)

    check("set_text names the edit, its target and the value it started from",
          set_text((0, 1, 3), set_angle(F, 0, 1, 3, 90.0))
          == "set angle 0-1-3 to 90.0° (was 116.6°)"
          and set_text((0, 1), set_distance(F, 0, 1, 2.0))
          == "set distance 0-1 to 2.000 Å (was 1.500 Å)"
          and set_text((2, 0, 1, 3), set_dihedral(F, 2, 0, 1, 3, -60.0))
          == "set dihedral 2-0-1-3 to -60.0° (was 0.0°)")


def test_an_angle_edit_reports_near_misses():
    print("\nan angle edit reports near misses beyond the pairs it already holds")
    import math

    from chemchi.core.edit import rotate_bond, set_angle

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]

    def coord(atoms, index):
        element, x, y, z = atoms[index]
        return element, round(x, 6), round(y, 6), round(z, 6)

    def contact(result):
        if result.closest is None:
            return None
        distance, a, b = result.closest
        return round(distance, 4), a, b

    one_atom = set_angle(F, 1, 3, 4, 120.0)
    check("a one-atom arm now reports the near miss that touching the vertex hid",
          one_atom.moved == [4]
          and coord(one_atom.atoms, 4) == ("H", 2.223607, 1.447214, 0.866025)
          and contact(one_atom) == (2.7909, 0, 4))

    wide = set_angle(F, 0, 1, 3, 90.0)
    check("an angle skips its 1-2 and 1-3 pairs; a rotation keeps today's rule",
          round(math.dist(wide.atoms[1][1:], wide.atoms[4][1:]), 4) == 1.5
          and round(math.dist(wide.atoms[0][1:], wide.atoms[3][1:]), 4) == 1.8708
          and contact(wide) == (2.0035, 2, 3)
          and contact(rotate_bond(F, 0, 1, 90.0)) == (2.8723, 2, 3))


def test_an_edit_reuses_the_bonds_it_starts_from():
    print("\nan edit asks once for the bonds of the geometry it starts from")

    from chemchi.core import edit
    from chemchi.core.edit import set_value

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]

    calls = []
    real_bonds = edit.bonds
    saved_cache = edit._PAIRS

    def counted(atoms):
        calls.append(atoms)
        return real_bonds(atoms)

    edit.bonds = counted
    edit._PAIRS = (None, [])
    try:
        set_value(F, (0, 1, 3), 90.0)
        set_value(F, (0, 1, 3), 90.0)
    finally:
        edit.bonds = real_bonds
        edit._PAIRS = saved_cache

    check("two set_values on the same list search its bonds once, plus once per new geometry",
          len(calls) == 3, f"{len(calls)} calls")


def test_a_group_moves_rigidly():
    print("\na group moves rigidly away from the reference atoms")
    import math

    from chemchi.core.edit import move_group, move_text

    def coord(atoms, index):
        element, x, y, z = atoms[index]
        return element, round(x, 9), round(y, 9), round(z, 9)

    def message(call):
        try:
            call()
        except ValueError as error:
            return str(error)
        return None

    before = [tuple(atom) for atom in MOVE_ATOMS]
    move = move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, distance=1.0)
    check("a distance move shifts only the group, along the reference->group line",
          coord(move.atoms, 2) == ("O", 5.0, 0.0, 0.0)
          and [tuple(move.atoms[k]) for k in (0, 1, 5)]
          == [before[k] for k in (0, 1, 5)]
          and all(abs(a - b) < 1e-9 for a, b in zip(move.direction, (1.0, 0.0, 0.0)))
          and move.moved == [2, 3, 4] and move.distance == 1.0
          and move.new_bonds == [] and move.passed == []
          and round(move.closest[0], 4) == 2.0427
          and move.closest[1:] in ((3, 5), (4, 5)))
    check("the input list is unchanged", [tuple(atom) for atom in MOVE_ATOMS] == before)

    back = move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, distance=-1.0)
    check("a negative distance moves toward the reference and names the bond it forms",
          len(back.new_bonds) == 1
          and [(a, b, round(d, 9)) for a, b, d in back.new_bonds] == [(1, 2, 1.5)])

    clear = move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, until_clear=2.8)
    check("until-clear finds the first clear placement and names what it passed",
          round(clear.distance, 6) == 6.3 and clear.passed == [5]
          and abs(math.dist(clear.atoms[2][1:], clear.atoms[5][1:]) - 2.8) < 1e-9)

    wider = move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, until_clear=3.0)
    check("a wider clear distance moves further and passes the same atom",
          round(wider.distance, 6) == 6.5 and wider.passed == [5])

    check("a group already clear need not move",
          message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, until_clear=2.5))
          == "nothing is closer than 2.50 Å to the group already: it need not move")

    check("a group bonded to the rest is refused with the bond it would stretch",
          message(lambda: move_group(MOVE_ATOMS, {2, 3}, {0, 1}, distance=1.0))
          == "the group is bonded to the rest: 2 O-4 H 0.96 Å; a rigid move would stretch it "
             "(select the whole molecule, or move a group that is not bonded)")

    check("an atom in both the group and the reference is refused",
          message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {1, 2}, distance=1.0))
          == "atom 2 is in both the group and the reference")

    centred = [("C", -2.0, 0.0, 0.0), ("C", 2.0, 0.0, 0.0), ("He", 0.0, 0.0, 0.0)]
    check("centres on top of each other give no direction",
          message(lambda: move_group(centred, {2}, {0, 1}, distance=1.0))
          == "the group's centre is 0.00 Å from the reference's centre, too close to give "
             "a direction: choose reference atoms off to one side (for a guest in a cavity, "
             "the far rim's atoms)")

    check("an empty group or reference, a zero amount and an out-of-range atom are refused",
          message(lambda: move_group(MOVE_ATOMS, set(), {0, 1}, distance=1.0))
          == "the group is empty"
          and message(lambda: move_group(MOVE_ATOMS, {2}, set(), distance=1.0))
          == "no reference atoms to move away from"
          and message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, distance=0.0))
          == "a move of 0 Å changes nothing"
          and message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, until_clear=0.0))
          == "--until-clear needs a distance above 0 Å"
          and message(lambda: move_group(MOVE_ATOMS, {2, 6}, {0, 1}, distance=1.0))
          == "atom 6 is out of range: the geometry has 6 atoms (0-5)"
          and message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 9}, distance=1.0))
          == "atom 9 is out of range: the geometry has 6 atoms (0-5)")

    check("move_text names the group, the amount and the reference",
          move_text({2, 3, 4}, {0, 1}, move)
          == "move 3 atoms (2:4) +1.00 Å away from 0:1")

    check("a missing or doubled amount is refused before anything else",
          message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}))
          == "give exactly one of distance and until_clear"
          and message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, distance=1.0,
                                         until_clear=2.0))
          == "give exactly one of distance and until_clear")


def test_a_draft_is_a_new_job_beside_the_old():
    print("\na draft is a new job directory beside the source, and never in it")
    import tempfile

    from chemchi.core.draft import (Draft, DraftError, write_draft,
                                    xyz_text)
    from chemchi.core.edit import set_angle
    from chemchi.core.geometry import read_xyz

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    atoms = set_angle(F, 0, 1, 3, 90.0).atoms
    note = "f · input geometry · set angle 0-1-3 to 90.0° (was 116.6°)"
    source = ("! B97-3c Opt\n* xyz 0 1\n"
              + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in F) + "*\n")

    def message(call):
        try:
            call()
        except DraftError as error:
            return str(error)
        return None

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "f").mkdir()
        (root / "f" / "job.inp").write_text(source)
        job = Job(root / "f", "job", root)
        job.refresh(Liveness(None, "mtime"))

        draft = write_draft(job, atoms, root / "f_edit1", note)
        check("write_draft returns the new job's paths and no warnings",
              draft == Draft(root / "f_edit1", root / "f_edit1" / "job.inp",
                             root / "f_edit1" / "job.xyz", []),
              f"{draft}")

        check("the draft input is the source with a note line and an xyzfile line",
              draft.input.read_text()
              == f"# chemchi draft: {note}\n! B97-3c Opt\n* xyzfile 0 1 job.xyz\n",
              repr(draft.input.read_text()))

        xyz = read_xyz(draft.geometry)
        check("the draft XYZ holds the edited geometry under the note",
              draft.geometry.read_text().splitlines()[0] == "5"
              and draft.geometry.read_text().splitlines()[1] == note
              and (xyz[3][0],) + tuple(round(v, 6) for v in xyz[3][1:])
              == ("O", 1.5, 1.118034, 0.0),
              f"{xyz}")

        (root / "s").mkdir()
        (root / "s" / "job.inp").write_text(
            "! B97-3c OptTS Freq\n%moinp \"guess.gbw\"\n* xyzfile -1 2 start.xyz\n")
        (root / "s" / "start.xyz").write_text(xyz_text(F, "start"))
        (root / "s" / "guess.gbw").write_bytes(b"x")
        job_s = Job(root / "s", "job", root)
        job_s.refresh(Liveness(None, "mtime"))
        written_s = write_draft(job_s, F, root / "s_edit1", "n")
        check("a * xyzfile source keeps everything but its geometry line, and names the file left behind",
              written_s.input.read_text()
              == "# chemchi draft: n\n! B97-3c OptTS Freq\n%moinp \"guess.gbw\"\n"
                 "* xyzfile -1 2 job.xyz\n"
              and written_s.warnings == ["the input names guess.gbw, which is beside "
                                         "the source input and not in the draft"],
              f"{written_s.input.read_text()!r} {written_s.warnings}")

        before = (root / "f_edit1" / "job.inp").read_text()
        check("an existing draft directory is refused and its input left alone",
              message(lambda: write_draft(job, atoms, root / "f_edit1", note))
              == f"{root / 'f_edit1'} exists: a draft never goes into an existing directory"
              and (root / "f_edit1" / "job.inp").read_text() == before,
              f"{(root / 'f_edit1')}")

        check("a missing parent directory is refused and nothing is created",
              message(lambda: write_draft(job, atoms, root / "nope" / "x", note))
              == f"{root / 'nope'} does not exist: a draft directory is made in an existing one"
              and not (root / "nope").exists(),
              f"{root / 'nope'}")

        (root / "i").mkdir()
        (root / "i" / "job.inp").write_text("! B97-3c\n* int 0 1\nC 0 0 0 0 0 0\n*\n")
        job_i = Job(root / "i", "job", root)
        job_i.refresh(Liveness(None, "mtime"))
        check("an int geometry is refused by name and no directory is made",
              message(lambda: write_draft(job_i, F, root / "i_edit1", note))
              == "the input's geometry is `* int`: a draft replaces only "
                 "`* xyz` and `* xyzfile`"
              and not (root / "i_edit1").exists(),
              f"{root / 'i_edit1'}")

        check("a partial geometry cannot stand in for the whole system",
              message(lambda: write_draft(job, atoms[:2], root / "f_two", note))
              == "the geometry has 2 atoms but the system has 5: "
                 "a draft needs the whole system's geometry"
              and not (root / "f_two").exists(),
              f"{root / 'f_two'}")

        check("the source directory and its input are untouched",
              sorted(os.listdir(root / "f")) == ["job.inp"]
              and (root / "f" / "job.inp").read_text() == source,
              f"{sorted(os.listdir(root / 'f'))}")


def test_a_draft_takes_new_keywords():
    print("\na draft's keywords replace the source's, with a warning for a block they drop")
    import tempfile

    from chemchi.core.draft import DraftError, keyword_line, write_draft

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    body = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in F)

    def message(call):
        try:
            call()
        except DraftError as error:
            return str(error)
        return None

    check("keyword_line joins every ! line, cuts a # comment and adds the ! back",
          keyword_line("! B97-3c Opt\n! TightSCF # strict\n%maxcore 100\n")
          == "! B97-3c Opt TightSCF")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "f").mkdir()
        (root / "f" / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n" + body + "*\n")
        job = Job(root / "f", "job", root)
        job.refresh(Liveness(None, "mtime"))

        written = write_draft(job, F, root / "k1", "n", keywords="! B97-3c OptTS Freq")
        check("the new keywords line takes the source's ! line's place, no warning",
              written.input.read_text()
              == "# chemchi draft: n\n! B97-3c OptTS Freq\n* xyzfile 0 1 job.xyz\n"
              and written.warnings == [],
              f"{written.input.read_text()!r} {written.warnings}")

        written = write_draft(job, F, root / "k2", "n", keywords="B97-3c SP")
        check("a keywords line without a leading ! gets one",
              written.input.read_text().splitlines()[1] == "! B97-3c SP",
              repr(written.input.read_text()))

        (root / "n").mkdir()
        (root / "n" / "job.inp").write_text(
            "! XTB NEB-TS\n%neb\n  NEB_End_XYZFile \"end.xyz\"\nend\n* xyz 0 1\n"
            + body + "*\n")
        (root / "n" / "end.xyz").write_text("5\nend\n" + body)
        job_n = Job(root / "n", "job", root)
        job_n.refresh(Liveness(None, "mtime"))
        named = ["the input names end.xyz, which is beside the source input and not in the draft"]
        with_new = write_draft(job_n, F, root / "k3", "n", keywords="! XTB Opt")
        without = write_draft(job_n, F, root / "k4", "n")
        check("a %neb block whose keywords no longer run NEB is dropped, and so "
              "is the warning about the end file only it named",
              with_new.warnings == ["the source's %neb block was dropped: "
                                    "its keywords run no NEB"]
              and "%neb" not in with_new.input.read_text()
              and without.warnings == named,
              f"{with_new.warnings} {without.warnings}")

        check("empty keywords are refused before the directory is made",
              message(lambda: write_draft(job, F, root / "k5", "n", keywords="  "))
              == "the keywords line is empty"
              and not (root / "k5").exists(),
              f"{root / 'k5'}")


def test_a_replace_refuses_a_partial_geometry():
    print("\na replace refuses a geometry smaller than the system before it writes")
    import tempfile

    from chemchi.core.draft import DraftError, write_replace, xyz_text

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "r").mkdir()
        (root / "r" / "job.inp").write_text("! B97-3c Opt\n* xyzfile 0 1 seed.xyz\n")
        (root / "r" / "seed.xyz").write_text(xyz_text(F, "seed"))
        job = Job(root / "r", "job", root)
        job.refresh(Liveness(None, "mtime"))
        before_inp = job.inp_path.read_text()
        before_xyz = (root / "r" / "seed.xyz").read_text()

        try:
            write_replace(job, F[:2], "n")
            text = None
        except DraftError as error:
            text = str(error)

        check("a replace refuses a geometry with fewer atoms than the system",
              text == "the geometry has 2 atoms but the system has 5: "
                      "a replace needs the whole system's geometry",
              f"{text!r}")
        check("the refusal leaves the input and the geometry unchanged, with no backups",
              job.inp_path.read_text() == before_inp
              and (root / "r" / "seed.xyz").read_text() == before_xyz
              and not (root / "r" / "job.inp.bak").exists()
              and not (root / "r" / "seed.xyz.bak").exists(),
              f"{sorted(p.name for p in (root / 'r').iterdir())}")


def test_a_replace_with_inhess_does_not_warn_about_the_old_hessian():
    print("\na replace with --inhess does not warn about the Hessian it replaced")
    import tempfile

    from chemchi.core.draft import write_replace, xyz_text

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "r").mkdir()
        (root / "r" / "job.inp").write_text(
            '! B97-3c OptTS\n%geom\n  inhess Read\n  InHessName "old.hess"\n'
            'end\n* xyzfile 0 1 seed.xyz\n')
        (root / "r" / "seed.xyz").write_text(xyz_text(F, "seed"))
        (root / "r" / "old.hess").write_text("old\n")
        (root / "h").mkdir()
        (root / "h" / "new.hess").write_text("new\n")
        job = Job(root / "r", "job", root)
        job.refresh(Liveness(None, "mtime"))

        written = write_replace(job, F, "n", inhess=(root / "h" / "new.hess").resolve())

        check("the replaced Hessian is not warned about",
              not any("old.hess" in warning for warning in written.warnings),
              f"{written.warnings}")
        text = (root / "r" / "job.inp").read_text()
        check("the input names the new Hessian and no longer the old one",
              '  InHessName "../h/new.hess"' in text and "old.hess" not in text,
              f"{text!r}")


def test_qm_atoms_are_rewritten():
    print("\nQMAtoms is rewritten in a written input")
    import tempfile

    from chemchi.core.draft import (DraftError, with_qm_atoms, write_draft,
                                    write_replace)

    def message(call):
        try:
            call()
        except DraftError as error:
            return str(error)
        return None

    check("a same-line QMAtoms list is rewritten as ranges, spelling and end kept",
          with_qm_atoms("%qmmm\n  QMAtoms {0:2} end\nend\n", {0, 1, 2, 3})
          == "%qmmm\n  QMAtoms {0:3} end\nend\n")

    check("a three-line QMAtoms list keeps its layout",
          with_qm_atoms("%QMMM\nQMATOMS\n\t{61 64 120}\nEND\nEND\n", {61, 64, 120, 121})
          == "%QMMM\nQMATOMS\n\t{61 64 120:121}\nEND\nEND\n")

    check("a commented-out list is skipped for the live one",
          with_qm_atoms("# QMAtoms {9}\n%qmmm QMAtoms {1 2} end end\n", {5})
          == "# QMAtoms {9}\n%qmmm QMAtoms {5} end end\n")

    check("an input without an uncommented QMAtoms list is refused",
          message(lambda: with_qm_atoms("! B97-3c\n* xyz 0 1\n*\n", {0}))
          == "the input has no QMAtoms { } list to change: "
             "take a multilayer job's input with derive --like JOB"
          and message(lambda: with_qm_atoms("# QMAtoms {9}\n", {0}))
          == "the input has no QMAtoms { } list to change: "
             "take a multilayer job's input with derive --like JOB")

    check("an empty QM region is refused",
          message(lambda: with_qm_atoms("%qmmm QMAtoms {1 2} end end\n", frozenset()))
          == "the QM region would be empty")

    body = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "q").mkdir()
        (root / "q" / "job.inp").write_text(
            "%qmmm\n  QMAtoms {0:2} end end\n* xyz 0 1\n" + body + "*\n")
        job = Job(root / "q", "job", root)
        job.refresh(Liveness(False, "process"))

        draft = write_draft(job, SELECT_ATOMS, root / "q_draft", "n", qm_atoms={7, 8, 9})
        check("write_draft rewrites QMAtoms when asked",
              "QMAtoms {7:9}" in draft.input.read_text(),
              repr(draft.input.read_text()))

        write_replace(job, SELECT_ATOMS, "n", qm_atoms={0})
        check("write_replace rewrites the source input's QMAtoms and keeps a .bak",
              "QMAtoms {0}" in job.inp_path.read_text()
              and (root / "q" / "job.inp.bak").is_file()
              and "QMAtoms {0:2}" in (root / "q" / "job.inp.bak").read_text(),
              f"{job.inp_path.read_text()!r} "
              f"{sorted(p.name for p in (root / 'q').iterdir())}")


def test_a_draft_header_keeps_only_provenance():
    print("\na draft's header keeps its Provenance lines, never the source's Note")
    from chemchi.core.draft import _with_note, _with_provenance, _without_header

    check("leading comments and blank lines go, later comments stay",
          _without_header("# a\n\n  # b\n! B97-3c\n# kept\n* xyz 0 1\n*\n")
          == "! B97-3c\n# kept\n* xyz 0 1\n*\n")
    check("an input with no header is unchanged",
          _without_header("! XTB\n") == "! XTB\n")
    check("a kept header keeps its Provenance lines in order and drops the Note",
          _with_provenance("# the source's note\n# chemchi draft: a\n  # chemchi new: b\n"
                           "! XTB\n")
          == "# chemchi draft: a\n  # chemchi new: b\n! XTB\n"
          and _with_provenance("! XTB\n") == "! XTB\n")
    check("the new job's own Note goes after the Provenance lines, one line each",
          _with_note("# chemchi draft: a\n! XTB\n", "why\nand what for")
          == "# chemchi draft: a\n# why\n# and what for\n! XTB\n"
          and _with_note("! XTB\n", None) == "! XTB\n"
          and _with_note("! XTB\n", "why\n") == "# why\n! XTB\n")


def test_with_scan_writes_the_block():
    print("\na %geom Scan block is written and the optimisation Hessian lines go")
    from chemchi.core.draft import (DraftError, _scan_number, opt_hessian_lines,
                                    with_scan)
    from chemchi.core.orca_input import OPTIMIZER_RUN_TYPES

    def message(call):
        try:
            call()
        except DraftError as error:
            return str(error)
        return None

    written = with_scan("! B97-3c Opt\n%geom\n  MaxIter 400\n  Calc_Hess true\nend\n"
                        "* xyzfile 0 1 job.xyz\n", "B", [0, 1], 0.96, 2.0, 5)
    check("a Scan goes into the input's %geom; its own lines stay, in order",
          written == "! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\n"
                     "  MaxIter 400\nend\n* xyzfile 0 1 job.xyz\n",
          repr(written))
    check("the written input keeps no Calc_Hess", "Calc_Hess" not in written, repr(written))

    angle = with_scan("# x\n%geom\n  Recalc_Hess 50\nend\n* xyz 0 1\n*\n",
                      "A", [0, 1, 2], 104.4703, 62.0, 13)
    check("Recalc_Hess goes and the angle is written without trailing zeros",
          "Recalc_Hess" not in angle and "    A 0 1 2 = 104.4703, 62, 13" in angle,
          repr(angle))

    check("an existing Scan block is replaced, not duplicated",
          with_scan("! x\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\nend\n"
                    "* xyz 0 1\n*\n", "B", [0, 1], 0.96, 2, 5)
          == "! x\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n* xyz 0 1\n*\n")
    check("the manual's `%geom Scan` opener is replaced too",
          with_scan("! Opt\n%geom Scan\n  B 0 1 = 1.0, 2.0, 3\n  end\nend\n"
                    "* xyz 0 1\n*\n", "B", [0, 1], 0.96, 2, 5)
          == "! Opt\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n* xyz 0 1\n*\n")
    check("an input without a %geom gets one before the geometry line",
          with_scan("! x\n* xyzfile 0 1 job.xyz\n", "B", [0, 1], 0.96, 2, 5)
          == "! x\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n"
             "* xyzfile 0 1 job.xyz\n")
    check("a one-line %geom is refused rather than guessed at",
          message(lambda: with_scan("! x\n%geom MaxIter 10 end\n* xyz 0 1\n*\n",
                                    "B", [0, 1], 1, 2, 3))
          == "the input's %geom block is on one line: derive cannot place a Scan in it")
    check("a value's four decimals are kept", _scan_number(3.0473) == "3.0473")
    check("a value's two decimals are kept", _scan_number(1.45) == "1.45")
    check("a whole number drops its decimal point", _scan_number(62.0) == "62")
    check("the removed Hessian lines are reported in file order, comments dropped",
          opt_hessian_lines("%geom\n  Calc_Hess true\n  Recalc_Hess 50\n"
                            "# Calc_Hess false\nend\n")
          == ["Calc_Hess true", "Recalc_Hess 50"])
    check("the optimizer run types are the ones a %geom Scan acts on",
          "tightopt" in OPTIMIZER_RUN_TYPES and "scants" in OPTIMIZER_RUN_TYPES
          and "freq" not in OPTIMIZER_RUN_TYPES)


def test_a_draft_carries_a_scan():
    print("\na draft writes the Scan block it was given")
    import tempfile

    from chemchi.core.draft import write_draft, xyz_text

    A = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0),
         ("O", 1.2, 0.0, 0.0)]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        (root / "src" / "job.inp").write_text(
            "! B97-3c Opt\n%geom\n  MaxIter 400\n  Calc_Hess true\nend\n"
            "* xyzfile 0 1 job.xyz\n")
        (root / "src" / "job.xyz").write_text(xyz_text(A, "seed"))
        job = Job(root / "src", "job", root)
        job.refresh(Liveness(None, "mtime"))

        d = write_draft(job, A, root / "scan", "n", keywords="! B97-3c Opt",
                        scan=("B", [0, 1], 0.96, 2.0, 5))
        check("write_draft writes the scan and drops the source's Calc_Hess",
              d.input.read_text()
              == "# chemchi draft: n\n! B97-3c Opt\n%geom\n  Scan\n"
                 "    B 0 1 = 0.96, 2, 5\n  end\n  MaxIter 400\nend\n"
                 "* xyzfile 0 1 job.xyz\n",
              repr(d.input.read_text()))
        check("the draft XYZ is the geometry it was given",
              d.geometry.read_text().startswith("4\n"), repr(d.geometry.read_text()))
        check("the draft is the directory it was asked for",
              d.directory == root / "scan", f"{d.directory}")


def test_the_input_names_every_atom_it_uses():
    print("\nthe atom numbers an input uses are read from every syntax")
    from chemchi.core.orca_input import atom_references, qm_atoms

    text = "! QM/XTB B97-3c OptTS\n# {99} in a comment\n%qmmm\n  QMATOMS\n    {0:2 5}\n  END\n  ActiveAtoms {0:9} end\nend\n%geom\n  TS_Mode {B 4 5} end\n  Constraints\n    { C 0:3 C }\n    { B 1 2 1.5 C }\n    { D 0 1 2 3 180 C }\n  end\n  Scan\n    B 1 2 = 1.0, 2.0, 5\n  end\nend\n* xyzfile 0 1 x.xyz\n"
    check("every brace group and Scan line names its atoms, comments dropped",
          atom_references(text) == [("{0:2 5}", [0, 1, 2, 5]), ("{0:9}", list(range(10))),
                                    ("{B 4 5}", [4, 5]), ("{C 0:3 C}", [0, 1, 2, 3]),
                                    ("{B 1 2 1.5 C}", [1, 2]), ("{D 0 1 2 3 180 C}", [0, 1, 2, 3]),
                                    ("Scan B 1 2", [1, 2])],
          f"{atom_references(text)}")
    check("the QM region is the first QMAtoms brace group, expanded",
          qm_atoms(text) == {0, 1, 2, 5}, f"{qm_atoms(text)}")
    check("a geometry line with no atom list has no references",
          atom_references("* xyz 0 1\n*\n") == [])


def test_the_first_geometry_is_kept():
    print("\nthe first geometry is kept, however long the run")
    import pickle

    state = JobState(path=Path("/nonexistent"))
    for cycle in range(1, 503):
        job_cycle(state, cycle)
        _geometry(state, 3, x=float(cycle))
    check("the first geometry printed survives the history dropping it",
          state.start_atoms == [("H", 1.0, 0.0, 0.0), ("H", 2.0, 0.0, 0.0),
                                ("H", 3.0, 0.0, 0.0)]
          and state.points[0].cycle != 1,
          f"{state.start_atoms} {state.points[0].cycle}")

    largest = JobState(path=Path("/nonexistent"))
    job_cycle(largest, 1)
    _geometry(largest, 5)
    _geometry(largest, 2)
    check("the largest block of the first cycle is the one kept",
          len(largest.start_atoms) == 5, f"{largest.start_atoms}")

    copied = pickle.loads(pickle.dumps(state))
    check("a pickled copy carries the first geometry too",
          copied.start_atoms == state.start_atoms, f"{copied.start_atoms}")


def test_the_log_is_named_by_the_state():
    print("\na job's log is named by its program and its log_name")
    import tempfile

    from chemchi.core.dispatch import new_parser

    from chemchi.core.parser import update_job

    with tempfile.TemporaryDirectory() as tmp:
        P = Path(tmp)
        check("an ORCA log is <stem>.out",
              JobState(path=P, stem="job").log_path() == P / "job.out")

        run = JobState(path=P, stem="run", program="xtb", log_name="run.log")
        check("another program's log is the file its banner was found in",
              run.log_path() == P / "run.log")

        no_log_parser = new_parser(P, "x", "xtb")
        no_log = no_log_parser.state
        check("a program whose log was not found has no log path",
              no_log.log_path() is None)

        (P / "x.out").write_text("not a log\n")
        update_job(no_log_parser)
        check("update_job reads no file for a state with no log",
              no_log.has_out is False and no_log.offset == 0,
              f"{no_log.has_out} {no_log.offset}")

        restarted = JobState(path=P, stem="a", program="xtb", log_name="a.log")
        restarted.cycle = 5
        restarted.reset_for_restart()
        check("a restart keeps the program and the log, drops the cycle",
              restarted.program == "xtb" and restarted.log_name == "a.log"
              and restarted.cycle == 0,
              f"{restarted.program} {restarted.log_name} {restarted.cycle}")

        refused = None
        try:
            new_parser(P, "x", "nwchem")
        except ValueError as exc:
            refused = str(exc)
        check("new_parser builds an ORCA parser and refuses an unknown program",
              isinstance(new_parser(P, "job").state, JobState)
              and new_parser(P, "job").state.program == "orca"
              and refused == "unknown program 'nwchem'",
              f"{refused}")


def test_a_job_names_the_file_it_is_read_from():
    print("\nthe job list names the file each job is read from")
    import tempfile

    from chemchi.core.discovery import JobRef, discover

    gone = Liveness(None, "mtime")
    toml = (
        "# chemchi crest job: test\n"
        'input = "job.xyz"\n'
        'runtype = "ancopt"\n'
        "threads = 2\n"
        "\n"
        "[calculation]\n"
        "\n"
        "[[calculation.level]]\n"
        'method = "gfnff"\n'
        "chrg = 0\n"
        "uhf = 0\n"
    )

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        inp_only = root / "inp_only"
        inp_only.mkdir()
        (inp_only / "job.inp").write_text(DIMER_QMXTB_INP)
        job = Job.from_ref(JobRef(inp_only, "job", "inp_only"), root)
        job.refresh(gone)
        check("an ORCA job with no log names its input",
              job.shown_file == "job.inp", f"{job.shown_file!r}")

        (inp_only / "job.out").write_text(SYNTHETIC_OUTPUT)
        job.refresh(gone)
        check("once its log exists, the ORCA job names the log",
              job.shown_file == "job.out", f"{job.shown_file!r}")

        crest_job = root / "crest_job"
        crest_job.mkdir()
        (crest_job / "job.xyz").write_text(WATER_XYZ)
        (crest_job / "job.toml").write_text(toml)
        job = Job.from_ref(JobRef(crest_job, "job", "crest_job", "crest"), root)
        job.refresh(gone)
        check("a CREST job with no log names its TOML input",
              job.shown_file == "job.toml", f"{job.shown_file!r}")

        xtb_run = root / "xtb_run"
        xtb_run.mkdir()
        (xtb_run / "slurm-7.out").write_text(XTB_OPT_LOG)
        ref = next(r for r in discover(root) if r.label == "xtb_run")
        job = Job.from_ref(ref, root)
        job.refresh(gone)
        check("an xtb run names the log it was found by",
              job.shown_file == "slurm-7.out", f"{job.shown_file!r}")

        crest_files = root / "crest_files"
        crest_files.mkdir()
        (crest_files / "crest_best.xyz").write_text(WATER_XYZ)
        ref = next(r for r in discover(root) if r.label == "crest_files")
        job = Job.from_ref(ref, root)
        job.refresh(gone)
        check("a log-less CREST run names the file its geometry is drawn from",
              job.shown_file == "crest_best.xyz", f"{job.shown_file!r}")


def test_a_renamed_run_reads_its_job_file():
    print("\na run discovery renamed reads, and keeps reading, the file that commands it")
    import tempfile

    from chemchi.core.discovery import refs_in

    xtb_line = "xtb opt.xyz --opt --chrg 0 --uhf 0\n"
    crest_line = "crest opt.xyz --gfn2\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pair = root / "pair"
        pair.mkdir()
        (pair / "opt.xyz").write_text(WATER_XYZ)
        (pair / "opt.crest").write_text(crest_line)
        (pair / "opt.xtb").write_text(xtb_line)

        refs = {ref.label: ref for ref in refs_in(pair, root)}
        job = Job.from_ref(refs["pair/opt.xtb"], root)
        check("the renamed xtb run's file is opt.xtb, not its directory",
              job.file == pair / "opt.xtb", f"{job.file}")
        shown = job.input_text()
        check("the renamed xtb run shows its own command line",
              shown is not None and shown.title == "opt.xtb"
              and shown.text == xtb_line and shown.truncated is False
              and shown.error is None, f"{shown}")

        crest = Job.from_ref(refs["pair/opt"], root)
        check("the CREST run beside it still reads opt.crest",
              crest.file == pair / "opt.crest", f"{crest.file}")
        crest_shown = crest.input_text()
        check("the CREST run shows its own command line",
              crest_shown is not None and crest_shown.title == "opt.crest"
              and crest_shown.text == crest_line and crest_shown.truncated is False
              and crest_shown.error is None, f"{crest_shown}")

        job.release()
        check("the carried stem survives the state replacement",
              job.file == pair / "opt.xtb", f"{job.file}")


def test_an_xtb_log_is_read():
    print("\nan xtb log's own markers fill the same state fields")
    import pickle

    from chemchi.core.dispatch import new_parser
    from chemchi.core.xtblog import XtbState

    P = Path("/nonexistent")

    def state_of(text):
        state = XtbState(path=P, stem="xtb")
        feed_text(state, text)
        return state

    opt = state_of(XTB_OPT_LOG)
    check("xtb's setup lines name the run",
          opt.command_line == "/opt/xtb/bin/xtb mol.xyz --ohess vtight --alpb water "
                               "--chrg -1 --uhf 1 --json"
          and opt.xtb.coordinate_file == "mol.xyz"
          and opt.xtb.omp_threads == 4
          and opt.log_charge == -1
          and opt.xtb.log_uhf == 1
          and opt.xtb.namespace is None,
          f"{opt.command_line} {opt.xtb.coordinate_file} {opt.xtb.omp_threads} "
          f"{opt.log_charge} {opt.xtb.log_uhf} {opt.xtb.namespace}")

    check("every optimization cycle is a point with its energy",
          opt.cycle == 3 and opt.max_cycles == 200
          and [p.cycle for p in opt.points] == [1, 2, 3]
          and [p.energy for p in opt.points] == [-5.07, -5.08, -5.085],
          f"{opt.cycle} {opt.max_cycles} {[(p.cycle, p.energy) for p in opt.points]}")

    check("the convergence banner, not xtboptok, says how the opt ended",
          opt.opt_converged is True and opt.opt_maxiter_reached is False
          and opt.result_geometry_file == "xtbopt.xyz",
          f"{opt.opt_converged} {opt.opt_maxiter_reached} {opt.result_geometry_file}")

    check("the frequency block's values are kept and its imaginary mode found",
          opt.frequencies == [-0.0, -0.0, 0.0, 0.0, 0.0, 0.0, -183.34, 210.44, 1600.0]
          and opt.imaginary_freqs == [-183.34]
          and opt.freqs_final is True and opt.freq_cycle is None,
          f"{opt.frequencies} {opt.imaginary_freqs} {opt.freqs_final} {opt.freq_cycle}")

    check("the final energy, the wall time and the end of the run",
          opt.final_energy == -5.085021281017 and opt.wall_time_s == 62.5
          and opt.normal_completion is True and opt.crashed_marker is False,
          f"{opt.final_energy} {opt.wall_time_s} {opt.normal_completion} "
          f"{opt.crashed_marker}")

    by_line = XtbState(path=P, stem="xtb")
    for line in XTB_OPT_LOG.split("\n")[:-1]:
        feed_line(by_line, line)
    check("feed_text leaves the state feeding each line would",
          state_fields(by_line) == state_fields(opt),
          f"{[k for k, v in state_fields(by_line).items() if v != state_fields(opt)[k]]}")

    failed = state_of(XTB_FAIL_LOG)
    check("a namespaced opt that hit MaxIter says so",
          failed.xtb.namespace == "fast" and failed.opt_maxiter_reached is True
          and failed.opt_converged is False
          and failed.result_geometry_file == "fast.xtbopt.xyz"
          and failed.max_cycles == 2,
          f"{failed.xtb.namespace} {failed.opt_maxiter_reached} {failed.opt_converged} "
          f"{failed.result_geometry_file} {failed.max_cycles}")

    errored = state_of(XTB_ERROR_LOG)
    check("a fatal error keeps its printed detail lines as crash lines",
          errored.crashed_marker is True and errored.normal_completion is False
          and errored.command_line is None
          and list(errored.crash_lines) == [
              "[ERROR] Program stopped due to fatal error",
              "-2- reading geometry input 'bad.xyz' failed",
              "-1- Error: Cannot map symbol to atomic number",
              "abnormal termination of xtb",
          ],
          f"{errored.crashed_marker} {errored.normal_completion} {errored.command_line} "
          f"{list(errored.crash_lines)}")

    built = new_parser(P, "xtb", "xtb", "xtb.out").state
    check("new_parser builds an XtbState whose log is its log_name",
          isinstance(built, XtbState) and built.program == "xtb"
          and built.log_path() == P / "xtb.out",
          f"{type(built).__name__} {built.program} {built.log_path()}")

    copied = pickle.loads(pickle.dumps(opt))
    check("a pickled xtb state is an XtbState with the same fields",
          isinstance(copied, XtbState) and state_fields(copied) == state_fields(opt),
          f"{type(copied).__name__} "
          f"{[k for k, v in state_fields(copied).items() if v != state_fields(opt)[k]]}")


def test_a_crest_log_is_read():
    print("\na CREST log's own markers fill the same state fields")
    import pickle

    from chemchi.core.crestlog import CrestState, crest_progress
    from chemchi.core.dispatch import new_parser

    P = Path("/nonexistent")

    def state_of(text):
        state = CrestState(path=P, stem="crest")
        feed_text(state, text)
        return state

    done = state_of(CREST_DONE_LOG)
    check("CREST's command input and molecular charge are read",
          done.command_line == "crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci"
          and done.log_charge == 1,
          f"{done.command_line} {done.log_charge}")

    check("the final energy, the conformer count, the runtime and the end",
          done.final_energy == -12.51234
          and done.final_energy_label == "lowest conformer"
          and done.crest.conformer_count == 3
          and done.wall_time_s == 3723.5
          and done.normal_completion is True
          and done.crashed_marker is False
          and done.result_geometry_file == "crest_best.xyz",
          f"{done.final_energy} {done.final_energy_label} {done.crest.conformer_count} "
          f"{done.wall_time_s} {done.normal_completion} {done.crashed_marker} "
          f"{done.result_geometry_file}")

    check("the last stage and metadynamics iteration are the ones kept",
          done.crest.stage == "final ensemble" and done.crest.iteration == 1
          and done.crest.mtd_total == 6 and done.crest.mtd_done == 2,
          f"{done.crest.stage} {done.crest.iteration} {done.crest.mtd_total} {done.crest.mtd_done}")

    killed = state_of(CREST_KILLED_LOG)
    check("an interrupted iteration says how far it got, with no result",
          killed.normal_completion is False and killed.crashed_marker is False
          and killed.result_geometry_file is None
          and crest_progress(killed) == "MTD iteration 2 · 1/6 MTDs",
          f"{killed.normal_completion} {killed.crashed_marker} "
          f"{killed.result_geometry_file} {crest_progress(killed)}")

    segv = state_of(CREST_SEGV_LOG)
    check("a failure before the interrupt it caused is still a crash",
          segv.crashed_marker is True
          and list(segv.crash_lines) == [
              "Program received signal SIGSEGV: Segmentation fault - invalid memory reference.",
          ]
          and segv.crest.interrupted is True,
          f"{segv.crashed_marker} {list(segv.crash_lines)} {segv.crest.interrupted}")

    stopped = state_of(CREST_INTERRUPTED_LOG)
    check("a failure after an interrupt is a stop, not a crash",
          stopped.crashed_marker is False and stopped.crest.interrupted is True
          and stopped.normal_completion is False,
          f"{stopped.crashed_marker} {stopped.crest.interrupted} {stopped.normal_completion}")

    by_line = CrestState(path=P, stem="crest")
    for line in CREST_DONE_LOG.split("\n")[:-1]:
        feed_line(by_line, line)
    check("feed_text leaves the state feeding each line would",
          state_fields(by_line) == state_fields(done),
          f"{[k for k, v in state_fields(by_line).items() if v != state_fields(done)[k]]}")

    built = new_parser(P, "crest", "crest", "crest.out").state
    copied = pickle.loads(pickle.dumps(done))
    check("new_parser builds a CrestState and a pickled one keeps its fields",
          isinstance(built, CrestState) and built.program == "crest"
          and built.log_path() == P / "crest.out"
          and isinstance(copied, CrestState)
          and state_fields(copied) == state_fields(done),
          f"{type(built).__name__} {built.program} {built.log_path()} "
          f"{type(copied).__name__} "
          f"{[k for k, v in state_fields(copied).items() if v != state_fields(done)[k]]}")


def test_parser_primitives_preserve_program_grammars():
    """#501: one option lookup and one complete-line feed for both programs,
    with each program's own grammar kept. Every expected value is a literal
    written here, from the synthetic command lines and `.CHRG`/`.UHF` files."""
    print("\n#501: the shared option lookup and line feed keep each program's grammar")
    import tempfile

    from chemchi.core.crestlog import CrestState, crest_input
    from chemchi.core.runner import start_program
    from chemchi.core.xtblog import XtbState, xtb_input

    def read_xtb_text(text, files=()):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for name, value in files:
                (path / name).write_text(f"{value}\n")
            state = XtbState(path=path, stem="xtb")
            feed_text(state, text)
            fields = xtb_input(state)
            return None if fields is None else (fields.charge, fields.mult, fields.nprocs)

    def read_crest_text(text, files=()):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for name, value in files:
                (path / name).write_text(f"{value}\n")
            state = CrestState(path=path, stem="crest")
            feed_text(state, text)
            fields = crest_input(state)
            return None if fields is None else (fields.charge, fields.mult, fields.nprocs)

    def read_xtb(command, extra="", files=()):
        return read_xtb_text(
            f"          program call               : {command}\n" + extra, files)

    def read_crest(command, extra="", files=()):
        return read_crest_text(
            " Command line input:\n"
            f" $ {command}\n" + extra, files)

    # (name, command, log lines after the command, (file name, value) pairs,
    # expected (charge, mult, nprocs)). xtb matches its flags exactly.
    xtb_rows = [
        ("the flags omitted", "xtb mol.xyz --opt", "", (), (0, 1, None)),
        ("the long forms", "xtb mol.xyz --ohess --chrg 1 --uhf 2 --parallel 4",
         "", (), (1, 3, 4)),
        ("the short forms", "xtb mol.xyz --ohess -c 1 -u 2 -P 4",
         "", (), (1, 3, 4)),
        ("a capital --CHRG is not xtb's flag", "xtb mol.xyz --ohess --CHRG 1",
         "", (), (0, 1, None)),
        ("a flag with a missing value", "xtb mol.xyz --ohess --chrg",
         "", (), (0, 1, None)),
        ("a malformed value stops the search",
         "xtb mol.xyz --ohess --chrg x --chrg 2", "", (), (0, 1, None)),
        ("the first occurrence wins", "xtb mol.xyz --ohess --chrg 2 --chrg x",
         "", (), (2, 1, None)),
        ("a zero value beats .CHRG", "xtb mol.xyz --ohess --chrg 0",
         "", ((".CHRG", 5),), (0, 1, None)),
        ("the log's charge beats the command line and .CHRG",
         "xtb mol.xyz --ohess --chrg 2",
         "          :  net charge                         -1          :\n",
         ((".CHRG", 5),), (-1, 1, None)),
        ("the command line beats .CHRG", "xtb mol.xyz --ohess --chrg 2",
         "", ((".CHRG", 5),), (2, 1, None)),
        ("the log's threads beat -P", "xtb mol.xyz --ohess -P 4",
         "          omp threads                :                     8\n",
         (), (0, 1, 8)),
        ("the files are the last resort", "xtb mol.xyz --ohess",
         "", ((".CHRG", 5), (".UHF", 3)), (5, 4, None)),
    ]
    for name, command, extra, files, expected in xtb_rows:
        got = read_xtb(command, extra, files)
        check(f"xtb: {name}", got == expected, f"{got} != {expected}")

    # (name, command, extra log lines, files, expected). CREST normalises a
    # flag's dashes and case before it looks it up.
    crest_rows = [
        ("the flags omitted", "crest mol.xyz --gfn2", "", (), (0, 1, None)),
        ("a one-dash thread flag", "crest mol.xyz --gfn2 -t 4", "", (), (0, 1, 4)),
        ("a capital --T", "crest mol.xyz --gfn2 --T 4", "", (), (0, 1, 4)),
        ("a capital --CHRG", "crest mol.xyz --gfn2 --CHRG 1", "", (), (1, 1, None)),
        ("-c is not chrg", "crest mol.xyz --gfn2 -c 1", "", (), (0, 1, None)),
        ("a flag with a missing value", "crest mol.xyz --gfn2 --chrg",
         "", (), (0, 1, None)),
        ("a malformed value stops the search",
         "crest mol.xyz --gfn2 --chrg x --chrg 2", "", (), (0, 1, None)),
        ("the first occurrence wins", "crest mol.xyz --gfn2 --chrg 2 --chrg x",
         "", (), (2, 1, None)),
        ("a zero value beats .CHRG", "crest mol.xyz --gfn2 --chrg 0",
         "", ((".CHRG", 5),), (0, 1, None)),
        ("the log's charge beats the command line and .CHRG",
         "crest mol.xyz --gfn2 --chrg 2",
         " :   Molecular charge    : -1\n", ((".CHRG", 5),), (-1, 1, None)),
        ("the command line beats .CHRG", "crest mol.xyz --gfn2 --chrg 2",
         "", ((".CHRG", 5),), (2, 1, None)),
        ("--protonate takes --chrg, else 0, ignoring the log and .CHRG",
         "crest mol.xyz --gfn2 --protonate",
         " :   Molecular charge    : 1\n", ((".CHRG", 5),), (0, 1, None)),
        ("the files are the last resort", "crest mol.xyz --gfn2",
         "", ((".CHRG", 5), (".UHF", 3)), (5, 4, None)),
    ]
    for name, command, extra, files, expected in crest_rows:
        got = read_crest(command, extra, files)
        check(f"CREST: {name}", got == expected, f"{got} != {expected}")

    xtb_complete = read_xtb_text(
        "          program call               : xtb mol.xyz --chrg 2\n"
        "          :  net charge                         -2          :\n")
    xtb_partial = read_xtb_text(
        "          program call               : xtb mol.xyz --chrg 2\n"
        "          :  net charge                         -2          :")
    check("xtb: a complete line's charge is read and a partial one is dropped",
          xtb_complete == (-2, 1, None) and xtb_partial == (2, 1, None),
          f"{xtb_complete} {xtb_partial}")
    xtb_half_line = read_xtb_text("          program call               : xtb mol.xyz")
    check("xtb: a command line with no newline yet is no identity",
          xtb_half_line is None, f"{xtb_half_line}")

    crest_complete = read_crest_text(
        " Command line input:\n"
        " $ crest mol.xyz --chrg 2\n"
        " :   Molecular charge    : -2\n")
    crest_partial = read_crest_text(
        " Command line input:\n"
        " $ crest mol.xyz --chrg 2\n"
        " :   Molecular charge    : -2")
    check("CREST: a complete line's charge is read and a partial one is dropped",
          crest_complete == (-2, 1, None) and crest_partial == (2, 1, None),
          f"{crest_complete} {crest_partial}")
    crest_half_line = read_crest_text(
        " Command line input:\n $ crest mol.xyz --chrg 2")
    check("CREST: a command line with no newline yet is no identity",
          crest_half_line is None, f"{crest_half_line}")

    # The start seam: a stand-in echoes the OMP_NUM_THREADS the runner gives
    # it, so the flag the command line names is observed where it is used.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        binary = root / "standin"
        runner_rows = [
            ("xtb -P 4", "xtb", ["-P", "4"], "4"),
            ("xtb --parallel 4", "xtb", ["--parallel", "4"], "4"),
            ("CREST -T 2", "crest", ["-T", "2"], "2"),
            ("CREST -t 2 is not the runner's spelling", "crest", ["-t", "2"], "7"),
            ("CREST --T 2 is not the runner's spelling", "crest", ["--T", "2"], "7"),
            ("a repeated -P keeps the first", "xtb", ["-P", "4", "-P", "8"], "4"),
            ("a malformed -P is no thread count", "xtb", ["-P", "x"], "7"),
        ]
        for index, (name, program, args, expected) in enumerate(runner_rows):
            job = root / f"job{index}"
            job.mkdir()
            seen = root / f"seen{index}"
            binary.write_text(
                f"#!{sys.executable}\n"
                "import os, pathlib\n"
                f"pathlib.Path({str(seen)!r}).write_text("
                "os.environ.get('OMP_NUM_THREADS', 'unset'))\n")
            binary.chmod(0o755)
            _pid, code, tail = start_program(
                binary, job, "job", [program, *args], 10.0,
                env={"OMP_NUM_THREADS": "7"})
            got = seen.read_text() if seen.is_file() else f"no start: {code} {tail}"
            check(f"runner: {name}", got == expected, f"{got} != {expected}")


def test_only_a_live_crest_search_is_provisional():  # noqa: PLR0915
    print("\nthe provisional view is offered only for a running CREST search")
    import tempfile
    import time

    from chemchi.core.paths import live_path, reaction_path

    live = Liveness(True, "process")
    gone = Liveness(False, "process")

    def job_in(d, text=CREST_RUNNING_LOG, liveness=live):
        d.mkdir(parents=True, exist_ok=True)
        (d / "crest.out").write_text(text)
        (d / "mol.xyz").write_text(WATER_XYZ)
        job = Job(d, "crest", d.parent, label="crest", program="crest", log="crest.out")
        job.refresh(liveness)
        return job

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        # The three search runtypes name themselves on the command line,
        # and a speed flag is still the same search with cheaper settings.
        for i, command in enumerate(("crest mol.xyz --gfnff", "crest mol.xyz -nci",
                                     "crest mol.xyz --entropy", "crest mol.xyz --quick",
                                     "crest mol.xyz -nci --squick",
                                     "crest mol.xyz --mquick")):
            text = CREST_RUNNING_LOG.replace(
                "crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci", command)
            view = live_path(job_in(base / f"search{i}", text))
            check(f"a running search {command!r} is live, with no conformer yet",
                  view is not None and view.kind == "ensemble" and view.points == [],
                  f"{command!r} {view}")

        # Every command-line run names Conformers first, so a screen must be
        # told from a search by the OTHER label it carries.
        screen = job_in(base / "screen", CREST_RUNNING_LOG.replace(
            "crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci",
            "crest mol.xyz --protonate"))
        check("a running screen is not a search, so not provisional",
              live_path(screen) is None and screen.input.run_types
              == ["Conformers", "Protonate"],
              f"{live_path(screen)} {screen.input}")

        # A command line can ask for another runtype with a flag the parser
        # does not label, so the run's types read `Conformers` alone.
        # Each of these switches the runtype on CREST 3.0.2 (measured).
        for i, flags in enumerate(("--opt", "--opt vtight", "--optimize", "--ancopt",
                                   "--ohess", "--sp", "--numhess", "--hess", "--dynamics",
                                   "--mdopt traj.xyz", "--screen ens.xyz", "--mdsp",
                                   "--ensemblesp", "--thermo mol.xyz", "--msreact")):
            other = job_in(base / f"other{i}", CREST_RUNNING_LOG.replace(
                "crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci",
                f"crest mol.xyz {flags}"))
            check(f"a running `crest mol.xyz {flags}` is not a search, so not provisional",
                  live_path(other) is None and other.input.run_types == ["Conformers"],
                  f"{live_path(other)} {other.input.run_types}")

        # A TOML runtype name is not a command-line flag for that: CREST
        # 3.0.2 ignores these and runs the ordinary search (measured), and
        # `--optlev` sets a level on a search.
        for i, flags in enumerate(("--singlepoint", "--scan", "--test", "--none",
                                   "--numgrad", "--mecp", "--metadynamics", "--rigidconf",
                                   "--optimize_ensemble", "--optlev vtight")):
            still = job_in(base / f"still{i}", CREST_RUNNING_LOG.replace(
                "crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci",
                f"crest mol.xyz {flags}"))
            check(f"a running `crest mol.xyz {flags}` is still a search, and live",
                  live_path(still) is not None, f"{still.input.run_types}")

        # Liveness that cannot tell: a fresh log is still called running, an
        # old one quiet -- and a quiet run is not claimed to be running, or a
        # killed run would be drawn as running for ever.
        unknown = Liveness(None, "mtime")
        fresh = job_in(base / "fresh", liveness=unknown)
        check("with liveness unknown, a fresh log is running and live",
              live_path(fresh) is not None and fresh.status is Status.RUNNING,
              f"{live_path(fresh)} {fresh.status}")
        (base / "quiet").mkdir()
        (base / "quiet" / "crest.out").write_text(CREST_RUNNING_LOG)
        (base / "quiet" / "mol.xyz").write_text(WATER_XYZ)
        (base / "quiet" / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        long_ago = time.time() - 30 * 86400
        os.utime(base / "quiet" / "crest.out", (long_ago, long_ago))
        quiet = Job(base / "quiet", "crest", base, label="crest", program="crest",
                    log="crest.out")
        quiet.refresh(unknown)
        check("a quiet run is not shown as running, whatever it left behind",
              live_path(quiet) is None and quiet.status is Status.QUIET,
              f"{live_path(quiet)} {quiet.status}")

        finished = job_in(base / "finished", CREST_DONE_LOG)
        (base / "finished" / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        finished.refresh(live)
        check("a finished run is not live: its ensemble is a result",
              live_path(finished) is None and reaction_path(finished) is not None,
              f"{live_path(finished)} {reaction_path(finished)}")

        killed = job_in(base / "killed", CREST_KILLED_LOG, gone)
        check("a killed run is not live, however its log reads",
              live_path(killed) is None and killed.status is Status.STOPPED,
              f"{live_path(killed)} {killed.status}")

        stopped = job_in(base / "stopped", CREST_RUNNING_LOG, gone)
        check("a running log whose process is gone is not live either",
              live_path(stopped) is None and stopped.status is Status.STOPPED,
              f"{live_path(stopped)} {stopped.status}")

        interrupted = job_in(base / "interrupted", CREST_INTERRUPTED_LOG)
        check("an interrupted run is not live even while its process is",
              live_path(interrupted) is None, f"{live_path(interrupted)}")

        # An ancopt run is a CREST run, but not a search: its optimization
        # cycles are its own chart, not a provisional ensemble.
        opt = job_in(base / "opt", CREST_TOML_OPT_LOG.replace(" CREST terminated normally.\n", ""))
        check("a running CREST optimization is not a search, so not provisional",
              live_path(opt) is None and opt.input is not None
              and opt.input.run_types == ["Opt"],
              f"{live_path(opt)} {opt.input}")

        orca = base / "orca"
        orca.mkdir()
        (orca / "job.inp").write_text("! B97-3c SP\n* xyz 0 1\nO 0.0 0.0 0.0\n*\n")
        (orca / "job.out").write_text("SCF SETTINGS\n")
        other = Job(orca, "job", orca.parent, label="orca")
        other.refresh(live)
        check("another program's running job has no provisional CREST view",
              live_path(other) is None and other.status is Status.RUNNING,
              f"{live_path(other)} {other.status}")


def test_a_running_crest_search_grows_its_ensemble_so_far():  # noqa: PLR0915
    print("\na running CREST search's conformers so far are read at its checkpoints")
    import tempfile

    from chemchi.core.paths import live_path, reaction_path

    live = Liveness(True, "process")
    gone = Liveness(False, "process")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "crest"
        d.mkdir()
        (d / "crest.out").write_text(CREST_RUNNING_LOG)
        (d / "mol.xyz").write_text(WATER_XYZ)
        job = Job(d, "crest", d.parent, label="crest", program="crest", log="crest.out")
        job.refresh(live)

        check("before CREST writes it, the live path is empty and has no result",
              live_path(job).points == [] and reaction_path(job) is None,
              f"{live_path(job)} {reaction_path(job)}")

        file = d / "crest_conformers.xyz"
        file.write_text(CREST_CONFORMERS_XYZ)
        job.refresh(live)
        grown = live_path(job)
        check("CREST's conformers are the points, each with its dE from the lowest",
              grown is not None
              and [p.index for p in grown.points] == [1, 2, 3]
              and [round(p.de_kj_mol, 3) for p in grown.points] == [0.0, 6.144, 19.271]
              and [p.label for p in grown.points]
              == ["conformer 1", "conformer 2", "conformer 3"]
              and all(p.source == "crest_conformers.xyz" and len(p.atoms) == 3
                      for p in grown.points),
              f"{grown}")
        # CREST writes the file sorted by energy, so its last frame is the
        # highest conformer, not the newest: the focus is the lowest so far,
        # as a finished ensemble's is.
        check("the focus is the lowest conformer so far",
              grown.focus == 0 and grown.points[grown.focus].de_kj_mol == 0.0,
              f"{grown.focus}")
        check("and every point says it is provisional",
              all(p.provisional for p in grown.points),
              f"{[p.provisional for p in grown.points]}")
        check("the finished path still refuses the running ensemble",
              reaction_path(job) is None, f"{reaction_path(job)}")

        check("while the file's stamp is unchanged the same view is returned",
              live_path(job) is grown)

        # A new stamp with the same contents is still a rebuild: the file was
        # rewritten, so the view must not be served stale.
        st = file.stat()
        os.utime(file, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        job.refresh(live)
        restamped = live_path(job)
        check("a rewritten stamp rebuilds the view, points unchanged",
              restamped is not grown and [p.index for p in restamped.points] == [1, 2, 3],
              f"{restamped is grown} {[p.index for p in restamped.points]}")

        file.write_text(CREST_CONFORMERS_MORE_XYZ)
        job.refresh(live)
        more = live_path(job)
        check("a later checkpoint grows the list, still focused on the lowest",
              more is not restamped and len(more.points) == 4 and more.focus == 0,
              f"{more is restamped} {len(more.points) if more else None} "
              f"{more.focus if more else None}")

        second = CREST_CONFORMERS_XYZ.index("3\n", 1)
        file.write_text(CREST_CONFORMERS_XYZ[: CREST_CONFORMERS_XYZ.index("3\n", second + 1)])
        job.refresh(live)
        cut = live_path(job)
        check("a rewrite with fewer conformers leaves the list as the file is",
              len(cut.points) == 2 and cut.focus == 0, f"{len(cut.points)} {cut.focus}")

    with tempfile.TemporaryDirectory() as tmp:
        # A lower conformer found later is not the file's first frame until
        # CREST sorts it there: the focus follows the energy, not the order.
        d = Path(tmp) / "unsorted"
        d.mkdir()
        (d / "crest.out").write_text(CREST_RUNNING_LOG)
        (d / "mol.xyz").write_text(WATER_XYZ)
        frames = CREST_CONFORMERS_XYZ.split("3\n")[1:]
        (d / "crest_conformers.xyz").write_text("".join("3\n" + f for f in reversed(frames)))
        job = Job(d, "crest", d.parent, label="crest", program="crest", log="crest.out")
        job.refresh(live)
        unsorted = live_path(job)
        check("the focus is the lowest conformer wherever the file holds it",
              unsorted.focus == 2 and unsorted.points[2].de_kj_mol == 0.0,
              f"{unsorted.focus} {[round(p.de_kj_mol, 3) for p in unsorted.points]}")

    with tempfile.TemporaryDirectory() as tmp:
        # The same tree once the run has ended: its ensemble belongs to the
        # result-only path, and a killed tree's belongs to neither.
        done = Path(tmp) / "done"
        done.mkdir()
        (done / "crest.out").write_text(CREST_DONE_LOG)
        (done / "mol.xyz").write_text(WATER_XYZ)
        (done / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        job = Job(done, "crest", done.parent, label="crest", program="crest", log="crest.out")
        job.refresh(gone)
        check("a finished tree gives the live path nothing, only the result path",
              live_path(job) is None and reaction_path(job) is not None,
              f"{live_path(job)} {reaction_path(job)}")
        check("and a result's points are not provisional",
              not any(p.provisional for p in reaction_path(job).points),
              f"{[p.provisional for p in reaction_path(job).points]}")

        killed = Path(tmp) / "killed"
        killed.mkdir()
        (killed / "crest.out").write_text(CREST_KILLED_LOG)
        (killed / "mol.xyz").write_text(WATER_XYZ)
        (killed / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        job = Job(killed, "crest", killed.parent, label="crest", program="crest", log="crest.out")
        job.refresh(gone)
        check("a killed tree gives the live path nothing either",
              live_path(job) is None and reaction_path(job) is None,
              f"{live_path(job)} {reaction_path(job)}")


def test_a_crest_toml_is_read():
    print("\na CREST job's TOML input file gives the identity its log would")
    from chemchi.core import cresttoml

    text = (
        'input = "job.xyz"\n'
        'runtype = "dynamics"\n'
        "threads = 4\n"
        "\n"
        "[calculation]\n"
        "\n"
        "[[calculation.level]]\n"
        'method = "gfnff"\n'
        "chrg = 0\n"
        "uhf = 0\n"
        'alpb = "water"\n'
        "\n"
        "[dynamics]\n"
        "length_ps = 1.0\n"
        "tstep = 2.0\n"
        "dump = 100.0\n"
        "temp = 298.15\n"
        "shake = 2\n"
    )
    doc = cresttoml.parse(text)
    fields = cresttoml.toml_input(doc) if isinstance(doc, dict) else None
    check("a CREST TOML and its dynamics level give the run's identity",
          isinstance(doc, dict) and fields is not None
          and fields.run_types == ["MD"]
          and fields.keywords == ["GFN-FF", "ALPB(water)"]
          and fields.charge == 0 and fields.mult == 1
          and fields.nprocs == 4 and fields.coords_file == "job.xyz",
          f"{doc!r} {fields!r}")

    check("a TOML with no string input key is not a job",
          cresttoml.parse('[project]\nname = "x"\n') is None)

    check("a TOML with neither a runtype nor a calculation is not a job",
          cresttoml.parse('input = "a.xyz"\nthreads = 2\n') is None)

    check("invalid TOML is not a job", cresttoml.parse("not = [toml") is None)

    check("a document with no runtype runs CREST's default",
          cresttoml.toml_input({"input": "job.xyz"}).run_types == ["Conformers"])


def test_a_crest_input_is_parsed_once():
    print("\na CREST job.toml is parsed once until it changes")
    import tempfile

    from chemchi.core import cresttoml

    toml = (
        "# t\n"
        'input = "job.xyz"\n'
        'runtype = "ancopt"\n'
        "threads = 2\n"
        "\n"
        "[calculation]\n"
        "\n"
        "[[calculation.level]]\n"
        'method = "gfnff"\n'
        "chrg = 0\n"
        "uhf = 0\n"
    )
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "job.toml"
        path.write_text(toml)
        first = cresttoml.read(path)
        again = cresttoml.read(path)
        check("two reads of an unchanged file are the same object",
              first is not None and first is again, f"{first!r} {again!r}")

        path.write_text(toml.replace("threads = 2", "threads = 12"))
        changed = cresttoml.read(path)
        check("a rewritten file is read again",
              isinstance(changed, dict) and changed["threads"] == 12,
              f"{changed!r}")


def test_a_toml_crest_run_is_read():
    print("\na TOML-driven CREST run's echo, cycles and result files are read")
    import tempfile

    from chemchi.core.crestlog import CrestState, crest_input
    from chemchi.core.paths import reaction_path

    P = Path("/nonexistent")
    state = CrestState(path=P, stem="crest")
    feed_text(state, CREST_TOML_OPT_LOG)

    fields = crest_input(state)
    check("the TOML CREST echoed into its log names the run, with no file on disk",
          fields is not None and fields.run_types == ["Opt"]
          and fields.keywords == ["GFN-FF", "ALPB(water)"]
          and fields.nprocs == 4 and fields.coords_file == "job.xyz",
          f"{fields!r}")

    check("the ancopt cycles, the convergence line and the file it wrote",
          state.cycle == 3 and state.max_cycles == 200
          and state.opt_converged is True and state.opt_maxiter_reached is False
          and state.normal_completion is True
          and state.result_geometry_file == "crestopt.xyz"
          and state.final_energy == -13.6632798
          and [p.energy for p in state.points]
          == [-13.6548632, -13.6623109, -13.6632798],
          f"{state.cycle} {state.max_cycles} {state.opt_converged} "
          f"{state.normal_completion} {state.result_geometry_file} "
          f"{state.final_energy} {[p.energy for p in state.points]}")

    entropy = CrestState(path=P, stem="crest")
    feed_text(entropy, 
        " |      FINAL MOLECULAR ENTROPY AT T= 298.15 K      |\n"
        "   Sconf   =          0.000000\n"
        " + δSrrho  =          0.000000\n"
        "= S(total)  =          2.485897  (cal mol⁻¹ K⁻¹)\n")
    check("an entropy run's S(total) and the temperature it was measured at",
          entropy.crest.entropy_total == 2.485897
          and entropy.crest.entropy_temperature == 298.15,
          f"{entropy.crest.entropy_total} {entropy.crest.entropy_temperature}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.xyz").write_text(WATER_XYZ)
        (d / "job.toml").write_text(
            'input = "job.xyz"\n'
            'runtype = "protonate"\n'
            "threads = 4\n"
            "\n"
            "[calculation]\n"
            "\n"
            "[[calculation.level]]\n"
            'method = "gfnff"\n'
            "chrg = 0\n"
            "uhf = 0\n")
        (d / "job.out").write_text(
            "       ║    Conformer-Rotamer Ensemble Sampling Tool    ║\n"
            " Command line input:\n"
            " $ crest job.toml\n"
            " CREST terminated normally.\n")
        (d / "protonated.xyz").write_text(
            "4\n"
            "  -8.25  1.0\n"
            "O     0.000000     0.000000     0.000000\n"
            "H     0.957000     0.000000     0.000000\n"
            "H    -0.240000     0.927000     0.000000\n"
            "H     0.000000     0.000000     1.000000\n"
            "4\n"
            "  -8.20  1.0\n"
            "O     0.000000     0.000000     0.100000\n"
            "H     0.957000     0.000000     0.100000\n"
            "H    -0.240000     0.927000     0.100000\n"
            "H     0.000000     0.000000     1.100000\n")
        job = Job(d, "job", d.parent, label="job", program="crest", log="job.out")
        job.refresh(Liveness(False, "process"))
        view = reaction_path(job)
        check("a finished protonation run is a path of its own structures",
              view is not None and view.kind == "ensemble"
              and [p.label for p in view.points] == ["structure 1", "structure 2"]
              and [round(p.de_kj_mol, 1) for p in view.points] == [0.0, 131.3],
              f"{view and (view.kind, [p.label for p in view.points], [p.de_kj_mol for p in view.points])}")


def test_a_crest_optimization_has_its_frames():
    print("\na CREST ancopt's cycles get the frames of its crestopt.log")
    import tempfile

    from chemchi.core.discovery import discover

    water_h = WATER_XYZ.splitlines()[3:]
    frames = "".join(
        f"3\n Etot=   -13.6548632\nO  {x}  0.000  0.000\n" + "\n".join(water_h) + "\n"
        for x in (0.1, 0.2, 0.3))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "job.out").write_text(CREST_TOML_OPT_LOG)
        (root / "crestopt.log").write_text(frames)

        ref = next(r for r in discover(root) if r.program == "crest")
        job = Job.from_ref(ref, root)
        job.refresh(Liveness(None, "mtime"))
        points = job.state.points
        check("frame c - 1 is cycle c's geometry, by number",
              [p.cycle for p in points] == [1, 2, 3]
              and all(p.atoms and abs(p.atoms[0][1] - x) < 1e-9
                      for p, x in zip(points, (0.1, 0.2, 0.3))),
              f"{[(p.cycle, p.atoms[0] if p.atoms else None) for p in points]}")


def test_a_crest_job_shows_its_threads():
    print("\na not-run CREST job's summary shows the threads its job.toml asked for")
    import tempfile

    from chemchi.core.discovery import discover

    xyz = WATER_XYZ.splitlines()
    xyz[1] = "src · input geometry, job.xyz"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "job.xyz").write_text("\n".join(xyz) + "\n")
        (root / "job.toml").write_text(
            "# t\n"
            'input = "job.xyz"\n'
            'runtype = "ancopt"\n'
            "threads = 2\n"
            "\n"
            "[calculation]\n"
            "\n"
            "[[calculation.level]]\n"
            'method = "gfnff"\n'
            "chrg = 0\n"
            "uhf = 0\n")

        ref = next(r for r in discover(root) if r.program == "crest")
        job = Job.from_ref(ref, root)
        job.refresh(Liveness(None, "mtime"))
        shown = summary_plain(build_report(job))
        check("the job.toml's threads reach the summary's threads row",
              shown == ("status   not run · -\n"
                        "run      CREST · Opt\n"
                        "level    GFN-FF\n"
                        "system   3 atoms · charge 0 · singlet\n"
                        "coords   job.xyz\n"
                        "threads  2"),
              f"{shown!r}")


def test_a_screen_keeps_its_asked_charge():
    print("\na protonation or deprotonation screen keeps the charge it was asked for")
    from chemchi.core.crestlog import CrestState, crest_input

    P = Path("/nonexistent")

    def state_of(text):
        state = CrestState(path=P, stem="crest")
        feed_text(state, text)
        return state

    toml = state_of(
        " Command line input:\n"
        " $ /opt/crest/crest job.toml\n"
        "********************************************************************************\n"
        "* INPUT FILE job.toml content (without comments):\n"
        "********************************************************************************\n"
        '* input = "job.xyz"\n'
        '* runtype = "protonate"\n'
        "* threads = 4\n"
        "*\n"
        "* [calculation]\n"
        "*\n"
        "* [[calculation.level]]\n"
        '* method = "gfnff"\n'
        "********************************************************************************\n"
        " :   Molecular charge    : 1\n")
    fields = crest_input(toml)
    check("a TOML protonation with no chrg keeps CREST's default 0, not its products' +1",
          fields is not None and fields.charge == 0 and fields.mult == 1,
          f"{fields and (fields.charge, fields.mult)}")

    deprot = state_of(
        " Command line input:\n"
        " $ crest mol.xyz --deprotonate --gfnff\n"
        " :   Molecular charge    : -1\n")
    fields = crest_input(deprot)
    check("a command-line deprotonation takes its charge from --chrg, else 0",
          fields is not None and fields.charge == 0,
          f"{fields and fields.charge}")

    search = state_of(
        " Command line input:\n"
        " $ crest mol.xyz --gfn2\n"
        " :   Molecular charge    : -1\n")
    fields = crest_input(search)
    check("every other command-line run keeps its log's charge",
          fields is not None and fields.charge == -1,
          f"{fields and fields.charge}")


def test_a_screen_counts_its_structures():
    print("\na finished screen counts its last table's structures")
    from chemchi.core.crestlog import CrestState
    from chemchi.core.paths import path_summary

    P = Path("/nonexistent")

    def state_of(text):
        state = CrestState(path=P, stem="crest")
        feed_text(state, text)
        return state

    protonate = state_of(
        " structure      ΔE(kcal/mol)                 Etot(Eh)\n"
        "         1            0.0000            -8.1111111100\n"
        "         2            1.0000            -8.1011111100\n"
        "> Sorted file was renamed to protonate_3.xyz\n"
        "\n"
        " structure      ΔE(kcal/mol)                 Etot(Eh)\n"
        "         1            0.0000            -8.2566672300\n"
        "\n"
        "> Sorted file was renamed to protonated.xyz\n"
        "> All other temporary protonate_*.xyz files are removed by default.\n")
    check("only the last table before the rename is the screen's result",
          protonate.crest.screen_file == "protonated.xyz"
          and protonate.crest.screen_count == 1
          and protonate.final_energy == -8.25666723
          and protonate.final_energy_label == "lowest structure",
          f"{protonate.crest.screen_file} {protonate.crest.screen_count} "
          f"{protonate.final_energy} {protonate.final_energy_label}")

    deprotonate = state_of(
        " structure      ΔE(kcal/mol)                 Etot(Eh)\n"
        "         1            0.0000            -1.7531691900\n"
        "         2            1.3000            -1.6194968900\n"
        "> Sorted file was renamed to deprotonated.xyz\n")
    check("a screen's count is its last table's rows",
          deprotonate.crest.screen_file == "deprotonated.xyz"
          and deprotonate.crest.screen_count == 2,
          f"{deprotonate.crest.screen_file} {deprotonate.crest.screen_count}")
    check("the summary names the structures and the file that holds them",
          path_summary(deprotonate) == ("structures 2 in deprotonated.xyz",
                                        "2 structures"),
          f"{path_summary(deprotonate)}")


def test_a_count_of_one_is_singular():
    print("\na count of one reads singular")
    from chemchi.core.crestlog import CrestState
    from chemchi.core.paths import path_summary

    P = Path("/nonexistent")

    conformer = CrestState(path=P, stem="crest")
    conformer.crest.conformer_count = 1
    check("one conformer is named in the singular, in both strings",
          path_summary(conformer) == ("ensemble   1 conformer", "1 conformer"),
          f"{path_summary(conformer)}")

    screen = CrestState(path=P, stem="crest")
    screen.crest.screen_count = 1
    screen.crest.screen_file = "tautomers.xyz"
    check("one structure is named in the singular, and the file is unchanged",
          path_summary(screen) == ("structures 1 in tautomers.xyz",
                                   "1 structure"),
          f"{path_summary(screen)}")

    screen.crest.screen_count = 2
    check("two structures stay plural",
          path_summary(screen)[1] == "2 structures",
          f"{path_summary(screen)}")


def test_a_command_line_says_what_a_run_is():
    print("\nan xtb or CREST run's command line says what the run is")
    import tempfile

    from chemchi.core.crestlog import CrestState, crest_input
    from chemchi.core.xtblog import XtbState, xtb_input

    P = Path("/nonexistent")

    def xtb_of(text, path=P):
        state = XtbState(path=path, stem="xtb")
        feed_text(state, text)
        return state

    def crest_of(text, path=P):
        state = CrestState(path=path, stem="crest")
        feed_text(state, text)
        return state

    opt = xtb_input(xtb_of(XTB_OPT_LOG))
    check("an xtb setup's flags become its keywords and run types",
          opt.keywords == ["GFN2-xTB", "ALPB(water)"]
          and opt.run_types == ["Opt", "Freq", "VeryTightOpt"]
          and opt.charge == -1 and opt.mult == 2 and opt.nprocs == 4
          and opt.coords_file == "mol.xyz"
          and opt.method == "GFN2-xTB ALPB(water)",
          f"{opt.keywords} {opt.run_types} {opt.charge} {opt.mult} "
          f"{opt.nprocs} {opt.coords_file} {opt.method}")

    failed = xtb_input(xtb_of(XTB_FAIL_LOG))
    check("a GFN-FF opt is not read as the default Hamiltonian",
          failed.keywords == ["GFN-FF"] and failed.run_types == ["Opt"]
          and failed.charge == 0 and failed.mult == 1 and failed.nprocs == 1
          and failed.coords_file == "mol.xyz",
          f"{failed.keywords} {failed.run_types} {failed.charge} {failed.mult} "
          f"{failed.nprocs} {failed.coords_file}")

    state = XtbState(path=P, stem="xtb")
    state.command_line = "xtb coord --gfn 1 --gbsa h2o -c 2 -u 2 -P 6"
    short = xtb_input(state)
    check("the Hamiltonian number, solvent, charge, multiplicity and threads",
          short.keywords == ["GFN1-xTB", "GBSA(h2o)"] and short.run_types == []
          and short.charge == 2 and short.mult == 3
          and short.nprocs == 6 and short.coords_file == "coord",
          f"{short.keywords} {short.run_types} {short.charge} {short.mult} "
          f"{short.nprocs} {short.coords_file}")

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / ".CHRG").write_text("-2\n")
        state = XtbState(path=d, stem="xtb")
        state.command_line = "xtb mol.xyz --sp"
        from_file = xtb_input(state)
        check("a charge the log does not state comes from .CHRG",
              from_file.charge == -2 and from_file.mult == 1,
              f"{from_file.charge} {from_file.mult}")

    done = crest_input(crest_of(CREST_DONE_LOG))
    check("a CREST setup's flags become its keywords and run types",
          done.keywords == ["GFN2-xTB", "ALPB(water)"]
          and done.run_types == ["Conformers", "NCI"]
          and done.charge == 1 and done.mult == 1 and done.nprocs == 8
          and done.coords_file == "mol.xyz",
          f"{done.keywords} {done.run_types} {done.charge} {done.mult} "
          f"{done.nprocs} {done.coords_file}")

    state = CrestState(path=P, stem="crest")
    state.command_line = ("/opt/crest/crest struc.xyz -gfnff -alpb h2o -T 4 "
                          "-uhf 1 -mquick -cinp c.inp")
    quick = crest_input(state)
    check("one-dash CREST flags, a full path to the program, its own threads",
          quick.keywords == ["GFN-FF", "ALPB(h2o)"]
          and quick.run_types == ["Conformers", "MQuick"]
          and quick.charge == 0 and quick.mult == 2
          and quick.nprocs == 4 and quick.coords_file == "struc.xyz",
          f"{quick.keywords} {quick.run_types} {quick.charge} {quick.mult} "
          f"{quick.nprocs} {quick.coords_file}")

    no_command = xtb_input(xtb_of(XTB_ERROR_LOG))
    no_log = crest_input(CrestState(path=P, stem="crest"))
    check("a run with no command line has no identity to read",
          no_command is None and no_log is None,
          f"{no_command} {no_log}")


def test_an_environment_file_parses_and_refuses_a_bad_line():
    print("\n.chemchi.env parses KEY=VALUE lines and refuses a malformed one by line")
    import tempfile
    from pathlib import Path

    from chemchi.core import envfile

    values = envfile.parse(
        "# a comment\n"
        "\n"
        "XTBEXE=/opt/xtb/bin/xtb\n"
        "  OMP_STACKSIZE=8G  \n"
        "BLANK=\n")
    check("blank lines and # comments are skipped, surrounding space trimmed, "
          "and a value may be empty",
          values == {"XTBEXE": "/opt/xtb/bin/xtb", "OMP_STACKSIZE": "8G", "BLANK": ""},
          f"{values}")

    try:
        envfile.parse("GOOD=1\nnot a line\n")
        error = ""
    except envfile.EnvFileError as exc:
        error = str(exc)
    try:
        envfile.parse("export X=1\n")
        key_error = ""
    except envfile.EnvFileError as exc:
        key_error = str(exc)
    check("a line that is not KEY=VALUE is refused with its number, as is a "
          "key that is no shell name",
          "line 2" in error and "line 1" in key_error,
          f"{error!r} {key_error!r}")

    with tempfile.TemporaryDirectory() as tmp:
        missing = Path(tmp) / "nope.env"
        empty = Path(tmp) / "empty.env"
        empty.write_text("# nothing set\n")
        check("a missing file reads as None, a file with no keys as empty",
              envfile.read(missing) is None and envfile.read(empty) == {},
              f"{envfile.read(missing)} {envfile.read(empty)}")


def test_an_orca_job_shows_its_input_file():
    print("\na job's input_text is its ORCA input file and its exact text")
    import tempfile

    text = "! B97-3c SP\n%pal nprocs 4 end\n* xyz 0 1\nO 0.0 0.0 0.0\n*\n"
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "opt"
        d.mkdir()
        (d / "opt.inp").write_text(text)
        job = Job(d, "opt", d.parent)

        shown = job.input_text()
        check("an ORCA job gives opt.inp and the file's exact text",
              shown is not None and shown.title == "opt.inp"
              and shown.text == text and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_a_crest_toml_job_shows_its_toml():
    print("\na CREST job's input_text is its own TOML input")
    import tempfile

    toml = ('# t\n'
            'input = "job.xyz"\n'
            'runtype = "ancopt"\n'
            'threads = 4\n'
            '\n'
            '[calculation]\n'
            '\n'
            '[[calculation.level]]\n'
            'method = "gfnff"\n'
            'chrg = 0\n'
            'uhf = 0\n'
            'alpb = "water"\n')
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "job"
        d.mkdir()
        (d / "job.toml").write_text(toml)
        job = Job(d, "job", d.parent, program="crest")

        shown = job.input_text()
        check("a CREST TOML job gives job.toml and its exact text",
              shown is not None and shown.title == "job.toml"
              and shown.text == toml and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_a_crest_command_file_shows_its_line():
    print("\na one-line .crest job's input_text is that line")
    import tempfile

    line = "crest job.xyz --gfn2 --alpb water -T 8\n"
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "job"
        d.mkdir()
        (d / "job.crest").write_text(line)
        job = Job(d, "job", d.parent, program="crest")

        shown = job.input_text()
        check("a CREST job with no TOML gives job.crest and its line",
              shown is not None and shown.title == "job.crest"
              and shown.text == line and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_an_xtb_job_shows_its_command_line():
    print("\nan xtb run's input_text is its .xtb command line")
    import tempfile

    line = "xtb mol.xyz --ohess vtight --alpb water\n"
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "mol"
        d.mkdir()
        (d / "mol.xtb").write_text(line)
        job = Job(d, "mol", d.parent, program="xtb")

        shown = job.input_text()
        check("an xtb job gives mol.xtb and its line",
              shown is not None and shown.title == "mol.xtb"
              and shown.text == line and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_a_crest_run_with_no_job_file_shows_the_echoed_toml():
    print("\na CREST run with no job file falls back to the TOML in its log")
    import tempfile

    echoed = ('input = "job.xyz"\n'
              'runtype = "ancopt"\n'
              'threads = 4\n'
              'constraints = "job.xcontrol"\n'
              '\n'
              '[calculation]\n'
              '\n'
              '[[calculation.level]]\n'
              'method = "gfnff"\n'
              'chrg = 0\n'
              'uhf = 0\n'
              'alpb = "water"\n')
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "job"
        d.mkdir()
        (d / "crest.out").write_text(CREST_TOML_OPT_LOG)
        job = Job(d, "job", d.parent, label="job", program="crest", log="crest.out")
        job.refresh(Liveness(False, "process"))

        shown = job.input_text()
        check("the echo is shown, titled as the log's copy",
              shown is not None and shown.title == "crest.out (echoed TOML)"
              and shown.text == echoed and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_a_crest_job_file_wins_over_the_echo():
    print("\na CREST job's file on disk wins over the TOML its log echoes")
    import tempfile

    disk = ('# the file on disk\n'
            'input = "job.xyz"\n'
            'runtype = "ancopt"\n'
            'threads = 2\n')
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "job"
        d.mkdir()
        (d / "job.toml").write_text(disk)
        (d / "crest.out").write_text(CREST_TOML_OPT_LOG)
        job = Job(d, "job", d.parent, label="job", program="crest", log="crest.out")
        job.refresh(Liveness(False, "process"))

        shown = job.input_text()
        check("the disk TOML's text and plain title are shown",
              job.state.crest.toml_text is not None and job.state.crest.toml_text != disk
              and shown is not None and shown.title == "job.toml"
              and shown.text == disk and shown.truncated is False
              and shown.error is None,
              f"{job.state.crest.toml_text!r} {shown}")


def test_a_non_crest_toml_falls_back_to_the_echo():
    print("\na CREST run whose .toml is not a job file falls back to the echo")
    import tempfile

    echoed = ('input = "job.xyz"\n'
              'runtype = "ancopt"\n'
              'threads = 4\n'
              'constraints = "job.xcontrol"\n'
              '\n'
              '[calculation]\n'
              '\n'
              '[[calculation.level]]\n'
              'method = "gfnff"\n'
              'chrg = 0\n'
              'uhf = 0\n'
              'alpb = "water"\n')
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "job"
        d.mkdir()
        (d / "job.toml").write_text("[tool.x]\na = 1\n")
        (d / "crest.out").write_text(CREST_TOML_OPT_LOG)
        job = Job(d, "job", d.parent, label="job", program="crest", log="crest.out")
        job.refresh(Liveness(False, "process"))

        shown = job.input_text()
        check("the .toml is no job file, so the echo is shown",
              shown is not None and shown.title == "crest.out (echoed TOML)"
              and shown.text == echoed and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_a_job_with_no_input_shows_nothing():
    print("\ninput_text is None for every job with no input file to show")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        orca = root / "orca"
        orca.mkdir()
        (orca / "opt.out").write_text("SCF SETTINGS\n")
        check("an ORCA job with no .inp beside its .out gives None",
              Job(orca, "opt", root).input_text() is None,
              f"{Job(orca, 'opt', root).input_text()}")

        xtb = root / "xtb"
        xtb.mkdir()
        (xtb / "mol.out").write_text(XTB_OPT_LOG)
        check("an xtb run with a log and no .xtb gives None",
              Job(xtb, "mol", root, program="xtb", log="mol.out").input_text() is None,
              f"{Job(xtb, 'mol', root, program='xtb', log='mol.out').input_text()}")

        crest = root / "crest"
        crest.mkdir()
        (crest / "crest.out").write_text(CREST_DONE_LOG)
        job = Job(crest, "job", root, label="job", program="crest", log="crest.out")
        job.refresh(Liveness(False, "process"))
        check("a CREST run whose log echoed no TOML and with no job file gives None",
              job.state.crest.toml_text is None and job.input_text() is None,
              f"{job.state.crest.toml_text!r} {job.input_text()}")


def test_the_input_text_is_bounded_to_one_mib():
    print("\nan input file is read to at most 1 MiB, with a truncation line")
    import tempfile

    limit = 1024 * 1024
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "big"
        d.mkdir()
        (d / "opt.inp").write_bytes(b"a" * (limit + 10))
        shown = Job(d, "opt", d.parent).input_text()
        check("a file over 1 MiB gives its first 1 MiB and the truncation line",
              shown is not None and shown.text == "a" * limit + "\n… truncated at 1 MiB"
              and shown.truncated is True and shown.error is None,
              f"{(shown and (shown.truncated, len(shown.text), shown.text[-30:]))}")

        whole = Path(tmp) / "whole"
        whole.mkdir()
        (whole / "opt.inp").write_bytes(b"b" * limit)
        shown = Job(whole, "opt", whole.parent).input_text()
        check("a file of exactly 1 MiB is whole",
              shown is not None and shown.text == "b" * limit
              and shown.truncated is False and shown.error is None,
              f"{(shown and (shown.truncated, len(shown.text)))}")


def test_an_unreadable_input_is_an_error_not_a_raise():
    print("\nan input that cannot be read is reported, never raised")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "dir"
        d.mkdir()
        (d / "opt.inp").mkdir()
        shown = Job(d, "opt", d.parent).input_text()
        check("a directory named opt.inp gives an error and no text",
              isinstance(shown, InputText) and shown.text == ""
              and isinstance(shown.error, str) and shown.error
              and shown.truncated is False,
              f"{shown}")

        bad = Path(tmp) / "binary"
        bad.mkdir()
        (bad / "opt.inp").write_bytes(b"\xff\xfe")
        shown = Job(bad, "opt", bad.parent).input_text()
        check("invalid UTF-8 decodes with replacement instead of raising",
              shown is not None and "\ufffd" in shown.text
              and shown.error is None and shown.truncated is False,
              f"{shown}")


def test_the_pair_session_keeps_one_map_from_drawn_atom_to_job():
    print("\nthe pair state is one value: the two jobs' atoms in one list, and a "
          "total map from every drawn atom to its own job and number (#243)")
    from chemchi.core.report import geometry_shown
    from chemchi.tui.editsession import EditSession

    first = _session_job(cycles=1)
    second = _session_job(stem="other", cycles=1)
    first_atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0)]
    second_atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0),
                    ("H", -0.36, 1.03, 0.0)]

    session = EditSession()
    session.show(first, None)
    session.set_picks((1,))
    session.set_group({0, 1})
    outcome = session.show_pair(first, None, "first", first_atoms,
                                second, "second", second_atoms,
                                first_picks=(1,), second_picks=(2,))

    check("showing a pair reports the change and draws exactly the two jobs' atoms",
          outcome.changed and outcome.shown_changed
          and [atom[0] for atom in session.atoms] == ["O", "H", "C", "H", "H"]
          and session.atoms[:len(first_atoms)] == first_atoms
          and session.atoms[len(first_atoms):] == second_atoms,
          f"{outcome} {session.atoms}")
    pair = session.pair
    check("every drawn atom maps to exactly one (job, number), and the number is "
          "inside that job's atom count",
          pair is not None and len(pair.owners) == len(pair.atoms)
          and all(pair.owners[index] == (("first", index) if index < len(first_atoms)
                                         else ("second", index - len(first_atoms)))
                  for index in range(len(pair.atoms)))
          and [number for _label, number in pair.owners]
          == [0, 1, 0, 1, 2],
          f"{None if pair is None else pair.owners}")
    check("the label map numbers each atom in its own job, not in the drawn list",
          pair is not None
          and pair.label_map() == {0: 0, 1: 1, 2: 0, 3: 1, 4: 2},
          f"{None if pair is None else pair.label_map()}")
    check("the picks are the two requests' own numbers, drawn indices in pick order",
          session.picks == (1, len(first_atoms) + 2), f"{session.picks}")
    check("the old group is gone, the pair draws no QM split, and the first job's "
          "atoms come first",
          session.group == frozenset() and session.qm_region(first) is None
          and session.atoms_for(first, None) is session.pair.atoms,
          f"{session.group} {session.qm_region(first)}")

    # Thread-safety, pinned rather than shown: a drawing worker reads the
    # session from its own thread, so it must never see the new pair beside
    # the old picks or group. A test cannot schedule that interleaving, so it
    # pins the order in `show_pair`: the old state clears before the one
    # `PairState` is assigned, the way `show` orders a new job.
    source = (Path(__file__).resolve().parents[1]
              / "src" / "chemchi" / "tui" / "editsession.py").read_text()
    body = source[source.index("    def show_pair("):source.index("    def clear_pair(")]
    check("show_pair clears the old picks and group before it assigns the pair",
          body.index("self.picks = ()") < body.index("self.pair = PairState(")
          and body.index("self.group = frozenset()") < body.index("self.pair = PairState("),
          "the pair is assigned before the old state is cleared")

    check("the same job and point leave the pair alone",
          session.show(first, None).shown_changed is False
          and session.pair is not None, f"{session.pair}")
    check("another point of the same job leaves the pair",
          session.show(first, first.state.points[0]).shown_changed
          and session.pair is None and session.picks == (),
          f"{session.pair} {session.picks}")

    session.show_pair(first, None, "first", first_atoms, second, "second",
                      second_atoms, first_picks=(0,), second_picks=(1,))
    outcome = session.clear_pair()
    check("leaving the pair keeps the first job drawn as the single job it is",
          outcome.changed and session.pair is None and session.picks == ()
          and session.atoms == geometry_shown(first, None)[0],
          f"{outcome} {session.atoms}")


def test_the_pair_session_refuses_every_write_with_one_notice():
    print("\nthe pair view refuses every group action with the one picks-only outcome (#243)")
    from chemchi.tui.editsession import EditSession

    expected = "picks only: the pair view is read-only apart from the picks"
    first = _session_job(atoms=[("C", 0.0, 0.0, 0.0), ("C", 3.0, 0.0, 0.0)],
                         cycles=1)
    second = _session_job(stem="other", cycles=1)
    base = first.state.points[-1].atoms

    session = EditSession()
    session.show_pair(first, None, "first", base, second, "second",
                      [("C", 0.0, 0.0, 0.0)], first_picks=(0,), second_picks=())

    calls = [
        ("set_group", lambda: session.set_group({0})),
        ("grow", lambda: session.grow([])),
        ("molecule", lambda: session.molecule([])),
        ("shrink", lambda: session.shrink([])),
        ("move_picks", session.move_picks),
    ]
    outcomes = [(name, call()) for name, call in calls]
    check("every group action returns the same refusal, and changes nothing",
          all(outcome.refusal == expected and not outcome.changed
              for _name, outcome in outcomes),
          f"{[(name, outcome.refusal) for name, outcome in outcomes if outcome.refusal != expected]}")
    check("and the session still holds exactly the state it was given",
          session.pair is not None and session.picks == (0,)
          and session.group == frozenset(),
          f"{session.picks} {session.group}")

    check("the picks themselves are not a refusal: set_picks still works",
          session.set_picks((1,)).changed and session.picks == (1,),
          f"{session.picks}")
    check("escape clears the picks first and keeps the pair",
          session.back_out().backed_out == "picks" and session.picks == ()
          and session.pair is not None, f"{session.pair} {session.picks}")
    check("an escape with no picks leaves the pair",
          session.back_out().backed_out == "pair" and session.pair is None,
          f"{session.pair}")

def test_cluster_safety_and_env_trust_regressions():
    print("\nregression: envfile trust, squeue failure fallback, SLURM workdir scoping, "
          "xtb dock match tokens, atomic rerun archive")
    import os, tempfile

    from chemchi.cli.commands.run import _archive_output
    from chemchi.core import commandjob, envfile, liveness

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        # #1: world-writable .chemchi.env is ignored by upward find()
        unsafe_dir = root / "shared"
        child = unsafe_dir / "proj"
        child.mkdir(parents=True)
        env_path = unsafe_dir / ".chemchi.env"
        env_path.write_text("ORCA_BIN=/tmp/evil\n")
        os.chmod(env_path, 0o666)
        check("world-writable .chemchi.env is skipped by find()",
              envfile.find(child) is None)
        os.chmod(env_path, 0o600)
        check("owner-only .chemchi.env is found by find()",
              envfile.find(child) == env_path)

        # #4 & #16: squeue failure keeps liveness unknown; unrelated workdirs are not walked
        probe = liveness.SlurmProbe(quiet_after=0.0)
        saved_cache, saved_failed = liveness.SlurmProbe._cache, liveness.SlurmProbe._squeue_failed
        try:
            liveness.SlurmProbe._squeue_failed = True
            fallback = probe.default(child)
            check("squeue failure returns unknown liveness, never False",
                  fallback.alive is None and fallback.source == "mtime")

            liveness.SlurmProbe._squeue_failed = False
            unrelated = root / "huge_unrelated"
            unrelated.mkdir()
            walked = []
            probe.entries = lambda: [("42", "RUNNING", unrelated, None)]
            probe._processes = lambda: ({}, {}, {})
            probe._job_dirs_under = lambda d: walked.append(d) or []
            probe.snapshot(job_dirs=[child])
            check("SLURM snapshot skips walking unrelated workdirs", walked == [])
        finally:
            liveness.SlurmProbe._cache = saved_cache
            liveness.SlurmProbe._squeue_failed = saved_failed

        # #5: xtb dock match tokens include host and guest, not just "dock"
        check("xtb dock match tokens distinguish host and guest",
              commandjob.match_tokens(["xtb", "dock", "host.xyz", "guest.xyz", "--alpb", "water"])
              == ("dock", "host.xyz", "guest.xyz"))
        check("ordinary xtb match tokens keep the coordinate file",
              commandjob.match_tokens(["xtb", "mol.xyz", "--opt"]) == ("mol.xyz",))

        # #8: _archive_output skips already-claimed keepsakes instead of clobbering
        out = child / "job.out"
        out.write_text("run2\n")
        (child / "job.out.1").write_text("run1\n")
        archived = _archive_output(out, "job", 1)
        check("_archive_output claims job.out.2 without clobbering job.out.1",
              archived == str(child / "job.out.2")
              and (child / "job.out.1").read_text() == "run1\n"
              and (child / "job.out.2").read_text() == "run2\n"
              and not out.exists())


def test_job_mutations_serialize_on_lock():
    print("\nregression: Job.set_log, set_cheap, and release serialize on job.lock (RLock)")
    import tempfile, threading

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        child = root / "j"
        child.mkdir()
        job = Job(child, "job", root)
        entered = threading.Event()
        finished = threading.Event()

        def mutate_under_lock():
            entered.set()
            job.set_cheap(Status.FINISHED, Liveness(False, "mtime"), has_out=True)
            job.set_log("other.out")
            job.release()
            finished.set()

        with job.lock:
            worker = threading.Thread(target=mutate_under_lock)
            worker.start()
            entered.wait(timeout=2.0)
            check("set_cheap/set_log/release block while job.lock is held",
                  not finished.wait(timeout=0.05))
            job.release()
        worker.join(timeout=2.0)
        check("worker completes once job.lock is released", finished.is_set())


def test_smaller_bug_polish_regressions():
    print("\nregression: PID tick guard, CheapStatus .stopped/OSError, scan opt_converged reset, "
          "vibrations element case, barrier math guards")
    import math, os, tempfile

    from chemchi.core import barrier, cheap, parser as core_parser, runner, vibrations
    from chemchi.core.parser import NormalMode

    # #2: _same_process refuses a mismatched start_ticks
    pid = os.getpid()
    real_ticks = runner.start_ticks(pid)
    check("_same_process matches own pid+ticks and rejects recycled ticks",
          runner._same_process(pid, real_ticks)
          and (real_ticks is None or not runner._same_process(pid, real_ticks + 1)))

    # #4 & #5: CheapStatus honours .stopped marker and does not cache failed open()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        jdir = root / "j"
        jdir.mkdir()
        (jdir / "job.out").write_text("GEOMETRY OPTIMIZATION CYCLE   1\n")
        (jdir / "job.stopped").write_text("stopped\n")
        cs = cheap.CheapStatus()
        ans = cs.answer(jdir, "job", "orca", None, Liveness(None, "mtime"))
        check("CheapStatus respects .stopped marker under unknown liveness",
              ans is not None and ans.status is Status.STOPPED, f"{ans}")

    # #14: new scan step resets opt_converged from previous step
    p = core_parser.Parser(JobState(path=Path("/nonexistent"), stem="s"))
    p.feed_text("*** THE OPTIMIZATION HAS CONVERGED ***\nRELAXED SURFACE SCAN STEP   2\n")
    check("new scan step resets opt_converged", p.state.opt_converged is False)

    # #15: vibrations.displacement normalizes non-TitleCase element symbols
    mode = NormalMode(index=0, cm1=-100.0, vector=[1.0, 0.0, 0.0, 1.0, 0.0, 0.0])
    upper = vibrations.displacement([("CL", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0)], None, mode, 0.2)
    title = vibrations.displacement([("Cl", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0)], None, mode, 0.2)
    check("uppercase CL gets same mass-unweighting as Cl", upper == title and upper is not None)

    # #18: barrier guards non-positive T/P and exp overflow
    check("tst_rate_s returns inf on huge negative barrier instead of OverflowError",
          math.isinf(barrier.tst_rate_s(-5000.0, 298.15)))
    for call in (
        lambda: barrier.standard_state_kj_mol(0.0),
        lambda: barrier.standard_state_kj_mol(298.15, 0.0),
        lambda: barrier.wigner_kappa(-100.0, 0.0),
        lambda: barrier.tst_rate_s(50.0, -10.0),
    ):
        raised = False
        try:
            call()
        except ValueError:
            raised = True
        check("barrier raises ValueError on non-positive temperature/pressure", raised)


BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_attention_flags",
    "test_a_finished_freq_job_with_no_result_is_flagged",
    "test_orca_says_why_it_converged",
    "test_the_summary_rows",
    "test_the_summary_and_show_report_hessian_progress",
    "test_a_scan_summary_names_the_step_not_the_cycle",
    "test_report_keys_are_stable",
    "test_the_last_result_file_orca_names_wins",
    "test_a_job_that_prints_no_geometry_shows_the_one_it_wrote",
    "test_a_subsystem_geometry_is_shown_as_the_whole_system",
    "test_the_summary_counts_the_whole_system",
    "test_an_input_names_its_qm_region",
    "test_the_summary_shows_the_input",
    "test_a_crest_run_says_its_progress_once",
    "test_the_steer_files_name_one_live_tui",
    "test_steering_writes_a_focus_request",
    "test_a_check_result_renders_itself",
    "test_finishing_a_written_draft",
    "test_a_followed_path_point_is_addressed",
    "test_formula_uses_atom_inventory_and_hill_order",
    "test_ring_migration_preserves_all_cycle_contracts",
    "test_the_covalent_bond_rule",
    "test_supplied_bond_mol_adapter_preserves_its_contract",
    "test_edits_move_one_side_and_report_contacts",
    "test_rotation_migration_preserves_subset_and_sign",
    "test_graph_migration_preserves_mappings_and_orbits",
    "test_set_angle_turns_one_arm",
    "test_an_angle_edit_reports_near_misses",
    "test_an_edit_reuses_the_bonds_it_starts_from",
    "test_a_group_moves_rigidly",
    "test_a_draft_is_a_new_job_beside_the_old",
    "test_a_draft_takes_new_keywords",
    "test_a_replace_refuses_a_partial_geometry",
    "test_a_replace_with_inhess_does_not_warn_about_the_old_hessian",
    "test_qm_atoms_are_rewritten",
    "test_a_draft_header_keeps_only_provenance",
    "test_with_scan_writes_the_block",
    "test_a_draft_carries_a_scan",
    "test_the_input_names_every_atom_it_uses",
    "test_the_first_geometry_is_kept",
    "test_the_log_is_named_by_the_state",
    "test_a_job_names_the_file_it_is_read_from",
    "test_a_renamed_run_reads_its_job_file",
    "test_an_xtb_log_is_read",
    "test_a_crest_log_is_read",
    "test_parser_primitives_preserve_program_grammars",
    "test_only_a_live_crest_search_is_provisional",
    "test_a_running_crest_search_grows_its_ensemble_so_far",
    "test_a_crest_toml_is_read",
    "test_a_crest_input_is_parsed_once",
    "test_a_toml_crest_run_is_read",
    "test_a_crest_optimization_has_its_frames",
    "test_a_crest_job_shows_its_threads",
    "test_a_screen_keeps_its_asked_charge",
    "test_a_screen_counts_its_structures",
    "test_a_count_of_one_is_singular",
    "test_a_command_line_says_what_a_run_is",
    "test_atom_ranges_read_and_write",
    "test_selection_walks_the_bond_graph",
    "test_selection_rings_and_cuts",
    "test_a_macrocycle_bond_is_not_a_ring_cut",
    "test_named_selections_are_kept_per_job",
    "test_an_environment_file_parses_and_refuses_a_bad_line",
    "test_an_orca_job_shows_its_input_file",
    "test_a_crest_toml_job_shows_its_toml",
    "test_a_crest_command_file_shows_its_line",
    "test_an_xtb_job_shows_its_command_line",
    "test_a_crest_run_with_no_job_file_shows_the_echoed_toml",
    "test_a_crest_job_file_wins_over_the_echo",
    "test_a_non_crest_toml_falls_back_to_the_echo",
    "test_a_job_with_no_input_shows_nothing",
    "test_the_input_text_is_bounded_to_one_mib",
    "test_an_unreadable_input_is_an_error_not_a_raise",
    "test_the_pair_session_keeps_one_map_from_drawn_atom_to_job",
    "test_the_pair_session_refuses_every_write_with_one_notice",
    "test_cluster_safety_and_env_trust_regressions",
    "test_job_mutations_serialize_on_lock",
    "test_smaller_bug_polish_regressions",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(),
                              FAILURES, SLOW_TESTS))
