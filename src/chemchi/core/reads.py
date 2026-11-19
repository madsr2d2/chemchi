"""The chain's read commands: one request, one answer and one function each.

The chain (`chain.Reader`) calls these commands in-process, and the core may
not import the command tier. So the work of each of those commands lives
here, as a function from a typed request to a typed answer: the request carries
everything the work may look at -- the jobs it reports on, and, where the work
resolves a binary or an environment value, the working folder and the
environment as fields rather than the process's.

The answer holds the command's JSON document, its text lines and whether the
job it read is failed or stopped. Both forms come from that one answer: the
command module only reads its flags into the request and wraps the answer in
the tier's `Result`.
"""
from __future__ import annotations

import math
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import barrier as barriermath
from . import atomorder, bondorders, bondset, commandjob, cresttoml, draft, diff, edit, explore_records
from . import graph, legacy, paths, rings, selection, vibrations
from .pairs import PAIR_CUTOFF_A
from . import runner
from .envfile import root_environment
from .errors import UsageError
from .geometry import FileGeometry, bonds
from .job import Job
from .orca_input import describe_spin
from .parser import HISTORY_LEN, Program
from .points import Address, path_point, point_doc, requested_point
from .units import EH_TO_KJ_PER_MOL
from .report import (
    build_report, describe_point, external_xtb, external_xtb_text, render_plain,
    scan_profile,
)
from .resolve import ResolveError
from .status import BAD, PROGRAM_NAMES


@dataclass(frozen=True)
class Answer:
    """What a read answers: its JSON document, its text lines, whether the
    job it read is failed or stopped (exit 1), and whether the lines are
    exempt from `--max-lines` because a complete answer is the point."""
    document: dict
    lines: list[str]
    bad: bool = False
    uncapped: bool = False


def _bad(job: Job) -> bool:
    return job.status.value in BAD


# --- show -------------------------------------------------------------------


@dataclass(frozen=True)
class ShowRequest:
    """`show`: the job, and the folder and environment an env-file `XTBEXE`
    is resolved in."""
    root: Path
    environment: dict[str, str]
    job: Job


@dataclass(frozen=True)
class ShowAnswer(Answer):
    """`show`'s answer: the report's document and its two text lines."""


def read_show(request: ShowRequest) -> ShowAnswer:
    """One job's summary: the report, and the external xtb line when the job
    calls one."""
    job = request.job
    report = build_report(job)
    xtb = external_xtb(request.root, request.environment, job)
    document = {"job": report.to_dict()}
    lines = [render_plain(report)]
    if xtb is not None:
        document["external_xtb"] = xtb
        lines.append(external_xtb_text(xtb, report.xtbexe_set))
    return ShowAnswer(document=document, lines=lines, bad=_bad(job))


# --- input ------------------------------------------------------------------


@dataclass(frozen=True)
class InputRequest:
    """`input`: the job whose input is reported."""
    job: Job


@dataclass(frozen=True)
class InputAnswer(Answer):
    """`input`'s answer: the input document and its lines."""


def _crest_answer(job: Job, doc: dict, source: str, name: str | None = None) -> InputAnswer:
    """`input` for a CREST TOML job.

    The runtype, the `[[calculation.level]]` methods and solvent, the spin,
    the threads and the coordinate file come from CREST's own file, or from
    the copy CREST echoed into its log when the run has one. `source`
    says which of the two this is, and `name` the file's own name."""
    rt = cresttoml.runtype(doc)
    label = cresttoml.RUNTYPE_LABELS.get(rt, rt)
    tables = cresttoml.levels(doc)
    methods = [str(level["method"]) for level in tables if level.get("method") is not None]
    inp = cresttoml.toml_input(doc)
    solvent = next((f"{key} {level[key]}" for level in tables
                    for key in ("alpb", "gbsa") if key in level), None)
    ensemble = doc.get("input_ensemble", doc.get("ensemble_input"))
    constraints = doc.get("constraints")
    freeze = doc.get("freeze")
    threads = doc.get("threads")
    threads = threads if isinstance(threads, int) else None
    dynamics = doc.get("dynamics")
    dynamics = dynamics if isinstance(dynamics, dict) else {}

    document = {"job": job.label, "crest": {
        "runtype": rt, "label": label, "methods": methods,
        "charge": inp.charge, "uhf": (inp.mult if inp.mult is not None else 1) - 1,
        "solvent": solvent,
        "threads": threads, "input": doc["input"],
        "input_ensemble": ensemble, "constraints": constraints,
        "freeze": freeze, "source": source,
    }}

    origin = name if name is not None else "the run's log"
    lines = [f"{job.label}  ({origin})", f"runtype    {rt}  ({label})",
             f"method     {' · '.join(inp.keywords)}"]
    level = cresttoml.orca_level(doc)
    if level is not None:
        cmd = level.get("orca_cmd")
        if isinstance(cmd, str) and cmd:
            lines.append(f"orca cmd   {cmd}")
        else:
            lines.append("orca cmd   orca, from PATH (no orca_cmd)")
        line = cresttoml.orca_line(job.state.path, level)
        lines.append(f"orca line  {line}" if line is not None else "orca line  not read")
        template = level.get("orca_template")
        if isinstance(template, str):
            lines.append(f"template   {template}")
    lines.append(f"spin       {describe_spin(inp.charge, inp.mult)}")
    if threads is not None:
        lines.append(f"threads    {threads}")
    lines.append(f"input      {doc['input']}")
    if ensemble is not None:
        lines.append(f"ensemble   {ensemble}")
    if constraints is not None:
        lines.append(f"held       {constraints}")
    if freeze is not None:
        lines.append(f"frozen     {freeze}")
    if "length_ps" in dynamics and "temp" in dynamics:
        lines.append(f"dynamics   {dynamics['length_ps']} ps at {dynamics['temp']} K")
    return InputAnswer(document=document, lines=lines, bad=_bad(job))


def read_input(request: InputRequest) -> InputAnswer:  # noqa: C901, PLR0912
    """What a job's input asks for: run types, method, charge and
    multiplicity, or a CREST job's TOML fields."""
    job = request.job
    if job.state.program == Program.CREST:
        doc = (cresttoml.parse(job.state.crest.toml_text)
               if job.state.crest.toml_text is not None else None)
        if doc is not None:
            return _crest_answer(job, doc, "log")
        path = commandjob.job_file(job.state.path, job.state.file_stem, job.state.program)
        if path.suffix == ".toml":
            doc = cresttoml.read(path)
            if doc is not None:
                return _crest_answer(job, doc, "file", path.name)
    if job.state.program != Program.ORCA:
        raise UsageError(
            f"input works on ORCA jobs; {job.label} is a "
            f"{_program_name(job)} job" + _input_command_hint(job))
    inp = job.input
    if inp is None:
        raise UsageError(f"no readable input: {job.inp_path}")
    layers = {name: {"charge": c, "mult": m} for name, (c, m) in inp.layers.items()}
    doc = {
        "run_types": inp.run_types, "method": inp.method, "keywords": inp.keywords,
        "charge": inp.charge, "mult": inp.mult, "multilayer": inp.multilayer, "layers": layers,
        "nprocs": inp.nprocs, "maxcore_mb": inp.maxcore_mb,
        "coords": inp.coords_kind, "coords_file": inp.coords_file,
        "solvation": inp.solvation,
        "regions": {name: atoms for name, atoms in inp.region_groups or []},
        "constraints": inp.constraints,
        "hessian": inp.initial_hessian,
        "basis_reported": job.state.orca.basis,
    }
    lines = [f"{job.label}  ({job.inp_path.name})",
             f"run types  {' '.join(inp.run_types) or 'SP (none named)'}",
             f"method     {inp.method or '-'}",
             f"spin       {describe_spin(inp.charge, inp.mult)}"
             + ("   (the QM region)" if inp.multilayer else "")]
    if inp.multilayer:
        for name, (c, m) in inp.layers.items():
            lines.append(f"  {name:<8} {describe_spin(c, m)}")
        if "total" not in inp.layers:
            lines.append("  total    not set")
    if inp.solvation:
        model, solvent = inp.solvation["model"], inp.solvation["solvent"]
        lines.append(f"solvation  {model}({solvent})" if solvent else f"solvation  {model}")
    if inp.region_groups:
        lines.append("regions    " + " · ".join(
            f"{name} {len(atoms)}" for name, atoms in inp.region_groups))
    if inp.constraints:
        for atoms in inp.constraints:
            lines.append(f"frozen     {len(atoms)} atom{'' if len(atoms) == 1 else 's'}: "
                         f"{','.join(str(a) for a in atoms)}")
    if inp.initial_hessian:
        hess = inp.initial_hessian
        if hess["kind"] == "inhess":
            line = f"hessian    inhess {hess['mode']}"
            if hess["file"]:
                line += f' "{hess["file"]}"'
            lines.append(line)
        else:
            lines.append(f"hessian    Calc_Hess {'true' if hess['value'] else 'false'}")
    coords = inp.coords_kind or "-"
    if inp.coords_file:
        coords += f" {inp.coords_file}"
    lines.append(f"coords     {coords}")
    if inp.nprocs or inp.maxcore_mb:
        lines.append(f"resources  {inp.nprocs or '?'} procs, {inp.maxcore_mb or '?'} MB/core")
    if job.state.orca.basis:
        lines.append(f"basis      {job.state.orca.basis}   (as ORCA reported it)")
    return InputAnswer(document={"job": job.label, "input": doc}, lines=lines, bad=_bad(job))


def _program_name(job: Job) -> str:
    return PROGRAM_NAMES[job.state.program]


def _input_command_hint(job: Job) -> str:
    command_line = getattr(job.state, "command_line", None)
    return f" (its command: {command_line})" if command_line is not None else ""


# --- geom -------------------------------------------------------------------


@dataclass(frozen=True)
class GeomRequest:
    """`geom`: the job, the geometry address, the region and atoms asked for."""
    job: Job
    where: Address = Address()
    region: str = "all"
    atoms: str | None = None


@dataclass(frozen=True)
class GeomAnswer(Answer):
    """`geom`'s answer: the XYZ document and its lines."""


def read_geom(request: GeomRequest) -> GeomAnswer:
    """A geometry as XYZ: the whole system or a multilayer job's QM region,
    optionally only some atoms."""
    job, region_asked, atoms_asked = request.job, request.region, request.atoms
    where = request.where

    state = job.state
    point = requested_point(job, where)

    indices = list(range(len(point.atoms)))
    region = "all"
    if region_asked == "qm" and state.orca.qm_atom_indices:
        indices = [i for i in indices if i in state.orca.qm_atom_indices]
        region = "qm"
    if atoms_asked is not None:
        try:
            keep = selection.parse_ranges(atoms_asked, len(point.atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        indices = [i for i in indices if i in keep]
        if not indices:
            raise UsageError(f"none of the atoms {atoms_asked} is in the QM region")
    atoms = [point.atoms[i] for i in indices]
    energy = ""
    if point.energy is not None:
        label = f" ({point.energy_label})" if point.energy_label else ""
        energy = f" · E = {point.energy:.9f} Eh{label}"
    where_text = describe_point(point)
    document = {
        "job": job.label, "region": region,
        "point": point_doc(point),
        "atoms": [[el, x, y, z] for el, x, y, z in atoms],
    }
    if atoms_asked is not None:
        document["indices"] = indices
    lines = [str(len(atoms)),
             f"{job.label}{' · ' + where_text if where_text else ''}{energy}"
             + (" · QM1 region" if region == "qm" else "")
             + (f" · atoms {selection.format_ranges(indices, ',')}"
                if atoms_asked is not None else "")]
    lines += [f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms]
    return GeomAnswer(document=document, lines=lines, bad=_bad(job), uncapped=True)


# --- measure ----------------------------------------------------------------


@dataclass(frozen=True)
class MeasureRequest:
    """`measure`: the job, the geometry address and the atom groups to
    measure (each 2 to 4 atoms)."""
    job: Job
    where: Address = Address()
    groups: tuple[tuple[int, ...], ...] = ()


@dataclass(frozen=True)
class MeasureAnswer(Answer):
    """`measure`'s answer: the measurement document and its lines."""


def read_measure(request: MeasureRequest) -> MeasureAnswer:
    """The distance, angle or dihedral between 2 to 4 atoms of a geometry,
    several at once."""
    job, where, groups = request.job, request.where, request.groups
    point = requested_point(job, where)
    results = []
    for idx in groups:
        try:
            kind, value = _measurement(point.atoms, idx)
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        results.append((idx, kind, value, [point.atoms[i][0] for i in idx]))
    docs = [{"atoms": [{"atom": i, "element": e} for i, e in zip(idx, elements)],
             "kind": kind, "value": round(value, 4),
             "unit": "angstrom" if kind == "distance" else "degree"}
            for idx, kind, value, elements in results]
    if len(docs) == 1:
        document = {"job": job.label, "point": point_doc(point), **docs[0]}
    else:
        document = {"job": job.label, "point": point_doc(point), "measurements": docs}
    where_text = describe_point(point)
    lines = []
    for idx, kind, value, elements in results:
        line = f"{_measurement_text(kind, idx, value)} ({'-'.join(elements)}) · {job.label}"
        if where_text:
            line += f" · {where_text}"
        lines.append(line)
    return MeasureAnswer(document=document, lines=lines, bad=_bad(job), uncapped=True)


def _measurement(atoms, indices):
    from .geometry import measure

    return measure(atoms, indices)


def _measurement_text(kind, indices, value) -> str:
    from .geometry import measurement_text

    return measurement_text(kind, indices, value)


# --- energies ---------------------------------------------------------------

ENERGIES_DEFAULT_LAST = 50


@dataclass(frozen=True)
class EnergiesRequest:
    """`energies`: the job, and how many rows to show."""
    job: Job
    last: int | None = None


@dataclass(frozen=True)
class EnergiesAnswer(Answer):
    """`energies`'s answer: the rows document and its table."""


def read_energies(request: EnergiesRequest) -> EnergiesAnswer:  # noqa: C901, PLR0912
    """The energy of every geometry, or of every scan step."""
    job, last = request.job, request.last
    state = job.state
    label = state.final_energy_label
    view = paths.reaction_path(job)
    if view is not None:
        return _energies_path(job, state, view, label, last)

    rows: list[dict] = []
    truncated = False
    if state.scan.points:
        mode = "scan"
        profile = [(p, p.energy) for p in scan_profile(state) if p.energy is not None]
        if profile:
            first = profile[0][1]
            lowest = min(found for _p, found in profile)
            top = max(profile, key=lambda pair: pair[1])[0]
            for p, energy in profile:
                rows.append({
                    "step": p.scan_step,
                    "coordinate": state.scan.values.get(p.scan_step) if state.scan.params == 1 else None,
                    "energy_eh": energy,
                    "label": p.energy_label,
                    "dE_first_kj_mol": (energy - first) * EH_TO_KJ_PER_MOL,
                    "dE_lowest_kj_mol": (energy - lowest) * EH_TO_KJ_PER_MOL,
                    "max": p is top and len(profile) > 1,
                })
        if last:
            rows = rows[-last:]
    else:
        mode = "opt"
        points = [(p, p.energy) for p in state.points if p.energy is not None]
        truncated = len(state.points) >= HISTORY_LEN
        if points:
            first = points[0][1]
            for p, energy in points:
                rows.append({
                    "cycle": p.cycle,
                    "energy_eh": energy,
                    "label": p.energy_label,
                    "dE_kj_mol": (energy - first) * EH_TO_KJ_PER_MOL,
                })
        rows = rows[-(last or ENERGIES_DEFAULT_LAST):]

    document = {"job": job.label, "mode": mode, "truncated": truncated, "rows": rows}
    lines: list[str] = []
    if not rows:
        lines.append("no energies yet")
    elif mode == "scan":
        coord = state.scan.label if state.scan.params == 1 and state.scan.label else None
        head = f"{'step':>5}  " + (f"{coord[:18]:>18}  " if coord else "") + \
            f"{'energy/Eh':>18}  {'dE step1':>10}  {'dE lowest':>10}"
        lines.append(head + "   (kJ/mol)")
        for row in rows:
            c = f"{row['coordinate']:>18.4f}  " if coord else ""
            mark = "  <- max" if row["max"] else ""
            lines.append(f"{row['step']:>5}  {c}{row['energy_eh']:>18.9f}  {row['dE_first_kj_mol']:>+10.2f}"
                         f"  {row['dE_lowest_kj_mol']:>+10.2f}{mark}")
        if len(rows) >= 3:
            a, b = max(zip(rows, rows[1:]),
                       key=lambda pair: abs(pair[1]["energy_eh"] - pair[0]["energy_eh"]))
            change = (b["energy_eh"] - a["energy_eh"]) * EH_TO_KJ_PER_MOL
            lines.append(f"largest change between neighbouring steps: {a['step']} -> {b['step']}, "
                         f"{change:+.2f} kJ/mol")
    else:
        if truncated:
            lines.append(f"earliest points not kept (the last {HISTORY_LEN} geometries are); "
                         "dE is from the first point shown")
        lines.append(f"{'cycle':>6}  {'energy/Eh':>18}  {'dE (kJ/mol)':>12}")
        for row in rows:
            lines.append(f"{row['cycle']:>6}  {row['energy_eh']:>18.9f}  {row['dE_kj_mol']:>+12.2f}")
    if rows and label:
        lines.append(f"energies are the {label} total")
    return EnergiesAnswer(document=document, lines=lines, bad=_bad(job))


def _energies_path(job, state, view, label: str | None, last: int | None) -> EnergiesAnswer:
    """The energies of an IRC or NEB path, a finished CREST ensemble or an
    ORCA-DOCKER pose set: one row per point, with ORCA's own dE from the TS
    (IRC) or from image 0 (NEB) and, for an IRC, the monitored internals the
    header names. A CREST ensemble's dE is from its lowest conformer -- a
    screen's from its lowest structure -- and a DOCKER pose set's from its
    lowest pose, with ORCA's interaction energy in the `Einter_kcal_mol`
    monitor. Every pose of every guest is a row, numbered by energy. A
    DOCKER pose set's label line is not printed either: `label` names the
    run's final energy, which only one row is."""
    rows = view.points[-last:] if last else view.points
    document = {"job": job.label, "mode": view.kind, "truncated": False,
                "rows": [{"point": p.index, "label": p.label, "energy_eh": p.energy,
                          "dE_kj_mol": p.de_kj_mol, "monitors": p.monitors}
                         for p in rows]}
    monitors = (state.irc.monitors if view.kind == "irc"
                else ["Einter_kcal_mol"] if view.kind == "docker" else [])
    head = f"{'point':>6}  {'label':<20}  {'energy/Eh':>18}  {'dE (kJ/mol)':>12}"
    lines = [head + "".join(f"  {name:>16}" for name in monitors)]
    for p in rows:
        energy = f"{p.energy:>18.9f}" if p.energy is not None else f"{'-':>18}"
        line = f"{p.index:>6}  {p.label:<20}  {energy}  {p.de_kj_mol:>+12.2f}"
        for name in monitors:
            value = p.monitors.get(name)
            line += f"  {value:>16.2f}" if value is not None else f"  {'-':>16}"
        lines.append(line)
    footer = {"irc": "dE from the TS", "neb": "dE from image 0",
              "ensemble": "dE from the lowest conformer",
              "docker": "dE from the lowest pose; Einter is ORCA's interaction "
                        "energy in kcal/mol"}[view.kind]
    if (view.kind == "ensemble" and view.points
            and view.points[0].label.startswith("structure")):
        # A screen's rows are structures, not conformers.
        footer = "dE from the lowest structure"
    lines.append(footer)
    if view.kind == "docker" and view.docked is not None:
        lines.append(f"{view.docked_file} is pose {view.docked} "
                     f"({view.docked_label or view.docked})")
    if label and view.kind not in ("ensemble", "docker"):
        lines.append(f"energies are the {label} total")
    return EnergiesAnswer(document=document, lines=lines, bad=_bad(job))


# --- freqs ------------------------------------------------------------------


@dataclass(frozen=True)
class FreqsRequest:
    """`freqs`: the job, and whether one mode's atoms or the frequency list
    is asked for."""
    job: Job
    lowest: int = 6
    mode: int | None = None
    top: int | None = None


@dataclass(frozen=True)
class FreqsAnswer(Answer):
    """`freqs`'s answer: the frequencies or one mode, and their lines."""


def read_freqs(request: FreqsRequest) -> FreqsAnswer:  # noqa: C901, PLR0912
    """The imaginary and lowest real frequencies, or the atoms one mode
    moves."""
    job = request.job
    mode_index, top_asked, lowest = request.mode, request.top, request.lowest

    freqs = job.state.frequencies
    if mode_index is not None:
        if freqs is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        # The same geometry choice as `snapshot --mode` and `displace --mode`,
        # from the one resolver: the structure that holds the mode -- the
        # whole system for a multilayer job whose log printed only its QM
        # block -- or a refusal, rather than atoms ranked against the wrong
        # structure. A refusal is the usage error with its own wording.
        resolution = vibrations.resolve_mode(job, mode_index)
        if isinstance(resolution, vibrations.ModeRefusal):
            raise UsageError(resolution.message)
        mode = resolution.mode
        top = 8 if top_asked is None else top_asked
        rows = vibrations.participation(resolution.atoms, resolution.qm_atom_indices, mode, top)
        if rows is None:
            raise UsageError(f"no geometry in this job holds mode {mode_index} "
                             f"({len(mode.vector) // 3} atoms)")
        share, why = vibrations.share(job, mode, len(resolution.atoms))
        document: dict = {"job": job.label, "mode": {
            "index": mode.index, "cm1": mode.cm1,
            "atoms": [{"atom": atom, "element": element, "relative": round(relative, 4)}
                      for atom, element, relative in rows],
            "share": None if share is None else {
                "qm_region": round(share.qm_region, 4), "host": round(share.host, 4)},
        }}
        lines = [f"mode {mode.index}  {mode.cm1:.2f} cm-1 "
                 f"({'imaginary' if mode.cm1 < 0 else 'real'}), drawn on {len(resolution.atoms)} atoms",
                 f"{'atom':>6}  {'el':<2}  {'relative':>8}"]
        lines += [f"{atom:>6}  {element:<2}  {relative:>8.2f}"
                  for atom, element, relative in rows]
        if share is not None:
            qm_pct = round(share.qm_region * 100)
            lines.append(f"share  QM region {qm_pct} % · host {100 - qm_pct} %")
        elif why is not None:
            lines.append(f"share  not known: {why}")
        lines.append("relative: each atom's displacement in this mode over the largest one's")
        return FreqsAnswer(document=document, lines=lines, bad=_bad(job))
    if top_asked is not None:
        raise UsageError("--top needs --mode")
    if freqs is None:
        return FreqsAnswer(document={"job": job.label, "n_modes": None, "imaginary": None,
                                     "lowest_real": None, "freq_cycle": None},
                           lines=["no frequency block yet"], bad=_bad(job), uncapped=True)

    imaginary = [(i, f) for i, f in enumerate(freqs) if f < 0]
    real = sorted(((i, f) for i, f in enumerate(freqs) if f > 0),
                  key=lambda m: m[1])[: max(0, lowest)]
    zero = sum(1 for f in freqs if f == 0)
    lines = [f"{len(freqs)} modes ({zero} zero, {len(imaginary)} imaginary)"]
    label = vibrations.hessian_label(job.state)
    if label is not None:
        # A Hessian an optimisation computed on its way, such as an OptTS's
        # Calc_Hess block before it stopped at MaxIter: shown for what it is,
        # and not the job's frequencies, as `--mode` holds too.
        document = {"job": job.label, "n_modes": None, "imaginary": None,
                    "lowest_real": None, "freq_cycle": job.state.freq_cycle}
        lines.insert(0, f"no frequencies of the result: the block printed is {label}")
    else:
        document = {
            "job": job.label, "n_modes": len(freqs),
            "imaginary": [{"mode": i, "cm1": f} for i, f in imaginary],
            "lowest_real": [{"mode": i, "cm1": f} for i, f in real],
            "freq_cycle": None,
        }
    if imaginary:
        lines.append("imaginary:")
        for i, f in imaginary:
            lines.append(f"  mode {i:>4}  {f:>10.2f} cm-1")
    else:
        lines.append("imaginary: none")
    if real:
        lines.append(f"lowest {len(real)} real:")
        for i, f in real:
            lines.append(f"  mode {i:>4}  {f:>10.2f} cm-1")
    return FreqsAnswer(document=document, lines=lines, bad=_bad(job))


# --- connectivity -----------------------------------------------------------


@dataclass(frozen=True)
class ConnectivityRequest:
    """`connectivity`: the job, the geometry address and whether every bond
    is listed."""
    job: Job
    where: Address = Address()
    list: bool = False


@dataclass(frozen=True)
class ConnectivityAnswer(Answer):
    """`connectivity`'s answer: the bond changes and their lines."""


def read_connectivity(request: ConnectivityRequest) -> ConnectivityAnswer:  # noqa: C901, PLR0912, PLR0915
    """The bonds a run formed and broke, from the first geometry the
    output printed -- what ORCA started from, not the input file it
    overwrites -- to the geometry asked for. On an IRC or NEB,
    `--point N` compares the TS (image 0) with point N instead."""
    job, flags_where, list_bonds = request.job, request.where, request.list
    if flags_where.point is not None:
        first_point = path_point(job, 0)
        last_point = requested_point(job, flags_where, whole_system=False)
        before_atoms, after_atoms = first_point.atoms, last_point.atoms
        first_name, last_name = first_point.label, last_point.label
        first_error = first_name
    else:
        if not job.state.start_atoms:
            raise UsageError("this output has printed no geometry yet: nothing to compare")
        before_atoms = job.state.start_atoms
        last_point = requested_point(job, flags_where, whole_system=False)
        after_atoms = last_point.atoms
        first_name = "first printed geometry"
        last_name = describe_point(last_point) or "latest"
        first_error = "the first printed geometry"
    if len(before_atoms) != len(after_atoms):
        raise UsageError(
            f"{first_error} has {len(before_atoms)} atoms and {last_name} has {len(after_atoms)}: "
            "ORCA printed different parts of the system, so they cannot be compared")
    formed, broken, n = edit.bond_changes(before_atoms, after_atoms)
    # The bond orders belong to a geometry, not to the comparison: the point
    # asked for when it has a block, else -- only without --point -- the first
    # printed geometry, which is where ORCA often prints its one Mayer block.
    bo_point = last_point
    bo = bondorders.for_point(job, last_point)
    if bo is None and flags_where.point is None:
        start = next((p for p in job.state.points if p.atoms is job.state.start_atoms), None)
        if start is not None:
            bo = bondorders.for_point(job, start)
            if bo is not None:
                bo_point = start
    where = None
    found = []
    if bo is not None:
        where = describe_point(bo_point) or "latest"
        found = bondorders.disagreements(bo_point.atoms, bonds(bo_point.atoms), bo)
    # Every six-ring both geometries still hold whose chair reading moved.
    shape = rings.shape_changes(before_atoms, after_atoms)

    document = {"job": job.label, "from": first_name, "to": last_name, "bonds": n,
                "formed": _changes(formed, before_atoms),
                "broken": _changes(broken, before_atoms),
                "bond_orders": None if bo is None else {
                    "source": bo.source, "point": where,
                    "weak": _orders([row for row in found if row[4] == "weak"], bo_point),
                    "partial": _orders([row for row in found if row[4] == "partial"], bo_point),
                },
                "rings": [{"atoms": list(ring),
                           "before": _chair_reading(was), "after": _chair_reading(now)}
                          for ring, was, now in shape]}
    if list_bonds:
        document["current"] = [
            {"atoms": [i, j], "elements": [after_atoms[i][0], after_atoms[j][0]],
             "distance": round(math.dist(after_atoms[i][1:], after_atoms[j][1:]), 3)}
            for i, j in bonds(after_atoms)]
    lines = []
    if formed or broken:
        lines.append(f"{first_name} -> {last_name}: "
                     f"{len(formed)} bond{'s' if len(formed) != 1 else ''} formed, "
                     f"{len(broken)} broken")
    else:
        lines.append(f"{first_name} -> {last_name}: no bond formed or broken ({n} bonds)")
    for label, items in (("formed", formed), ("broken", broken)):
        for a, b, d0, d1 in items:
            lines.append(f"{label}  {a} {before_atoms[a][0]}-{b} {before_atoms[b][0]}  "
                         f"{d0:.2f} -> {d1:.2f} Å")
    if bo is not None:
        if not found:
            lines.append(f"bond orders ({bo.source}, {where}): the distance rule agrees")
        else:
            count = len(found)
            lines.append(f"bond orders ({bo.source}, {where}): {count} "
                         f"pair{'s' if count != 1 else ''} the distance rule reads otherwise")
            for i, j, d, o, kind in found:
                side = ("bonded by distance, bond order " if kind == "weak"
                        else "not bonded by distance, bond order ")
                value = f"{o:.2f}" if o >= 0.1 else "under 0.1"
                lines.append(f"{kind:<9}{i} {bo_point.atoms[i][0]}-{j} "
                             f"{bo_point.atoms[j][0]} {d:.2f} Å: {side}{value}")
    for ring, was, now in shape:
        lines.append(f"ring {'-'.join(map(str, ring))} "
                     f"({selection.formula(before_atoms, ring)}): "
                     f"heuristic chair reading changed (conformer warning): "
                     f"{_yes_no(was)} -> {_yes_no(now)}")
    if list_bonds:
        lines.append(f"current bonds ({n}):")
        lines += [f"bond  {i} {after_atoms[i][0]}-{j} {after_atoms[j][0]}  "
                  f"{math.dist(after_atoms[i][1:], after_atoms[j][1:]):.3f} Å"
                  for i, j in bonds(after_atoms)]
    lines.append("bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), "
                 "1.0 Å between hydrogens")
    return ConnectivityAnswer(document=document, lines=lines, bad=_bad(job), uncapped=True)


def _chair_reading(is_a_chair: bool) -> str:
    return "heuristic chair reading: yes" if is_a_chair else "heuristic chair reading: no"


def _yes_no(is_a_chair: bool) -> str:
    return "yes" if is_a_chair else "no"


def _changes(items, atoms) -> list[dict]:
    return [{"atoms": [a, b], "elements": [atoms[a][0], atoms[b][0]],
             "before": round(d0, 3), "after": round(d1, 3)}
            for a, b, d0, d1 in items]


def _orders(items, point) -> list[dict]:
    return [{"atoms": [i, j], "elements": [point.atoms[i][0], point.atoms[j][0]],
             "distance": round(d, 3), "order": round(o, 4)}
            for i, j, d, o, kind in items]


# --- changes ----------------------------------------------------------------


@dataclass(frozen=True)
class ChangesRequest:
    """`changes`: the two geometries compared, and the set file to check
    them against."""
    a: str
    b: str
    a_atoms: list
    b_atoms: list
    against: str | None = None


@dataclass(frozen=True)
class ChangesAnswer(Answer):
    """`changes`'s answer: the formed and broken bonds and their lines."""


def read_changes(request: ChangesRequest) -> ChangesAnswer:
    """The bonds between A's and B's geometries, and with `--against` whether
    they are the reaction the set plans."""
    a_atoms, b_atoms = request.a_atoms, request.b_atoms
    _one_system(a_atoms, b_atoms)
    before, after = _bond_pairs(a_atoms), _bond_pairs(b_atoms)
    formed = sorted(after - before)
    broken = sorted(before - after)

    against = None
    if request.against is not None:
        try:
            setdoc = explore_records.read_set(request.against)
        except bondset.SetFileError as exc:
            raise UsageError(str(exc)) from None
        observed = graph.cgr([atom[0] for atom in a_atoms], before, after)
        match = graph.mapping(bondset.planned_graph(setdoc), observed) is not None
        against = {"set": request.against, "match": match}

    document = {"a": request.a, "b": request.b,
                "formed": [list(pair) for pair in formed],
                "broken": [list(pair) for pair in broken],
                "against": against}
    lines = [f"formed  {_listed(a_atoms, formed)}",
             f"broken  {_listed(a_atoms, broken)}"]
    if against is not None:
        lines.append("match: the planned reaction" if against["match"]
                     else "mismatch: another reaction")
    return ChangesAnswer(document=document, lines=lines, uncapped=True)


def _one_system(a_atoms: list, b_atoms: list) -> None:
    """Refuse two geometries that are not one system, naming the first
    difference: a bond change is only defined between the same atoms."""
    if len(a_atoms) != len(b_atoms):
        raise UsageError(f"A has {len(a_atoms)} atoms and B has {len(b_atoms)} atoms: "
                         "the two must be one system")
    for index, (first, second) in enumerate(zip(a_atoms, b_atoms)):
        if first[0] != second[0]:
            raise UsageError(f"atom {index} is {first[0]} in A and {second[0]} in B: "
                             "the two must be one system")


def _bond_pairs(atoms: list) -> set:
    return {tuple(pair) for pair in bonds(atoms)}


def _listed(atoms: list, pairs) -> str:
    """`C3–O14, H7–O2` for one list of bonds, or `none`."""
    if not pairs:
        return "none"
    return ", ".join(f"{atoms[i][0]}{i}–{atoms[j][0]}{j}" for i, j in pairs)


# --- barrier ----------------------------------------------------------------

_ROLES = ("ts", "rc", "pc")
_THERMO_TOL_K = 0.01
# The change in the number of species from an endpoint to the transition
# state: each of RC, TS and PC is one job and one species.
_ONE_SPECIES_DN = 0


@dataclass(frozen=True)
class BarrierRequest:
    """`barrier`: the three single-point jobs, the three frequency jobs when
    the free-energy barrier is asked for, and the temperature to report it
    at."""
    jobs: dict[str, Job]
    freq_jobs: dict[str, Job | None]
    temperature: float | None = None


@dataclass(frozen=True)
class BarrierAnswer(Answer):
    """`barrier`'s answer: the barrier document and its lines."""


def _final_energy(job: Job) -> float:
    """A job's final energy, which `_barrier_refusal` has already refused when
    it is missing."""
    energy = job.state.final_energy
    if energy is None:  # unreachable: the caller refused the job
        raise UsageError(f"{job.label} has no final energy")
    return energy


def _barrier_refusal(job: Job, *, thermochemistry: bool = False) -> str | None:
    """Why `barrier` cannot read a job, or None: it must have terminated
    normally and carry a final energy -- and, when it is a geometry-tier job,
    at least one thermochemistry block."""
    if not job.state.normal_completion:
        return f"{job.label} did not terminate normally ({job.status.value})"
    if job.state.final_energy is None:
        return f"{job.label} has no final energy"
    if thermochemistry and not job.state.thermochemistry.entries:
        return f"{job.label} has no thermochemistry (was it run with Freq?)"
    return None


def _temperatures(job: Job) -> list:
    return [t.temperature for t in job.state.thermochemistry.entries
            if t.temperature is not None]


def _thermo_entry(job: Job, temperature: float):
    for entry in job.state.thermochemistry.entries:
        if entry.temperature is not None and abs(entry.temperature - temperature) <= _THERMO_TOL_K:
            return entry
    return None


def _choose_temperature(requested, freq: dict) -> float:
    """The temperature a free-energy barrier is reported at: `requested` when
    given, else the single temperature all three frequency jobs share. Raises a
    `UsageError` when a job lacks the requested temperature or the jobs share
    none -- or several."""
    if requested is not None:
        for role, job in freq.items():
            if _thermo_entry(job, requested) is None:
                have = ", ".join(f"{t:g}" for t in _temperatures(job)) or "none"
                raise UsageError(f"{role} {job.label} has no thermochemistry at "
                                 f"{requested:g} K (it computed {have})")
        return requested
    # Distinct temperatures per job: a job can print one temperature's
    # thermochemistry twice (a compound or restarted run), which is not
    # "several temperatures" and must not force a choice.
    temps = {role: sorted(set(_temperatures(job))) for role, job in freq.items()}
    listing = "; ".join(f"{role} {job.label} computed "
                        + (", ".join(f"{t:g}" for t in temps[role]) or "none")
                        for role, job in freq.items())
    common = None
    for values in temps.values():
        common = set(values) if common is None else common & set(values)
    common = common or set()
    if not common:
        raise UsageError(f"the frequency jobs share no temperature ({listing})")
    # A job that genuinely computed several, even where they share one, is the
    # person's to choose: chemchi does not guess which is their answer.
    if len(common) > 1 or any(len(values) > 1 for values in temps.values()):
        raise UsageError("the frequency jobs computed several temperatures "
                         f"({listing}): pass --temperature")
    return next(iter(common))


def _delta(entries: dict, attr: str, role: str) -> float:
    """The transition state's `attr` minus `role`'s, in Eh."""
    return getattr(entries["ts"], attr) - getattr(entries[role], attr)


def _free_energy(freq: dict, e_sp: dict, requested_temperature):
    """The free-energy half of a barrier: `(geometry, free_block, temperature)`
    when the three frequency jobs are given, `(None, None, None)` when none is.
    Raises a `UsageError` when the jobs cannot be used or do not agree."""
    given = [role for role in _ROLES if freq[role] is not None]
    if not given:
        return None, None, None
    if len(given) != len(_ROLES):
        raise UsageError("give all three of --ts-freq, --rc-freq and --pc-freq for the "
                         "free-energy barrier, or none of them")
    for role, job in freq.items():
        reason = _barrier_refusal(job, thermochemistry=True)
        if reason is not None:
            raise UsageError(f"{role} freq: {reason}")
    temperature = _choose_temperature(requested_temperature, freq)
    entries = {}
    for role in _ROLES:
        entry = _thermo_entry(freq[role], temperature)
        if None in (entry.zpe, entry.enthalpy, entry.entropy_term, entry.free_energy):
            raise UsageError(f"{role} {freq[role].label} has an incomplete "
                             f"thermochemistry block at {temperature:g} K")
        entries[role] = entry
    geometry = {role: {"label": freq[role].label, "energy_eh": freq[role].state.final_energy,
                       "zpe_eh": entries[role].zpe, "enthalpy_eh": entries[role].enthalpy,
                       "entropy_term_eh": entries[role].entropy_term,
                       "free_energy_eh": entries[role].free_energy}
                for role in _ROLES}
    imaginary = freq["ts"].state.imaginary_freqs
    if not imaginary:
        raise UsageError(f"ts freq {freq['ts'].label} has no imaginary frequency "
                         "(a transition state has exactly one)")
    if len(imaginary) != 1:
        raise UsageError(f"ts freq {freq['ts'].label} has {len(imaginary)} imaginary "
                         f"frequencies ({', '.join(f'{f:g}' for f in imaginary)} cm-1): "
                         "a transition state has exactly one")
    nu = imaginary[0]
    kappa = barriermath.wigner_kappa(nu, temperature)
    composite = {role: barriermath.composite_free_energy_eh(
                    entries[role].free_energy, freq[role].state.final_energy, e_sp[role])
                 for role in _ROLES}
    # The 1 atm -> 1 M change of a free-energy difference is dn * RT ln(RT/p),
    # dn the change in the number of species. RC, TS and PC are each one job,
    # one species, so dn = 0 both ways and the term cancels.
    std = _ONE_SPECIES_DN * barriermath.standard_state_kj_mol(temperature)
    forward_g = (composite["ts"] - composite["rc"]) * EH_TO_KJ_PER_MOL + std
    reverse_g = (composite["ts"] - composite["pc"]) * EH_TO_KJ_PER_MOL + std
    # dH and T*dS are the geometry tier's own: the level change the composite
    # free energy adds is electronic, with no thermal part. The TST rates use
    # the displayed G, so the number the person reads is the barrier behind
    # the rate; the Wigner-corrected rate is the classical one times kappa.
    forward_rate = barriermath.tst_rate_s(forward_g, temperature)
    reverse_rate = barriermath.tst_rate_s(reverse_g, temperature)
    free_block = {
        "standard_state_kj_mol": std,
        "forward_g_kj_mol": forward_g,
        "reverse_g_kj_mol": reverse_g,
        "forward_h_kj_mol": _delta(entries, "enthalpy", "rc") * EH_TO_KJ_PER_MOL,
        "reverse_h_kj_mol": _delta(entries, "enthalpy", "pc") * EH_TO_KJ_PER_MOL,
        "forward_t_s_kj_mol": _delta(entries, "entropy_term", "rc") * EH_TO_KJ_PER_MOL,
        "reverse_t_s_kj_mol": _delta(entries, "entropy_term", "pc") * EH_TO_KJ_PER_MOL,
        "imaginary_frequency_cm1": nu,
        "wigner_kappa": kappa,
        "forward_rate_s": forward_rate,
        "reverse_rate_s": reverse_rate,
        "forward_rate_wigner_s": kappa * forward_rate,
        "reverse_rate_wigner_s": kappa * reverse_rate,
    }
    return geometry, free_block, temperature


def read_barrier(request: BarrierRequest) -> BarrierAnswer:
    """The reaction's barrier between a transition state and its two endpoint
    complexes, from finished jobs: the electronic barrier forward as
    `E(TS)-E(RC)` and reverse as `E(TS)-E(PC)` from the three single-point
    jobs, and -- when the three geometry-tier frequency jobs are given -- the
    free-energy barrier with `dH` and `T*dS` shown separately, the 1 atm->1 M
    term (zero: each endpoint is one species), the Wigner tunnelling
    coefficient from the transition state's imaginary frequency, and both TST
    rate constants (uncorrected and Wigner-corrected). A job that did not
    terminate normally, has no final energy (or, for a frequency job, no
    thermochemistry), or is a transition state without exactly one imaginary
    frequency, is refused with the reason rather than quoted; nothing is
    computed from a partial output."""
    requested_temperature = request.temperature
    jobs = request.jobs
    for role in _ROLES:
        reason = _barrier_refusal(jobs[role])
        if reason is not None:
            raise UsageError(f"{role}: {reason}")
    e_sp = {role: _final_energy(job) for role, job in jobs.items()}
    forward_eh = e_sp["ts"] - e_sp["rc"]
    reverse_eh = e_sp["ts"] - e_sp["pc"]

    geometry, free_block, temperature = _free_energy(request.freq_jobs, e_sp,
                                                     requested_temperature)

    document: dict = {
        "single_points": {role: {"label": job.label, "energy_eh": e_sp[role]}
                          for role, job in jobs.items()},
        "barrier": {
            "forward_eh": forward_eh,
            "forward_kj_mol": forward_eh * EH_TO_KJ_PER_MOL,
            "reverse_eh": reverse_eh,
            "reverse_kj_mol": reverse_eh * EH_TO_KJ_PER_MOL,
        },
    }
    if geometry is not None:
        document["geometry"] = geometry
        document["barrier"]["temperature_k"] = temperature
        document["barrier"].update(free_block)

    lines = [f"forward  E(TS)-E(RC)  {forward_eh * EH_TO_KJ_PER_MOL:+.2f} kJ/mol",
             f"reverse  E(TS)-E(PC)  {reverse_eh * EH_TO_KJ_PER_MOL:+.2f} kJ/mol"]
    if geometry is not None:
        lines.append(f"forward  G(TS)-G(RC)  {free_block['forward_g_kj_mol']:+.2f} kJ/mol")
        lines.append(f"reverse  G(TS)-G(PC)  {free_block['reverse_g_kj_mol']:+.2f} kJ/mol")
        lines.append(f"forward  H(TS)-H(RC)  {free_block['forward_h_kj_mol']:+.2f} kJ/mol"
                     f"   T*dS {free_block['forward_t_s_kj_mol']:+.2f} kJ/mol")
        lines.append(f"reverse  H(TS)-H(PC)  {free_block['reverse_h_kj_mol']:+.2f} kJ/mol"
                     f"   T*dS {free_block['reverse_t_s_kj_mol']:+.2f} kJ/mol")
        lines.append(f"at {temperature:g} K; standard state 1 atm -> 1 M"
                     f"  {free_block['standard_state_kj_mol']:+.2f} kJ/mol"
                     " (RC, TS and PC are each one species, so the term cancels)")
        lines.append(f"ts imaginary frequency  {free_block['imaginary_frequency_cm1']:.2f} cm-1"
                     f";  Wigner kappa {free_block['wigner_kappa']:.4f}")
        lines.append(f"forward  k(TST)  {free_block['forward_rate_s']:.3e} /s"
                     f"   k(Wigner)  {free_block['forward_rate_wigner_s']:.3e} /s")
        lines.append(f"reverse  k(TST)  {free_block['reverse_rate_s']:.3e} /s"
                     f"   k(Wigner)  {free_block['reverse_rate_wigner_s']:.3e} /s")
    for role in _ROLES:
        lines.append(f"{role}  {e_sp[role]:.6f} Eh  {jobs[role].label}")
    return BarrierAnswer(document=document, lines=lines)


# --- reactivity -------------------------------------------------------------

# The one limit on the xtb calculation, as a module constant so a test can
# lower it in-process and reach the timeout it promises.
FUKUI_TIMEOUT_S = 30.0

# The rows of xtb's Fukui block: the 1-based atom index joined to its element,
# then f(+), f(-) and f(0). The header row and the closing dashed line do not
# match.
_FUKUI_ROW_RE = re.compile(
    r"^\s*(\d+)\s*([A-Za-z]{1,2})\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s*$")

# A `new: smiles …` Provenance line, which `new --smiles` writes and a draft
# copies. SMILES carry no spaces.
_NEW_SMILES_RE = re.compile(rf"^#\s*{legacy.ANY_NAME} new:\s*smiles\s+(\S+)",
                            re.IGNORECASE)

# A CREST job's first line, or a draft's newest, naming the job it was
# derived from: the label ends at the ` · ` that starts the point's description.
_PARENT_RE = re.compile(
    rf"^#\s*{legacy.ANY_NAME} (?:crest job|draft):\s*(.+?)\s*(?:·|$)", re.IGNORECASE)

# Any `new:` Provenance line, from a file or a SMILES: the start of a lineage.
_NEW_RE = re.compile(rf"^#\s*{legacy.ANY_NAME} new:", re.IGNORECASE)

# A job is loaded by its exact label when a Provenance line names it; the
# request carries that loader, so the core never reads the process's folder.
LoadJob = Callable[[str, tuple[str, ...]], Job]


@dataclass(frozen=True)
class ReactivityRequest:
    """The chain's reactivity read: the job, its geometry address, the folder
    and environment an xtb is resolved in, and the loader a Provenance lineage
    is followed with."""
    job: Job
    root: Path
    environment: dict[str, str]
    load: LoadJob | None = None
    where: Address = Address()
    point: Any = None
    fukui: bool = False
    pairs: bool = False
    xtb: str | None = None


@dataclass(frozen=True)
class ReactivityAnswer(Answer):
    """The reactivity read's answer: its document and lines."""


def _provenance_lines(job) -> list[str]:
    """The leading `#` lines of the text `job` keeps its provenance in: a
    draft's copy of its ancestors' lines, or a CREST job's `job.toml`, whose
    first line names the job it was derived from."""
    path = job.inp_path if job.state.program == Program.ORCA else job.file
    if path is None:
        return []
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return []
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("#"):
            break
        lines.append(stripped)
    return lines


def provenance_smiles(job: Job, load: LoadJob, warnings: list) -> str | None:
    """The SMILES on the job's or an ancestor's leading `new: smiles …`
    Provenance line, or None. A draft copies its ancestors' lines, so a header
    holding any `new:` line holds its whole lineage. A header without one
    names its parent on its newest `crest job:` or `draft:` line -- a CREST
    job, an ORCA job derived from a CREST job, a `--like` draft -- and that
    parent is followed, by its exact label. When a named parent cannot be
    read, a warning says why the bonds come from the geometry."""
    seen: set[str] = set()
    while True:
        lines = _provenance_lines(job)
        for line in lines:
            match = _NEW_SMILES_RE.match(line)
            if match is not None:
                return match.group(1)
        if any(_NEW_RE.match(line) for line in lines):
            return None
        parents = (_PARENT_RE.match(line) for line in lines)
        parent = next((match.group(1) for match in parents if match is not None), None)
        if parent is None:
            return None
        if parent in seen:
            warnings.append(f"the job's lineage names {parent} again: "
                            "the bonds come from the geometry")
            return None
        seen.add(parent)
        try:
            loaded = load(parent, (job.label,))
            # The label a writer recorded is exact; `resolve`'s substring match
            # would take a sibling whose label merely contains it.
            why = f"the job found is {loaded.label}, not {parent}"
        except ResolveError as exc:
            loaded, why = None, str(exc)
        if loaded is None or loaded.label != parent:
            warnings.append(f"the job was derived from {parent}, whose Provenance "
                            f"line cannot be read ({why}): the bonds come from the "
                            "geometry")
            return None
        job = loaded


def _fukui_values(root: Path, environment: dict[str, str], xtb: str | None,  # noqa: PLR0913
                  atoms: list, charge: int | None, mult: int | None,
                  warnings: list) -> dict | None:
    """The GFN2 condensed Fukui indices, or None with a warning saying why.
    xtb runs on the geometry in a temporary folder, gas phase, and stops after
    FUKUI_TIMEOUT_S."""
    if charge is None or mult is None:
        warnings.append("the job's charge and multiplicity are not known: no Fukui indices")
        return None
    env_path, env = root_environment(root, dict(environment))
    try:
        binary = runner.find_program("xtb", explicit=xtb, env=env,
                                     env_file=env_path)
    except (runner.RunError, OSError) as exc:
        warnings.append(f"xtb is not available ({exc}): no Fukui indices")
        return None
    with tempfile.TemporaryDirectory(prefix="chemchi_fukui_") as scratch:
        geometry = Path(scratch) / "geometry.xyz"
        geometry.write_text(draft.xyz_text(atoms, "chemchi describe"))
        command = [str(binary), geometry.name, "--gfn", "2", "--vfukui",
                   "--chrg", str(charge), "--uhf", str(mult - 1)]
        try:
            done = subprocess.run(command, cwd=scratch, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True,
                                  timeout=FUKUI_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            warnings.append(f"xtb did not finish within {FUKUI_TIMEOUT_S:g} s: "
                            "no Fukui indices")
            return None
        except OSError as exc:
            warnings.append(f"xtb could not be started ({exc}): no Fukui indices")
            return None
    if done.returncode != 0:
        warnings.append(f"xtb exited with status {done.returncode}: no Fukui indices")
        return None
    parsed = parse_fukui(done.stdout)
    if parsed is None:
        warnings.append("xtb printed no Fukui block: no Fukui indices")
        return None
    f_plus, f_minus, f_zero = parsed
    if len(f_plus) != len(atoms):
        warnings.append(f"xtb printed {len(f_plus)} Fukui values for {len(atoms)} atoms: "
                        "no Fukui indices")
        return None
    return {"method": "GFN2", "f_plus": f_plus, "f_minus": f_minus, "f_zero": f_zero}


def parse_fukui(text: str) -> tuple[tuple, tuple, tuple] | None:
    """xtb's Fukui block as three lists in atom order, or None when there is
    no block. The block starts at `Fukui functions:` and ends at its dashed
    line; the rows are 1-based, so index N is list position N-1."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines)
                  if line.strip().startswith("Fukui functions:")), None)
    if start is None:
        return None
    rows: dict[int, tuple] = {}
    for line in lines[start + 1:]:
        stripped = line.strip()
        if stripped and set(stripped) <= {"-"}:
            break
        match = _FUKUI_ROW_RE.match(line)
        if match is not None:
            rows[int(match.group(1)) - 1] = tuple(float(match.group(i))
                                                  for i in (3, 4, 5))
    if not rows:
        return None
    count = max(rows) + 1
    if set(rows) != set(range(count)):
        return None
    return (tuple(rows[i][0] for i in range(count)),
            tuple(rows[i][1] for i in range(count)),
            tuple(rows[i][2] for i in range(count)))


def _index_label(role: str) -> str:
    from ..build.reactivity import ROLE_INDEX

    return {"f_minus": "f(-)", "f_plus": "f(+)", "f_zero": "f(0)"}[ROLE_INDEX[role]]


def _flexibility_line(flex: dict) -> str:
    rotatable = flex["rotatable_bonds"]
    bonds_text = f"{rotatable} rotatable bond{'s' if rotatable != 1 else ''}"
    rings_ = flex["flexible_rings"]
    if not rings_:
        ring_text = "no flexible ring"
    else:
        sizes = ", ".join(str(len(ring)) for ring in rings_)
        ring_text = f"{len(rings_)} flexible ring{'s' if len(rings_) != 1 else ''} ({sizes})"
    return f"rigid: {'yes' if flex['rigid'] else 'no'} · {bonds_text} · {ring_text}"


def _provenance_line(bonds_from: str | None, fukui: dict | None) -> str:
    """The one line saying which method, phase and geometry the indices
    belong to, and where the bonds came from. No indices, or a calculation
    that failed, says they were not computed."""
    method = ("GFN2 gas phase, this geometry" if fukui is not None
              else "not computed")
    return f"fukui: {method} · bonds: {bonds_from or 'none'}"


def _site_line(site: dict, ref_of: dict, elements: dict) -> str:
    atoms = _atoms_text(site["atoms"], ref_of, elements)
    roles = ", ".join(f"{role} ({environment})" for role, environment
                      in zip(site["roles"], site["environments"]))
    group = site["group"] if site["group"] is not None else "none"
    if site["fukui"] is None:
        index = "null"
    else:
        index = f"{_index_label(site['fukui']['role'])} {site['fukui']['index']:.3f}"
    on = "null" if site["on"] is None else str(site["on"])
    region = _atoms_text(site["region_atoms"], ref_of, elements)
    return (f"  site {site['name']}  atoms {atoms}  roles {roles}  "
            f"group {group}  charge {site['charge']}  on {on}  "
            f"region_atoms {region}  fukui {index}")


def _reactivity_lines(document: dict, ref_of: dict | None = None,
                      elements: dict | None = None) -> list[str]:
    """The reactivity section: the sites, the heavy atoms with no role, the
    flexibility, the Fukui provenance and the candidate pairs. With a
    reference, every atom named also shows its reference number."""
    ref_of = ref_of or {}
    elements = elements or {}
    why = document.get("why") or {}
    bonds_from = (document.get("bonds_from")
                  or (document.get("perception") or {}).get("bond_orders"))
    lines = []
    sites = document["sites"]
    if sites is None:
        lines.append("reacting sites")
        lines.append(f"  {_shown(None, why, 'sites')}")
    elif not sites:
        lines.append("no candidate reacting atoms")
    else:
        lines.append(f"reacting sites ({len(sites)})")
        for site in sites:
            lines.append(_site_line(site, ref_of, elements))
            for flag in site["flags"]:
                lines.append(f"    flag: {flag['name']} ({flag['reason']})")
    no_role = document.get("no_role")
    if no_role is None:
        lines.append(f"no role  {_shown(None, why, 'no_role')}")
    else:
        count = len(no_role)
        atoms = _atoms_text(no_role, ref_of, elements) if no_role else "none"
        lines.append(f"no role  {count} heavy atom{'s' if count != 1 else ''}: {atoms}")
    flex = document.get("flexibility")
    lines.append(f"flexibility  {_flexibility_line(flex) if flex is not None else 'null'}")
    lines.append(_provenance_line(bonds_from, document.get("fukui")))
    pairs = document.get("pairs") or []
    three = document.get("three_membered") or []
    if pairs or three:
        lines += _pair_lines(pairs, three, ref_of, elements)
    return lines


def _pair_atom(atom: list, ref_of: dict, elements: dict) -> str:
    """One end of a pair: its element and index, with its reference number
    when a map is given (a pair keeps the element beside the index, which a
    site's atom list does not)."""
    if not ref_of:
        return f"{atom[0]} {atom[1]}"
    return _atom_label(atom[0], ref_of, elements)


def _pair_text(entry: dict, ref_of: dict, elements: dict) -> str:
    ring = (f"{entry['ring_size']}-membered" if entry["ring_size"] is not None
            else "no ring")
    first = _pair_atom(entry["first"], ref_of, elements)
    second = _pair_atom(entry["second"], ref_of, elements)
    line = (f"    {first} -> {second}  "
            f"{entry['distance_a']:.2f} A  {ring}")
    if entry["kind"] is not None:
        line += f"  {entry['kind']}"
    return line


def _pair_lines(pairs: list[dict], three: list[dict], ref_of: dict,
                elements: dict) -> list[str]:
    """The opt-in pair block: the ranked pairs by group, then the 3-membered
    block unranked, each pair with its distance and the ring it would close."""
    lines = [f"forming pairs within {PAIR_CUTOFF_A:g} Å"]
    for group in ("nucleophile -> electrophile", "H donor -> H acceptor"):
        members = [entry for entry in pairs if entry["group"] == group]
        if not members:
            continue
        lines.append(f"  {group}")
        lines += [_pair_text(entry, ref_of, elements) for entry in members]
    if three:
        lines.append("  3-membered closures (not ranked by distance)")
        lines += [_pair_text(entry, ref_of, elements) for entry in three]
    if len(lines) == 1:
        lines.append("  none")
    return lines


def read_reactivity(request: ReactivityRequest) -> ReactivityAnswer:
    """The chain's reactivity read: the flexibility, sites, per-atom rows and
    optionally the candidate pairs, at the charge the job's input states. No
    engine runs."""
    from .describe import ChargeFlags, resolve_charge

    job = request.job
    point = requested_point(job, request.where)
    atoms = point.atoms
    warnings: list[str] = []
    charge, mult, charge_source, mult_source = resolve_charge(
        job, atoms, ChargeFlags(), warnings)
    smiles_text = (provenance_smiles(job, request.load, warnings)
                   if request.load is not None else None)
    fukui = (_fukui_values(request.root, request.environment, request.xtb,
                           atoms, charge, mult, warnings)
             if request.fukui else None)

    from ..build import structure as chemistry

    facts = chemistry.reactivity(atoms, charge, smiles_text, warnings,
                                 fukui=fukui, pairs=request.pairs)
    fields = facts.document
    if fukui is None:
        facts.why["fukui"] = ("not requested" if not request.fukui
                              else "xtb did not give the indices")
    bonds_from = fields["perception"]["bond_orders"]
    document = {
        "job": job.label,
        "point": describe_point(point) or None,
        "atom_count": len(atoms),
        "charge": charge,
        "mult": mult,
        "charge_source": charge_source,
        "mult_source": mult_source,
        "bonds_from": bonds_from,
        "sites": fields["sites"],
        "role_atoms": fields["role_atoms"],
        "no_role": fields["no_role"],
        "site_counts": fields["site_counts"],
        "flexibility": fields["flexibility"],
        "fukui": fields["fukui"],
        "pairs": fields["pairs"],
        "three_membered": fields["three_membered"],
        "why": facts.why,
        "warnings": warnings,
    }
    return ReactivityAnswer(document=document,
                            lines=_reactivity_lines(document),
                            uncapped=True)


# --- describe ---------------------------------------------------------------


@dataclass(frozen=True)
class DescribeRequest:
    """`describe`: one structure's atoms, the job they came from (or None for
    a structure file), the geometry point they are, the flags that override
    its charge and multiplicity, and the loader a provenance lineage is read
    with."""
    target: str
    atoms: list
    job: Job | None = None
    where: Address = Address()
    point: Any = None
    product: bool = False
    charge: int | None = None
    mult: int | None = None
    load: LoadJob | None = None
    smarts: tuple[str, ...] = ()
    root: Path | None = None
    environment: dict = field(default_factory=dict)
    fukui: bool = False
    pairs: bool = False
    xtb: str | None = None
    ensemble: list | None = None
    ensemble_file: str | None = None
    ref: str | None = None
    ref_atoms: list = field(default_factory=list)
    ref_job: Job | None = None
    ref_where: Address = Address()
    ref_point: Any = None
    ref_product: bool = False
    ref_charge: int | None = None
    ref_mult: int | None = None


@dataclass(frozen=True)
class DescribeAnswer(Answer):
    """`describe`'s answer: the structure document and its text lines."""


def crest_input_geometry(job: Job) -> FileGeometry:
    """The geometry a CREST job was given: the input it describes when no
    point is named, never a sorted product."""
    from .geometry import read_xyz

    names = []
    if job.input is not None and job.input.coords_file:
        names.append(job.input.coords_file)
    names.append("job.xyz")
    for name in names:
        atoms = read_xyz(job.state.path / name)
        if atoms:
            return FileGeometry(atoms, f"input geometry, {name}")
    raise UsageError(f"{job.label}: no input geometry to describe")


def crest_ensemble(job: Job) -> tuple[list, str] | None:
    """A CREST job's ensemble frames and the file its runtype writes, or None
    for a job that is not CREST. An empty list means no finished ensemble is
    there yet; the caller then describes the input geometry."""
    if job.state.program != Program.CREST or job.input is None:
        return None
    name = paths.ensemble_name(job)
    view = paths.reaction_path(job)
    if view is None or view.kind != "ensemble" or not view.points:
        return [], name
    return [(point.label, point.atoms) for point in view.points], name


def _same_geometry(one: list, other: list, tolerance: float = 1e-4) -> bool:
    """Whether two atom lists are the same structure in the same order: the
    same elements and every coordinate within `tolerance` angstrom."""
    if len(one) != len(other):
        return False
    for first, second in zip(one, other):
        if first[0] != second[0]:
            return False
        if any(abs(first[i] - second[i]) > tolerance for i in (1, 2, 3)):
            return False
    return True


def _heavy_map(order: list[int | None], forward: bool) -> dict[int, int]:
    """An atom-order map as target -> reference for heavy atoms. `forward`
    maps the input side (target) to the output (reference); the other
    direction is its inverse."""
    found = {}
    for input_atom, output_atom in enumerate(order):
        if output_atom is None:
            continue
        if forward:
            found[input_atom] = output_atom
        else:
            found[output_atom] = input_atom
    return found


def _crest_mapping(request: DescribeRequest, target_atoms: list,
                   ref_atoms: list, warnings: list) -> dict[int, int] | None:
    """CREST's atom order when one side is a CREST product point and the other
    is that job's input; None when the pair is not that case or the file does
    not fit."""
    job = request.job
    if job is not None and job.state.program == Program.CREST and request.product:
        try:
            supplied = crest_input_geometry(job).atoms
        except UsageError:
            return None
        if _same_geometry(supplied, ref_atoms) or (
                request.ref_job is job and not request.ref_product):
            order = _read_atom_order(job, supplied, target_atoms, warnings)
            return None if order is None else _heavy_map(order, forward=False)
    job = request.ref_job
    if job is not None and job.state.program == Program.CREST and request.ref_product:
        try:
            supplied = crest_input_geometry(job).atoms
        except UsageError:
            return None
        if _same_geometry(supplied, target_atoms) or (
                request.job is job and not request.product):
            order = _read_atom_order(job, supplied, ref_atoms, warnings)
            return None if order is None else _heavy_map(order, forward=True)
    return None


def _read_atom_order(job: Job, input_atoms: list, output_atoms: list,
                     warnings: list) -> list[int | None] | None:
    """CREST's `original.atomorder`, with a warning naming the file when it is
    missing or does not fit either structure."""
    path = job.state.path / "original.atomorder"
    try:
        return atomorder.read(path, len(input_atoms), len(output_atoms))
    except FileNotFoundError:
        warnings.append(f"{path}: no CREST atom order: the map is the graph match")
    except atomorder.AtomOrderError as exc:
        warnings.append(f"{exc}: the map is the graph match")
    except OSError as exc:
        warnings.append(f"{path}: the CREST atom order cannot be read ({exc}): "
                        "the map is the graph match")
    return None


def _mapping_document(result, target_atoms: list, ref_atoms: list) -> dict:
    return {"method": result.method,
            "map": [[target, reference]
                    for target, reference in sorted(result.mapping.items())],
            "unmapped_target": result.target_unmapped,
            "unmapped_ref": result.ref_unmapped,
            "ambiguous": result.ambiguous,
            "timed_out": result.timed_out}


def _map(request: DescribeRequest, target_atoms: list, ref_atoms: list,
         warnings: list) -> Any:
    """The mapping result for the two structures: identity for one job's or one
    CREST ensemble's frames, CREST's atom order for a product against its
    input, then the graph match and the MCS fallback."""
    from ..build.mapping import map_structures

    same_job = (request.job is not None and request.ref_job is not None
                and request.job.state.path == request.ref_job.state.path)
    crest_split = False
    if same_job:
        assert request.job is not None and request.ref_job is not None
        crest_split = ((request.job.state.program == Program.CREST
                        or request.ref_job.state.program == Program.CREST)
                       and request.product != request.ref_product)
    if same_job and not crest_split:
        return map_structures(target_atoms, ref_atoms, identity=True)
    crest = _crest_mapping(request, target_atoms, ref_atoms, warnings)
    if crest is not None:
        return map_structures(target_atoms, ref_atoms, crest_order=crest)
    return map_structures(target_atoms, ref_atoms)


def _atom_label(index: int, ref_of: dict, elements: dict) -> str:
    element = elements.get(index, "")
    if index in ref_of:
        reference = ref_of[index]
        return f"{element}{index} (ref {element}{reference})"
    return f"{element}{index} (ref -)"


def _atoms_text(indices, ref_of: dict, elements: dict | None = None) -> str:
    if not ref_of:
        return " ".join(str(index) for index in indices)
    elements = elements or {}
    return " ".join(_atom_label(index, ref_of, elements) for index in indices)


def _reference_document(request: DescribeRequest, fields: dict,
                        resolved: tuple[int, int, str, str], warnings: list[str]) -> dict:
    charge, mult, charge_source, mult_source = resolved
    return {"target": request.ref,
            "point": point_doc(request.ref_point) if request.ref_point is not None else None,
            "formula": fields["formula"], "charge": charge, "mult": mult,
            "charge_source": charge_source, "mult_source": mult_source,
            "smiles": fields["smiles"], "inchikey": fields["inchikey"],
            "inchikey_fixed_h": fields["inchikey_fixed_h"], "warnings": warnings}


def _signed_charge(charge: int) -> str:
    return str(charge) if charge == 0 else f"{charge:+d}"


def _ring_sizes_text(sizes: list[int]) -> str:
    return f" ({', '.join(str(size) for size in sizes)})" if sizes else ""


def _shown(value, why: dict, name: str) -> str:
    if value is not None:
        return str(value)
    return f"null ({why.get(name, 'not computed')})"


def _primitive_line(name: str, entry: dict, ref_of: dict, elements: dict) -> str:
    if "bonds" in entry:
        listed = ", ".join(
            f"{_atoms_text([first], ref_of, elements)}-{_atoms_text([second], ref_of, elements)}"
            for first, second in entry["bonds"])
    elif name == "formal_charges":
        listed = " ".join(f"{index}:{charge:+d}" for index, charge in entry["atoms"])
    else:
        listed = " ".join(str(index) for index in entry["atoms"])
    return f"  {name}  {entry['count']}" + (f": {listed}" if listed else "")


def _fragment_lines(document: dict, ref_of: dict, elements: dict) -> list[str]:
    lines = ["fragments"]
    if document["fragments"]:
        for number, fragment in enumerate(document["fragments"]):
            lines.append(f"  {number}: {fragment['formula']}  "
                         f"atoms {_atoms_text(fragment['atoms'], ref_of, elements)}")
    else:
        lines.append("  none")
    return lines


def _ring_lines(document: dict, ref_of: dict, elements: dict) -> list[str]:
    lines = ["rings"]
    if document["rings"]:
        for ring in document["rings"]:
            lines.append(f"  {len(ring)}-membered  {_atoms_text(ring, ref_of, elements)}")
    else:
        lines.append("  none")
    return lines


def _stereo_lines(document: dict, ref_of: dict, elements: dict) -> list[str]:
    lines = ["stereocentres"]
    centres = document["stereocentres"]
    if centres is None:
        lines.append(f"  {_shown(None, document['why'], 'stereocentres')}")
    elif not centres:
        lines.append("  none")
    else:
        for centre in centres:
            label = centre["cip"] if centre["cip"] is not None else "no confident label"
            lines.append(f"  {_atoms_text([centre['atom']], ref_of, elements)}  {label}")
    return lines


def _group_lines(document: dict, ref_of: dict, elements: dict) -> list[str]:
    lines = ["groups (catalogue schema 1; not exhaustive)"]
    if document["groups"] is None:
        lines.append(f"  {_shown(None, document['why'], 'groups')}")
    elif not document["groups"]:
        lines.append("  none: no catalogue group matched; the catalogue is not exhaustive")
    else:
        for group in document["groups"]:
            lines.append(f"  {group['name']}  {group['smarts']}  "
                         f"atoms {_atoms_text(group['atoms'], ref_of, elements)}")
    return lines


def _pattern_lines(document: dict, ref_of: dict, elements: dict) -> list[str]:
    lines = ["your patterns"]
    if not document["your_patterns"]:
        lines.append("  none")
        return lines
    for entry in document["your_patterns"]:
        lines.append(f"  {entry['smarts']}")
        if not entry["matches"]:
            lines.append("    no match")
        for match in entry["matches"]:
            lines.append("    atoms " + _atoms_text(match, ref_of, elements))
    return lines


def _reference_lines(document: dict) -> list[str]:
    reference = document["reference"]
    if reference is None:
        return []
    lines = [f"reference  {reference['formula']}  "
             f"charge {_signed_charge(reference['charge'])} "
             f"({reference['charge_source']})  mult {reference['mult']} "
             f"({reference['mult_source']})"]
    lines.append(f"  smiles      {_shown(reference['smiles'], {}, 'smiles')}")
    lines.append(f"  inchikey    {_shown(reference['inchikey'], {}, 'inchikey')}")
    lines.append(f"  inchikey (fixed-H)  "
                 f"{_shown(reference['inchikey_fixed_h'], {}, 'inchikey_fixed_h')}")
    lines += [f"  warning: {warning}" for warning in reference["warnings"]]
    return lines


def _mapping_lines(document: dict) -> list[str]:
    mapping = document["mapping"]
    if mapping is None:
        return []
    line = (f"mapping  {mapping['method']}; {len(mapping['map'])} heavy atoms mapped")
    if mapping["ambiguous"]:
        line += "; a symmetry tie settled by RMSD (ambiguous)"
    if mapping["timed_out"]:
        line += "; the MCS search timed out and the best partial map is used"
    lines = [line]
    if mapping["unmapped_target"]:
        lines.append("  unmapped target atoms  "
                     + " ".join(str(index) for index in mapping["unmapped_target"]))
    if mapping["unmapped_ref"]:
        lines.append("  unmapped reference atoms  "
                     + " ".join(str(index) for index in mapping["unmapped_ref"]))
    return lines


def _pairs_text(pairs) -> str:
    return "none" if not pairs else ", ".join(f"{i}-{j}" for i, j in pairs)


def _bond_diff_lines(bonds: dict) -> list[str]:
    lines = ["  bonds formed  " + _pairs_text(bonds["formed"]),
             "  bonds broken  " + _pairs_text(bonds["broken"])]
    if bonds["changed"] is None:
        lines.append(f"  bonds changed  null ({bonds['why'].get('changed', 'not computed')})")
    elif not bonds["changed"]:
        lines.append("  bonds changed  none")
    else:
        for entry in bonds["changed"]:
            lines.append(f"  bond changed  {entry['atoms'][0]}-{entry['atoms'][1]}  "
                         f"{entry['from']} -> {entry['to']}")
    for entry in bonds["unmapped"]:
        lines.append(f"  bond {entry['atoms'][0]}-{entry['atoms'][1]} on the "
                     f"{entry['side']} {entry['reason']}")
    return lines


def _hydrogen_diff_lines(hydrogens: dict) -> list[str]:
    lines = []
    for entry in hydrogens["per_heavy"]:
        ambiguous = " (ambiguous: a bridging proton)" if entry["ambiguous"] else ""
        lines.append(f"  H  {entry['atom']} {entry['delta']:+d} H{ambiguous}")
    for entry in hydrogens["bridging"]:
        between = " ".join(str(index) for index in entry["between"])
        lines.append(f"  H shared between {between}: not given to one side")
    return lines


def _ring_diff_lines(rings: dict) -> list[str]:
    lines = []
    for label, ring_list in (("ring formed", rings["formed"]),
                             ("ring opened", rings["opened"]),
                             ("ring retained", rings["retained"])):
        for ring in ring_list:
            lines.append(f"  {label}  {len(ring)}-membered  "
                         + " ".join(str(index) for index in ring))
    if not any((rings["formed"], rings["opened"], rings["retained"])):
        lines.append("  rings  none changed")
    return lines


def _verdict_lines(document: dict) -> list[str]:
    if document.get("reference") is None:
        return []
    verdict = document["verdict"]
    if verdict is None:
        return [f"verdict  null ({document['why'].get('verdict', 'not decided')})"]
    return [f"verdict  {verdict['name']}  ({verdict['reason']})"]


def _diff_lines(document: dict) -> list[str]:
    found = document["diff"]
    if found is None:
        return []
    return (["diff (reference numbering)"]
            + _bond_diff_lines(found["bonds"])
            + _hydrogen_diff_lines(found["hydrogens"])
            + _ring_diff_lines(found["rings"]))

def _describe_lines(document: dict) -> list[str]:
    """The short text report: the headline first, then each section in the
    document's order, with the warnings last."""
    headline = document["headline"]
    ref_of = ({atom["index"]: atom["ref"] for atom in document["atoms"]
               if atom.get("ref") is not None}
              if document["reference"] is not None else {})
    elements = {atom["index"]: atom["element"] for atom in document["atoms"]}
    site_counts = headline.get("sites") or {}
    role_text = ", ".join(f"{role} {count}" for role, count in site_counts.items()
                          if count)
    no_role = headline.get("no_role")
    lines = [f"{headline['formula']}  charge {_signed_charge(document['charge'])} "
             f"({document['charge_source']})  fragments {headline['fragments']}  "
             f"rings {headline['rings']}{_ring_sizes_text(headline['ring_sizes'])}"
             + (f"  sites {len(document['sites'] or [])} ({role_text})" if role_text else "")
             + ("" if no_role is None else
                f"  no role {no_role} heavy atom{'s' if no_role != 1 else ''}")]
    lines += _reference_lines(document)
    lines += _fragment_lines(document, ref_of, elements)
    lines += _ring_lines(document, ref_of, elements)
    why = document["why"]
    lines.append(f"smiles      {_shown(document['smiles'], why, 'smiles')}")
    lines.append(f"smiles (H)  {_shown(document['smiles_explicit_h'], why, 'smiles_explicit_h')}")
    lines.append(f"inchikey    {_shown(document['inchikey'], why, 'inchikey')}")
    lines.append(f"inchikey (fixed-H)  {_shown(document['inchikey_fixed_h'], why, 'inchikey_fixed_h')}")
    lines += _stereo_lines(document, ref_of, elements)
    lines.append("primitives")
    if document["primitives"] is None:
        lines.append(f"  {_shown(None, why, 'primitives')}")
    else:
        for name, entry in document["primitives"].items():
            lines.append(_primitive_line(name, entry, ref_of, elements))
    lines += _group_lines(document, ref_of, elements)
    lines += _pattern_lines(document, ref_of, elements)
    lines += _reactivity_lines(document, ref_of, elements)
    lines.append(f"bonds  {len(document['bonds'])} by the one bond rule")
    perception = document["perception"]
    orders = perception["bond_orders"] if perception["bond_orders"] is not None else "none"
    lines.append(f"perception  {perception['route']}  bond orders {orders}  "
                 f"RDKit {perception['rdkit_version']}")
    lines += _mapping_lines(document)
    lines += _diff_lines(document)
    lines += _verdict_lines(document)
    lines += [f"warning: {warning}" for warning in document["warnings"]]
    return lines

def _read_reference(request: DescribeRequest) -> tuple:
    """The reference's constitution, its resolved charge and multiplicity, and
    its own warnings (kept in the reference block, not the target's)."""
    from .describe import ChargeFlags, resolve_charge

    warnings: list[str] = []
    resolved = resolve_charge(
        request.ref_job, request.ref_atoms,
        ChargeFlags(request.ref_charge, request.ref_mult, request.ref_product),
        warnings, role="reference")
    smiles_text = None
    if request.ref_job is not None and request.load is not None:
        smiles_text = provenance_smiles(request.ref_job, request.load, warnings)
    from ..build import structure as chemistry

    facts = chemistry.constitution(request.ref_atoms, resolved[0], smiles_text,
                                   warnings)
    return facts, resolved, warnings


def _headline(fields: dict, charge: int) -> dict:
    """The one-line headline: formula, charge, fragments, rings and sizes,
    the sites per role and the heavy atoms with no role."""
    sizes = [len(ring) for ring in fields["rings"]]
    return {"formula": fields["formula"], "charge": charge,
            "fragments": len(fields["fragments"]),
            "rings": len(fields["rings"]), "ring_sizes": sizes,
            "sites": fields["site_counts"],
            "no_role": (None if fields["no_role"] is None
                        else len(fields["no_role"]))}


def _ensemble_group(number: int, charge: int, fields: dict,
                    atoms: list) -> dict:
    """One species' internal group: its points, identity and the
    representative's fields, which the caller drops from the document."""
    headline = _headline(fields, charge)
    key = ((fields["inchikey_fixed_h"], charge)
           if fields["inchikey_fixed_h"] is not None else ("point", number))
    return {"key": key,
            "points": [number], "charge": charge,
            "identity": fields["inchikey_fixed_h"],
            "inchikey": fields["inchikey"], "headline": headline,
            "verdict": None, "why": {}, "fields": fields, "atoms": atoms}


def _ensemble_lines(document: dict) -> list[str]:
    """The short ensemble report: one line per species with its point
    numbers and the representative's headline, then its verdict. No energy."""
    ensemble = document["ensemble"]
    total = sum(len(group["points"]) for group in ensemble["groups"])
    lines = [f"{document['formula']}  charge "
             f"{_signed_charge(document['charge'])} "
             f"({document['charge_source']})  "
             f"{len(ensemble['groups'])} species in {total} points  "
             f"{ensemble['file']}"]
    for number, group in enumerate(ensemble["groups"], 1):
        headline = group["headline"]
        sites = headline.get("sites") or {}
        role_text = ", ".join(f"{role} {count}" for role, count in sites.items()
                              if count)
        line = (f"  group {number}  points "
                + " ".join(str(point) for point in group["points"])
                + f"  {headline['formula']}  charge "
                + _signed_charge(group["charge"])
                + f"  fragments {headline['fragments']}  rings {headline['rings']}"
                + _ring_sizes_text(headline["ring_sizes"])
                + (f"  sites {sum(sites.values())} ({role_text})"
                   if role_text else ""))
        lines.append(line)
        if group["verdict"] is not None:
            lines.append(f"    verdict  {group['verdict']['name']}  "
                         f"({group['verdict']['reason']})")
        elif "verdict" in group["why"]:
            lines.append(f"    verdict  null ({group['why']['verdict']})")
    lines += [f"warning: {warning}" for warning in document["warnings"]]
    return lines


def read_ensemble(request: DescribeRequest) -> DescribeAnswer:
    """A CREST ensemble given without --point: its species by fixed-H InChIKey
    plus charge, each group's 1-based point numbers, one representative's
    headline and, with --ref, the group's verdict. No energy is reported."""
    from .describe import ChargeFlags, resolve_charge

    from ..build import structure as chemistry

    job = request.job
    frames = request.ensemble or []
    warnings: list[str] = []
    first = frames[0][1]
    charge, mult, charge_source, mult_source = resolve_charge(
        job, first, ChargeFlags(request.charge, request.mult, True), warnings)
    reference = None
    ref_fields = None
    resolved = None
    if request.ref is not None:
        ref_facts, resolved, ref_warnings = _read_reference(request)
        ref_fields = ref_facts.document
        for entry in ref_fields["atoms"]:
            entry["ref"] = entry["index"]
        reference = _reference_document(request, ref_fields, resolved, ref_warnings)

    groups: list[dict] = []
    for number, (_comment, atoms) in enumerate(frames, 1):
        local: list[str] = []
        try:
            facts = chemistry.constitution(
                atoms, charge, None, local,
                chemistry.AnalysisOptions(smarts=request.smarts, reactivity=True,
                                          pairs=request.pairs))
        except ValueError as exc:
            raise UsageError(f"--smarts {exc}") from None
        fields = facts.document
        key = ((fields["inchikey_fixed_h"], charge)
               if fields["inchikey_fixed_h"] is not None else ("point", number))
        group = next((entry for entry in groups if entry["key"] == key), None)
        if group is None:
            group = _ensemble_group(number, charge, fields, atoms)
            groups.append(group)
        else:
            group["points"].append(number)
    groups.sort(key=lambda entry: entry["points"][0])

    for group in groups:
        if request.ref is None:
            group["why"]["verdict"] = "no reference was given"
            continue
        assert ref_fields is not None and resolved is not None
        mapping = _map(request, group["atoms"], request.ref_atoms, warnings)
        mapping_document = _mapping_document(mapping, group["atoms"],
                                             request.ref_atoms)
        target_doc = {**group["fields"], "charge": charge}
        ref_doc = {**ref_fields, "charge": resolved[0]}
        verdict, verdict_warnings, verdict_why = diff.read_verdict(
            target_doc, ref_doc, mapping_document)
        warnings.extend(verdict_warnings)
        group["verdict"] = verdict
        if verdict_why is not None:
            group["why"]["verdict"] = verdict_why

    representative = groups[0]
    fields = representative["fields"]
    why = {"fukui": "not computed for an ensemble",
           "mapping": "an ensemble carries one verdict per group",
           "diff": "an ensemble carries one verdict per group"}
    if request.ref is not None:
        why["verdict"] = "an ensemble carries one verdict per group"
    document = {
        "target": request.target,
        "point": None,
        "atom_count": fields["atom_count"],
        "charge": charge,
        "mult": mult,
        "charge_source": charge_source,
        "mult_source": mult_source,
        "headline": representative["headline"],
        "formula": fields["formula"],
        "fragments": fields["fragments"],
        "rings": fields["rings"],
        "atoms": fields["atoms"],
        "bonds": fields["bonds"],
        "bond_orders": fields["bond_orders"],
        "smiles": fields["smiles"],
        "smiles_explicit_h": fields["smiles_explicit_h"],
        "inchikey": fields["inchikey"],
        "inchikey_fixed_h": fields["inchikey_fixed_h"],
        "stereocentres": fields["stereocentres"],
        "primitives": fields["primitives"],
        "groups": fields["groups"],
        "your_patterns": fields["your_patterns"],
        "catalogue": fields["catalogue"],
        "flexibility": fields["flexibility"],
        "sites": fields["sites"],
        "role_atoms": fields["role_atoms"],
        "no_role": fields["no_role"],
        "site_counts": fields["site_counts"],
        "fukui": None,
        "pairs": fields["pairs"],
        "three_membered": fields["three_membered"],
        "perception": fields["perception"],
        "reference": reference,
        "mapping": None,
        "diff": None,
        "verdict": None,
        "ensemble": {
            "file": request.ensemble_file,
            "groups": [{"points": group["points"], "charge": group["charge"],
                        "identity": group["identity"],
                        "inchikey": group["inchikey"],
                        "headline": group["headline"],
                        "verdict": group["verdict"],
                        "why": group["why"]}
                       for group in groups],
        },
        "why": why,
        "warnings": warnings,
    }
    return DescribeAnswer(document=document, lines=_ensemble_lines(document))


def read_describe(request: DescribeRequest) -> DescribeAnswer:
    """One structure's constitution: its formula, fragments, rings, SMILES,
    InChIKeys, stereocentres and objective primitives, with the perception
    route and the warnings the geometry earns. With a reference, its mapping
    and the atom-mapped diff in the reference's numbering. No chemistry engine
    runs."""
    from .describe import ChargeFlags, resolve_charge

    if request.ensemble is not None:
        return read_ensemble(request)

    warnings: list[str] = []
    if request.ensemble_file is not None and request.ensemble is None:
        warnings.append(f"no finished ensemble ({request.ensemble_file}): its "
                        "input geometry is described")
    charge, mult, charge_source, mult_source = resolve_charge(
        request.job, request.atoms,
        ChargeFlags(request.charge, request.mult, request.product), warnings)
    smiles_text = None
    if request.job is not None and request.load is not None:
        smiles_text = provenance_smiles(request.job, request.load, warnings)
    fukui = (_fukui_values(request.root, request.environment, request.xtb,
                           request.atoms, charge, mult, warnings)
             if request.fukui and request.root is not None else None)

    from ..build import structure as chemistry

    try:
        facts = chemistry.constitution(
            request.atoms, charge, smiles_text, warnings,
            chemistry.AnalysisOptions(smarts=request.smarts, reactivity=True,
                                      fukui=fukui, pairs=request.pairs))
    except ValueError as exc:
        raise UsageError(f"--smarts {exc}") from None
    fields = facts.document
    if fukui is None:
        facts.why["fukui"] = ("not computed: --fukui is off" if not request.fukui
                              else "xtb did not give the indices")
    reference = mapping_document = diff_document = verdict = None
    if request.ref is not None:
        ref_facts, resolved, ref_warnings = _read_reference(request)
        ref_fields = ref_facts.document
        for entry in ref_fields["atoms"]:
            entry["ref"] = entry["index"]
        mapping = _map(request, request.atoms, request.ref_atoms, warnings)
        mapping_document = _mapping_document(mapping, request.atoms, request.ref_atoms)
        for entry in fields["atoms"]:
            entry["ref"] = mapping.mapping.get(entry["index"])
        target_doc = {**fields, "charge": charge}
        ref_doc = {**ref_fields, "charge": resolved[0]}
        diff_document = diff.read_diff(target_doc, ref_doc, mapping_document)
        verdict, verdict_warnings, verdict_why = diff.read_verdict(
            target_doc, ref_doc, mapping_document)
        warnings.extend(verdict_warnings)
        if verdict_why is not None:
            facts.why["verdict"] = verdict_why
        reference = _reference_document(request, ref_fields, resolved, ref_warnings)
    document = {
        "target": request.target,
        "point": point_doc(request.point) if request.point is not None else None,
        "atom_count": fields["atom_count"],
        "charge": charge,
        "mult": mult,
        "charge_source": charge_source,
        "mult_source": mult_source,
        "headline": _headline(fields, charge),
        "formula": fields["formula"],
        "fragments": fields["fragments"],
        "rings": fields["rings"],
        "atoms": fields["atoms"],
        "bonds": fields["bonds"],
        "bond_orders": fields["bond_orders"],
        "smiles": fields["smiles"],
        "smiles_explicit_h": fields["smiles_explicit_h"],
        "inchikey": fields["inchikey"],
        "inchikey_fixed_h": fields["inchikey_fixed_h"],
        "stereocentres": fields["stereocentres"],
        "primitives": fields["primitives"],
        "groups": fields["groups"],
        "your_patterns": fields["your_patterns"],
        "catalogue": fields["catalogue"],
        "flexibility": fields["flexibility"],
        "sites": fields["sites"],
        "role_atoms": fields["role_atoms"],
        "no_role": fields["no_role"],
        "site_counts": fields["site_counts"],
        "fukui": fields["fukui"],
        "pairs": fields["pairs"],
        "three_membered": fields["three_membered"],
        "perception": fields["perception"],
        "reference": reference,
        "mapping": mapping_document,
        "diff": diff_document,
        "verdict": verdict,
        "ensemble": None,
        "why": facts.why,
        "warnings": warnings,
    }
    return DescribeAnswer(document=document, lines=_describe_lines(document))