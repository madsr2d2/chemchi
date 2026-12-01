"""An agent's `chemchi focus` request, decided without a terminal.

The TUI claims a request file by a rename, asks this module what to do with
it each tick, and drives its widgets for the one answer that shows something.
The request is checked here (its keys, the paths it names), the job it names is
matched, and the wait for a job not yet seen or not yet read is a small state
machine over the time since the request was taken and whether the one
rediscovery it is owed has been asked for. The decision comes back as a value;
nothing here imports Textual.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ..core.geometry import parse_atom_list

# How long a request naming a job that is not parsed yet is kept while one
# rescan runs: a focus is taken without confirmation, and `b` returns the
# person to where they were before the agent's last one.
FOCUS_WAIT_S = 10.0

WAIT = "wait"
REDISCOVER = "rediscover"
REFUSE = "refuse"
APPLY = "apply"

CANCELLED_MESSAGE = "cancelled because you selected another job"


@dataclass(frozen=True)
class Request:
    """A focus request as the TUI reads it: the file it names, the second
    file of a pair, and what to pick once the job is shown. `select` holds the
    `point`, `step` and `cycle` the request gave, in that order."""

    path: Path
    root: Path
    beside_path: Path | None = None
    select: tuple = ()
    atoms: object = None
    group: object = None
    mode: object = None
    beside_atoms: object = None


@dataclass(frozen=True)
class Decision:
    """What one tick does with a request. `kind` is `WAIT`, `REDISCOVER`
    (force one full walk and rescan), `REFUSE` (with `message`, and the second
    job's label in `beside_label` when it is the one that failed) or `APPLY`
    (show `job`, and `other` beside it). `hold` is the second job's label to
    keep read while the pair lasts; `scan` asks for a scan pass."""

    kind: str
    message: str = ""
    job: object = None
    other: object = None
    hold: str | None = None
    hold_first: str | None = None
    scan: bool = False
    beside_label: str | None = None


@dataclass(frozen=True)
class Picks:
    """What a request asks the pane to select, checked against the geometry:
    the atoms and the group to show and the notes to tell the person about
    anything that could not be shown."""

    atoms: tuple = ()
    group: frozenset | None = None
    notes: list = field(default_factory=list)


def check(doc: dict, root: Path) -> Request | str:
    """The checked request, or the reason it is refused: a file, or a pair's
    second file, outside the TUI's root."""
    path = Path(str(doc.get("file", ""))).resolve()
    beside = doc.get("beside")
    beside_path = (Path(str(beside.get("file", ""))).resolve()
                   if isinstance(beside, dict) else None)
    if not path.is_relative_to(root):
        return f"{path} is outside the TUI's root {root}"
    if beside_path is not None and not beside_path.is_relative_to(root):
        return f"{beside_path} is outside the TUI's root {root}"
    select = tuple((key, doc[key]) for key in ("point", "step", "cycle")
                   if doc.get(key) is not None)
    return Request(
        path=path, root=root, beside_path=beside_path, select=select,
        atoms=doc.get("atoms"), group=doc.get("group"), mode=doc.get("mode"),
        beside_atoms=beside.get("atoms") if isinstance(beside, dict) else None)


def _found(jobs: Sequence, path: Path | None):
    if path is None:
        return None
    return next((j for j in jobs if j.file.resolve() == path), None)


def elapsed(doc: dict, now: float, *, first_pass: bool = False) -> float:
    """How long `doc` has waited against its one absolute deadline.

    While the startup first pass is still running (`first_pass=True`), the
    deadline has not started yet so a request queued during a long initial
    scan is not lost. Once live, `_since` is set once and never reset across
    state transitions."""
    if first_pass:
        doc["_since"] = now
        return 0.0
    since = doc.get("_since")
    if since is None:
        doc["_since"] = now
        return 0.0
    return max(0.0, now - since)


def _beside_path(doc: dict) -> Path | None:
    beside = doc.get("beside")
    if not isinstance(beside, dict) or not beside.get("file"):
        return None
    return Path(str(beside["file"])).resolve()


def beside_label_for(doc: dict, jobs: Sequence) -> str | None:
    """The second job's label for a pair request, or None when not a pair or
    not yet in `jobs`."""
    other = _found(jobs, _beside_path(doc))
    return None if other is None else other.label


def target_labels(doc: dict | None, jobs: Sequence) -> frozenset[str]:
    """Labels of jobs in `jobs` named by `doc` (`file` and optional
    `beside.file`), so a discovery pass reads newly found focus targets in full
    without waiting for a second scan."""
    if not isinstance(doc, dict):
        return frozenset()
    wanted: set[Path] = set()
    if doc.get("file"):
        wanted.add(Path(str(doc["file"])).resolve())
    beside = _beside_path(doc)
    if beside is not None:
        wanted.add(beside)
    if not wanted:
        return frozenset()
    return frozenset(j.label for j in jobs if j.file.resolve() in wanted)


def _decide_missing_or_unknown(request: Request, job, other, *,  # noqa: PLR0913
                               waited: float, rescanned: bool,
                               scanning: bool, first_pass: bool) -> Decision:
    paired = request.beside_path is not None
    if first_pass:
        return Decision(WAIT)
    missing = (request.path if job is None else
               request.beside_path if (paired and other is None) else None)
    if missing is not None:
        if waited >= FOCUS_WAIT_S:
            return Decision(REFUSE, f"{missing} not found under {request.root} "
                                    f"within {FOCUS_WAIT_S:.0f} s")
        if not rescanned and not scanning:
            return Decision(REDISCOVER)
        return Decision(WAIT)
    unready = request.path if not job.status_known else request.beside_path
    beside_lbl = (other.label if (paired and job.status_known
                                  and not other.status_known) else None)
    if waited >= FOCUS_WAIT_S:
        return Decision(
            REFUSE, f"{unready} had no status within {FOCUS_WAIT_S:.0f} s",
            beside_label=beside_lbl)
    return Decision(WAIT)


def _decide_unread(request: Request, job, other, *,  # noqa: PLR0913
                   waited: float, scanning: bool, first_ready: bool,
                   first_pass: bool) -> Decision | None:
    if other is not None and not other.parsed:
        hold_first = None if first_ready else job.label
        if first_pass:
            return Decision(WAIT, hold=other.label, hold_first=hold_first,
                            scan=False)
        if waited >= FOCUS_WAIT_S:
            return Decision(
                REFUSE, f"{request.beside_path} was not read within "
                        f"{FOCUS_WAIT_S:.0f} s",
                hold=other.label, beside_label=other.label)
        return Decision(WAIT, hold=other.label, hold_first=hold_first,
                        scan=not scanning)
    if not first_ready:
        hold = other.label if other is not None else None
        if first_pass:
            return Decision(WAIT, job=job, other=other, hold=hold,
                            hold_first=job.label, scan=False)
        if waited >= FOCUS_WAIT_S:
            return Decision(
                REFUSE, f"{request.path} was not read within "
                        f"{FOCUS_WAIT_S:.0f} s",
                beside_label=hold)
        return Decision(WAIT, job=job, other=other, hold=hold,
                        hold_first=job.label, scan=not scanning)
    return None


def decide(request: Request, jobs: Sequence, *, waited: float,  # noqa: PLR0913
           rescanned: bool, scanning: bool, first_ready: bool = True,
           pane_ready: bool = True, first_pass: bool = False) -> Decision:
    """What to do with `request` now. `waited` is the time since the request
    was taken against its one absolute `FOCUS_WAIT_S` deadline (never reset
    across state transitions), `rescanned` whether its one rediscovery has
    been asked for, `scanning` whether a scan pass is running, `first_ready`
    whether the target job already has a published snapshot to render,
    `pane_ready` whether the geometry pane is mounted, and `first_pass`
    whether the TUI's initial startup scan is still in flight."""
    job = _found(jobs, request.path)
    other = _found(jobs, request.beside_path)
    paired = request.beside_path is not None
    if (job is None or not job.status_known
            or (paired and (other is None or not other.status_known))):
        return _decide_missing_or_unknown(
            request, job, other, waited=waited, rescanned=rescanned,
            scanning=scanning, first_pass=first_pass)
    unread = _decide_unread(
        request, job, other, waited=waited, scanning=scanning,
        first_ready=first_ready, first_pass=first_pass)
    if unread is not None:
        return unread
    hold = other.label if other is not None else None
    if not pane_ready:
        if waited >= FOCUS_WAIT_S:
            return Decision(
                REFUSE, f"the geometry pane was not ready within "
                        f"{FOCUS_WAIT_S:.0f} s",
                beside_label=hold)
        return Decision(WAIT, job=job, other=other, hold=hold)
    return Decision(APPLY, job=job, other=other, hold=hold)


def picks(request: Request, atom_count: int, *, with_group: bool = True) -> Picks:
    """The atoms and the group the request asks for, against a geometry of
    `atom_count` atoms. Atoms no list parses or a group out of range are not
    shown, and a note says why. A pair request has no group: `with_group` is
    False and the group is neither shown nor noted."""
    notes: list[str] = []
    chosen: tuple = ()
    if request.atoms:
        try:
            chosen = parse_atom_list(" ".join(map(str, request.atoms)), atom_count)
        except ValueError as exc:
            notes.append(f"atoms not picked: {exc}")
    group = None
    if with_group and isinstance(request.group, list) and request.group:
        if all(isinstance(i, int) and 0 <= i < atom_count for i in request.group):
            group = frozenset(request.group)
        else:
            notes.append(f"group not shown: an atom is out of range "
                         f"(the geometry has {atom_count} atoms)")
    return Picks(atoms=tuple(chosen), group=group, notes=notes)


def beside_picks(request: Request, atom_count: int, label: str) -> tuple[tuple, list[str]]:
    """The second job's picks of a pair request against its `atom_count`
    atoms, and the note for a list that does not parse."""
    if not request.beside_atoms:
        return (), []
    try:
        return (tuple(parse_atom_list(" ".join(map(str, request.beside_atoms)),
                                      atom_count)), [])
    except ValueError as exc:
        return (), [f"{label}'s atoms not picked: {exc}"]


def point_note(name: str, value) -> str:
    """The note for a point, scan step or cycle the chart does not hold."""
    return f"{name} {value} is not on the chart, showing the newest"


POINT_NAMES = {"point": "point", "step": "scan step", "cycle": "cycle"}


def message(label: str, other_label: str | None, notes: list[str]) -> str:
    """The answer's text: what is shown, then every note."""
    shown = f"showing {label}" if other_label is None else f"showing {label} | {other_label}"
    return "; ".join([shown, *notes])


def answer(doc: dict, ok: bool, text: str, beside_label: str | None) -> dict | None:
    """The answer `chemchi focus` waits for in the view file, or None for
    a draft the TUI showed by its own focus: that never answers an agent,
    so a person's `w` cannot consume the agent's answer. A pair
    request's answer echoes `beside`: the second job's label, or its file when
    no job by that name was found; `focus --beside` refuses a TUI that does
    not echo it."""
    if doc.get("_own"):
        return None
    reply = {"id": doc.get("id"), "ok": ok, "message": text}
    beside = doc.get("beside")
    if isinstance(beside, dict):
        reply["beside"] = beside_label or beside.get("file")
    return reply


def refusal_notice(doc: dict, text: str) -> str:
    """What the person is told when a request could not be shown."""
    prefix = "draft not shown" if doc.get("_own") else "agent's focus not shown"
    return f"{prefix}: {text}"


def cancel_notice(doc: dict) -> str:
    """What the person is told when their navigation cancels a pending request."""
    if doc.get("_own"):
        return f"draft written but not shown: {CANCELLED_MESSAGE}"
    return f"agent's focus not shown: {CANCELLED_MESSAGE}"
