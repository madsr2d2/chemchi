"""The exploration's runtime: what a tier runs with, the folder it holds,
and the chain of `chemchi` lines it runs.

A tier's options are plain values the command line filled in; this module
turns them into the environment the binaries are found in and the folder's
Candidates document. A tier that writes holds its Reaction folder through
`folder_lock`, whose record (`route.pid`) a status read and a second tier
both see, and a route that a person stops leaves a stop marker
(`route.stopped`) in its place. `drive` runs a chain's steps through the
arm's own `chemchi`, resuming what the folder already holds.
"""
from __future__ import annotations

import contextlib
import dataclasses
import os
import signal
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from . import candidates, chain, consent, envfile, liveness, runner
from .pot_shared import (PotStepError, Failure, INTERRUPTED, ROUTE_PID,
                             ROUTE_STOPPED, Refused, Stopped, TIMEOUT,
                             TimedOut, USAGE, dir_lock)
from .pot_records import (Plan, partner_jobs, read_candidates,
                              write_candidates)


@dataclass(frozen=True)
class PotStepRequest:
    """What a `pot` step action asks for, as plain values."""
    root: Path
    liveness: str
    quiet_after: float
    no_cache: bool
    folder: str
    status: bool
    all_rows: bool
    plan_only: bool
    ts: bool
    no_irc: bool
    solvent: str | None
    ceiling: float | None
    starts: int | None
    every_candidate: bool
    pool: list | None
    crest_ok: list | None
    crest_floor: int | None
    refresh_crest: list | None
    orca: str | None
    xtb: str | None
    crest: str | None
    cores: int | None
    no_early_stop: bool = False
    irc: str | None = None
    species: bool = False
    prune: bool = False
    show_grids: bool = False


def environment(options: PotStepRequest) -> tuple[Path, dict[str, str]]:
    """The environment a binary is resolved in for a command that is not
    `run`: the nearest `.chemchi.env` at or above the root, merged UNDER the
    process environment so the process still wins on a clash. Returns `(the file looked for, the mapping)`. A
    malformed file is an error, as it is for `run`; a missing one is not."""
    path = envfile.find(options.root) or options.root / envfile.ENV_FILE_NAME
    try:
        values = envfile.read(path)
    except envfile.EnvFileError as exc:
        raise PotStepError(str(exc)) from None
    return path, {**(values or {}), **os.environ}


def read_document(options: PotStepRequest) -> candidates.Candidates:
    """The step's Candidates, or an error naming its document."""
    try:
        return read_candidates(Path(options.folder))
    except candidates.CandidatesFileError as exc:
        raise PotStepError(str(exc)) from None


def cores(options: PotStepRequest) -> int:
    """The physical cores an exploration divides between its single-core
    xtb processes: `--cores` when given, else the machine's."""
    if options.cores is not None:
        if options.cores < 1:
            raise PotStepError("--cores takes at least 1")
        return options.cores
    from .inputcheck import physical_cores

    return physical_cores() or 1


def name_of(value: str | None) -> str | None:
    """A `--solvent` value as the run's ALPB name: None for gas phase."""
    if value is None:
        return None
    name = value.strip()
    return None if name.lower() in ("none", "gas", "gas-phase",
                                    "gasphase") else name


def plan_solvent(options: PotStepRequest, document: candidates.Candidates,
                 plan: Plan | None) -> tuple[str | None, str | None]:
    """The run's ALPB solvent, None for gas phase, and how this plan knows it:
    `consent.SUPPLIED` when `--solvent` named it, `consent.DEFAULT` when a
    first plan takes the gas phase as its default, and None when the folder's
    plan already holds it. The first plan must name it; a later one that names
    a different solvent is refused."""
    held = None if plan is None else name_of(plan.solvent)
    if options.solvent is not None:
        named = name_of(options.solvent)
        if plan is not None and named != held:
            raise PotStepError(f"pot ts: this folder's solvent is "
                               f"{held or 'none'}: later plans read it from "
                               "the step's plan")
        return named, consent.SUPPLIED
    if plan is not None:
        return held, None
    if document.solvent is not None:
        return name_of(document.solvent), None
    raise PotStepError("pot ts needs the solvent: --solvent NAME "
                       "(ALPB) or --solvent none (gas phase)")


def record_starts(options: PotStepRequest, document: candidates.Candidates,
                  path: Path) -> None:
    """Store `--starts N` in the step's Candidates before a tier reads it."""
    if options.starts is None:
        return
    if options.starts < 1:
        raise PotStepError("--starts takes at least 1")
    document.starts = options.starts
    consent.note(document, "starts", consent.SUPPLIED)
    write_candidates(path, document)


def pair_charge_mult(arm: chain.ArmLike, tree: Path | str,
                     document: candidates.Candidates | dict) -> tuple:
    """The system's charge and multiplicity, from each partner job's own
    input: two partners' combined as the docking combines them, one
    molecule's own."""
    document = candidates.as_candidates(document)
    reader = chain.Reader(arm, tree)
    if len(document.partners) == 1:
        found = reader.input(partner_jobs(document)["A"]) or {}
        data = found.get("input") or {}
        return int(data.get("charge") or 0), max(1, int(data.get("mult") or 1))
    charge, mult = 0, 1
    for name, job in sorted(partner_jobs(document).items()):
        found = reader.input(job) or {}
        data = found.get("input") or {}
        charge += int(data.get("charge") or 0)
        mult += int(data.get("mult") or 1) - 1
    return charge, max(1, mult)


# --------------------------------------------------------------------------
# The folder's record
# --------------------------------------------------------------------------
def _pid_path(tree: Path | str) -> Path:
    return Path(tree) / ROUTE_PID

def _stopped_path(tree: Path | str) -> Path:
    return Path(tree) / ROUTE_STOPPED

def write_route_pid(tree: Path | str, kind: str = "route") -> None:
    """Record this process as the owner of the folder's jobs, before it
    starts any of them. `kind` is `route` for the TS tier and
    `plan` for the plan tier: both hold the folder against a second writing
    tier, but only a route runs scans and guesses, so only its
    record speaks for them in a status read."""
    pid = os.getpid()
    _pid_path(tree).write_text(
        f"{pid} {socket.gethostname()} {runner.start_ticks(pid) or 0} {kind}\n")

def clear_route_pid(tree: Path | str) -> None:
    """Remove the route record, only when it is this process's: a second
    `pot ts` on the folder must not erase the first's."""
    try:
        fields = _pid_path(tree).read_text().split()
    except OSError:
        return
    if fields and fields[0] != str(os.getpid()):
        return
    try:
        _pid_path(tree).unlink()
    except OSError:
        pass

def clear_route_stopped(tree: Path | str) -> None:
    try:
        _stopped_path(tree).unlink()
    except OSError:
        pass

def write_route_stopped(tree: Path | str) -> None:
    _stopped_path(tree).write_text("stopped\n")

def _folder_owner(tree: Path | str) -> str | None:
    """The kind of writing tier holding the folder: `plan` or `route` while
    its record names a live process, else None. A refusal names the tier it
    found, so a second tier is told what is running."""
    if route_owner(tree, plans=True) != "running":
        return None
    try:
        fields = _pid_path(tree).read_text().split()
    except OSError:
        return None
    return fields[3] if len(fields) > 3 else "route"


def _owner_text(owner: str) -> str:
    """How a refusal names the writing tier `_folder_owner` found: a `pot ts`
    that is still planning, or one that runs the route."""
    if owner == "prune":
        return "a pot prune"
    return "another pot ts (planning)" if owner == "plan" else "another pot ts"


# The writing tiers whose hold owns no job: a plan docking before its route,
# and a prune folding a finished step. Neither makes a job read `running`.
HOLDS_NO_JOBS = ("plan", "prune")


def route_owner(tree: Path | str, plans: bool = False) -> str | None:  # noqa: C901
    """The route that owns the folder's jobs: `running` while the pid it
    wrote is alive, `stopped` when it left its stop marker, `failed` when it
    wrote a pid and that process is gone without a stop, and None when no
    route record exists. Reads a live process and no output.

    A live plan's or prune's record isn't a route: unless `plans`, it reads
    as though the record were absent, so a stopped route's jobs still read `stopped`
    while a later plan docks."""
    tree = Path(tree)
    try:
        fields = _pid_path(tree).read_text().split()
    except OSError:
        fields = []
    if fields:
        try:
            pid = int(fields[0])
        except ValueError:
            pid = None
        if pid is not None:
            host = fields[1] if len(fields) > 1 else None
            ticks = 0
            if len(fields) > 2:
                try:
                    ticks = int(fields[2])
                except ValueError:
                    ticks = 0
            same_host = host is None or host == socket.gethostname()
            if same_host and runner.alive(pid) \
                    and (not ticks or runner.start_ticks(pid) == ticks):
                if plans or (fields[3] if len(fields) > 3
                             else "route") not in HOLDS_NO_JOBS:
                    return "running"
                return "stopped" if _stopped_path(tree).is_file() else None
        if _stopped_path(tree).is_file():
            return "stopped"
        return "failed"
    if _stopped_path(tree).is_file():
        return "stopped"
    return None


# The folders this process holds, each with the stack of tier kinds nested
# in it: the outermost entry wrote the record and is the one that clears it.
_HELD: dict[Path, list[str]] = {}


@contextlib.contextmanager
def folder_lock(tree: Path | str, kind: str) -> Iterator[None]:
    """Hold the folder for a writing tier of `kind` (`plan` or `route`) for
    the block: acquire an advisory exclusive flock on the folder, refuse when
    another tier holds it, write this process's record, and clear it on every
    exit path. A tier nested in one this process already holds (the route
    inside a `pot ts` that planned) rewrites the record's kind and hands the
    outer kind back when it leaves, so the folder is never unheld between the
    two."""
    key = Path(tree).resolve()
    kinds = _HELD.get(key)
    if kinds is not None:
        kinds.append(kind)
        try:
            write_route_pid(tree, kind)
            yield
        finally:
            kinds.pop()
            write_route_pid(tree, kinds[-1])
        return

    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(dir_lock(tree, blocking=False))
        except BlockingIOError:
            blocked_owner = _folder_owner(tree) or "route"
            raise PotStepError(f"pot ts: {_owner_text(blocked_owner)} is running on "
                               f"{tree}; wait for it, or stop it, before "
                               "running a tier that writes") from None
        owner = _folder_owner(tree)
        if owner is not None:
            raise PotStepError(f"pot ts: {_owner_text(owner)} is running on "
                               f"{tree}; wait for it, or stop it, before "
                               "running a tier that writes")
        _HELD[key] = [kind]
        try:
            write_route_pid(tree, kind)
            yield
        finally:
            del _HELD[key]
            clear_route_pid(tree)


@contextlib.contextmanager
def signal_handlers(handler: signal.Handlers | Callable[..., object] | None):
    """Install `handler` for SIGTERM and SIGINT for the block, restoring
    whatever was there before on every exit path."""
    previous = previous_int = None
    try:
        previous = signal.signal(signal.SIGTERM, handler)
    except (ValueError, AttributeError):
        pass
    try:
        previous_int = signal.signal(signal.SIGINT, handler)
    except (ValueError, AttributeError):
        pass
    try:
        yield
    finally:
        for number, saved in ((signal.SIGTERM, previous),
                              (signal.SIGINT, previous_int)):
            if saved is None:
                continue
            try:
                signal.signal(number, saved)
            except (ValueError, AttributeError):
                pass


# --------------------------------------------------------------------------
# Running the chain's lines
# --------------------------------------------------------------------------
def normal_termination(path: Path | str) -> bool:
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return False
    return any(line.strip() == "normal termination of xtb"
               for line in text.splitlines())


class Arm:
    """What `core.chain` needs of a caller: the environment a step runs with,
    and, for a caller that runs another installed tree's code (a benchmark
    arm), the folder its `chemchi` is in. Without one a step starts as
    `python -m chemchi` under this interpreter (`chain.process_command`)."""

    def __init__(self, bin_dir: Path | str | None, environment: dict):
        self.bin = None if bin_dir is None else Path(bin_dir)
        self.environment = dict(environment)

    def check_env(self, tree: Path | str) -> dict[str, str]:
        env = dict(self.environment)
        env["PWD"] = str(tree)
        env.pop("CHEMCHI_ROOT", None)
        return env

    def root_env(self, tree: Path | str, driver: str) -> dict:
        return self.check_env(tree)

def step_environment() -> dict:
    """The environment an `chemchi` step runs with: this process's, with this
    checkout's source first on `PYTHONPATH`, so `python -m chemchi` imports
    the code that runs the exploration."""
    env = dict(os.environ)
    source = str(Path(__file__).resolve().parents[2])
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = source + (os.pathsep + existing if existing else "")
    return env

def stop_jobs(arm: Arm, tree: Path | str, env: dict, jobs: list | set,
              grace: float = 1) -> None:
    """Stop the jobs this run started, by their folder and only those,
    through what `chemchi stop` does. `chain.stop_children`
    has already stopped the run's own `chemchi` children, so this starts the
    stop command directly rather than through that (stopped) child table."""
    for job in sorted({str(item) for item in jobs if item}):
        try:
            subprocess.run([*chain.process_command(arm),
                            *chain.Stop(job, grace).words()],
                           cwd=tree, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True)
        except OSError:
            continue

@contextlib.contextmanager
def interrupt_signals():
    """A SIGTERM or Ctrl-C during a planning tier stops the run's children
    and ends the command through `KeyboardInterrupt`, so the caller can write
    the species summary from what finished and exit 130. The handler only
    raises: the children's lock is not reentrant, and a signal that lands
    while this thread holds it would wait on itself forever."""
    def interrupt(signum, frame):
        raise KeyboardInterrupt

    with signal_handlers(interrupt):
        try:
            yield
        except KeyboardInterrupt:
            chain.stop_children()
            raise

def preexisting_jobs(tree: Path | str) -> set:
    """Every job folder the tree already holds, so a draft a cut run left is
    run again rather than written again."""
    found = set()
    for pattern in ("job.inp", "job.toml", "job.xtb"):
        for path in Path(tree).rglob(pattern):
            found.add(str(path.parent.relative_to(tree)))
    return found

def _ended(view, job: str, fallback: str = "") -> Failure | None:
    """The `Failure` a job that ended badly makes, or None when it did not:
    `failed` for an ORCA error, `killed` for a job stopped from outside."""
    end = chain.job_end(view, job)
    if end.kind == "failed":
        return Failure(job, end.reason or fallback or "failed")
    if end.kind == "killed":
        return Failure(job, f"stopped: {end.reason}" if end.reason
                       else "stopped", kind="killed")
    return None

def drive(arm: Arm, tree: Path | str, env: dict, view: chain.View,  # noqa: C901, PLR0912, PLR0913, PLR0915
          steps: list, preexisting: set,
          progress: Callable[[str], None] | None = None,
          on_start: Callable[[str], None] | None = None,
          chunked: set | None = None,
          on_chunk: Callable[[str], None] | None = None) -> Failure | None:
    """Run a chain's steps, resuming what the tree holds. Returns the
    step whose job ended badly as a `Failure`, or None when every step ran. A
    cut wait and a wait that timed out with its job still running raise
    `Stopped` (the whole command stops); a `run` or `derive` the program
    refused raises `Refused` (that EC ends): neither records a failure.
    `progress`, when given, is told each job as it starts;
    `on_start`, when given, is told each job this call starts, and never one
    that was already running. A job in `chunked` waits in
    chunks: a `wait` that times out while the job lives is run again, with
    `on_chunk` told once per chunk it outlived, and a job that has gone ends
    the loop."""
    running_at_start = ({path.resolve()
                         for path, entry in liveness.ProcessProbe()
                         .snapshot().items() if entry.alive}
                        if on_start is not None else set())
    for step in steps:
        line = step.line()
        if isinstance(step, (chain.Mkdir, chain.Move)):
            try:
                chain.execute(arm, tree, env, step)
            except OSError as exc:
                return Failure(line, str(exc))
            continue
        verb = step.words()[0]
        job = getattr(step, "job", "")
        derived = isinstance(step, chain.DeriveCrest)
        if verb == "run" and progress is not None:
            progress(f"job: {job}")
        if derived:
            draft = step.draft
            (Path(tree) / Path(draft).parent).mkdir(parents=True, exist_ok=True)
            if draft in preexisting and not view.finished(draft):
                # The interrupted run wrote this draft; the run step after it
                # starts it again.
                continue
        if verb == "run" and job in preexisting and not view.finished(job) \
                and not step.rerun:
            # The tree's unfinished job is started again, as a rerun of a
            # stopped or killed arm does.
            step = dataclasses.replace(step, rerun=True)
        if verb == "run" and on_start is not None:
            # Record only a job this run starts: one already running is the
            # tree's, and the run line refuses it.
            if (Path(tree) / job).resolve() not in running_at_start:
                on_start(job)
        draft = step.draft if derived else ""
        done = chain.execute(arm, tree, env, step)
        if verb == "wait" and job in (chunked or ()):
            chunks = 0
            while done is not None and done.returncode == TIMEOUT \
                    and chain.job_end(view, job).kind == "running":
                # The search outlived this chunk and is still alive: one
                # progress line, then the same wait again. No total cap.
                chunks += 1
                if on_chunk is not None:
                    on_chunk(f"{job}: still running · chunk {chunks} · "
                             "waiting again")
                done = chain.execute(arm, tree, env, step)
        if done is None:
            raise Stopped(f"{job or line}: the run was stopped")
        if done.returncode < 0 or done.returncode == INTERRUPTED:
            raise Stopped(f"{job or line}: the run was interrupted")
        if done.returncode != 0:
            text = (done.stdout + done.stderr).strip()[-300:]
            if derived:
                # `derive` refused the draft (a folder in its way, a blocked
                # path): this EC ends with the note.
                raise Refused(f"{draft or job or line}: {text or 'refused'}")
            if verb == "run":
                # `run` refused the command, so the job never started: no
                # output, no failure. The next call starts it once the input
                # is fixed. A run that started and whose program died
                # at once exits EXIT_JOB_BAD instead, and is a failure like
                # any other.
                if done.returncode == USAGE:
                    raise Refused(f"{job or line}: {text or 'refused'}")
                if job and normal_termination(Path(tree) / job / "job.out"):
                    # `run` can report an exit inside its settle window for a
                    # program that actually finished: its own termination line
                    # is the finish.
                    continue
                return _ended(view, job, text) or Failure(job, text or "failed",
                                                          kind="killed")
            if verb == "wait":
                ended = _ended(view, job)
                if ended is None:
                    shown = chain.job_end(view, job).status or "unknown"
                    raise TimedOut(
                        f"{job}: the wait stopped before it finished"
                        f" ({text or shown})")
                return ended
            return Failure(job or line, text or "failed")
        if verb == "wait":
            ended = _ended(view, job)
            if ended is not None:
                return ended
    return None
