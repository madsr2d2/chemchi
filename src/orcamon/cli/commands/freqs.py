"""`orcamon freqs`: the vibrational frequencies, or the atoms one mode moves.
Everything about this command lives here."""
from __future__ import annotations

from ._shared import Command, Result, UsageError, _find_point, _job_exit, job_argument, output

NAME = "freqs"
HELP = "imaginary and lowest real vibrational frequencies, or the atoms one mode moves"
EXAMPLE = "orcamon freqs opt/ts"


def add_arguments(p) -> None:
    job_argument(p)
    p.add_argument("--lowest", type=int, default=6, metavar="K", help="real modes to list (default: %(default)s)")
    p.add_argument("--mode", type=int, metavar="N",
                   help="describe one mode, imaginary or real: the atoms it moves most, "
                        "by ORCA's atom number")
    p.add_argument("--top", type=int, default=None, metavar="K",
                   help="atoms to list with --mode (default: 8)")
    output(p)


def handler(args, job) -> Result:
    mode_index, top_asked, lowest = args.mode, args.top, args.lowest

    freqs = job.state.frequencies
    if mode_index is not None:
        from ...core import vibrations

        if freqs is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        mode = vibrations.find_mode(job.state, mode_index)
        if mode is None:
            raise UsageError(f"no mode {mode_index} in this job; {vibrations.available_text(job.state)}")
        top = 8 if top_asked is None else top_asked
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
            raise UsageError(f"no geometry in this job holds mode {mode_index} "
                             f"({len(mode.vector) // 3} atoms)")
        atoms, qm_atom_indices = chosen
        rows = vibrations.participation(atoms, qm_atom_indices, mode, top)
        if rows is None:
            raise UsageError(f"no geometry in this job holds mode {mode_index} "
                             f"({len(mode.vector) // 3} atoms)")
        doc = {"job": job.label, "mode": {
            "index": mode.index, "cm1": mode.cm1,
            "atoms": [{"atom": atom, "element": element, "relative": round(relative, 4)}
                      for atom, element, relative in rows],
        }}
        lines = [f"mode {mode.index}  {mode.cm1:.2f} cm-1 "
                 f"({'imaginary' if mode.cm1 < 0 else 'real'}), drawn on {len(atoms)} atoms",
                 f"{'atom':>6}  {'el':<2}  {'relative':>8}"]
        lines += [f"{atom:>6}  {element:<2}  {relative:>8.2f}"
                  for atom, element, relative in rows]
        lines.append("relative: each atom's displacement in this mode over the largest one's")
        return Result(doc=doc, lines=lines, code=_job_exit(job))
    if top_asked is not None:
        raise UsageError("--top needs --mode")
    if freqs is None:
        return Result(doc={"job": job.label, "n_modes": None, "imaginary": None, "lowest_real": None},
                      lines=["no frequency block yet"], code=_job_exit(job), capped=False)
    imaginary = [(i, f) for i, f in enumerate(freqs) if f < 0]
    real = sorted(((i, f) for i, f in enumerate(freqs) if f > 0), key=lambda m: m[1])[: max(0, lowest)]
    doc = {
        "job": job.label, "n_modes": len(freqs),
        "imaginary": [{"mode": i, "cm1": f} for i, f in imaginary],
        "lowest_real": [{"mode": i, "cm1": f} for i, f in real],
    }
    zero = sum(1 for f in freqs if f == 0)
    lines = [f"{len(freqs)} modes ({zero} zero, {len(imaginary)} imaginary)"]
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
    return Result(doc=doc, lines=lines, code=_job_exit(job))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
