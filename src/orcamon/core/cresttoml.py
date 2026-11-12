"""A CREST job read off CREST's own TOML input file.

A CREST job is CREST's own TOML input file: the coordinate file, the runtype,
the threads and, per `[[calculation.level]]`, the method, charge,
multiplicity and solvent. CREST copies that file into its own log, so the
same reader works on the echoed copy there once a run has a log (D6, D11).
This module turns the document into the `JobInput` the summary, `show` and
the flags already use, and checks one before CREST starts (`check`, `run`);
where the file lives and how it is found belong to `commandjob` and
`discovery`.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

from .orca_input import JobInput

if TYPE_CHECKING:
    from .draft import Draft
    # Annotation-only. `check_crest_job` still imports Finding and InputCheck
    # at runtime; this only settles the return annotation without a cycle.
    from .inputcheck import InputCheck

# Every runtype name CREST's own parser accepts, mapped to the label orcamon
# shows. Aliases share a label; an unmapped name is shown as written.
RUNTYPE_LABELS = {
    "none": "None",
    "playground": "Test",
    "test": "Test",
    "singlepoint": "SP",
    "sp": "SP",
    "numgrad": "Gradient",
    "ancopt": "Opt",
    "optimize": "Opt",
    "ohess": "Opt",
    "ancopt_ensemble": "Ensemble opt",
    "optimize_ensemble": "Ensemble opt",
    "mdopt": "Ensemble opt",
    "screen_ensemble": "Ensemble screen",
    "screen": "Ensemble screen",
    "ensemble_singlepoints": "Ensemble SP",
    "ensemblesp": "Ensemble SP",
    "mdsp": "Ensemble SP",
    "md": "MD",
    "mtd": "MD",
    "metadynamics": "MD",
    "dynamics": "MD",
    "scan": "Scan",
    "search_1": "Search",
    "mecp": "MECP",
    "mecp_search": "MECP",
    "imtd-gc": "Conformers",
    "nci-mtd": "NCI",
    "nci": "NCI",
    "entropy": "Entropy",
    "imtd-smtd": "Entropy",
    "numhess": "Freq",
    "numerical hessian": "Freq",
    "rigidconf": "Rigid conformers",
    "protonate": "Protonate",
    "deprotonate": "Deprotonate",
    "tautomerize": "Tautomerize",
}

# CREST runs iMTD-GC when the TOML names no runtype.
DEFAULT_RUNTYPE = "imtd-gc"

# The runtypes `derive --crest` writes (D8): CREST's own methods, plus the
# optimization that replaced orcamon's xtb jobs.
RUNTYPES_WRITTEN = (
    "imtd-gc", "nci-mtd", "entropy", "protonate", "deprotonate",
    "tautomerize", "ancopt", "dynamics",
)
# The runtypes that take a `$metadyn` block with `--hold` (D10).
MTD_RUNTYPES = ("imtd-gc", "nci-mtd", "entropy")

METHOD_NAMES = {
    "gfn2": "GFN2-xTB", "gfn1": "GFN1-xTB", "gfn0": "GFN0-xTB", "gfnff": "GFN-FF",
    "orca": "ORCA",
}
SOLVENT_NAMES = {"alpb": "ALPB", "gbsa": "GBSA"}

# The file a runtype's structures land in, keyed by the label orcamon shows.
ENSEMBLE_FILES = {
    "Conformers": "crest_conformers.xyz",
    "NCI": "crest_conformers.xyz",
    "Entropy": "crest_conformers.xyz",
    "Protonate": "protonated.xyz",
    "Deprotonate": "deprotonated.xyz",
    "Tautomerize": "tautomers.xyz",
}

# A CREST TOML is small; anything larger is not probed.
PROBE_BYTES = 64 * 1024

# The one comment line a CREST TOML may carry to record a command-line flag:
# CREST's TOML has no bounded-search key and refuses unknown ones, so the job
# file records the flag it will be run with (D13). Only a bounded search is
# accepted; `run` passes the tokens and CREST's log echoes its command line.
FLAGS_PREFIX = "# orcamon crest flags:"
CREST_FLAGS = ("--quick", "--squick", "--mquick")

# The file `derive --method orca` writes the ORCA input into (D9).
ORCA_TEMPLATE = "job.orcatemplate"
# A level's keys that make it call ORCA; CREST lets `method` be omitted then.
ORCA_KEYS = ("orca_cmd", "orca_template", "orca_input", "orca_memory", "orca_maxcore")
# Keys only CREST 3.1 reads on an ORCA level; CREST 3.0 stops on them.
CREST_31_ORCA_KEYS = ("orca_input", "orca_memory", "orca_maxcore", "ncores", "threads")
# The runtypes a plain ORCA job runs itself, by the label orcamon shows (D5).
ORCA_RUNS_ITSELF = ("SP", "Gradient", "Opt", "Freq", "Scan")

# `read`'s results, keyed by (path, mtime_ns, size), so the TUI does not
# re-read and re-parse every `job.toml` on each refresh (D2).
READ_CACHE_SIZE = 256
_READ_CACHE: dict[tuple, dict | None] = {}


def parse(text: str) -> dict | None:
    """The TOML document a CREST job file holds, or None when it is not one.

    A job file needs a string `input` and either a `runtype` or a
    `calculation` table; anything else -- a `pyproject.toml`, a file with no
    runtype at all, invalid TOML -- is not a job."""
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None
    if not isinstance(doc.get("input"), str):
        return None
    if "runtype" not in doc and "calculation" not in doc:
        return None
    return doc


def read(path: Path) -> dict | None:
    """`parse` of a file's text, or None when it is missing, unreadable or
    larger than `PROBE_BYTES`.

    The result is cached by path, modification time and size, and the dict is
    shared: a caller must not change it (D2)."""
    try:
        st = path.stat()
        if st.st_size > PROBE_BYTES:
            return None
        key = (str(path), st.st_mtime_ns, st.st_size)
        if key in _READ_CACHE:
            return _READ_CACHE[key]
        text = path.read_text(errors="replace")
    except OSError:
        return None
    doc = parse(text)
    if len(_READ_CACHE) >= READ_CACHE_SIZE:
        _READ_CACHE.clear()
    _READ_CACHE[key] = doc
    return doc


def flags(text: str) -> tuple[list[str], str | None]:
    """The tokens of a CREST job's one `# orcamon crest flags:` line, and
    what is wrong with it (None when it is valid or there is no such line).

    A job may carry one such line, holding exactly one of `--quick`,
    `--squick`, `--mquick`: CREST's TOML has no key for a bounded search and
    refuses unknown keys, so the job file says what `run` will pass and the
    run itself says it in CREST's echoed command line."""
    lines = [line.strip() for line in text.splitlines()
             if line.strip().startswith(FLAGS_PREFIX)]
    if not lines:
        return [], None
    if len(lines) > 1:
        return [], (f"{len(lines)} '{FLAGS_PREFIX}' lines: a CREST job takes one")
    tokens = lines[0][len(FLAGS_PREFIX):].split()
    if len(tokens) != 1:
        return [], (f"'{FLAGS_PREFIX}' names {len(tokens)} tokens: give exactly one "
                    f"of {', '.join(CREST_FLAGS)}")
    if tokens[0] not in CREST_FLAGS:
        return [], (f"{tokens[0]}: not a CREST bounded-search flag; give one of "
                    f"{', '.join(CREST_FLAGS)}")
    return tokens, None


def read_flags(path: Path) -> tuple[list[str], str | None]:
    """`flags` of a file's text, or `([], None)` when it cannot be read."""
    try:
        if path.stat().st_size > PROBE_BYTES:
            return [], None
        text = path.read_text(errors="replace")
    except OSError:
        return [], None
    return flags(text)


def read_template(path: Path) -> str | None:
    """The first `PROBE_BYTES` bytes of an ORCA template, decoded with
    `errors="replace"`, or None when it is missing or unreadable."""
    try:
        with path.open("rb") as handle:
            return handle.read(PROBE_BYTES).decode(errors="replace")
    except OSError:
        return None


def template_problems(text: str, name: str) -> list[str]:
    """What CREST refuses in an ORCA template, matched as crudely as CREST
    does (D10).

    CREST reads the template line by line, left-trimmed and lower-cased: it
    error-stops on a line starting `$new_job`, on a `!` line containing the
    substring `md`, `opt` or `freq` anywhere (so `SMD` trips `md`), and on a
    `%` line containing `coords`, because it writes the coordinates itself.
    With no `!` line at all, it appends `EnGrad` to the first one, which is
    none of them. Measured with CREST 3.0.2: it passes only a template's
    first line to ORCA and the rest arrives garbled, so a template of more
    than one line is a problem too."""
    problems = []
    found_bang = False
    for line in text.splitlines():
        s = line.lstrip().lower()
        if s.startswith("$new_job"):
            problems.append(
                f"{name}: CREST refuses $new_job: one ORCA calculation per template")
        if s.startswith("!"):
            found_bang = True
            for word in ("opt", "freq", "md"):
                if word in s:
                    problems.append(
                        f"{name}: CREST refuses a ! line containing {word!r}, even "
                        "inside a word (SMD holds md): it runs energy and gradient "
                        "only")
                    break
        if s.startswith("%") and "coords" in s:
            problems.append(
                f"{name}: CREST refuses a %coords block: it writes the coordinates itself")
    if len(text.splitlines()) > 1:
        problems.append(
            f"{name}: CREST passes only a template's first line to ORCA (the rest "
            "arrives garbled): put the whole ORCA input on one ! line")
    if not found_bang:
        problems.append(f"{name}: no ! line: CREST adds EnGrad to the first one")
    return problems


def template_is_parallel(text: str) -> bool:
    """True when a template line makes CREST run ORCA in parallel: a `!` or
    `%` line whose left-trimmed, lower-cased text contains `pal` (CREST's own test)."""
    for line in text.splitlines():
        s = line.lstrip().lower()
        if s.startswith(("!", "%")) and "pal" in s:
            return True
    return False


def levels(doc: dict) -> list[dict]:
    """The `[[calculation.level]]` tables, or [] when there are none."""
    calculation = doc.get("calculation")
    level = calculation.get("level") if isinstance(calculation, dict) else None
    if isinstance(level, list) and all(isinstance(item, dict) for item in level):
        return level
    return []


def is_orca_level(level: dict) -> bool:
    """A `[[calculation.level]]` that calls ORCA: its `method` is `orca`
    (any case), or it carries one of `ORCA_KEYS`."""
    if str(level.get("method", "")).lower() == "orca":
        return True
    return any(key in level for key in ORCA_KEYS)


def orca_level(doc: dict) -> dict | None:
    """The first `[[calculation.level]]` that calls ORCA, or None."""
    return next((level for level in levels(doc) if is_orca_level(level)), None)


def orca_line(job_dir: Path, level: dict) -> str | None:
    """The ORCA `!` line a level runs, or None when it gives none (D4).

    The level's own `orca_input`, or the first `!` line of the template it
    names, for `input` to show the person."""
    line = level.get("orca_input")
    if isinstance(line, str):
        return line.strip()
    template = level.get("orca_template")
    if not isinstance(template, str):
        return None
    text = read_template(job_dir / template)
    if text is None:
        return None
    for candidate in text.splitlines():
        if candidate.lstrip().startswith("!"):
            return candidate.strip()
    return None


def runtype(doc: dict) -> str:
    """The document's runtype, lower-cased, defaulting to iMTD-GC."""
    return str(doc.get("runtype", DEFAULT_RUNTYPE)).lower()


def toml_input(doc: dict) -> JobInput:
    """The `JobInput` a CREST TOML describes (D6).

    The method, solvent, charge and multiplicity come from the first
    `[[calculation.level]]`; a level-less file runs CREST's default, GFN2-xTB.
    A missing charge is CREST's default, 0; the log's `Molecular charge` lines
    are never used, because a protonation or deprotonation run prints only its
    products' (D1)."""
    tables = levels(doc)

    names = []
    for level in tables:
        if is_orca_level(level):
            names.append("ORCA")
            continue
        method = level.get("method")
        if method is None:
            continue
        method = str(method)
        names.append(METHOD_NAMES.get(method.lower(), method))
    keywords = names or ["GFN2-xTB"]

    solvent = next(((key, level[key]) for level in tables
                    for key in ("alpb", "gbsa") if key in level), None)
    if solvent is not None:
        keywords.append(f"{SOLVENT_NAMES[solvent[0]]}({solvent[1]})")

    first = tables[0] if tables else {}
    charge = first.get("chrg", first.get("charge"))
    if not isinstance(charge, int):
        charge = 0

    uhf = first.get("uhf")
    threads = doc.get("threads")
    return JobInput(
        keywords=keywords,
        run_types=[RUNTYPE_LABELS.get(runtype(doc), runtype(doc))],
        charge=charge,
        mult=uhf + 1 if isinstance(uhf, int) else 1,
        nprocs=threads if isinstance(threads, int) else None,
        coords_file=doc["input"],
    )


# The hold force a CREST job writes when none is given, in Eh/bohr²; derive's
# --hold-force help and crest.md state this one value.
HOLD_FORCE_DEFAULT = 0.5


def orca_template_text(line: str) -> str:
    """The ORCA template `derive --method orca --orca-input` writes (D1): the
    one `!` line CREST passes to ORCA, to which CREST adds EnGrad and the
    coordinates itself."""
    return line.strip() + "\n"


def write_crest_job(atoms, directory, runtype: str, method: str, note: str,  # noqa: C901, PLR0912, PLR0913
                    charge: int, mult: int, threads: int, solvent: str | None = None,
                    hold=None, force: float = HOLD_FORCE_DEFAULT, md_length_ps: float | None = None,
                    md_temp_k: float | None = None, orca_cmd: str | None = None,
                    orca_template: str | None = None, md_method: str | None = None,
                    quick_mode: str | None = None) -> Draft:
    """Write a NEW CREST job from `atoms` (D7-D10).

    The job is CREST's own TOML input file: `job.toml` names the coordinate
    file, the runtype, the threads, the method, charge, multiplicity and
    solvent, and, for `dynamics`, its length and temperature. `hold` (ORCA's
    0-based atoms, parsed by the caller) writes `job.xcontrol`: a `$constrain`
    block holding the group's shape with `force`, plus, for the runtypes that
    search conformers, `$metadyn` over every other atom. With `method="orca"`
    the level also names `orca_cmd` and `orca_template`, and the template's
    text is written to `job.orcatemplate` beside it. `md_method` writes a
    second level (same charge, multiplicity and solvent) and
    `[dynamics] active = [2]`, so CREST samples at that level and optimises
    the ensemble at the first; `quick_mode` writes CREST's bounded-search flag
    as the one `# orcamon crest flags:` comment line the job file carries.
    Every refusal comes before anything is created, as in `write_draft`."""
    from .commandjob import xtb_ranges
    from .draft import Draft, DraftError, xyz_text

    directory = Path(directory)
    if directory.exists():
        raise DraftError(f"{directory} exists: a draft never goes into an existing directory")
    if not directory.parent.is_dir():
        raise DraftError(f"{directory.parent} does not exist: a draft directory is made in an existing one")
    if hold is not None and runtype in MTD_RUNTYPES and len(hold) == len(atoms):
        raise DraftError("--hold covers every atom: nothing is left for CREST to search")
    if method == "orca" and (orca_cmd is None or orca_template is None):
        raise DraftError("an ORCA level needs orca_cmd and the template text")

    lines = [
        f"# orcamon crest job: {note}",
    ]
    if quick_mode is not None:
        lines.append(f"{FLAGS_PREFIX} --{quick_mode}")
    lines += [
        'input = "job.xyz"',
        f'runtype = "{runtype}"',
        f"threads = {threads}",
    ]
    if hold is not None:
        lines.append('constraints = "job.xcontrol"')
    lines += ["", "[calculation]", "", "[[calculation.level]]",
              f'method = "{method}"', f"chrg = {charge}", f"uhf = {mult - 1}"]
    if method == "orca":
        lines.append(f"orca_cmd = {json.dumps(orca_cmd)}")
        lines.append(f"orca_template = {json.dumps(ORCA_TEMPLATE)}")
    if solvent is not None:
        lines.append(f"alpb = {json.dumps(solvent)}")
    if md_method is not None:
        lines += ["", "[[calculation.level]]",
                  f'method = "{md_method}"', f"chrg = {charge}", f"uhf = {mult - 1}"]
        if solvent is not None:
            lines.append(f"alpb = {json.dumps(solvent)}")
        lines += ["", "[dynamics]", "active = [2]"]
    if runtype == "dynamics":
        lines += ["", "[dynamics]",
                  f"length_ps = {repr(float(md_length_ps))}",
                  "tstep = 2.0", "dump = 100.0",
                  f"temp = {repr(float(md_temp_k))}", "shake = 2"]

    directory.mkdir()
    geometry = directory / "job.xyz"
    geometry.write_text(xyz_text(atoms, note))
    job_path = directory / "job.toml"
    job_path.write_text("\n".join(lines) + "\n")
    if method == "orca":
        (directory / ORCA_TEMPLATE).write_text(orca_template)
    if hold is not None:
        held = xtb_ranges(i + 1 for i in hold)
        free = xtb_ranges(i + 1 for i in range(len(atoms)) if i not in hold)
        block = ["$constrain", f"   atoms: {held}",
                 f"   force constant={force:g}", "   reference=job.xyz"]
        if runtype in MTD_RUNTYPES:
            block += ["$metadyn", f"   atoms: {free}"]
        block.append("$end")
        (directory / "job.xcontrol").write_text("\n".join(block) + "\n")
    return Draft(directory, job_path, geometry, [])


def check_crest_job(job) -> InputCheck:  # noqa: C901, PLR0912, PLR0915
    """What in a CREST TOML would fail or mislead before CREST starts (D12).

    The structure the TOML names must be there and read as atoms to count
    electrons, the runtype must be one CREST knows, and a level that calls
    ORCA is validated: its `orca_cmd`, its `orca_template` or `orca_input`,
    what CREST would refuse in the template, and the CREST 3.1 keys a CREST
    3.0 build stops on, with a warning of what every ORCA level costs. An
    ORCA level must be closed-shell -- a `uhf` other than 0, or a
    `multiplicity` key, is an error, because CREST 3.0.2 gives ORCA the `uhf`
    value as the multiplicity -- and it needs `orca_cmd`, because a level
    without one makes CREST call `orc` and never start ORCA. The
    first level's charge and `uhf` are counted exactly as
    `commandjob.check_command_job` counts a one-line job's; a missing
    constraint or ensemble file, a method orcamon does not name, absent
    threads, an unreadable geometry and an existing output are reported too."""
    from .geometry import ATOMIC_NUMBERS, read_xyz
    from .inputcheck import Finding, InputCheck

    stem = job.state.stem
    file_stem = job.state.file_stem
    doc = read(job.state.path / f"{file_stem}.toml")
    if doc is None:
        return InputCheck(atoms=None, electrons=None, charge=None, mult=None,
                          errors=[Finding("job_file", f"{file_stem}.toml: not a CREST input file")],
                          warnings=[])

    errors: list[Finding] = []
    warnings: list[Finding] = []

    _, flags_problem = read_flags(job.state.path / f"{file_stem}.toml")
    if flags_problem is not None:
        errors.append(Finding("crest_flags", flags_problem))

    coordinate = doc["input"]
    structure = job.state.path / coordinate
    atoms = None
    if not structure.is_file():
        errors.append(Finding("geometry", f"{coordinate}: the input structure does not exist"))
    elif structure.suffix == ".xyz":
        atoms = read_xyz(structure)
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

    rt = runtype(doc)
    if rt not in RUNTYPE_LABELS:
        errors.append(Finding("crest_runtype", f"runtype {rt!r}: CREST does not know it"))

    tables = levels(doc)
    for level in tables:
        if not is_orca_level(level):
            continue
        cmd = level.get("orca_cmd")
        if cmd is None:
            errors.append(Finding(
                "crest_orca_cmd",
                "no orca_cmd: CREST 3.0.2 then calls `orc` and never starts ORCA; "
                "give orca_cmd, the ORCA binary's path"))
        elif not isinstance(cmd, str) or not cmd:
            errors.append(Finding("crest_orca_cmd",
                                  "orca_cmd must be the ORCA executable's path"))
        uhf = level.get("uhf")
        if isinstance(uhf, int) and not isinstance(uhf, bool) and uhf != 0:
            errors.append(Finding(
                "crest_orca_spin",
                f"uhf {uhf} on an ORCA level: CREST 3.0.2 gives ORCA the uhf "
                "value as the multiplicity, so ORCA would not run the spin you "
                "asked for; orcamon supports closed-shell ORCA levels only "
                "(uhf = 0)"))
        if "multiplicity" in level:
            errors.append(Finding(
                "crest_orca_spin",
                "multiplicity on an ORCA level: CREST 3.0.2 reads it as uhf; "
                "orcamon supports closed-shell ORCA levels only (uhf = 0)"))
        template = level.get("orca_template")
        line = level.get("orca_input")
        if template is not None and line is not None:
            errors.append(Finding(
                "crest_orca_level",
                "an ORCA level takes orca_template or orca_input, not both"))
        if template is None and line is None:
            errors.append(Finding(
                "crest_orca_level",
                "an ORCA level needs orca_template: the ORCA input CREST runs"))
        if isinstance(template, str) and not (job.state.path / template).is_file():
            errors.append(Finding(
                "crest_orca_template",
                f"{template}: the ORCA template this level names does not exist"))
        if isinstance(template, str) and (job.state.path / template).is_file():
            text = read_template(job.state.path / template)
            if text is not None:
                for message in template_problems(text, template):
                    errors.append(Finding("crest_orca_template", message))
                if template_is_parallel(text) and shutil.which("mpirun") is None:
                    warnings.append(Finding(
                        "crest_orca_mpirun",
                        f"{template}: PAL makes CREST run ORCA in parallel, which "
                        "needs mpirun, and mpirun is not on PATH"))
        for key in CREST_31_ORCA_KEYS:
            if key in level:
                warnings.append(Finding(
                    "crest_orca_key",
                    f"{key}: only CREST 3.1 reads it on an ORCA level; "
                    "CREST 3.0 stops on a key it does not know"))

    if any(is_orca_level(level) for level in tables):
        label = RUNTYPE_LABELS.get(rt)
        if label in ORCA_RUNS_ITSELF:
            message = (f"an ORCA level on runtype {rt}: a plain ORCA job does this "
                       "faster, because CREST starts ORCA again for every energy "
                       "and gradient")
        else:
            message = (f"an ORCA level on runtype {rt}: CREST runs ORCA for every "
                       "energy and gradient, often thousands of times")
        warnings.append(Finding("crest_orca_cost", message))

    for level in tables:
        method = level.get("method")
        if method is None:
            continue
        method = str(method)
        if method.lower() == "orca" or method.lower() in METHOD_NAMES:
            continue
        warnings.append(Finding(
            "crest_method",
            f"method {method!r}: orcamon names gfn2, gfn1, gfn0 and gfnff"))

    charge = mult = electrons = None
    if numbers is not None:
        first = tables[0] if tables else {}
        value = first.get("chrg", first.get("charge"))
        charge = value if isinstance(value, int) else 0
        uhf = first.get("uhf")
        mult = uhf + 1 if isinstance(uhf, int) else 1
        electrons = sum(numbers) - charge
        if mult < 1 or mult - 1 > electrons:
            errors.append(Finding("parity", f"multiplicity {mult} is impossible "
                                            f"with {electrons} electrons"))
        elif (electrons - (mult - 1)) % 2 != 0:
            errors.append(Finding(
                "parity", f"{electrons} electrons cannot have multiplicity {mult}: "
                          f"it needs an {'odd' if mult % 2 == 0 else 'even'} number"))

    constraints = doc.get("constraints")
    if isinstance(constraints, str) and not (job.state.path / constraints).is_file():
        errors.append(Finding("constraint_file",
                              f"{constraints}: the file the input names does not exist"))

    ensemble = doc.get("input_ensemble", doc.get("ensemble_input"))
    if isinstance(ensemble, str) and not (job.state.path / ensemble).is_file():
        errors.append(Finding("ensemble_file",
                              f"{ensemble}: the file the input names does not exist"))

    if atoms:
        k = len(atoms)
        freeze = doc.get("freeze")
        if freeze is not None:
            for number in re.findall(r"\d+", str(freeze)):
                if int(number) > k:
                    errors.append(Finding(
                        "index_range",
                        f"freeze names atom {int(number)}, but the structure has "
                        f"{k} atoms (1-{k})"))
                    break

    cpus = os.cpu_count()
    threads = doc.get("threads")
    if not isinstance(threads, int):
        warnings.append(Finding("threads", "no threads: CREST runs on 1 thread"))
    elif cpus is not None and threads > cpus:
        warnings.append(Finding("threads", f"threads {threads} is more than "
                                           f"this machine's {cpus} CPUs"))

    if (job.state.path / f"{stem}.out").exists():
        warnings.append(Finding(
            "output_exists", f"{stem}.out exists: run --rerun keeps it as {stem}.out.N"))

    return InputCheck(atoms=len(atoms) if atoms else None, electrons=electrons,
                      charge=charge, mult=mult, errors=errors, warnings=warnings)
