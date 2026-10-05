"""An xtb or CREST job read off the one-line job file that commands it.

ORCA's job is its `.inp`, and the input parser reads it directly. xtb and
CREST have no input format of their own: the person's command IS the job, so
orcamon writes it into `<stem>.xtb`/`<stem>.crest` -- comment lines and
exactly one command line -- and reads that back as the run's identity,
whether or not it has run (D1, D7). `check` reads the same file before the
program starts, the way `inputcheck` reads an ORCA input."""
from __future__ import annotations

import shlex
from pathlib import Path

from .geometry import ATOMIC_NUMBERS, read_xyz
from .inputcheck import Finding, InputCheck

# Each program's job-file suffix, and the program the file commands (D1).
JOB_FILE_SUFFIXES = {".xtb": "xtb", ".crest": "crest"}

# The flags that name a constraint file, per program: what `--hold` writes
# for `derive` later (D3), and so what `check` must find before the run.
CONSTRAINT_FLAGS = {"xtb": ("--input", "-I"), "crest": ("-cinp", "--cinp")}

# A job file is one command line; anything larger is not one, and is not read
# at all. The same bound log probing uses.
JOB_FILE_PROBE_BYTES = 64 * 1024


def job_file(directory: Path, stem: str, program: str) -> Path:
    """The job file that defines a run: `<stem>.<program>` (D1)."""
    return directory / f"{stem}.{program}"


def read_job_file(path: Path, program: str) -> list[str] | None:
    """The command line a job file holds, as argv, or None when it does not
    read as one (D1, D7).

    None when the file is unreadable or over 64 KB, when the lines that are
    neither blank nor a `#` comment are not exactly one, when that line does
    not shlex-split, or when it is not `<program> <non-flag token> ...`."""
    try:
        if path.stat().st_size > JOB_FILE_PROBE_BYTES:
            return None
        text = path.read_text(errors="replace")
    except OSError:
        return None
    commands = [line.strip() for line in text.splitlines()]
    commands = [line for line in commands if line and not line.startswith("#")]
    if len(commands) != 1:
        return None
    try:
        tokens = shlex.split(commands[0])
    except ValueError:
        return None
    if len(tokens) < 2 or tokens[0] != program or tokens[1].startswith("-"):
        return None
    return tokens


def check_command_job(job) -> InputCheck:
    """What in an xtb or CREST job file would fail or mislead before the
    program runs (D1).

    The command line's first argument is the coordinate file the program
    would start from: it must be there, and a `.xyz` must read with atoms to
    count electrons against the charge and multiplicity the command names.
    Any other suffix is a format this reader does not know, so it is a
    warning and the electron checks are skipped rather than guessed at. A
    file named after the program's constraint flag must exist too -- a
    `--hold` block that went missing would silently unsuppress the geometry
    -- and an existing output is what a re-run would keep. The messages and
    the electron arithmetic are `inputcheck`'s, so `check` reads both job
    kinds the same way."""
    program = job.state.program
    stem = job.state.stem
    errors: list[Finding] = []
    warnings: list[Finding] = []
    tokens = read_job_file(job_file(job.state.path, stem, program), program)
    if tokens is None:
        errors.append(Finding("job_file", f"{stem}.{program}: no command line"))
        return InputCheck(atoms=None, electrons=None, charge=None, mult=None,
                          errors=errors, warnings=warnings)

    coordinate = tokens[1]
    path = job.state.path / coordinate
    atoms = None
    if not path.is_file():
        errors.append(Finding("geometry", f"{coordinate}: the coordinate file does not exist"))
    elif path.suffix == ".xyz":
        atoms = read_xyz(path)
        if atoms is None:
            errors.append(Finding("geometry", f"{coordinate}: no atoms read"))
    else:
        warnings.append(Finding(
            "geometry_unread",
            f"{coordinate}: only .xyz is read here; atoms and electrons are not checked"))

    numbers = None
    if atoms:
        numbers = []
        for i, atom in enumerate(atoms):
            z = ATOMIC_NUMBERS.get(atom[0])
            if z is None:
                errors.append(Finding("unknown_element", f"atom {i}: unknown element {atom[0]!r}"))
            else:
                numbers.append(z)
        if len(numbers) != len(atoms):
            numbers = None  # a partial sum would be a wrong electron count

    charge = mult = electrons = None
    if numbers is not None and job.input is not None:
        charge, mult = job.input.charge, job.input.mult
        if charge is not None and mult is not None:
            electrons = sum(numbers) - charge
            if mult < 1 or mult - 1 > electrons:
                errors.append(Finding("parity", f"multiplicity {mult} is impossible "
                                                f"with {electrons} electrons"))
            elif (electrons - (mult - 1)) % 2 != 0:
                errors.append(Finding(
                    "parity", f"{electrons} electrons cannot have multiplicity {mult}: "
                              f"it needs an {'odd' if mult % 2 == 0 else 'even'} number"))

    for at, token in enumerate(tokens):
        if token not in CONSTRAINT_FLAGS[program] or at + 1 >= len(tokens):
            continue
        name = tokens[at + 1]
        target = Path(name)
        if not target.is_absolute():
            target = job.state.path / target
        if not target.is_file():
            errors.append(Finding("constraint_file",
                                  f"{name}: the file the command names does not exist"))

    if (job.state.path / f"{stem}.out").exists():
        warnings.append(Finding(
            "output_exists", f"{stem}.out exists: run --rerun keeps it as {stem}.out.N"))

    return InputCheck(atoms=len(atoms) if atoms else None, electrons=electrons,
                      charge=charge, mult=mult, errors=errors, warnings=warnings)
