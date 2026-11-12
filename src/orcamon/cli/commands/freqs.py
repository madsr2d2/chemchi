"""`orcamon freqs`: the vibrational frequencies, or the atoms one mode moves.
Everything about this command lives here."""
from __future__ import annotations

from ._shared import Command, Result, UsageError, job_exit, job_argument, output, Kind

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


def handler(args, job) -> Result:  # noqa: C901, PLR0912
    mode_index, top_asked, lowest = args.mode, args.top, args.lowest

    freqs = job.state.frequencies
    if mode_index is not None:
        from ...core import vibrations

        if freqs is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        # The same geometry choice as `snapshot --mode` and `displace --mode`,
        # from the one resolver (D1): the structure that holds the mode -- the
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
        doc = {"job": job.label, "mode": {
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
        return Result(doc=doc, lines=lines, code=job_exit(job))
    if top_asked is not None:
        raise UsageError("--top needs --mode")
    if freqs is None:
        return Result(doc={"job": job.label, "n_modes": None, "imaginary": None,
                           "lowest_real": None, "freq_cycle": None},
                      lines=["no frequency block yet"], code=job_exit(job), kind=Kind.UNCAPPED)
    from ...core import vibrations

    imaginary = [(i, f) for i, f in enumerate(freqs) if f < 0]
    real = sorted(((i, f) for i, f in enumerate(freqs) if f > 0), key=lambda m: m[1])[: max(0, lowest)]
    zero = sum(1 for f in freqs if f == 0)
    lines = [f"{len(freqs)} modes ({zero} zero, {len(imaginary)} imaginary)"]
    label = vibrations.hessian_label(job.state)
    if label is not None:
        # A Hessian an optimisation computed on its way, such as an OptTS's
        # Calc_Hess block before it stopped at MaxIter: shown for what it is,
        # and not the job's frequencies, as `--mode` holds too.
        doc = {"job": job.label, "n_modes": None, "imaginary": None, "lowest_real": None,
               "freq_cycle": job.state.freq_cycle}
        lines.insert(0, f"no frequencies of the result: the block printed is {label}")
    else:
        doc = {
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
    return Result(doc=doc, lines=lines, code=job_exit(job))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
