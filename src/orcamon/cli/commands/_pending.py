"""The commands not yet moved to a module of their own.

Transitional: this module ends the work empty of commands, and is deleted by
the ticket that writes down how a command is added. Until then it holds the
handlers still in the old shape (returning an exit code) and the old parser
blocks, so `orcamon --help` and every output stay exactly as they were.
"""
from __future__ import annotations

import argparse
import math
import os
import re
import shlex
import shutil
import signal
import sys
import time
from collections import deque
from pathlib import Path

from ...core import (barrier, bondorders, cache, commandjob, cresttoml, draft, edit,
                     geometry, inputcheck, inventory, named, paths, remote, rings,
                     runner, selection, steer)
from ...core.geometry import (REPRESENTATIONS, View, _check_in_range, bonds, measure,
                              measurement_text, parse_atom_list, read_molfile, read_xyz)
from ...core.job import Job
from ...core.liveness import lookup
from ...core.orca_input import (OPTIMIZER_RUN_TYPES, leading_notes, parse_input, qm_atoms)
from ...core.parser import _CRASH_RE, _QM2_ERROR_RE, HISTORY_LEN, READ_CHUNK_BYTES
from ...core.report import (JobReport, build_report, describe_point, render_plain,
                            scan_profile)
from ...core.resolve import ResolveError, resolve
from ...core.status import PROGRAM_NAMES, Status
from ...core.units import EH_TO_KJ_PER_MOL, format_age
from .. import skill
from ..constants import (EXIT_JOB_BAD, EXIT_OK, EXIT_TIMEOUT, EXIT_USAGE, POINT_HELP,
                         TAIL_CAP)
from ._shared import (
    BAD, Formatter, Out, UsageError, _draft_exit, _draft_loader, _external_xtb,
    _external_xtb_text, _find_point, _job_exit, _load, _orca_only,
    _path_point, _point_doc, _probe, _progress, _refuse_if_running,
    _requested_point, _rerun_hint, _root, _run_environment, _seed_hessian,
    _side_point, _with_job,
)
from ._shared import emit_json as _emit_json, error as _error, Step as _Step
from ._shared import common as _common, job_argument as _job, output as _output

ERRORS_SHOWN = 20
ENERGIES_DEFAULT_LAST = 50

REMOTE_REFUSED = frozenset({"edit", "check", "run", "stop", "derive", "clean",
                            "new", "build", "displace"})


# --- energies ---------------------------------------------------------------


def _energies_path(args, job: Job, state, view, label: str | None) -> int:
    """The energies of an IRC or NEB path, a finished CREST ensemble or an
    ORCA-DOCKER pose set: one row per point, with ORCA's own dE from the TS
    (IRC) or from image 0 (NEB) and, for an IRC, the monitored internals the
    header names. A CREST ensemble's dE is from its lowest conformer -- a
    screen's from its lowest structure -- and a DOCKER pose set's from its
    lowest pose, with ORCA's interaction energy in the `Einter_kcal_mol`
    monitor. A DOCKER pose set's label line is not printed either: `label`
    names the run's final energy, which only one row is."""
    rows = view.points[-args.last:] if args.last else view.points
    if args.json:
        _emit_json({"job": job.label, "mode": view.kind, "truncated": False,
                    "rows": [{"point": p.index, "label": p.label, "energy_eh": p.energy,
                              "dE_kj_mol": p.de_kj_mol, "monitors": p.monitors}
                             for p in rows]})
        return _job_exit(job)
    out = Out(args.max_lines)
    monitors = (state.irc_monitors if view.kind == "irc"
                else ["Einter_kcal_mol"] if view.kind == "docker" else [])
    head = f"{'point':>6}  {'label':<20}  {'energy/Eh':>18}  {'dE (kJ/mol)':>12}"
    out(head + "".join(f"  {name:>16}" for name in monitors))
    for p in rows:
        energy = f"{p.energy:>18.9f}" if p.energy is not None else f"{'-':>18}"
        line = f"{p.index:>6}  {p.label:<20}  {energy}  {p.de_kj_mol:>+12.2f}"
        for name in monitors:
            value = p.monitors.get(name)
            line += f"  {value:>16.2f}" if value is not None else f"  {'-':>16}"
        out(line)
    footer = {"irc": "dE from the TS", "neb": "dE from image 0",
              "ensemble": "dE from the lowest conformer",
              "docker": "dE from the lowest pose; Einter is ORCA's interaction "
                        "energy in kcal/mol"}[view.kind]
    if (view.kind == "ensemble" and view.points
            and view.points[0].label.startswith("structure")):
        # A screen's rows are structures, not conformers (D5).
        footer = "dE from the lowest structure"
    out(footer)
    if view.kind == "docker" and view.docked is not None:
        out(f"{view.docked_file} is structure {view.docked}")
    if label and view.kind not in ("ensemble", "docker"):
        out(f"energies are the {label} total")
    out.flush()
    return _job_exit(job)


@_with_job
def cmd_energies(args, job: Job) -> int:
    state = job.state
    label = state.final_energy_label
    view = paths.reaction_path(job)
    if view is not None:
        return _energies_path(args, job, state, view, label)

    rows: list[dict] = []
    truncated = False
    if state.scan_points:
        mode = "scan"
        profile = scan_profile(state)
        if profile:
            first = profile[0].energy
            lowest = min(p.energy for p in profile)
            top = max(profile, key=lambda p: p.energy)
            for p in profile:
                rows.append({
                    "step": p.scan_step,
                    "coordinate": state.scan_values.get(p.scan_step) if state.scan_params == 1 else None,
                    "energy_eh": p.energy,
                    "label": p.energy_label,
                    "dE_first_kj_mol": (p.energy - first) * EH_TO_KJ_PER_MOL,
                    "dE_lowest_kj_mol": (p.energy - lowest) * EH_TO_KJ_PER_MOL,
                    "max": p is top and len(profile) > 1,
                })
        if args.last:
            rows = rows[-args.last:]
    else:
        mode = "opt"
        points = [p for p in state.points if p.energy is not None]
        truncated = len(state.points) >= HISTORY_LEN
        if points:
            first = points[0].energy
            for p in points:
                rows.append({
                    "cycle": p.cycle,
                    "energy_eh": p.energy,
                    "label": p.energy_label,
                    "dE_kj_mol": (p.energy - first) * EH_TO_KJ_PER_MOL,
                })
        rows = rows[-(args.last or ENERGIES_DEFAULT_LAST):]

    if args.json:
        _emit_json({"job": job.label, "mode": mode, "truncated": truncated, "rows": rows})
        return _job_exit(job)

    out = Out(args.max_lines)
    if not rows:
        out("no energies yet")
    elif mode == "scan":
        coord = state.scan_label if state.scan_params == 1 and state.scan_label else None
        head = f"{'step':>5}  " + (f"{coord[:18]:>18}  " if coord else "") + \
            f"{'energy/Eh':>18}  {'dE step1':>10}  {'dE lowest':>10}"
        out(head + "   (kJ/mol)")
        for row in rows:
            c = f"{row['coordinate']:>18.4f}  " if coord else ""
            mark = "  <- max" if row["max"] else ""
            out(f"{row['step']:>5}  {c}{row['energy_eh']:>18.9f}  {row['dE_first_kj_mol']:>+10.2f}"
                f"  {row['dE_lowest_kj_mol']:>+10.2f}{mark}")
        if len(rows) >= 3:
            a, b = max(zip(rows, rows[1:]),
                       key=lambda pair: abs(pair[1]["energy_eh"] - pair[0]["energy_eh"]))
            change = (b["energy_eh"] - a["energy_eh"]) * EH_TO_KJ_PER_MOL
            out(f"largest change between neighbouring steps: {a['step']} -> {b['step']}, "
                f"{change:+.2f} kJ/mol")
    else:
        if truncated:
            out(f"earliest points not kept (the last {HISTORY_LEN} geometries are); "
                "dE is from the first point shown")
        out(f"{'cycle':>6}  {'energy/Eh':>18}  {'dE (kJ/mol)':>12}")
        for row in rows:
            out(f"{row['cycle']:>6}  {row['energy_eh']:>18.9f}  {row['dE_kj_mol']:>+12.2f}")
    if rows and label:
        out(f"energies are the {label} total")
    out.flush()
    return _job_exit(job)


# --- barrier ----------------------------------------------------------------


_ROLES = ("ts", "rc", "pc")
_THERMO_TOL_K = 0.01


def _barrier_refusal(job: Job, *, thermochemistry: bool = False) -> str | None:
    """Why `barrier` cannot read a job, or None: it must have terminated
    normally and carry a final energy -- and, when it is a geometry-tier job,
    at least one thermochemistry block."""
    if not job.state.normal_completion:
        return f"{job.label} did not terminate normally ({job.status.value})"
    if job.state.final_energy is None:
        return f"{job.label} has no final energy"
    if thermochemistry and not job.state.thermochemistry:
        return f"{job.label} has no thermochemistry (was it run with Freq?)"
    return None


def _temperatures(job: Job) -> list:
    return [t.temperature for t in job.state.thermochemistry if t.temperature is not None]


def _thermo_entry(job: Job, temperature: float):
    for entry in job.state.thermochemistry:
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
    # person's to choose: orcamon does not guess which is their answer.
    if len(common) > 1 or any(len(values) > 1 for values in temps.values()):
        raise UsageError("the frequency jobs computed several temperatures "
                         f"({listing}): pass --temperature")
    return next(iter(common))


def _delta(entries: dict, attr: str, role: str) -> float:
    """The transition state's `attr` minus `role`'s, in Eh."""
    return getattr(entries["ts"], attr) - getattr(entries[role], attr)


def _free_energy(args, freq_refs: dict, e_sp: dict):
    """The free-energy half of a barrier: `(geometry, free_block, temperature)`
    when the three frequency jobs are given, `(None, None, None)` when none is.
    Raises a `UsageError` when the jobs cannot be used or do not agree."""
    given = [role for role in _ROLES if freq_refs[role] is not None]
    if not given:
        return None, None, None
    if len(given) != len(_ROLES):
        raise UsageError("give all three of --ts-freq, --rc-freq and --pc-freq for the "
                         "free-energy barrier, or none of them")
    try:
        freq = {role: _load(args, freq_refs[role]) for role in _ROLES}
    except ResolveError as exc:
        raise UsageError(str(exc)) from None
    for role, job in freq.items():
        reason = _barrier_refusal(job, thermochemistry=True)
        if reason is not None:
            raise UsageError(f"{role} freq: {reason}")
    temperature = _choose_temperature(args.temperature, freq)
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
    kappa = barrier.wigner_kappa(nu, temperature)
    composite = {role: barrier.composite_free_energy_eh(
                    entries[role].free_energy, freq[role].state.final_energy, e_sp[role])
                 for role in _ROLES}
    std = barrier.standard_state_kj_mol(temperature)
    forward_g = (composite["ts"] - composite["rc"]) * EH_TO_KJ_PER_MOL + std
    reverse_g = (composite["ts"] - composite["pc"]) * EH_TO_KJ_PER_MOL + std
    # dH and T*dS are the geometry tier's own: the level change the composite
    # free energy adds is electronic, with no thermal part. The TST rates use
    # the displayed G (composite + the standard-state term), so the number the
    # person reads is the barrier behind the rate; the Wigner-corrected rate is
    # the classical one times kappa.
    forward_rate = barrier.tst_rate_s(forward_g, temperature)
    reverse_rate = barrier.tst_rate_s(reverse_g, temperature)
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


def cmd_barrier(args) -> int:
    """The reaction's barrier between a transition state and its two endpoint
    complexes, from finished jobs: the electronic barrier forward as
    `E(TS)-E(RC)` and reverse as `E(TS)-E(PC)` from the three single-point
    jobs, and -- when the three geometry-tier frequency jobs are given -- the
    free-energy barrier with `dH` and `T*dS` shown separately, the fixed
    1 atm->1 M term, the Wigner tunnelling coefficient from the transition
    state's imaginary frequency, and both TST rate constants (uncorrected and
    Wigner-corrected). A job that did not terminate normally, has no final
    energy (or, for a frequency job, no thermochemistry), or is a transition
    state without exactly one imaginary frequency, is refused with the reason
    rather than quoted; nothing is computed from a partial output."""
    try:
        jobs = {role: _load(args, getattr(args, role)) for role in _ROLES}
    except (UsageError, ResolveError) as exc:
        return _error(str(exc))
    for role, job in jobs.items():
        reason = _barrier_refusal(job)
        if reason is not None:
            return _error(f"{role}: {reason}")
    e_sp = {role: job.state.final_energy for role, job in jobs.items()}
    forward_eh = e_sp["ts"] - e_sp["rc"]
    reverse_eh = e_sp["ts"] - e_sp["pc"]

    freq_refs = {role: getattr(args, f"{role}_freq") for role in _ROLES}
    try:
        geometry, free_block, temperature = _free_energy(args, freq_refs, e_sp)
    except UsageError as exc:
        return _error(str(exc))

    if args.json:
        doc = {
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
            doc["geometry"] = geometry
            doc["barrier"]["temperature_k"] = temperature
            doc["barrier"].update(free_block)
        _emit_json(doc)
        return EXIT_OK

    out = Out(args.max_lines)
    out(f"forward  E(TS)-E(RC)  {forward_eh * EH_TO_KJ_PER_MOL:+.2f} kJ/mol")
    out(f"reverse  E(TS)-E(PC)  {reverse_eh * EH_TO_KJ_PER_MOL:+.2f} kJ/mol")
    if geometry is not None:
        out(f"forward  G(TS)-G(RC)  {free_block['forward_g_kj_mol']:+.2f} kJ/mol")
        out(f"reverse  G(TS)-G(PC)  {free_block['reverse_g_kj_mol']:+.2f} kJ/mol")
        out(f"forward  H(TS)-H(RC)  {free_block['forward_h_kj_mol']:+.2f} kJ/mol"
            f"   T*dS {free_block['forward_t_s_kj_mol']:+.2f} kJ/mol")
        out(f"reverse  H(TS)-H(PC)  {free_block['reverse_h_kj_mol']:+.2f} kJ/mol"
            f"   T*dS {free_block['reverse_t_s_kj_mol']:+.2f} kJ/mol")
        out(f"at {temperature:g} K; standard state 1 atm -> 1 M"
            f"  {free_block['standard_state_kj_mol']:+.2f} kJ/mol")
        out(f"ts imaginary frequency  {free_block['imaginary_frequency_cm1']:.2f} cm-1"
            f";  Wigner kappa {free_block['wigner_kappa']:.4f}")
        out(f"forward  k(TST)  {free_block['forward_rate_s']:.3e} /s"
            f"   k(Wigner)  {free_block['forward_rate_wigner_s']:.3e} /s")
        out(f"reverse  k(TST)  {free_block['reverse_rate_s']:.3e} /s"
            f"   k(Wigner)  {free_block['reverse_rate_wigner_s']:.3e} /s")
    for role in _ROLES:
        out(f"{role}  {e_sp[role]:.6f} Eh  {jobs[role].label}")
    out.flush()
    return EXIT_OK


# --- geom -------------------------------------------------------------------


@_with_job
def cmd_geom(args, job: Job) -> int:
    state = job.state
    point = _requested_point(args, job)

    indices = list(range(len(point.atoms)))
    region = "all"
    if args.region == "qm" and state.qm_atom_indices:
        indices = [i for i in indices if i in state.qm_atom_indices]
        region = "qm"
    if args.atoms is not None:
        try:
            keep = selection.parse_ranges(args.atoms, len(point.atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        indices = [i for i in indices if i in keep]
        if not indices:
            raise UsageError(f"none of the atoms {args.atoms} is in the QM region")
    atoms = [point.atoms[i] for i in indices]
    energy = ""
    if point.energy is not None:
        label = f" ({point.energy_label})" if point.energy_label else ""
        energy = f" · E = {point.energy:.9f} Eh{label}"
    where = describe_point(point)
    if args.json:
        doc = {
            "job": job.label, "region": region,
            "point": _point_doc(point),
            "atoms": [[el, x, y, z] for el, x, y, z in atoms],
        }
        if args.atoms is not None:
            doc["indices"] = indices
        _emit_json(doc)
        return _job_exit(job)
    lines = [str(len(atoms)), f"{job.label}{' · ' + where if where else ''}{energy}"
             + (" · QM1 region" if region == "qm" else "")
             + (f" · atoms {selection.format_ranges(indices, ',')}" if args.atoms is not None else "")]
    lines += [f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms]
    sys.stdout.write("\n".join(lines) + "\n")
    return _job_exit(job)


# --- compare ----------------------------------------------------------------


def cmd_compare(args) -> int:
    """The RMSD and the atoms that moved most between two geometries (D8).

    Each side is a Job, optionally with its own geometry selection; the two
    must have the same atom count, because no atom mapping is attempted -- a
    mismatch is refused rather than reported as a meaningless number, and no
    alignment is done. The magnitudes are angstroms."""
    try:
        a, b = _load(args, args.a), _load(args, args.b)
        a_point, b_point = _side_point(args, a, "a"), _side_point(args, b, "b")
    except (UsageError, ResolveError) as exc:
        return _error(str(exc))
    if len(a_point.atoms) != len(b_point.atoms):
        return _error(f"{a.label} has {len(a_point.atoms)} atoms and {b.label} has "
                      f"{len(b_point.atoms)} atoms: compare needs the same atoms "
                      f"(it does not map them)")
    moves = geometry.displacements(a_point.atoms, b_point.atoms)
    total = geometry.rmsd(a_point.atoms, b_point.atoms)
    top = moves[:max(0, args.top)]
    # Like `geom` and `measure`: a comparison of a failed or stopped job still
    # prints, but the exit says that job is not at rest.
    if args.json:
        _emit_json({
            "a": {"label": a.label, "point": _point_doc(a_point)},
            "b": {"label": b.label, "point": _point_doc(b_point)},
            "rmsd": round(total, 4),
            "max": round(moves[0][2], 4) if moves else 0.0,
            "atoms": [{"atom": i, "element": el, "displacement": round(d, 4)}
                      for i, el, d in top],
        })
        return EXIT_JOB_BAD if a.status.value in BAD or b.status.value in BAD else EXIT_OK
    out = Out(args.max_lines)
    out(f"{a.label} ({describe_point(a_point) or 'latest'}) "
        f"vs {b.label} ({describe_point(b_point) or 'latest'})")
    if moves:
        i, el, d = moves[0]
        out(f"RMSD {total:.4f} Å · max {d:.4f} Å at atom {i} {el}")
    else:
        out(f"RMSD {total:.4f} Å")
    out(f"{'atom':>5}  {'el':<2}  {'Å':>7}")
    for i, el, d in top:
        out(f"{i:>5}  {el:<2}  {d:>7.4f}")
    out.flush()
    return EXIT_JOB_BAD if a.status.value in BAD or b.status.value in BAD else EXIT_OK


# --- measure ----------------------------------------------------------------


@_with_job
def cmd_measure(args, job: Job) -> int:
    """The distance, angle or dihedral between 2 to 4 atoms of a geometry,
    by ORCA's 0-based atom numbers; with --group, several at once (D6)."""
    if args.group:
        if args.atoms:
            raise UsageError("give the atoms either as arguments or with --group, not both")
        groups = []
        for spec in args.group:
            try:
                groups.append([int(t) for t in re.split(r"[,\s]+", spec.strip()) if t])
            except ValueError:
                raise UsageError(f"--group {spec!r}: atoms are whole numbers") from None
    else:
        groups = [args.atoms]
    point = _requested_point(args, job)
    results = []
    for idx in groups:
        try:
            kind, value = measure(point.atoms, idx)
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        results.append((idx, kind, value, [point.atoms[i][0] for i in idx]))
    if args.json:
        docs = [{"atoms": [{"atom": i, "element": e} for i, e in zip(idx, elements)],
                 "kind": kind, "value": round(value, 4),
                 "unit": "angstrom" if kind == "distance" else "degree"}
                for idx, kind, value, elements in results]
        if len(docs) == 1:
            _emit_json({"job": job.label, "point": _point_doc(point), **docs[0]})
        else:
            _emit_json({"job": job.label, "point": _point_doc(point), "measurements": docs})
        return _job_exit(job)
    where = describe_point(point)
    for idx, kind, value, elements in results:
        line = f"{measurement_text(kind, idx, value)} ({'-'.join(elements)}) · {job.label}"
        if where:
            line += f" · {where}"
        print(line)
    return _job_exit(job)


# --- select -----------------------------------------------------------------


def _check_cuts(args, atoms, pairs) -> None:
    """Refuse a `--cut I J` that names an atom the geometry does not have or a
    pair the bond rule does not bond, naming the distance so the person can
    see the mistake."""
    for i, j in args.cuts:
        try:
            _check_in_range((i, j), len(atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        if (min(i, j), max(i, j)) not in pairs:
            distance = math.dist(atoms[i][1:], atoms[j][1:])
            raise UsageError(f"--cut {i} {j}: atoms {i} and {j} are not bonded: "
                             f"{distance:.2f} Å apart")


def _apply_steps(args, job: Job, atoms: list, adj: list[list[int]], key: str) -> frozenset[int]:
    """The selection `args.steps` build, applied in command-line order to an
    empty set (D10): an `atoms` step adds a range, `name` a saved selection,
    `input` the input's QMAtoms, and each other step the walk or operation of
    its name. Every `ValueError` a core call raises is a usage error."""
    n = len(atoms)
    sel = frozenset()
    for step, value in args.steps:
        try:
            if step == "atoms":
                sel = sel | selection.parse_ranges(value, n)
            elif step == "name":
                saved = named.load_all(key).get(value)
                if saved is None:
                    raise UsageError(f"no selection named {value} for {job.label}")
                reason = named.stale(saved, atoms)
                if reason is not None:
                    raise UsageError(f"the selection {value} was {reason}")
                _check_in_range(saved.atoms, n)
                sel = sel | frozenset(saved.atoms)
            elif step == "input":
                if job.state.program != "orca":
                    raise UsageError(
                        f"--input reads an ORCA input's QMAtoms; {job.label} is a "
                        f"{PROGRAM_NAMES[job.state.program]} job")
                qm = qm_atoms(job.inp_path.read_text(errors="replace"))
                if qm is None:
                    raise UsageError("the input has no QMAtoms")
                _check_in_range(qm, n)
                sel = sel | frozenset(qm)
            elif step == "subtract":
                sel = sel - selection.parse_ranges(value, n)
            elif step == "molecule":
                sel = selection.molecule(adj, sel)
            elif step == "grow":
                if value < 1:
                    raise UsageError("--grow needs N of 1 or more")
                sel = selection.grow(adj, sel, value)
            elif step == "shrink":
                if value < 1:
                    raise UsageError("--shrink needs N of 1 or more")
                sel = selection.shrink(adj, sel, value)
            elif step == "side":
                _check_in_range(value, n)
                sel = sel | selection.side(atoms, adj, value[0], value[1])
            elif step == "ring":
                _check_in_range((value,), n)
                sel = sel | selection.smallest_ring(adj, value)
            elif step == "ring_system":
                _check_in_range((value,), n)
                sel = sel | selection.ring_system(adj, value)
            elif step == "within":
                if value <= 0:
                    raise UsageError("--within needs R greater than 0")
                sel = selection.within(atoms, sel, value)
            elif step == "within_molecules":
                if value <= 0:
                    raise UsageError("--within-molecules needs R greater than 0")
                sel = selection.within_molecules(atoms, adj, sel, value)
            elif step == "hydrogens":
                sel = selection.hydrogens(atoms, adj, sel)
            elif step == "clean_cuts":
                sel = selection.clean_cuts(atoms, adj, sel)
            elif step == "invert":
                sel = selection.invert(n, sel)
        except ValueError as exc:
            raise UsageError(str(exc)) from None
    return sel


def _cuts_doc(atoms: list, found: list, bo=None) -> list[dict]:
    """The JSON cut blocks: both atoms and elements, the distance to three
    decimals, D8's reasons why the cut is not clean, and the pair's bond
    order -- `None` when `bo` has none for it (D10, D11)."""
    rows = []
    for c in found:
        value = bondorders.order(bo, c.inside, c.outside)
        rows.append({
            "inside": c.inside,
            "outside": c.outside,
            "inside_element": atoms[c.inside][0],
            "outside_element": atoms[c.outside][0],
            "distance": round(c.distance, 3),
            "clean": c.clean,
            "reasons": list(c.reasons),
            "bond_order": None if value is None else round(value, 4),
        })
    return rows


def _select_list(args, job: Job, key: str) -> int:
    """`select --list`: this job's saved selections by name, with why one
    cannot be used on the geometry this command names. The geometry is read
    only here; a job with none still lists its selections, without
    staleness."""
    saved = named.load_all(key)
    geometry = None
    try:
        geometry = _requested_point(args, job).atoms
    except UsageError:
        pass
    rows = [(name, saved[name], named.stale(saved[name], geometry) if geometry is not None else None)
            for name in sorted(saved)]
    if args.json:
        _emit_json({
            "job": job.label,
            "selections": [
                {"name": name, "atoms": list(item.atoms), "count": len(item.atoms),
                 "stale": reason, "saved_unix_s": item.saved_unix_s}
                for name, item, reason in rows
            ],
        })
        return EXIT_OK
    out = Out(args.max_lines)
    if not rows:
        out(f"no saved selections for {job.label}")
    for name, item, reason in rows:
        line = f"{name:<16}{len(item.atoms)} atoms {selection.orca_ranges(item.atoms)}"
        if reason:
            line += f"  STALE: {reason}"
        out(line)
    out.flush()
    return EXIT_OK


def _select_delete(args, job: Job, key: str) -> int:
    """`select --delete NAME`: remove one saved selection, or exit 2 when the
    job has no selection under that name."""
    if not named.delete(key, args.delete):
        raise UsageError(f"no selection named {args.delete} for {job.label}")
    if args.json:
        _emit_json({"job": job.label, "deleted": args.delete})
        return EXIT_OK
    print(f"deleted {args.delete}")
    return EXIT_OK


@_with_job
def cmd_select(args, job: Job) -> int:
    """A group of atoms, built step by step in command-line order (D10) from
    ORCA's 0-based numbers, saved selections, the input's QMAtoms and walks
    over the bond graph. The bonds the group would cut as a QM or xtb layer
    are checked and named (D8), with the group's formula, electron count and
    parity (D9), and a ready `orcamon focus --group` command. The exit is 0
    whatever the job's status, like `edit`."""
    key = named.job_key(job.state.path, job.state.stem)
    if args.list or args.delete is not None:
        if args.steps:
            raise UsageError("--list and --delete take no selection steps")
        if args.list:
            return _select_list(args, job, key)
        return _select_delete(args, job, key)
    if not args.steps:
        raise UsageError("say what to select: --atoms, --name or --input, then the steps that change it")

    point = _requested_point(args, job)
    atoms = point.atoms
    pairs = bonds(atoms)
    _check_cuts(args, atoms, pairs)
    adj = selection.adjacency(len(atoms), pairs, args.cuts)
    sel = _apply_steps(args, job, atoms, adj, key)

    found = selection.cuts(atoms, adj, sel)
    bo = bondorders.for_point(job, point)
    caps = len(found)
    electrons = selection.electrons(atoms, sel, caps)
    replaced = False
    if args.save is not None:
        try:
            replaced = named.save(key, args.save, sel, atoms)
        except ValueError as exc:
            raise UsageError(str(exc)) from None

    if args.json:
        _emit_json({
            "job": job.label,
            "point": _point_doc(point),
            "atoms": sorted(sel),
            "count": len(sel),
            "formula": selection.formula(atoms, sel),
            "orca": selection.orca_ranges(sel),
            "pieces": selection.pieces(adj, sel),
            "cuts": _cuts_doc(atoms, found, bo),
            "electrons": electrons,
            "caps": caps,
            "saved": args.save,
            "replaced": replaced,
        })
        return EXIT_OK

    out = Out(args.max_lines)
    count = len(sel)
    formula = selection.formula(atoms, sel)
    line = f"{count} atom{'s' if count != 1 else ''}{' ' + formula if formula else ''} · {job.label}"
    where = describe_point(point)
    if where:
        line += f" · {where}"
    out(line)
    out(f"{'atoms':<11}{selection.orca_ranges(sel)}")
    pieces = selection.pieces(adj, sel)
    if pieces > 1:
        out(f"{'pieces':<11}{pieces}, not bonded to each other")
    if not found:
        out(f"{'cuts':<11}none")
    else:
        clean = sum(1 for c in found if c.clean)
        out(f"{'cuts':<11}{len(found)} bond{'s' if len(found) != 1 else ''}, {clean} clean")
        for c in found:
            if c.clean:
                continue
            reasons = ", ".join(selection.REASON_TEXT[r] for r in c.reasons)
            row = (f"{'':<11}{c.inside} {atoms[c.inside][0]}-{c.outside} "
                   f"{atoms[c.outside][0]} {c.distance:.2f} Å: {reasons}")
            value = bondorders.order(bo, c.inside, c.outside)
            if value is not None:
                row += (f", bond order {value:.2f}" if value >= 0.1
                        else ", bond order under 0.1")
            out(row)
    if electrons is None:
        out(f"{'electrons':<11}unknown: an element is not in the periodic table")
    else:
        out(f"{'electrons':<11}{electrons} with {caps} H cap{'s' if caps != 1 else ''}: "
            f"{'even' if electrons % 2 == 0 else 'odd'} at charge 0")
    if args.save is not None:
        out(f"{'saved':<11}{args.save}{' (replaced)' if replaced else ''}")
    if sel:
        geometry_flags = []
        if args.point is not None:
            geometry_flags += ["--point", str(args.point)]
        if args.step is not None:
            geometry_flags += ["--step", str(args.step)]
        if args.cycle is not None:
            geometry_flags += ["--cycle", str(args.cycle)]
        out(f"{'as focus':<11}" + shlex.join(
            ["orcamon", "focus", str(job.file), "--group", selection.cli_ranges(sel), *geometry_flags]))
    out.flush()
    return EXIT_OK


# --- edit -------------------------------------------------------------------


@_with_job
def cmd_edit(args, job: Job) -> int:
    """Write a checked copy of a job's geometry with one side of a bond turned
    or slid, and never in place unless `--replace` asks (D1, D5, D15): the
    source geometry is chosen as `geom` chooses it, the output is a NEW file,
    and an edit that is impossible or that would make a new bond is refused
    rather than written. With `--draft DIR` the new input and geometry go into
    a NEW job directory instead, checked like `orcamon check` and shown in the
    person's TUI; a check error exits 1 but keeps the files (D5). With
    `--replace` (D15) the source job's own seed is overwritten instead, after
    `--yes`, keeping the old input and geometry as `.bak`. The exit code is 0
    whatever the job's status: the file, not the job, is the result."""
    if args.draft is not None or args.replace:
        _orca_only(job, "edit")
    if args.draft is not None and os.path.exists(args.draft):
        raise UsageError(f"{args.draft} exists: a draft never goes into an existing directory")
    if args.output is not None and os.path.exists(args.output):
        raise UsageError(f"{args.output} exists: orcamon edit never overwrites a file")
    point = _requested_point(args, job)
    n = len(point.atoms)

    def number(text, cast):
        try:
            return cast(text)
        except ValueError:
            raise UsageError(f"not a number: {text!r}") from None

    if args.move_group is None and (
            args.away_from is not None or args.by is not None or args.until_clear is not None):
        raise UsageError("--away-from, --by and --until-clear go with --move-group")

    if args.move_group is not None:
        if args.away_from is None:
            raise UsageError("--move-group needs --away-from")
        if args.by is not None and args.until_clear is not None:
            raise UsageError("--by and --until-clear cannot be combined: give one")
        if (args.by is None) == (args.until_clear is None):
            raise UsageError("--move-group needs --by or --until-clear")
        if args.move is not None:
            raise UsageError("--move does not apply to --move-group")
        try:
            group = sorted(selection.parse_ranges(args.move_group, n))
            reference = sorted(selection.parse_ranges(args.away_from, n))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        kind, edit_atoms = "move-group", group
    elif args.rotate_bond is not None:
        i, j = number(args.rotate_bond[0], int), number(args.rotate_bond[1], int)
        value = number(args.rotate_bond[2], float)
        kind, edit_atoms = "rotate-bond", [i, j]
    elif args.set_dihedral is not None:
        a, b, c, d = (number(text, int) for text in args.set_dihedral[:4])
        value = number(args.set_dihedral[4], float)
        kind, edit_atoms = "set-dihedral", [a, b, c, d]
    elif args.set_angle is not None:
        a, b, c = (number(text, int) for text in args.set_angle[:3])
        value = number(args.set_angle[3], float)
        kind, edit_atoms = "set-angle", [a, b, c]
    else:
        i, j = number(args.set_distance[0], int), number(args.set_distance[1], int)
        value = number(args.set_distance[2], float)
        kind, edit_atoms = "set-distance", [i, j]

    try:
        _check_in_range(edit_atoms, n)
        if kind == "rotate-bond":
            result = edit.rotate_bond(point.atoms, *edit_atoms, value, move=args.move)
        elif kind == "set-dihedral":
            result = edit.set_dihedral(point.atoms, *edit_atoms, value, move=args.move)
        elif kind == "set-angle":
            result = edit.set_angle(point.atoms, *edit_atoms, value, move=args.move)
        elif kind == "move-group":
            result = edit.move_group(point.atoms, group, reference,
                                     distance=args.by, until_clear=args.until_clear)
        else:
            result = edit.set_distance(point.atoms, *edit_atoms, value, move=args.move)
    except ValueError as exc:  # edit.EditError is one: the edit cannot be made
        raise UsageError(str(exc)) from None

    # The QM/environment split is only meaningful when the printed geometry
    # holds both layers; a QM-only block or no layering at all has no split.
    qm = job.state.qm_atom_indices
    if not (qm and 0 < len(qm) < n):
        qm = None
    if qm is not None:
        moved_qm = sum(1 for atom in result.moved if atom in qm)
        moved_environment = len(result.moved) - moved_qm
        split = f" ({moved_qm} QM, {moved_environment} environment)"
    else:
        moved_qm = moved_environment = None
        split = ""

    if kind == "rotate-bond":
        action = f"rotate bond {edit_atoms[0]}-{edit_atoms[1]} by {value:+.1f}°"
    elif kind == "move-group":
        action = edit.move_text(group, reference, result)
    else:
        action = edit.set_text(edit_atoms, result)

    def contact(a, b, distance):
        return f"{a} {point.atoms[a][0]}-{b} {point.atoms[b][0]} {distance:.3f} Å"

    closest_line = ("closest new contact: "
                    + (contact(result.closest[1], result.closest[2], result.closest[0])
                       if result.closest else "none"))
    if kind == "move-group":
        ux, uy, uz = result.direction
        lines = [
            action,
            f"moved {len(result.moved)} of {n} atoms{split}, "
            f"along ({ux:.3f}, {uy:.3f}, {uz:.3f})",
            closest_line,
        ]
    else:
        if result.fixed_side is None:  # an angle whose fixed arm is in a ring
            other = f"the {result.fixed} side is in a ring and cannot move"
        else:
            other = f"--move {result.fixed} moves the other {result.fixed_side}"
        lines = [
            action,
            f"moved {len(result.moved)} of {n} atoms, the {result.mover} side{split}; {other}",
            closest_line,
        ]
    lines += [f"new bond: {contact(a, b, distance)}" for a, b, distance in result.new_bonds]
    if kind == "move-group" and result.passed:
        lines.append(f"on the way it passes closer than {args.until_clear:.2f} Å to: "
                     + ", ".join(f"{b} {point.atoms[b][0]}" for b in result.passed))

    if kind == "move-group":
        edit_doc = {
            "kind": kind,
            "atoms": sorted(group),
            "value": round(result.distance, 4),
            "away_from": sorted(reference),
            "until_clear": args.until_clear or None,
            "direction": [round(component, 4) for component in result.direction],
            "passed": result.passed,
        }
    else:
        edit_doc = {"kind": kind, "atoms": edit_atoms, "value": value}

    doc = {
        "job": job.label,
        "point": _point_doc(point),
        "edit": edit_doc,
        "before": None if result.before is None else round(result.before, 4),
        "after": None if result.after is None else round(result.after, 4),
        "moved": result.moved,
        "moved_qm": moved_qm or None,
        "moved_environment": moved_environment or None,
        "fixed_side": result.fixed_side,
        "closest": None if result.closest is None else {
            "atoms": [result.closest[1], result.closest[2]],
            "elements": [point.atoms[result.closest[1]][0], point.atoms[result.closest[2]][0]],
            "distance": round(result.closest[0], 4),
        },
        "new_bonds": [{"atoms": [a, b], "elements": [point.atoms[a][0], point.atoms[b][0]],
                       "distance": round(distance, 4)} for a, b, distance in result.new_bonds],
        "written": None,
        "draft": None,
    }

    new = len(result.new_bonds)
    if new and not args.allow_new_bonds:
        if args.json:
            _emit_json(doc)
        else:
            sys.stdout.write("\n".join(lines) + "\n")
        return _error(f"refused: the edit makes {new} new bond{'s' if new != 1 else ''}; "
                      "nothing written (--allow-new-bonds writes it anyway)")

    comment = f"{job.label} · {describe_point(point) or 'latest'} · {action}"
    if args.replace:
        if not args.yes:
            raise UsageError("--replace overwrites the seed; pass --yes only after "
                             "the person agreed")
        _refuse_if_running(job, "--replace rewrites")
        try:
            written = draft.write_replace(job, result.atoms, comment)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        # A replaced seed queues nothing today, and that stays (D5).
        outcome = draft.finish_draft(written, _draft_loader(args), None)
        found = outcome.findings
        doc["replace"] = {
            "input": str(written.input),
            "geometry": None if written.geometry is None else str(written.geometry),
            "backups": [str(b) for b in written.backups],
            "warnings": written.warnings,
            "check": found.document(),
            "next": _rerun_hint(job) if job.out_path.exists() else None,
        }
        if args.json:
            _emit_json(doc)
        else:
            text = [f"replaced {job.inp_path.name} "
                    f"(backup {written.backups[0].name}); {n} atoms"]
            text += [f"warning: {w}" for w in written.warnings]
            text += found.lines()
            if job.out_path.exists():
                text.append(
                    f"the old {job.out_path.name} still describes the previous run: "
                    f"{_rerun_hint(job)} keeps it as {job.state.stem}.out.N "
                    f"and starts this one")
            sys.stdout.write("\n".join(text) + "\n")
        return _draft_exit(found)
    if args.draft is not None:
        try:
            written = draft.write_draft(job, result.atoms, Path(args.draft), comment)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        focus = None
        if not args.no_focus:
            focus = (draft.FocusIntent(group=tuple(sorted(group))) if kind == "move-group"
                     else draft.FocusIntent(atoms=tuple(edit_atoms)))
        outcome = draft.finish_draft(written, _draft_loader(args), focus)
        found = outcome.findings
        doc["written"] = str(written.geometry)
        doc["draft"] = {
            "directory": str(written.directory),
            "input": str(written.input),
            "warnings": written.warnings,
            "check": found.document(),
            "focus_queued": outcome.queued,
        }
        if args.json:
            _emit_json(doc)
        else:
            text = [*lines,
                    f"wrote draft {args.draft}: {written.input.name}, "
                    f"{written.geometry.name} ({n} atoms)"]
            text += [f"warning: {w}" for w in written.warnings]
            text += found.lines()
            if outcome.queued:
                text.append(f"queued for the TUI (pid {outcome.tui_pid})")
            sys.stdout.write("\n".join(text) + "\n")
        return _draft_exit(found)

    try:
        with open(args.output, "w") as f:
            f.write(draft.xyz_text(result.atoms, comment))
    except OSError as exc:
        raise UsageError(f"cannot write {args.output}: {exc}") from None
    if args.json:
        doc["written"] = args.output
        _emit_json(doc)
    else:
        sys.stdout.write("\n".join([*lines, f"wrote {args.output} ({n} atoms)"]) + "\n")
    return EXIT_OK


# --- derive -----------------------------------------------------------------


def _derive_command_job(args, job: Job) -> int:
    """`derive --crest RUNTYPE` (D7-D10): write a new CREST job from one of
    the source's geometries. The job is CREST's own input file: `job.toml`,
    `job.xyz` with the source's geometry, and, with `--hold`, the
    `$constrain` file the person's atoms make. The charge, multiplicity,
    method and solvent come from the person's flags, or from the source for
    the first two. Every refusal comes before anything is written."""
    rt = args.crest
    if args.replace or args.keywords is not None or args.inhess is not None \
            or args.qm_atoms is not None or args.add_qm is not None \
            or args.remove_qm is not None or args.like is not None \
            or args.irc or args.irc_steps is not None or args.irc_step_size is not None \
            or args.single_point:
        raise UsageError("--crest writes a new CREST job: --replace, --keywords, "
                         "--inhess, --like and the QM options are for ORCA inputs, "
                         "and so are --irc and --single-point")
    if args.scan_distance is not None or args.scan_angle is not None \
            or args.scan_dihedral is not None or args.scan_from is not None:
        raise UsageError("--crest writes a new CREST job: --scan-distance, --scan-angle, "
                         "--scan-dihedral and --scan-from are for ORCA inputs")
    if args.method is None:
        raise UsageError("--crest needs --method: gfn2, gfn1, gfn0, gfnff or orca, "
                         "as the person chooses")
    if (args.md_length is not None or args.md_temp is not None) and rt != "dynamics":
        raise UsageError("--md-length and --md-temp work with --crest dynamics")
    if rt == "dynamics" and args.md_length is None:
        raise UsageError("--crest dynamics needs --md-length PS")
    if args.md_length is not None and args.md_length <= 0:
        raise UsageError("--md-length must be positive")
    if args.threads is not None and args.threads < 1:
        raise UsageError("--threads must be at least 1")
    if args.hold is not None and rt in ("protonate", "deprotonate", "tautomerize"):
        raise UsageError(f"--hold cannot be used with --crest {rt}: it changes the atoms")
    orca_flags = (args.orca_cmd, args.orca_input)
    if args.method != "orca" and any(flag is not None for flag in orca_flags):
        raise UsageError("--orca-cmd and --orca-input work with --method orca")
    orca_cmd = orca_template = None
    if args.method == "orca":
        if args.orca_input is None:
            raise UsageError("--method orca needs --orca-input: the ORCA ! line")
        if args.solvent is not None:
            raise UsageError("--method orca takes no --solvent: put solvation on the "
                             "--orca-input line, e.g. CPCM(water)")
        if not args.orca_input.strip().startswith("!"):
            raise UsageError('--orca-input must be an ORCA ! line, e.g. "! r2scan-3c"')
        if "\n" in args.orca_input or "\r" in args.orca_input:
            raise UsageError("--orca-input must be one line: CREST passes only a "
                             "template's first line to ORCA")
        try:
            orca_cmd = str(runner.find_orca(args.orca_cmd))
        except runner.RunError as exc:
            raise UsageError(str(exc).replace("--orca PATH", "--orca-cmd PATH")) from None
        orca_template = cresttoml.orca_template_text(args.orca_input)
    point = _requested_point(args, job)
    charge = args.charge if args.charge is not None else (
        job.input.charge if job.input is not None else None)
    mult = args.mult if args.mult is not None else (
        job.input.mult if job.input is not None else None)
    if charge is None or mult is None:
        raise UsageError("the source's charge and multiplicity are not known: "
                         "give --charge and --mult")
    if args.method == "orca" and mult != 1:
        raise UsageError(
            "--method orca needs a closed-shell job, multiplicity 1 (this one is "
            f"{mult}): CREST 3.0.2 gives ORCA the uhf value as the multiplicity")
    hold = None
    if args.hold is not None:
        try:
            hold = selection.parse_ranges(args.hold, len(point.atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
    force = 0.5 if args.hold_force is None else args.hold_force
    threads = args.threads or os.cpu_count() or 1
    md_temp = args.md_temp if args.md_temp is not None else 298.15
    note = f"{job.label} · {describe_point(point) or 'latest'}"
    try:
        written = cresttoml.write_crest_job(
            point.atoms, Path(args.draft), rt, args.method, note, charge, mult,
            threads, solvent=args.solvent, hold=hold, force=force,
            md_length_ps=args.md_length, md_temp_k=md_temp,
            orca_cmd=orca_cmd, orca_template=orca_template)
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    focus = None if args.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(written, _draft_loader(args), focus)
    found = outcome.findings
    command_tokens = commandjob.read_job_file(written.input, "crest") or []
    if args.json:
        _emit_json({
            "job": job.label,
            "point": _point_doc(point),
            "draft": {
                "directory": str(written.directory),
                "program": "crest",
                "command": command_tokens,
                "hold": None if hold is None else {"atoms": sorted(hold), "force": force},
                "check": found.document(),
                "focus_queued": outcome.queued,
            },
        })
    else:
        text = [f"wrote CREST job {args.draft}: job.toml, job.xyz "
                f"({len(point.atoms)} atoms) · {rt} · {args.method}"]
        if hold is not None:
            text.append(f"holding atoms {selection.orca_ranges(hold)} ({len(hold)} atoms) "
                        f"with force constant {force:g}: job.xcontrol")
        text += found.lines()
        if outcome.queued:
            text.append(f"queued for the TUI (pid {outcome.tui_pid})")
        sys.stdout.write("\n".join(text) + "\n")
    return _draft_exit(found)


def _total_charge(job: Job) -> tuple:
    """The job's whole-system total charge and multiplicity (D3): the
    `Charge_Total`/`Mult_Total` of a multilayer input's `total` layer, the
    `*` line's otherwise, and `(None, None)` when there is no input."""
    if job.input is None:
        return None, None
    if job.input.multilayer:
        return job.input.layers.get("total", (None, None))
    return job.input.charge, job.input.mult


def _same_system(template: Job, job: Job, atoms) -> None:
    """Refuse a `--like` template that is not the same system as the source
    (D3): the template's size, element order and total charge and
    multiplicity must match the source geometry's."""
    head = f"--like {template.label}"
    n = template.system_atoms()
    if n is None:
        raise UsageError(f"{head}: its system's size is not known")
    if n != len(atoms):
        raise UsageError(f"{head}: its system has {n} atoms and the geometry {len(atoms)}: "
                         "--like takes the input of a job of the same system")
    try:
        own = _requested_point(argparse.Namespace(point=None, step=None, cycle=None),
                               template).atoms
    except UsageError:
        own = None
    if own is not None and len(own) == len(atoms):
        for i, (there, here) in enumerate(zip(own, atoms)):
            if there[0] != here[0]:
                raise UsageError(f"{head}: atom {i} is {there[0]} there and {here[0]} here: "
                                 "--like takes the input of a job of the same system")
    tc, tm = _total_charge(template)
    sc, sm = _total_charge(job)
    if None not in (tc, tm, sc, sm) and (tc, tm) != (sc, sm):
        raise UsageError(f"{head}: its total charge and multiplicity are {tc} {tm} "
                         f"and the source's {sc} {sm}")


# The three scan flags `derive` writes: (dest, ORCA's letter, atoms it takes).
SCAN_KINDS = (("scan_distance", "B", 2), ("scan_angle", "A", 3), ("scan_dihedral", "D", 4))


def _scan_spec(args, point):
    """The scan `derive` writes (D1) as {"kind", "letter", "atoms", "start",
    "end", "steps"}, or None. The start is --scan-from, else the coordinate's
    value in the chosen geometry (measured). Every refusal is before anything
    is written."""
    found = next((k for k in SCAN_KINDS if getattr(args, k[0]) is not None), None)
    if found is None:
        if args.scan_from is not None:
            raise UsageError("--scan-from works with --scan-distance, --scan-angle or "
                             "--scan-dihedral")
        return None
    dest, letter, natoms = found
    flag = "--" + dest.replace("_", "-")
    values = list(getattr(args, dest))
    try:
        atoms = [int(v) for v in values[:natoms]]
        end, steps = float(values[natoms]), int(values[natoms + 1])
    except ValueError:
        raise UsageError(f"{flag}: the atoms and N are whole numbers, END a number") from None
    n = len(point.atoms)
    for a in atoms:
        if not 0 <= a < n:
            raise UsageError(f"atom {a} is out of range: the geometry has {n} atoms (0-{n - 1})")
    if len(set(atoms)) != len(atoms):
        raise UsageError(f"{flag}: an atom is named twice")
    if steps < 2:
        raise UsageError("a scan needs N of at least 2: N counts the points, both ends included")
    start = float(args.scan_from) if args.scan_from is not None else measure(point.atoms, atoms)[1]
    kind = {2: "distance", 3: "angle", 4: "dihedral"}[natoms]
    return {"kind": kind, "letter": letter, "atoms": atoms, "start": start,
            "end": end, "steps": steps}


def _written_run_types(args, template) -> set:
    """The run types of the `!` line a draft will carry: `--keywords` when
    given, the source input's own otherwise. Shared by the relaxed-scan and
    `displace --draft` optimizer checks."""
    if args.keywords is not None:
        line = args.keywords.strip()
        run_types = parse_input(line if line.startswith("!") else f"! {line}").run_types
    else:
        run_types = template.input.run_types if template.input is not None else []
    return {r.lower() for r in run_types}


def _scan_needs_an_optimizer(args, template) -> None:
    """Refuse a scan whose written `!` line runs no optimizer (D2): ORCA reads
    `%geom Scan` only in an optimization, so a scan derived from a frequency
    job without --keywords would not scan."""
    if not _written_run_types(args, template) & OPTIMIZER_RUN_TYPES:
        raise UsageError("a relaxed scan needs an optimization on the ! line (Opt, TightOpt, "
                         "OptTS, ...): pass --keywords with one")


@_with_job
def cmd_derive(args, job: Job) -> int:
    """Write a NEW job from one of the job's geometries (D6): the source
    input's text with its `!` lines optionally replaced by --keywords and its
    geometry replaced by the requested point's. It is checked like
    `orcamon check` and shown in the person's TUI; a check error exits 1 but
    keeps the files. Every refusal (an existing directory, a `%coords`
    source, an unreadable input) leaves nothing behind.

    With `--replace` (D15) the source job's own seed is overwritten instead:
    it needs an explicit `--yes`, refuses a job that may still be running,
    keeps the old input and geometry as `.bak` (the first `.bak` is never
    replaced) and names the `--rerun` the old output needs.

    `--inhess HJOB` (D17) starts the written job from HJOB's finished Hessian:
    its `inhess Read`/`InHessName` lines go into the input's `%geom` block and
    its `Calc_Hess` line goes, both for a draft and for a replace. HJOB must
    have a `<stem>.hess`; nothing is written without it.

    `--qm-atoms`, `--add-qm` and `--remove-qm` (D5) rewrite the atoms of the
    input's existing `QMAtoms { }` list; an input without one is refused. A
    changed list warns that the `*` line's charge and multiplicity are the QM
    region's and must be checked again.

    `--like JOB` (D2, D3) takes the new job's input from JOB, a job of the
    same system -- e.g. a multilayer job's `%qmmm` block for a single-layer
    job's geometry: its `!` lines (unless `--keywords`), its blocks and its
    `*` line's charge and multiplicity, with the source's geometry. JOB's
    leading comments are not copied, and a JOB of another system (size,
    element order, total charge or multiplicity) is refused before a
    directory exists. It works with `--draft` only.

    With `--crest RUNTYPE` (D7-D10) the new job is CREST's own input file
    instead: `job.toml` and `job.xyz`, with the person's method, solvent and
    runtype, and, with `--hold`, a `$constrain` file holding the chosen
    atoms' shape."""
    if args.crest is not None:
        return _derive_command_job(args, job)
    crest_only = (args.method is not None or args.solvent is not None
                  or args.threads is not None or args.charge is not None
                  or args.mult is not None or args.md_length is not None
                  or args.md_temp is not None or args.orca_cmd is not None
                  or args.orca_input is not None)
    if args.hold is not None or args.hold_force is not None:
        raise UsageError("--hold works with --crest")
    if crest_only:
        raise UsageError("--method, --solvent, --threads, --charge, --mult, "
                         "--md-length, --md-temp and the --orca options work with --crest")
    if (args.irc_steps is not None or args.irc_step_size is not None) and not args.irc:
        raise UsageError("--irc-steps and --irc-step-size work with --irc")
    _orca_only(job, "derive")
    inhess = None
    inhess_doc = None
    if args.inhess:
        inhess, inhess_doc = _seed_hessian(args, args.inhess)
    point = _requested_point(args, job)
    template = job
    if args.like is not None:
        if args.replace:
            raise UsageError("--like writes a new job: use it with --draft, not --replace")
        try:
            template = _load(args, args.like)
        except ResolveError as exc:
            raise UsageError(str(exc)) from None
        _orca_only(template, "derive --like")
        _same_system(template, job, point.atoms)
    scan = _scan_spec(args, point)
    if args.single_point:
        if args.replace:
            raise UsageError("--single-point writes a new draft: use it with --draft, "
                             "not --replace")
        if args.irc:
            raise UsageError("--single-point and --irc do not combine")
        if inhess is not None:
            raise UsageError("--single-point and --inhess do not combine")
        if scan is not None:
            raise UsageError("--single-point and a --scan-* do not combine")
    removed: list[str] = []
    if scan is not None:
        if inhess is not None:
            raise UsageError("--inhess and a --scan-* do not combine: a relaxed scan is "
                             "driven by the model Hessian")
        _scan_needs_an_optimizer(args, template)
        removed = draft.opt_hessian_lines(template.inp_path.read_text(errors="replace"))
        scan["removed"] = removed
    scan_tuple = None if scan is None else (scan["letter"], scan["atoms"], scan["start"],
                                            scan["end"], scan["steps"])
    scan_lines = [] if scan is None else [
        f"scan       {scan['kind']} {scan['atoms']} = {scan['start']:.4f} -> {scan['end']:g}, "
        f"{scan['steps']} steps"]
    if removed:
        scan_lines.append(f"removed    {', '.join(removed)}: a relaxed scan is driven by "
                          "the model Hessian")
    irc = None
    irc_doc = None
    irc_lines: list[str] = []
    if args.irc:
        if args.replace:
            raise UsageError("--irc writes a new draft: use it with --draft, not --replace")
        if inhess is not None:
            raise UsageError("--irc and --inhess both set a starting Hessian: use one")
        if scan is not None:
            raise UsageError("--irc and a --scan-* do not combine")
        if "irc" not in _written_run_types(args, template):
            raise UsageError("an IRC job needs IRC on the ! line: pass --keywords with IRC")
        hess = job.state.path / f"{job.state.stem}.hess"
        if not hess.is_file():
            raise UsageError(f"{job.label} has no {hess.name}: an IRC reads a finished Hessian")
        steps = 1 if args.irc_steps is None else args.irc_steps
        step_size = 0.1 if args.irc_step_size is None else args.irc_step_size
        if steps < 1:
            raise UsageError(f"--irc-steps must be at least 1, got {steps}")
        if not math.isfinite(step_size) or step_size <= 0:
            raise UsageError(f"--irc-step-size must be positive, got {step_size:g}")
        irc = (hess, steps, step_size)
        irc_doc = {"steps": steps, "step_size": step_size, "hessian": hess.name}
        irc_lines = [f"IRC        {steps} step(s) each direction, reads {hess.name}, "
                     f"initial displacement {step_size:g}"]
    after = None
    qm_doc = None
    qm_lines: list[str] = []
    if args.qm_atoms is not None or args.add_qm is not None or args.remove_qm is not None:
        before = qm_atoms(template.inp_path.read_text(errors="replace"))
        if before is None:
            raise UsageError("the input has no QMAtoms { } list to change: "
                             "take a multilayer job's input with derive --like JOB")
        spec = next(value for value in (args.qm_atoms, args.add_qm, args.remove_qm)
                    if value is not None)
        try:
            chosen = selection.parse_ranges(spec, len(point.atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        if args.qm_atoms is not None:
            after = chosen
        elif args.add_qm is not None:
            after = before | chosen
        else:
            after = before - chosen
        qm_doc = {"before": sorted(before), "after": sorted(after)}
        qm_lines = [f"QMAtoms {len(before)} -> {len(after)} atoms: "
                    f"{selection.orca_ranges(after)}"]
        if after != before:
            charge = "?" if template.input is None or template.input.charge is None \
                else template.input.charge
            mult = "?" if template.input is None or template.input.mult is None \
                else template.input.mult
            qm_lines.append(f"warning: the * line's charge {charge} and multiplicity {mult} "
                            "are the QM region's; QMAtoms changed, so check them")
    if args.replace:
        if not args.yes:
            raise UsageError("--replace overwrites the seed; pass --yes only after "
                             "the person agreed")
        _refuse_if_running(job, "--replace rewrites")
        note = f"{job.label} · {describe_point(point) or 'latest'}"
        try:
            written = draft.write_replace(job, point.atoms, note, keywords=args.keywords,
                                          inhess=inhess, qm_atoms=after, scan=scan_tuple)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        # A replaced seed queues nothing today, and that stays (D5).
        outcome = draft.finish_draft(written, _draft_loader(args), None)
        found = outcome.findings
        has_out = job.out_path.exists()
        if args.json:
            _emit_json({
                "job": job.label,
                "point": _point_doc(point),
                "scan": scan,
                "replace": {
                    "input": str(written.input),
                    "geometry": None if written.geometry is None else str(written.geometry),
                    "backups": [str(b) for b in written.backups],
                    "warnings": written.warnings,
                    "inhess": inhess_doc,
                    "qm_atoms": qm_doc,
                    "check": found.document(),
                    "next": _rerun_hint(job) if has_out else None,
                },
            })
        else:
            text = [f"replaced {job.inp_path.name} "
                    f"(backup {written.backups[0].name}); {len(point.atoms)} atoms"]
            text += qm_lines
            text += scan_lines
            text += [f"warning: {w}" for w in written.warnings]
            text += found.lines()
            if has_out:
                text.append(
                    f"the old {job.out_path.name} still describes the previous run: "
                    f"{_rerun_hint(job)} keeps it as {job.state.stem}.out.N "
                    f"and starts this one")
            sys.stdout.write("\n".join(text) + "\n")
        return _draft_exit(found)
    if os.path.exists(args.draft):
        raise UsageError(f"{args.draft} exists: a draft never goes into an existing directory")
    note = f"{job.label} · {describe_point(point) or 'latest'}"
    if template is not job:
        note += f" · input of {template.label}"
    try:
        written = draft.write_draft(template, point.atoms, Path(args.draft), note,
                                    keywords=args.keywords, inhess=inhess, qm_atoms=after,
                                    keep_header=template is job, scan=scan_tuple, irc=irc,
                                    single_point=args.single_point)
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    focus = None if args.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(written, _draft_loader(args), focus)
    found = outcome.findings
    if args.json:
        _emit_json({
            "job": job.label,
            "point": _point_doc(point),
            "scan": scan,
            "draft": {
                "directory": str(written.directory),
                "input": str(written.input),
                "warnings": written.warnings,
                "inhess": inhess_doc,
                "qm_atoms": qm_doc,
                **({"irc": irc_doc} if irc_doc is not None else {}),
                **({"single_point": True} if args.single_point else {}),
                "check": found.document(),
                "focus_queued": outcome.queued,
            },
        })
    else:
        text = [f"wrote draft {args.draft}: {written.input.name}, "
                f"{written.geometry.name} ({len(point.atoms)} atoms)"]
        if template is not job:
            text.append(f"input of {template.label}, geometry of {job.label} · "
                        f"{describe_point(point) or 'latest'}")
        text += qm_lines
        text += scan_lines
        text += irc_lines
        if args.single_point:
            text.append("single point: the %geom, %irc and %neb blocks were dropped")
        text += [f"warning: {w}" for w in written.warnings]
        text += found.lines()
        if outcome.queued:
            text.append(f"queued for the TUI (pid {outcome.tui_pid})")
        sys.stdout.write("\n".join(text) + "\n")
    return _draft_exit(found)


# --- new --------------------------------------------------------------------


def cmd_new(args) -> int:
    """Write a NEW checked, not-run job from a structure file (D9): an
    `.xyz`, `.mol` or `.sdf` (V2000, its first record) becomes `<stem>.xyz`
    plus `<stem>.inp` with the keywords line given. Charge and multiplicity
    are required -- orcamon does not guess them -- and the new job is checked
    like `orcamon check` and shown in the person's TUI unless --no-focus."""
    suffix = Path(args.file).suffix.lower()
    if suffix not in (".xyz", ".mol", ".sdf"):
        return _error(f"{args.file}: orcamon new reads .xyz, .mol and .sdf files")
    source = Path(args.file)
    atoms = read_xyz(source) if suffix == ".xyz" else read_molfile(source)
    if not atoms:
        return _error(f"no atoms in {args.file}")
    try:
        written = draft.write_new(atoms, Path(args.draft), str(args.file),
                                  args.keywords, args.charge, args.mult, args.stem)
    except draft.DraftError as exc:
        return _error(str(exc))
    focus = None if args.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(written, _draft_loader(args), focus)
    found = outcome.findings
    if args.json:
        _emit_json({
            "source": str(args.file),
            "draft": {
                "directory": str(written.directory),
                "input": str(written.input),
                "geometry": str(written.geometry),
                "atoms": len(atoms),
                "check": found.document(),
                "focus_queued": outcome.queued,
            },
        })
    else:
        text = [f"wrote job {args.draft}: {written.input.name}, "
                f"{written.geometry.name} ({len(atoms)} atoms)"]
        text += found.lines()
        if outcome.queued:
            text.append(f"queued for the TUI (pid {outcome.tui_pid})")
        sys.stdout.write("\n".join(text) + "\n")
    return _draft_exit(found)


# --- build ------------------------------------------------------------------


@_with_job
def cmd_build(args, job: Job) -> int:
    """Replace picked atoms and what lies beyond them with a fragment (D4):
    one pick substitutes, two bridge, and the product is written as a checked
    draft job shown in the person's TUI, or as an XYZ with `-o` (D7). Bond
    orders are read from the job's geometry at the job's charge, so an
    unknown charge is refused (D6), as is a multilayer source, whose QMAtoms
    are set afterwards (D8). RDKit is an optional extra (D3): the build
    package is imported here and its absence is a usage error."""
    if args.draft is not None:
        _orca_only(job, "build --draft")
    if job.input is not None and job.input.multilayer:
        raise UsageError("build works on a single-layer job; set QMAtoms afterwards "
                         "with orcamon derive --qm-atoms")
    try:
        from ...build import core
    except ImportError:
        raise UsageError("orcamon build needs RDKit: pip install 'orcamon[build]'") from None
    if args.output is not None and os.path.exists(args.output):
        raise UsageError(f"{args.output} exists: build never writes over a file")
    if args.draft is not None and os.path.exists(args.draft):
        raise UsageError(f"{args.draft} exists: a draft never goes into an existing directory")
    point = _requested_point(args, job)
    if job.input is None or job.input.charge is None:
        raise UsageError("the job's charge is not known: build reads bond orders at the job's charge")
    try:
        built = core.build(point.atoms, job.input.charge, list(args.at), args.fragment)
    except core.BuildError as exc:
        raise UsageError(str(exc)) from None

    n, kept = len(built.atoms), built.kept
    elements = [atom[0] for atom in built.atoms]
    note = (f"{job.label} · {describe_point(point) or 'latest'} · build {args.fragment} "
            f"at {' '.join(map(str, args.at))}")
    lines = [
        "replaced " + ", ".join(
            f"atom {picked}" + (f" (and {removed - 1} beyond it)" if removed > 1 else "")
            for picked, removed in zip(args.at, built.removed)) + f" with {args.fragment}",
        f"formula {built.formula[0]} -> {built.formula[1]}, "
        f"charge {built.charge[0]} -> {built.charge[1]}",
        "new bonds " + ", ".join(f"{a}-{b} {elements[a]}-{elements[b]} {distance:.2f} Å"
                                 for a, b, distance in built.new_bonds),
    ]
    if built.fit is not None:
        lines.append(f"fit onto the sites {built.fit:.2f} Å")
    distance, first, second = built.contact
    lines.append(f"closest new contact {distance:.2f} Å "
                 f"({elements[first]}{first}-{elements[second]}{second})")
    if distance < 1.5:
        lines.append("warning: a new atom is closer than 1.5 Å to another")
    lines.append(f"kept atoms 0-{kept - 1} keep their order; new atoms {kept}-{n - 1}")

    doc = {
        "job": job.label,
        "point": _point_doc(point),
        "build": {
            "picks": list(args.at),
            "fragment": args.fragment,
            "atoms": n,
            "kept": kept,
            "new": [kept, n - 1],
            "removed": list(built.removed),
            "formula": [built.formula[0], built.formula[1]],
            "charge": [built.charge[0], built.charge[1]],
            "new_bonds": [{"atoms": [a, b], "distance": round(d, 3)}
                          for a, b, d in built.new_bonds],
            "fit": None if built.fit is None else round(built.fit, 3),
            "contact": {"atoms": [first, second], "distance": round(distance, 3)},
            "output": None,
            "check": None,
            "focus_queued": False,
        },
    }

    if args.output is not None:
        try:
            with open(args.output, "w") as f:
                f.write(draft.xyz_text(built.atoms, note))
        except OSError as exc:
            raise UsageError(f"cannot write {args.output}: {exc}") from None
        doc["build"]["output"] = str(args.output)
        head = f"wrote {args.output} ({n} atoms: {kept} kept, {n - kept} new)"
        if args.json:
            _emit_json(doc)
        else:
            sys.stdout.write("\n".join([head, *lines]) + "\n")
        return EXIT_OK

    try:
        written = draft.write_draft(job, built.atoms, Path(args.draft), note,
                                    whole_system=False, charge=built.charge[1])
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    focus = None if args.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(written, _draft_loader(args), focus)
    found = outcome.findings
    doc["build"]["output"] = str(written.directory)
    doc["build"]["check"] = found.document()
    doc["build"]["focus_queued"] = outcome.queued
    text = [f"wrote draft {args.draft}: {written.input.name}, {written.geometry.name} "
            f"({n} atoms: {kept} kept, {n - kept} new)", *lines]
    text += [f"warning: {warning}" for warning in written.warnings]
    text += found.lines()
    if outcome.queued:
        text.append(f"queued for the TUI (pid {outcome.tui_pid})")
    if args.json:
        _emit_json(doc)
    else:
        sys.stdout.write("\n".join(text) + "\n")
    return _draft_exit(found)


# --- check ------------------------------------------------------------------


@_with_job
def cmd_check(args, job: Job) -> int:
    """What in the input would fail or mislead before it runs (D6): the
    geometry the atom checks need, the whole system's electron count against
    its multiplicity, every atom number the input names, this machine's CPUs
    and memory, and an output a re-run would overwrite. An xtb or CREST job
    is checked from its job file instead (D1): the same geometry and electron
    checks, plus the constraint file and the geometry format the command
    names. Exit 1 on an error; a warning is not one, because the program
    would still start."""
    path = commandjob.job_file(job.state.path, job.state.stem, job.state.program)
    if job.state.program in ("xtb", "crest") and path.is_file():
        result = commandjob.check_command_job(job)
    else:
        _orca_only(job, "check")
        if job.input is None:
            raise UsageError(f"no readable input: {job.inp_path}")
        result = inputcheck.check_input(job)
    xtb = _external_xtb(args, job)
    if args.json:
        doc = {
            "job": job.label, "atoms": result.atoms, "electrons": result.electrons,
            "charge": result.charge, "mult": result.mult,
            "seed_hessian_displacements": result.seed_hessian_displacements,
            "final_hessian_displacements": result.final_hessian_displacements,
            **result.document(),
        }
        if xtb is not None:
            doc["external_xtb"] = xtb
        _emit_json(doc)
        return EXIT_JOB_BAD if result.errors else EXIT_OK
    for line in result.lines():
        print(line)
    if xtb is not None:
        print(_external_xtb_text(xtb))
    return EXIT_JOB_BAD if result.errors else EXIT_OK


# --- connectivity -----------------------------------------------------------


@_with_job
def cmd_connectivity(args, job: Job) -> int:
    """The bonds a run formed and broke (D3), from the first geometry the
    output printed -- what ORCA started from, not the input file it
    overwrites (D7) -- to the geometry asked for. On an IRC or NEB,
    `--point N` compares the TS (image 0) with point N instead."""
    if args.point is not None:
        first_point = _path_point(job, 0)
        last_point = _requested_point(args, job, whole_system=False)
        before_atoms, after_atoms = first_point.atoms, last_point.atoms
        first_name, last_name = first_point.label, last_point.label
        first_error = first_name
    else:
        if not job.state.start_atoms:
            raise UsageError("this output has printed no geometry yet: nothing to compare")
        before_atoms = job.state.start_atoms
        last_point = _requested_point(args, job, whole_system=False)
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
    if bo is None and args.point is None:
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
    # D11: every six-ring both geometries still hold whose chair reading moved.
    shape = rings.shape_changes(before_atoms, after_atoms)

    def chair(is_a_chair: bool) -> str:
        return "chair" if is_a_chair else "not a chair"

    if args.json:
        def changes(items):
            return [{"atoms": [a, b], "elements": [before_atoms[a][0], before_atoms[b][0]],
                     "before": round(d0, 3), "after": round(d1, 3)}
                    for a, b, d0, d1 in items]

        def orders(items):
            return [{"atoms": [i, j], "elements": [bo_point.atoms[i][0], bo_point.atoms[j][0]],
                     "distance": round(d, 3), "order": round(o, 4)}
                    for i, j, d, o, kind in items]

        doc = {"job": job.label, "from": first_name, "to": last_name, "bonds": n,
               "formed": changes(formed), "broken": changes(broken),
               "bond_orders": None if bo is None else {
                   "source": bo.source, "point": where,
                   "weak": orders([row for row in found if row[4] == "weak"]),
                   "partial": orders([row for row in found if row[4] == "partial"]),
               },
               "rings": [{"atoms": list(ring), "before": chair(was), "after": chair(now)}
                         for ring, was, now in shape]}
        if args.list:
            doc["current"] = [
                {"atoms": [i, j], "elements": [after_atoms[i][0], after_atoms[j][0]],
                 "distance": round(math.dist(after_atoms[i][1:], after_atoms[j][1:]), 3)}
                for i, j in edit.bonded_pairs(after_atoms)]
        _emit_json(doc)
        return _job_exit(job)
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
                     f"({selection.formula(before_atoms, ring)}): {chair(was)} -> {chair(now)}")
    if args.list:
        lines.append(f"current bonds ({n}):")
        lines += [f"bond  {i} {after_atoms[i][0]}-{j} {after_atoms[j][0]}  "
                  f"{math.dist(after_atoms[i][1:], after_atoms[j][1:]):.3f} Å"
                  for i, j in edit.bonded_pairs(after_atoms)]
    lines.append("bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), "
                 "1.0 Å between hydrogens")
    sys.stdout.write("\n".join(lines) + "\n")
    return _job_exit(job)


# --- run --------------------------------------------------------------------


def _first_free_output(out_path: Path, stem: str) -> int:
    """The first free `<stem>.out.N` (D3): the keepsake name a rerun leaves
    the old output under is itself never overwritten."""
    n = 1
    while out_path.with_name(f"{stem}.out.{n}").exists():
        n += 1
    return n


@_with_job
def cmd_run(args, job: Job) -> int:
    """Start ORCA, xtb or CREST on this machine (D3, D4, D6). Every refusal
    comes before anything is written, so the job's directory is untouched
    unless the run actually starts: a login node, no binary, a job already
    running, an input with errors, `nprocs` above 1 with no `mpirun`, or an
    output that is already there. An xtb or CREST job is started from the
    command its job file holds (D1). `--rerun` keeps the old output as
    `<stem>.out.N`; `--dry-run` makes every check and starts nothing. The
    process is detached from this shell, and a program that dies within
    `--settle` seconds is reported with its output's tail: exit 1, or exit 0
    when it exited 0 and the job then reads `finished` (D3)."""
    program = job.state.program
    stem = job.state.stem
    tokens = None
    if program != "orca":
        # The job file is the command `run` starts; without one there is
        # nothing to run (D1, D6).
        tokens = commandjob.read_job_file(
            commandjob.job_file(job.state.path, stem, program), program)
        if tokens is None:
            if program == "crest":
                raise UsageError(f"{job.label} has no {stem}.toml job file: "
                                 f"write one with orcamon derive --crest RUNTYPE")
            raise UsageError(f"{job.label} has no {stem}.xtb job file: orcamon writes "
                             f"no xtb jobs; orcamon derive --crest ancopt writes a "
                             f"CREST optimization")
    env_source, env_keys, env = _run_environment(args)
    if not args.local:
        login = runner.slurm_login_node()
        if login is not None:
            raise UsageError(login)
    try:
        if program == "orca":
            binary = runner.find_orca(args.orca)
        else:
            binary = runner.find_program(program, getattr(args, program))
    except runner.RunError as exc:
        raise UsageError(str(exc)) from None
    if program == "orca":
        running = ((job.liveness is not None and (job.liveness.alive is True
                                                  or job.liveness.queued))
                   or runner.driver_pids(job.state.path, stem))
    else:
        # An xtb or CREST run has no driver: its own process on the job's
        # coordinate file is the run (D6).
        running = ((job.liveness is not None and (job.liveness.alive is True
                                                  or job.liveness.queued))
                   or runner.program_pids(job.state.path, program, tokens[1]))
    if running:
        raise UsageError(f"{job.label} is already running: orcamon stop it first, "
                         "if the person asks")
    if program == "orca":
        if job.input is None:
            raise UsageError(f"no readable input: {job.inp_path}")
        result = inputcheck.check_input(job)
    else:
        result = commandjob.check_command_job(job)
    for finding in result.errors:
        print(f"error: {finding.message}")
    if result.errors:
        n = len(result.errors)
        raise UsageError(f"the input has {n} error{'s' if n != 1 else ''}: "
                         f"fix them before running (orcamon check {job.label})")
    warnings = [f for f in result.warnings if f.code != "output_exists"]
    if program == "orca":
        nprocs = job.input.nprocs or 1
        if nprocs > 1 and shutil.which("mpirun") is None:
            raise UsageError(f"nprocs {nprocs} needs mpirun on PATH: "
                             "ORCA runs its parallel modules through it")

    # ORCA's output is its log path; an xtb or CREST run always writes
    # `<stem>.out`, whether or not discovery has found a log for it yet (D1).
    out = job.out_path if program == "orca" else job.state.path / f"{stem}.out"
    free = previous = None
    if out.exists():
        free = _first_free_output(out, stem)
        if not args.rerun:
            raise UsageError(f"{stem}.out exists: --rerun moves it to "
                             f"{stem}.out.{free} and runs again")
        previous = str(out.with_name(f"{stem}.out.{free}"))

    doc = {
        "job": job.label, "dry_run": bool(args.dry_run),
        "orca": str(binary) if program == "orca" else None,
        "program": program, "binary": str(binary),
        "output": str(out), "previous_output": previous,
        "env_file": str(env_source) if env_keys is not None else None,
        "env_keys": env_keys or [],
        "pid": None, "exited": None, "tail": [],
        "warnings": [{"code": f.code, "message": f.message} for f in warnings],
        "focus_queued": False,
    }
    if not args.json:
        for finding in warnings:
            print(f"warning: {finding.message}")

    if args.dry_run:
        if args.json:
            _emit_json(doc)
        else:
            if env_keys is not None:
                keys = ", ".join(env_keys) if env_keys else "no keys"
                print(f"env file: {env_source} (keys: {keys})")
            else:
                print(f"env file: none (looked for {env_source})")
            if previous is not None:
                print(f"would move {stem}.out to {stem}.out.{free}")
            if program == "orca":
                print(f"would start: {binary} {stem}.inp in {job.state.path}")
            else:
                print(f"would start: {binary} {shlex.join(tokens[1:])} "
                      f"in {job.state.path}")
        return EXIT_OK

    if previous is not None:
        os.replace(out, previous)

    if program == "orca":
        pid, code, tail = runner.start_orca(binary, job.state.path, stem,
                                            args.settle, env=env)
    else:
        pid, code, tail = runner.start_program(binary, job.state.path, stem,
                                               tokens, args.settle, env=env)
    doc["tail"] = tail
    if code is not None:
        doc["exited"] = code
        name = "ORCA" if program == "orca" else program
        if code == 0:
            # A program that finished well inside the watch window left a job
            # that reads FINISHED: that is a success, not an early exit (D3).
            # A reload that cannot resolve the job falls through to today's
            # refusal; a different job (a directory holding two) is not this
            # run's result either.
            try:
                done = _load(args, str(out))
            except (UsageError, ResolveError):
                done = None
            if (done is not None and done.label == job.label
                    and done.status is Status.FINISHED):
                if args.json:
                    _emit_json(doc)
                else:
                    for line in tail:
                        print(line)
                    print(f"{name} finished within {args.settle:g} s: "
                          f"orcamon show {job.label} has the result")
                return EXIT_OK
        if args.json:
            _emit_json(doc)
        else:
            for line in tail:
                print(line)
        print(f"orcamon: {name} exited with status {code} within {args.settle:g} s; "
              "the output's last lines are above", file=sys.stderr)
        return EXIT_JOB_BAD

    doc["pid"] = pid
    runner.write_pidfile(job.state.path, stem, pid, program)
    if not args.json:
        if program == "orca":
            print(f"started {job.label}: pid {pid}, {binary} {stem}.inp, output {out}")
        else:
            print(f"started {job.label}: pid {pid}, "
                  f"{binary} {shlex.join(tokens[1:])}, output {out}")
    if not args.no_focus:
        view = steer.current_view()
        if view is not None:
            file = (job.inp_path if program == "orca" else job.file).resolve()
            if file.is_relative_to(Path(view["root"])):
                steer.write_focus(view, file)
                doc["focus_queued"] = True
                if not args.json:
                    print(f"queued for the TUI (pid {view['pid']})")
    if args.json:
        _emit_json(doc)
    return EXIT_OK


# --- stop -------------------------------------------------------------------


@_with_job
def cmd_stop(args, job: Job) -> int:
    """End a job's ORCA, xtb or CREST run on this machine (D6, D7): the
    `orca` driver running that job's input, or the `xtb`/`crest` processes
    on the coordinate file its command names, and their whole process trees,
    and nothing else -- SIGTERM to all of them, then SIGKILL to whatever
    outlives `--grace` seconds. A job SLURM runs is refused with the
    `scancel` command to use instead: its processes are not on this node for
    `stop` to find."""
    program = job.state.program
    stem = job.state.stem
    if job.liveness is not None and job.liveness.source == "slurm" and job.liveness.sched_id:
        raise UsageError(f"{job.label} runs under SLURM as job {job.liveness.sched_id}: "
                         f"stop it with scancel {job.liveness.sched_id}")
    if program == "orca":
        roots = runner.driver_pids(job.state.path, stem)
        if not roots:
            raise UsageError(f"{job.label} is not running: no ORCA in {job.state.path} "
                             f"names {stem}.inp")
    else:
        # An xtb or CREST job file names the coordinate file directly; a run
        # found from its log alone says it in the log, and one whose first
        # output is not written yet keeps the fixed name `run` writes (D6).
        tokens = commandjob.read_job_file(
            commandjob.job_file(job.state.path, stem, program), program)
        coordinate = tokens[1] if tokens is not None else (
            getattr(job.state, "coordinate_file", None) or "job.xyz")
        roots = runner.program_pids(job.state.path, program, coordinate)
        if not roots:
            raise UsageError(f"{job.label} is not running: no {program} in "
                             f"{job.state.path} runs {coordinate}")
    try:
        terminated, killed = runner.stop_tree(roots, args.grace)
    except runner.RunError as exc:
        raise UsageError(str(exc)) from None
    if args.json:
        _emit_json({"job": job.label, "terminated": terminated, "killed": killed})
        return EXIT_OK
    n = len(terminated)
    print(f"stopped {job.label}: SIGTERM to {n} process{'es' if n != 1 else ''} "
          f"({', '.join(map(str, terminated))})")
    if killed:
        m = len(killed)
        print(f"SIGKILL to {m} that outlived {args.grace:g} s "
              f"({', '.join(map(str, killed))})")
    return EXIT_OK


# --- clean ------------------------------------------------------------------


@_with_job
def cmd_clean(args, job: Job) -> int:
    """Delete the job's own scratch files (D9): the displaced-gradient,
    cosmo, gbw and tmp files directly in its directory, never `<stem>.gbw`,
    the final wavefunction a restart reads, and never its input, output,
    Hessian, geometry or another job's files. `--dry-run` names what would go
    and removes nothing; without `--yes` nothing is removed at all. A job
    that may still be running is refused even for `--dry-run`, so the answer
    is the same either way."""
    _orca_only(job, "clean")
    if not args.scratch:
        raise UsageError("clean removes only --scratch files; pass --scratch")
    _refuse_if_running(job, "clean touches")
    files = inventory.scratch_files(job.state.path, job.state.stem)
    total = sum(path.stat().st_size for path in files)
    n = len(files)
    doc = {"job": job.label, "removed": n, "bytes": total,
           "dry_run": bool(args.dry_run), "files": [path.name for path in files]}
    if args.dry_run:
        if args.json:
            _emit_json(doc)
        else:
            print(f"would remove {n} file(s), {inventory.human_bytes(total)}")
        return EXIT_OK
    if not args.yes:
        return _error("refusing to delete without --yes (use --dry-run to see what it would remove)")
    for path in files:
        path.unlink()
    if args.json:
        _emit_json(doc)
    else:
        print(f"removed {n} file(s), {inventory.human_bytes(total)}")
    return EXIT_OK


# --- connect ----------------------------------------------------------------


def cmd_connect(args) -> int:
    """Open the shared ssh connection a remote root uses (D5), so a password
    or a second factor is typed once in a terminal and later calls reuse it.
    `--check` only says whether it is already open, and never opens one."""
    host = args.host
    if args.check:
        if remote.connected(host):
            print(f"connected to {host}")
            return EXIT_OK
        return _error(f"no open connection to {host}: run `orcamon connect {host}` in a terminal")
    code = remote.connect(host, interactive=sys.stdin.isatty())
    if code == 0:
        print(f"connected to {host}: orcamon reuses this connection for "
              f"{remote.CONTROL_PERSIST} after its last use")
        return EXIT_OK
    return _error(f"could not connect to {host} (ssh exit {code})")


# --- view -------------------------------------------------------------------


def _no_tui() -> str:
    """The refusal `view` (and, later, `focus`) use when no TUI is live on
    this host (D4)."""
    return (f"no orcamon TUI is running for this user on {steer.host_name()}; "
            "ask the person to start `orcamon tui`")


def cmd_view(args) -> int:
    """What the person's orcamon TUI shows: the job, the geometry and the
    number of atoms in it, the atoms they picked with their elements and the
    measurement between them, and the ready `orcamon measure` and `orcamon
    geom` commands for exactly that geometry."""
    doc = steer.current_view()
    if doc is None:
        return _error(_no_tui())
    age = max(0.0, time.time() - doc.get("updated_unix_s", time.time()))
    if args.json:
        _emit_json({**doc, "age_s": round(age, 1)})
        return EXIT_OK
    out = Out(args.max_lines)
    where = doc["root"]
    mirror = remote.Mirror.containing(doc["root"])
    if mirror is not None:
        where = f"{mirror.spec} (mirrored at {doc['root']})"
    out(f"TUI pid {doc['pid']} on {doc['host']}, watching {where}, "
        f"last change {format_age(age)} ago")
    job = doc.get("job")
    if job is None:
        out("job        none")
        out.flush()
        return EXIT_OK
    out(f"{'job':<11}{job['label']}")
    out(f"{'file':<11}{job['file']}")
    geometry = doc.get("geometry") or {}
    shown = geometry.get("shown", "latest")
    following = geometry.get("following")
    out(f"{'geometry':<11}{shown} "
        f"({'following the job' if following else 'scrubbed'})")
    if doc.get("atoms_shown"):
        out(f"{'atoms':<11}{doc['atoms_shown']} in this geometry")
    mode = doc.get("mode")
    if mode is not None:
        out(f"{'mode':<11}{mode['index']} ({mode['cm1']:.1f} cm-1)")
    picks = doc.get("selection") or []
    measurement = doc.get("measurement")
    if measurement is not None:
        picked = measurement_text(measurement["kind"], picks, measurement["value"])
    elif picks:
        picked = " ".join(str(i) for i in picks)
    else:
        picked = "none"
    out(f"{'selection':<11}{picked}")
    if doc.get("selection_atoms"):
        out(f"{'elements':<11}"
            + "-".join(a.get("element") or "?" for a in doc["selection_atoms"]))
    # GS6: the person's group and the ready `orcamon select` command for it
    # (D11, D12). An older document has neither key and prints as before.
    group = doc.get("group")
    if group:
        out(f"{'group':<11}{len(group)} atom{'s' if len(group) != 1 else ''} "
            f"{selection.orca_ranges(group)}")
    # DE5: the pick's problem, a draft the TUI is previewing, and the edit
    # command for it. An older document has none of the keys and prints
    # exactly as before.
    if doc.get("selection_note"):
        out(f"{'note':<11}{doc['selection_note']}")
    draft = doc.get("draft")
    if draft is not None:
        out(f"{'draft':<11}{draft['action']}, in the TUI, not written")
    # PF6/D8: the pending QM-region change `G` made and the ready `orcamon
    # derive` command that writes it. An older document has neither key and
    # prints exactly as before.
    qm_change = doc.get("qm_change")
    if qm_change:
        before, after = qm_change.get("before") or [], qm_change.get("after") or []
        out(f"{'QM region':<11}{len(before)} -> {len(after)} atoms "
            f"{selection.orca_ranges(after)}, in the TUI, not written")
    if doc.get("as_edit"):
        out(f"{'as edit':<11}{doc['as_edit']}")
    if doc.get("as_build"):
        out(f"{'as build':<11}{doc['as_build']}")
    if doc.get("as_derive"):
        out(f"{'as derive':<11}{doc['as_derive']}")
    if doc.get("as_select"):
        out(f"{'as select':<11}{doc['as_select']}")
    if doc.get("as_measure"):
        out(f"{'as measure':<11}{doc['as_measure']}")
    # A provisional geometry (ADR 0008) has no command: the document's `as_*`
    # values are all None for it, and the geometry line already says why.
    if doc.get("as_xyz"):
        out(f"{'as XYZ':<11}{doc['as_xyz']}")
    out.flush()
    return EXIT_OK


# --- focus ------------------------------------------------------------------


FOCUS_POLL_S = 0.1


@_with_job
def cmd_focus(args, job: Job) -> int:
    """Put a job in front of the person: their TUI jumps to it with the named
    atoms ringed and measured and a mode animated, and waits up to --timeout
    for it to take the request (D1, D9). The geometry, the atoms and the mode
    are checked against the job first, so a bad request never reaches the
    person's screen."""
    view = steer.current_view()
    if view is None:
        raise UsageError(_no_tui())
    asked = [name for name in ("point", "step", "cycle") if getattr(args, name) is not None]
    if len(asked) > 1:
        raise UsageError("focus takes one of --point, --step or --cycle")
    point = _requested_point(args, job)
    try:
        atoms = parse_atom_list(args.atoms or "", len(point.atoms))
    except ValueError as exc:
        raise UsageError(str(exc)) from None
    try:
        group = (sorted(selection.parse_ranges(args.group, len(point.atoms)))
                 if args.group is not None else None)
    except ValueError as exc:
        raise UsageError(str(exc)) from None
    if args.mode is not None:
        from ...core import vibrations

        if job.state.frequencies is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        if vibrations.find_mode(job.state, args.mode) is None:
            raise UsageError(f"no mode {args.mode} in this job; {vibrations.available_text(job.state)}")
    pid = view["pid"]
    file = job.file.resolve()
    tui_root = Path(view["root"])
    if not file.is_relative_to(tui_root):
        raise UsageError(f"the TUI (pid {pid}) watches {tui_root}; {file} is outside it")

    request_id = steer.write_focus(view, file, atoms=atoms, point=args.point, step=args.step,
                                   cycle=args.cycle, mode=args.mode, group=group)
    document = {"tui_pid": pid, "request": request_id, "taken": False, "ok": None, "message": None}
    if args.timeout <= 0:
        if args.json:
            _emit_json(document)
        else:
            print(f"queued for the TUI (pid {pid}); `orcamon view` shows what it took")
        return EXIT_OK

    deadline = time.monotonic() + args.timeout
    taken = None
    while True:
        doc = steer.read_json(steer.view_path(pid))
        focus = doc.get("focus") if doc is not None else None
        if isinstance(focus, dict) and focus.get("id") == request_id:
            taken = focus
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(FOCUS_POLL_S)
    if taken is None:
        if args.json:
            _emit_json(document)
            return EXIT_TIMEOUT
        print(f"orcamon: the TUI (pid {pid}) has not taken the request within "
              f"{args.timeout:g} s; it stays queued", file=sys.stderr)
        return EXIT_TIMEOUT
    document.update(taken=True, ok=bool(taken.get("ok")), message=taken.get("message"))
    if args.json:
        _emit_json(document)
        return EXIT_OK if document["ok"] else EXIT_USAGE
    if document["ok"]:
        print(f"{document['message']} in the TUI (pid {pid})")
        return EXIT_OK
    return _error(f"the TUI (pid {pid}) could not show it: {document['message']}")


# --- snapshot ---------------------------------------------------------------

# The renderer holds about 40 bytes of buffer per pixel, so an unchecked
# `--size 100000x100000` asked for some 400 GB and died in a MemoryError
# traceback instead of a usage error. 4096 a side is ~670 MB at worst.
SNAPSHOT_MAX_SIDE = 4096


@_with_job
def cmd_snapshot(args, job: Job) -> int:
    """Render a job's latest geometry (or the geometry file it wrote) to a
    PNG, using the same renderer the TUI's pixel panes use. With --mode, the
    geometry is displaced along one mode's own pattern instead."""
    state = job.state
    if args.point is not None:
        if args.mode is not None:
            raise UsageError("--point cannot be combined with --mode")
        point = _path_point(job, args.point)
    else:
        point, _asked = _find_point(state, None, None)
        if job.file_geometry is not None and (point is None or job.geometry_is_partial()):
            point = job.file_geometry
        if point is None or not point.atoms:
            raise UsageError("no geometry to draw")
    match = re.fullmatch(r"(\d+)x(\d+)", args.size)
    if not match:
        raise UsageError(f"bad --size {args.size!r}: use WxH (e.g. 900x750)")
    size = (int(match.group(1)), int(match.group(2)))
    if not all(1 <= side <= SNAPSHOT_MAX_SIDE for side in size):
        raise UsageError(f"bad --size {args.size!r}: each side must be 1 to {SNAPSHOT_MAX_SIDE} pixels")
    atoms = point.atoms
    qm_atom_indices = job.qm_region()
    if args.mode is not None:
        from ...core import vibrations

        if state.frequencies is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        mode = vibrations.find_mode(state, args.mode)
        if mode is None:
            raise UsageError(f"no mode {args.mode} in this job; {vibrations.available_text(state)}")
        # The pane's geometry may not be the Hessian's -- a multilayer `.out`
        # prints only its QM block -- so the mode is drawn on the structure
        # that holds it, or refused rather than moved against the wrong atoms.
        candidates = [point.atoms] + vibrations.alternate_geometries(job)
        chosen = vibrations.mode_geometry(candidates, state.qm_atom_indices, mode)
        if chosen is None:
            raise UsageError(f"no geometry in this job holds mode {args.mode} "
                             f"({len(mode.vector) // 3} atoms)")
        atoms, qm_atom_indices = chosen
        offs = vibrations.offsets(atoms, qm_atom_indices, mode)
        if offs is None:
            raise UsageError(f"no geometry in this job holds mode {args.mode} "
                             f"({len(mode.vector) // 3} atoms)")
        atoms = vibrations.displaced(atoms, offs, math.sin(math.radians(args.phase)))
    # The renderer is the `images` extra, and the CLI must run without it, so
    # the import is here and not at module level.
    try:
        from ...tui import geometry_render
    except ImportError:
        print("snapshot needs the images extra: pip install 'orcamon[images]'", file=sys.stderr)
        return EXIT_USAGE
    view = View(elev=args.elev, azim=args.azim, representation=args.representation,
                fog=not args.no_fog, see_through=args.see_through,
                show_distances=args.distances, show_labels=not args.no_labels)
    image = geometry_render.render(
        atoms, view, qm_atom_indices=qm_atom_indices, size_px=size,
    )
    try:
        with open(args.output, "wb") as f:
            f.write(geometry_render.frame_png(image))
    except OSError as exc:
        raise UsageError(f"cannot write {args.output}: {exc}")
    source = describe_point(point) or "latest geometry"
    mode_text = f", mode {args.mode} at {args.phase:g} deg" if args.mode is not None else ""
    print(f"{args.output}: {size[0]}x{size[1]}, {len(atoms)} atoms, {source}{mode_text}")
    return _job_exit(job)


# --- freqs ------------------------------------------------------------------


@_with_job
def cmd_freqs(args, job: Job) -> int:
    freqs = job.state.frequencies
    if args.mode is not None:
        from ...core import vibrations

        if freqs is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        mode = vibrations.find_mode(job.state, args.mode)
        if mode is None:
            raise UsageError(f"no mode {args.mode} in this job; {vibrations.available_text(job.state)}")
        top = 8 if args.top is None else args.top
        # The same geometry choice as `snapshot --mode`: the pane's structure
        # may not be the Hessian's (a multilayer `.out` prints only its QM
        # block), so the mode is described on the one that holds it, or
        # refused rather than ranked against the wrong atoms.
        point, _asked = _find_point(job.state, None, None)
        if point is None and job.file_geometry is not None:
            point = job.file_geometry
        candidates = ([point.atoms] if point is not None else []) + vibrations.alternate_geometries(job)
        chosen = vibrations.mode_geometry(candidates, job.state.qm_atom_indices, mode)
        if chosen is None:
            raise UsageError(f"no geometry in this job holds mode {args.mode} "
                             f"({len(mode.vector) // 3} atoms)")
        atoms, qm_atom_indices = chosen
        rows = vibrations.participation(atoms, qm_atom_indices, mode, top)
        if rows is None:
            raise UsageError(f"no geometry in this job holds mode {args.mode} "
                             f"({len(mode.vector) // 3} atoms)")
        if args.json:
            _emit_json({"job": job.label, "mode": {
                "index": mode.index, "cm1": mode.cm1,
                "atoms": [{"atom": atom, "element": element, "relative": round(relative, 4)}
                          for atom, element, relative in rows],
            }})
            return _job_exit(job)
        out = Out(args.max_lines)
        out(f"mode {mode.index}  {mode.cm1:.2f} cm-1 "
            f"({'imaginary' if mode.cm1 < 0 else 'real'}), drawn on {len(atoms)} atoms")
        out(f"{'atom':>6}  {'el':<2}  {'relative':>8}")
        for atom, element, relative in rows:
            out(f"{atom:>6}  {element:<2}  {relative:>8.2f}")
        out("relative: each atom's displacement in this mode over the largest one's")
        out.flush()
        return _job_exit(job)
    if args.top is not None:
        raise UsageError("--top needs --mode")
    if freqs is None:
        if args.json:
            _emit_json({"job": job.label, "n_modes": None, "imaginary": None, "lowest_real": None})
        else:
            print("no frequency block yet")
        return _job_exit(job)
    imaginary = [(i, f) for i, f in enumerate(freqs) if f < 0]
    real = sorted(((i, f) for i, f in enumerate(freqs) if f > 0), key=lambda m: m[1])[: max(0, args.lowest)]
    if args.json:
        _emit_json({
            "job": job.label, "n_modes": len(freqs),
            "imaginary": [{"mode": i, "cm1": f} for i, f in imaginary],
            "lowest_real": [{"mode": i, "cm1": f} for i, f in real],
        })
        return _job_exit(job)
    out = Out(args.max_lines)
    zero = sum(1 for f in freqs if f == 0)
    out(f"{len(freqs)} modes ({zero} zero, {len(imaginary)} imaginary)")
    if imaginary:
        out("imaginary:")
        for i, f in imaginary:
            out(f"  mode {i:>4}  {f:>10.2f} cm-1")
    else:
        out("imaginary: none")
    if real:
        out(f"lowest {len(real)} real:")
        for i, f in real:
            out(f"  mode {i:>4}  {f:>10.2f} cm-1")
    out.flush()
    return _job_exit(job)


# --- displace ---------------------------------------------------------------


@_with_job
def cmd_displace(args, job: Job) -> int:
    """Write the geometry moved along one normal mode of the job's final
    Hessian to stdout as XYZ. The printed vector is un-weighted (`D/sqrt(m)`),
    scaled so the largest-moving atom travels `--amplitude`, and signed by
    `--direction`; a mode that fits no structure is refused.

    With `--draft DIR` a new checked job is written instead: `DIR/<stem>.inp`
    (the source's input, its geometry line pointing at the displaced
    `DIR/<stem>.xyz`) and the displaced `DIR/<stem>.xyz`, ready for
    `orcamon run`. `--keywords` replaces the `!` lines; the written line must
    run an optimizer, so a draft that only recomputes a frequency is refused
    before anything is written. `--inhess HJOB` seeds the draft's optimisation
    from HJOB's finished `<stem>.hess`: its `inhess Read`/`InHessName` lines go
    into the input's `%geom` block and its own `Calc_Hess`/`inhess` lines go;
    HJOB must have a `<stem>.hess`, and nothing is written without it. The
    draft is checked like `orcamon check` and shown in the person's TUI unless
    `--no-focus`; a check error exits 1 but keeps the files."""
    if not math.isfinite(args.amplitude) or args.amplitude <= 0.0:
        raise UsageError(f"--amplitude must be positive, got {args.amplitude:g}")
    if args.output is not None and os.path.exists(args.output):
        raise UsageError(f"{args.output} exists: orcamon displace never overwrites a file")
    if args.inhess is not None and args.draft is None:
        raise UsageError("--inhess needs --draft: it seeds the drafted job's optimisation")
    from ...core import vibrations

    state = job.state
    if state.frequencies is None:
        raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
    mode = vibrations.find_mode(state, args.mode)
    if mode is None:
        raise UsageError(f"no mode {args.mode} in this job; {vibrations.available_text(state)}")
    point = _requested_point(args, job)
    # The pane's geometry may not be the Hessian's -- a multilayer `.out`
    # prints only its QM block -- so the mode is displaced on the structure
    # that holds it, or refused rather than applied to the wrong atoms.
    candidates = [point.atoms] + vibrations.alternate_geometries(job)
    chosen = vibrations.mode_geometry(candidates, state.qm_atom_indices, mode)
    if chosen is None:
        raise UsageError(f"no geometry in this job holds mode {args.mode} "
                         f"({len(mode.vector) // 3} atoms)")
    atoms, qm_atom_indices = chosen
    sign = 1.0 if args.direction == "+" else -1.0
    offs = vibrations.displacement(atoms, qm_atom_indices, mode, args.amplitude, sign)
    if offs is None:
        raise UsageError(f"mode {args.mode} moves nothing")
    moved = vibrations.displaced(atoms, offs, 1.0)
    comment = (f"{job.label} · {describe_point(point) or 'latest'} · "
               f"mode {mode.index} ({mode.cm1:.2f} cm-1) · "
               f"direction {args.direction} · amplitude {args.amplitude:g} Å")
    if args.draft is not None:
        if not _written_run_types(args, job) & OPTIMIZER_RUN_TYPES:
            raise UsageError("a displaced job needs an optimization on the ! line "
                             "(Opt, TightOpt, OptTS, ...): pass --keywords with one")
        inhess = None
        inhess_doc = None
        if args.inhess is not None:
            inhess, inhess_doc = _seed_hessian(args, args.inhess)
        try:
            written = draft.write_draft(job, moved, Path(args.draft), comment,
                                        keywords=args.keywords, inhess=inhess)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        focus = None if args.no_focus else draft.FocusIntent()
        outcome = draft.finish_draft(written, _draft_loader(args), focus)
        found = outcome.findings
        if args.json:
            _emit_json({
                "job": job.label,
                "point": _point_doc(point),
                "mode": {"index": mode.index, "cm1": mode.cm1},
                "direction": args.direction,
                "amplitude": args.amplitude,
                "atoms": [[el, x, y, z] for el, x, y, z in moved],
                "written": str(written.geometry),
                "draft": {
                    "directory": str(written.directory),
                    "input": str(written.input),
                    "warnings": written.warnings,
                    "inhess": inhess_doc,
                    "check": found.document(),
                    "focus_queued": outcome.queued,
                },
            })
        else:
            text = [f"wrote draft {args.draft}: {written.input.name}, "
                    f"{written.geometry.name} ({len(moved)} atoms)"]
            text += [f"warning: {w}" for w in written.warnings]
            text += found.lines()
            if outcome.queued:
                text.append(f"queued for the TUI (pid {outcome.tui_pid})")
            sys.stdout.write("\n".join(text) + "\n")
        return _draft_exit(found)
    if args.output is not None:
        try:
            with open(args.output, "w") as f:
                f.write(draft.xyz_text(moved, comment))
        except OSError as exc:
            raise UsageError(f"cannot write {args.output}: {exc}") from None
    if args.json:
        _emit_json({
            "job": job.label,
            "point": _point_doc(point),
            "mode": {"index": mode.index, "cm1": mode.cm1},
            "direction": args.direction,
            "amplitude": args.amplitude,
            "atoms": [[el, x, y, z] for el, x, y, z in moved],
            "written": args.output,
        })
    elif args.output is not None:
        sys.stdout.write(f"wrote {args.output} ({len(moved)} atoms)\n")
    else:
        sys.stdout.write(draft.xyz_text(moved, comment))
    return _job_exit(job)


# --- input ------------------------------------------------------------------

def _crest_input(args, job: Job, doc: dict, source: str, name: str | None = None) -> int:
    """`input` for a CREST TOML job (D11).

    The runtype, the `[[calculation.level]]` methods and solvent, the spin,
    the threads and the coordinate file come from CREST's own file, or from
    the copy CREST echoed into its log when the run has one (D11). `source`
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

    if args.json:
        _emit_json({"job": job.label, "crest": {
            "runtype": rt, "label": label, "methods": methods,
            "charge": inp.charge, "uhf": inp.mult - 1, "solvent": solvent,
            "threads": threads, "input": doc["input"],
            "input_ensemble": ensemble, "constraints": constraints,
            "freeze": freeze, "source": source,
        }})
        return _job_exit(job)

    from ...core.orca_input import describe_spin
    out = Out(args.max_lines)
    origin = name if name is not None else "the run's log"
    out(f"{job.label}  ({origin})")
    out(f"runtype    {rt}  ({label})")
    out(f"method     {' · '.join(inp.keywords)}")
    level = cresttoml.orca_level(doc)
    if level is not None:
        cmd = level.get("orca_cmd")
        if isinstance(cmd, str) and cmd:
            out(f"orca cmd   {cmd}")
        else:
            out("orca cmd   orca, from PATH (no orca_cmd)")
        line = cresttoml.orca_line(job.state.path, level)
        out(f"orca line  {line}" if line is not None else "orca line  not read")
        template = level.get("orca_template")
        if isinstance(template, str):
            out(f"template   {template}")
    out(f"spin       {describe_spin(inp.charge, inp.mult)}")
    if threads is not None:
        out(f"threads    {threads}")
    out(f"input      {doc['input']}")
    if ensemble is not None:
        out(f"ensemble   {ensemble}")
    if constraints is not None:
        out(f"held       {constraints}")
    if freeze is not None:
        out(f"frozen     {freeze}")
    if "length_ps" in dynamics and "temp" in dynamics:
        out(f"dynamics   {dynamics['length_ps']} ps at {dynamics['temp']} K")
    out.flush()
    return _job_exit(job)


@_with_job
def cmd_input(args, job: Job) -> int:
    if job.state.program == "crest":
        doc = (cresttoml.parse(job.state.toml_text)
               if job.state.toml_text is not None else None)
        if doc is not None:
            return _crest_input(args, job, doc, "log")
        path = commandjob.job_file(job.state.path, job.state.stem, job.state.program)
        if path.suffix == ".toml":
            doc = cresttoml.read(path)
            if doc is not None:
                return _crest_input(args, job, doc, "file", path.name)
    _orca_only(job, "input")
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
        "regions": {name: atoms for name, atoms in inp.region_groups},
        "constraints": inp.constraints,
        "hessian": inp.initial_hessian,
        "basis_reported": job.state.basis,
    }
    if args.json:
        _emit_json({"job": job.label, "input": doc})
        return _job_exit(job)
    from ...core.orca_input import describe_spin
    out = Out(args.max_lines)
    out(f"{job.label}  ({job.inp_path.name})")
    out(f"run types  {' '.join(inp.run_types) or 'SP (none named)'}")
    out(f"method     {inp.method or '-'}")
    out(f"spin       {describe_spin(inp.charge, inp.mult)}" + ("   (the QM region)" if inp.multilayer else ""))
    if inp.multilayer:
        for name, (c, m) in inp.layers.items():
            out(f"  {name:<8} {describe_spin(c, m)}")
        if "total" not in inp.layers:
            out("  total    not set")
    if inp.solvation:
        model, solvent = inp.solvation["model"], inp.solvation["solvent"]
        out(f"solvation  {model}({solvent})" if solvent else f"solvation  {model}")
    if inp.region_groups:
        out("regions    " + " · ".join(
            f"{name} {len(atoms)}" for name, atoms in inp.region_groups))
    if inp.constraints:
        for atoms in inp.constraints:
            out(f"frozen     {len(atoms)} atom{'' if len(atoms) == 1 else 's'}: "
                f"{','.join(str(a) for a in atoms)}")
    if inp.initial_hessian:
        hess = inp.initial_hessian
        if hess["kind"] == "inhess":
            line = f"hessian    inhess {hess['mode']}"
            if hess["file"]:
                line += f' "{hess["file"]}"'
            out(line)
        else:
            out(f"hessian    Calc_Hess {'true' if hess['value'] else 'false'}")
    coords = inp.coords_kind or "-"
    if inp.coords_file:
        coords += f" {inp.coords_file}"
    out(f"coords     {coords}")
    if inp.nprocs or inp.maxcore_mb:
        out(f"resources  {inp.nprocs or '?'} procs, {inp.maxcore_mb or '?'} MB/core")
    if job.state.basis:
        out(f"basis      {job.state.basis}   (as ORCA reported it)")
    out.flush()
    return _job_exit(job)


@_with_job
def cmd_notes(args, job: Job) -> int:
    """The input's own leading comment block (D3): what its author wrote
    about the job (mechanism, atom roles, seed lineage) before its first
    keyword."""
    _orca_only(job, "notes")
    try:
        text = job.inp_path.read_text(errors="replace")
    except OSError:
        raise UsageError(f"no readable input: {job.inp_path}") from None
    notes = leading_notes(text)
    if args.json:
        _emit_json({"job": job.label, "input": job.inp_path.name, "notes": notes})
        return _job_exit(job)
    out = Out(args.max_lines)
    out(notes if notes else f"{job.inp_path.name}: no leading notes")
    out.flush()
    return _job_exit(job)


# --- errors -----------------------------------------------------------------


_ERRORS_RE = re.compile(f"{_CRASH_RE.pattern}|{_QM2_ERROR_RE.pattern}")


def scan_errors(path: Path, context: int, keep: int = ERRORS_SHOWN) -> tuple[list[dict], int, int]:
    """Every crash-marker and QM2-error line in the file, read in bounded
    chunks with a ring buffer for the lines before each match. Returns the
    first `keep` crash matches followed by QM2 matches up to `keep` in all,
    the crash count and the QM2-error count. Memory stays bounded on an
    85 MB output: one chunk, `context` lines behind, the kept matches."""
    before: deque = deque(maxlen=max(0, context))
    crashes: list[dict] = []
    qm2: list[dict] = []
    open_after: list[dict] = []
    n_crash = n_qm2 = 0
    line_no = 0

    def take(line: str) -> None:
        nonlocal n_crash, n_qm2
        for m in open_after:
            m["after"].append(line)
        open_after[:] = [m for m in open_after if len(m["after"]) < context]
        if _ERRORS_RE.search(line):
            kind = "crash" if _CRASH_RE.search(line) else "qm2"
            match = {"line": line_no, "kind": kind, "text": line, "before": list(before), "after": []}
            if kind == "crash":
                n_crash += 1
                target = crashes
            else:
                n_qm2 += 1
                target = qm2
            if len(target) < keep:
                target.append(match)
                if context:
                    open_after.append(match)
        before.append(line)

    with open(path, "rb") as f:
        carry = b""
        while True:
            block = f.read(READ_CHUNK_BYTES)
            if not block:
                break
            data = carry + block
            cut = data.rfind(b"\n")
            if cut == -1:
                carry = data
                continue
            text = data[: cut + 1].decode("utf-8", errors="replace")
            carry = data[cut + 1 :]
            lines = text.split("\n")[:-1]
            if not open_after and not _ERRORS_RE.search(text):
                # Nothing here: only the ring buffer needs the chunk's end.
                line_no += len(lines)
                before.extend(lines[-context:] if context else [])
                continue
            for line in lines:
                line_no += 1
                take(line)
        if carry:
            line_no += 1
            take(carry.decode("utf-8", errors="replace"))
    shown = crashes + qm2[: max(0, keep - len(crashes))]
    return shown, n_crash, n_qm2


@_with_job
def cmd_errors(args, job: Job) -> int:
    _orca_only(job, "errors")
    if job.out_path is None:
        raise UsageError(f"no log found for {job.label}")
    if not job.out_path.exists():
        raise UsageError(f"no output yet: {job.out_path}")
    matches, n_crash, n_qm2 = scan_errors(job.out_path, max(0, args.context))
    if args.json:
        _emit_json({"job": job.label, "crash_count": n_crash, "qm2_error_count": n_qm2, "matches": matches})
        return _job_exit(job)
    out = Out(args.max_lines)
    out(f"{n_crash} error line{'s' if n_crash != 1 else ''}, {n_qm2} QM2 error{'s' if n_qm2 != 1 else ''}"
        f" in {job.out_path.name}")
    for m in matches:
        out(f"--- line {m['line']} ({m['kind']})")
        for line in m["before"]:
            out(f"  {line}")
        out(f"> {m['text']}")
        for line in m["after"]:
            out(f"  {line}")
    hidden = n_crash + n_qm2 - len(matches)
    if hidden > 0:
        out(f"({hidden} further matches not shown)")
    out.flush()
    return _job_exit(job)


# --- tail -------------------------------------------------------------------


def last_lines(path: Path, n: int, block: int = 65536) -> list[str]:
    """The last `n` complete-or-not lines of a file, read backwards in blocks
    so an 85 MB output costs a few reads."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        end = f.tell()
        data = b""
        pos = end
        while pos > 0 and data.count(b"\n") <= n:
            step = min(block, pos)
            pos -= step
            f.seek(pos)
            data = f.read(step) + data
    lines = data.decode("utf-8", errors="replace").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines[-n:] if n else []


def grep_lines(path: Path, rx: "re.Pattern[str]", keep: int) -> list[str]:
    """Every line of `path` matching `rx`, streamed in bounded chunks, the
    last `keep` of them. Bounded memory: one chunk plus the kept lines."""
    kept: deque = deque(maxlen=keep)
    with open(path, "rb") as f:
        carry = b""
        while True:
            block = f.read(READ_CHUNK_BYTES)
            if not block:
                break
            data = carry + block
            cut = data.rfind(b"\n")
            if cut == -1:
                carry = data
                continue
            text = data[: cut + 1].decode("utf-8", errors="replace")
            carry = data[cut + 1 :]
            for line in text.split("\n")[:-1]:
                if rx.search(line):
                    kept.append(line)
        if carry:
            line = carry.decode("utf-8", errors="replace")
            if rx.search(line):
                kept.append(line)
    return list(kept)


@_with_job
def cmd_tail(args, job: Job) -> int:
    if job.out_path is None:
        raise UsageError(f"no log found for {job.label}")
    if not job.out_path.exists():
        raise UsageError(f"no output yet: {job.out_path}")
    n = max(0, min(args.n, TAIL_CAP))
    if args.grep:
        try:
            rx = re.compile(args.grep)
        except re.error as exc:
            raise UsageError(f"bad --grep pattern: {exc}") from None
        lines = grep_lines(job.out_path, rx, n) if n else []
    else:
        lines = last_lines(job.out_path, n)
    if args.json:
        _emit_json({"job": job.label, "lines": lines})
    elif lines:
        sys.stdout.write("\n".join(lines) + "\n")
    return _job_exit(job)


# --- wait -------------------------------------------------------------------


_COND_RE = re.compile(r"^(done|finished|change|attention|(cycle|step)>=(\d+))$")


def _condition(text: str):
    """COND -> a predicate over (job, report, first report seen)."""
    m = _COND_RE.match(text.replace(" ", ""))
    if not m:
        raise UsageError(f"bad --until {text!r}: done, finished, change, attention, cycle>=N or step>=N")
    name = m.group(1)
    done = {Status.FINISHED.value, Status.FAILED.value, Status.STOPPED.value}
    if name == "done":
        return lambda r, first: r.status in done
    if name == "finished":
        return lambda r, first: r.status == Status.FINISHED.value
    if name == "change":
        return lambda r, first: (r.status != first.status
                                 or bool(set(r.flag_codes) - set(first.flag_codes)))
    if name == "attention":
        return lambda r, first: bool(r.attention)
    n = int(m.group(3))
    if m.group(2) == "cycle":
        return lambda r, first: (r.cycle or 0) >= n
    return lambda r, first: (r.scan_step or 0) >= n


def cmd_wait(args) -> int:
    try:
        met = _condition(args.until)
    except UsageError as exc:
        return _error(str(exc))
    root = _root(args)
    try:
        refs = [resolve(a, root) for a in args.job]
    except ResolveError as exc:
        return _error(str(exc))

    probe = _probe(args)
    jobs = [Job.from_ref(ref, root) for ref in refs]
    use_cache = not args.no_cache
    if use_cache:
        for job in jobs:
            cache.restore(job.state)
    first: dict[int, JobReport] = {}
    deadline = time.monotonic() + max(0.0, args.timeout)
    mirror = getattr(args, "mirror", None)
    sync_failed = False

    def poll() -> tuple[list[JobReport], list[int]]:
        # One liveness snapshot per poll; each Job is kept across polls, so a
        # poll reads only the bytes appended since the last. A remote root is
        # synced on every poll, so a wait sees the append it is waiting for.
        nonlocal sync_failed
        if mirror is not None:
            try:
                mirror.sync()
            except remote.RemoteError as exc:
                if not sync_failed:
                    print(f"orcamon: sync failed ({exc}); retrying", file=sys.stderr)
                    sync_failed = True
        snapshot = probe.snapshot([job.state.path for job in jobs])
        now = time.time()
        reports = []
        for i, job in enumerate(jobs):
            job.refresh(lookup(snapshot, probe, job.state.path, job.state.stem,
                               program=job.state.program), now=now,
                        quiet_after=args.quiet_after)
            r = build_report(job, now=now)
            first.setdefault(i, r)
            reports.append(r)
        return reports, [i for i, r in enumerate(reports) if met(r, first[i])]

    previous = _on_sigterm_interrupt()
    try:
        while True:
            reports, hits = poll()
            if (args.all_jobs and len(hits) == len(jobs)) or (not args.all_jobs and hits):
                return _wait_done(args, jobs, reports, hits, use_cache)
            left = deadline - time.monotonic()
            if left <= 0:
                return _wait_timeout(args, jobs, reports, use_cache,
                                     [first[i] for i in range(len(jobs))])
            # The last sleep is cut short so the final poll lands on the
            # deadline rather than an interval past it.
            time.sleep(min(max(0.01, args.interval), left))
    finally:
        _restore_sigterm(previous)


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


def _on_sigterm_interrupt():
    """SIGTERM (a tool's own timeout, `timeout(1)`) ends a wait the way
    Ctrl-C does -- exit 130, no traceback. Only the main thread may set a
    handler; elsewhere (a test's thread) this is a no-op."""
    try:
        return signal.signal(signal.SIGTERM, _raise_interrupt)
    except ValueError:
        return None


def _restore_sigterm(previous) -> None:
    if previous is not None:
        try:
            signal.signal(signal.SIGTERM, previous)
        except ValueError:
            pass


def _save_all(jobs, use_cache) -> None:
    if use_cache:
        for job in jobs:
            cache.save(job.state)


def _wait_done(args, jobs, reports, hits, use_cache) -> int:
    _save_all(jobs, use_cache)
    code = EXIT_JOB_BAD if any(reports[i].status in BAD for i in hits) else EXIT_OK
    if args.json:
        _emit_json({"until": args.until, "met": [jobs[i].label for i in hits],
                    "jobs": [reports[i].to_dict() for i in hits]})
        return code
    out = Out(args.max_lines)
    for i in hits:
        out(f"{jobs[i].label}: met --until {args.until} ({reports[i].status})")
    for i in hits:
        out("")
        out(render_plain(reports[i]))
    out.flush()
    return code


def _wait_moved(first: JobReport, last: JobReport) -> str:
    """What moved between the first and the last poll of a wait: the
    progress `ls` shows, and a numerical Hessian's gradient count."""
    parts = []
    before, after = _progress(first), _progress(last)
    if before != after:
        parts.append(f"{before} -> {after}")
    if last.hessian_total is not None and (first.hessian_done or 0) != (last.hessian_done or 0):
        parts.append(f"Hessian {first.hessian_done or 0} -> {last.hessian_done or 0}/"
                     f"{last.hessian_total} gradients")
    return "; ".join(parts) or "no new cycle, step or Hessian gradient"


def _wait_timeout(args, jobs, reports, use_cache, firsts) -> int:
    _save_all(jobs, use_cache)
    if args.json:
        _emit_json({"until": args.until, "met": [], "timed_out": True,
                    "jobs": [r.to_dict() for r in reports]})
        return EXIT_TIMEOUT
    out = Out(args.max_lines)
    out(f"timed out after {args.timeout:g} s waiting for --until {args.until}")
    for first, r in zip(firsts, reports):
        out(f"  {r.status:<9} {_progress(r):<14} {r.label}"
            + (f" · phase {r.phase}" if r.phase else ""))
        out(f"    during the wait: {_wait_moved(first, r)}")
    out.flush()
    return EXIT_TIMEOUT



def add_commands(sub) -> None:
    """The parser blocks of the commands not yet moved, in today's order."""
    def add(name, help_, example, func):
        p = sub.add_parser(name, help=help_, description=f"{help_}\n\nexample: {example}",
                           formatter_class=Formatter)
        _common(p, suppress=True)
        p.set_defaults(func=func, example=example)
        return p

    p = add("energies", "the energy of every geometry, or of every scan step", "orcamon energies scan", cmd_energies)
    _job(p)
    p.add_argument("--last", type=int, metavar="N",
                   help="rows to show (default: 50 for an optimization, every step for a scan)")
    _output(p)

    p = add("barrier", "the reaction's barrier between two endpoints and their transition state",
            "orcamon barrier ts rc pc", cmd_barrier)
    p.add_argument("ts", metavar="TS", help="the transition-state job (a finished single point)")
    p.add_argument("rc", metavar="RC", help="the reactant-complex job (a finished single point)")
    p.add_argument("pc", metavar="PC", help="the product-complex job (a finished single point)")
    p.add_argument("--ts-freq", metavar="JOB",
                   help="the transition state's geometry-tier Freq job; give all three "
                        "--*-freq for the free-energy barrier")
    p.add_argument("--rc-freq", metavar="JOB", help="the reactant complex's geometry-tier Freq job")
    p.add_argument("--pc-freq", metavar="JOB", help="the product complex's geometry-tier Freq job")
    p.add_argument("--temperature", type=float, metavar="K",
                   help="the temperature for the free-energy barrier when a frequency job "
                        "computed several (default: their one common temperature)")
    _output(p)

    p = add("geom", "a geometry as XYZ: the latest, or a given cycle or scan step", "orcamon geom opt/ts --cycle 12 > ts12.xyz", cmd_geom)
    _job(p)
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--region", choices=("all", "qm"), default="all",
                   help="qm: only a multilayer job's high-level (QM1) atoms (default: all)")
    p.add_argument("--atoms", metavar="SPEC",
                   help="only these atoms, by ORCA's 0-based numbers and inclusive ranges "
                        "(e.g. 0:12,15); with --region qm, those of them in the QM region")
    _output(p, lines=False)

    p = add("measure", "the distance, angle or dihedral between 2 to 4 atoms of a geometry",
            "orcamon measure opt/ts 12 15", cmd_measure)
    _job(p)
    p.add_argument("atoms", nargs="*", type=int, metavar="ATOM",
                   help="ORCA's atom numbers, 0-based as the TUI labels them: 2 give a distance, "
                        "3 an angle, 4 a dihedral")
    p.add_argument("--group", action="append", default=[], metavar="SPEC",
                   help="one measurement of 2 to 4 comma-separated atoms instead of ATOM; "
                        "repeat it to measure several at once")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    _output(p, lines=False)

    p = add("compare", "compare two geometries: the RMSD and the atoms that moved most",
            "orcamon compare opt/ts opt/product", cmd_compare)
    p.add_argument("a", metavar="A", help="the first job")
    p.add_argument("b", metavar="B", help="the second job")
    p.add_argument("--a-cycle", type=int, metavar="C", help="optimization cycle of A")
    p.add_argument("--a-step", type=int, metavar="S", help="scan step of A (its last cycle unless --a-cycle)")
    p.add_argument("--a-point", type=int, metavar="N", help=f"a path point of A: {POINT_HELP}")
    p.add_argument("--b-cycle", type=int, metavar="C", help="optimization cycle of B")
    p.add_argument("--b-step", type=int, metavar="S", help="scan step of B (its last cycle unless --b-cycle)")
    p.add_argument("--b-point", type=int, metavar="N", help=f"a path point of B: {POINT_HELP}")
    p.add_argument("--top", type=int, default=8, metavar="K",
                   help="show at most K moved atoms (default: %(default)s)")
    _output(p)

    p = add("select", "a group of atoms found by walking the bonds: a molecule, one side of a bond, a ring, or everything near",
            "orcamon select opt/ts --atoms 42 --molecule", cmd_select)
    _job(p)
    p.set_defaults(steps=[])
    p.add_argument("--atoms", action=_Step, metavar="SPEC",
                   help="add these atoms: ORCA's 0-based numbers and inclusive ranges, e.g. 0:12,15")
    p.add_argument("--name", action=_Step, metavar="NAME", help="add a saved selection")
    p.add_argument("--input", action=_Step, nargs=0, help="add the input's QMAtoms")
    p.add_argument("--subtract", action=_Step, metavar="SPEC", help="remove these atoms")
    p.add_argument("--molecule", action=_Step, nargs=0,
                   help="add every atom bonded to a selected one, through any path")
    p.add_argument("--grow", action=_Step, type=int, metavar="N", help="add the atoms within N bonds")
    p.add_argument("--shrink", action=_Step, type=int, metavar="N",
                   help="remove the outer layer N times")
    p.add_argument("--side", action=_Step, nargs=2, type=int, metavar=("I", "J"),
                   help="add J's side of the bond I-J")
    p.add_argument("--ring", action=_Step, type=int, metavar="ATOM",
                   help="add the smallest ring through ATOM")
    p.add_argument("--ring-system", action=_Step, type=int, metavar="ATOM",
                   help="add ATOM's fused ring system")
    p.add_argument("--within", action=_Step, type=float, metavar="R",
                   help="add every atom within R Å of a selected one")
    p.add_argument("--within-molecules", action=_Step, type=float, metavar="R",
                   help="add every molecule with an atom within R Å of a selected one")
    p.add_argument("--hydrogens", action=_Step, nargs=0,
                   help="add the hydrogens bonded to selected atoms")
    p.add_argument("--clean-cuts", action=_Step, nargs=0,
                   help="grow until every cut bond is a single C-C bond outside a ring of up "
                        "to 8 atoms")
    p.add_argument("--invert", action=_Step, nargs=0, help="select every other atom")
    p.add_argument("--cut", action="append", nargs=2, type=int, dest="cuts", default=[],
                   metavar=("I", "J"), help="never cross the bond I-J (repeatable)")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--save", metavar="NAME", help="save the result under NAME for this job")
    p.add_argument("--list", action="store_true", help="list this job's saved selections")
    p.add_argument("--delete", metavar="NAME", help="delete the saved selection NAME")
    _output(p)

    p = add("edit", "write a changed copy of a geometry: rotate a bond, set a distance, an angle "
                    "or a dihedral, or move a group",
            "orcamon edit opt/ts --rotate-bond 12 15 60 -o rotated.xyz", cmd_edit)
    _job(p)
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--rotate-bond", nargs=3, metavar=("I", "J", "DEG"),
                      help="turn the bond I-J: every dihedral across it grows by DEG degrees")
    what.add_argument("--set-dihedral", nargs=5, metavar=("A", "B", "C", "D", "DEG"),
                      help="turn the bond B-C until the dihedral A-B-C-D is DEG degrees")
    what.add_argument("--set-angle", nargs=4, metavar=("A", "B", "C", "DEG"),
                      help="turn one arm of the angle A-B-C about the vertex B until the angle is DEG degrees")
    what.add_argument("--set-distance", nargs=3, metavar=("I", "J", "ANGSTROM"),
                      help="move one side along I-J until they are ANGSTROM apart")
    what.add_argument("--move-group", metavar="SPEC",
                      help="move these atoms as one rigid body: ORCA's 0-based numbers and "
                           "inclusive ranges, e.g. 12:30")
    p.add_argument("--away-from", metavar="SPEC",
                   help="with --move-group: the atoms whose centre the group moves away from "
                        "(a group, or one atom)")
    p.add_argument("--by", type=float, metavar="ANGSTROM",
                   help="with --move-group: how far to move; negative moves toward")
    p.add_argument("--until-clear", type=float, metavar="ANGSTROM",
                   help="with --move-group: move until no atom of the group is closer than "
                        "this to the rest")
    out = p.add_mutually_exclusive_group(required=True)
    out.add_argument("-o", "--output", metavar="FILE",
                     help="the XYZ file to write; an existing file is refused")
    out.add_argument("--draft", metavar="DIR",
                     help="write a new job instead: DIR/<stem>.inp (the job's input, its geometry "
                          "line pointing at the new XYZ) and DIR/<stem>.xyz; check it and show it "
                          "in the TUI")
    out.add_argument("--replace", action="store_true",
                     help="replace the source job's geometry in place (needs --yes)")
    p.add_argument("--no-focus", action="store_true",
                   help="with --draft: do not show the draft in the person's TUI")
    p.add_argument("--yes", action="store_true",
                   help="with --replace: confirm the overwrite")
    p.add_argument("--move", type=int, metavar="ATOM",
                   help="move the side of this atom: one of the edited bond's, "
                        "or an angle's outer atom (default: the smaller side)")
    p.add_argument("--allow-new-bonds", action="store_true",
                   help="write the file even when the edit makes a new bond")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    _output(p, lines=False)

    p = add("derive", "write a new job from one of a job's geometries, optionally with new keywords",
            "orcamon derive opt/ts --keywords '! B97-3c Opt' --draft opt/ts_step2", cmd_derive)
    _job(p)
    out = p.add_mutually_exclusive_group(required=True)
    out.add_argument("--draft", metavar="DIR",
                     help="the new job directory; it must not exist")
    out.add_argument("--replace", action="store_true",
                     help="overwrite the source job's seed in place instead of making a "
                          "new directory; needs --yes")
    p.add_argument("--yes", action="store_true",
                   help="with --replace: confirm the overwrite")
    p.add_argument("--crest", choices=cresttoml.RUNTYPES_WRITTEN,
                   help="write a CREST input file (job.toml) instead of an ORCA job: "
                        "the CREST runtype")
    p.add_argument("--hold", metavar="SPEC",
                   help="with --crest: hold these atoms' shape with a $constrain block "
                        "(ORCA 0-based ranges)")
    p.add_argument("--hold-force", type=float, metavar="K",
                   help="the $constrain force constant, Eh/bohr² (default: 0.5)")
    p.add_argument("--method", choices=("gfn2", "gfn1", "gfn0", "gfnff", "orca"),
                   help="with --crest: the GFN method, or orca for a level that calls ORCA, "
                        "as the person chooses (required)")
    p.add_argument("--solvent", metavar="NAME",
                   help="with --crest: ALPB implicit solvent, e.g. water; omit for none")
    p.add_argument("--threads", type=int, metavar="N",
                   help="with --crest: CREST's threads (default: this machine's CPUs)")
    p.add_argument("--charge", type=int, metavar="C",
                   help="with --crest: override the source's charge")
    p.add_argument("--mult", type=int, metavar="M",
                   help="with --crest: override the source's multiplicity")
    p.add_argument("--md-length", type=float, metavar="PS",
                   help="with --crest dynamics: the simulation length in ps (required)")
    p.add_argument("--md-temp", type=float, metavar="K",
                   help="with --crest dynamics: the temperature in K (default: 298.15)")
    p.add_argument("--orca-cmd", metavar="PATH",
                   help="with --method orca: the ORCA binary "
                        "(default: $ORCAMON_ORCA, else orca on PATH)")
    p.add_argument("--orca-input", metavar="LINE",
                   help="with --method orca: the ORCA ! line, written to "
                        "job.orcatemplate; put PALn and CPCM(...) on it")
    p.add_argument("--keywords", metavar="LINE",
                   help="replace the source's ! lines with this one (e.g. \"! B97-3c Freq\"); "
                        "omit to keep the source's")
    p.add_argument("--like", metavar="JOB",
                   help="take the new job's input from JOB, a job of the same system "
                        "(e.g. a multilayer one), and its geometry from the source")
    p.add_argument("--inhess", metavar="JOB",
                   help="read JOB's <stem>.hess as the initial Hessian (inhess Read); "
                        "replaces the input's Calc_Hess and inhess lines")
    scan = p.add_mutually_exclusive_group()
    scan.add_argument("--scan-distance", nargs=4, metavar=("I", "J", "END", "N"),
                      help="write a relaxed scan of the distance I-J from the geometry's value "
                           "(or --scan-from) to END angstrom, N points with both ends; removes "
                           "Calc_Hess and Recalc_Hess")
    scan.add_argument("--scan-angle", nargs=5, metavar=("A", "B", "C", "END", "N"),
                      help="the same for the angle A-B-C, END in degrees")
    scan.add_argument("--scan-dihedral", nargs=6, metavar=("A", "B", "C", "D", "END", "N"),
                      help="the same for the dihedral A-B-C-D, END in degrees")
    p.add_argument("--scan-from", type=float, metavar="VALUE",
                   help="with a --scan-*: the start value (default: the value in the chosen "
                        "geometry)")
    p.add_argument("--irc", action="store_true",
                   help="write an %%irc block: an IRC that runs --irc-steps steps each "
                        "direction from the source's Hessian")
    p.add_argument("--irc-steps", type=int, metavar="N",
                   help="with --irc: the steps each direction (default: 1)")
    p.add_argument("--irc-step-size", type=float, metavar="X",
                   help="with --irc: the initial displacement, ORCA's DE_Init_Displ "
                        "(default: 0.1)")
    p.add_argument("--single-point", action="store_true",
                   help="write a single point: drop the source's %%geom, %%irc and %%neb "
                        "blocks, keeping the multilayer layer and the charge/multiplicity")
    qm = p.add_mutually_exclusive_group()
    qm.add_argument("--qm-atoms", metavar="SPEC",
                    help="set the input's QMAtoms to these atoms")
    qm.add_argument("--add-qm", metavar="SPEC",
                    help="add these atoms to QMAtoms")
    qm.add_argument("--remove-qm", metavar="SPEC",
                    help="remove these atoms from QMAtoms (in QM/XTB: put them in the "
                         "xtb layer)")
    p.add_argument("--no-focus", action="store_true",
                   help="do not show the new job in the person's TUI")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    _output(p, lines=False)

    p = add("new", "write a new job from a structure file (.xyz, .mol, .sdf), checked and not run",
            "orcamon new mol.xyz --charge 0 --mult 1 --draft mol", cmd_new)
    p.add_argument("file", metavar="FILE",
                   help="a structure file: an .xyz, or a V2000 .mol/.sdf (its first record)")
    p.add_argument("--charge", type=int, required=True, metavar="C",
                   help="the system's total charge (required: orcamon does not guess it)")
    p.add_argument("--mult", type=int, required=True, metavar="M",
                   help="the multiplicity (required: orcamon does not guess it)")
    p.add_argument("--draft", metavar="DIR", required=True,
                   help="the new job directory; it must not exist")
    p.add_argument("--keywords", metavar="LINE", default="! XTB Opt",
                   help='the input\'s keywords line (default: "%(default)s")')
    p.add_argument("--stem", metavar="STEM", default="job",
                   help="the files' stem (default: %(default)s)")
    p.add_argument("--no-focus", action="store_true",
                   help="do not show the new job in the person's TUI")
    _output(p, lines=False)

    p = add("build", "replace picked atoms (and what lies beyond them) with a fragment: "
                     "a substituent or a bridge",
            "orcamon build opt/ts --at 12 30 --fragment '[*:1]CC[*:2]' --draft opt/ts_bridged",
            cmd_build)
    _job(p)
    p.add_argument("--at", nargs="+", type=int, required=True, metavar="ATOM",
                   help="one or two atoms to replace, ORCA's 0-based numbers")
    p.add_argument("--fragment", required=True, metavar="SMILES",
                   help="the fragment, with [*:1] (and [*:2]) where it bonds")
    out = p.add_mutually_exclusive_group(required=True)
    out.add_argument("-o", "--output", metavar="FILE",
                     help="the XYZ file to write; an existing file is refused")
    out.add_argument("--draft", metavar="DIR",
                     help="write a new job instead: DIR/<stem>.inp (the job's input, its geometry "
                          "line pointing at the new XYZ) and DIR/<stem>.xyz; check it and show it "
                          "in the TUI")
    p.add_argument("--no-focus", action="store_true",
                   help="with --draft: do not show the draft in the person's TUI")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    _output(p, lines=False)

    p = add("displace", "displace a geometry along one of a job's normal modes and write it as XYZ",
            "orcamon displace opt/ts --mode 6 --direction - --amplitude 0.5 > react.xyz",
            cmd_displace)
    _job(p)
    p.add_argument("--mode", type=int, required=True, metavar="N",
                   help="the normal mode to displace along, imaginary or real: ORCA's mode "
                        "number (the one `orcamon freqs` prints)")
    p.add_argument("--direction", choices=("+", "-"), default="+",
                   help="which way along the mode to move (default: %(default)s)")
    p.add_argument("--amplitude", type=float, default=0.5, metavar="ANGSTROM",
                   help="how far the largest-moving atom travels (default: %(default)s)")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--keywords", metavar="LINE",
                   help="replace the draft's ! lines with this one (e.g. \"! B97-3c Opt\"); "
                        "omit to keep the source's. The written line must run an optimizer")
    p.add_argument("--inhess", metavar="JOB",
                   help="with --draft: seed the draft's optimisation from JOB's <stem>.hess "
                        "(inhess Read); replaces the input's Calc_Hess and inhess lines")
    out = p.add_mutually_exclusive_group()
    out.add_argument("-o", "--output", metavar="FILE",
                     help="write the displaced XYZ to FILE instead of stdout; "
                          "an existing file is refused")
    out.add_argument("--draft", metavar="DIR",
                     help="write a new job instead: DIR/<stem>.inp and DIR/<stem>.xyz from "
                          "the displaced geometry; check it and show it in the TUI")
    p.add_argument("--no-focus", action="store_true",
                   help="with --draft: do not show the draft in the person's TUI")
    _output(p, lines=False)

    p = add("check", "what in a job's input would fail or mislead before it runs",
            "orcamon check opt/ts", cmd_check)
    _job(p)
    _output(p)

    p = add("connectivity", "the bonds a run formed and broke",
            "orcamon connectivity opt/ts", cmd_connectivity)
    _job(p)
    p.add_argument("--list", action="store_true",
                   help="also list every bond of the geometry compared, with its distance")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    _output(p)

    p = add("run", "start ORCA on a job on this machine, after checking it",
            "orcamon run opt/ts", cmd_run)
    _job(p)
    p.add_argument("--orca", metavar="PATH",
                   help="the ORCA binary (default: $ORCAMON_ORCA, else orca on PATH)")
    p.add_argument("--xtb", metavar="PATH",
                   help="the xtb binary (default: $ORCAMON_XTB, else xtb on PATH)")
    p.add_argument("--crest", metavar="PATH",
                   help="the CREST binary (default: $ORCAMON_CREST, else crest on PATH)")
    p.add_argument("--rerun", action="store_true",
                   help="run a job that has an output: the old one is kept as <stem>.out.N")
    p.add_argument("--local", action="store_true",
                   help="run here even where SLURM says this is not one of its nodes")
    p.add_argument("--dry-run", action="store_true",
                   help="check everything and say what would run; start nothing")
    p.add_argument("--settle", type=float, default=3.0, metavar="S",
                   help="seconds to watch for ORCA exiting at once (default: %(default)s)")
    p.add_argument("--env-file", metavar="FILE",
                   help="a KEY=VALUE environment file the job inherits (default: "
                        "<root>/.orcamon.env); the process environment wins on a clash")
    p.add_argument("--no-focus", action="store_true",
                   help="do not show the started job in the person's TUI")
    _output(p, lines=False)

    p = add("stop", "stop a job's ORCA run on this machine: its whole process tree",
            "orcamon stop opt/ts", cmd_stop)
    _job(p)
    p.add_argument("--grace", type=float, default=10.0, metavar="S",
                   help="seconds between SIGTERM and SIGKILL (default: %(default)s)")
    _output(p, lines=False)

    p = add("clean", "delete a job's own scratch files (displaced-gradient, cosmo, gbw, tmp); "
                     "its input, output, Hessian, geometry and final .gbw stay",
            "orcamon clean opt/ts --scratch --dry-run", cmd_clean)
    _job(p)
    p.add_argument("--scratch", action="store_true",
                   help="the job's scratch: <stem>_D*, <stem>*.cosmo, <stem>*.gbw* except <stem>.gbw, "
                        "<stem>*.tmp (required)")
    p.add_argument("--dry-run", action="store_true", help="say what would be removed; remove nothing")
    p.add_argument("--yes", action="store_true", help="confirm the deletion")
    _output(p, lines=False)

    p = add("connect", "open the ssh connection a remote root uses, typing a password or second factor if asked",
            "orcamon connect cluster", cmd_connect)
    p.add_argument("host", metavar="HOST")
    p.add_argument("--check", action="store_true", help="only say whether the connection is open")

    p = add("view", "what the person's orcamon TUI shows: job, geometry, picked atoms",
            "orcamon view --json", cmd_view)
    _output(p)

    p = add("focus", "show a job in the person's orcamon TUI: a geometry, picked atoms, a mode",
            "orcamon focus opt/ts --atoms 12,15", cmd_focus)
    _job(p)
    p.add_argument("--atoms", metavar="I,J,…",
                   help="atoms to ring and measure: ORCA's 0-based numbers, comma-separated, up to 4")
    p.add_argument("--group", metavar="SPEC",
                   help="a group to highlight: ORCA's 0-based numbers and inclusive ranges, "
                        "e.g. 0:12,15")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--mode", type=int, metavar="N", help="animate this normal mode (ORCA's mode number)")
    p.add_argument("--timeout", type=float, default=5.0, metavar="S",
                   help="seconds to wait for the TUI to take it; 0 queues it and returns "
                        "(default: %(default)s)")
    _output(p, lines=False)

    p = add("snapshot", "render a job's geometry to a PNG (needs the images extra)",
            "orcamon snapshot opt/ts -o ts.png", cmd_snapshot)
    _job(p)
    p.add_argument("-o", "--output", required=True, metavar="FILE", help="where to write the PNG")
    p.add_argument("--representation", choices=REPRESENTATIONS, default="cpk",
                   help="how to draw the high-level region (default: %(default)s)")
    p.add_argument("--size", default="900x750", metavar="WxH",
                   help="image size in pixels (default: %(default)s)")
    p.add_argument("--elev", type=float, default=20, metavar="DEG",
                   help="elevation angle (default: %(default)s)")
    p.add_argument("--azim", type=float, default=-60, metavar="DEG",
                   help="azimuth angle (default: %(default)s)")
    p.add_argument("--no-labels", action="store_true", help="omit the atom index labels")
    p.add_argument("--no-fog", action="store_true", help="do not fade distant atoms")
    p.add_argument("--see-through", action="store_true",
                   help="show the QM region through the environment where the environment covers it")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--mode", type=int, metavar="N",
                   help="animate a normal mode, imaginary or real: ORCA's mode number "
                        "(the one `orcamon freqs` prints)")
    p.add_argument("--phase", type=float, default=90.0, metavar="DEG",
                   help="where in the oscillation to draw, 0-360 degrees (default: %(default)s)")
    p.add_argument("--distances", action="store_true", help="label the QM-QM bond distances")

    p = add("freqs", "imaginary and lowest real vibrational frequencies, or the atoms one mode moves",
            "orcamon freqs opt/ts", cmd_freqs)
    _job(p)
    p.add_argument("--lowest", type=int, default=6, metavar="K", help="real modes to list (default: %(default)s)")
    p.add_argument("--mode", type=int, metavar="N",
                   help="describe one mode, imaginary or real: the atoms it moves most, "
                        "by ORCA's atom number")
    p.add_argument("--top", type=int, default=None, metavar="K",
                   help="atoms to list with --mode (default: 8)")
    _output(p)

    p = add("input", "what the input asks for: run types, method, charge and multiplicity", "orcamon input opt/ts", cmd_input)
    _job(p)
    _output(p)

    p = add("notes", "the input's own leading comments: what its author wrote about the job",
            "orcamon notes opt/ts", cmd_notes)
    _job(p)
    _output(p)

    p = add("errors", "ORCA error and QM2-error lines with context", "orcamon errors opt/ts --context 5", cmd_errors)
    _job(p)
    p.add_argument("--context", type=int, default=3, metavar="N", help="lines around each match (default: %(default)s)")
    _output(p)

    p = add("tail", "the last lines of the output, optionally filtered", "orcamon tail opt/ts --grep 'FINAL SINGLE'", cmd_tail)
    _job(p)
    p.add_argument("-n", type=int, default=40, metavar="N", dest="n",
                   help=f"lines (default: %(default)s, at most {TAIL_CAP})")
    p.add_argument("--grep", metavar="REGEX",
                   help="only lines matching REGEX; the whole output is searched")
    _output(p, lines=False)

    p = add("wait", "block until a job meets a condition, then show it", "orcamon wait opt/ts --until done", cmd_wait)
    _job(p, many=True)
    p.add_argument("--until", required=True, metavar="COND",
                   help="done | finished | change | attention | cycle>=N | step>=N")
    p.add_argument("--all", action="store_true", dest="all_jobs", help="wait for every JOB, not the first")
    p.add_argument("--interval", type=float, default=15.0, metavar="S", help="seconds between polls (default: %(default)s)")
    p.add_argument("--timeout", type=float, default=540.0, metavar="S",
                   help="give up after S seconds, exit 4 (default: %(default)s, under a 10-minute tool ceiling)")
    _output(p)

    skill.add_parser(add)

