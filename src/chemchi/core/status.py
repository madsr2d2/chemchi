"""What a job's status IS, and what about it needs a person.

Status answers one question -- where is the job in its life -- and answers it
from evidence, first match wins. ORCA terminating normally says the PROGRAM
finished; whether the CHEMISTRY did is the separate findings list
`attention()`, and a finished job can carry any number of them.

A job whose process is gone with no termination line is STOPPED when a
person, a time limit or a lost node ended it -- ORCA reported no error -- and
a liveness source that cannot tell (`alive is None`) never produces it.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from . import logtext, runner
from .liveness import QUIET_AFTER_S, Liveness
from .orca_input import JobInput
from .parser import JobState, Program
from .units import format_age

# How each program is spelled in a message or a row. Defined once, here, and
# imported wherever a program needs naming.
PROGRAM_NAMES = {"orca": "ORCA", "xtb": "xtb", "crest": "CREST"}


class Status(Enum):
    NOT_RUN = "not run"
    QUEUED = "queued"
    FAILED = "failed"
    FINISHED = "finished"
    RUNNING = "running"
    QUIET = "quiet"
    STOPPED = "stopped"


# The statuses a command answers with exit 1: the job (or run) did not end
# well, whatever else it printed.
BAD = frozenset({Status.FAILED.value, Status.STOPPED.value})


# Statuses a job does not leave without a re-run.
TERMINAL = frozenset({Status.FAILED, Status.FINISHED, Status.STOPPED})

TS_RUN_TYPES = frozenset({"optts", "scants", "neb-ts", "zoom-neb-ts"})
OPT_RUN_TYPES = frozenset({
    "opt", "copt", "zopt", "gdiis-opt", "looseopt", "normalopt", "tightopt", "verytightopt",
})
# The run types that ASK for frequencies: a job with one of them owes a
# frequency result, whether or not it also optimizes.
FREQ_RUN_TYPES = frozenset({"freq", "numfreq", "anfreq"})


def output_age(state: JobState, now: float | None = None) -> float | None:
    if state.mtime is None:
        return None
    return max(0.0, (time.time() if now is None else now) - state.mtime)


def compute_status(
    state: JobState,
    liveness: Liveness | None,
    now: float | None = None,
    quiet_after: float = QUIET_AFTER_S,
) -> Status:
    alive = liveness.alive if liveness is not None else False
    queued = liveness is not None and liveness.queued
    if not state.has_out:
        if queued:
            return Status.QUEUED
        return Status.RUNNING if alive else Status.NOT_RUN
    if state.crashed_marker or state.neb.lost_image is not None:
        # A lost NEB image is an error ORCA printed (`GBW-File … not found`),
        # whether or not its `run.cpp` marker follows.
        return Status.FAILED
    if state.normal_completion:
        return Status.FINISHED
    if alive:
        return Status.RUNNING
    if queued:
        return Status.QUEUED  # re-submitted over an old output
    if state.stopped_marker:
        return Status.STOPPED
    if alive is None:
        age = output_age(state, now)
        return Status.QUIET if age is not None and age >= quiet_after else Status.RUNNING
    return Status.STOPPED


def no_log_status(
    liveness: Liveness | None, newest_age: float | None, quiet_after: float = QUIET_AFTER_S,
) -> Status:
    """Where a run with no log stands, from its process and its files.

    There is no termination line to read, so a live process is RUNNING, a
    queued one QUEUED, no program file at all means the run was never
    started, and with the process unknown only the newest file's age can
    tell RUNNING from QUIET. A run whose process is gone and whose files
    remain is STOPPED -- never FAILED: nothing said it failed."""
    alive = liveness.alive if liveness is not None else False
    queued = liveness is not None and liveness.queued
    if alive:
        return Status.RUNNING
    if queued:
        return Status.QUEUED
    if newest_age is None:
        return Status.NOT_RUN
    if alive is None:
        return Status.RUNNING if newest_age < quiet_after else Status.QUIET
    return Status.STOPPED


@dataclass(frozen=True)
class Flag:
    code: str
    message: str

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message}


# Flag codes are part of the JSON contract (`chemchi ... --json`), in the order
# they are reported.
FLAG_CODES = (
    "failed", "stopped", "quiet", "opt_not_converged", "scan_incomplete",
    "irc_not_converged", "ts_hessian", "ts_imaginary", "minimum_imaginary", "freq_missing",
    "qm2_errors", "hessian_incomplete", "docker_topology", "crest_charge_mismatch",
    "no_log",
)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _lost_image_reason(state: JobState) -> str | None:
    """The line an NEB image's own `.xtberr` holds, or None when ORCA named no
    lost image or the file is not there. A lost image wrote no GBW, and the
    xtb optimisation's error beside the output says why."""
    image = state.neb.lost_image
    if image is None:
        return None
    path = state.path / f"{state.stem}_im{image}.xtberr"
    try:
        lines = [line.strip() for line in path.read_text().splitlines()
                 if line.strip()]
    except OSError:
        return None
    return lines[-1] if lines else None


def _crest_charge_mismatch(state: JobState, inp: JobInput | None) -> Flag | None:
    """The flag for a TOML CREST run whose log printed a charge other than its
    first level's. The log's charge is the last `Molecular charge` line, the
    final level's. A protonation or deprotonation prints its products' charge
    by design, a command-line run's charge is read from that log in the first
    place, and an xtb log fills the same field, so none of those can
    disagree with themselves."""
    if state.program != Program.CREST or inp is None or state.command_line is None:
        return None
    tokens = logtext.tokens(state.command_line)
    if len(tokens) < 2 or not tokens[1].endswith(".toml"):
        return None
    if {r.lower() for r in inp.run_types} & {"protonate", "deprotonate"}:
        return None
    if state.log_charge is None or inp.charge is None or state.log_charge == inp.charge:
        return None
    return Flag("crest_charge_mismatch",
                f"CREST's log prints molecular charge {state.log_charge}, but the job "
                f"asked for charge {inp.charge}: the structures it wrote are not at "
                "the charge asked for")


def attention(  # noqa: C901, PLR0912
    state: JobState, inp: JobInput | None, status: Status, now: float | None = None,
) -> list[Flag]:
    """Everything about a job a person should look at, one flag each.

    Run types come from the INPUT; a job whose input could not be read gets
    only the flags that do not need them. There are no thresholds here beyond
    ORCA's own verdicts and the counts a TS or a minimum requires -- the tool
    is general, and what counts as a worrying frequency is the chemist's call,
    so every imaginary mode is counted and none is excused as "small"."""
    flags: list[Flag] = []
    runs = {r.lower() for r in inp.run_types} if inp is not None else set()
    is_ts = bool(runs & TS_RUN_TYPES)
    is_opt = bool(runs & OPT_RUN_TYPES)

    if status is Status.FAILED:
        if state.neb.lost_image is not None:
            # A lost NEB image is the failure's cause, and the generic
            # `run.cpp` marker only says ORCA aborted. Name the image and the
            # xtb error beside it instead.
            reason = _lost_image_reason(state)
            where = f"NEB image {state.neb.lost_image}"
            flags.append(Flag(
                "failed",
                f"{PROGRAM_NAMES[state.program]} error: {where}: "
                + (reason or "its GBW file was not written")))
        else:
            first = state.crash_lines[0] if state.crash_lines else "error marker in output"
            flags.append(Flag("failed", f"{PROGRAM_NAMES[state.program]} error: {first}"))
    if status is Status.STOPPED:
        flags.append(Flag("stopped", "ended without a termination line"))
    if status is Status.QUIET:
        age = output_age(state, now)
        flags.append(Flag("quiet", f"no output for {format_age(age or 0)}"))

    maxiter = f" ({state.max_cycles})" if state.max_cycles else ""
    if state.scan.maxiter_steps:
        steps = ", ".join(str(s) for s in state.scan.maxiter_steps)
        word = "step" if len(state.scan.maxiter_steps) == 1 else "steps"
        flags.append(Flag("opt_not_converged", f"scan {word} {steps} hit MaxIter{maxiter} without converging"))
    elif state.opt_maxiter_reached and not state.opt_converged:
        flags.append(Flag("opt_not_converged", f"optimization hit MaxIter{maxiter} without converging"))

    # While a TS search runs, its Hessian is the only evidence; once it has
    # ended, a final frequency block supersedes it -- but a search that ended
    # without one (MaxIter aborts the requested Freq) is still judged by it.
    hessian_speaks = status is not Status.FINISHED or not state.freqs_final
    # A relaxed scan that terminated normally short of its last step.
    # Failed and stopped jobs already say they ended early.
    if (status is Status.FINISHED and state.scan.total
            and (state.scan.step or 0) < state.scan.total):
        flags.append(Flag("scan_incomplete",
                          f"scan ended at step {state.scan.step or 0} of {state.scan.total}"))

    # ORCA stops an IRC direction at MaxIter without an error; the run says
    # FINISHED and only this banner tells a person the path stopped short.
    if state.irc.maxiter:
        flags.append(Flag("irc_not_converged",
                          f"IRC {' and '.join(state.irc.maxiter)} hit MaxIter{maxiter} before a minimum"))

    if is_ts and hessian_speaks and state.eigen_history:
        n = state.eigen_history[-1][1]
        if n != 1:
            flags.append(Flag("ts_hessian", f"Hessian has {_plural(n, 'negative eigenvalue')} (a TS search wants 1)"))

    # Only a FINAL frequency block speaks for the result; one computed at an
    # intermediate geometry is shown, labelled, but not flagged.
    if state.imaginary_freqs is not None and state.freqs_final:
        n = len(state.imaginary_freqs)
        if is_ts and n != 1:
            flags.append(Flag("ts_imaginary", f"{_imag(n)} (a TS wants 1)"))
        elif is_opt and not is_ts and n >= 1:
            flags.append(Flag("minimum_imaginary", f"{_imag(n)} after a minimum search"))

    # A job that asked for frequencies owes a FINAL frequency block. One
    # computed mid-optimization was a Hessian for that step, so `freqs_final`
    # stays False and the debt stands. What the job did print is often the
    # optimizer's negative-eigenvalue count, which reads like a TS result and
    # is not one -- hence this flag's wording. `hessian_incomplete` says the
    # same thing more specifically, so it wins where it fires.
    if (status is Status.FINISHED and state.program == Program.ORCA
            and runs & FREQ_RUN_TYPES and not state.freqs_final
            and not state.orca.numerical_incomplete):
        flags.append(Flag(
            "freq_missing",
            "asked for Freq but has no frequencies; the negative-eigenvalue count is "
            "the optimizer's, not a frequency result"))

    if state.orca.qm2_error_count:
        flags.append(Flag("qm2_errors", _plural(state.orca.qm2_error_count, "QM2 error")))
    if state.orca.numerical_incomplete:
        flags.append(Flag("hessian_incomplete",
                          "the numerical Hessian did not finish: no frequencies were produced"))
    if state.docker.topology_broken:
        flags.append(Flag("docker_topology",
                          "DOCKER kept no pose: its topology check rejected the "
                          "optimisations, as when the pair reacts as it docks; "
                          "`chemchi dock --no-topology-check` keeps them"))
    if (mismatch := _crest_charge_mismatch(state, inp)) is not None:
        flags.append(mismatch)
    return flags


def _imag(n: int) -> str:
    return f"{n} imaginary frequenc{'y' if n == 1 else 'ies'}"


class StatusBearer(Protocol):
    """What `may_still_run` reads of a job: its status and where its files
    are. `Job` has both; naming it here would import the job from the module
    the job is built on."""

    @property
    def status(self) -> Status: ...

    @property
    def state(self) -> JobState: ...


def may_still_run(job: StatusBearer) -> bool:
    """Whether a job may still be running, so its files must not be deleted or
    rewritten: a live-looking status -- running, quiet or queued -- or a
    live driver pid even when the status looks terminal, because a finished
    job's process tree can linger. `quiet` counts: liveness could not tell, and
    touching the files a live ORCA is reading is worse than waiting."""
    return (job.status in (Status.RUNNING, Status.QUIET, Status.QUEUED)
            or bool(runner.driver_pids(job.state.path, job.state.stem)))
