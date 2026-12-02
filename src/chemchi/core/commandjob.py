"""An xtb or CREST job read off its job file.

ORCA's job is its `.inp`, and the input parser reads it directly. xtb has no
input format of its own: the person's command IS the job, so a run is
`<stem>.xtb`, one command line. A CREST job is its own TOML input
(`<stem>.toml`); a one-line `<stem>.crest` is still read.
chemchi reads either as the run's identity, whether or not it has run, and
`check` reads the same file before the program starts, the way `inputcheck`
reads an ORCA input. `derive --crest` writes a CREST TOML through
`draft.write_crest_job`."""
from __future__ import annotations


import shlex
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

from . import cresttoml
from .geometry import ATOMIC_NUMBERS, read_xyz
from .inputcheck import Finding, InputCheck
from .parser import Program

if TYPE_CHECKING:
    from .jobface import JobLike

# Each program's job-file suffix, and the program the file commands:
# a CREST run is its TOML input when it has one, and its one-line `.crest`
# command otherwise.
JOB_FILE_SUFFIXES = {".xtb": "xtb", ".crest": "crest", ".toml": "crest"}

# The flags that name a constraint file, per program: what `--hold` writes
# for `derive`, and so what `check` must find before the run.
CONSTRAINT_FLAGS = {"xtb": ("--input", "-I"), "crest": ("-cinp", "--cinp")}

# An earlier CREST run's state: a restart file, an MD restart file (any name
# ending `.mdrestart`), the metadynamics and per-level directories, and a
# leftover ensemble. `check` warns about these because a new run may resume
# from or be confused by them; chemchi removes nothing. A file the job file
# itself names as its input is the job's input, not leftover state.
CREST_RESTART_FILES = ("crest.restart",)
CREST_ENSEMBLE_FILES = ("crest_conformers.xyz", "crest_rotamers.xyz", "crest_ensemble.xyz")
CREST_RUN_STATE_CODE = "crest_run_state"

# A job file is one command line; anything larger is not one, and is not read
# at all. The same bound log probing uses.
JOB_FILE_PROBE_BYTES = 64 * 1024


def job_file(directory: Path, stem: str, program: str) -> Path:
    """The job file that defines a run: `<stem>.<program>`, or a CREST
    run's own TOML input `<stem>.toml` when that file reads as one."""
    if program == Program.CREST:
        toml = directory / f"{stem}.toml"
        if toml.is_file() and cresttoml.read(toml) is not None:
            return toml
    return directory / f"{stem}.{program}"


def read_job_file(path: Path, program: str) -> list[str] | None:
    """The command line a job file holds, as argv, or None when it does not
    read as one.

    A CREST TOML is CREST's own input file, run as `crest <stem>.toml`;
    every other suffix holds one command line. None when the file is
    unreadable or over 64 KB, when the lines that are neither blank nor a `#`
    comment are not exactly one, when that line does not shlex-split, or when
    it is not `<program> <non-flag token> ...`."""
    if path.suffix == ".toml":
        if program == Program.CREST and cresttoml.read(path) is not None:
            # The TOML is CREST's own input file; a `# chemchi crest flags:`
            # comment carries the bounded-search flag it is run with.
            # A malformed line is `check`'s error, so `run` refuses it.
            tokens, problem = cresttoml.read_flags(path)
            return ["crest", path.name] + ([] if problem else tokens)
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


def match_tokens(tokens: list[str]) -> tuple[str, ...]:
    """The argv tokens that identify this job's process in `/proc`.

    Usually `tokens[1]` (the coordinate or TOML file). For `xtb dock HOST
    GUEST ...`, `tokens[1]` is the subcommand `dock` shared by every dock run
    in the directory, so include the host and guest filenames as well."""
    if len(tokens) >= 3 and tokens[0] == Program.XTB and tokens[1] == "dock":
        extra = [tok for tok in tokens[2:4] if not tok.startswith("-")]
        if extra:
            return ("dock", *extra)
    return (tokens[1],) if len(tokens) >= 2 else ()


def xtb_ranges(atoms: Iterable[int]) -> str:
    """`atoms` as the 1-based comma-joined ranges xtb's `$constrain` takes: a run of two or
    more as `a-b`, a lone atom as itself, ascending (`1-16,20`)."""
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


def previous_run_state(job: JobLike) -> Finding | None:
    """An earlier CREST run's state left in the job's directory, as one
    warning naming what was found, or None when there is none.

    The state is a restart file, an MD restart file (any name ending
    `.mdrestart`), the metadynamics (`METADYN*`) and per-level
    (`calculation.level.*`) directories, and a leftover ensemble
    (`crest_conformers.xyz`, `crest_rotamers.xyz`, `crest_ensemble.xyz`). A
    file the job file itself names as its input is the job's input, not
    leftover state, and is not reported. It is advisory: `check` names them
    and removes nothing."""
    directory = job.state.path
    inputs = _job_inputs(job)

    def is_input(name: str) -> bool:
        return (directory / name).resolve() in inputs

    found = [name for name in CREST_RESTART_FILES
             if (directory / name).exists() and not is_input(name)]
    found += [name for name in CREST_ENSEMBLE_FILES
              if (directory / name).is_file() and not is_input(name)]
    for path in sorted(directory.iterdir()):
        name = path.name
        if is_input(name):
            continue
        if path.is_dir() and (name.startswith("METADYN")
                              or name.startswith("calculation.level.")):
            found.append(name)
        elif path.is_file() and name.endswith(".mdrestart"):
            found.append(name)
    if not found:
        return None
    names = ", ".join(sorted(set(found)))
    return Finding(
        CREST_RUN_STATE_CODE,
        f"an earlier run's state is here: {names}; a new run may resume from or be "
        "confused by them, and chemchi does not remove them")


def _job_inputs(job) -> set[Path]:
    """The files the job file itself names as its input -- its structure and
    any ensemble it reads -- as the paths they resolve to from the job's
    directory, so a file of the same name in another directory is not one.
    A one-line job names an ensemble as the value of a flag (`--cregen FILE`,
    `--mdopt FILE`), so every word of its command line that is not a
    flag counts."""
    directory = job.state.path
    path = job_file(directory, job.state.file_stem, job.state.program)
    values: list = []
    if path.suffix == ".toml":
        doc = cresttoml.read(path)
        if doc is not None:
            values = [doc.get(key) for key in ("input", "input_ensemble", "ensemble_input")]
    else:
        tokens = read_job_file(path, job.state.program)
        values = [token for token in (tokens or [])[1:] if not token.startswith("-")]
    return {(directory / value).resolve() for value in values if isinstance(value, str)}


def check_command_job(job: JobLike) -> InputCheck:
    """What in an xtb or CREST job file would fail or mislead before the
    program runs.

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
    by `cresttoml.check_crest_job`. A CREST job also warns about an
    earlier run's state in its directory (`previous_run_state`)."""
    result = _check_job_file(job)
    if job.state.program == Program.CREST:
        state = previous_run_state(job)
        if state is not None:
            result.warnings.append(state)
    return result


def _check_job_file(job) -> InputCheck:  # noqa: C901, PLR0912, PLR0915
    if job.state.program == Program.CREST \
            and job_file(job.state.path, job.state.file_stem,
                         job.state.program).suffix == ".toml":
        return cresttoml.check_crest_job(job)
    program = job.state.program
    stem = job.state.stem
    file_stem = job.state.file_stem
    errors: list[Finding] = []
    warnings: list[Finding] = []
    tokens = read_job_file(job_file(job.state.path, file_stem, program), program)
    if tokens is None:
        errors.append(Finding("job_file", f"{file_stem}.{program}: no command line"))
        return InputCheck(atoms=None, electrons=None, charge=None, mult=None,
                          errors=errors, warnings=warnings)

    # xtb's `dock` subcommand names its host and guest files as arguments
    # rather than a leading coordinate file.
    coordinates = ([tokens[2], tokens[3]] if program == Program.XTB
                   and tokens[1] == "dock" and len(tokens) >= 4
                   else [tokens[1]])
    atoms = None
    for coordinate in coordinates:
        path = job.state.path / coordinate
        if not path.is_file():
            errors.append(Finding("geometry",
                                  f"{coordinate}: the coordinate file does not exist"))
        elif path.suffix == ".xyz":
            read = read_xyz(path)
            if read is None:
                errors.append(Finding("geometry", f"{coordinate}: no atoms read"))
            elif atoms is None:
                atoms = read
        else:
            warnings.append(Finding(
                "geometry_unread",
                f"{coordinate}: only .xyz is read here; atoms and electrons are not "
                "checked"))

    numbers: list[int] | None = None
    if atoms:
        numbers = []
        for i, atom in enumerate(atoms):
            z = ATOMIC_NUMBERS.get(atom[0])
            if z is None:
                errors.append(Finding("unknown_element", f"atom {i}: unknown element {atom[0]!r}"))
            else:
                numbers.append(z)
        if numbers is not None and len(numbers) != len(atoms):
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
