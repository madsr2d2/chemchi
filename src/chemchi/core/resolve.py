"""A JOB argument on the command line -> the job it names.

Tried in order: an existing path (a job directory, or a job's input or log
file, or a path a pruned step renamed), then the job's label under the root -- exactly, then as a
case-sensitive substring. Anything ambiguous is refused with the candidates rather than
guessed at: an agent that asked about `ts` and was answered about `ts5`
would report the wrong job's numbers with confidence."""
from __future__ import annotations

from pathlib import Path

from .commandjob import JOB_FILE_SUFFIXES
from .discovery import JobRef, discover, label_for, probe_log, refs_in, stems_in
from .parser import Program
from .paths import pool_folder
from .pot_records import pruned_path

MAX_CANDIDATES = 20


class ResolveError(Exception):
    """The argument names no job, or more than one. The message says which
    and lists up to MAX_CANDIDATES of them."""


class _NoJobHere(ResolveError):
    """An existing directory with no job in it -- not yet a failure."""


def _candidates(labels: list[str]) -> str:
    shown = "\n".join(f"  {label}" for label in labels[:MAX_CANDIDATES])
    more = len(labels) - MAX_CANDIDATES
    return shown + (f"\n  ... and {more} more" if more > 0 else "")


def resolve(arg: str, root: Path, exclude: tuple=(), cwd: Path | None = None) -> JobRef:
    """The job `arg` names under `root`. A relative path is tried from `cwd`
    -- the process's working folder unless the caller reads in another one --
    and then from `root`."""
    root = root.resolve()
    path_error = None
    for base in (Path.cwd() if cwd is None else cwd, root):
        path = (base / arg) if not Path(arg).is_absolute() else Path(arg)
        # A path inside a pruned step, named before the prune, resolves
        # through the step's rename map.
        if not path.exists():
            path = pruned_path(path) or path
        if path.exists():
            try:
                return _from_path(path, root)
            except _NoJobHere as exc:
                # `ts` names a directory, but the job is `ts/final`: a label
                # match can still find it, so try that before refusing.
                path_error = str(exc)
                break

    refs = discover(root, exclude)
    exact = [r for r in refs if r.label == arg]
    if exact:
        return exact[0]
    matches = [r for r in refs if arg in r.label]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ResolveError(path_error or f"no job matches {arg!r} under {root}")
    raise ResolveError(
        f"{arg!r} matches {len(matches)} jobs under {root}; name one:\n"
        + _candidates([r.label for r in matches])
    )


def _from_path(path: Path, root: Path) -> JobRef:  # noqa: C901
    path = path.resolve()
    if path.is_file():
        directory = path.parent
        # A job file names the run it commands: the ref carries its program,
        # its stem and the stem the file is named by, which discovery may have
        # renamed the run away from.
        if path.suffix in JOB_FILE_SUFFIXES:
            program = JOB_FILE_SUFFIXES[path.suffix]
            match = next((ref for ref in refs_in(directory, root)
                          if ref.program == program
                          and path.stem in (ref.stem, ref.job_stem)), None)
            if match is not None:
                return match
        # An ORCA `.inp`/`.out` resolves by its name as it always has; a file
        # that carries another program's banner is that run's log.
        if path.suffix in (".inp", ".out") and (
                path.stem in stems_in(directory) or probe_log(path)[0] is None):
            return JobRef(directory, path.stem, label_for(root, directory, path.stem))
        match = next((ref for ref in refs_in(directory, root) if ref.log == path.name), None)
        if match is not None:
            return match
        raise ResolveError(f"{path} is not a job's input or log")
    refs = refs_in(path, root)
    if refs:
        if len(refs) == 1:
            return refs[0]
        candidates = [
            f"{path / (ref.stem + '.inp')}" if ref.program == Program.ORCA
            else str(path / ref.log) if ref.log is not None
            else str(path)
            for ref in refs
        ]
        raise ResolveError(
            f"{path} holds {len(refs)} jobs; name the file instead:\n"
            + _candidates(candidates)
        )
    # A docking pool: a folder of `a<N>-b<M>` pair jobs or `g<N>` xtb docking
    # jobs, read as one path so `--point` addresses the poses by their pool
    # number.
    if (any(path.glob("a*-b*/final_structures.xyz"))
            or any(path.glob("g*/final_structures.xyz"))):
        return JobRef(path, "pool", label_for(root, path, "pool"), program="xtb")
    # A step's pool: a supplied search's or an ETKDG ensemble's conformers
    # beside the step's record of them, read as one path so a docking takes
    # them by frame number.
    if pool_folder(path):
        return JobRef(path, "pool", label_for(root, path, "pool"), program="crest")
    # A directory with an output but no input -- a copied result, say.
    stems = sorted(p.stem for p in path.glob("*.out"))
    if not stems:
        raise _NoJobHere(f"no ORCA job (.inp or .out) in {path}")
    if len(stems) > 1:
        raise ResolveError(
            f"{path} holds {len(stems)} jobs; name the file instead:\n"
            + _candidates([f"{path / s}.inp" for s in stems])
        )
    return JobRef(path, stems[0], label_for(root, path, stems[0]))
