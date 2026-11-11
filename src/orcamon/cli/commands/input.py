"""`orcamon input`: what the input asks for. Everything about this command
lives here, including the CREST TOML branch."""
from __future__ import annotations

from ...core import commandjob, cresttoml
from ._shared import Command, Result, UsageError, _job_exit, _orca_only, job_argument, output
from ...core.parser import Program

NAME = "input"
HELP = "what the input asks for: run types, method, charge and multiplicity"
EXAMPLE = "orcamon input opt/ts"


def add_arguments(p) -> None:
    job_argument(p)
    output(p)


def _crest_input(job, doc: dict, source: str, name: str | None = None) -> Result:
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

    json_doc = {"job": job.label, "crest": {
        "runtype": rt, "label": label, "methods": methods,
        "charge": inp.charge, "uhf": inp.mult - 1, "solvent": solvent,
        "threads": threads, "input": doc["input"],
        "input_ensemble": ensemble, "constraints": constraints,
        "freeze": freeze, "source": source,
    }}

    from ...core.orca_input import describe_spin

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
    return Result(doc=json_doc, lines=lines, code=_job_exit(job))


def handler(args, job) -> Result:  # noqa: C901, PLR0912
    if job.state.program == Program.CREST:
        doc = (cresttoml.parse(job.state.crest.toml_text)
               if job.state.crest.toml_text is not None else None)
        if doc is not None:
            return _crest_input(job, doc, "log")
        path = commandjob.job_file(job.state.path, job.state.file_stem, job.state.program)
        if path.suffix == ".toml":
            doc = cresttoml.read(path)
            if doc is not None:
                return _crest_input(job, doc, "file", path.name)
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
        "basis_reported": job.state.orca.basis,
    }
    from ...core.orca_input import describe_spin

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
    return Result(doc={"job": job.label, "input": doc}, lines=lines, code=_job_exit(job))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
