"""Which ORCA jobs live under a directory, and what each is called: a job is
a `<stem>.inp` that reads as an ORCA input.

It used to be a DIRECTORY -- one stem per directory, `job` if present,
otherwise the first alphabetically -- so a directory holding `opt.inp` and
`freq.inp` showed one of them and silently hid the other."""
from __future__ import annotations

import fnmatch
import os
import re
import shlex
import time
from dataclasses import dataclass
from pathlib import Path

from .commandjob import JOB_FILE_SUFFIXES, read_job_file

# Inputs ORCA writes for itself inside a real job's directory, which are not
# jobs of their own: the numerical Hessian's displaced-geometry gradients
# (job_D00159.scfgrad.inp) and the plain gradient helper (job.scfgrad.inp).
_GENERATED_INP_RE = re.compile(r"(?:_D\d+)?\.scfgrad\.inp$")

# How much of an input is read to decide it is ORCA's. The `!` line or the
# first `%` block is near the top of any real input; this bounds the read.
ORCA_INPUT_PROBE_BYTES = 256 * 1024
# An ORCA input has a `!` keyword line, a `%` block or a `*` coordinate line.
# CREST and xtb inputs (`$constrain ... $end`) have none of them.
_ORCA_INPUT_LINE_RE = re.compile(rb"^[ \t]*[!%*]", re.M)

# The fixed-name files xtb and CREST write, which are never logs. A run with
# no log is still a run when they are present; with namespace NS the xtb names
# become `f"{NS}.{name}"`, except `.xtboptok` -> `f".{NS}.xtboptok"` (D2).
XTB_FILES = {"xtbopt.xyz", "xtbopt.log", ".xtboptok", "xtbrestart",
             "xtbout.json", "xtbtopo.mol", "xtbhess.xyz", "xtbscan.log",
             "xtbmdok", "xtb.trj", "xtbsiman.log"}
CREST_FILES = {"crest_input_copy.xyz", "crestopt.log", "crest_best.xyz",
               "crest_conformers.xyz", "crest.energies", "crest_rotamers.xyz",
               "crest_ensemble.xyz", "crest.restart", "crest_dynamics.trj"}
# Names a program writes that look like logs but are not: a name equal to
# one of these, or ending with "." + one, is never probed (D2).
PROGRAM_LOGS = {"xtbopt.log", "crestopt.log", "ensemble_energies.log",
                "g98.out", "xtbscan.log", "xtbsiman.log"}
# `str.endswith` takes the suffixes as one tuple, so the `"." + p` strings
# are built once here, not per directory entry (D11).
_PROGRAM_LOG_SUFFIXES = tuple("." + p for p in PROGRAM_LOGS)
# CREST scratch subdirectories: fixed-name files of a run, not runs of their
# own. discover does not enter them inside a CREST run's directory (D5).
CREST_SCRATCH = ("MDFILES", "calculation.level.*", "TMPCONF*", "METADYN*",
                 "NORMMD*", "OPTIM", "MRMSD", "PROP")
# A log is recognized by the program's banner in its first bytes, never by
# its name (D2); this bounds the read.
LOG_PROBE_BYTES = 64 * 1024
# Launch conventions that make a name a candidate log even without one of the
# usual suffixes (a SLURM `slurm-123.out`, `nohup.out`, `foo.e42`).
LOG_SUFFIXES = (".out", ".log", ".txt", ".stdout", ".stderr")
_LOG_NAME_RE = re.compile(r"^(?:slurm-.*|nohup\.out|.*\.[oe]\d+)$")
# How a launcher script is named; one that calls a program with an existing
# coordinate file is a job that has not run yet (D2).
SCRIPT_SUFFIXES = (".sh", ".slurm", ".sbatch", ".job", ".pbs")
_SCRIPT_CALL_RE = re.compile(r"(?:^|[\s;&|(/])(crest|xtb)\s+(\S+)")

# What `probe_log` has already read, keyed (path, inode, probed size) so a
# log that only grows is not read again (D2).
_LOG_PROBE_CACHE: dict[tuple[str, int, int], tuple[str | None, str | None]] = {}
_LOG_PROBE_CACHE_LIMIT = 10000
# What `looks_like_orca_input` has already decided, keyed (path, inode, size,
# mtime_ns) so a re-listing does not read every `.inp` again (D11).
_INPUT_PROBE_CACHE: dict[tuple[str, int, int, int], bool] = {}
_INPUT_PROBE_CACHE_LIMIT = 10000
# xtb's `program call :` line echoes the command it was run with; the token
# after `--namespace` names the files it writes (D4). Read as bytes: the
# probe should not fail on a byte that is not UTF-8.
_PROGRAM_CALL_RE = re.compile(rb"^[ \t]*program call[ \t]*:[ \t]*(\S.*?)[ \t]*$", re.M)


def looks_like_orca_input(path: Path) -> bool:
    """Whether `path` reads as an ORCA input. A file that cannot be read is
    kept: hiding a job is worse than listing one that is not."""
    try:
        st = path.stat()
    except OSError:
        return True
    key = (str(path), st.st_ino, st.st_size, st.st_mtime_ns)
    cached = _INPUT_PROBE_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        with open(path, "rb") as f:
            head = f.read(ORCA_INPUT_PROBE_BYTES)
    except OSError:
        result = True
    else:
        result = bool(_ORCA_INPUT_LINE_RE.search(head))
    if len(_INPUT_PROBE_CACHE) > _INPUT_PROBE_CACHE_LIMIT:
        _INPUT_PROBE_CACHE.clear()
    _INPUT_PROBE_CACHE[key] = result
    return result


@dataclass(frozen=True)
class JobRef:
    path: Path   # the job's directory, resolved
    stem: str
    label: str   # what the job is called: its directory relative to the root,
                 # plus `/stem` when the directory holds more than one job
    program: str = "orca"  # which program wrote the run (D3)
    # The log's file name in `path`; None for ORCA (whose log is `<stem>.out`)
    # or when no log was found (D2).
    log: str | None = None
    # The stem the run's job file is named by, before discovery renamed the
    # run's stem to keep two runs in one directory apart; None for a run
    # found from a log, fixed files or a launch script (#233).
    job_stem: str | None = None


def is_generated_input(name: str) -> bool:
    return bool(_GENERATED_INP_RE.search(name))


def stems_in(job_dir: Path) -> list[str]:
    """Every job stem in one directory, sorted."""
    try:
        names = os.listdir(job_dir)
    except OSError:
        return []
    return sorted(n[:-4] for n in names
                  if n.endswith(".inp") and not is_generated_input(n)
                  and looks_like_orca_input(job_dir / n))


def probe_log(path: Path) -> tuple[str | None, str | None]:
    """What wrote this file and, for xtb, the namespace it ran under.

    `(None, None)` when the file is ORCA's, is neither program's, or cannot
    be read. The name says nothing -- `> crest.out`, `slurm-123.out` and
    `nohup.out` all hold the same banner -- so the first `LOG_PROBE_BYTES`
    bytes are read and the programs' own banners looked for, earliest first
    (D2)."""
    try:
        st = path.stat()
    except OSError:
        return (None, None)
    key = (str(path), st.st_ino, min(st.st_size, LOG_PROBE_BYTES))
    cached = _LOG_PROBE_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        with open(path, "rb") as f:
            head = f.read(LOG_PROBE_BYTES)
    except OSError:
        result: tuple[str | None, str | None] = (None, None)
    else:
        result = _probe_head(head)
    if len(_LOG_PROBE_CACHE) > _LOG_PROBE_CACHE_LIMIT:
        _LOG_PROBE_CACHE.clear()
    _LOG_PROBE_CACHE[key] = result
    return result


def _probe_head(head: bytes) -> tuple[str | None, str | None]:
    # ORCA's banner wins over everything: an ORCA job can spawn an xtb, whose
    # banner would otherwise make the ORCA log look like an xtb log.
    if b"O   R   C   A" in head:
        return (None, None)
    positions = [at for at in (head.find(b"x T B"), head.find(b"xtb version"),
                               head.find(b"xtb-docking"))
                 if at != -1]
    xtb_at = min(positions) if positions else -1
    crest_at = head.find(b"Conformer-Rotamer Ensemble Sampling Tool")
    if xtb_at != -1 and (crest_at == -1 or xtb_at < crest_at):
        return ("xtb", _namespace_in(head))
    if crest_at != -1:
        return ("crest", None)
    return (None, None)


def _namespace_in(head: bytes) -> str | None:
    m = _PROGRAM_CALL_RE.search(head)
    if m is None:
        return None
    command = m.group(1).decode("utf-8", "replace")
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    if "--namespace" not in tokens:
        return None
    at = tokens.index("--namespace")
    return tokens[at + 1] if at + 1 < len(tokens) else None


def _is_candidate_log(name: str, orca_out: set[str]) -> bool:
    """Whether a directory entry's name can be a log at all; its contents
    decide whether it is one (D2)."""
    if name.startswith(".") or name in orca_out or name.endswith(".property.txt"):
        return False
    if name in PROGRAM_LOGS or name.endswith(_PROGRAM_LOG_SUFFIXES):
        return False
    return name.endswith(LOG_SUFFIXES) or bool(_LOG_NAME_RE.match(name))


def program_files(directory: Path, program: str,
                  namespace: str | None) -> list[Path]:
    """The fixed-name files a program has already written in `directory`,
    sorted by name.

    An xtb run's names carry its namespace -- except `.xtboptok`, which
    becomes `.{NS}.xtboptok` -- and a CREST run's are the same whatever it
    was called (`XTB_FILES`, `CREST_FILES`, D2). Only files that are there
    are returned: with no log, their names and ages are all the run has to
    stand on (D8)."""
    if program == "crest":
        names = CREST_FILES
    elif program == "xtb":
        if namespace is None:
            names = XTB_FILES
        else:
            names = {f".{namespace}.xtboptok" if n == ".xtboptok" else f"{namespace}.{n}"
                     for n in XTB_FILES}
    else:
        return []
    return sorted((p for p in (directory / n for n in names) if p.is_file()),
                  key=lambda p: p.name)


def _fixed_namespaces(names: list[str]) -> set[str | None]:
    """The xtb namespaces the fixed-name files in `names` speak for: `None`
    for the plain names, else the NS the namespaced ones carry (D2)."""
    found: set[str | None] = set()
    for name in names:
        if name in XTB_FILES:
            found.add(None)
        elif name.startswith(".") and name.endswith(".xtboptok"):
            found.add(name[1:-len(".xtboptok")])
        else:
            for fixed in XTB_FILES:
                if not fixed.startswith(".") and name.endswith("." + fixed):
                    found.add(name[:-(len(fixed) + 1)])
                    break
    return found


def _script_names_run(directory: Path, names: list[str], program: str) -> bool:
    """Whether a launcher in `names` calls `program` with an existing
    coordinate file in `directory` (D2)."""
    for name in sorted(names):
        if not name.endswith(SCRIPT_SUFFIXES):
            continue
        path = directory / name
        try:
            if not path.is_file() or path.stat().st_size > LOG_PROBE_BYTES:
                continue
            text = path.read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if line.lstrip().startswith("#"):
                continue
            for m in _SCRIPT_CALL_RE.finditer(line):
                if m.group(1) != program:
                    continue
                coord = m.group(2).strip("'\"")
                if coord.startswith("-"):
                    continue
                if (directory / coord).is_file():
                    return True
    return False


def other_runs(directory: Path, names: list[str],
               orca_stems: list[str]) -> list[tuple[str, str, str | None, str | None]]:
    """The xtb and CREST runs in one directory, as `(program, stem, log,
    job_stem)` sorted by stem.

    Logs are recognized by their contents, whatever they were named (D2).
    One CREST run per directory and one xtb run per namespace: CREST writes
    fixed file names, so a second run overwrites the first, and the newest
    log is the run (D4). A directory with an ORCA job, or with a CREST run,
    yields xtb runs only from logs, never from xtb's files alone (D5). A
    launcher naming a program with an existing coordinate file is a job that
    has not run yet. A stem that clashes with an ORCA stem or an earlier run
    gains its program's name.

    `job_stem` is the stem the run's job file is named by, before that
    rename: `opt` for the run `opt.xtb` discovery makes from `opt.xtb`
    beside `opt.crest` (#233). It is None for a run that has no job file."""
    orca_out = {f"{stem}.out" for stem in orca_stems}
    logs: list[tuple[str, str | None, str, float]] = []
    for name in sorted(names):
        if not _is_candidate_log(name, orca_out):
            continue
        path = directory / name
        try:
            st = path.stat()
        except OSError:
            continue
        if not path.is_file() or st.st_size == 0:
            continue
        program, namespace = probe_log(path)
        if program is not None:
            logs.append((program, namespace, name, st.st_mtime))

    runs: list[tuple[str, str, str | None, str | None]] = []
    taken: set[str] = set()

    def add(program: str, stem: str, log: str | None,
            job_stem: str | None = None) -> None:
        if stem in taken or stem in orca_stems:
            stem = f"{stem}.{program}"
        taken.add(stem)
        runs.append((program, stem, log, job_stem))

    # A job file is the run it commands (D1, D7), before every rule that
    # reads logs or fixed files: it is what `run` would start, and the person
    # sees the job before it has run. Its coordinate file must be here, a
    # stem an ORCA job claims is that job's, and its log is its own
    # `<stem>.out` only when that file was probed as the same program.
    probed = {(entry[0], entry[2]) for entry in logs}
    job_programs: set[str] = set()
    job_logs: set[tuple[str, str]] = set()
    for name in sorted(names):
        suffix = Path(name).suffix
        if suffix not in JOB_FILE_SUFFIXES:
            continue
        program = JOB_FILE_SUFFIXES[suffix]
        stem = Path(name).stem
        if stem in orca_stems:
            continue
        # A CREST run is the TOML beside it when that reads as one (D6): the
        # one-line `<stem>.crest` is the same stem's other spelling, never a
        # second run.
        if (suffix == ".crest" and f"{stem}.toml" in names
                and read_job_file(directory / f"{stem}.toml", "crest") is not None):
            continue
        tokens = read_job_file(directory / name, program)
        if tokens is None:
            continue
        # An xtb docking job names its host and guest files as arguments,
        # not one leading coordinate file (#358).
        coordinates = (tokens[2:4] if program == "xtb" and tokens[1] == "dock"
                       else tokens[1:2])
        if not coordinates or any(coord not in names for coord in coordinates):
            continue
        log = f"{stem}.out" if (program, f"{stem}.out") in probed else None
        if log is not None:
            job_logs.add((program, log))
        job_programs.add(program)
        add(program, stem, log, job_stem=stem)

    # CREST (D4): its newest log, or none when only its files are present.
    # Beside an ORCA job, files alone are not enough (D5). A CREST job file
    # already claimed the run (D7).
    crest_logs = [entry for entry in logs if entry[0] == "crest"]
    if "crest" not in job_programs and (crest_logs or any(name in CREST_FILES for name in names)):
        crest_log = (max(crest_logs, key=lambda e: (e[3], e[2]))[2]
                     if crest_logs else None)
        if crest_log is not None or not orca_stems:
            add("crest", Path(crest_log).stem if crest_log else "crest", crest_log)

    # xtb (D4): one run per namespace, from its newest log. The log a job
    # file runs under is that run's, not a second one (D7).
    groups: dict[str | None, list[tuple[str, str | None, str, float]]] = {}
    for entry in logs:
        if entry[0] == "xtb" and (entry[0], entry[2]) not in job_logs:
            groups.setdefault(entry[1], []).append(entry)
    for namespace, entries in groups.items():
        newest = max(entries, key=lambda e: (e[3], e[2]))
        add("xtb", namespace or Path(newest[2]).stem, newest[2])

    # xtb's fixed-name files, only when no ORCA job and no CREST run claims
    # the directory (D5), and only for namespaces no log already covers.
    # The plain files are skipped when a job file is the directory's xtb run
    # (D7).
    if not orca_stems and not any(run[0] == "crest" for run in runs):
        for namespace in _fixed_namespaces(names):
            if namespace is None and "xtb" in job_programs:
                continue
            if namespace not in groups:
                add("xtb", namespace or "xtb", None)

    # A launch script naming a program no run was found for (D2). A job
    # file's program is a run already (D7).
    found = {run[0] for run in runs}
    for program in ("crest", "xtb"):
        if program not in found and _script_names_run(directory, names, program):
            add(program, program, None)

    return sorted(runs, key=lambda run: run[1])


def _refs_here(directory: Path, rel: str, stems: list[str],
               runs: list[tuple[str, str, str | None, str | None]]) -> list[JobRef]:
    """The refs one directory's ORCA stems and xtb/CREST runs make.

    The label is the directory when it holds one job, else the directory and
    the stem -- one ORCA job beside a run is two jobs, so both gain a stem
    (D2)."""
    count = len(stems) + len(runs)
    refs = [JobRef(directory, stem, rel if count == 1 else _join(rel, stem))
            for stem in stems]
    refs += [JobRef(directory, stem, rel if count == 1 else _join(rel, stem),
                    program, log, job_stem)
             for program, stem, log, job_stem in runs]
    return refs


def refs_in(directory: Path, root: Path) -> list[JobRef]:
    """The refs `discover` would give for this one directory: its ORCA stems
    and its xtb and CREST runs, labelled as `discover` labels them, sorted by
    stem (D2)."""
    directory = directory.resolve()
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    stems = stems_in(directory)
    runs = other_runs(directory, names, stems)
    refs = _refs_here(directory, _rel_or_path(root.resolve(), directory), stems, runs)
    return sorted(refs, key=lambda r: r.stem)


# How recently a directory must have changed for a listing to be trusted
# once (#204, #210). Directory mtimes move in coarse steps, and a file may be
# created empty and get its banner a moment later, so a directory whose mtime
# is younger than this is listed again on later ticks until one listing finds
# it settled.
SETTLE_S = 30.0


@dataclass
class DirListing:
    """One directory as a listing saw it (#210): the refs it yields, the
    directory's mtime when it was listed and the subdirectories that were
    walked. `settled` says the directory's mtime was old enough at listing
    time that one listing can be trusted, so a later tick may skip it while
    its mtime is unchanged."""
    refs: list[JobRef]
    mtime_ns: int | None
    subdirs: tuple[Path, ...]
    settled: bool


def _dir_jobs(directory: Path, filenames) -> tuple[list[str],
                                                   list[tuple[str, str, str | None, str | None]]]:
    """The ORCA stems and xtb/CREST runs one directory's file names make, as
    `discover` counts them."""
    stems = sorted(
        f[:-4] for f in filenames
        if f.endswith(".inp") and not is_generated_input(f)
        and looks_like_orca_input(directory / f)
    )
    return stems, other_runs(directory, list(filenames), stems)


def _child_dirs(directory: Path, names, rel: str, exclude, crest_run: bool) -> list[Path]:
    """The subdirectories a listing walks, sorted: hidden and excluded
    directories are skipped, a CREST run's scratch directories are not
    entered, and a symlinked directory is not followed (the same rules
    `discover` applies)."""
    kept = []
    for name in names:
        if name.startswith(".") or _excluded(_join(rel, name), exclude):
            continue
        if crest_run and any(fnmatch.fnmatchcase(name, g) for g in CREST_SCRATCH):
            continue
        path = directory / name
        if path.is_symlink():
            continue
        kept.append(path)
    return sorted(kept, key=lambda path: path.name)


def _listing_state(directory: Path, rel: str, filenames, dirnames,
                   exclude, now: float) -> DirListing:
    """One directory's listing: its refs, mtime, subdirectories and whether
    its mtime is settled. Shared by the full walk and a re-listing, so the
    two cannot disagree (#210)."""
    stems, runs = _dir_jobs(directory, filenames)
    crest_run = any(run[0] == "crest" for run in runs)
    refs = [ref for ref in _refs_here(directory, rel, stems, runs)
            if not _excluded(ref.label, exclude)]
    try:
        mtime_ns = directory.stat().st_mtime_ns
        settled = now - mtime_ns / 1e9 >= SETTLE_S
    except OSError:
        mtime_ns, settled = None, False
    return DirListing(refs, mtime_ns,
                      tuple(_child_dirs(directory, dirnames, rel, exclude, crest_run)),
                      settled)


def discover(root: Path, exclude: tuple[str, ...] | list[str] = (),
             states: dict[Path, DirListing] | None = None) -> list[JobRef]:
    """Every job under `root`, sorted by label: the full walk.

    Hidden directories are skipped (a `.git` or a `.venv` holds no job
    worth watching and can be large). `exclude` takes shell globs, matched
    against each job's label and against every directory's path relative to
    the root -- a matched directory is not descended into. An xtb or CREST
    run is a job too (D2); a CREST run's scratch subdirectories are not
    entered inside its directory (D5).

    With `states`, the walk also fills it with each directory's `DirListing`,
    so a `Listing` can keep the tree afterwards without walking it a second
    time (#210)."""
    root = root.resolve()
    found = {} if states is None else states
    found.clear()
    now = time.time()
    refs: list[JobRef] = []
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        rel = _rel(root, here)
        stems, runs = _dir_jobs(here, filenames)
        crest_run = any(run[0] == "crest" for run in runs)
        dirnames[:] = sorted(
            d for d in dirnames
            if not d.startswith(".") and not _excluded(_join(rel, d), exclude)
            and not (crest_run and any(fnmatch.fnmatchcase(d, g) for g in CREST_SCRATCH))
            and not (here / d).is_symlink()
        )
        state = _listing_state(here, rel, filenames, dirnames, exclude, now)
        found[here] = state
        refs.extend(state.refs)
    return sorted(refs, key=lambda r: r.label)


class Listing:
    """The tree's jobs, walked once and then kept by re-listing the
    directories that changed, plus any still settling (#204, #210).

    `refresh` costs one `stat` per known directory: a directory whose mtime
    moved is listed again, and one that was younger than `SETTLE_S` when it
    was last listed is listed again until a listing finds it settled. A
    re-listed directory that holds a new subdirectory has that subtree
    walked; one that lost a subdirectory drops it and its refs. The rules
    `discover` applies hold here too, and `refs()` matches `discover`'s
    order.
    """

    def __init__(self, root: Path, exclude: tuple[str, ...] | list[str] = (),
                 states: dict[Path, DirListing] | None = None) -> None:
        self.root = root.resolve()
        self.exclude = tuple(exclude)
        self._dirs: dict[Path, DirListing] = {}
        if states is None:
            discover(self.root, self.exclude, self._dirs)
        else:
            self._dirs.update(states)

    def refs(self) -> list[JobRef]:
        """Every job the tree holds now, sorted by label as `discover` sorts
        them."""
        return sorted((ref for state in self._dirs.values() for ref in state.refs),
                      key=lambda ref: ref.label)

    def refresh(self, now: float | None = None) -> list[JobRef]:
        """Re-list the directories that changed, then return every job.

        One `stat` per known directory. A settled directory whose mtime is
        unchanged costs nothing more; a new, changed or unsettled one is
        listed, and a subtree a new subdirectory brings is walked."""
        now = time.time() if now is None else now
        for directory in list(self._dirs):
            state = self._dirs.get(directory)
            if state is None:
                continue
            try:
                mtime_ns = directory.stat().st_mtime_ns
            except OSError:
                self._drop(directory)
                continue
            if state.settled and state.mtime_ns == mtime_ns:
                continue
            self._relist(directory, now)
        return self.refs()

    def _relist(self, directory: Path, now: float) -> None:
        """List one directory again, walk any new subtree and drop refs of a
        subdirectory that is gone."""
        try:
            entries = list(os.scandir(directory))
        except OSError:
            self._drop(directory)
            return
        try:
            filenames = [entry.name for entry in entries if not entry.is_dir()]
            dirnames = [entry.name for entry in entries if entry.is_dir()]
        except OSError:
            self._drop(directory)
            return
        previous = self._dirs.get(directory)
        state = _listing_state(directory, _rel(self.root, directory),
                               filenames, dirnames, self.exclude, now)
        self._dirs[directory] = state
        if previous is not None:
            gone = set(previous.subdirs) - set(state.subdirs)
            for child in gone:
                self._drop(child)
        for child in state.subdirs:
            if child not in self._dirs:
                self._walk(child, now)

    def _walk(self, directory: Path, now: float) -> None:
        """Walk a subtree the incremental rule has not seen before, recording
        each directory's listing."""
        try:
            entries = list(os.scandir(directory))
            filenames = [entry.name for entry in entries if not entry.is_dir()]
            dirnames = [entry.name for entry in entries if entry.is_dir()]
        except OSError:
            return
        state = _listing_state(directory, _rel(self.root, directory),
                               filenames, dirnames, self.exclude, now)
        self._dirs[directory] = state
        for child in state.subdirs:
            self._walk(child, now)

    def _drop(self, directory: Path) -> None:
        """Forget one directory and everything below it."""
        state = self._dirs.pop(directory, None)
        if state is not None:
            for child in state.subdirs:
                self._drop(child)


def label_for(root: Path, job_dir: Path, stem: str) -> str:
    """The label `discover` would give this job -- or, for a directory
    outside the root, its path as it stands."""
    job_dir = job_dir.resolve()
    refs = refs_in(job_dir, root)
    rel = _rel_or_path(root.resolve(), job_dir)
    return rel if len(refs) <= 1 else _join(rel, stem)


def _rel(root: Path, path: Path) -> str:
    rel = str(path.relative_to(root))
    return "." if rel in ("", ".") else rel


def _rel_or_path(root: Path, path: Path) -> str:
    """A directory's label under `root`, or its path when it is outside."""
    try:
        return _rel(root, path)
    except ValueError:
        return str(path)


def _join(rel: str, name: str) -> str:
    return name if rel == "." else f"{rel}/{name}"


def _excluded(path: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(path, p) or fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], p)
               for p in patterns)


def relative_label(root: Path, job_dir: Path) -> str:
    return str(job_dir.resolve().relative_to(root.resolve()))


def short_label(label: str, width: int) -> str:
    """Keep the distinguishing END of a job path (plus a head segment for
    reaction context), not naive left-to-right truncation."""
    if len(label) <= width:
        return label
    parts = label.split("/")
    # the reaction/molecule folder, one level in -- distinguishes two
    # reactions whose stage names (rc/ts/pc/attempt*) otherwise match
    head = parts[1] if len(parts) > 2 else parts[0]

    def fit_tail(budget: int) -> list[str]:
        tail_parts: list[str] = []
        for part in reversed(parts[1:] if len(parts) > 2 else parts):
            candidate = "/".join([part, *tail_parts])
            if len(candidate) > budget:
                break
            tail_parts.insert(0, part)
        return tail_parts

    tail_parts = fit_tail(width - len(head) - 2)  # "/…" separator
    if not tail_parts:
        tail_parts = fit_tail(width - 2)  # drop the head, tail alone
        if not tail_parts:
            return "…" + parts[-1][-(width - 1):]
        return "…/" + "/".join(tail_parts)
    return f"{head}/…/{'/'.join(tail_parts)}"
