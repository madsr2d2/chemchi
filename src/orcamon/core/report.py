"""What the monitor SAYS about a job, built once and rendered for each reader.

`build_report` is the only place any reported value is computed. The TUI's
summary pane, `orcamon show`, `orcamon ls` and every `--json` document are
renderings of the one `JobReport` it returns, so a person and an agent cannot
be shown different numbers for the same job.

These are MONITORING values read off the live log. They are not a record of
the job's results: a project quoting a number should read the finished job
through ORCA's own structured output instead.
"""
from __future__ import annotations

from pathlib import Path

import re
import time
from dataclasses import asdict, dataclass, field

from .geometry import FileGeometry
from .job import Job
from .orca_input import describe_spin
from .parser import GeometryPoint, GeometryStep, JobState, Program
from .paths import PathPoint, path_summary
from .status import PROGRAM_NAMES, TS_RUN_TYPES, Status
from .units import EH_TO_KJ_PER_MOL, format_age, format_wall_time

# The JSON contract's version. `test_report_keys_are_stable` pins the key set;
# changing it means bumping this and editing that test, deliberately.
REPORT_SCHEMA = 7

# Rich markup style per status. Strings, not Rich objects: the core imports
# nothing outside the standard library, and the TUI hands these to Rich.
STATUS_STYLE = {
    Status.NOT_RUN: "dim",
    Status.QUEUED: "cyan",
    Status.FAILED: "bold red",
    Status.FINISHED: "bold green",
    Status.RUNNING: "bold cyan",
    Status.QUIET: "yellow",
    Status.STOPPED: "bold red",
}
# A finished job with something to look at is not shown in success green.
FINISHED_WITH_FLAGS_STYLE = "bold yellow"
RED_FLAGS = frozenset({"failed", "stopped"})

CRASH_LINES_SHOWN = 3

_CRITERIA = [
    ("dE", "energy_change", "energy_tol", "energy_conv"),
    ("RMS grad", "rms_grad", "rms_grad_tol", "rms_grad_conv"),
    ("MAX grad", "max_grad", "max_grad_tol", "max_grad_conv"),
    ("RMS step", "rms_step", "rms_step_tol", "rms_step_conv"),
    ("MAX step", "max_step", "max_step_tol", "max_step_conv"),
]
CRITERIA_NAMES = tuple(name for name, *_ in _CRITERIA)
STEP_ROWS = 6


@dataclass
class JobReport:
    schema: int
    label: str
    path: str
    stem: str
    # identity -- from the input, so it exists before any output
    run_types: list[str]
    method: str
    basis: str | None
    charge: int | None
    mult: int | None
    layers: dict[str, dict]
    multilayer: bool
    n_atoms: int | None
    n_qm_atoms: int | None
    nprocs: int | None
    maxcore_mb: int | None
    # progress
    status: str
    liveness_source: str | None
    sched_id: str | None
    cycle: int | None
    max_cycles: int | None
    scan_step: int | None
    scan_total: int | None
    scan_coordinate: str | None
    wall_time_s: float | None
    last_output_age_s: float | None
    opt_converged: bool
    opt_maxiter_reached: bool
    hessian_done: int | None
    hessian_total: int | None
    # results so far
    criteria: list[dict] | None
    negative_eigenvalues: int | None
    imaginary_freqs: list[float] | None
    freq_cycle: int | None           # the cycle an intermediate Hessian's
                                     # frequencies were computed at; None when
                                     # they are the job's final ones
    energy_eh: float | None
    energy_label: str | None
    delta_kj_mol: float | None
    scan_max_kj_mol: float | None
    scan_max_at: float | int | None
    qm2_errors: int
    crash_lines: list[str]
    attention: list[dict]
    # The stage the job is in, from its output; None when it has ended or no
    # phase banner was read.
    phase: str | None = None
    # Which program wrote the log, and -- for a CREST run -- the number of
    # unique conformers its ensemble ended with (D9).
    program: str = "orca"
    conformers: int | None = None
    # ORCA printed that a numerical Hessian did not finish; defaulted so a
    # hand-built JobReport need not name it.
    hessian_incomplete: bool = False
    # What THIS run did, not what a run started now would get: True when the
    # output carries ORCA's `Environment variable XTBEXE for xtb has been
    # set!`, False when the output shows an xtb call without it, None when
    # neither can be read (no output, not an xtb job, or an output that has
    # not reached the call). The report's key, so `ls` and `wait` carry it
    # too; defaulted so a hand-built JobReport need not name it.
    xtbexe_set: bool | None = None
    # Not part of the JSON: what the text renderers need that the contract
    # does not carry.
    _input_read: bool = field(default=True, repr=False)
    _log: str | None = field(default=None, repr=False)
    _liveness_note: str | None = field(default=None, repr=False)
    _converged_reason: str | None = field(default=None, repr=False)
    _path_summary: str | None = field(default=None, repr=False)
    _path_progress: str | None = field(default=None, repr=False)
    # What the input sets up, for the summary pane before the output exists
    # (D3): every QM/layer region as (name, count), the frozen-atom count,
    # where the coordinates come from, and the resources asked for.
    _regions: list = field(default_factory=list, repr=False)
    _frozen_atoms: int | None = field(default=None, repr=False)
    _coords: str | None = field(default=None, repr=False)
    _resources: str | None = field(default=None, repr=False)
    # An xtb scan's profile, as (step, energy) rows: show's own line, never
    # part of the JSON contract.
    _scan_profile: list = field(default_factory=list, repr=False)

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if not k.startswith("_")}

    @property
    def flag_codes(self) -> list[str]:
        return [f["code"] for f in self.attention]


def scan_profile(state: JobState) -> list:
    """The latest point of every scan step that has an energy, by step."""
    return [p for _, p in sorted(state.scan.points.items()) if p.energy is not None]


def build_report(job: Job, now: float | None = None) -> JobReport:  # noqa: C901
    now = time.time() if now is None else now
    state, inp = job.state, job.input
    liveness = job.liveness

    # A job that has ended has no current stage: the last banner it printed is
    # not a phase it is still in.
    ended = job.status in (Status.FINISHED, Status.FAILED, Status.STOPPED, Status.NOT_RUN)

    criteria = None
    if state.convergence_history:
        step = state.convergence_history[-1]
        criteria = [
            {"name": name, "value": getattr(step, v), "tol": getattr(step, t), "ok": getattr(step, c)}
            for name, v, t, c in _CRITERIA if getattr(step, v) is not None
        ]

    delta = scan_max = scan_at = None
    if state.scan.points:
        profile = scan_profile(state)
        if len(profile) > 1:
            top = max(profile, key=lambda p: p.energy)
            scan_max = (top.energy - profile[0].energy) * EH_TO_KJ_PER_MOL
            scan_at = state.scan.values.get(top.scan_step, top.scan_step)
    else:
        energies = [p.energy for p in state.points if p.energy is not None]
        if len(energies) > 1:
            delta = (energies[-1] - energies[0]) * EH_TO_KJ_PER_MOL

    layers = {}
    regions: list = []
    frozen_atoms: int | None = None
    coords: str | None = None
    resources: str | None = None
    if inp is not None:
        layers = {name: {"charge": c, "mult": m} for name, (c, m) in inp.layers.items()}
        if inp.multilayer:
            regions = [(name, len(atoms)) for name, atoms in (inp.region_groups or [])]
        frozen_atoms = len({a for group in (inp.constraints or []) for a in group}) or None
        coords = ((inp.coords_kind or "") + (f" {inp.coords_file}" if inp.coords_file else "")).strip() or None
        if state.program == Program.ORCA:
            if inp.maxcore_mb:
                resources = f"{inp.nprocs or 1} · {inp.maxcore_mb} MB/core"
            elif inp.nprocs:
                resources = f"{inp.nprocs}"
        elif inp.nprocs:
            resources = f"{inp.nprocs}"

    # An IRC path's one-line description and progress, from the parsed rows
    # alone: `ls` builds a report for every job and may not read a trajectory.
    summary = path_summary(state)
    qm_region = job.qm_region()

    return JobReport(
        schema=REPORT_SCHEMA,
        label=job.label,
        path=str(state.path),
        stem=state.stem,
        program=state.program,
        run_types=list(inp.run_types) if inp else [],
        method=inp.method if inp else "",
        basis=state.orca.basis,
        charge=inp.charge if inp else None,
        mult=inp.mult if inp else None,
        layers=layers,
        multilayer=bool(inp and inp.multilayer),
        n_atoms=job.system_atoms(),
        n_qm_atoms=len(qm_region) if qm_region else None,
        nprocs=inp.nprocs if inp else None,
        maxcore_mb=inp.maxcore_mb if inp else None,
        status=job.status.value,
        liveness_source=liveness.source if liveness else None,
        sched_id=liveness.sched_id if liveness else None,
        cycle=state.cycle or None,
        max_cycles=state.max_cycles,
        scan_step=state.scan.step,
        scan_total=state.scan.total,
        scan_coordinate=state.scan.label,
        wall_time_s=job.wall_time_s,
        last_output_age_s=None if state.mtime is None else max(0.0, now - state.mtime),
        opt_converged=state.opt_converged,
        opt_maxiter_reached=state.opt_maxiter_reached,
        hessian_done=state.orca.hessian_done, hessian_total=state.orca.hessian_total,
        hessian_incomplete=state.orca.numerical_incomplete,
        xtbexe_set=state.orca.xtbexe_set,
        criteria=criteria,
        negative_eigenvalues=state.eigen_history[-1][1] if state.eigen_history else None,
        imaginary_freqs=None if state.imaginary_freqs is None else list(state.imaginary_freqs),
        freq_cycle=state.freq_cycle,
        energy_eh=state.final_energy,
        energy_label=state.final_energy_label,
        delta_kj_mol=delta,
        scan_max_kj_mol=scan_max,
        scan_max_at=scan_at,
        qm2_errors=state.orca.qm2_error_count,
        crash_lines=list(state.crash_lines),
        attention=[f.to_dict() for f in job.flags],
        phase=None if ended else state.orca.phase,
        conformers=state.crest.conformer_count,
        _input_read=inp is not None,
        _log=state.log_name,
        _liveness_note=liveness.note if liveness else None,
        _converged_reason=state.opt_converged_reason,
        _path_summary=summary[0] if summary else None,
        _path_progress=summary[1] if summary else None,
        _regions=regions,
        _frozen_atoms=frozen_atoms,
        _coords=coords,
        _resources=resources,
        _scan_profile=([(point.scan_step, point.energy)
                        for point in scan_profile(state)]
                       if state.program == Program.XTB and state.scan.points else []),
    )


# --- rendering -------------------------------------------------------------
#
# Each renderer walks the same list of lines; a line is a key and a run of
# (text, style) segments. Plain text drops the styles, markup wraps each
# styled segment in a Rich tag -- so the two cannot say different things,
# which `test_plain_and_markup_say_the_same_thing` holds them to.

Segment = tuple[str, "str | None"]
Line = tuple[str, list]

# Rich's own escaping rule (rich.markup.escape), restated so the core needs
# no Rich: a '[' that could open a tag gets a backslash.
_MARKUP_TAG_RE = re.compile(r"(\\*)(\[[a-z#/@][^[]*?])")


def escape_markup(text: str) -> str:
    return _MARKUP_TAG_RE.sub(lambda m: f"{m.group(1)}{m.group(1)}\\{m.group(2)}", text)


def status_style_for(status: Status, flagged: bool) -> str:
    """The style a status takes, given whether its job carries Attention
    flags: a finished job with something to look at is not shown in success
    green. One rule for the report and the jobs pane (D5)."""
    if status is Status.FINISHED and flagged:
        return FINISHED_WITH_FLAGS_STYLE
    return STATUS_STYLE[status]


def status_style(report: JobReport) -> str:
    return status_style_for(Status(report.status), bool(report.attention))


def report_lines(report: JobReport) -> list[Line]:  # noqa: C901, PLR0912, PLR0915
    """What the job is, how far it has got, and whether anything is wrong.

    Identity comes from the INPUT, so it is there before the job has written
    a line; everything after the rule comes from the output, and a line
    appears only when it has something to say."""
    lines: list[Line] = [("label", [(report.label, "b")])]

    program = PROGRAM_NAMES[report.program]
    if not report._input_read:
        if report.program != Program.ORCA:
            what = "no command line in the log" if report._log else "no log found"
            lines.append(("run", [(f"{program} · ", None), (what, "dim")]))
        else:
            lines.append(("run", [(f"no {report.stem}.inp read", "dim")]))
    else:
        run = " ".join(report.run_types) or "SP"
        segs: list[Segment] = ([(f"{program} · ", None)]
                               if report.program != Program.ORCA else [])
        segs.append((run, "b"))
        if report.method:
            segs.append((f"  {report.method}", None))
        lines.append(("run", segs))

    if report.basis:
        # From the OUTPUT, not the input: a composite method's basis is never
        # written on the `!` line, and ORCA's own report is what it used.
        lines.append(("basis", [(f"basis  {report.basis}", None)]))

    if report._input_read:
        spin = describe_spin(report.charge, report.mult)
        segs = []
        if report.multilayer:
            total = report.layers.get("total")
            if total:
                segs.append((f"system {describe_spin(total['charge'], total['mult'])}", None))
            else:
                segs += [("system ", None), ("total charge/mult not set", "dim")]
            qm = f"   QM region {spin}"
            if report.n_qm_atoms and report.n_atoms:
                qm += f" ({report.n_qm_atoms} of {report.n_atoms} atoms)"
            segs.append((qm, None))
            for name, cm in report.layers.items():
                if name != "total":
                    segs.append((f"   {name} {describe_spin(cm['charge'], cm['mult'])}", None))
        else:
            segs.append((spin + (f" · {report.n_atoms} atoms" if report.n_atoms else ""), None))
        if report.nprocs:
            mem = f", {report.maxcore_mb} MB/core" if report.maxcore_mb else ""
            segs += [("   ", None), (f"{report.nprocs} procs{mem}", "dim")]
        lines.append(("identity", segs))

    lines.append(("rule", [("─" * 40, "dim")]))

    status = Status(report.status)
    segs = [(report.status, status_style(report))]
    if report.cycle:
        segs.append((f" · cycle {report.cycle}" + (f"/{report.max_cycles}" if report.max_cycles else ""), None))
    if report.scan_step is not None:
        segs.append((f" · scan step {report.scan_step}" + (f"/{report.scan_total}" if report.scan_total else ""), None))
    segs.append((f" · {format_wall_time(report.wall_time_s)}", None))
    if report.last_output_age_s is not None and status is not Status.NOT_RUN:
        segs.append((f" · last output {format_age(report.last_output_age_s)} ago", None))
    if report.opt_converged:
        segs += [(" · ", None), ("optimization converged", "green")]
        if report._converged_reason is not None:
            segs.append((f" (on ORCA's relaxed rule: {report._converged_reason})", "dim"))
    lines.append(("status", segs))

    # Where a running job is, from the last banner it printed: a long single
    # point -- an SCF, a DLPNO triples pass -- writes nothing else for minutes.
    if report.phase is not None:
        lines.append(("phase", [(f"phase      {report.phase}", None)]))

    if report.hessian_total is not None:
        done = report.hessian_done or 0
        lines.append(("hessian", [(f"Hessian    {done}/{report.hessian_total} gradients", None)]))

    # Once a job has ended, how it was known to be running no longer matters,
    # and "liveness: slurm" on a finished job only raises a question.
    ended = status in (Status.FINISHED, Status.FAILED, Status.NOT_RUN)
    if not ended and report.liveness_source and (report.liveness_source != "process" or report._liveness_note):
        note = f" ({report._liveness_note})" if report._liveness_note else ""
        sched = f" · job {report.sched_id}" if report.sched_id else ""
        lines.append(("liveness", [(f"liveness: {report.liveness_source}{note}{sched}", "dim")]))

    for flag in report.attention:
        style = "bold red" if flag["code"] in RED_FLAGS else "yellow"
        lines.append(("flag", [(f"! {flag['message']}", style)]))

    if report.criteria:
        segs = [("criteria   ", None)]
        for i, c in enumerate(report.criteria):
            if i:
                segs.append(("  ", None))
            segs.append((f"{c['name']} ✓", "green") if c["ok"] else (f"{c['name']} ✗", "red"))
        lines.append(("criteria", segs))

    is_ts = any(r.lower() in TS_RUN_TYPES for r in report.run_types)
    if report.negative_eigenvalues is not None:
        n = report.negative_eigenvalues
        text = f"{n} negative eigenvalue{'s' if n != 1 else ''}"
        if is_ts:
            segs = [("Hessian    ", None), (text, "green" if n == 1 else "yellow"), (" (a TS search wants 1)", None)]
        else:
            segs = [(f"Hessian    {text}", None)]
        lines.append(("hessian", segs))

    if report.imaginary_freqs is not None:
        freqs = report.imaginary_freqs
        if freqs:
            values = ", ".join(f"{f:.1f}" for f in freqs)
            segs = [("imaginary  ", None), (str(len(freqs)), "b"), (f": {values} cm⁻¹", None)]
        else:
            segs = [("imaginary  none", None)]
        if report.freq_cycle is not None:
            segs.append((f" (Hessian at cycle {report.freq_cycle}, not the result)", "dim"))
        lines.append(("imaginary", segs))

    if report._path_summary is not None:
        lines.append(("path", [(report._path_summary, None)]))

    if report.energy_eh is not None:
        label = f" ({report.energy_label})" if report.energy_label else ""
        text = f"energy     {report.energy_eh:.6f} Eh{label}"
        if report.scan_max_kj_mol is not None:
            at = report.scan_max_at
            where = f"{at:g}" if isinstance(at, float) else f"step {at}"
            text += f" · scan max {report.scan_max_kj_mol:+.1f} kJ/mol at {where}"
        elif report.delta_kj_mol is not None:
            text += f" · {report.delta_kj_mol:+.1f} kJ/mol since first geometry"
        lines.append(("energy", [(text, None)]))

    if report._scan_profile:
        profile = " · ".join(f"{step}:{energy:.5f}"
                             for step, energy in report._scan_profile)
        lines.append(("scan", [(f"profile    {profile}", None)]))

    if report.crash_lines:
        lines.append(("crash", [("crash markers:", "bold red")]))
        for cl in report.crash_lines[-CRASH_LINES_SHOWN:]:
            lines.append(("crash", [(f"  {cl}", None)]))
    return lines


def _plain(lines: list[Line]) -> str:
    return "\n".join("".join(text for text, _ in segs) for _, segs in lines)


def _markup(lines: list[Line]) -> str:
    def seg(text, style):
        text = escape_markup(text)
        return f"[{style}]{text}[/{style}]" if style else text

    return "\n".join("".join(seg(t, s) for t, s in segs) for _, segs in lines)


def render_plain(report: JobReport) -> str:
    return _plain(report_lines(report))


# --- the summary pane (D2) --------------------------------------------------
#
# The TUI's summary, not `orcamon show`: one labelled row per fact, so what
# the job IS -- run, level, solvent, system -- reads at a glance. The dense
# identity block, the criteria and the Hessian line stay in `report_lines`:
# the chart, the tree's neg eig column and the input already carry them.

_RUN_STRICTNESS = frozenset({"looseopt", "normalopt", "tightopt", "verytightopt"})
_SOLVENT_RE = re.compile(r"(cpcm|cpcmc|smd|ddcosmo|cosmo|alpb|gbsa)(\(.*\))?", re.IGNORECASE)
_DROPPED_LEVEL_RE = re.compile(r"(\w*scf|(def|final)?grid\d+|nofinalgrid)", re.IGNORECASE)
# An ended job's output age is not news; a live job's is how the person
# tells a running job from a quiet one.
_ENDED_STATUSES = (Status.FINISHED, Status.FAILED, Status.STOPPED, Status.NOT_RUN)
_LIVE_STATUSES = (Status.RUNNING, Status.QUIET, Status.QUEUED)


def _run_text(run_types: list[str]) -> str:
    """The run types, strictness last: `OptTS + Freq · TightOpt`."""
    strict = [r for r in run_types if r.lower() in _RUN_STRICTNESS]
    rest = [r for r in run_types if r.lower() not in _RUN_STRICTNESS]
    text = " + ".join(rest) or "SP"
    return f"{text} · {' '.join(strict)}" if strict else text


def _level_parts(method: str) -> tuple[list[str], list[str], list[str]]:
    """`method`'s tokens, split into the multilayer methods, the solvent
    models and the rest -- in input order; SCF and grid keywords are dropped."""
    multilayer: list[str] = []
    solvent: list[str] = []
    rest: list[str] = []
    for token in method.split():
        low = token.lower()
        if low.startswith("qm/") or low.startswith("oniom"):
            multilayer.append(token)
        elif _SOLVENT_RE.fullmatch(token):
            solvent.append(token)
        elif _DROPPED_LEVEL_RE.fullmatch(token):
            continue
        else:
            rest.append(token)
    return multilayer, solvent, rest


def summary_lines(report: JobReport) -> list[Line]:  # noqa: C901, PLR0912, PLR0915
    """The summary pane's labelled rows (D2), one fact per line.

    TUI-only: `orcamon show` keeps `report_lines`, whose identity block and
    criteria lists are for a reader with the whole screen. Here the run, the
    level, the solvent and the system each get a row of their own; criteria,
    the Hessian line and liveness are left out. The resources row (`procs`, or
    `threads` for xtb/CREST) is shown whenever the input set them.

    The label is not a row: the geometry pane's bottom border and the job
    list carry it (D3)."""
    def row(label: str, segs: list[Segment]) -> Line:
        return (label.strip(), [(f"{label:<9}", None), *segs])

    lines: list[Line] = []
    status = Status(report.status)

    segs: list[Segment] = [(report.status, status_style(report)),
                           (f" · {format_wall_time(report.wall_time_s)}", None)]
    if status not in _ENDED_STATUSES and report.last_output_age_s is not None:
        segs.append((f" · output {format_age(report.last_output_age_s)} ago", None))
    lines.append(row("status", segs))

    if not report._input_read:
        if report.program != Program.ORCA:
            what = "no command line in the log" if report._log else "no log found"
            lines.append(row("run", [(f"{PROGRAM_NAMES[report.program]} · ", None), (what, "dim")]))
        else:
            lines.append(row("run", [(f"no {report.stem}.inp read", "dim")]))
    else:
        run = _run_text(report.run_types)
        if report.program != Program.ORCA:
            run = f"{PROGRAM_NAMES[report.program]} · {run}"
        lines.append(row("run", [(run, None)]))

        multilayer, solvent, rest = _level_parts(report.method)
        parts = [*multilayer]
        if rest:
            parts.append(" ".join(rest))
        level = " · ".join(parts)
        if report.basis and report.basis.lower() not in {t.lower() for t in rest}:
            # A basis the method already names is not repeated.
            level = f"{level} / {report.basis}" if level else report.basis
        if level:
            lines.append(row("level", [(level, None)]))
        if solvent:
            lines.append(row("solvent", [(" ".join(solvent), None)]))

        atoms = f"{report.n_atoms} atoms · " if report.n_atoms else ""
        if report.multilayer:
            total = report.layers.get("total")
            if total:
                lines.append(row("system", [(atoms, None),
                                            (describe_spin(total["charge"], total["mult"]), None)]))
            else:
                lines.append(row("system", [(atoms, None), ("total charge/mult not set", "dim")]))
        else:
            lines.append(row("system", [(atoms, None),
                                        (describe_spin(report.charge, report.mult), None)]))

        if report.multilayer:
            qm = f"{report.n_qm_atoms} atoms · " if report.n_qm_atoms else ""
            lines.append(row("QM", [(qm, None), (describe_spin(report.charge, report.mult), None)]))
            for name, cm in report.layers.items():
                if name != "total":
                    lines.append(row(name, [(describe_spin(cm["charge"], cm["mult"]), None)]))

        if status is Status.NOT_RUN:
            if report._frozen_atoms is not None:
                n = report._frozen_atoms
                lines.append(row("frozen", [(f"{n} atom{'s' if n != 1 else ''}", None)]))
            if report._coords:
                lines.append(row("coords", [(report._coords, None)]))
        if report._resources:
            label = "procs" if report.program == Program.ORCA else "threads"
            lines.append(row(label, [(report._resources, None)]))

    if report._path_summary is not None:
        lines.append(row("path", [(report._path_summary, None)]))

    if status in _LIVE_STATUSES:
        if report._path_progress is not None:
            # A path row may already carry it (a CREST stage): say it once.
            progress = ("" if report._path_progress in (report._path_summary or "")
                        else report._path_progress)
        else:
            bits = []
            if report.scan_step is not None:
                bits.append(f"scan step {report.scan_step}"
                            + (f"/{report.scan_total}" if report.scan_total else ""))
            if report.cycle:
                bits.append(f"cycle {report.cycle}"
                            + (f"/{report.max_cycles}" if report.max_cycles else ""))
            progress = " · ".join(bits)
        if progress:
            lines.append(row("progress", [(progress, None)]))
    else:
        cycle = (f"{report.cycle}/{report.max_cycles}"
                 if report.cycle and report.max_cycles
                 else str(report.cycle) if report.cycle else "")
        # A scan first: its cycle counts restart at every step, so "converged
        # at cycle 27/200" would describe the last step as if it were the job.
        if report.scan_step is not None:
            segs = [(f"scan step {report.scan_step}"
                     + (f"/{report.scan_total}" if report.scan_total else ""), None)]
            if report.opt_converged:
                segs.append((" · last step converged", "green"))
            lines.append(row("result", segs))
        elif report.opt_converged:
            segs = [(f"converged at cycle {cycle}", "green")]
            if report._converged_reason is not None:
                segs.append((" (relaxed rule)", None))
            lines.append(row("result", segs))
        elif report.opt_maxiter_reached:
            lines.append(row("result", [(f"not converged: MaxIter at cycle {cycle}", "red")]))

    if report.hessian_total is not None:
        done = report.hessian_done or 0
        lines.append(row("hessian", [(f"{done}/{report.hessian_total} gradients", None)]))

    if report.imaginary_freqs is not None:
        if report.imaginary_freqs:
            values = ", ".join(f"{f:.1f}" for f in report.imaginary_freqs)
            segs = [(f"{len(report.imaginary_freqs)} imaginary: {values} cm⁻¹", None)]
        else:
            segs = [("none", None)]
        if report.freq_cycle is not None:
            segs.append((f" (Hessian at cycle {report.freq_cycle}, not the result)", "dim"))
        lines.append(row("imag", segs))

    if report.energy_eh is not None:
        segs = [(f"{report.energy_eh:.6f} Eh", None)]
        if report.energy_label:
            segs.append((f" ({report.energy_label})", None))
        if report.scan_max_kj_mol is not None:
            at = report.scan_max_at
            where = f"{at:g}" if isinstance(at, float) else f"step {at}"
            segs.append((f" · scan max {report.scan_max_kj_mol:+.1f} kJ/mol at {where}", None))
        lines.append(row("energy", segs))

    for flag in report.attention:
        style = "bold red" if flag["code"] in RED_FLAGS else "yellow"
        lines.append(("flag", [(f"! {flag['message']}", style)]))
    if report.crash_lines:
        lines.append(("crash", [("crash markers:", "bold red")]))
        for cl in report.crash_lines[-CRASH_LINES_SHOWN:]:
            lines.append(("crash", [(f"  {cl}", None)]))
    return lines


def render_summary_markup(report: JobReport) -> str:
    return _markup(summary_lines(report))


# --- the convergence table --------------------------------------------------


def step_label(step: GeometryStep) -> str:
    return f"{step.scan_step}·{step.cycle}" if step.scan_step is not None else str(step.cycle)


def steps_rows(state: JobState, n: int | None = STEP_ROWS) -> list[dict]:
    """The last `n` optimization cycles (all when `n` is None), oldest first:
    per criterion its value, tolerance and verdict, and the Hessian's
    negative-eigenvalue count where one was printed for that cycle."""
    history = state.convergence_history
    start = 0 if n is None else max(0, len(history) - n)
    rows = []
    for i in range(start, len(history)):
        step = history[i]
        rows.append({
            "cycle": step.cycle,
            "scan_step": step.scan_step,
            "label": step_label(step),
            "criteria": {
                name: {"value": getattr(step, v), "tol": getattr(step, t), "ok": getattr(step, c)}
                for name, v, t, c in _CRITERIA
            },
            "neg_eig": step.neg_eig,
        })
    return rows


def _steps_lines(rows: list[dict]) -> list[Line]:
    """One row per cycle, newest last, under a header and the tolerances.

    This was five rows per cycle for eight cycles -- 41 lines in a pane with
    room for 8, which clipped from the bottom and so only ever showed the
    OLDEST cycles of the eight, never the one running."""
    if not rows:
        return [("empty", [("no geometry convergence data yet", "dim")])]
    width = 10
    with_eig = any(r["neg_eig"] is not None for r in rows)
    head = f"{'cycle':>7} " + "".join(f"{name:>{width}}" for name in CRITERIA_NAMES)
    if with_eig:
        head += f"{'neg eig':>{width}}"
    last = rows[-1]["criteria"]
    tol = f"{'tol':>7} " + "".join(
        f"{last[name]['tol']:>{width}.1e}" if last[name]["tol"] is not None else " " * width
        for name in CRITERIA_NAMES
    )
    lines: list[Line] = [("head", [(head, "b")]), ("tol", [(tol.rstrip(), "dim")])]
    for row in rows:
        segs: list[Segment] = [(f"{row['label']:>7} ", None)]
        for name in CRITERIA_NAMES:
            c = row["criteria"][name]
            if c["value"] is None:
                segs.append((" " * width, None))
                continue
            # The mark is in the TEXT, not only the colour, so plain output
            # and a colour-blind reader see which criteria are met.
            mark = "*" if c["ok"] else " "
            segs.append((f"{c['value']:>{width - 1}.1e}{mark}", "green" if c["ok"] else "red"))
        if with_eig:
            segs.append((f"{'-' if row['neg_eig'] is None else row['neg_eig']:>{width}}", None))
        lines.append(("row", segs))
    return lines


def render_steps_plain(rows: list[dict]) -> str:
    return "\n".join(line.rstrip() for line in _plain(_steps_lines(rows)).split("\n"))


# --- the geometry a point stands for ---------------------------------------


def geometry_shown(job: Job | None,  # noqa: C901
                   point: GeometryPoint | PathPoint | None
                   ) -> tuple[list, object]:
    """The atoms to draw for `point` (a scrub selection from the chart) and
    the point they actually belong to.

    `point` None means "follow the job": its newest geometry. A point whose
    coordinates were never printed -- ORCA stops printing them on some long
    optimizations -- borrows the nearest EARLIER point's, and the second value
    says so, so the pane can label what it is really showing instead of
    passing one cycle's structure off as another's."""
    if job is None:
        return [], None
    if isinstance(point, PathPoint):
        # A path point's geometry comes with it or not at all -- there is no
        # earlier point on the path to borrow one from.
        return (point.atoms, point) if point.atoms else ([], None)
    fallback = getattr(job, "file_geometry", None)
    if fallback is not None and job.geometry_is_partial():
        return fallback.atoms, fallback
    state = job.state
    if point is None:
        for p in reversed(state.points):
            if p.atoms:
                return p.atoms, p
        if state.atoms:
            return state.atoms, None
        # Nothing printed: the file the job wrote, or its input geometry,
        # carrying its source so the pane can say what it is showing.
        fallback = getattr(job, "file_geometry", None)
        if fallback is not None:
            return fallback.atoms, fallback
        return [], None
    if point.atoms:
        return point.atoms, point
    history = list(state.points)
    try:
        start = next(i for i, p in enumerate(history) if p is point)
    except StopIteration:
        start = len(history)
    for p in reversed(history[:start]):
        if p.atoms:
            return p.atoms, p
    return [], None


def describe_point(point: GeometryPoint | FileGeometry | PathPoint | None) -> str:
    if point is None:
        return ""
    if isinstance(point, PathPoint):
        return point.label
    if isinstance(point, FileGeometry):
        return point.source
    if point.scan_step is not None:
        return f"scan step {point.scan_step} · cycle {point.cycle}"
    return f"cycle {point.cycle}" if point.cycle else ""


def external_xtb(root: Path | str, environment: dict[str, str], job: Job) -> dict | None:
    """The environment ORCA would give a job's external xtb (D11): `{"value",
    "source"}` -- the request's `XTBEXE`, or the root's `.orcamon.env` one
    (`source` its path), or `{"value": None, "source": None}` when neither
    sets it. None when the job has no ORCA input or does not call xtb, so the
    line is shown only where it means something."""
    from . import envfile
    from .orca_input import uses_external_xtb

    inp = job.input
    if job.state.program != Program.ORCA or inp is None or not uses_external_xtb(inp):
        return None
    process = environment.get("XTBEXE")
    if process:
        return {"value": process, "source": "process"}
    root = Path(root)
    path = envfile.find(root) or root / envfile.ENV_FILE_NAME
    try:
        values = envfile.read(path)
    except envfile.EnvFileError:
        # `run` refuses a malformed file; `show`/`check` must still answer,
        # so the line falls back to naming no file value.
        values = None
    if values is not None and "XTBEXE" in values:
        return {"value": values["XTBEXE"], "source": str(path)}
    return {"value": None, "source": None}


def external_xtb_text(info: dict, run: bool | None = None) -> str:
    """The one informational line `check` and `show` print for an external
    xtb job. `run` is what the job's own output says its run did -- True (the
    output carries ORCA's line for `XTBEXE`) or False (it shows xtb's banner
    with no such line) -- and the line is then that fact about the past.
    `run` None means the output cannot say: the line then names the effective
    `XTBEXE`, the binary a run started now would call, its env-file source
    when it has one, or `unset`. Information, never an attention flag."""
    if run is True:
        return "external xtb  this run had XTBEXE set"
    if run is False:
        return "external xtb  this run used ORCA's own xtb"
    if info["value"] is None:
        return "external xtb  XTBEXE unset"
    origin = (f" (from {info['source']})"
              if info["source"] and info["source"] != "process" else "")
    return f"external xtb  XTBEXE={info['value']}{origin}"
