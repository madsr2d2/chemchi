"""`orcamon energies`: the energy of every geometry, or of every scan step.
Everything about this command lives here."""
from __future__ import annotations

from ...core import paths
from ...core.parser import HISTORY_LEN
from ...core.report import scan_profile
from ...core.units import EH_TO_KJ_PER_MOL
from ._shared import Command, Result, _job_exit, job_argument, output

NAME = "energies"
HELP = "the energy of every geometry, or of every scan step"
EXAMPLE = "orcamon energies scan"

ENERGIES_DEFAULT_LAST = 50


def add_arguments(p) -> None:
    job_argument(p)
    p.add_argument("--last", type=int, metavar="N",
                   help="rows to show (default: 50 for an optimization, every step for a scan)")
    output(p)


def _energies_path(job, state, view, label: str | None, last: int | None) -> Result:
    """The energies of an IRC or NEB path, a finished CREST ensemble or an
    ORCA-DOCKER pose set: one row per point, with ORCA's own dE from the TS
    (IRC) or from image 0 (NEB) and, for an IRC, the monitored internals the
    header names. A CREST ensemble's dE is from its lowest conformer -- a
    screen's from its lowest structure -- and a DOCKER pose set's from its
    lowest pose, with ORCA's interaction energy in the `Einter_kcal_mol`
    monitor. A DOCKER job that docked several guests independently is one row
    per guest, its best complex, with its dE from the best guest. A DOCKER
    pose set's label line is not printed either: `label` names the run's
    final energy, which only one row is."""
    rows = view.points[-last:] if last else view.points
    doc = {"job": job.label, "mode": view.kind, "truncated": False,
           "rows": [{"point": p.index, "label": p.label, "energy_eh": p.energy,
                     "dE_kj_mol": p.de_kj_mol, "monitors": p.monitors}
                    for p in rows]}
    monitors = (state.irc_monitors if view.kind == "irc"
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
              "docker": "dE from the best guest; Einter is ORCA's interaction "
                        "energy in kcal/mol" if view.per_guest else
                        "dE from the lowest pose; Einter is ORCA's interaction "
                        "energy in kcal/mol"}[view.kind]
    if (view.kind == "ensemble" and view.points
            and view.points[0].label.startswith("structure")):
        # A screen's rows are structures, not conformers (D5).
        footer = "dE from the lowest structure"
    lines.append(footer)
    if view.kind == "docker" and view.docked is not None:
        noun = "guest" if view.per_guest else "structure"
        lines.append(f"{view.docked_file} is {noun} {view.docked}")
    if label and view.kind not in ("ensemble", "docker"):
        lines.append(f"energies are the {label} total")
    return Result(doc=doc, lines=lines, code=_job_exit(job))


def handler(args, job) -> Result:
    last = args.last

    state = job.state
    label = state.final_energy_label
    view = paths.reaction_path(job)
    if view is not None:
        return _energies_path(job, state, view, label, last)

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
        if last:
            rows = rows[-last:]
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
        rows = rows[-(last or ENERGIES_DEFAULT_LAST):]

    doc = {"job": job.label, "mode": mode, "truncated": truncated, "rows": rows}
    lines: list[str] = []
    if not rows:
        lines.append("no energies yet")
    elif mode == "scan":
        coord = state.scan_label if state.scan_params == 1 and state.scan_label else None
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
    return Result(doc=doc, lines=lines, code=_job_exit(job))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
