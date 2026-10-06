"""An xtb or CREST job read off the one-line job file that commands it.

ORCA's job is its `.inp`, and the input parser reads it directly. xtb and
CREST have no input format of their own: the person's command IS the job, so
orcamon writes it into `<stem>.xtb`/`<stem>.crest` -- comment lines and
exactly one command line -- and reads that back as the run's identity,
whether or not it has run (D1, D7). `check` reads the same file before the
program starts, the way `inputcheck` reads an ORCA input, and `derive
--xtb/--crest` writes it through `write_command_job` (D2): the source's
geometry, a command line holding the person's arguments, the charge and spin
filled from the source, and, with `--hold`, a `$constrain` file (D3)."""
from __future__ import annotations

import shlex
from pathlib import Path
from typing import TYPE_CHECKING

from . import cresttoml
from .geometry import ATOMIC_NUMBERS, read_xyz
from .inputcheck import Finding, InputCheck

if TYPE_CHECKING:
    from .draft import Draft

# Each program's job-file suffix, and the program the file commands (D1, D6):
# a CREST run is its TOML input when it has one, and its one-line `.crest`
# command otherwise.
JOB_FILE_SUFFIXES = {".xtb": "xtb", ".crest": "crest", ".toml": "crest"}

# The flags that name a constraint file, per program: what `--hold` writes
# for `derive` later (D3), and so what `check` must find before the run.
CONSTRAINT_FLAGS = {"xtb": ("--input", "-I"), "crest": ("-cinp", "--cinp")}
# The flag `--hold` passes the written `job.xcontrol` under, per program (D3).
HOLD_FLAGS = {"xtb": "--input", "crest": "-cinp"}

# The flags that name the charge and the spin, per program (D2):
# `write_command_job` fills in whichever the person's arguments do not name.
CHARGE_FLAGS = {"xtb": ("--chrg", "-c"), "crest": ("--chrg", "-chrg")}
SPIN_FLAGS = {"xtb": ("--uhf", "-u"), "crest": ("--uhf", "-uhf")}

# A job file is one command line; anything larger is not one, and is not read
# at all. The same bound log probing uses.
JOB_FILE_PROBE_BYTES = 64 * 1024


def job_file(directory: Path, stem: str, program: str) -> Path:
    """The job file that defines a run: `<stem>.<program>` (D1), or a CREST
    run's own TOML input `<stem>.toml` when that file reads as one (D6)."""
    if program == "crest":
        toml = directory / f"{stem}.toml"
        if toml.is_file() and cresttoml.read(toml) is not None:
            return toml
    return directory / f"{stem}.{program}"


def read_job_file(path: Path, program: str) -> list[str] | None:
    """The command line a job file holds, as argv, or None when it does not
    read as one (D1, D7).

    A CREST TOML is CREST's own input file, run as `crest <stem>.toml` (D6);
    every other suffix holds one command line. None when the file is
    unreadable or over 64 KB, when the lines that are neither blank nor a `#`
    comment are not exactly one, when that line does not shlex-split, or when
    it is not `<program> <non-flag token> ...`."""
    if path.suffix == ".toml":
        if program == "crest" and cresttoml.read(path) is not None:
            return ["crest", path.name]
        return None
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


def names_charge(program: str, args) -> bool:
    """Whether `args` name the charge themselves, so `write_command_job`
    leaves their value alone (D2)."""
    return any(flag in args for flag in CHARGE_FLAGS[program])


def names_spin(program: str, args) -> bool:
    """Whether `args` name the spin themselves, so `write_command_job`
    leaves their value alone (D2)."""
    return any(flag in args for flag in SPIN_FLAGS[program])


def xtb_ranges(atoms) -> str:
    """`atoms` as the 1-based comma-joined ranges xtb's `$constrain` takes
    (D3, § Conventions): a run of two or more as `a-b`, a lone atom as
    itself, ascending (`1-16,20`)."""
    numbers = sorted(set(atoms))
    parts = []
    i = 0
    while i < len(numbers):
        j = i
        while j + 1 < len(numbers) and numbers[j + 1] == numbers[j] + 1:
            j += 1
        parts.append(f"{numbers[i]}-{numbers[j]}" if j > i else str(numbers[i]))
        i = j + 1
    return ",".join(parts)


def write_command_job(atoms, directory, program: str, args: list[str], note: str,
                      charge: int | None, mult: int | None, hold=None,
                      force: float = 0.5) -> Draft:
    """Write a NEW xtb or CREST job from `atoms` (D2, D3).

    The person's `args` are copied as given, after the coordinate file
    orcamon puts first (xtb and CREST take it before their options): their
    first token must be a flag. `charge` and `mult` fill `--chrg` and
    `--uhf` from the source unless `args` already name them; the person's
    own values are never overwritten by a guess. `hold` (ORCA's 0-based
    atoms, parsed by the caller) writes `job.xcontrol` -- a `$constrain`
    block holding the group's shape with `force`, plus CREST's `$metadyn`
    over every other atom -- and passes it under the program's
    `--input`/`-cinp`. `args` must not name `--namespace` (orcamon names the
    run's files) nor, with `hold`, a constraint file of their own. Every
    refusal comes before anything is created, as in `write_draft`."""
    from .draft import Draft, DraftError, xyz_text

    directory = Path(directory)
    if directory.exists():
        raise DraftError(f"{directory} exists: a draft never goes into an existing directory")
    if not directory.parent.is_dir():
        raise DraftError(f"{directory.parent} does not exist: a draft directory is made in an existing one")
    if not args or not args[0].startswith("-"):
        raise DraftError("the arguments start with a flag: orcamon puts the coordinate file first")
    if "--namespace" in args:
        raise DraftError("orcamon names the run's files: leave out --namespace")
    if hold is not None:
        for flag in CONSTRAINT_FLAGS[program]:
            if flag in args:
                raise DraftError(f"--hold writes the constraint file: leave out {flag}")
        if program == "crest" and len(hold) == len(atoms):
            raise DraftError("--hold covers every atom: nothing is left for CREST to search")

    added: list[str] = []
    if charge is not None and not names_charge(program, args):
        added += ["--chrg", str(charge)]
    if mult is not None and not names_spin(program, args):
        added += ["--uhf", str(mult - 1)]
    if hold is not None:
        added += [HOLD_FLAGS[program], "job.xcontrol"]

    command = [program, "job.xyz", *args, *added]
    directory.mkdir()
    geometry = directory / "job.xyz"
    geometry.write_text(xyz_text(atoms, note))
    job_path = directory / f"job.{program}"
    job_path.write_text(f"# orcamon {program} job: {note}\n" + shlex.join(command) + "\n")
    if hold is not None:
        held = xtb_ranges(i + 1 for i in hold)
        free = xtb_ranges(i + 1 for i in range(len(atoms)) if i not in hold)
        lines = ["$constrain", f"   atoms: {held}",
                 f"   force constant={force:g}", "   reference=job.xyz"]
        if program == "crest":
            lines += ["$metadyn", f"   atoms: {free}"]
        lines.append("$end")
        (directory / "job.xcontrol").write_text("\n".join(lines) + "\n")
    return Draft(directory, job_path, geometry, [])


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
    kinds the same way. A CREST job that is its own TOML input file is read
    by `cresttoml.check_crest_job` (D6, D12)."""
    if job.state.program == "crest" \
            and job_file(job.state.path, job.state.stem, job.state.program).suffix == ".toml":
        return cresttoml.check_crest_job(job)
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
