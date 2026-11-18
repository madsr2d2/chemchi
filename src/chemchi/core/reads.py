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


# --- sites ------------------------------------------------------------------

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

# How many candidates of one role the text prints; --json lists them all.
TEXT_PER_ROLE = 5

# The display cutoff for candidate forming pairs: long enough to cover a
# forming bond in this geometry, short enough to leave the background out. It
# is not a reaction rule.
PAIR_CUTOFF_A = 4.5
# The most pairs one group lists, so a large molecule cannot flood the context
# and one group's close contacts cannot hide the other group.
PAIR_CAP = 12

# A job is loaded by its exact label when a provenence line names it; the
# request carries that loader, so the core never reads the process's folder.
LoadJob = Callable[[str, tuple[str, ...]], Job]


@dataclass(frozen=True)
class SitesRequest:
    """`sites`: the job, the geometry address, what to compute, and the folder,
    environment and job loader a provenance lineage is read with."""
    job: Job
    root: Path
    environment: dict[str, str]
    load: LoadJob
    where: Address = Address()
    no_fukui: bool = False
    pairs: bool = False
    xtb: str | None = None


@dataclass(frozen=True)
class SitesAnswer(Answer):
    """`sites`'s answer: the role rows and their lines."""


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


def _fukui(request: SitesRequest, atoms: list, charge: int | None, mult: int | None,
           warnings: list) -> dict | None:
    """The GFN2 condensed Fukui indices, or None with a warning saying why.
    xtb runs on the geometry in a temporary folder, gas phase, and stops after
    FUKUI_TIMEOUT_S."""
    if charge is None or mult is None:
        warnings.append("the job's charge and multiplicity are not known: no Fukui indices")
        return None
    env_path, env = root_environment(request.root, dict(request.environment))
    try:
        binary = runner.find_program("xtb", explicit=request.xtb, env=env,
                                     env_file=env_path)
    except (runner.RunError, OSError) as exc:
        warnings.append(f"xtb is not available ({exc}): no Fukui indices")
        return None
    with tempfile.TemporaryDirectory(prefix="chemchi_fukui_") as scratch:
        geometry = Path(scratch) / "geometry.xyz"
        geometry.write_text(draft.xyz_text(atoms, "chemchi sites"))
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


def _ranked(roles: dict, atoms: list, fukui: dict | None,
            classes: dict, charges: dict) -> list[dict]:
    """The candidate rows, grouped by role in ROLE_ORDER and, within a role,
    ordered by the index that fits it with ties by atom number. An index at or
    below zero is no site: it sorts last in its role and carries no rank.
    Without indices the order is by atom number and `index`/`rank` are null.

    `classes` gives each atom's symmetry class and `charges` its formal
    charge; both come from the same molecule the roles do."""
    from ..build.sites import ROLE_INDEX, ROLE_ORDER

    rows = []
    for role in ROLE_ORDER:
        members = [(atom, environment) for (atom, found), environment in roles.items()
                   if found == role]
        if fukui is None:
            members.sort(key=lambda item: item[0])
            for atom, environment in members:
                rows.append({"atom": atom, "element": atoms[atom][0], "role": role,
                             "environment": environment, "class": classes.get(atom),
                             "charge": charges.get(atom), "index": None, "rank": None})
            continue
        values = fukui[ROLE_INDEX[role]]
        real = sorted((item for item in members if values[item[0]] > 0),
                      key=lambda item: (-values[item[0]], item[0]))
        absent = sorted((item for item in members if values[item[0]] <= 0),
                        key=lambda item: item[0])
        for rank, (atom, environment) in enumerate(real, 1):
            rows.append({"atom": atom, "element": atoms[atom][0], "role": role,
                         "environment": environment, "class": classes.get(atom),
                         "charge": charges.get(atom), "index": values[atom],
                         "rank": rank})
        for atom, environment in absent:
            rows.append({"atom": atom, "element": atoms[atom][0], "role": role,
                         "environment": environment, "class": classes.get(atom),
                         "charge": charges.get(atom), "index": values[atom],
                         "rank": None})
    return rows


def _index_label(role: str) -> str:
    from ..build.sites import ROLE_INDEX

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
    belong to, and where the bonds came from. `--no-fukui`, or a calculation
    that failed, says they were not computed."""
    method = ("GFN2 gas phase, this geometry" if fukui is not None
              else "not computed")
    return f"fukui: {method} · bonds: {bonds_from or 'none'}"


def _class_notes(rows: list[dict]) -> list[str]:
    """One line per class with more than one atom among the rows the text
    prints: the class's atoms in descending number, so its name (the smallest
    atom) comes last."""
    from ..build.sites import ROLE_ORDER

    printed: set[int] = set()
    for role in ROLE_ORDER:
        group = [row for row in rows if row["role"] == role]
        printed.update(row["atom"] for row in group[:TEXT_PER_ROLE])
    shared: dict = {}
    for row in rows:
        if row["atom"] in printed:
            shared.setdefault(row["class"], set()).add(row["atom"])
    return [
        f"class {name}: "
        + ", ".join(str(atom) for atom in sorted(atoms, reverse=True))
        + " — one site; the indices differ only in this geometry; the pool "
          "decides reachability"
        for name, atoms in sorted(shared.items()) if len(atoms) > 1
    ]


def _ring_size(adjacency: dict, first: int, second: int) -> int | None:
    """The number of atoms on the shortest path between `first` and `second`
    in the bond graph -- the ring a formed bond would close -- or None when
    the two are in different fragments."""
    previous: dict[int, int | None] = {first: None}
    queue = [first]
    while queue:
        node = queue.pop(0)
        if node == second:
            break
        for neighbour in adjacency.get(node, ()):
            if neighbour not in previous:
                previous[neighbour] = node
                queue.append(neighbour)
    if second not in previous:
        return None
    size = 0
    at: int | None = second
    while at is not None:
        size += 1
        at = previous[at]
    return size


def _pairs(roles: dict, atoms: list, bond_list: list[tuple[int, int]]) -> list[dict]:
    """The candidate forming pairs within PAIR_CUTOFF_A, excluding bonded
    pairs, sorted by distance and then atom number, capped at PAIR_CAP per
    group. A nucleophile (strong or weak) forming a bond to an electrophile,
    and an H donor forming one to an H acceptor, are the two groups."""
    role_atoms: dict = {}
    for (atom, role), _environment in roles.items():
        role_atoms.setdefault(atom, set()).add(role)
    bonded = {tuple(sorted(pair)) for pair in bond_list}
    adjacency: dict = {}
    for first, second in bond_list:
        adjacency.setdefault(first, []).append(second)
        adjacency.setdefault(second, []).append(first)
    groups = (
        ("nucleophile -> electrophile",
         {"strong nucleophile", "weak nucleophile"}, {"electrophile"}),
        ("H donor -> H acceptor", {"H donor"}, {"H acceptor"}),
    )
    candidates = []
    for group, first_roles, second_roles in groups:
        first_atoms = sorted(atom for atom, found in role_atoms.items()
                             if found & first_roles)
        second_atoms = sorted(atom for atom, found in role_atoms.items()
                              if found & second_roles)
        for first in first_atoms:
            for second in second_atoms:
                if first == second or tuple(sorted((first, second))) in bonded:
                    continue
                distance = math.dist(atoms[first][1:], atoms[second][1:])
                if distance > PAIR_CUTOFF_A:
                    continue
                candidates.append((distance, first, second, group))
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    # The cap is each group's, so a group of close contacts cannot push the
    # other group out of the block; the kept pairs stay in the one order.
    kept = [item for group, _first_roles, _second_roles in groups
            for item in [entry for entry in candidates if entry[3] == group][:PAIR_CAP]]
    kept.sort(key=lambda item: (item[0], item[1], item[2]))
    return [
        {"group": group,
         "first": [first, atoms[first][0]],
         "second": [second, atoms[second][0]],
         "distance_a": distance,
         "ring": _ring_size(adjacency, first, second)}
        for distance, first, second, group in kept
    ]


def _pair_lines(pairs: list[dict]) -> list[str]:
    """The opt-in pair block: two group headings and one line per pair, with
    the distance in this geometry and the ring a formed bond would close."""
    lines = [f"forming pairs within {PAIR_CUTOFF_A:g} Å"]
    for group in ("nucleophile -> electrophile", "H donor -> H acceptor"):
        members = [entry for entry in pairs if entry["group"] == group]
        if not members:
            continue
        lines.append(f"  {group}")
        for entry in members:
            ring = "no ring" if entry["ring"] is None else f"{entry['ring']}-membered"
            lines.append(f"    {entry['first'][0]} {entry['first'][1]} -> "
                         f"{entry['second'][0]} {entry['second'][1]}  "
                         f"{entry['distance_a']:.2f} A  {ring}")
    if len(lines) == 1:
        lines.append("  none")
    return lines


def _sites_text(rows: list[dict], flex: dict | None, warnings: list,  # noqa: PLR0913
                provenance: str, class_notes: list[str],
                pair_lines: list[str] | None = None) -> list[str]:
    from ..build.sites import ROLE_ORDER

    lines = []
    if flex is not None:
        lines.append(_flexibility_line(flex))
    lines.append(provenance)
    if not rows:
        lines.append("no candidate reacting atoms")
    for role in ROLE_ORDER:
        group = [row for row in rows if row["role"] == role]
        if not group:
            continue
        lines.append(role)
        for row in group[:TEXT_PER_ROLE]:
            line = (f"  {row['atom']} {row['element']}  {row['environment']}  "
                    f"charge {row['charge']}  class {row['class']}")
            if row["index"] is not None:
                if row["rank"] is None:
                    line += f"  no site ({_index_label(role)} {row['index']:.3f})"
                else:
                    line += (f"  {_index_label(role)} {row['index']:.3f}"
                             f"  #{row['rank']}")
            lines.append(line)
        if len(group) > TEXT_PER_ROLE:
            lines.append(f"  ... {len(group) - TEXT_PER_ROLE} more {role}")
    lines += class_notes
    lines += pair_lines or []
    lines += [f"warning: {warning}" for warning in warnings]
    return lines


def read_sites(request: SitesRequest) -> SitesAnswer:
    """List a job's candidate reacting atoms: its roles from the one pattern
    table, each role's GFN2 Fukui index, and its flexibility. The job may be a
    draft that never ran."""
    job = request.job
    point = requested_point(job, request.where)
    atoms = point.atoms
    charge, mult = job.charge_and_mult()
    warnings: list[str] = []

    from ..build import sites as chemistry
    load = request.load

    mol = None
    bonds_from = None
    smiles = provenance_smiles(job, load, warnings)
    if smiles is not None:
        try:
            candidate = chemistry.parse_smiles(smiles)
        except ValueError as exc:
            warnings.append(f"the SMILES on the new: line could not be read ({exc}): "
                            "the bonds come from the geometry")
        else:
            agrees, why = chemistry.agrees_with_geometry(candidate, atoms, bonds(atoms))
            if agrees:
                mol, bonds_from = candidate, "smiles"
            else:
                warnings.append(f"the SMILES on the new: line does not match the "
                                f"geometry ({why}): the bonds come from the geometry")
    if mol is None:
        try:
            mol = chemistry.molecule_from_atoms(atoms, 0 if charge is None else charge)
        except (ValueError, RuntimeError) as exc:
            warnings.append(f"the bonds cannot be perceived from the geometry at "
                            f"charge {charge}: {exc}")
        else:
            bonds_from = "geometry"

    found = chemistry.roles(mol) if mol is not None else {}
    flex = chemistry.flexibility(mol) if mol is not None else None
    fukui = None if request.no_fukui else _fukui(request, atoms, charge, mult, warnings)
    # The class is the atom's orbit in the geometry's bond graph, named by
    # its smallest atom: the same rule the enumeration's `classes` use, over
    # the same `bonds(atoms)` the set file records. The orbit search is
    # the slowest step on a large molecule and only labels rows, so it runs
    # only when a role found a row to label.
    bond_list = bonds(atoms)
    orbits = (graph.orbits(graph.graph(
        [atom[0] for atom in atoms], [(i, j, "") for i, j in bond_list]))
        if found else [])
    classes = dict(enumerate(orbits))
    charges = ({atom.GetIdx(): atom.GetFormalCharge() for atom in mol.GetAtoms()}
               if mol is not None else {})
    rows = _ranked(found, atoms, fukui, classes, charges)
    listed: dict = {}
    for row in rows:
        listed.setdefault(row["class"], set()).add(row["atom"])
    classes_doc = {name: sorted(atoms_) for name, atoms_ in sorted(listed.items())}
    pair_doc = _pairs(found, atoms, bond_list) if request.pairs else []

    document = {
        "job": job.label,
        "point": describe_point(point) or None,
        "atom_count": len(atoms),
        "charge": charge,
        "mult": mult,
        "bonds_from": bonds_from,
        "fukui": fukui,
        "sites": rows,
        "classes": classes_doc,
        "pairs": pair_doc,
        "flexibility": flex,
        "warnings": warnings,
    }
    lines = _sites_text(rows, flex, warnings,
                        _provenance_line(bonds_from, fukui),
                        _class_notes(rows),
                        _pair_lines(pair_doc) if request.pairs else None)
    return SitesAnswer(document=document, lines=lines, uncapped=True)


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
    lines = [f"{headline['formula']}  charge {_signed_charge(document['charge'])} "
             f"({document['charge_source']})  fragments {headline['fragments']}  "
             f"rings {headline['rings']}{_ring_sizes_text(headline['ring_sizes'])}"]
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
        warnings)
    smiles_text = None
    if request.ref_job is not None and request.load is not None:
        smiles_text = provenance_smiles(request.ref_job, request.load, warnings)
    from ..build import structure as chemistry

    facts = chemistry.constitution(request.ref_atoms, resolved[0], smiles_text,
                                   warnings)
    return facts, resolved, warnings


def read_describe(request: DescribeRequest) -> DescribeAnswer:
    """One structure's constitution: its formula, fragments, rings, SMILES,
    InChIKeys, stereocentres and objective primitives, with the perception
    route and the warnings the geometry earns. With a reference, its mapping
    and the atom-mapped diff in the reference's numbering. No chemistry engine
    runs."""
    from .describe import ChargeFlags, resolve_charge

    warnings: list[str] = []
    charge, mult, charge_source, mult_source = resolve_charge(
        request.job, request.atoms,
        ChargeFlags(request.charge, request.mult, request.product), warnings)
    smiles_text = None
    if request.job is not None and request.load is not None:
        smiles_text = provenance_smiles(request.job, request.load, warnings)

    from ..build import structure as chemistry

    try:
        facts = chemistry.constitution(request.atoms, charge, smiles_text, warnings,
                                       smarts=request.smarts)
    except ValueError as exc:
        raise UsageError(f"--smarts {exc}") from None
    fields = facts.document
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
    sizes = [len(ring) for ring in fields["rings"]]
    document = {
        "target": request.target,
        "point": point_doc(request.point) if request.point is not None else None,
        "atom_count": fields["atom_count"],
        "charge": charge,
        "mult": mult,
        "charge_source": charge_source,
        "mult_source": mult_source,
        "headline": {"formula": fields["formula"], "charge": charge,
                     "fragments": len(fields["fragments"]),
                     "rings": len(fields["rings"]), "ring_sizes": sizes},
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
        "perception": fields["perception"],
        "reference": reference,
        "mapping": mapping_document,
        "diff": diff_document,
        "verdict": verdict,
        "why": facts.why,
        "warnings": warnings,
    }
    return DescribeAnswer(document=document, lines=_describe_lines(document))